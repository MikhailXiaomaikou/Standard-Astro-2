"""Formal adapter contract tests using existing signed protocol fixtures.

Test keys/image identities are fixture-only. These do not count as a real
deployed Worker, independent-human review or production Evidence Pack run.
"""
import uuid
from datetime import timedelta
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import settings
from app.models.schemas import User
from app.models.claim_audit_records import ClaimAudit
from app.models.research_records import ResearchJob
from app.models.task_records import ResearchTask, ResearchTaskEvent, ResearchTaskExecutionRef
from app.models.worker_records import ScienceExecutionAttempt, WorkerNode
from app.services.research_tasks import coordinator as tasks, formal
from app.services.research_tasks.contracts import TaskCreate
from app.services.research_workspace_service import create_workspace, ingest_union3_source
from app.services.union3_reader import UNION3_ARXIV_ID, UNION3_SOURCE_PROFILE_KEY
from app.services.union3_research_loop import retry_union3_reproduction_audit, Union3ResearchLoopError, verify_union3_attempt, finalize_union3_audit
from app.services.worker_protocol import lease_next_task, acknowledge_cancel, complete_attempt, WorkerProtocolError
from tests.test_union3_research_loop import FIXTURE, _completed_primary_attempt, _approve, _raw_private_key
from tests.union3_source_test_support import registered_union3_snapshot


def enable(monkeypatch):
    for field in ("research_tasks_enabled", "research_tasks_record_enabled", "research_tasks_execution_enabled",
                  "research_tasks_intake_enabled", "research_tasks_union3_enabled", "claim_audit_enabled",
                  "research_workspace_enabled", "arxiv_reader_enabled", "union3_reproduction_enabled",
                  "evidence_pack_v2_enabled", "local_science_worker_enabled"):
        monkeypatch.setattr(settings, field, True)


def task_command(context):
    return TaskCreate(title="Registered Union3 interval reproduction", goal="Reproduce the published interval under the registered limits",
        workflow="union3_registered", workspace_id=context["workspace"].id, idempotency_key="formal-task-key-01",
        inputs={"source_document_id": str(context["source"].id), "candidate_id": context["candidate"]["candidate_id"],
                "workflow_key": "union3_flat_lcdm_sn_only_v1"})


async def fresh_context(db, monkeypatch):
    enable(monkeypatch)
    owner = User(id=uuid.uuid4(), username="task-formal-owner", email="formal-task@test.example", password_hash="unused")
    db.add(owner)
    await db.commit()
    workspace = await create_workspace(db, user_id=owner.id, title="Task formal fixture")
    source, extraction = await ingest_union3_source(db, user_id=owner.id, workspace_id=workspace.id,
        source_profile_key=UNION3_SOURCE_PROFILE_KEY, identifier=UNION3_ARXIV_ID,
        trusted_snapshot=registered_union3_snapshot(FIXTURE.read_text()))
    return {"owner": owner, "workspace": workspace, "source": source, "candidate": extraction.extraction_payload["candidates"][0]}


async def start_context(db, context):
    task = await tasks.create_task(db, context["owner"].id, task_command(context))
    await tasks.start_task(db, task.user_id, task.id, task.version)
    await formal.reconcile(db, task)
    await db.commit()
    return task


@pytest.mark.asyncio
async def test_formal_disabled_saves_owned_draft_and_explains_capability(db_session, monkeypatch):
    context = await fresh_context(db_session, monkeypatch)
    monkeypatch.setattr(settings, "research_tasks_union3_enabled", False)
    task = await tasks.create_task(db_session, context["owner"].id, task_command(context))
    view = await tasks.serialize_task(db_session, task)
    assert view["can_start"] is False
    assert view["pending_reason"] == "union3_execution_disabled"
    with pytest.raises(tasks.TaskError, match="Union3 task execution is disabled"):
        await tasks.start_task(db_session, task.user_id, task.id, task.version)
    assert list(await db_session.scalars(select(ResearchJob))) == []


@pytest.mark.asyncio
async def test_formal_submission_uses_original_job_and_waits_for_worker(db_session, monkeypatch):
    context = await fresh_context(db_session, monkeypatch)
    task = await start_context(db_session, context)
    audit = await formal.current_audit(db_session, task)
    job = await db_session.get(ResearchJob, audit.child_job_ids[0])
    assert task.status == "queued" and task.pending_reason == "waiting_for_worker"
    assert job.background_backend == "https_worker" and job.status == "QUEUED"
    assert job.workflow_id == "union3_flat_lcdm_sn_only_v1"
    assert "_task_execution_binding" not in job.args  # existing signed input contract is intact
    assert list(await db_session.scalars(select(ScienceExecutionAttempt))) == []
    assert task.budget_usage["attempts"] == 0
    await formal.reconcile(db_session, task)
    await db_session.commit()
    assert len(list(await db_session.scalars(select(ClaimAudit)))) == 1
    await tasks.cancel_task(db_session, task.user_id, task.id, task.version)
    await db_session.refresh(audit)
    assert audit.lifecycle_status == "CANCELLED"
    assert task.status == "cancelled" and task.stop_confirmed


@pytest.mark.asyncio
async def test_formal_reuses_attempts_withheld_and_original_pack_gate(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    task = await start_context(db_session, context)
    refs = list(await db_session.scalars(select(ResearchTaskExecutionRef)))
    assert len(refs) == 1 and refs[0].science_attempt_id == context["attempt"].id
    assert refs[0].lease_token == context["attempt"].lease_id
    await verify_union3_attempt(db_session, attempt_id=context["attempt"].id)
    await formal.reconcile(db_session, task)
    await db_session.commit()
    view = await tasks.serialize_task(db_session, task)
    assert view["status"] == "waiting_for_input"
    assert view["scientific_summary"]["scientific_verdict"] == "WITHHELD"
    assert view["text_release"] == "released"
    assert view["publication_ready"] is False
    result = await tasks.historical_result(db_session, task.user_id, task.id)
    assert result["result"]["scientific_verdict"] == "WITHHELD" and result["new_turn_claim_trust"] is False
    with pytest.raises(Union3ResearchLoopError, match="independent review"):
        await finalize_union3_audit(db_session, audit_id=context["audit"].id)
    await _approve(context, db_session)
    from app.services import union3_research_loop as loop
    objects = context["artifact_objects"]
    monkeypatch.setattr(loop, "upload_fits", lambda key, data: objects.__setitem__(key, bytes(data)) or key)
    monkeypatch.setattr(loop, "download_fits", lambda key: objects[key])
    monkeypatch.setattr(loop, "delete_fits_all_versions", objects.pop)
    await finalize_union3_audit(db_session, audit_id=context["audit"].id)
    await formal.reconcile(db_session, task)
    await db_session.commit()
    view = await tasks.serialize_task(db_session, task)
    assert view["status"] == "completed"
    assert view["scientific_summary"]["scientific_verdict"] == "SUPPORTED"
    assert view["scientific_summary"]["reproduction_ready"] is True
    assert view["publication_ready"] is False
    assert any(link["kind"] == "evidence_pack" and link["url"].endswith("/download") for link in view["linked_records"])


@pytest.mark.asyncio
async def test_formal_retry_reuses_job_new_attempt_and_cannot_bypass_budget(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    audit, job = context["audit"], context["primary_job"]
    audit.lifecycle_status, audit.scientific_verdict = "FAILED_RETRYABLE", None
    job.status, job.current_attempt_id, job.result = "FAILED", None, None
    await db_session.commit()
    task = await start_context(db_session, context)
    with pytest.raises(Union3ResearchLoopError) as error:
        await retry_union3_reproduction_audit(db_session, audit_id=audit.id, user_id=task.user_id)
    assert error.value.code == "task_command_required"
    await tasks.retry_task(db_session, task.user_id, task.id, task.version)
    node = await db_session.get(WorkerNode, context["attempt"].worker_node_id)
    next_attempt = await lease_next_task(db_session, node=node, private_key=_raw_private_key(context["task_key"]),
        key_id="worker-task-v1", release_commit="3" * 40, image_digest="sha256:" + "2" * 64)
    assert next_attempt.job_id == job.job_id and next_attempt.attempt_number == 2
    await formal.reconcile(db_session, task)
    await db_session.commit()
    refs = list(await db_session.scalars(select(ResearchTaskExecutionRef).order_by(ResearchTaskExecutionRef.attempt)))
    assert len(refs) == 2 and refs[1].previous_execution_ref_id == refs[0].id
    assert task.budget_usage["attempts"] == 2
    events = list(await db_session.scalars(select(ResearchTaskEvent).where(ResearchTaskEvent.task_id == task.id).order_by(ResearchTaskEvent.seq)))
    assert [row.seq for row in events] == list(range(1, len(events) + 1))


@pytest.mark.asyncio
async def test_lost_notification_persists_original_verifier_refusal(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    task = await start_context(db_session, context)
    job = context["primary_job"]
    job.args = {**job.args, "normalized_inputs": {"changed_after_signed_execution": True}}
    await db_session.commit()
    await formal.run_existing_control_once(async_sessionmaker(db_session.bind, expire_on_commit=False))
    await db_session.refresh(context["audit"])
    assert context["audit"].lifecycle_status == "COMPLETED"
    assert context["audit"].scientific_verdict == "WITHHELD"
    assert context["audit"].error_class
    await db_session.refresh(task)
    await formal.reconcile(db_session, task)
    await db_session.commit()
    assert task.status == "completed"
    assert (await tasks.historical_result(db_session, task.user_id, task.id))["publication_ready"] is False


@pytest.mark.asyncio
async def test_formal_audit_and_task_events_rollback_together(db_session, monkeypatch):
    context = await fresh_context(db_session, monkeypatch)
    task = await tasks.create_task(db_session, context["owner"].id, task_command(context))
    await tasks.start_task(db_session, task.user_id, task.id, task.version)
    task_id = task.id
    await formal.submit(db_session, task)
    assert list(await db_session.scalars(select(ClaimAudit)))
    await db_session.rollback()
    assert list(await db_session.scalars(select(ClaimAudit))) == []
    assert list(await db_session.scalars(select(ResearchJob))) == []
    task = await db_session.get(ResearchTask, task_id)
    assert task.status == "queued"
    assert [event.kind for event in await db_session.scalars(select(ResearchTaskEvent).order_by(ResearchTaskEvent.seq))] == ["task.created", "task.queued"]


@pytest.mark.asyncio
async def test_running_formal_cancel_waits_for_original_worker_ack(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    attempt, job, audit = context["attempt"], context["primary_job"], context["audit"]
    # Recreate an in-flight signed lease, without creating a task-owned Worker.
    attempt.status, attempt.completed_at, attempt.result = "RUNNING", None, None
    job.status, job.completed_at, job.result = "RUNNING", None, None
    await db_session.commit()
    task = await start_context(db_session, context)
    await tasks.cancel_task(db_session, task.user_id, task.id, task.version)
    assert task.status == "cancel_requested" and not task.stop_confirmed
    node = await db_session.get(WorkerNode, attempt.worker_node_id)
    with pytest.raises(WorkerProtocolError):
        await complete_attempt(db_session, node=node, attempt_id=attempt.id, lease_id=attempt.lease_id,
            result={"success": True}, claimed_result_hash=None, diagnostics={}, artifact_manifest=[])
    await acknowledge_cancel(db_session, node=node, attempt_id=attempt.id, lease_id=attempt.lease_id)
    await formal.reconcile(db_session, task)
    await db_session.commit()
    assert task.status == "cancelled" and task.stop_confirmed
    assert audit.scientific_verdict is None


@pytest.mark.asyncio
async def test_formal_worker_admission_enforces_task_limit(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    task = await start_context(db_session, context)
    audit, job = context["audit"], context["primary_job"]
    audit.lifecycle_status, job.status = "QUEUED", "QUEUED"
    task.status = "queued"
    task.budget_limits = {**task.budget_limits, "max_attempts": 1}
    await db_session.commit()
    node = await db_session.get(WorkerNode, context["attempt"].worker_node_id)
    attempt = await lease_next_task(db_session, node=node, private_key=_raw_private_key(context["task_key"]),
        key_id="worker-task-v1", release_commit="3" * 40, image_digest="sha256:" + "2" * 64)
    assert attempt is None
    assert len(list(await db_session.scalars(select(ScienceExecutionAttempt)))) == 1
    await db_session.refresh(task)
    assert task.status == "failed" and task.pending_reason == "task_budget_exhausted"
    assert audit.scientific_verdict is None


@pytest.mark.asyncio
async def test_unknown_protocol_control_scanner_does_not_verify_or_finalize(db_session, monkeypatch):
    from unittest.mock import AsyncMock
    from app.services import union3_research_loop as loop
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    task = await start_context(db_session, context)
    task.execution_protocol = "standard-astro-task/future"
    await db_session.commit()
    verify, finalize = AsyncMock(), AsyncMock()
    monkeypatch.setattr(loop, "verify_union3_attempt", verify)
    monkeypatch.setattr(loop, "finalize_union3_audit", finalize)
    await formal.run_existing_control_once(async_sessionmaker(db_session.bind, expire_on_commit=False))
    verify.assert_not_awaited()
    finalize.assert_not_awaited()
    assert context["audit"].scientific_verdict is None


@pytest.mark.asyncio
async def test_expired_cancelled_worker_lease_keeps_stop_unconfirmed(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    attempt, job = context["attempt"], context["primary_job"]
    attempt.status, attempt.completed_at, attempt.result = "RUNNING", None, None
    attempt.lease_expires_at = tasks.now() - timedelta(seconds=1)
    job.status, job.completed_at, job.result = "RUNNING", None, None
    await db_session.commit()
    task = await start_context(db_session, context)
    await tasks.cancel_task(db_session, task.user_id, task.id, task.version)
    await formal.reconcile(db_session, task)
    await db_session.commit()
    assert task.status == "cancelled" and task.stop_confirmed is False
    assert attempt.status == "RUNNING"  # original Worker reconciler owns its grace period


@pytest.mark.asyncio
async def test_transient_control_failure_has_durable_backoff(db_session, monkeypatch):
    from app.services import union3_research_loop as loop
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    task = await start_context(db_session, context)
    calls = []
    def unavailable(_):
        calls.append(True)
        raise RuntimeError("Verifier infrastructure unavailable")
    monkeypatch.setattr(loop, "verify_union3_primary_result", unavailable)
    attempt_id = context["attempt"].id
    for _ in range(2):
        with pytest.raises(Union3ResearchLoopError):
            await verify_union3_attempt(db_session, attempt_id=attempt_id)
        await db_session.rollback()
    assert len(calls) == 1  # immediate queue/scanner duplicate must not recompute
    await db_session.refresh(task)
    assert task.budget_usage["verification_attempts"] == 1
    assert task.budget_usage["control_elapsed_seconds"] >= 0
