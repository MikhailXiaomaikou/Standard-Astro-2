"""Independent lifecycle regressions; signed fixtures are not science acceptance."""
from datetime import timedelta

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.task_records import ResearchTask
from app.services.research_tasks import coordinator as tasks, formal
from app.services.worker_protocol import reconcile_expired_attempts
from app.services import union3_research_loop
from tests.test_research_tasks_formal import enable, start_context
from tests.test_research_tasks import queued, task_store as task_store
from tests.test_union3_research_loop import _completed_primary_attempt


@pytest.mark.asyncio
async def test_cancel_after_original_worker_requeue_does_not_claim_physical_stop(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    attempt, job = context["attempt"], context["primary_job"]
    attempt.status, attempt.completed_at, attempt.result = "RUNNING", None, None
    attempt.lease_expires_at = tasks.now() - timedelta(minutes=11)
    job.status, job.completed_at, job.result = "RUNNING", None, None
    await db_session.commit()
    task = await start_context(db_session, context)
    assert await reconcile_expired_attempts(db_session) == 1
    await formal.reconcile(db_session, task)
    await db_session.commit()
    assert attempt.status == "EXPIRED" and task.status == "queued"
    await tasks.cancel_task(db_session, task.user_id, task.id, task.version)
    assert task.status == "cancelled"
    assert task.stop_confirmed is False
    assert (await tasks.serialize_task(db_session, task))["stop_confirmed"] is False


@pytest.mark.asyncio
async def test_cancel_requeued_inline_step_preserves_prior_unknown_stop(task_store):
    factory, owner, _ = task_store
    task = await queued(factory, owner)
    async with factory() as db:
        claim = await tasks._claim(db, task.id)
        await db.execute(update(ResearchTask).where(ResearchTask.id == task.id).values(
            lease_expires_at=tasks.now() - timedelta(seconds=1)))
        await db.commit()
        assert await tasks.recover_expired(db) == 1
        current = await db.get(ResearchTask, task.id)
        assert current.status == "failed" and not current.stop_confirmed
        await tasks.retry_task(db, owner.id, task.id, current.version)
        await tasks.cancel_task(db, owner.id, task.id, current.version)
        assert current.status == "cancelled" and current.stop_confirmed is False
        assert await tasks._finish(db, claim, {"success": True}, None) is False


@pytest.mark.asyncio
async def test_existing_receipt_reverification_does_not_escape_control_budget(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    task = await start_context(db_session, context)
    original = union3_research_loop.verify_union3_primary_result
    calls = []

    def counted(result):
        calls.append(True)
        return original(result)

    monkeypatch.setattr(union3_research_loop, "verify_union3_primary_result", counted)
    for _ in range(2):
        await union3_research_loop.verify_union3_attempt(db_session, attempt_id=context["attempt"].id)
    await db_session.refresh(task)
    # A true receipt-only lookup may avoid the numerical call; if it computes,
    # every invocation must consume the durable admission allowance.
    assert task.budget_usage["verification_attempts"] >= len(calls)


@pytest.mark.asyncio
async def test_control_refusal_converges_steps_through_actual_scanner(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    task = await start_context(db_session, context)
    job = context["primary_job"]
    job.args = {**job.args, "normalized_inputs": {"changed_after_signed_execution": True}}
    await db_session.commit()
    with pytest.raises(union3_research_loop.Union3ResearchLoopError):
        await union3_research_loop.verify_union3_attempt(db_session, attempt_id=context["attempt"].id)
    await db_session.rollback()
    factory = async_sessionmaker(db_session.bind, expire_on_commit=False)
    await tasks.run_pending_once(factory)
    await db_session.refresh(task)
    view = await tasks.serialize_task(db_session, task)
    assert view["status"] == "completed"
    assert view["scientific_summary"]["scientific_verdict"] == "WITHHELD"
    assert {step["key"]: step["status"] for step in view["steps"]} == {
        "submit_registered": "completed", "primary_compute": "completed",
        "independent_verification": "withheld", "review_and_pack": "withheld",
    }
