"""Task associations, truthful projections and cumulative admission regressions."""
import uuid
import pytest
from sqlalchemy import select

from app.config import settings
from app.models.research_records import ResearchJob
from app.models.schemas import ChatSession
from app.models.task_records import ResearchTask, ResearchTaskStep
from app.models.workspace_records import ResearchWorkspace
from app.services.research_tasks import coordinator as tasks
from app.services.research_tasks.contracts import PlanCreate
from app.services.research_tasks.legacy_records import backfill_legacy_job
from app.services.server_evidence import build_research_job_attestation
from tests.test_research_tasks import task_store as task_store, command, queued, success


@pytest.mark.asyncio
async def test_signed_meta_history_is_not_task_publication_evidence(task_store):
    factory, owner, _ = task_store
    async with factory() as db:
        job = ResearchJob(job_id="historical-factcheck", user_id=owner.id, tool_name="verify_research_facts",
            inputs_hash=tasks.digest({}), args={}, args_replayable=True, description="Fact-check of one scope sentence",
            status="completed", background_backend="celery", created_at=tasks.now(), completed_at=tasks.now(),
            result={"success": True, "publication_ready": True, "__tool_status__": "COMPLETED"})
        job.attestation = build_research_job_attestation(**tasks.job_attestation_args(job))
        db.add(job)
        await db.commit()
        task = await backfill_legacy_job(db, owner.id, job.job_id)
        view = await tasks.serialize_task(db, task)
        result = await tasks.historical_result(db, owner.id, task.id)
        assert view["publication_ready"] is False
        assert result["publication_ready"] is False
        assert result["result"]["publication_ready"] is True  # original fact-check is unchanged


@pytest.mark.asyncio
async def test_report_release_checks_last_job_not_only_scientific_predecessor(task_store):
    factory, owner, _ = task_store
    async with factory() as db:
        task = await tasks.create_task(db, owner.id, command(workflow="desi_dr2_bao_lcdm", inputs={"dataset": "desi_dr2_bao"}))
        await tasks.start_task(db, owner.id, task.id, task.version)
    for _ in range(6):
        await tasks.run_pending_once(factory, executor=success)
    async with factory() as db:
        task = await db.get(ResearchTask, task.id)
        report_step = await db.scalar(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id, ResearchTaskStep.key == "export_report"))
        report_job = await db.get(ResearchJob, report_step.result_job_id)
        report_job.result = {"success": True, "markdown": "An altered report"}
        await db.commit()
        view = await tasks.serialize_task(db, task)
        assert view["text_release"] == "withheld"
        with pytest.raises(tasks.TaskError, match="missing or changed"):
            await tasks.historical_result(db, owner.id, task.id)


@pytest.mark.asyncio
async def test_owned_chat_workspace_context_and_filters(task_store):
    factory, owner, other = task_store
    async with factory() as db:
        workspace = ResearchWorkspace(id=uuid.uuid4(), user_id=owner.id, title="Private research")
        session = ChatSession(id=uuid.uuid4(), user_id=owner.id, title="Research chat", workspace_id=workspace.id)
        db.add(workspace)
        await db.flush()
        db.add(session)
        await db.commit()
        task = await tasks.create_task(db, owner.id, command(workspace_id=workspace.id, chat_session_id=session.id))
        assert task.workspace_id == workspace.id and task.chat_session_id == session.id
        with pytest.raises(tasks.TaskError, match="workspace not found"):
            await tasks.create_task(db, other.id, command(workspace_id=workspace.id))


@pytest.mark.asyncio
async def test_retries_and_new_plans_do_not_reset_budget(task_store):
    factory, owner, _ = task_store
    task = await queued(factory, owner)
    async def failure(_):
        return {"success": False, "error": "A recoverable execution failure"}
    for attempt in range(3):
        await tasks.run_pending_once(factory, executor=failure)
        async with factory() as db:
            task = await db.get(ResearchTask, task.id)
            assert task.budget_usage["attempts"] == attempt + 1
            if attempt < 2:
                await tasks.retry_task(db, owner.id, task.id, task.version)
    async with factory() as db:
        task = await db.get(ResearchTask, task.id)
        with pytest.raises(tasks.TaskError, match="budget is exhausted"):
            await tasks.retry_task(db, owner.id, task.id, task.version)
        await tasks.add_plan(db, owner.id, task.id, PlanCreate(expected_version=task.version, inputs={"target_cosmology": "freedman21_trgb"}))
        assert task.budget_usage["attempts"] == 3
        with pytest.raises(tasks.TaskError, match="budget is exhausted"):
            await tasks.start_task(db, owner.id, task.id, task.version)


@pytest.mark.asyncio
async def test_stop_intake_keeps_existing_queue_draining(task_store, monkeypatch):
    factory, owner, _ = task_store
    task = await queued(factory, owner)
    monkeypatch.setattr(settings, "research_tasks_intake_enabled", False)
    await tasks.run_pending_once(factory, executor=success)
    async with factory() as db:
        task = await db.get(ResearchTask, task.id)
        assert task.status == "completed"
        with pytest.raises(tasks.TaskError, match="intake is stopped"):
            await tasks.add_plan(db, owner.id, task.id, PlanCreate(expected_version=task.version, inputs={"target_cosmology": "freedman21_trgb"}))


@pytest.mark.asyncio
async def test_unknown_protocol_does_not_allow_current_cancel(task_store):
    factory, owner, _ = task_store
    task = await queued(factory, owner)
    async with factory() as db:
        task = await db.get(ResearchTask, task.id)
        task.execution_protocol = "standard-astro-task/future"
        await db.commit()
        with pytest.raises(tasks.TaskError, match="execution_protocol_unavailable"):
            await tasks.cancel_task(db, owner.id, task.id, task.version)
        assert task.status == "queued" and not task.stop_confirmed
        assert (await tasks.serialize_task(db, task))["can_cancel"] is False
