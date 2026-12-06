"""Task adapter over the original Union3 Audit, HTTPS Worker and verifier.

No primary computation, lease allocation, scientific gate, human approval or
Evidence Pack signing is implemented here. Those remain in their existing lane.
"""
from __future__ import annotations

import logging
import uuid
from datetime import timezone
from sqlalchemy import select

from app.models.claim_audit_records import ClaimAudit, EvidencePack
from app.models.research_records import ResearchJob
from app.models.task_records import ResearchTask, ResearchTaskExecutionRef, ResearchTaskPlan, ResearchTaskRecordLink, ResearchTaskStep
from app.models.worker_records import ScienceExecutionAttempt
from app.models.workspace_records import SourceDocument, SourceExtraction
from app.services.research_tasks.budgets import SUPPORTED_EXECUTION_PROTOCOLS, worker_elapsed_usage
from app.services.research_tasks.projection import link_record

logger = logging.getLogger(__name__)


def registry_binding(inputs):
    from app.services.union3_research_loop import get_worker_execution_binding, get_registered_dataset_pins
    from app.services.workflow_registry_v2 import WorkflowRegistryError
    try:
        return {"workflow": get_worker_execution_binding(inputs["workflow_key"]),
                "dataset_pins": get_registered_dataset_pins(inputs["workflow_key"])}
    except WorkflowRegistryError as exc:
        return {"unavailable": exc.code}


async def source_binding(db, task, inputs):
    """Freeze source identity using original owned records, not browser hashes."""
    from app.services.research_tasks.coordinator import TaskError
    source = await db.get(SourceDocument, uuid.UUID(inputs["source_document_id"]))
    if source is None or source.user_id != task.user_id or source.workspace_id != task.workspace_id:
        raise TaskError(404, "Source document not found in this task workspace")
    extractions = list(await db.scalars(select(SourceExtraction).where(SourceExtraction.source_document_id == source.id,
                                             SourceExtraction.user_id == task.user_id).order_by(SourceExtraction.created_at.desc())))
    from app.services.union3_research_loop import UNION3_EXTRACTION_SCHEMA_VERSION, UNION3_READER_VERSION
    extraction = next((item for item in extractions if item.schema_version == UNION3_EXTRACTION_SCHEMA_VERSION and item.reader_version == UNION3_READER_VERSION), None)
    # A draft may explain missing input, but cannot manufacture a candidate.
    return {"source_document_id": str(source.id), "source_hash": source.source_document_hash,
            "source_extraction_id": str(extraction.id) if extraction else None,
            "extraction_payload_hash": extraction.extraction_payload_hash if extraction else None}


async def current_audit(db, task, version=None):
    link = await db.scalar(select(ResearchTaskRecordLink).where(ResearchTaskRecordLink.task_id == task.id,
        ResearchTaskRecordLink.record_kind == "audit", ResearchTaskRecordLink.plan_version == (version or task.current_plan_version)))
    if link is None:
        return None
    from app.services.research_tasks.coordinator import TaskError
    audit = await db.get(ClaimAudit, uuid.UUID(link.record_id))
    if audit is None or audit.user_id != task.user_id or audit.workspace_id != task.workspace_id:
        raise TaskError(409, "Original Audit binding is missing or changed")
    await validate_audit_link(db, task, audit, link.plan_version)
    return audit


async def validate_audit_link(db, task, audit, version):
    from app.services.research_tasks.coordinator import TaskError, _validate_plan
    plan = await db.scalar(select(ResearchTaskPlan).where(ResearchTaskPlan.task_id == task.id, ResearchTaskPlan.version == version))
    step = await db.scalar(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id,
        ResearchTaskStep.plan_version == version, ResearchTaskStep.key == "submit_registered"))
    if plan is None or step is None:
        raise TaskError(409, "Original Audit has no immutable task plan")
    await _validate_plan(db, task, step, for_execution=False)
    source = plan.runtime_manifest.get("source_binding") or {}
    registry = (plan.runtime_manifest.get("registered_binding") or {}).get("workflow") or {}
    if (str(audit.source_document_id) != plan.inputs["source_document_id"] or
            (audit.atomic_claim or {}).get("candidate_id") != plan.inputs["candidate_id"] or
            audit.workflow_id != plan.inputs["workflow_key"] or
            str(audit.source_extraction_id) != source.get("source_extraction_id") or
            any(getattr(audit, key) != registry.get(key) for key in ("workflow_version", "registry_epoch", "registry_entry_hash", "entrypoint_id"))):
        raise TaskError(409, "Original Audit no longer matches the frozen plan binding")


async def submit(db, task):
    from app.services.research_tasks.coordinator import TaskError, _transition, _validate_plan
    from app.services.union3_research_loop import Union3ResearchLoopError, _require_union3_feature_gates, create_union3_reproduction_audit
    audit = await current_audit(db, task)
    if audit is not None:
        return audit
    plan = await db.scalar(select(ResearchTaskPlan).where(ResearchTaskPlan.task_id == task.id, ResearchTaskPlan.version == task.current_plan_version))
    step = await db.scalar(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id,
                           ResearchTaskStep.plan_version == task.current_plan_version, ResearchTaskStep.key == "submit_registered"))
    await _validate_plan(db, task, step)
    frozen_source = plan.runtime_manifest.get("source_binding")
    if frozen_source != await source_binding(db, task, plan.inputs):
        raise TaskError(409, "The registered source changed; create a new immutable plan")
    if not frozen_source.get("source_extraction_id"):
        await _transition(db, task, task.version, "task.waiting_for_input", status="waiting_for_input", pending_reason="source_extraction_required")
        return None
    prior = await db.scalar(select(ResearchTaskRecordLink).where(ResearchTaskRecordLink.task_id == task.id,
        ResearchTaskRecordLink.record_kind == "audit", ResearchTaskRecordLink.plan_version < task.current_plan_version)
        .order_by(ResearchTaskRecordLink.plan_version.desc()).limit(1))
    try:
        _require_union3_feature_gates()
        audit, job = await create_union3_reproduction_audit(db, user_id=task.user_id, workspace_id=task.workspace_id,
            source_document_id=uuid.UUID(plan.inputs["source_document_id"]), candidate_id=plan.inputs["candidate_id"],
            workflow_key=plan.inputs["workflow_key"], supersedes_audit_id=uuid.UUID(prior.record_id) if prior else None, commit=False)
    except Union3ResearchLoopError as exc:
        if exc.status_code >= 500 or exc.status_code == 429:
            if task.pending_reason != exc.code:
                await _transition(db, task, task.version, "task.pending", status="queued", pending_reason=exc.code)
            return None
        raise TaskError(exc.status_code, str(exc)) from exc
    await link_record(db, task, "audit", audit.id, task.current_plan_version)
    await link_record(db, task, "job", job.job_id, task.current_plan_version)
    step.status, step.result_job_id = "completed", job.job_id
    await _transition(db, task, task.version, "audit.linked", status="queued", pending_reason="waiting_for_worker",
                      payload={"audit_id": str(audit.id), "job_id": job.job_id, "plan_version": task.current_plan_version})
    return audit


async def request_cancel(db, task):
    """Reuse the existing Audit cancellation service and original ACK protocol."""
    from app.services.claim_audit_lifecycle import cancel_owned_audit
    audit = await current_audit(db, task)
    if audit and audit.lifecycle_status in {"QUEUED", "RUNNING"}:
        await cancel_owned_audit(db, user_id=task.user_id, audit_id=audit.id, commit=False, task_command=True)
    attempts = [] if audit is None else list(await db.scalars(select(ScienceExecutionAttempt).where(
        ScienceExecutionAttempt.audit_id == audit.id, ScienceExecutionAttempt.user_id == task.user_id)))
    return (any(row.status in {"LEASED", "RUNNING"} for row in attempts),
            not any(row.status in {"LEASED", "RUNNING", "EXPIRED"} for row in attempts))


async def retry(db, task):
    from app.services.research_tasks.coordinator import TaskError
    from app.services.union3_research_loop import Union3ResearchLoopError, retry_union3_reproduction_audit
    audit = await current_audit(db, task)
    if audit is None:
        return
    if task.pending_reason in {"control_interrupted", "control_finalization_withheld"} and audit.lifecycle_status in {"RUNNING", "COMPLETED"}:
        return  # resume the next control stage; never restart the primary job
    try:
        await retry_union3_reproduction_audit(db, audit_id=audit.id, user_id=task.user_id, commit=False, task_command=True)
    except Union3ResearchLoopError as exc:
        raise TaskError(exc.status_code, str(exc)) from exc


async def reconcile(db, task):
    """Refresh task lifecycle from durable source records; append observed events."""
    from app.services.research_tasks.coordinator import _transition, now, has_unconfirmed_execution
    audit = await current_audit(db, task)
    if audit is None:
        if task.status == "queued":
            audit = await submit(db, task)
        if audit is None:
            return
    steps = {row.key: row for row in await db.scalars(select(ResearchTaskStep).where(
        ResearchTaskStep.task_id == task.id, ResearchTaskStep.plan_version == task.current_plan_version))}
    primary = steps["primary_compute"]
    attempts = list(await db.scalars(select(ScienceExecutionAttempt).where(ScienceExecutionAttempt.audit_id == audit.id,
                       ScienceExecutionAttempt.user_id == task.user_id).order_by(ScienceExecutionAttempt.attempt_number)))
    for attempt in attempts:
        await link_record(db, task, "attempt", attempt.id, task.current_plan_version)
        ref = await db.scalar(select(ResearchTaskExecutionRef).where(ResearchTaskExecutionRef.science_attempt_id == attempt.id))
        if ref is None:
            previous = await db.scalar(select(ResearchTaskExecutionRef).where(ResearchTaskExecutionRef.step_id == primary.id)
                                    .order_by(ResearchTaskExecutionRef.attempt.desc()).limit(1))
            ref = ResearchTaskExecutionRef(step_id=primary.id, attempt=attempt.attempt_number, job_id=attempt.job_id,
                science_attempt_id=attempt.id, previous_execution_ref_id=previous.id if previous else None,
                lease_token=attempt.lease_id, disposition=attempt.status.lower(), started_at=attempt.created_at,
                completed_at=attempt.completed_at)
            db.add(ref)
            await db.flush()
            await _transition(db, task, task.version, "execution.observed", payload={"attempt_id": str(attempt.id), "job_id": attempt.job_id,
                "attempt_number": attempt.attempt_number, "attempt_status": attempt.status})
        elif ref.disposition != attempt.status.lower():
            ref.disposition, ref.completed_at = attempt.status.lower(), attempt.completed_at
            await _transition(db, task, task.version, "execution.updated", payload={"attempt_id": str(attempt.id), "attempt_status": attempt.status})
    for job_id in audit.child_job_ids or []:
        job = await db.get(ResearchJob, job_id)
        if job is not None and job.user_id == task.user_id:
            await link_record(db, task, "job", job_id, task.current_plan_version)
    packs = list(await db.scalars(select(EvidencePack).where(EvidencePack.audit_id == audit.id, EvidencePack.user_id == task.user_id)))
    for pack in packs:
        await link_record(db, task, "evidence_pack", pack.id, task.current_plan_version)
    active = any(row.status in {"LEASED", "RUNNING"} for row in attempts)
    expired_unconfirmed = any(row.status == "EXPIRED" or (row.status in {"LEASED", "RUNNING"} and
        (row.lease_expires_at.replace(tzinfo=timezone.utc) if row.lease_expires_at.tzinfo is None else row.lease_expires_at) <= now()) for row in attempts)
    successful = next((row for row in reversed(attempts) if row.status == "SUCCEEDED"), None)
    primary.status = "completed" if successful else "running" if active else "pending"
    primary.result_job_id = successful.job_id if successful else None
    verify_step, review_step = steps["independent_verification"], steps["review_and_pack"]
    verify_step.status = "completed" if audit.independent_verification_job_id else "pending"
    verify_step.result_job_id = audit.independent_verification_job_id
    review_step.status = "completed" if any(pack.status == "FINALIZED" for pack in packs) else "pending"
    status, pending, stop = task.status, task.pending_reason, task.stop_confirmed
    if task.status == "cancel_requested" or audit.lifecycle_status == "CANCELLED":
        active = any(row.status in {"LEASED", "RUNNING"} and
            (row.lease_expires_at.replace(tzinfo=timezone.utc) if row.lease_expires_at.tzinfo is None else row.lease_expires_at) > now() for row in attempts)
        status, pending = ("cancel_requested", "waiting_for_worker_stop") if active else ("cancelled", None)
        stop = not active and not expired_unconfirmed and not await has_unconfirmed_execution(db, task)
    elif audit.lifecycle_status in {"FAILED_RETRYABLE", "FAILED_FINAL"}:
        status, pending = "failed", audit.error_class
        primary.status = "failed"
    elif audit.lifecycle_status == "COMPLETED":
        if audit.machine_support_eligible and audit.review_status in {"PENDING", "CHANGES_REQUESTED"}:
            status, pending, review_step.status = "waiting_for_input", "human_review_required", "waiting_for_input"
        elif audit.machine_support_eligible and audit.review_status == "APPROVED" and not packs:
            status, pending = "running", "waiting_for_evidence_pack"
        else:
            status, pending = "completed", None
            if review_step.status != "completed":
                review_step.status = "withheld"
            if not audit.independent_verification_job_id:
                verify_step.status = "withheld"
    else:
        status, pending = ("running", "waiting_for_independent_verification") if successful else ("running", None) if active else ("queued", "waiting_for_worker")
        if task.pending_reason == "control_retry_backoff":
            pending = "control_retry_backoff"
    usage = await worker_elapsed_usage(db, task)
    changed = status != task.status or pending != task.pending_reason or stop != task.stop_confirmed
    if changed:
        await _transition(db, task, task.version, "audit.observed", status=status, pending_reason=pending,
                          error=audit.error, stop_confirmed=stop, budget_usage=usage,
                          payload={"audit_id": str(audit.id), "audit_status": audit.lifecycle_status,
                                   "scientific_verdict": audit.scientific_verdict, "review_status": audit.review_status})
    elif usage != task.budget_usage:
        # Usage is derived from original attempts; no scientific verdict changes.
        task.budget_usage = usage


async def run_existing_control_once(session_factory):
    """DB recovery for the original verifier/finalizer when queue notification is lost.

    Control functions are exactly the existing implementations. The primary
    numerical calculation remains on the signed HTTPS Worker only.
    """
    from app.services.worker_protocol import reconcile_expired_attempts
    from app.services.research_tasks.control import recover_control_leases
    from app.services.union3_research_loop import Union3ResearchLoopError, verify_union3_attempt, finalize_union3_audit, mark_union3_verification_withheld
    async with session_factory() as db:
        await recover_control_leases(db)
        await reconcile_expired_attempts(db)
        # UUID encoding differs between SQLite and PostgreSQL; collect validated
        # IDs through the link table instead of dialect-specific string casts.
        links = list(await db.scalars(select(ResearchTaskRecordLink).join(ResearchTask).where(
            ResearchTaskRecordLink.record_kind == "audit", ResearchTask.mode == "execute",
            ResearchTask.execution_protocol.in_(SUPPORTED_EXECUTION_PROTOCOLS),
            ResearchTask.workflow == "union3_registered", ResearchTask.status.in_({"queued", "running", "waiting_for_input"}))))
        audit_ids = [uuid.UUID(link.record_id) for link in links]
    for audit_id in audit_ids:
        attempt_id = None
        try:
            async with session_factory() as db:
                audit = await db.get(ClaimAudit, audit_id)
                if audit is None:
                    continue
                if audit.lifecycle_status == "RUNNING":
                    attempt = await db.scalar(select(ScienceExecutionAttempt).where(ScienceExecutionAttempt.audit_id == audit_id,
                        ScienceExecutionAttempt.status == "SUCCEEDED").order_by(ScienceExecutionAttempt.attempt_number.desc()).limit(1))
                    if attempt:
                        attempt_id = attempt.id
                        await verify_union3_attempt(db, attempt_id=attempt.id)
                elif audit.lifecycle_status == "COMPLETED" and audit.machine_support_eligible and audit.review_status == "APPROVED" and not audit.reproduction_ready:
                    await finalize_union3_audit(db, audit_id=audit.id)
        except Union3ResearchLoopError as exc:
            if (attempt_id is not None and exc.status_code < 500 and
                    exc.code not in {"claim_audit_cancelled", "claim_audit_not_verifiable"}):
                async with session_factory() as db:
                    await mark_union3_verification_withheld(db, attempt_id=attempt_id, code=exc.code)
            # Infrastructure unavailability does not become a scientific verdict.
            # The task retains the original pending state for subsequent scans.
        except Exception as exc:
            # One Audit's control stage must not end recovery for the others.
            logger.warning("Union3 control recovery skipped audit %s (%s)", audit_id, type(exc).__name__)
