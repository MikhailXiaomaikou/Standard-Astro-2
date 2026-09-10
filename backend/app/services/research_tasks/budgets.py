"""Cumulative task execution admission; scientific limits remain unchanged."""
from __future__ import annotations

from datetime import timezone
from sqlalchemy import select

from app.config import settings
from app.models.task_records import ResearchTask, ResearchTaskRecordLink
from app.models.worker_records import ScienceExecutionAttempt

PROTOCOL = "standard-astro-task/2"
SUPPORTED_EXECUTION_PROTOCOLS = frozenset({PROTOCOL})


def initial_budget(workflow, step_count):
    from app.services.worker_protocol import WORKER_MAX_ATTEMPTS
    # Preserve existing per-step timeout and Worker automatic retry limits.
    # A formal task permits one explicit retry cycle in addition to the first;
    # repeated manual retries and plan edits never replenish this allowance.
    formal = workflow == "union3_registered"
    attempts = WORKER_MAX_ATTEMPTS * (2 if formal else step_count)
    timeout = settings.claim_audit_registered_timeout_seconds if formal else 240
    result = {"max_attempts": attempts, "wall_time_seconds": attempts * timeout,
              "step_timeout_seconds": timeout, "model_calls": 0, "tokens": 0}
    if formal:
        from app.services.research_tasks.control import MAX_CONTROL_ATTEMPTS
        control_time = 2 * MAX_CONTROL_ATTEMPTS * timeout
        result.update(verification_max_attempts=MAX_CONTROL_ATTEMPTS, finalization_max_attempts=MAX_CONTROL_ATTEMPTS,
                      control_timeout_seconds=timeout, control_wall_time_seconds=control_time)
        result["wall_time_seconds"] += control_time
    return result


def empty_usage():
    return {"attempts": 0, "elapsed_seconds": 0.0, "model_calls": 0, "tokens": 0,
            "primary_elapsed_seconds": 0.0, "control_elapsed_seconds": 0.0,
            "verification_attempts": 0, "finalization_attempts": 0}


def exhausted(task):
    limits, usage = task.budget_limits or {}, task.budget_usage or {}
    if not limits:
        return False
    return (usage.get("attempts", 0) >= limits["max_attempts"] or
            usage.get("elapsed_seconds", 0) >= limits["wall_time_seconds"])


def control_retry_available(task):
    usage, limits = task.budget_usage or {}, task.budget_limits or {}
    phase = "finalization" if task.pending_reason == "control_finalization_withheld" else usage.get("control_interrupted_phase")
    return (task.workflow == "union3_registered" and task.pending_reason in {"control_interrupted", "control_finalization_withheld"}
            and phase in {"verification", "finalization"}
            and usage.get(phase + "_attempts", 0) < limits.get(phase + "_max_attempts", 6)
            and usage.get("control_elapsed_seconds", 0) < limits.get("control_wall_time_seconds", 0)
            and usage.get("elapsed_seconds", 0) < limits.get("wall_time_seconds", 0))


def charge_elapsed(task, started_at, finished_at):
    if started_at is None:
        return dict(task.budget_usage or empty_usage())
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    usage = dict(task.budget_usage or empty_usage())
    usage["elapsed_seconds"] = round(usage.get("elapsed_seconds", 0) + max(0.0, (finished_at - started_at).total_seconds()), 3)
    usage["primary_elapsed_seconds"] = usage["elapsed_seconds"] - usage.get("control_elapsed_seconds", 0)
    return usage


async def managed_task_for_audit(db, audit_id):
    return await db.scalar(select(ResearchTask).join(ResearchTaskRecordLink)
        .where(ResearchTaskRecordLink.record_kind == "audit", ResearchTaskRecordLink.record_id == str(audit_id),
               ResearchTask.mode == "execute"))


async def job_protocol_is_supported(db, job):
    """Filter before the original Worker mutates registry binding columns."""
    row = (await db.execute(select(ResearchTask, ResearchTaskRecordLink).join(ResearchTaskRecordLink).where(
        ResearchTaskRecordLink.record_kind == "job", ResearchTaskRecordLink.record_id == job.job_id,
        ResearchTask.mode == "execute"))).first()
    if row is None:
        return True
    task, link = row
    return (task.execution_protocol in SUPPORTED_EXECUTION_PROTOCOLS and link.plan_version == task.current_plan_version
            and task.user_id == job.user_id and task.status in {"queued", "running"})


async def worker_admission(db, audit, job):
    """Called under the existing primary-job lock, before any Worker lease.

    The original Worker remains the only attempt/lease allocator. Its original
    per-job retry ceiling applies in addition to this cumulative task ceiling.
    """
    from app.services.research_tasks.coordinator import _transition, now
    task = await managed_task_for_audit(db, audit.id)
    if task is None:
        return True
    link = await db.scalar(select(ResearchTaskRecordLink).where(ResearchTaskRecordLink.task_id == task.id,
        ResearchTaskRecordLink.record_kind == "audit", ResearchTaskRecordLink.record_id == str(audit.id)))
    if link is None or link.plan_version != task.current_plan_version:
        return False
    if (task.user_id != job.user_id or task.workspace_id != job.workspace_id or
            task.execution_protocol not in SUPPORTED_EXECUTION_PROTOCOLS or
            task.status not in {"queued", "running"}):
        return False
    task.budget_usage = await worker_elapsed_usage(db, task)
    if exhausted(task):
        job.status, job.error_class, job.error = "FAILED", "task_budget_exhausted", "Task cumulative execution budget is exhausted"
        job.completed_at = now()
        audit.lifecycle_status, audit.error_class, audit.error = "FAILED_RETRYABLE", job.error_class, job.error
        audit.completed_at = now()
        await _transition(db, task, task.version, "task.budget_exhausted", status="failed", error=job.error,
                          pending_reason="task_budget_exhausted")
        return False
    usage = dict(task.budget_usage or empty_usage())
    usage["attempts"] = usage.get("attempts", 0) + 1
    await _transition(db, task, task.version, "execution.admitted", status="running", pending_reason=None, budget_usage=usage,
                      payload={"job_id": job.job_id, "backend": "https_worker"})
    return True


async def worker_elapsed_usage(db, task):
    """Execution time derives from original attempts, including cancelled ones."""
    from app.services.research_tasks.coordinator import now
    links = list(await db.scalars(select(ResearchTaskRecordLink.record_id).where(
        ResearchTaskRecordLink.task_id == task.id, ResearchTaskRecordLink.record_kind == "audit")))
    if not links:
        return dict(task.budget_usage or empty_usage())
    import uuid
    attempts = list(await db.scalars(select(ScienceExecutionAttempt).where(
        ScienceExecutionAttempt.user_id == task.user_id, ScienceExecutionAttempt.audit_id.in_([uuid.UUID(item) for item in links]))))
    usage = dict(task.budget_usage or empty_usage())
    seconds = 0.0
    for attempt in attempts:
        start = attempt.created_at
        end = attempt.completed_at or now()
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        seconds += max(0.0, (end - start).total_seconds())
    usage["primary_elapsed_seconds"] = round(seconds, 3)
    usage["elapsed_seconds"] = round(seconds + usage.get("control_elapsed_seconds", 0.0), 3)
    usage["attempts"] = max(usage.get("attempts", 0), len(attempts))
    return usage
