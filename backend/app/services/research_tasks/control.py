"""Durable admission for managed Union3 verification and finalization.

Celery, its reconciler and the task scanner call the same original services.
This ledger prevents those delivery paths from independently spending retries.
It does not implement a scientific calculation or a scientific verdict.
"""
from __future__ import annotations

import asyncio
import copy
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models.task_records import ResearchTask, ResearchTaskRecordLink
from app.services.research_tasks.budgets import SUPPORTED_EXECUTION_PROTOCOLS, managed_task_for_audit
from app.services.union3_research_loop import Union3ResearchLoopError

MAX_CONTROL_ATTEMPTS = 6  # original Celery max_retries=5 plus the initial call


class ControlDeferred(Union3ResearchLoopError):
    def __init__(self, code, message):
        super().__init__(code, message, status_code=503)


def _utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _usage_after(task, inflight, finished_at, *, estimate=False):
    usage = copy.deepcopy(task.budget_usage or {})
    end = min(finished_at, _utc(inflight["expires_at"])) if estimate else finished_at
    elapsed = max(0.0, (end - _utc(inflight["started_at"])).total_seconds())
    usage["control_elapsed_seconds"] = round(usage.get("control_elapsed_seconds", 0.0) + elapsed, 3)
    usage["elapsed_seconds"] = round(usage.get("primary_elapsed_seconds", 0.0) + usage["control_elapsed_seconds"], 3)
    if estimate:
        usage["control_time_unconfirmed"] = True
    usage.pop("control_inflight", None)
    return usage


async def validate_before_commit(db, *, receipt=None):
    """Original scientific services call this immediately before durable writes."""
    claim = db.info.get("research_task_control_claim")
    if claim is None:
        return
    from app.services.research_tasks.coordinator import now
    task = await db.scalar(select(ResearchTask).where(ResearchTask.id == claim["task_id"]).execution_options(populate_existing=True))
    if (task is None or task.user_id != claim["owner_id"] or task.execution_protocol not in SUPPORTED_EXECUTION_PROTOCOLS
            or task.current_plan_version != claim["plan_version"]
            or task.lease_token != claim["token"] or task.status not in {"running", "queued", "waiting_for_input"}
            or task.lease_expires_at is None or _utc(task.lease_expires_at) <= now()):
        raise ControlDeferred("task_control_lease_lost", "Control result arrived after its task admission expired or stopped")
    if receipt is not None:
        # This private acknowledgement commits atomically with the original
        # receipt. It identifies an admitted write; it grants no science trust.
        usage = copy.deepcopy(task.budget_usage or {})
        usage["control_inflight"]["receipt"] = {**receipt, "accepted_at": now().isoformat()}
        task.budget_usage = usage
        await db.flush()


async def _bound_audit(db, task, audit_id):
    from app.models.claim_audit_records import ClaimAudit
    from app.services.research_tasks.formal import validate_audit_link
    link = await db.scalar(select(ResearchTaskRecordLink).where(ResearchTaskRecordLink.task_id == task.id,
        ResearchTaskRecordLink.record_kind == "audit", ResearchTaskRecordLink.record_id == str(audit_id)))
    if link is None or link.plan_version != task.current_plan_version:
        raise ControlDeferred("task_control_historical_plan", "Historical task plans are read-only and cannot receive delayed execution")
    audit = await db.scalar(select(ClaimAudit).where(ClaimAudit.id == audit_id).execution_options(populate_existing=True))
    if audit is None or audit.user_id != task.user_id or audit.workspace_id != task.workspace_id:
        raise ControlDeferred("task_control_binding_invalid", "The original Audit no longer belongs to this task")
    await validate_audit_link(db, task, audit, link.plan_version)
    return audit


async def _recover_committed(db, task, inflight):
    """A committed, bound original receipt wins over a lost control ACK.

    Read paths still check all original source, artifact and signature bindings.
    Worker self-reports alone can never complete a control attempt.
    """
    from app.models.claim_audit_records import EvidencePack
    from app.models.research_records import ResearchJob
    from app.services.union3_research_loop import _verify_union3_attempt, _finalize_union3_audit
    audit = await _bound_audit(db, task, uuid.UUID(inflight["audit_id"]))
    phase = inflight["phase"]
    marker = inflight.get("receipt") or {}
    accepted_at = marker.get("accepted_at")
    if accepted_at is None or not (_utc(inflight["started_at"]) <= _utc(accepted_at) <= _utc(inflight["expires_at"])):
        return False
    outcome = "completed"
    if phase == "verification" and audit.independent_verification_job_id:
        receipt = await db.get(ResearchJob, audit.independent_verification_job_id)
        if (receipt is None or marker.get("kind") != "job" or marker.get("id") != receipt.job_id
                or (receipt.args or {}).get("attempt_id") != inflight.get("source_attempt_id")):
            return False
        await _verify_union3_attempt(db, attempt_id=uuid.UUID(inflight["source_attempt_id"]), read_only=True)
    elif phase == "verification" and marker.get("kind") == "audit_refusal":
        from app.models.worker_records import ScienceExecutionAttempt
        attempt = await db.get(ScienceExecutionAttempt, uuid.UUID(inflight["source_attempt_id"]))
        job = await db.get(ResearchJob, attempt.job_id) if attempt else None
        if (marker.get("id") != str(audit.id) or audit.lifecycle_status != "COMPLETED" or audit.scientific_verdict != "WITHHELD"
                or audit.machine_support_eligible or audit.reproduction_ready or audit.publication_ready
                or audit.error_class != marker.get("error_class") or attempt is None or attempt.audit_id != audit.id
                or attempt.status != "SUCCEEDED" or job is None or job.current_attempt_id != attempt.id):
            return False
        outcome = "withheld"
    elif phase == "finalization" and audit.reproduction_ready:
        receipt = await db.scalar(select(EvidencePack).where(EvidencePack.audit_id == audit.id, EvidencePack.status == "FINALIZED"))
        if receipt is None or marker.get("kind") != "evidence_pack" or marker.get("id") != str(receipt.id):
            return False
        await _finalize_union3_audit(db, audit_id=audit.id, read_only=True)
    else:
        return False
    claim = {"task_id": task.id, "owner_id": task.user_id, "token": inflight["token"],
             "plan_version": inflight["plan_version"], "inflight": inflight}
    await _finish(db, claim, outcome=outcome, finished_at=_utc(accepted_at))
    return True


async def recover_control_leases(db):
    from app.services.research_tasks.coordinator import _lock_active_owner, _transition, now, TaskError
    ids = list(await db.scalars(select(ResearchTask.id).where(ResearchTask.mode == "execute",
        ResearchTask.execution_protocol.in_(SUPPORTED_EXECUTION_PROTOCOLS), ResearchTask.workflow == "union3_registered",
        ResearchTask.lease_token.is_not(None))))
    for task_id in ids:
        task = await db.get(ResearchTask, task_id)
        if task is None or not await _lock_active_owner(db, task.user_id):
            continue
        await db.refresh(task)
        inflight = (task.budget_usage or {}).get("control_inflight")
        if (not inflight or task.lease_token != inflight.get("token")
                or task.current_plan_version != inflight.get("plan_version")):
            continue
        if task.status not in {"cancel_requested", "cancelled", "failed"}:
            try:
                if await _recover_committed(db, task, inflight):
                    continue
            except (Union3ResearchLoopError, TaskError, ValueError):
                # An invalid artifact/receipt is never a successful recovery.
                pass
        if _utc(task.lease_expires_at) > now():
            continue
        usage = _usage_after(task, inflight, now(), estimate=True)
        usage["control_interrupted_phase"] = inflight["phase"]
        cancelled = task.status in {"cancel_requested", "cancelled"}
        await _transition(db, task, task.version, "control.interrupted", budget_usage=usage,
            status="cancelled" if cancelled else "failed", lease_token=None, lease_expires_at=None, stop_confirmed=False,
            pending_reason="control_interrupted", error="Control lease expired; physical stop is unconfirmed",
            payload={"phase": inflight["phase"], "attempt": inflight["attempt"], "elapsed_time_estimated": True})
        await db.commit()


async def _refuse_admission(db, task_id, phase, attempt_id, exc):
    """End control execution for a plan whose stored integrity no longer verifies.

    A changed runtime, plan or Audit binding cannot be repaired by another
    delivery. Raising the bare integrity error on every delivery used to end
    the task scanner for every other owner; the refusal is recorded once here
    and reported as a deferral the existing callers already handle.
    """
    from app.services.research_tasks.coordinator import TaskError, _lock_active_owner, _transition
    await db.rollback()
    if exc.message.startswith("Task changed;"):
        raise ControlDeferred("task_control_conflict", "The task changed during control admission; a later delivery retries") from exc
    if phase == "verification" and attempt_id is not None:
        # The original Audit becomes terminal too (WITHHELD, never SUPPORTED):
        # an unverifiable attempt left RUNNING would block a new plan and
        # keep one of the owner's active-audit slots forever.
        from app.services.union3_research_loop import mark_union3_verification_withheld
        await mark_union3_verification_withheld(db, attempt_id=attempt_id, code="task_control_integrity_failed")
    try:
        task = await db.get(ResearchTask, task_id)
        if task is not None and await _lock_active_owner(db, task.user_id):
            await db.refresh(task)
            if task.status in {"queued", "running", "waiting_for_input"} and not task.lease_token:
                await _transition(db, task, task.version, "task.integrity_failed", status="failed",
                    pending_reason="control_integrity_failed", error=exc.message, payload={"phase": phase})
                await db.commit()
    except TaskError:
        await db.rollback()
    raise ControlDeferred("task_control_integrity_failed", exc.message) from exc


async def _admit(db, task_id, phase, audit_id, attempt_id=None):
    from app.services.research_tasks.coordinator import _lock_active_owner, _transition, now
    task = await db.get(ResearchTask, task_id)
    if task is None or not await _lock_active_owner(db, task.user_id):
        raise ControlDeferred("task_control_owner_inactive", "The task owner is not active")
    await db.refresh(task)
    if task.execution_protocol not in SUPPORTED_EXECUTION_PROTOCOLS:
        raise ControlDeferred("task_control_protocol_unavailable", "This control stage requires its matching task coordinator")
    if task.status not in {"queued", "running", "waiting_for_input"}:
        raise ControlDeferred("task_control_stopped", "The task no longer accepts control execution")
    await _bound_audit(db, task, audit_id)
    from app.services.research_tasks.coordinator import _current_step, _validate_plan
    await _validate_plan(db, task, await _current_step(db, task))
    if task.lease_token:
        raise ControlDeferred("task_control_in_progress", "Another admitted control execution still owns this task")
    usage = copy.deepcopy(task.budget_usage or {})
    state = usage.get("control_state", {}).get(phase, {})
    if state.get("next_attempt_at") and _utc(state["next_attempt_at"]) > now():
        raise ControlDeferred("task_control_retry_backoff", "The durable control retry is waiting for its scheduled time")
    count = int(usage.get(phase + "_attempts", 0))
    limit = task.budget_limits.get(phase + "_max_attempts", MAX_CONTROL_ATTEMPTS)
    if (count >= limit or usage.get("control_elapsed_seconds", 0) >= task.budget_limits.get("control_wall_time_seconds", float("inf"))
            or usage.get("elapsed_seconds", 0) >= task.budget_limits.get("wall_time_seconds", float("inf"))):
        await _transition(db, task, task.version, "control.budget_exhausted", status="failed",
            pending_reason="control_budget_exhausted", error="Cumulative control execution budget is exhausted", payload={"phase": phase})
        await db.commit()
        raise ControlDeferred("task_control_budget_exhausted", "Cumulative control execution budget is exhausted")
    timeout = task.budget_limits.get("control_timeout_seconds", 1800)
    token, stamp = str(uuid.uuid4()), now()
    inflight = {"phase": phase, "audit_id": str(audit_id), "attempt": count + 1, "token": token,
                "plan_version": task.current_plan_version, "source_attempt_id": str(attempt_id) if attempt_id else None,
                "started_at": stamp.isoformat(), "expires_at": (stamp + timedelta(seconds=timeout)).isoformat()}
    usage[phase + "_attempts"] = count + 1
    usage["control_inflight"] = inflight
    await _transition(db, task, task.version, "control.started", status="running", pending_reason=None,
        lease_token=token, lease_expires_at=stamp + timedelta(seconds=timeout), budget_usage=usage,
        payload={"phase": phase, "attempt": count + 1, "audit_id": str(audit_id)})
    claim = {"task_id": task.id, "owner_id": task.user_id, "token": token, "plan_version": task.current_plan_version,
             "inflight": inflight, "timeout": timeout}
    await db.commit()
    return claim


async def _finish(db, claim, *, outcome, error=None, retryable=False, finished_at=None):
    from app.services.research_tasks.coordinator import _lock_active_owner, _transition, now, has_unconfirmed_execution
    if not await _lock_active_owner(db, claim["owner_id"]):
        return
    task = await db.scalar(select(ResearchTask).where(ResearchTask.id == claim["task_id"]).execution_options(populate_existing=True))
    if (task is None or task.lease_token != claim["token"] or task.execution_protocol not in SUPPORTED_EXECUTION_PROTOCOLS
            or task.current_plan_version != claim["plan_version"]):
        return
    inflight = claim["inflight"]
    usage = _usage_after(task, inflight, finished_at or now())
    phase = inflight["phase"]
    if isinstance(error, TimeoutError):
        usage["control_time_unconfirmed"] = True
        usage["control_interrupted_phase"] = phase
    status, pending, kind = task.status, None, "control." + outcome
    code = getattr(error, "code", type(error).__name__) if error else None
    message = str(error)[:2000] if error else None
    payload = {"phase": phase, "attempt": inflight["attempt"], "error_class": code}
    if task.status in {"cancel_requested", "cancelled"}:
        status, pending, kind = "cancelled", None, "control.interrupted"
    elif isinstance(error, TimeoutError):
        status, pending, kind = "failed", "control_interrupted", "control.interrupted"
    elif retryable:
        limit = task.budget_limits.get(phase + "_max_attempts", MAX_CONTROL_ATTEMPTS)
        if inflight["attempt"] >= limit:
            status, pending, kind = "failed", "control_budget_exhausted", "control.budget_exhausted"
        else:
            retry_at = now() + timedelta(seconds=min(900, 15 * 2 ** (inflight["attempt"] - 1)))
            usage.setdefault("control_state", {})[phase] = {"next_attempt_at": retry_at.isoformat(), "error_class": code}
            pending, kind = "control_retry_backoff", "control.retry_scheduled"
            payload["retry_at"] = retry_at.isoformat()
    elif outcome == "withheld":
        status = "running"
        pending = "control_finalization_withheld" if phase == "finalization" else None
    else:
        usage.setdefault("control_state", {})[phase] = {"next_attempt_at": None}
    await _transition(db, task, task.version, kind, status=status, pending_reason=pending, error=message,
        lease_token=None, lease_expires_at=None, budget_usage=usage, payload=payload,
        stop_confirmed=status == "cancelled" and not isinstance(error, TimeoutError) and not await has_unconfirmed_execution(db, task))
    if not retryable and status not in {"cancelled", "failed"}:
        from app.services.research_tasks.formal import reconcile
        await reconcile(db, task)
        if phase == "finalization" and outcome == "withheld":
            from app.models.task_records import ResearchTaskStep
            step = await db.scalar(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id,
                ResearchTaskStep.plan_version == task.current_plan_version, ResearchTaskStep.key == "review_and_pack"))
            step.status, step.error = "withheld", message
            await _transition(db, task, task.version, "task.pending", status="completed",
                pending_reason="control_finalization_withheld", error=message)
    await db.commit()


async def run(db, *, audit_id, phase, operation, attempt_id=None, cached_operation=None, readiness_operation=None):
    """Wrap only managed task execution; retain the original unmanaged contract."""
    task = await managed_task_for_audit(db, audit_id)
    if task is None:
        return await operation()
    from app.models.claim_audit_records import EvidencePack
    from app.services.research_tasks.coordinator import TaskError, _lock_active_owner
    if not await _lock_active_owner(db, task.user_id):
        raise ControlDeferred("task_control_owner_inactive", "The task owner is not active")
    await db.refresh(task)
    if task.execution_protocol not in SUPPORTED_EXECUTION_PROTOCOLS:
        raise ControlDeferred("task_control_protocol_unavailable", "This control stage requires its matching task coordinator")
    task_id = task.id
    try:
        audit = await _bound_audit(db, task, audit_id)
    except TaskError as exc:
        await _refuse_admission(db, task_id, phase, attempt_id, exc)
    if phase == "finalization" and (not audit.machine_support_eligible or audit.review_status != "APPROVED"):
        # Preserve the existing readiness error without allocating a control
        # execution while waiting for an independent human review.
        return await readiness_operation()
    # Existing terminal receipts are validated through the original idempotent
    # read path. No new execution attempt is allocated for a repeated read.
    terminal = (phase == "verification" and audit.independent_verification_job_id is not None)
    if phase == "finalization" and audit.reproduction_ready:
        terminal = await db.scalar(select(EvidencePack.id).where(EvidencePack.audit_id == audit_id, EvidencePack.status == "FINALIZED")) is not None
    if terminal:
        result = await cached_operation()
        inflight = (task.budget_usage or {}).get("control_inflight")
        if inflight and inflight.get("phase") == phase and inflight.get("audit_id") == str(audit_id):
            await _recover_committed(db, task, inflight)
        return result
    try:
        claim = await _admit(db, task_id, phase, audit_id, attempt_id)
    except TaskError as exc:
        await _refuse_admission(db, task_id, phase, attempt_id, exc)
    db.info["research_task_control_claim"] = claim
    db.info["research_task_control_attempt_id"] = attempt_id
    try:
        from app.services.research_tasks.coordinator import _lock_active_owner
        if not await _lock_active_owner(db, claim["owner_id"]):
            raise ControlDeferred("task_control_owner_inactive", "The task owner is not active")
        await validate_before_commit(db)
        result = await asyncio.wait_for(operation(), timeout=claim["timeout"])
    except asyncio.CancelledError:
        # The lease and spent attempt survive shutdown; no fabricated stop ACK.
        await db.rollback()
        raise
    except Exception as exc:
        await db.rollback()
        if isinstance(exc, ControlDeferred):
            await recover_control_leases(db)
            raise
        retryable = (not isinstance(exc, Union3ResearchLoopError) or (phase == "verification" and exc.status_code >= 500))
        if not retryable and phase == "verification" and getattr(exc, "code", "") not in {"claim_audit_cancelled", "claim_audit_not_verifiable"}:
            from app.services.union3_research_loop import mark_union3_verification_withheld
            try:
                await validate_before_commit(db)
                await mark_union3_verification_withheld(db, attempt_id=db.info["research_task_control_attempt_id"], code=exc.code)
            except ControlDeferred:
                await db.rollback()
                await recover_control_leases(db)
                raise
        await _finish(db, claim, outcome="withheld" if not retryable else "failed", error=exc, retryable=retryable)
        raise
    else:
        await _finish(db, claim, outcome="completed")
        return result
    finally:
        db.info.pop("research_task_control_claim", None)
        db.info.pop("research_task_control_attempt_id", None)
