"""Audit fix T3: the jobs API must not release what the task result gate withholds."""

from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.api.jobs import router as jobs_router
from app.api.research_tasks import router as task_router
from app.auth import get_current_user
from app.models.database import get_db
from app.models.research_records import ResearchJob
from app.models.task_records import ResearchTask, ResearchTaskStep
from app.services.research_tasks import coordinator as tasks
from app.services.research_tasks.contracts import TaskCreate
from tests.test_research_tasks import success, task_store as task_store  # fixture


def _app(factory, user):
    app = FastAPI()
    app.include_router(task_router)
    app.include_router(jobs_router)

    async def _db():
        async with factory() as db:
            yield db

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: user
    return app


def _client(factory, user):
    return AsyncClient(transport=ASGITransport(app=_app(factory, user)), base_url="http://t")


async def _completed_anchor_task(factory, owner):
    """Run the real compare_luminosity_distances tool through the coordinator."""
    async with factory() as db:
        task = await tasks.create_task(db, owner.id, TaskCreate(
            title="Compare published H0 anchors", goal="g", idempotency_key="release-gate-0001"))
        task = await tasks.start_task(db, owner.id, task.id, task.version)
    assert await tasks.run_pending_once(factory) == 1
    async with factory() as db:
        step = await db.scalar(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id))
        return task.id, step.result_job_id


@pytest.mark.asyncio
async def test_released_task_job_is_served_in_full(task_store):
    factory, owner, _ = task_store
    task_id, job_id = await _completed_anchor_task(factory, owner)
    async with _client(factory, owner) as client:
        view = (await client.get(f"/api/research/tasks/{task_id}")).json()
        detail = await client.get(f"/api/jobs/{job_id}")
        body = await client.get(f"/api/jobs/{job_id}/result")
    assert view["text_release"] == "released"
    assert detail.status_code == 200 and detail.json()["result_release"] == "released"
    assert detail.json()["result"]["anchor_comparison"]["target_H0_km_s_Mpc"] == 73.04
    assert detail.json()["args"]["comparison_mode"] == "h0_anchors"
    assert body.status_code == 200 and body.json()["anchor_comparison"]["baseline_H0_km_s_Mpc"] == 67.36


@pytest.mark.asyncio
async def test_withheld_task_job_keeps_metadata_but_not_the_result(task_store):
    factory, owner, other = task_store
    task_id, job_id = await _completed_anchor_task(factory, owner)
    async with factory() as db:
        job = await db.get(ResearchJob, job_id)
        # The attestation no longer verifies (tampering or a rotated key).
        job.attestation = {**job.attestation, "signature": "hmac-sha256:" + "0" * 64}
        await db.commit()
    async with _client(factory, owner) as client:
        view = (await client.get(f"/api/research/tasks/{task_id}")).json()
        gated = await client.get(f"/api/research/tasks/{task_id}/result")
        detail = await client.get(f"/api/jobs/{job_id}")
        body = await client.get(f"/api/jobs/{job_id}/result")
        listed = await client.get("/api/jobs")
    assert view["text_release"] == "withheld" and gated.status_code == 409
    assert detail.status_code == 200
    payload = detail.json()
    # Lifecycle metadata stays visible for the task's "inspect" view.
    assert payload["job_id"] == job_id and payload["status"] == "completed" and payload["tool_name"] == "compare_luminosity_distances"
    assert payload["result"] is None and payload["args"] is None and "result_url" not in payload
    assert payload["result_release"] == "withheld" and "research task" in payload["result_withheld_reason"]
    assert "anchor_comparison" not in detail.text and "tension_sigma" not in detail.text
    assert body.status_code == 409 and "anchor_comparison" not in body.text
    assert listed.status_code == 200 and "anchor_comparison" not in listed.text
    # Owner scoping is unchanged: a foreign caller still sees nothing at all.
    async with _client(factory, other) as client:
        assert (await client.get(f"/api/jobs/{job_id}")).status_code == 404
        assert (await client.get(f"/api/jobs/{job_id}/result")).status_code == 404


@pytest.mark.asyncio
async def test_intermediate_step_jobs_are_released_only_with_the_whole_task(task_store):
    factory, owner, _ = task_store
    async with factory() as db:
        task = await tasks.create_task(db, owner.id, TaskCreate(
            title="DESI BAO study", goal="g", idempotency_key="release-gate-0002",
            workflow="desi_dr2_bao_lcdm", inputs={"dataset": "desi_dr2_bao"}))
        task = await tasks.start_task(db, owner.id, task.id, task.version)
    assert await tasks.run_pending_once(factory, executor=success) == 1
    async with factory() as db:
        first = await db.scalar(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id, ResearchTaskStep.position == 0))
        first_job_id = first.result_job_id
    async with _client(factory, owner) as client:
        pending = await client.get(f"/api/jobs/{first_job_id}")
        pending_body = await client.get(f"/api/jobs/{first_job_id}/result")
    assert pending.status_code == 200 and pending.json()["result_release"] == "pending"
    assert pending.json()["result"] is None and pending_body.status_code == 409
    for _ in range(5):
        await tasks.run_pending_once(factory, executor=success)
    async with factory() as db:
        assert (await db.get(ResearchTask, task.id)).status == "completed"
    async with _client(factory, owner) as client:
        released = await client.get(f"/api/jobs/{first_job_id}")
        released_body = await client.get(f"/api/jobs/{first_job_id}/result")
    assert released.json()["result_release"] == "released" and released.json()["result"]["research_plan"]
    assert released_body.status_code == 200


@pytest.mark.asyncio
async def test_jobs_without_a_task_are_served_exactly_as_before(task_store):
    factory, owner, _ = task_store
    async with factory() as db:
        db.add(ResearchJob(job_id="plain-chat-job", user_id=owner.id, tool_name="fit_cosmology_mcmc", inputs_hash="a",
                           args={"n_steps": 800}, args_replayable=True, status="completed",
                           result={"publication_ready": False, "H0": 67.4}, created_at=datetime.now(timezone.utc)))
        await db.commit()
    async with _client(factory, owner) as client:
        detail = await client.get("/api/jobs/plain-chat-job")
        body = await client.get("/api/jobs/plain-chat-job/result")
    assert detail.status_code == 200
    assert detail.json()["result"] == {"publication_ready": False, "H0": 67.4}
    assert detail.json()["args"] == {"n_steps": 800} and "result_release" not in detail.json()
    assert body.status_code == 200 and body.json()["H0"] == 67.4
