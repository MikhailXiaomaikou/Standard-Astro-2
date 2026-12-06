"""Transactional task commands and a bounded adapter to the existing tool runtime.

The database is the queue. A compare-and-swap on the task serializes commands,
claims and completion, including their event append. A running attempt that
loses its lease is *not* silently resumed: it becomes an interrupted attempt
requiring an explicit retry. Its late output cannot replace a newer attempt.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.research_records import ResearchJob
from app.models.schemas import ChatSession, User
from app.models.workspace_records import ResearchWorkspace
from app.models.task_records import (
    ResearchTask, ResearchTaskEvent, ResearchTaskExecutionRef, ResearchTaskPlan,
    ResearchTaskStep,
)
from app.services.research_tasks.contracts import PlanCreate, TaskCreate
from app.services.research_tasks.workflows import WORKFLOWS, execution_input, normalize_inputs, runtime_manifest, step_definitions
from app.services.research_tasks.budgets import PROTOCOL, SUPPORTED_EXECUTION_PROTOCOLS, charge_elapsed, control_retry_available, empty_usage, exhausted, initial_budget

logger = logging.getLogger(__name__)
ACTIVE = {"queued", "running", "cancel_requested"}
TERMINAL = {"completed", "failed", "cancelled"}
LEASE_SECONDS = 300
# One account may not occupy the whole shared queue (the scan window is 10).
MAX_ACTIVE_TASKS_PER_OWNER = 5
# One scan looks past tasks that stay queued without being claimable, up to
# this many windows, so they cannot hold the head of the queue.
SCAN_LOOKAHEAD_WINDOWS = 20


class TaskError(Exception):
    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
        self.message = message
        super().__init__(message)


def _require_intake(*, execution=False, workflow=None):
    if not settings.research_tasks_intake_enabled:
        raise TaskError(503, "Task intake is stopped; existing executions are draining")
    if not settings.research_tasks_record_enabled:
        raise TaskError(503, "Task recording is disabled")
    if execution and not settings.research_tasks_execution_enabled:
        raise TaskError(503, "Task execution takeover is disabled")
    if execution and workflow == "union3_registered" and not settings.research_tasks_union3_enabled:
        raise TaskError(503, "Registered Union3 task execution is disabled")


def _require_protocol(task):
    if task.mode != "execute":
        raise TaskError(409, "Historical record-only tasks cannot execute commands")
    if task.execution_protocol not in SUPPORTED_EXECUTION_PROTOCOLS:
        raise TaskError(409, "execution_protocol_unavailable: use its matching coordinator or create a new plan")


def _require_executable(task):
    _require_protocol(task)
    if exhausted(task):
        raise TaskError(409, "Task cumulative execution budget is exhausted")


def now() -> datetime:
    return datetime.now(timezone.utc)


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _date(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


async def owned_task(db: AsyncSession, owner_id: uuid.UUID, task_id: uuid.UUID, *, validate_context: bool = True) -> ResearchTask:
    row = await db.scalar(select(ResearchTask).where(ResearchTask.id == task_id, ResearchTask.user_id == owner_id))
    if row is None:
        raise TaskError(404, "Research task not found")
    if validate_context:
        # Read-only views pass False: serialize_task reports a broken binding
        # as a withheld terminal view instead of hiding the owner's own task.
        await _validate_context(db, row)
    return row


async def _validate_context(db, task):
    if task.workspace_id:
        workspace = await db.get(ResearchWorkspace, task.workspace_id)
        if workspace is None or workspace.user_id != task.user_id:
            raise TaskError(409, "Task workspace ownership is invalid")
    if task.chat_session_id:
        session = await db.get(ChatSession, task.chat_session_id)
        if session is None:
            raise TaskError(409, "Linked chat session was deleted; this task can no longer run. Create a new task to continue")
        if session.user_id != task.user_id:
            raise TaskError(409, "Task chat session ownership is invalid")
        if session.workspace_id and session.workspace_id != task.workspace_id:
            raise TaskError(409, "Task chat and workspace binding changed")


async def release_chat_session(db: AsyncSession, owner_id: uuid.UUID, session_id: uuid.UUID) -> None:
    """Run inside the transaction that deletes a chat, before its row is removed.

    An unfinished task is never silently detached: the deletion is refused, as
    for a running Claim Audit. A finished task keeps its accepted records and
    only loses the chat reference, with one event recording why.
    """
    # The same owner lock as create_task: no task can bind this chat concurrently.
    if not await _lock_active_owner(db, owner_id):
        raise TaskError(403, "Account is not active")
    rows = list(await db.scalars(select(ResearchTask).where(ResearchTask.chat_session_id == session_id)))
    if any(row.mode == "execute" and row.status not in TERMINAL for row in rows):
        raise TaskError(409, "Cancel or finish the research tasks linked to this chat before deleting it")
    for row in rows:
        await _transition(db, row, row.version, "task.chat_session_deleted", chat_session_id=None,
                          payload={"chat_session_id": str(session_id)})


async def _require_queue_capacity(db: AsyncSession, task: ResearchTask) -> None:
    """Caller holds the owner lock, so concurrent starts cannot exceed the cap."""
    active = await db.scalar(select(func.count()).select_from(ResearchTask).where(
        ResearchTask.user_id == task.user_id, ResearchTask.mode == "execute",
        ResearchTask.status.in_(ACTIVE), ResearchTask.id != task.id))
    if int(active or 0) >= MAX_ACTIVE_TASKS_PER_OWNER:
        raise TaskError(429, "Research task active-work limit reached; wait for a queued task to finish or cancel it")


async def has_unconfirmed_execution(db, task):
    if (task.budget_usage or {}).get("control_time_unconfirmed"):
        return True
    return bool(await db.scalar(select(ResearchTaskExecutionRef.id).join(ResearchTaskStep)
        .where(ResearchTaskStep.task_id == task.id, ResearchTaskExecutionRef.disposition.in_({"interrupted", "expired"})).limit(1)))


async def _transition(db: AsyncSession, task: ResearchTask, expected_version: int, kind: str, *, payload: dict | None = None, guards: tuple = (), **values) -> None:
    """The same transaction holds the state mutation and its one event."""
    stamp = now()
    changed = await db.execute(
        update(ResearchTask)
        .where(ResearchTask.id == task.id, ResearchTask.user_id == task.user_id, ResearchTask.version == expected_version, *guards)
        .values(**values, version=ResearchTask.version + 1, event_seq=ResearchTask.event_seq + 1, updated_at=stamp)
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        raise TaskError(409, "Task changed; refresh its current version and retry")
    await db.refresh(task)
    db.add(ResearchTaskEvent(task_id=task.id, seq=task.event_seq, state_version=task.version,
                             kind=kind, payload={"status": task.status, **(payload or {})}, created_at=stamp))


def _plan_hash(task: ResearchTask, version: int, inputs: dict, manifest: dict, steps: list) -> str:
    return digest({"workflow": task.workflow, "version": version, "inputs": inputs, "runtime_manifest": manifest, "steps": steps})


async def _lock_active_owner(db: AsyncSession, owner_id: uuid.UUID) -> bool:
    """Serialize task writes with deletion on PostgreSQL and SQLite alike."""
    locked = await db.execute(update(User).where(User.id == owner_id, User.account_status == "ACTIVE")
                              .values(account_status=User.account_status).execution_options(synchronize_session=False))
    if locked.rowcount != 1:
        return False
    from app.services.account_deletion import external_deletion_tombstone_exists
    return not await asyncio.to_thread(external_deletion_tombstone_exists, owner_id)


def _input_error_message(exc: ValueError) -> str:
    """Refusal text for rejected plan inputs, with the validator's own reason.

    A scientific refusal (for example two anchors fitted from one publication)
    is only actionable when the reason reaches the user.
    """
    generic = "Inputs do not match this task's scientific workflow"
    errors = getattr(exc, "errors", None)
    if not callable(errors):
        return generic
    try:
        reason = str(errors()[0].get("msg") or "").removeprefix("Value error, ").strip()
    except Exception:
        return generic
    return f"{generic}: {reason[:400]}" if reason else generic


async def _add_plan(db: AsyncSession, task: ResearchTask, inputs: dict, version: int) -> None:
    try:
        inputs = normalize_inputs(task.workflow, inputs)
    except ValueError as exc:
        raise TaskError(422, _input_error_message(exc)) from exc
    definitions = step_definitions(task.workflow, inputs, title=task.title)
    try:
        manifest = runtime_manifest(task.workflow)
    except OSError as exc:
        raise TaskError(409, "Workflow source or bundled scientific data is unavailable") from exc
    if task.workflow == "union3_registered":
        from app.services.research_tasks.formal import registry_binding, source_binding
        manifest["source_binding"] = await source_binding(db, task, inputs)
        manifest["registered_binding"] = registry_binding(inputs)
    db.add(ResearchTaskPlan(task_id=task.id, version=version, parent_version=version - 1 if version > 1 else None, inputs=inputs,
                           inputs_hash=_plan_hash(task, version, inputs, manifest, definitions),
                           runtime_manifest=manifest, steps=definitions, created_at=now()))
    await db.flush()
    for definition in definitions:
        db.add(ResearchTaskStep(task_id=task.id, plan_version=version, **definition,
                               inputs_hash=digest(definition["inputs"]), status="pending"))


async def create_task(db: AsyncSession, owner_id: uuid.UUID, command: TaskCreate) -> ResearchTask:
    if not await _lock_active_owner(db, owner_id):
        raise TaskError(403, "Account is not active")
    request_hash = digest(command.model_dump(mode="json", exclude={"idempotency_key"}, exclude_none=True))
    existing = await db.scalar(select(ResearchTask).where(ResearchTask.user_id == owner_id, ResearchTask.idempotency_key == command.idempotency_key))
    if existing:
        if existing.request_hash != request_hash:
            raise TaskError(409, "Idempotency key was already used for different task inputs")
        return existing
    _require_intake()
    if command.workspace_id is not None:
        workspace = await db.get(ResearchWorkspace, command.workspace_id)
        if workspace is None or workspace.user_id != owner_id or workspace.status != "ACTIVE":
            raise TaskError(404, "Active workspace not found")
    if command.chat_session_id is not None:
        session = await db.get(ChatSession, command.chat_session_id)
        if session is None or session.user_id != owner_id:
            raise TaskError(404, "Chat session not found")
        if session.workspace_id is not None and session.workspace_id != command.workspace_id:
            raise TaskError(409, "Chat and task workspaces do not match")
    stamp = now()
    task = ResearchTask(id=uuid.uuid4(), user_id=owner_id, title=command.title, goal=command.goal,
                        workflow=command.workflow, status="draft", version=1, current_plan_version=1,
                        idempotency_key=command.idempotency_key, request_hash=request_hash, event_seq=1,
                        workspace_id=command.workspace_id, chat_session_id=command.chat_session_id,
                        mode="execute", execution_protocol=PROTOCOL,
                        budget_limits=initial_budget(command.workflow, len(step_definitions(command.workflow, command.inputs.model_dump(mode="json")))),
                        budget_usage=empty_usage(),
                        stop_confirmed=False, created_at=stamp, updated_at=stamp)
    try:
        db.add(task)
        await db.flush()
        await _add_plan(db, task, command.inputs.model_dump(mode="json"), 1)
        db.add(ResearchTaskEvent(task_id=task.id, seq=1, state_version=1, kind="task.created",
                                payload={"status": "draft", "plan_version": 1}, created_at=stamp))
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = await db.scalar(select(ResearchTask).where(ResearchTask.user_id == owner_id, ResearchTask.idempotency_key == command.idempotency_key))
        if existing is None:
            raise
        if existing.request_hash != request_hash:
            raise TaskError(409, "Idempotency key was already used for different task inputs")
        return existing
    return task


async def _current_step(db: AsyncSession, task: ResearchTask) -> ResearchTaskStep:
    step = await db.scalar(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id,
                                                        ResearchTaskStep.plan_version == task.current_plan_version,
                                                        ResearchTaskStep.status != "completed")
                           .order_by(ResearchTaskStep.position).limit(1))
    if step is None:
        raise TaskError(409, "Task plan has no executable step")
    return step


async def _validate_plan(db: AsyncSession, task: ResearchTask, step: ResearchTaskStep, *, for_execution: bool = True) -> None:
    plan = await db.scalar(select(ResearchTaskPlan).where(ResearchTaskPlan.task_id == task.id,
                                                        ResearchTaskPlan.version == step.plan_version))
    plan_steps = list(await db.scalars(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id,
                                                                     ResearchTaskStep.plan_version == step.plan_version)
                                       .order_by(ResearchTaskStep.position)))
    try:
        definition = next((item for item in plan.steps if item["key"] == step.key), None) if plan else None
        valid = (task.workflow in WORKFLOWS and plan is not None and definition is not None
                 and plan.inputs_hash == _plan_hash(task, plan.version, plan.inputs, plan.runtime_manifest, plan.steps)
                 and definition == {"key": step.key, "tool_name": step.tool_name, "inputs": step.inputs,
                                    "dependencies": step.dependencies, "position": step.position}
                 and step.inputs_hash == digest(step.inputs))
        if valid and for_execution:
            expected_manifest = runtime_manifest(task.workflow)
            if task.workflow == "union3_registered":
                from app.services.research_tasks.formal import registry_binding, source_binding
                expected_manifest["source_binding"] = await source_binding(db, task, plan.inputs)
                expected_manifest["registered_binding"] = registry_binding(plan.inputs)
            valid = plan.steps == step_definitions(task.workflow, plan.inputs, title=task.title) and plan.runtime_manifest == expected_manifest
        if valid:
            valid = plan.steps == [{"key": item.key, "tool_name": item.tool_name, "inputs": item.inputs,
                                    "dependencies": item.dependencies, "position": item.position} for item in plan_steps]
    except (ValueError, TypeError, KeyError, OSError):
        valid = False
    if not valid:
        raise TaskError(409, "Stored plan, runtime or step integrity check failed; execution is withheld")


async def add_plan(db: AsyncSession, owner_id: uuid.UUID, task_id: uuid.UUID, command: PlanCreate) -> ResearchTask:
    if not await _lock_active_owner(db, owner_id):
        raise TaskError(403, "Account is not active")
    task = await owned_task(db, owner_id, task_id)
    _require_intake()
    if task.mode != "execute":
        raise TaskError(409, "Historical record-only tasks cannot create executable plans")
    if task.status in ACTIVE:
        raise TaskError(409, "Finish or cancel the active plan before creating a new plan version")
    version = task.current_plan_version + 1
    await _transition(db, task, command.expected_version, "plan.created", payload={"plan_version": version},
                      status="draft", current_plan_version=version, error=None, cancel_requested_at=None,
                      stop_confirmed=False, lease_token=None, lease_expires_at=None, execution_protocol=PROTOCOL, pending_reason=None)
    await _add_plan(db, task, command.inputs.model_dump(mode="json"), version)
    if not task.budget_limits:
        task.budget_limits = initial_budget(task.workflow, len(step_definitions(task.workflow, command.inputs.model_dump(mode="json"))))
        prior_count = await db.scalar(select(func.count()).select_from(ResearchTaskExecutionRef).join(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id))
        task.budget_usage = {**empty_usage(), "attempts": int(prior_count or 0)}
    await db.commit()
    return task


async def start_task(db: AsyncSession, owner_id: uuid.UUID, task_id: uuid.UUID, expected_version: int) -> ResearchTask:
    if not await _lock_active_owner(db, owner_id):
        raise TaskError(403, "Account is not active")
    task = await owned_task(db, owner_id, task_id)
    _require_intake(execution=True, workflow=task.workflow)
    _require_executable(task)
    if task.status != "draft":
        raise TaskError(409, "Only a draft plan can be started")
    await _require_queue_capacity(db, task)
    step = await _current_step(db, task)
    await _validate_plan(db, task, step)
    await _transition(db, task, expected_version, "task.queued", status="queued", error=None)
    await db.commit()
    return task


async def cancel_task(db: AsyncSession, owner_id: uuid.UUID, task_id: uuid.UUID, expected_version: int) -> ResearchTask:
    if not await _lock_active_owner(db, owner_id):
        raise TaskError(403, "Account is not active")
    task = await owned_task(db, owner_id, task_id)
    _require_protocol(task)
    if task.mode != "execute" or task.status not in {"draft", "queued", "running", "waiting_for_input"}:
        raise TaskError(409, "Task cannot be cancelled in its current state")
    running = task.status == "running"
    physical_stop = not running
    if task.workflow == "union3_registered":
        from app.services.research_tasks.formal import request_cancel
        running, physical_stop = await request_cancel(db, task)
        if task.lease_token:
            running, physical_stop = True, False
    if await has_unconfirmed_execution(db, task):
        physical_stop = False
    await _transition(db, task, expected_version, "task.cancel_requested" if running else "task.cancelled",
                      status="cancel_requested" if running else "cancelled", cancel_requested_at=now(),
                      stop_confirmed=physical_stop)
    if not running:
        step = await db.scalar(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id,
            ResearchTaskStep.plan_version == task.current_plan_version, ResearchTaskStep.status != "completed").order_by(ResearchTaskStep.position).limit(1))
        if step:
            step.status = "cancelled"
    await db.commit()
    return task


async def retry_task(db: AsyncSession, owner_id: uuid.UUID, task_id: uuid.UUID, expected_version: int) -> ResearchTask:
    if not await _lock_active_owner(db, owner_id):
        raise TaskError(403, "Account is not active")
    task = await owned_task(db, owner_id, task_id)
    _require_intake(execution=True, workflow=task.workflow)
    _require_protocol(task)
    if task.pending_reason in {"control_interrupted", "control_finalization_withheld"} and not control_retry_available(task):
        raise TaskError(409, "Task cumulative control execution budget is exhausted")
    if not control_retry_available(task):
        _require_executable(task)
    if task.status not in {"failed", "cancelled"} and not (task.status == "completed" and control_retry_available(task)):
        raise TaskError(409, "Only failed or cancelled tasks can be retried")
    await _require_queue_capacity(db, task)
    step = await _current_step(db, task)
    await _validate_plan(db, task, step)
    if task.workflow == "union3_registered":
        from app.services.research_tasks.formal import retry
        await retry(db, task)
    await _transition(db, task, expected_version, "task.retry_queued", status="queued", error=None,
                      cancel_requested_at=None, stop_confirmed=False, lease_token=None, lease_expires_at=None, pending_reason=None)
    step.status, step.error, step.result_job_id = "pending", None, None
    await db.commit()
    return task


async def serialize_task(db: AsyncSession, task: ResearchTask, *, detailed: bool = True) -> dict:
    from app.services.research_tasks.projection import project_task, withheld_projection
    integrity_error = None
    try:
        await _validate_context(db, task)
        projection, records = await project_task(db, task, task.current_plan_version)
    except TaskError as exc:
        # One broken binding (deleted chat, missing original record) must not
        # hide the owner's task or fail their whole list. Lifecycle stays
        # visible as terminal; every scientific field is withheld.
        integrity_error = exc.message
        projection, records = withheld_projection(task, integrity_error, TERMINAL)
    executable = (integrity_error is None and task.mode == "execute" and task.execution_protocol in SUPPORTED_EXECUTION_PROTOCOLS
                  and settings.research_tasks_execution_enabled and settings.research_tasks_intake_enabled
                  and (not exhausted(task) or control_retry_available(task)) and (task.workflow != "union3_registered" or settings.research_tasks_union3_enabled))
    can_retry = task.status in {"failed", "cancelled"}
    if task.workflow == "union3_registered" and records["audit"]:
        can_retry = records["audit"][-1].lifecycle_status == "FAILED_RETRYABLE" or control_retry_available(task)
    pending = task.pending_reason
    if task.status == "draft" and task.workflow == "union3_registered" and not settings.research_tasks_union3_enabled:
        pending = "union3_execution_disabled"
    if task.mode == "execute" and task.execution_protocol not in SUPPORTED_EXECUTION_PROTOCOLS and task.status not in {"completed", "cancelled", "failed"}:
        pending = "execution_protocol_unavailable"
    if integrity_error is not None:
        pending = "task_context_invalid"
    result = {"id": str(task.id), "title": task.title, "goal": task.goal, "workflow": task.workflow,
              "status": projection.pop("projected_status"), "version": task.version, "current_plan_version": task.current_plan_version,
              **projection, "can_start": executable and task.status == "draft",
              "can_cancel": integrity_error is None and task.mode == "execute" and task.execution_protocol in SUPPORTED_EXECUTION_PROTOCOLS and task.status in {"draft", "queued", "running", "waiting_for_input"},
              "can_retry": executable and can_retry, "stop_confirmed": task.stop_confirmed,
              "workspace_id": str(task.workspace_id) if task.workspace_id else None,
              "chat_session_id": str(task.chat_session_id) if task.chat_session_id else None,
              "mode": task.mode, "execution_protocol": task.execution_protocol,
              "budget": {"limits": task.budget_limits or {}, "usage": {key: value for key, value in (task.budget_usage or {}).items()
                  if key in {"attempts", "elapsed_seconds", "model_calls", "tokens", "primary_elapsed_seconds", "control_elapsed_seconds",
                             "verification_attempts", "finalization_attempts", "control_time_unconfirmed"}}}, "pending_reason": pending,
              "error": integrity_error or task.error, "created_at": _date(task.created_at), "updated_at": _date(task.updated_at),
              "plans": [], "steps": [], "executions": []}
    if not detailed:
        return result
    plans = (await db.scalars(select(ResearchTaskPlan).where(ResearchTaskPlan.task_id == task.id).order_by(ResearchTaskPlan.version))).all()
    steps = (await db.scalars(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id).order_by(ResearchTaskStep.plan_version, ResearchTaskStep.position))).all()
    refs = (await db.scalars(select(ResearchTaskExecutionRef).join(ResearchTaskStep, ResearchTaskStep.id == ResearchTaskExecutionRef.step_id)
                             .where(ResearchTaskStep.task_id == task.id).order_by(ResearchTaskExecutionRef.started_at))).all()
    result["plans"] = [{"version": row.version, "parent_version": row.parent_version, "inputs": row.inputs, "inputs_hash": row.inputs_hash,
                          "runtime_manifest": row.runtime_manifest, "created_at": _date(row.created_at)} for row in plans]
    result["steps"] = [{"id": str(row.id), "plan_version": row.plan_version, "key": row.key, "tool_name": row.tool_name,
                         "inputs": row.inputs, "position": row.position, "dependencies": row.dependencies,
                         "status": row.status, "result_job_id": row.result_job_id, "error": row.error} for row in steps]
    result["executions"] = [{"id": str(row.id), "step_id": str(row.step_id), "attempt": row.attempt,
                              "job_id": row.job_id, "disposition": row.disposition,
                              "science_attempt_id": str(row.science_attempt_id) if row.science_attempt_id else None,
                              "previous_execution_ref_id": str(row.previous_execution_ref_id) if row.previous_execution_ref_id else None,
                              "started_at": _date(row.started_at), "completed_at": _date(row.completed_at)} for row in refs]
    return result


def job_attestation_args(job: ResearchJob) -> dict:
    return {"job_id": job.job_id, "owner_id": job.user_id, "session_id": job.session_id,
            "tool_name": job.tool_name, "inputs_hash": job.inputs_hash, "args": job.args or {},
            "args_replayable": job.args_replayable, "result": job.result,
            "background_backend": job.background_backend, "completed_at": job.completed_at}


async def _verified_step_result(db: AsyncSession, task: ResearchTask, step: ResearchTaskStep, predecessors: list[dict]) -> dict:
    if step.status != "completed" or step.result_job_id is None:
        raise TaskError(409, "A required predecessor has no accepted result")
    await _validate_plan(db, task, step, for_execution=False)
    job = await db.scalar(select(ResearchJob).where(ResearchJob.job_id == step.result_job_id, ResearchJob.user_id == task.user_id))
    ref = await db.scalar(select(ResearchTaskExecutionRef).where(ResearchTaskExecutionRef.step_id == step.id,
                                                               ResearchTaskExecutionRef.job_id == step.result_job_id,
                                                               ResearchTaskExecutionRef.disposition == "completed"))
    from app.services.server_evidence import verify_research_job_attestation
    expected_input = await _bound_input(db, task, step, predecessors)
    if (job is None or ref is None or job.status != "completed" or job.tool_name != step.tool_name
            or job.args != expected_input or job.inputs_hash != digest(expected_input)
            or not verify_research_job_attestation(job.attestation, **job_attestation_args(job))):
        raise TaskError(409, "Result evidence is missing or changed; result is withheld")
    from app.services.durable_research_records import hydrate_result
    try:
        result = await asyncio.to_thread(hydrate_result, job.result)
    except FileNotFoundError as exc:
        raise TaskError(410, "Result artifact is missing") from exc
    except Exception as exc:
        raise TaskError(409, "Result artifact failed its integrity check") from exc
    return {"step_id": str(step.id), "key": step.key, "tool_name": step.tool_name,
            "job_id": job.job_id, "input": job.args, "result": result}


async def _bound_input(db: AsyncSession, task: ResearchTask, step: ResearchTaskStep, predecessors: list[dict]) -> dict:
    plan = await db.scalar(select(ResearchTaskPlan).where(ResearchTaskPlan.task_id == task.id, ResearchTaskPlan.version == step.plan_version))
    if plan is None:
        raise TaskError(409, "Execution plan is missing")
    try:
        args = execution_input(step, predecessors)
    except ValueError as exc:
        raise TaskError(409, str(exc)) from exc
    return {**args, "_task_execution_binding": {
        "task_id": str(task.id), "plan_version": plan.version, "plan_hash": plan.inputs_hash,
        "step_key": step.key, "runtime_manifest_hash": digest(plan.runtime_manifest),
    }}


async def _predecessors(db: AsyncSession, task: ResearchTask, step: ResearchTaskStep) -> list[dict]:
    previous = list(await db.scalars(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id,
                                                                   ResearchTaskStep.plan_version == step.plan_version,
                                                                   ResearchTaskStep.position < step.position)
                                    .order_by(ResearchTaskStep.position)))
    if [row.key for row in previous] != step.dependencies:
        raise TaskError(409, "Plan dependency sequence is incomplete")
    entries = []
    for predecessor in previous:
        result = await _verified_step_result(db, task, predecessor, entries)
        entries.append({"id": result["job_id"], "tool": predecessor.tool_name,
                        "input": result["input"], "result": result["result"]})
    return entries


async def historical_result(db: AsyncSession, owner_id: uuid.UUID, task_id: uuid.UUID, plan_version: int | None = None) -> dict:
    task = await owned_task(db, owner_id, task_id)
    selected_version = task.current_plan_version if plan_version is None else plan_version
    from app.services.research_tasks.projection import audit_result, project_task
    projection, records = await project_task(db, task, selected_version)
    projection.pop("projected_status")
    if task.workflow == "union3_registered" or task.mode == "record_only":
        if not records["job"] and not records["audit"]:
            raise TaskError(404, "No original result exists for this task")
        if records["audit"]:
            audit = records["audit"][-1]
            if audit.lifecycle_status != "COMPLETED":
                raise TaskError(404, "No completed original Audit result exists")
            result = audit_result(audit)
            job_id = str((audit.evidence_graph or {}).get("primary_job_id") or (audit.child_job_ids or [""])[0])
        else:
            job = records["job"][-1]
            if str(job.status).lower() != "completed" or projection["text_release"] != "released":
                raise TaskError(409, "Historical result is unverified or incomplete")
            from app.services.durable_research_records import hydrate_result
            result = await asyncio.to_thread(hydrate_result, job.result)
            job_id = job.job_id
            if not isinstance(result, dict):
                result = {"historical_result": result}
        return {"task_id": str(task.id), "plan_version": selected_version, "job_id": job_id,
                "read_only": True, "new_turn_claim_trust": False, **projection, "result": result, "step_results": []}
    steps = list(await db.scalars(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task_id, ResearchTaskStep.plan_version == selected_version)
                                 .order_by(ResearchTaskStep.position)))
    if not steps or any(step.status != "completed" for step in steps):
        raise TaskError(404, "No accepted result exists for this plan")
    entries, results = [], []
    for step in steps:
        if step.dependencies != [row["key"] for row in results]:
            raise TaskError(409, "Plan dependency sequence is incomplete")
        verified = await _verified_step_result(db, task, step, entries)
        results.append(verified)
        entries.append({"id": verified["job_id"], "tool": step.tool_name,
                        "input": verified["input"], "result": verified["result"]})
    return {"task_id": str(task.id), "plan_version": selected_version, "job_id": results[-1]["job_id"],
            "read_only": True, "new_turn_claim_trust": False, **projection,
            "result": results[-1]["result"], "step_results": results}


async def _withhold_unrecoverable(db: AsyncSession, task: ResearchTask, message: str, step: ResearchTaskStep | None = None) -> None:
    """Terminal, visible and retryable once repaired; never a silent queue resident."""
    await _transition(db, task, task.version, "task.integrity_failed", status="failed", error=message)
    if step is None:
        step = await db.scalar(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id,
            ResearchTaskStep.plan_version == task.current_plan_version, ResearchTaskStep.status != "completed")
            .order_by(ResearchTaskStep.position).limit(1))
    if step is not None:
        step.status, step.error = "failed", message
    await db.commit()


async def _claim(db: AsyncSession, task_id: uuid.UUID) -> dict | None:
    task = await db.get(ResearchTask, task_id)
    if task is None or task.status != "queued":
        return None
    if not await _lock_active_owner(db, task.user_id):
        return None
    if task.mode != "execute":
        return None
    if task.execution_protocol not in SUPPORTED_EXECUTION_PROTOCOLS:
        if task.pending_reason != "execution_protocol_unavailable":
            await _transition(db, task, task.version, "task.pending", pending_reason="execution_protocol_unavailable")
            await db.commit()
        return None
    try:
        await _validate_context(db, task)
    except TaskError as exc:
        # Waiting cannot repair a deleted chat or a foreign binding. Leaving the
        # task queued would hold a slot of the shared scan window forever.
        await _withhold_unrecoverable(db, task, exc.message)
        return None
    if exhausted(task):
        await _transition(db, task, task.version, "task.budget_exhausted", status="failed", pending_reason="task_budget_exhausted",
                          error="Task cumulative execution budget is exhausted")
        await db.commit()
        return None
    if task.workflow == "union3_registered":
        from app.services.research_tasks.formal import reconcile
        await reconcile(db, task)
        await db.commit()
        return None
    step = None
    try:
        step = await _current_step(db, task)
        await _validate_plan(db, task, step)
        predecessors = await _predecessors(db, task, step)
        if task.workflow == "desi_dr2_bao_lcdm" and predecessors:
            planned = predecessors[0]["result"].get("research_plan") or {}
            if (planned.get("candidate_dataset_keys") != ["desi_dr2_bao"]
                    or planned.get("model_families") != ["lcdm"]):
                raise TaskError(409, "Research planner scope does not match the fixed DESI DR2 BAO-only LCDM task")
        args = await _bound_input(db, task, step, predecessors)
    except TaskError as exc:
        await _withhold_unrecoverable(db, task, exc.message, step)
        return None
    token = str(uuid.uuid4())
    stamp = now()
    job_id = "task-" + uuid.uuid4().hex
    usage = dict(task.budget_usage or empty_usage())
    usage["attempts"] = usage.get("attempts", 0) + 1
    await _transition(db, task, task.version, "step.started", payload={"step_id": str(step.id), "job_id": job_id},
                      status="running", lease_token=token, lease_expires_at=stamp + timedelta(seconds=LEASE_SECONDS), budget_usage=usage)
    attempt = int(await db.scalar(select(func.max(ResearchTaskExecutionRef.attempt)).where(ResearchTaskExecutionRef.step_id == step.id)) or 0) + 1
    job = ResearchJob(job_id=job_id, user_id=task.user_id, tool_name=step.tool_name,
                      workspace_id=task.workspace_id, session_id=task.chat_session_id,
                      inputs_hash=digest(args), args=args, args_replayable=True,
                      description=task.title, status="running", background_backend="task_inline",
                      created_at=stamp, started_at=stamp)
    db.add(job)
    await db.flush()
    previous_ref = await db.scalar(select(ResearchTaskExecutionRef).where(ResearchTaskExecutionRef.step_id == step.id).order_by(ResearchTaskExecutionRef.attempt.desc()).limit(1))
    db.add(ResearchTaskExecutionRef(step_id=step.id, attempt=attempt, job_id=job_id, lease_token=token,
                                   previous_execution_ref_id=previous_ref.id if previous_ref else None,
                                   disposition="running", started_at=stamp))
    from app.services.research_tasks.projection import link_record
    await link_record(db, task, "job", job_id, step.plan_version)
    step.status = "running"
    await db.commit()
    return {"task_id": task.id, "owner_id": task.user_id, "step_id": step.id,
            "job_id": job_id, "token": token, "args": args, "tool_name": step.tool_name, "plan_version": step.plan_version,
            "timeout_seconds": min(240, task.budget_limits.get("step_timeout_seconds", 240))}


async def _finish(db: AsyncSession, claim: dict, result: dict | None, error: str | None, *, physical_stop_confirmed: bool = True) -> bool:
    task = await db.get(ResearchTask, claim["task_id"])
    # This token fences stale completion, including an interrupted/retried plan.
    if task is None or task.lease_token != claim["token"] or task.status not in {"running", "cancel_requested"}:
        return False
    if task.lease_expires_at is None:
        return False
    deadline = task.lease_expires_at.replace(tzinfo=timezone.utc) if task.lease_expires_at.tzinfo is None else task.lease_expires_at
    if deadline <= now() or not await _lock_active_owner(db, task.user_id):
        return False
    job = await db.get(ResearchJob, claim["job_id"])
    step = await db.get(ResearchTaskStep, claim["step_id"])
    ref = await db.scalar(select(ResearchTaskExecutionRef).where(ResearchTaskExecutionRef.job_id == claim["job_id"]))
    if job is None or step is None or ref is None:
        raise TaskError(409, "Execution record is incomplete")
    if (job.user_id != claim["owner_id"] or task.user_id != claim["owner_id"]
            or job.tool_name != claim["tool_name"] or job.args != claim["args"]
            or job.inputs_hash != digest(claim["args"]) or ref.step_id != step.id
            or ref.lease_token != claim["token"]):
        error, result = "Execution identity changed; result is withheld", None
    if step.plan_version != task.current_plan_version:
        raise TaskError(409, "Execution plan version no longer matches the active plan")
    try:
        await _validate_plan(db, task, step)
    except TaskError as exc:
        error, result = exc.message, None
    cancelled = task.status == "cancel_requested"
    failed = error is not None or not isinstance(result, dict) or result.get("success") is False or result.get("__tool_status__") in {"FAILED", "EMPTY"}
    error = error or (str(result.get("error") or "Scientific tool reported failure") if failed and isinstance(result, dict) else None)
    status = "cancelled" if cancelled else "failed" if failed else "completed"
    remaining = await db.scalar(select(func.count()).select_from(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id,
                                                                                       ResearchTaskStep.plan_version == step.plan_version,
                                                                                       ResearchTaskStep.position > step.position))
    task_status = "queued" if status == "completed" and remaining else status
    await _transition(db, task, task.version, "step.completed" if task_status == "queued" else "task." + status,
                      payload={"job_id": job.job_id, "step_id": str(step.id), "plan_version": step.plan_version},
                      guards=(ResearchTask.lease_expires_at > now(), ResearchTask.lease_token == claim["token"]),
                      status=task_status, error=error, lease_token=None, lease_expires_at=None,
                      budget_usage=charge_elapsed(task, job.started_at, now()),
                      stop_confirmed=cancelled and physical_stop_confirmed and not await has_unconfirmed_execution(db, task))
    stamp = now()
    job.status, job.completed_at = status, stamp
    job.error, job.error_class = error, "task_execution_failed" if failed else None
    if status == "completed":
        from app.services.durable_research_records import prepare_job_result
        from app.services.server_evidence import build_research_job_attestation
        job.result = await asyncio.to_thread(prepare_job_result, job_id=job.job_id, owner_id=job.user_id, result=result)
        job.attestation = build_research_job_attestation(**job_attestation_args(job))
        step.result_job_id = job.job_id
    # Cancelled, failed and fenced output is never accepted as task evidence.
    step.status, step.error = status, error
    ref.disposition, ref.completed_at = status if physical_stop_confirmed else "interrupted", stamp
    await db.commit()
    return True


async def recover_expired(db: AsyncSession) -> int:
    ids = list(await db.scalars(select(ResearchTask.id).where(ResearchTask.status.in_({"running", "cancel_requested"}),
                                                            ResearchTask.mode == "execute", ResearchTask.execution_protocol.in_(SUPPORTED_EXECUTION_PROTOCOLS),
                                                            ResearchTask.workflow != "union3_registered",
                                                            ResearchTask.lease_expires_at <= now()).limit(100)))
    recovered = 0
    for task_id in ids:
        try:
            task = await db.get(ResearchTask, task_id)
            if task is None or task.status not in {"running", "cancel_requested"}:
                continue
            if not await _lock_active_owner(db, task.user_id):
                await db.rollback()
                continue
            cancelled = task.status == "cancel_requested"
            message = "Executor lease expired; physical stop is unconfirmed. Retry runs the step again."
            token = task.lease_token
            await _transition(db, task, task.version, "task.interrupted", status="cancelled" if cancelled else "failed",
                              lease_token=None, lease_expires_at=None, stop_confirmed=False, error=message)
            step = await _current_step(db, task)
            step.status, step.error = "cancelled" if cancelled else "failed", message
            refs = (await db.scalars(select(ResearchTaskExecutionRef).where(ResearchTaskExecutionRef.step_id == step.id,
                                                                         ResearchTaskExecutionRef.lease_token == token,
                                                                         ResearchTaskExecutionRef.disposition == "running"))).all()
            for ref in refs:
                ref.disposition, ref.completed_at = "interrupted", now()
                job = await db.get(ResearchJob, ref.job_id)
                if job is not None:
                    task.budget_usage = charge_elapsed(task, job.started_at, now())
                    job.status, job.error, job.error_class = "failed", message, "executor_interrupted"
                    job.completed_at = now()
            await db.commit()
            recovered += 1
        except TaskError:
            await db.rollback()
        except Exception as exc:
            # One unreadable row must not stop lease recovery for the others.
            await db.rollback()
            logger.warning("Lease recovery skipped research task %s (%s)", task_id, type(exc).__name__)
    return recovered


async def _execute(claim: dict) -> dict:
    from app.services.ai_tools import execute_tool
    return await execute_tool(claim["tool_name"], claim["args"], user_id=str(claim["owner_id"]),
                              python_session_id="research-task-" + str(claim["task_id"]))


_FORMAL_SCAN_MAX_ACTIVE = 1000
_FORMAL_SCAN_CURSOR = 0


def _rotating_window(ids: list, limit: int, cursor: int) -> tuple[list, int]:
    """A bounded slice of ``ids`` that advances every scan.

    Union3 tasks can wait for input indefinitely; a fixed "first N" window
    would let N long-lived tasks starve every newer one.
    """
    if limit <= 0 or len(ids) <= limit:
        return list(ids), 0
    start = cursor % len(ids)
    return (ids + ids)[start:start + limit], (start + limit) % len(ids)


async def run_pending_once(session_factory, *, executor: Callable[[dict], Awaitable[dict]] | None = None, limit: int = 10) -> int:
    """Run bounded workflow steps; safe to call from multiple processes.

    Every task is handled in isolation: one task that cannot be reconciled,
    claimed or finished never ends the scan for the tasks of other owners.
    """
    global _FORMAL_SCAN_CURSOR
    async with session_factory() as db:
        await recover_expired(db)
        active_formal_ids = list(await db.scalars(select(ResearchTask.id).where(ResearchTask.mode == "execute",
            ResearchTask.execution_protocol.in_(SUPPORTED_EXECUTION_PROTOCOLS), ResearchTask.workflow == "union3_registered",
            ResearchTask.status.in_({"queued", "running", "cancel_requested", "waiting_for_input"}))
            .order_by(ResearchTask.created_at, ResearchTask.id).limit(_FORMAL_SCAN_MAX_ACTIVE)))
    formal_ids, _FORMAL_SCAN_CURSOR = _rotating_window(active_formal_ids, limit, _FORMAL_SCAN_CURSOR)
    if formal_ids:
        from app.services.research_tasks.formal import reconcile, run_existing_control_once
        for task_id in formal_ids:
            try:
                try:
                    async with session_factory() as db:
                        task = await db.get(ResearchTask, task_id)
                        if task and await _lock_active_owner(db, task.user_id):
                            await db.refresh(task)
                            await reconcile(db, task)
                            await db.commit()
                except TaskError as exc:
                    if exc.message.startswith("Task changed;"):
                        continue
                    async with session_factory() as db:
                        task = await db.get(ResearchTask, task_id)
                        if task and await _lock_active_owner(db, task.user_id):
                            await _transition(db, task, task.version, "task.integrity_failed", status="failed", error=exc.message)
                            await db.commit()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Union3 task %s was skipped by this scan (%s)", task_id, type(exc).__name__)
        try:
            await run_existing_control_once(session_factory)
        except asyncio.CancelledError:
            raise
        except Exception:
            # Control recovery belongs to the Union3 lane; inline tasks of
            # every other owner must still be claimed below.
            logger.exception("Union3 control recovery failed; inline tasks continue")
    queued = (ResearchTask.status == "queued", ResearchTask.workflow != "union3_registered", ResearchTask.mode == "execute")
    completed = claimed = 0
    seen: set[uuid.UUID] = set()
    for _window in range(SCAN_LOOKAHEAD_WINDOWS):
        async with session_factory() as db:
            # Tasks this scan already examined that are still queued (inactive
            # owner, other protocol, a transient error) are stepped over, so
            # they cannot keep later tasks out of the window.
            lingering = int(await db.scalar(select(func.count()).select_from(ResearchTask)
                                            .where(ResearchTask.id.in_(seen), *queued)) or 0) if seen else 0
            page = list(await db.scalars(select(ResearchTask.id).where(*queued)
                .order_by(ResearchTask.created_at, ResearchTask.id).offset(lingering).limit(limit)))
        fresh = [task_id for task_id in page if task_id not in seen]
        for task_id in fresh:
            if claimed >= limit:
                break
            seen.add(task_id)
            try:
                async with session_factory() as db:
                    claim = await _claim(db, task_id)
                if claim is None:
                    continue
                claimed += 1
                try:
                    result = await asyncio.wait_for((executor or _execute)(claim), timeout=claim.get("timeout_seconds", 240))
                    error, physical_stop_confirmed = None, True
                except asyncio.CancelledError:
                    # Preserve running state for lease recovery; no false stop confirmation.
                    raise
                except Exception as exc:
                    logger.warning("Research task execution failed (%s)", type(exc).__name__)
                    result, error = None, "Tool execution failed: " + type(exc).__name__
                    physical_stop_confirmed = not isinstance(exc, TimeoutError)
                # A cancel request may race with completion. Retry only the database
                # acceptance; never execute the scientific tool a second time here.
                for attempt in range(3):
                    try:
                        async with session_factory() as db:
                            completed += int(await _finish(db, claim, result, error, physical_stop_confirmed=physical_stop_confirmed))
                        break
                    except TaskError as exc:
                        if exc.status_code != 409 or attempt == 2:
                            raise
            except asyncio.CancelledError:
                raise
            except TaskError as exc:
                if exc.status_code != 409:
                    logger.warning("Research task %s was skipped by this scan (%s)", task_id, exc.message)
            except Exception as exc:
                # Infrastructure trouble is not a verdict on the task: it stays
                # queued for the next scan while the other tasks proceed.
                logger.warning("Research task %s could not be processed in this scan (%s)", task_id, type(exc).__name__)
        if claimed >= limit or not fresh or len(page) < limit:
            break
    return completed


async def run_coordinator(stop_event: asyncio.Event, session_factory=None) -> None:
    """Lifecycle hook: recover from the durable queue, then poll without Redis."""
    if session_factory is None:
        from app.models.database import async_session
        session_factory = async_session
    while not stop_event.is_set():
        try:
            await run_pending_once(session_factory)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Research task coordinator scan failed; durable work remains queued")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=1.0)
        except TimeoutError:
            pass
