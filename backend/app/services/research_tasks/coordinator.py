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

from app.models.research_records import ResearchJob
from app.models.schemas import User
from app.models.task_records import (
    ResearchTask, ResearchTaskEvent, ResearchTaskExecutionRef, ResearchTaskPlan,
    ResearchTaskStep,
)
from app.services.research_tasks.contracts import PlanCreate, TaskCreate
from app.services.research_tasks.workflows import WORKFLOWS, execution_input, normalize_inputs, runtime_manifest, step_definitions

logger = logging.getLogger(__name__)
ACTIVE = {"queued", "running", "cancel_requested"}
LEASE_SECONDS = 300


class TaskError(Exception):
    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
        self.message = message
        super().__init__(message)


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


async def owned_task(db: AsyncSession, owner_id: uuid.UUID, task_id: uuid.UUID) -> ResearchTask:
    row = await db.scalar(select(ResearchTask).where(ResearchTask.id == task_id, ResearchTask.user_id == owner_id))
    if row is None:
        raise TaskError(404, "Research task not found")
    return row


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


async def _add_plan(db: AsyncSession, task: ResearchTask, inputs: dict, version: int) -> None:
    try:
        inputs = normalize_inputs(task.workflow, inputs)
    except ValueError as exc:
        raise TaskError(422, "Inputs do not match this task's scientific workflow") from exc
    definitions = step_definitions(task.workflow, inputs, title=task.title)
    try:
        manifest = runtime_manifest(task.workflow)
    except OSError as exc:
        raise TaskError(409, "Workflow source or bundled scientific data is unavailable") from exc
    db.add(ResearchTaskPlan(task_id=task.id, version=version, inputs=inputs,
                           inputs_hash=_plan_hash(task, version, inputs, manifest, definitions),
                           runtime_manifest=manifest, steps=definitions, created_at=now()))
    await db.flush()
    for definition in definitions:
        db.add(ResearchTaskStep(task_id=task.id, plan_version=version, **definition,
                               inputs_hash=digest(definition["inputs"]), status="pending"))


async def create_task(db: AsyncSession, owner_id: uuid.UUID, command: TaskCreate) -> ResearchTask:
    if not await _lock_active_owner(db, owner_id):
        raise TaskError(403, "Account is not active")
    request_hash = digest(command.model_dump(exclude={"idempotency_key"}))
    existing = await db.scalar(select(ResearchTask).where(ResearchTask.user_id == owner_id, ResearchTask.idempotency_key == command.idempotency_key))
    if existing:
        if existing.request_hash != request_hash:
            raise TaskError(409, "Idempotency key was already used for different task inputs")
        return existing
    stamp = now()
    task = ResearchTask(id=uuid.uuid4(), user_id=owner_id, title=command.title, goal=command.goal,
                        workflow=command.workflow, status="draft", version=1, current_plan_version=1,
                        idempotency_key=command.idempotency_key, request_hash=request_hash, event_seq=1,
                        stop_confirmed=False, created_at=stamp, updated_at=stamp)
    try:
        db.add(task)
        await db.flush()
        await _add_plan(db, task, command.inputs.model_dump(), 1)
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
            valid = plan.steps == step_definitions(task.workflow, plan.inputs, title=task.title) and plan.runtime_manifest == runtime_manifest(task.workflow)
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
    if task.status in ACTIVE:
        raise TaskError(409, "Finish or cancel the active plan before creating a new plan version")
    version = task.current_plan_version + 1
    await _transition(db, task, command.expected_version, "plan.created", payload={"plan_version": version},
                      status="draft", current_plan_version=version, error=None, cancel_requested_at=None,
                      stop_confirmed=False, lease_token=None, lease_expires_at=None)
    await _add_plan(db, task, command.inputs.model_dump(), version)
    await db.commit()
    return task


async def start_task(db: AsyncSession, owner_id: uuid.UUID, task_id: uuid.UUID, expected_version: int) -> ResearchTask:
    if not await _lock_active_owner(db, owner_id):
        raise TaskError(403, "Account is not active")
    task = await owned_task(db, owner_id, task_id)
    if task.status != "draft":
        raise TaskError(409, "Only a draft plan can be started")
    step = await _current_step(db, task)
    await _validate_plan(db, task, step)
    await _transition(db, task, expected_version, "task.queued", status="queued", error=None)
    await db.commit()
    return task


async def cancel_task(db: AsyncSession, owner_id: uuid.UUID, task_id: uuid.UUID, expected_version: int) -> ResearchTask:
    if not await _lock_active_owner(db, owner_id):
        raise TaskError(403, "Account is not active")
    task = await owned_task(db, owner_id, task_id)
    if task.status not in {"draft", "queued", "running"}:
        raise TaskError(409, "Task cannot be cancelled in its current state")
    running = task.status == "running"
    await _transition(db, task, expected_version, "task.cancel_requested" if running else "task.cancelled",
                      status="cancel_requested" if running else "cancelled", cancel_requested_at=now(),
                      stop_confirmed=not running)
    if not running:
        step = await _current_step(db, task)
        step.status = "cancelled"
    await db.commit()
    return task


async def retry_task(db: AsyncSession, owner_id: uuid.UUID, task_id: uuid.UUID, expected_version: int) -> ResearchTask:
    if not await _lock_active_owner(db, owner_id):
        raise TaskError(403, "Account is not active")
    task = await owned_task(db, owner_id, task_id)
    if task.status not in {"failed", "cancelled"}:
        raise TaskError(409, "Only failed or cancelled tasks can be retried")
    step = await _current_step(db, task)
    await _validate_plan(db, task, step)
    await _transition(db, task, expected_version, "task.retry_queued", status="queued", error=None,
                      cancel_requested_at=None, stop_confirmed=False, lease_token=None, lease_expires_at=None)
    step.status, step.error, step.result_job_id = "pending", None, None
    await db.commit()
    return task


async def serialize_task(db: AsyncSession, task: ResearchTask, *, detailed: bool = True) -> dict:
    result = {"id": str(task.id), "title": task.title, "goal": task.goal, "workflow": task.workflow,
              "status": task.status, "version": task.version, "current_plan_version": task.current_plan_version,
              "scientific_status": "partial" if task.status == "completed" else "failed" if task.status == "failed" else "unverified",
              "publication_ready": False, "can_start": task.status == "draft",
              "can_cancel": task.status in {"draft", "queued", "running"},
              "can_retry": task.status in {"failed", "cancelled"}, "stop_confirmed": task.stop_confirmed,
              "error": task.error, "created_at": _date(task.created_at), "updated_at": _date(task.updated_at),
              "plans": [], "steps": [], "executions": []}
    if not detailed:
        return result
    plans = (await db.scalars(select(ResearchTaskPlan).where(ResearchTaskPlan.task_id == task.id).order_by(ResearchTaskPlan.version))).all()
    steps = (await db.scalars(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id).order_by(ResearchTaskStep.plan_version, ResearchTaskStep.position))).all()
    refs = (await db.scalars(select(ResearchTaskExecutionRef).join(ResearchTaskStep, ResearchTaskStep.id == ResearchTaskExecutionRef.step_id)
                             .where(ResearchTaskStep.task_id == task.id).order_by(ResearchTaskExecutionRef.started_at))).all()
    result["plans"] = [{"version": row.version, "inputs": row.inputs, "inputs_hash": row.inputs_hash,
                          "runtime_manifest": row.runtime_manifest, "created_at": _date(row.created_at)} for row in plans]
    result["steps"] = [{"id": str(row.id), "plan_version": row.plan_version, "key": row.key, "tool_name": row.tool_name,
                         "inputs": row.inputs, "position": row.position, "dependencies": row.dependencies,
                         "status": row.status, "result_job_id": row.result_job_id, "error": row.error} for row in steps]
    result["executions"] = [{"id": str(row.id), "step_id": str(row.step_id), "attempt": row.attempt,
                              "job_id": row.job_id, "disposition": row.disposition,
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
    return {**execution_input(step, predecessors), "_task_execution_binding": {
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
    selected_version = plan_version or task.current_plan_version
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
            "read_only": True, "new_turn_claim_trust": False, "publication_ready": False,
            "scientific_status": "partial", "result": results[-1]["result"], "step_results": results}


async def _claim(db: AsyncSession, task_id: uuid.UUID) -> dict | None:
    task = await db.get(ResearchTask, task_id)
    if task is None or task.status != "queued":
        return None
    if not await _lock_active_owner(db, task.user_id):
        return None
    step = await _current_step(db, task)
    try:
        await _validate_plan(db, task, step)
        predecessors = await _predecessors(db, task, step)
        if task.workflow == "desi_dr2_bao_lcdm" and predecessors:
            planned = predecessors[0]["result"].get("research_plan") or {}
            if (planned.get("candidate_dataset_keys") != ["desi_dr2_bao"]
                    or planned.get("model_families") != ["lcdm"]):
                raise TaskError(409, "Research planner scope does not match the fixed DESI DR2 BAO-only LCDM task")
        args = await _bound_input(db, task, step, predecessors)
    except TaskError as exc:
        await _transition(db, task, task.version, "task.integrity_failed", status="failed", error=exc.message)
        step.status, step.error = "failed", exc.message
        await db.commit()
        return None
    token = str(uuid.uuid4())
    stamp = now()
    job_id = "task-" + uuid.uuid4().hex
    await _transition(db, task, task.version, "step.started", payload={"step_id": str(step.id), "job_id": job_id},
                      status="running", lease_token=token, lease_expires_at=stamp + timedelta(seconds=LEASE_SECONDS))
    attempt = int(await db.scalar(select(func.max(ResearchTaskExecutionRef.attempt)).where(ResearchTaskExecutionRef.step_id == step.id)) or 0) + 1
    job = ResearchJob(job_id=job_id, user_id=task.user_id, tool_name=step.tool_name,
                      inputs_hash=digest(args), args=args, args_replayable=True,
                      description=task.title, status="running", background_backend="task_inline",
                      created_at=stamp, started_at=stamp)
    db.add(job)
    await db.flush()
    db.add(ResearchTaskExecutionRef(step_id=step.id, attempt=attempt, job_id=job_id, lease_token=token,
                                   disposition="running", started_at=stamp))
    step.status = "running"
    await db.commit()
    return {"task_id": task.id, "owner_id": task.user_id, "step_id": step.id,
            "job_id": job_id, "token": token, "args": args, "tool_name": step.tool_name, "plan_version": step.plan_version}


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
                      stop_confirmed=cancelled and physical_stop_confirmed)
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
    ref.disposition, ref.completed_at = status, stamp
    await db.commit()
    return True


async def recover_expired(db: AsyncSession) -> int:
    ids = list(await db.scalars(select(ResearchTask.id).where(ResearchTask.status.in_({"running", "cancel_requested"}),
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
                    job.status, job.error, job.error_class = "failed", message, "executor_interrupted"
                    job.completed_at = now()
            await db.commit()
            recovered += 1
        except TaskError:
            await db.rollback()
    return recovered


async def _execute(claim: dict) -> dict:
    from app.services.ai_tools import execute_tool
    return await execute_tool(claim["tool_name"], claim["args"], user_id=str(claim["owner_id"]),
                              python_session_id="research-task-" + str(claim["task_id"]))


async def run_pending_once(session_factory, *, executor: Callable[[dict], Awaitable[dict]] | None = None, limit: int = 10) -> int:
    """Run bounded workflow steps; safe to call from multiple processes."""
    async with session_factory() as db:
        await recover_expired(db)
        ids = list(await db.scalars(select(ResearchTask.id).where(ResearchTask.status == "queued").order_by(ResearchTask.created_at).limit(limit)))
    completed = 0
    for task_id in ids:
        try:
            async with session_factory() as db:
                claim = await _claim(db, task_id)
            if claim is None:
                continue
            try:
                result = await asyncio.wait_for((executor or _execute)(claim), timeout=240)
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
        except TaskError as exc:
            if exc.status_code != 409:
                raise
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
