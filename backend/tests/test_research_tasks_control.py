"""Durable control admission and original-receipt recovery regressions."""
import asyncio
import copy
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.models.task_records import ResearchTask, ResearchTaskRecordLink
from app.services import union3_research_loop as loop
from app.services.research_tasks import control, coordinator as tasks
from tests.test_research_tasks import task_store as task_store
from tests.test_research_tasks_formal import enable, start_context
from tests.test_union3_research_loop import _completed_primary_attempt, _approve


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["verification", "finalization"])
async def test_committed_source_recovers_lost_control_ack_without_recomputation(db_session, monkeypatch, phase):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    task = await start_context(db_session, context)
    if phase == "finalization":
        await loop.verify_union3_attempt(db_session, attempt_id=context["attempt"].id)
        await _approve(context, db_session)
        objects = context["artifact_objects"]
        monkeypatch.setattr(loop, "upload_fits", lambda key, data: objects.__setitem__(key, bytes(data)) or key)
        monkeypatch.setattr(loop, "download_fits", lambda key: objects[key])
        monkeypatch.setattr(loop, "delete_fits_all_versions", objects.pop)
    original, finish = loop.verify_union3_primary_result, control._finish
    calls = []

    def counted(result):
        calls.append(True)
        return original(result)

    async def lost_ack(*args, **kwargs):
        raise RuntimeError("Control ACK was lost after original source commit")

    monkeypatch.setattr(loop, "verify_union3_primary_result", counted)
    monkeypatch.setattr(control, "_finish", lost_ack)
    with pytest.raises(RuntimeError, match="ACK was lost"):
        if phase == "verification":
            await loop.verify_union3_attempt(db_session, attempt_id=context["attempt"].id)
        else:
            await loop.finalize_union3_audit(db_session, audit_id=context["audit"].id)
    await db_session.refresh(task)
    assert task.budget_usage["control_inflight"]["receipt"]["kind"] == ("job" if phase == "verification" else "evidence_pack")
    assert task.lease_token
    before_calls = len(calls)
    monkeypatch.setattr(control, "_finish", finish)
    # Reconciliation must prefer the committed receipt even after its original
    # control lease elapsed; the original commit passed its live lease fence.
    future = tasks.now() + timedelta(hours=1)
    monkeypatch.setattr(tasks, "now", lambda: future)
    await control.recover_control_leases(db_session)
    await db_session.refresh(task)
    usage = copy.deepcopy(task.budget_usage)
    assert task.lease_token is None and "control_inflight" not in usage
    assert task.status == ("waiting_for_input" if phase == "verification" else "completed")
    assert usage[phase + "_attempts"] == 1
    await control.recover_control_leases(db_session)
    await db_session.refresh(task)
    assert task.budget_usage == usage and len(calls) == before_calls


@pytest.mark.asyncio
async def test_control_backoff_is_cumulative_and_stops_after_original_six_attempts(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    task = await start_context(db_session, context)
    attempt_id = context["attempt"].id
    calls = []

    def unavailable(_):
        calls.append(True)
        raise RuntimeError("temporary verifier outage")

    monkeypatch.setattr(loop, "verify_union3_primary_result", unavailable)
    for attempt in range(6):
        with pytest.raises(loop.Union3ResearchLoopError):
            await loop.verify_union3_attempt(db_session, attempt_id=attempt_id)
        await db_session.rollback()
        await db_session.refresh(task)
        assert task.budget_usage["verification_attempts"] == attempt + 1
        if attempt < 5:
            retry_at = control._utc(task.budget_usage["control_state"]["verification"]["next_attempt_at"])
            assert (retry_at - tasks.now()).total_seconds() == pytest.approx(15 * 2 ** attempt, abs=1)
            with pytest.raises(control.ControlDeferred, match="scheduled time"):
                await loop.verify_union3_attempt(db_session, attempt_id=attempt_id)
            await db_session.rollback()
            monkeypatch.setattr(tasks, "now", lambda stamp=retry_at + timedelta(seconds=1): stamp)
    assert len(calls) == 6
    assert task.status == "failed" and task.pending_reason == "control_budget_exhausted"
    with pytest.raises(control.ControlDeferred):
        await loop.verify_union3_attempt(db_session, attempt_id=attempt_id)
    assert len(calls) == 6


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["protocol", "plan"])
async def test_public_control_rejects_unknown_or_historical_plan_without_spending(db_session, monkeypatch, change):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    task = await start_context(db_session, context)
    if change == "protocol":
        task.execution_protocol = "future-task/99"
    else:
        task.current_plan_version += 1
    await db_session.commit()
    original_usage = copy.deepcopy(task.budget_usage)
    for operation in (lambda: loop.verify_union3_attempt(db_session, attempt_id=context["attempt"].id),
                      lambda: loop.finalize_union3_audit(db_session, audit_id=context["audit"].id)):
        with pytest.raises(control.ControlDeferred):
            await operation()
    await db_session.refresh(task)
    assert task.budget_usage == original_usage and task.lease_token is None


@pytest.mark.asyncio
async def test_control_lease_expiry_rejects_late_commit_and_retains_primary_budget(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    task = await start_context(db_session, context)
    task.budget_usage = {**task.budget_usage, "attempts": task.budget_limits["max_attempts"]}
    await db_session.commit()
    claim = await control._admit(db_session, task.id, "verification", context["audit"].id, context["attempt"].id)
    db_session.info["research_task_control_claim"] = claim
    future = tasks.now() + timedelta(seconds=claim["timeout"] + 1)
    monkeypatch.setattr(tasks, "now", lambda: future)
    with pytest.raises(control.ControlDeferred, match="admission expired"):
        await control.validate_before_commit(db_session)
    db_session.info.clear()
    await control.recover_control_leases(db_session)
    assert task.status == "failed" and task.stop_confirmed is False
    public = await tasks.serialize_task(db_session, task)
    assert public["can_retry"] is True
    assert public["budget"]["usage"]["control_time_unconfirmed"] is True
    assert not {"control_inflight", "control_state", "control_interrupted_phase"} & public["budget"]["usage"].keys()
    before = task.budget_usage["control_elapsed_seconds"]
    await control.recover_control_leases(db_session)
    assert task.budget_usage["control_elapsed_seconds"] == before
    await tasks.retry_task(db_session, task.user_id, task.id, task.version)
    await tasks.cancel_task(db_session, task.user_id, task.id, task.version)
    assert task.stop_confirmed is False


@pytest.mark.asyncio
async def test_control_admission_rechecks_plan_under_owner_lock_and_hides_lease(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    task = await start_context(db_session, context)
    claim = await control._admit(db_session, task.id, "verification", context["audit"].id, context["attempt"].id)
    view = await tasks.serialize_task(db_session, task)
    assert "control_inflight" not in view["budget"]["usage"]
    assert claim["token"] not in str(view)
    link = await db_session.scalar(select(ResearchTaskRecordLink).where(ResearchTaskRecordLink.task_id == task.id,
        ResearchTaskRecordLink.record_kind == "audit"))
    link.plan_version = 99
    await db_session.commit()
    with pytest.raises(control.ControlDeferred, match="Historical"):
        await control._admit(db_session, task.id, "verification", context["audit"].id, context["attempt"].id)
    assert task.budget_usage["verification_attempts"] == 1
    db_session.info["research_task_control_claim"] = claim
    task.current_plan_version = 2
    await db_session.commit()
    with pytest.raises(control.ControlDeferred):
        await control.validate_before_commit(db_session)
    db_session.info.clear()


@pytest.mark.asyncio
async def test_two_control_callers_allocate_only_one_persistent_attempt(task_store, monkeypatch):
    enable(monkeypatch)
    factory, _, _ = task_store
    async with factory() as db:
        context = await _completed_primary_attempt(db, monkeypatch)
        task = await start_context(db, context)
        task_id, audit_id, attempt_id = task.id, context["audit"].id, context["attempt"].id

    async def admit():
        async with factory() as db:
            try:
                return await control._admit(db, task_id, "verification", audit_id, attempt_id)
            except (control.ControlDeferred, tasks.TaskError) as exc:
                await db.rollback()
                return exc

    outcomes = await asyncio.gather(admit(), admit())
    assert sum(isinstance(value, dict) for value in outcomes) == 1
    async with factory() as db:
        task = await db.get(ResearchTask, task_id)
        assert task.budget_usage["verification_attempts"] == 1 and task.lease_token


@pytest.mark.asyncio
async def test_waiting_for_human_review_does_not_recompute_or_spend_control_budget(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    task = await start_context(db_session, context)
    await loop.verify_union3_attempt(db_session, attempt_id=context["attempt"].id)
    audit_id = context["audit"].id

    def unexpected(_):
        pytest.fail("Waiting for human input cannot trigger numerical verification")

    monkeypatch.setattr(loop, "verify_union3_primary_result", unexpected)
    for _ in range(2):
        with pytest.raises(loop.Union3ResearchLoopError, match="independent review"):
            await loop.finalize_union3_audit(db_session, audit_id=audit_id)
        await db_session.rollback()
    await db_session.refresh(task)
    assert task.status == "waiting_for_input" and task.budget_usage["finalization_attempts"] == 0


@pytest.mark.asyncio
async def test_finalization_original_refusal_finishes_with_withheld_step(db_session, monkeypatch):
    from app.config import settings
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    task = await start_context(db_session, context)
    await loop.verify_union3_attempt(db_session, attempt_id=context["attempt"].id)
    await _approve(context, db_session)
    private_key = settings.evidence_v2_signing_private_key
    monkeypatch.setattr(settings, "evidence_v2_signing_private_key", "")
    audit_id = context["audit"].id
    with pytest.raises(loop.Union3ResearchLoopError, match="signing is unavailable"):
        await loop.finalize_union3_audit(db_session, audit_id=audit_id)
    await db_session.refresh(task)
    view = await tasks.serialize_task(db_session, task)
    assert view["status"] == "completed" and view["pending_reason"] == "control_finalization_withheld"
    assert next(step for step in view["steps"] if step["key"] == "review_and_pack")["status"] == "withheld"
    assert view["scientific_summary"]["scientific_verdict"] == "WITHHELD"
    assert view["can_retry"] is True
    # Restoring the required capability allows an explicit control-only retry;
    # the original primary attempt is neither reset nor silently recomputed.
    monkeypatch.setattr(settings, "evidence_v2_signing_private_key", private_key)
    objects = context["artifact_objects"]
    monkeypatch.setattr(loop, "upload_fits", lambda key, data: objects.__setitem__(key, bytes(data)) or key)
    monkeypatch.setattr(loop, "download_fits", lambda key: objects[key])
    monkeypatch.setattr(loop, "delete_fits_all_versions", objects.pop)
    before_primary = task.budget_usage["attempts"]
    await tasks.retry_task(db_session, task.user_id, task.id, task.version)
    await loop.finalize_union3_audit(db_session, audit_id=audit_id)
    await db_session.refresh(task)
    assert task.status == "completed" and task.budget_usage["finalization_attempts"] == 2
    assert task.budget_usage["attempts"] == before_primary


@pytest.mark.asyncio
async def test_cancelled_control_rejects_late_original_receipt(db_session, monkeypatch):
    enable(monkeypatch)
    context = await _completed_primary_attempt(db_session, monkeypatch)
    task = await start_context(db_session, context)
    claim = await control._admit(db_session, task.id, "verification", context["audit"].id, context["attempt"].id)
    await tasks.cancel_task(db_session, task.user_id, task.id, task.version)
    db_session.info["research_task_control_claim"] = claim
    with pytest.raises(control.ControlDeferred):
        await control.validate_before_commit(db_session, receipt={"kind": "job", "id": "unaccepted"})
    db_session.info.clear()
    assert "receipt" not in task.budget_usage["control_inflight"]
    future = tasks.now() + timedelta(seconds=claim["timeout"] + 1)
    monkeypatch.setattr(tasks, "now", lambda: future)
    await control.recover_control_leases(db_session)
    assert task.status == "cancelled" and task.stop_confirmed is False
