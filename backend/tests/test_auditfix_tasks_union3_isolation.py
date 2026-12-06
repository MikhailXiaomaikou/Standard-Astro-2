"""Audit fix T2/T4: one Union3 task or Audit must not stop the scanner or break task views.

Fixture keys and image identities are test-only (see test_research_tasks_formal).
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.claim_audit_records import ClaimAudit
from app.models.schemas import User
from app.models.task_records import ResearchTask, ResearchTaskEvent, ResearchTaskRecordLink
from app.models.worker_records import WorkerArtifactIssuance
from app.services.research_tasks import coordinator as tasks, formal
from app.services.research_tasks.contracts import PlanCreate, TaskCreate
from tests.test_research_tasks_formal import enable, start_context, task_command
from tests.test_union3_research_loop import _completed_primary_attempt


async def _ok(_claim):
    return {"success": True, "__tool_status__": "PARTIAL", "publication_ready": False,
            "comparison_scope": "published_h0_anchors_only", "value": 67.4}


async def _other_users_anchor_task(db):
    other = User(id=uuid.uuid4(), username="bystander", email="bystander@test.example", password_hash="unused")
    db.add(other)
    await db.commit()
    task = await tasks.create_task(db, other.id, TaskCreate(title="Compare published H0 anchors", goal="g",
                                                            idempotency_key="bystander-key-0001"))
    task = await tasks.start_task(db, other.id, task.id, task.version)
    return task.id


def _simulate_backend_upgrade(monkeypatch):
    real = tasks.runtime_manifest

    def upgraded(workflow):
        manifest = real(workflow)
        manifest["simulated_upgrade"] = "one pinned source file changed"
        return manifest

    monkeypatch.setattr(tasks, "runtime_manifest", upgraded)


@pytest.mark.asyncio
async def test_healthy_union3_and_inline_tasks_are_both_served_by_one_scan(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    formal_task = await start_context(db_session, context)
    anchor_id = await _other_users_anchor_task(db_session)
    factory = async_sessionmaker(db_session.bind, expire_on_commit=False)
    assert await tasks.run_pending_once(factory, executor=_ok) == 1
    async with factory() as db:
        assert (await db.get(ResearchTask, anchor_id)).status == "completed"
        union3 = await db.get(ResearchTask, formal_task.id)
        # Verification ran through the original lane; nothing was withheld by the scanner.
        assert (union3.status, union3.pending_reason) == ("waiting_for_input", "human_review_required")


@pytest.mark.asyncio
async def test_stale_union3_runtime_fails_only_that_task_and_inline_tasks_still_run(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    formal_task = await start_context(db_session, context)  # admitted before the upgrade
    audit_id = context["audit"].id
    _simulate_backend_upgrade(monkeypatch)
    anchor_id = await _other_users_anchor_task(db_session)  # another owner, after the upgrade
    factory = async_sessionmaker(db_session.bind, expire_on_commit=False)
    assert await tasks.run_pending_once(factory, executor=_ok) == 1
    async with factory() as db:
        assert (await db.get(ResearchTask, anchor_id)).status == "completed"
        union3 = await db.get(ResearchTask, formal_task.id)
        assert union3.status == "failed" and union3.pending_reason == "control_integrity_failed"
        assert "integrity check failed" in union3.error and union3.lease_token is None
        kinds = list(await db.scalars(select(ResearchTaskEvent.kind).where(ResearchTaskEvent.task_id == union3.id)))
        assert kinds.count("task.integrity_failed") == 1
        # The original Audit is terminal and withheld, never left RUNNING or SUPPORTED.
        audit = await db.get(ClaimAudit, audit_id)
        assert (audit.lifecycle_status, audit.scientific_verdict) == ("COMPLETED", "WITHHELD")
        assert audit.error_class == "task_control_integrity_failed"
        assert audit.independent_verification_job_id is None and audit.reproduction_ready is False
        view = await tasks.serialize_task(db, union3)
        assert view["status"] == "failed" and "integrity check failed" in view["error"]
        assert view["scientific_summary"]["scientific_verdict"] == "WITHHELD" and view["publication_ready"] is False
    # Later scans are quiet: no exception, no repeated event, no state change.
    for _ in range(2):
        assert await tasks.run_pending_once(factory, executor=_ok) == 0
    async with factory() as db:
        union3 = await db.get(ResearchTask, formal_task.id)
        kinds = list(await db.scalars(select(ResearchTaskEvent.kind).where(ResearchTaskEvent.task_id == union3.id)))
        assert union3.status == "failed" and kinds.count("task.integrity_failed") == 1


@pytest.mark.asyncio
async def test_owner_can_replan_after_a_stale_runtime_failure(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    formal_task = await start_context(db_session, context)
    _simulate_backend_upgrade(monkeypatch)
    factory = async_sessionmaker(db_session.bind, expire_on_commit=False)
    await tasks.run_pending_once(factory, executor=_ok)
    async with factory() as db:
        task = await db.get(ResearchTask, formal_task.id)
        inputs = task_command(context).inputs
        task = await tasks.add_plan(db, task.user_id, task.id, PlanCreate(expected_version=task.version, inputs=inputs))
        task = await tasks.start_task(db, task.user_id, task.id, task.version)
        assert task.status == "queued" and task.current_plan_version == 2
    await tasks.run_pending_once(factory, executor=_ok)
    async with factory() as db:
        task = await db.get(ResearchTask, formal_task.id)
        assert (task.status, task.pending_reason) == ("queued", "waiting_for_worker")
        audits = list(await db.scalars(select(ClaimAudit).order_by(ClaimAudit.created_at)))
        assert len(audits) == 2 and audits[1].supersedes_audit_id == audits[0].id


@pytest.mark.asyncio
async def test_unexpected_error_in_union3_control_recovery_does_not_stop_inline_tasks(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    await start_context(db_session, context)
    anchor_id = await _other_users_anchor_task(db_session)

    async def broken(_session_factory):
        raise RuntimeError("simulated control-lane outage")

    monkeypatch.setattr(formal, "run_existing_control_once", broken)
    factory = async_sessionmaker(db_session.bind, expire_on_commit=False)
    assert await tasks.run_pending_once(factory, executor=_ok) == 1
    async with factory() as db:
        assert (await db.get(ResearchTask, anchor_id)).status == "completed"


async def _verified_managed_audit(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    task = await start_context(db_session, context)
    from app.services import union3_research_loop as loop
    await loop.verify_union3_attempt(db_session, attempt_id=context["attempt"].id)
    await formal.reconcile(db_session, task)
    await db_session.commit()
    objects = context["artifact_objects"]
    import app.storage as storage
    monkeypatch.setattr(storage, "delete_fits_all_versions", lambda key: objects.pop(key, None))
    monkeypatch.setattr(storage, "list_storage_keys", lambda prefix: [])
    # The signed upload URLs issued to the Worker have long expired.
    await db_session.execute(update(WorkerArtifactIssuance).values(expires_at=datetime.now(timezone.utc) - timedelta(days=1)))
    await db_session.commit()
    return context, task


@pytest.mark.asyncio
async def test_deleting_a_task_managed_audit_is_refused_and_views_stay_intact(db_session, monkeypatch):
    from app.api.claim_audits import delete_claim_audit
    context, task = await _verified_managed_audit(db_session, monkeypatch)
    audit_id, owner, owner_id, task_id = context["audit"].id, context["owner"], context["owner"].id, task.id
    with pytest.raises(HTTPException) as refused:
        await delete_claim_audit(str(audit_id), db=db_session, user=owner)
    assert refused.value.status_code == 409 and "research task" in str(refused.value.detail)
    await db_session.rollback()
    assert await db_session.get(ClaimAudit, audit_id) is not None
    links = list(await db_session.scalars(select(ResearchTaskRecordLink).where(ResearchTaskRecordLink.task_id == task_id)))
    assert {link.record_kind for link in links} >= {"audit", "job", "attempt"}
    view = await tasks.serialize_task(db_session, await db_session.get(ResearchTask, task_id))
    assert view["status"] == "waiting_for_input" and view["text_release"] == "released"
    result = await tasks.historical_result(db_session, owner_id, task_id)
    assert result["result"]["scientific_verdict"] == "WITHHELD"


@pytest.mark.asyncio
async def test_unmanaged_audit_is_still_deletable(db_session, monkeypatch):
    from app.api.claim_audits import delete_claim_audit
    context, task = await _verified_managed_audit(db_session, monkeypatch)
    audit_id, owner = context["audit"].id, context["owner"]
    # The same Audit without any task record link is an ordinary owner record.
    for link in list(await db_session.scalars(select(ResearchTaskRecordLink).where(ResearchTaskRecordLink.task_id == task.id))):
        await db_session.delete(link)
    await db_session.commit()
    response = await delete_claim_audit(str(audit_id), db=db_session, user=owner)
    assert response.status_code == 204
    assert await db_session.get(ClaimAudit, audit_id) is None


@pytest.mark.asyncio
async def test_preexisting_dangling_audit_link_is_listed_as_failed_not_409(db_session, monkeypatch):
    context, task = await _verified_managed_audit(db_session, monkeypatch)
    # Rows written before the guard existed: the Audit vanished under its task.
    audit = await db_session.get(ClaimAudit, context["audit"].id)
    audit.independent_verification_job_id = None
    await db_session.flush()
    await db_session.delete(audit)
    await db_session.commit()
    row = await db_session.get(ResearchTask, task.id)
    view = await tasks.serialize_task(db_session, row, detailed=False)
    assert view["status"] == "failed" and view["text_release"] == "withheld"
    assert "missing" in view["error"] and view["linked_records"] == []
    with pytest.raises(tasks.TaskError):
        await tasks.historical_result(db_session, context["owner"].id, task.id)
