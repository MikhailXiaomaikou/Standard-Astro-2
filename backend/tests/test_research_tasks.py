"""Task integrity and lifecycle tests against real transactions and tool output."""

import asyncio
from datetime import timedelta
import os
import uuid

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio
from sqlalchemy import create_engine, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.research_tasks import router
from app.auth import get_current_user
from app.models.database import Base, get_db
from app.models.research_records import ResearchJob
from app.models.schemas import User
from app.models.task_records import ResearchTask, ResearchTaskEvent, ResearchTaskExecutionRef, ResearchTaskPlan, ResearchTaskStep
from app.services.research_tasks import coordinator as tasks
from app.services.research_tasks.contracts import PlanCreate, TaskCreate


@pytest_asyncio.fixture
async def task_store(tmp_path, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "research_tasks_enabled", True)
    database_url = os.environ.get("V2_TASK_TEST_DATABASE_URL")
    if database_url and not database_url.rsplit("/", 1)[-1].startswith("standard_astro_v2_task_test"):
        raise RuntimeError("V2_TASK_TEST_DATABASE_URL must point to an isolated standard_astro_v2_task_test database")
    engine = create_async_engine(database_url or f"sqlite+aiosqlite:///{tmp_path / 'task-tests.db'}")
    sync_url = (database_url or f"sqlite:///{tmp_path / 'task-tests.db'}").replace("postgresql+asyncpg://", "postgresql://")
    sync_engine = create_engine(sync_url)
    from app.services import durable_research_records
    monkeypatch.setattr(durable_research_records, "_engine", lambda: sync_engine)
    monkeypatch.setattr(settings, "local_storage_dir", str(tmp_path / "artifacts"))
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    owner = User(id=uuid.uuid4(), email="tasks@example.com", username="task_owner", password_hash="unused")
    other = User(id=uuid.uuid4(), email="other-tasks@example.com", username="other_task_owner", password_hash="unused")
    async with factory() as db:
        db.add_all([owner, other])
        await db.commit()
    yield factory, owner, other
    if database_url:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()
    sync_engine.dispose()


def command(**kwargs):
    return TaskCreate(title="Compare published H0 anchors", goal="Inspect two published estimates and their limitations",
                      idempotency_key="test-key-0001", **kwargs)


async def queued(factory, owner):
    async with factory() as db:
        task = await tasks.create_task(db, owner.id, command())
        return await tasks.start_task(db, owner.id, task.id, task.version)


async def success(_claim):
    if _claim.get("tool_name") == "plan_research_program":
        from app.services.research_program import plan_research_program
        return plan_research_program(question=_claim["args"]["question"])
    return {"success": True, "__tool_status__": "PARTIAL", "publication_ready": False,
            "comparison_scope": "published_h0_anchors_only", "value": 67.4}


@pytest.mark.asyncio
async def test_owner_scoped_idempotency_and_changed_input_conflict(task_store):
    factory, owner, other = task_store
    async with factory() as db:
        a = await tasks.create_task(db, owner.id, command())
        b = await tasks.create_task(db, owner.id, command())
        assert a.id == b.id
        c = await tasks.create_task(db, other.id, command())
        assert c.id != a.id
        with pytest.raises(tasks.TaskError, match="different task inputs"):
            await tasks.create_task(db, owner.id, command(inputs={"target_cosmology": "freedman21_trgb"}))
        assert len(list(await db.scalars(select(ResearchTaskEvent).where(ResearchTaskEvent.task_id == a.id)))) == 1


@pytest.mark.asyncio
async def test_duplicate_create_race_makes_one_task_and_event(task_store):
    factory, owner, _ = task_store
    async def create():
        async with factory() as db:
            return (await tasks.create_task(db, owner.id, command())).id
    ids = await asyncio.gather(create(), create())
    assert ids[0] == ids[1]
    async with factory() as db:
        assert len(list(await db.scalars(select(ResearchTaskEvent)))) == 1


@pytest.mark.asyncio
async def test_stale_version_and_live_plan_edit_rejected(task_store):
    factory, owner, _ = task_store
    task = await queued(factory, owner)
    async with factory() as db:
        with pytest.raises(tasks.TaskError, match="changed"):
            await tasks.cancel_task(db, owner.id, task.id, 1)
        await db.rollback()
        with pytest.raises(tasks.TaskError, match="active plan"):
            await tasks.add_plan(db, owner.id, task.id, PlanCreate(expected_version=2, inputs={"target_cosmology": "freedman21_trgb"}))
        assert (await db.get(ResearchTask, task.id)).status == "queued"
        assert len(list(await db.scalars(select(ResearchTaskEvent)))) == 2


@pytest.mark.asyncio
async def test_queued_cancel_prevents_execution(task_store):
    factory, owner, _ = task_store
    task = await queued(factory, owner)
    async with factory() as db:
        cancelled = await tasks.cancel_task(db, owner.id, task.id, task.version)
        assert cancelled.status == "cancelled" and cancelled.stop_confirmed
    async def forbidden(_claim):
        pytest.fail("A cancelled pending task must not run")
    assert await tasks.run_pending_once(factory, executor=forbidden) == 0


@pytest.mark.asyncio
async def test_restart_scan_completes_pending_task_and_preserves_partial_science(task_store):
    factory, owner, _ = task_store
    task = await queued(factory, owner)
    assert await tasks.run_pending_once(factory, executor=success) == 1
    assert await tasks.run_pending_once(factory, executor=success) == 0
    async with factory() as db:
        row = await db.get(ResearchTask, task.id)
        view = await tasks.serialize_task(db, row)
        assert view["status"] == "completed"
        assert view["scientific_status"] == "partial"
        assert view["publication_ready"] is False
        result = await tasks.historical_result(db, owner.id, task.id)
        assert result["result"]["value"] == 67.4
        assert result["new_turn_claim_trust"] is False
        events = list(await db.scalars(select(ResearchTaskEvent).order_by(ResearchTaskEvent.seq)))
        assert [e.seq for e in events] == [1, 2, 3, 4]
        assert [e.state_version for e in events] == [1, 2, 3, 4]


@pytest.mark.asyncio
async def test_two_runners_only_execute_once(task_store):
    factory, owner, _ = task_store
    await queued(factory, owner)
    calls = []
    async def execute(claim):
        calls.append(claim["job_id"])
        await asyncio.sleep(0.03)
        return await success(claim)
    results = await asyncio.gather(tasks.run_pending_once(factory, executor=execute), tasks.run_pending_once(factory, executor=execute))
    assert sum(results) == 1
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_cancel_running_withholds_output_until_stop_confirmed(task_store):
    factory, owner, _ = task_store
    task = await queued(factory, owner)
    started, release = asyncio.Event(), asyncio.Event()
    async def execute(claim):
        started.set()
        await release.wait()
        return await success(claim)
    runner = asyncio.create_task(tasks.run_pending_once(factory, executor=execute))
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        async with factory() as db:
            current = await db.get(ResearchTask, task.id)
            current = await tasks.cancel_task(db, owner.id, task.id, current.version)
            assert current.status == "cancel_requested" and not current.stop_confirmed
        release.set()
        await runner
        async with factory() as db:
            current = await db.get(ResearchTask, task.id)
            assert current.status == "cancelled" and current.stop_confirmed
            with pytest.raises(tasks.TaskError, match="No accepted result"):
                await tasks.historical_result(db, owner.id, task.id)
            job = await db.scalar(select(ResearchJob))
            assert job.result is None and job.attestation is None
    finally:
        release.set()
        await runner


@pytest.mark.asyncio
async def test_failed_retry_keeps_attempt_history(task_store):
    factory, owner, _ = task_store
    task = await queued(factory, owner)
    async def failure(_claim):
        return {"success": False, "__tool_status__": "FAILED", "error": "No data"}
    await tasks.run_pending_once(factory, executor=failure)
    async with factory() as db:
        row = await db.get(ResearchTask, task.id)
        assert row.status == "failed"
        await tasks.retry_task(db, owner.id, task.id, row.version)
    await tasks.run_pending_once(factory, executor=success)
    async with factory() as db:
        refs = list(await db.scalars(select(ResearchTaskExecutionRef).order_by(ResearchTaskExecutionRef.attempt)))
        assert [r.attempt for r in refs] == [1, 2]
        assert [r.disposition for r in refs] == ["failed", "completed"]
        assert refs[0].job_id != refs[1].job_id


@pytest.mark.asyncio
async def test_expired_lease_fences_late_output_and_requires_retry(task_store):
    factory, owner, _ = task_store
    task = await queued(factory, owner)
    async with factory() as db:
        claim = await tasks._claim(db, task.id)
        await db.execute(update(ResearchTask).where(ResearchTask.id == task.id).values(lease_expires_at=tasks.now() - timedelta(seconds=1)))
        await db.commit()
        assert await tasks.recover_expired(db) == 1
        current = await db.get(ResearchTask, task.id)
        assert current.status == "failed" and not current.stop_confirmed
        await tasks.retry_task(db, owner.id, task.id, current.version)
    await tasks.run_pending_once(factory, executor=success)
    async with factory() as db:
        assert await tasks._finish(db, claim, {"success": True, "value": 12345}, None) is False
        accepted = await tasks.historical_result(db, owner.id, task.id)
        assert accepted["result"]["value"] == 67.4
        refs = list(await db.scalars(select(ResearchTaskExecutionRef).order_by(ResearchTaskExecutionRef.attempt)))
        assert [r.disposition for r in refs] == ["interrupted", "completed"]


@pytest.mark.asyncio
async def test_plan_versions_keep_separate_historical_results(task_store):
    factory, owner, _ = task_store
    task = await queued(factory, owner)
    await tasks.run_pending_once(factory, executor=success)
    async with factory() as db:
        current = await db.get(ResearchTask, task.id)
        original = await tasks.historical_result(db, owner.id, task.id)
        current = await tasks.add_plan(db, owner.id, task.id, PlanCreate(expected_version=current.version, inputs={"target_cosmology": "freedman21_trgb"}))
        assert current.current_plan_version == 2
        with pytest.raises(tasks.TaskError, match="No accepted result"):
            await tasks.historical_result(db, owner.id, task.id)
        assert (await tasks.historical_result(db, owner.id, task.id, 1))["job_id"] == original["job_id"]
        plans = list(await db.scalars(select(ResearchTaskPlan).order_by(ResearchTaskPlan.version)))
        assert plans[0].inputs["target_cosmology"] == "riess22_shoes"
        assert plans[1].inputs["target_cosmology"] == "freedman21_trgb"


@pytest.mark.asyncio
async def test_tampered_job_result_is_withheld(task_store):
    factory, owner, _ = task_store
    task = await queued(factory, owner)
    await tasks.run_pending_once(factory, executor=success)
    async with factory() as db:
        job = await db.scalar(select(ResearchJob))
        job.result = {"success": True, "publication_ready": True, "value": 999}
        await db.commit()
        with pytest.raises(tasks.TaskError, match="evidence is missing or changed"):
            await tasks.historical_result(db, owner.id, task.id)


@pytest.mark.asyncio
async def test_tampered_plan_never_dispatches(task_store):
    factory, owner, _ = task_store
    task = await queued(factory, owner)
    async with factory() as db:
        step = await db.scalar(select(ResearchTaskStep))
        step.tool_name = "execute_python"
        step.inputs = {"code": "raise RuntimeError('must not execute')"}
        await db.commit()
    async def forbidden(_claim):
        pytest.fail("Tampered plan must never reach tool dispatch")
    assert await tasks.run_pending_once(factory, executor=forbidden) == 0
    async with factory() as db:
        current = await db.get(ResearchTask, task.id)
        assert current.status == "failed" and "integrity" in current.error


@pytest.mark.asyncio
async def test_api_ownership_events_validation_and_version_conflict(task_store):
    factory, owner, other = task_store
    app = FastAPI()
    app.include_router(router)
    async def db_dependency():
        async with factory() as db:
            yield db
    app.dependency_overrides[get_db] = db_dependency
    app.dependency_overrides[get_current_user] = lambda: owner
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/research/tasks", json=command().model_dump())
        assert response.status_code == 200
        task_id = response.json()["id"]
        assert (await client.post(f"/api/research/tasks/{task_id}/start", json={"expected_version": 1})).status_code == 200
        assert (await client.post(f"/api/research/tasks/{task_id}/cancel", json={"expected_version": 1})).status_code == 409
        events = (await client.get(f"/api/research/tasks/{task_id}/events?after_seq=1")).json()
        assert events["next_seq"] == 2 and events["items"][0]["kind"] == "task.queued"
        invalid = {**command().model_dump(), "workflow": "execute_python", "code": "print(1)"}
        assert (await client.post("/api/research/tasks", json=invalid)).status_code == 422
        app.dependency_overrides[get_current_user] = lambda: other
        assert (await client.get("/api/research/tasks")).json()["total"] == 0
        for suffix in ("", "/events", "/result"):
            assert (await client.get(f"/api/research/tasks/{task_id}{suffix}")).status_code == 404
        for suffix in ("/start", "/cancel", "/retry"):
            assert (await client.post(f"/api/research/tasks/{task_id}{suffix}", json={"expected_version": 2})).status_code == 404


@pytest.mark.asyncio
async def test_real_published_anchor_tool_preserves_provenance_and_limitations(task_store, monkeypatch):
    """Run the existing science kernel + its real normalization, not a fixture result."""
    factory, owner, _ = task_store
    from app.services import code_executor
    monkeypatch.setattr(code_executor, "register_user_session", lambda *_a: None)
    task = await queued(factory, owner)
    assert await tasks.run_pending_once(factory) == 1
    async with factory() as db:
        result = (await tasks.historical_result(db, owner.id, task.id))["result"]
        assert result["__tool_status__"] == "PARTIAL"
        assert result["comparison_scope"] == "published_h0_anchors_only"
        assert result["sample_comparison_performed"] is False
        assert result["current_cosmology"]["bibcode"]
        assert result["target_cosmology"]["bibcode"]
        assert result["anchor_comparison"]["baseline_H0_km_s_Mpc"] == pytest.approx(67.36)
        assert result["anchor_comparison"]["target_H0_km_s_Mpc"] == pytest.approx(73.04)
        assert result["limitations"]


@pytest.mark.asyncio
async def test_expired_lease_refuses_completion_without_scanner(task_store):
    factory, owner, _ = task_store
    task = await queued(factory, owner)
    async with factory() as db:
        claim = await tasks._claim(db, task.id)
        await db.execute(update(ResearchTask).where(ResearchTask.id == task.id).values(lease_expires_at=tasks.now() - timedelta(seconds=1)))
        await db.commit()
        assert await tasks._finish(db, claim, await success(claim), None) is False
        job = await db.get(ResearchJob, claim["job_id"])
        assert job.attestation is None and job.status == "running"


@pytest.mark.asyncio
async def test_deletion_fences_completion_and_new_task_commands(task_store):
    factory, owner, _ = task_store
    task = await queued(factory, owner)
    async with factory() as db:
        claim = await tasks._claim(db, task.id)
        await db.execute(update(User).where(User.id == owner.id).values(account_status="DELETION_PENDING"))
        await db.commit()
        assert await tasks._finish(db, claim, await success(claim), None) is False
        await db.rollback()
        with pytest.raises(tasks.TaskError, match="Account is not active"):
            await tasks.create_task(db, owner.id, command())
        await db.rollback()
        assert (await db.get(ResearchJob, claim["job_id"])).attestation is None


@pytest.mark.asyncio
async def test_new_task_records_are_in_account_deletion_graph(task_store):
    from app.services.account_deletion import _connected_rows, _pk_clause
    from sqlalchemy import delete
    factory, owner, other = task_store
    task = await queued(factory, owner)
    await tasks.run_pending_once(factory, executor=success)
    async with factory() as db:
        await tasks.create_task(db, other.id, command())
        selected = await _connected_rows(db, owner.id)
        for name in ("research_tasks", "research_task_plans", "research_task_steps", "research_task_execution_refs", "research_task_events", "research_jobs"):
            assert selected[name]
        for table in reversed(Base.metadata.sorted_tables):
            if selected.get(table.name):
                await db.execute(delete(table).where(_pk_clause(table, selected[table.name])))
        await db.commit()
        assert await db.get(ResearchTask, task.id) is None
        assert await db.get(User, other.id) is not None
        assert len(list(await db.scalars(select(ResearchTask)))) == 1


@pytest.mark.asyncio
async def test_task_jobs_cannot_bypass_task_commands_via_legacy_jobs_api(task_store):
    from app.api import jobs
    from fastapi import HTTPException
    factory, owner, _ = task_store
    task = await queued(factory, owner)
    async with factory() as db:
        claim = await tasks._claim(db, task.id)
        job = await db.get(ResearchJob, claim["job_id"])
        assert jobs._serialize(job)["can_cancel"] is False
        with pytest.raises(HTTPException) as cancel:
            await jobs.cancel_research_job(job.job_id, db=db, user=owner)
        assert cancel.value.status_code == 409
        job.status = "failed"
        await db.commit()
        assert jobs._serialize(job)["can_retry"] is False
        with pytest.raises(HTTPException) as retry:
            await jobs.retry_research_job(job.job_id, db=db, user=owner)
        assert retry.value.status_code == 409


@pytest.mark.asyncio
async def test_disabled_feature_returns_404(task_store, monkeypatch):
    from app.config import settings
    factory, owner, _ = task_store
    monkeypatch.setattr(settings, "research_tasks_enabled", False)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: owner
    async def db_dependency():
        async with factory() as db:
            yield db
    app.dependency_overrides[get_db] = db_dependency
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/api/research/tasks")).status_code == 404


def bao_command():
    return TaskCreate(title="DESI DR2 BAO-only study", goal="Produce an auditable exploratory LCDM report",
                      workflow="desi_dr2_bao_lcdm", inputs={"dataset": "desi_dr2_bao", "model": "lcdm", "random_seed": 20260910, "n_samples": 4000},
                      idempotency_key="bao-test-key-0001")


async def queued_bao(factory, owner):
    async with factory() as db:
        task = await tasks.create_task(db, owner.id, bao_command())
        return await tasks.start_task(db, owner.id, task.id, task.version)


@pytest.mark.asyncio
async def test_multistep_retry_reuses_only_verified_same_plan_predecessors(task_store):
    factory, owner, _ = task_store
    task = await queued_bao(factory, owner)
    await tasks.run_pending_once(factory, executor=success)
    await tasks.run_pending_once(factory, executor=success)
    async def failure(_claim):
        return {"success": False, "error": "Expected test interruption"}
    await tasks.run_pending_once(factory, executor=failure)
    async with factory() as db:
        row = await db.get(ResearchTask, task.id)
        assert row.status == "failed"
        await tasks.retry_task(db, owner.id, task.id, row.version)
    calls = []
    async def execute(claim):
        calls.append(claim["tool_name"])
        if claim["tool_name"] == "build_evidence_graph":
            assert len(claim["args"]["_turn_tool_results"]) == 3
            assert claim["args"]["_turn_tool_results"][2]["input"]["research_plan"]["candidate_dataset_keys"] == ["desi_dr2_bao"]
        return await success(claim)
    for _ in range(4):
        assert await tasks.run_pending_once(factory, executor=execute) == 1
    assert "build_cosmology_likelihood" not in calls
    async with factory() as db:
        output = await tasks.historical_result(db, owner.id, task.id)
        assert len(output["step_results"]) == 6
        refs = list(await db.scalars(select(ResearchTaskExecutionRef)))
        assert len(refs) == 7
        assert output["publication_ready"] is False


@pytest.mark.asyncio
async def test_tampered_predecessor_cannot_feed_evidence_graph(task_store):
    factory, owner, _ = task_store
    task = await queued_bao(factory, owner)
    for _ in range(3):
        await tasks.run_pending_once(factory, executor=success)
    async with factory() as db:
        row = await db.scalar(select(ResearchJob).where(ResearchJob.tool_name == "run_research_matrix"))
        row.result = {"success": True, "publication_ready": True, "H0": 999}
        await db.commit()
    async def forbidden(_claim):
        pytest.fail("Evidence graph cannot consume a tampered result")
    assert await tasks.run_pending_once(factory, executor=forbidden) == 0
    async with factory() as db:
        assert (await db.get(ResearchTask, task.id)).status == "failed"


@pytest.mark.asyncio
async def test_changed_runtime_blocks_replay_but_keeps_signed_history(task_store, monkeypatch):
    factory, owner, _ = task_store
    task = await queued(factory, owner)
    await tasks.run_pending_once(factory, executor=success)
    monkeypatch.setattr(tasks, "runtime_manifest", lambda _workflow: {"changed": True})
    async with factory() as db:
        assert (await tasks.historical_result(db, owner.id, task.id))["result"]["value"] == 67.4
        row = await db.get(ResearchTask, task.id)
        await tasks.add_plan(db, owner.id, task.id, PlanCreate(expected_version=row.version, inputs={"target_cosmology": "freedman21_trgb"}))
    monkeypatch.setattr(tasks, "runtime_manifest", lambda _workflow: {"changed": "again"})
    async with factory() as db:
        row = await db.get(ResearchTask, task.id)
        with pytest.raises(tasks.TaskError, match="runtime"):
            await tasks.start_task(db, owner.id, task.id, row.version)


@pytest.mark.asyncio
async def test_plan_hash_rewrite_cannot_rebind_signed_execution(task_store):
    factory, owner, _ = task_store
    task = await queued(factory, owner)
    await tasks.run_pending_once(factory, executor=success)
    async with factory() as db:
        plan = await db.scalar(select(ResearchTaskPlan))
        plan.runtime_manifest = {"attacker_rewrote": "runtime"}
        plan.inputs_hash = tasks._plan_hash(task, plan.version, plan.inputs, plan.runtime_manifest, plan.steps)
        await db.commit()
        with pytest.raises(tasks.TaskError, match="evidence"):
            await tasks.historical_result(db, owner.id, task.id)


@pytest.mark.asyncio
@pytest.mark.parametrize("random_seed", [20260910, 4294967295])
async def test_real_desi_dr2_workflow_preserves_original_gates(task_store, monkeypatch, tmp_path, random_seed):
    factory, owner, _ = task_store
    from app.config import settings
    from app.services import code_executor
    monkeypatch.setattr(settings, "local_storage_dir", str(tmp_path / "artifacts"))
    monkeypatch.setattr(code_executor, "register_user_session", lambda *_a: None)
    from app.services import research_program
    original_chain = research_program.run_likelihood_chain
    calls = []
    def counted_chain(**args):
        calls.append(args)
        return original_chain(**args)
    monkeypatch.setattr(research_program, "run_likelihood_chain", counted_chain)
    async with factory() as db:
        request = bao_command()
        request.inputs.random_seed = random_seed
        task = await tasks.create_task(db, owner.id, request)
        await tasks.start_task(db, owner.id, task.id, task.version)
    for _ in range(6):
        assert await tasks.run_pending_once(factory) == 1
    async with factory() as db:
        row = await db.get(ResearchTask, task.id)
        assert row.status == "completed"
        output = await tasks.historical_result(db, owner.id, task.id)
        results = {item["key"]: item["result"] for item in output["step_results"]}
        matrix = results["run_matrix"]
        assert matrix["analysis_status"] == "partial"  # existing execute_tool normalization
        assert matrix["claim_scope"] == "research_matrix_diagnostic"
        assert matrix["publication_ready"] is False and matrix["__do_not_claim__"] is True
        assert matrix["matrix_size"] == 1
        cell = matrix["matrix"][0]
        assert cell["dataset_keys"] == ["desi_dr2_bao"] and cell["model"] == "lcdm"
        chain = cell["result"]
        assert calls == [{"model": "lcdm", "dataset_keys": ["desi_dr2_bao"], "random_seed": random_seed,
                          "n_samples": 4000, "allow_emcee_fallback": False}]
        assert chain["publication_ready"] is False
        assert chain["datasets_not_run"] == []
        assert chain["__tool_status__"] == "EXPLORATORY"
        assert results["verify_facts"]["publication_ready"] is True  # Scope fact-check only.
        assert output["publication_ready"] is False
        assert results["export_report"]["markdown"]
        assert "DESI DR2" in results["export_report"]["markdown"]
        assert results["export_report"]["publication_ready"] is False
        assert results["plan_research"]["research_plan"]["required_probes"] == ["BAO"]
        assert "Platform checklist (rule-derived)" in results["export_report"]["markdown"]
        failures = results["export_report"]["markdown"].split("## Failed Attempts")[1].split("\n## ")[0]
        assert "tool build_cosmology_likelihood" not in failures
        assert results["export_report"]["markdown"].startswith("# DESI DR2 BAO-only study")
        from app.services.research_program import _stable_hash
        inputs_by_tool = {item["tool_name"]: item["input"] for item in output["step_results"]}
        assert inputs_by_tool["run_research_matrix"]["research_plan"] == results["plan_research"]["research_plan"]
        assert "run_cosmology_likelihood_chain" not in inputs_by_tool
        graph_nodes = results["evidence_graph"]["evidence_graph"]["nodes"]
        for node in graph_nodes:
            if node["type"] == "tool_run":
                assert node["input_hash"] == _stable_hash(inputs_by_tool[node["tool"]])
                assert node["input_hash"] != _stable_hash({})
        plan = await db.scalar(select(ResearchTaskPlan))
        assert plan.runtime_manifest["files"]["data/cosmology/desi_dr2_bao/mean.txt"] == "9ac154ab583ce759c0f7eef3c978c7c70a6ead2d18774caceadf1a350a640585"
        assert plan.runtime_manifest["files"]["data/cosmology/desi_dr2_bao/cov.txt"] == "252a143274c8a07c78694c119617d36594f6d7965d00319ca611c6ffb886e509"


@pytest.mark.asyncio
async def test_historical_report_uses_frozen_plan_text_after_code_upgrade(task_store, monkeypatch):
    from app.services.research_tasks import workflows
    factory, owner, _ = task_store
    task = await queued_bao(factory, owner)
    for _ in range(6):
        await tasks.run_pending_once(factory, executor=success)
    async with factory() as db:
        original = await tasks.historical_result(db, owner.id, task.id)
        monkeypatch.setattr(workflows, "BAO_SCOPE", "Revised display text after application upgrade")
        restored = await tasks.historical_result(db, owner.id, task.id)
        assert restored == original


@pytest.mark.asyncio
async def test_missing_later_step_cannot_shorten_a_plan(task_store):
    from sqlalchemy import delete
    factory, owner, _ = task_store
    task = await queued_bao(factory, owner)
    async with factory() as db:
        await db.execute(delete(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id,
                                                       ResearchTaskStep.key == "export_report"))
        await db.commit()
    async def forbidden(_claim):
        pytest.fail("Incomplete stored plan must not execute")
    assert await tasks.run_pending_once(factory, executor=forbidden) == 0
    async with factory() as db:
        row = await db.get(ResearchTask, task.id)
        assert row.status == "failed"


@pytest.mark.asyncio
async def test_owner_deletion_blocks_stale_authenticated_start(task_store):
    factory, owner, _ = task_store
    async with factory() as db:
        task = await tasks.create_task(db, owner.id, command())
        task_id = task.id
        await db.execute(update(User).where(User.id == owner.id).values(account_status="DELETION_PENDING"))
        await db.commit()
        with pytest.raises(tasks.TaskError, match="Account is not active"):
            await tasks.start_task(db, owner.id, task.id, task.version)
        await db.rollback()
        assert (await db.get(ResearchTask, task_id)).status == "draft"
