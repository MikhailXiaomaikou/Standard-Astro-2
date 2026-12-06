"""Read original owner-scoped records; never infer science from task completion."""
from __future__ import annotations

import uuid
from sqlalchemy import select

from app.models.claim_audit_records import ClaimAudit, EvidencePack
from app.models.research_records import ResearchJob
from app.models.task_records import ResearchTaskExecutionRef, ResearchTaskRecordLink, ResearchTaskStep
from app.models.worker_records import ScienceExecutionAttempt
from app.services.research_tasks.contracts import ScientificSummary


async def link_record(db, task, kind, record_id, plan_version=None):
    from app.services.research_tasks.coordinator import TaskError, now
    record_id = str(record_id)
    existing = await db.scalar(select(ResearchTaskRecordLink).where(
        ResearchTaskRecordLink.record_kind == kind, ResearchTaskRecordLink.record_id == record_id))
    if existing:
        if existing.task_id != task.id:
            raise TaskError(409, "This original record already belongs to another task")
        return existing
    row = ResearchTaskRecordLink(task_id=task.id, plan_version=plan_version, record_kind=kind,
                                 record_id=record_id, created_at=now())
    db.add(row)
    await db.flush()
    return row


async def original_records(db, task, plan_version=None):
    """Fail closed on a stale/forged cross-owner reference, including old imports."""
    from app.services.research_tasks.coordinator import TaskError
    links = list(await db.scalars(select(ResearchTaskRecordLink).where(ResearchTaskRecordLink.task_id == task.id)))
    items, records = [], {"job": [], "audit": [], "attempt": [], "evidence_pack": []}
    models = {"job": ResearchJob, "audit": ClaimAudit, "attempt": ScienceExecutionAttempt, "evidence_pack": EvidencePack}
    for link in links:
        if plan_version is not None and link.plan_version not in {None, plan_version}:
            continue
        if link.record_kind not in models:
            raise TaskError(409, "Unknown historical record type")
        try:
            key = link.record_id if link.record_kind == "job" else uuid.UUID(link.record_id)
            row = await db.get(models[link.record_kind], key)
        except (ValueError, TypeError):
            row = None
        if row is None or row.user_id != task.user_id:
            raise TaskError(409, "Historical record is missing or its ownership changed")
        if link.record_kind == "audit" and task.workflow == "union3_registered":
            from app.services.research_tasks.formal import validate_audit_link
            await validate_audit_link(db, task, row, link.plan_version)
        if link.record_kind == "job" and task.workspace_id and row.workspace_id != task.workspace_id:
            raise TaskError(409, "Historical job workspace binding changed")
        status = getattr(row, "lifecycle_status", None) or getattr(row, "status", "unknown")
        url = None
        if link.record_kind == "job":
            url = f"/api/jobs/{row.job_id}"
        elif link.record_kind == "audit":
            url = f"/api/research/claim-audits/{row.id}"
        elif link.record_kind == "evidence_pack" and row.status == "FINALIZED":
            url = f"/api/research/evidence-packs/{row.id}/download"
        items.append({"kind": link.record_kind, "id": link.record_id, "plan_version": link.plan_version, "status": status, "url": url})
        records[link.record_kind].append(row)
    # Alpha-1 records predate explicit links. The persisted step/job association
    # is sufficient for read-only lookup, without synthesizing a new history.
    steps = list(await db.scalars(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id,
                    ResearchTaskStep.plan_version == (plan_version if plan_version is not None else task.current_plan_version))))
    job_ids = list(await db.scalars(select(ResearchTaskExecutionRef.job_id).join(ResearchTaskStep)
                    .where(ResearchTaskStep.task_id == task.id,
                           ResearchTaskStep.plan_version == (plan_version if plan_version is not None else task.current_plan_version))))
    known = {row.job_id for row in records["job"]}
    for job_id in job_ids:
        if job_id in known:
            continue
        job = await db.get(ResearchJob, job_id)
        if job is None or job.user_id != task.user_id:
            raise TaskError(409, "Historical execution ownership is invalid")
        records["job"].append(job)
        items.append({"kind": "job", "id": job_id, "plan_version": plan_version or task.current_plan_version,
                      "status": job.status, "url": f"/api/jobs/{job_id}"})
        known.add(job_id)
    return items, records, steps


def withheld_projection(task, reason, terminal_statuses):
    """Lifecycle-only view of a task whose binding to its records is broken.

    No original record is read and nothing scientific is released. A task that
    was still open is shown as failed: it can never run in this state.
    """
    summary = ScientificSummary(status="integrity_failed", reasons=[str(reason)]).model_dump()
    return ({"scientific_summary": summary, "scientific_status": summary["status"], "publication_ready": False,
             "text_release": "withheld", "linked_records": [],
             "projected_status": task.status if task.status in terminal_statuses else "failed"},
            {"job": [], "audit": [], "attempt": [], "evidence_pack": []})


def audit_summary(audit):
    return ScientificSummary(status=(audit.scientific_verdict or "unverified").lower(), source_kind="audit",
        source_id=str(audit.id), scientific_verdict=audit.scientific_verdict, review_status=audit.review_status,
        machine_support_eligible=audit.machine_support_eligible, reproduction_ready=audit.reproduction_ready,
        publication_ready=audit.publication_ready,
        reasons=[str(value) for value in (audit.error_class, audit.progress_stage) if value]).model_dump()


def audit_result(audit):
    """Same durable Audit fields used by the existing workspace/audit views."""
    return {"audit_id": str(audit.id), "lifecycle_status": audit.lifecycle_status,
            "scientific_verdict": audit.scientific_verdict, "review_status": audit.review_status,
            "machine_support_eligible": audit.machine_support_eligible,
            "reproduction_ready": audit.reproduction_ready, "publication_ready": audit.publication_ready,
            "progress_stage": audit.progress_stage, "error": audit.error, "error_class": audit.error_class,
            "evidence_graph": audit.evidence_graph, "fact_check_report": audit.fact_check_report,
            "capability_gaps": audit.capability_gaps, "child_job_ids": audit.child_job_ids,
            "independent_verification_job_id": audit.independent_verification_job_id}


def tool_summary(result, job_id, *, scientific_source=True, source_tool=None):
    # The source is the scientific calculation, never a meta fact-check's
    # publication_ready flag (which only means its quoted facts passed).
    state = result.get("scientific_status") or result.get("chain_tier") or result.get("analysis_status") or result.get("execution_status")
    if not state:
        state = "partial" if result.get("__tool_status__") == "PARTIAL" else "unverified"
    reasons = result.get("publication_gate_reasons") or result.get("gate_reasons") or []
    if not isinstance(reasons, list):
        reasons = [str(reasons)]
    if source_tool == "run_research_matrix":
        scientific_source = False
        reasons = [*reasons, "research_matrix_is_diagnostic_only"]
    elif not scientific_source:
        reasons = [*reasons, "historical_job_is_not_a_whole_study_verdict"]
    return ScientificSummary(status=str(state).lower(), source_kind="tool_result", source_id=job_id,
        publication_ready=scientific_source and result.get("publication_ready") is True,
        reasons=[str(item) for item in reasons]).model_dump()


async def project_task(db, task, plan_version=None):
    from app.services.research_tasks.coordinator import job_attestation_args
    from app.services.server_evidence import verify_research_job_attestation
    from app.services.durable_research_records import hydrate_result
    import asyncio
    links, records, steps = await original_records(db, task, plan_version)
    summary = ScientificSummary().model_dump()
    release = "pending"
    lifecycle = task.status
    if records["audit"]:
        audit = max(records["audit"], key=lambda row: row.created_at)
        summary = audit_summary(audit)
        if audit.lifecycle_status == "COMPLETED":
            # This exposes the original bounded audit outcome, not raw Worker
            # claims. WITHHELD remains visible and never becomes SUPPORTED.
            release = "released"
        elif audit.lifecycle_status in {"FAILED_RETRYABLE", "FAILED_FINAL", "CANCELLED"}:
            release = "withheld"
        if task.mode == "record_only":
            lifecycle = {"FAILED_RETRYABLE": "failed", "FAILED_FINAL": "failed"}.get(audit.lifecycle_status, audit.lifecycle_status.lower())
    else:
        jobs = {row.job_id: row for row in records["job"]}
        source = next((jobs.get(step.result_job_id) for step in steps if step.key in {"run_likelihood", "run_matrix", "compare_anchors", "replay_newton_sfr"}), None)
        if source is None and task.mode == "record_only" and jobs:
            source = max(jobs.values(), key=lambda row: row.created_at)
            lifecycle = source.status.lower()
        if source and str(source.status).lower() == "completed":
            if verify_research_job_attestation(source.attestation, **job_attestation_args(source)):
                try:
                    result = await asyncio.to_thread(hydrate_result, source.result)
                    if isinstance(result, dict):
                        summary = tool_summary(result, source.job_id, scientific_source=task.mode != "record_only", source_tool=source.tool_name)
                        release = "released" if task.mode == "record_only" or all(step.status == "completed" for step in steps) else "pending"
                except (FileNotFoundError, ValueError):
                    summary["status"], release = "integrity_failed", "withheld"
            else:
                summary["status"], release = "integrity_failed", "withheld"
        if release == "released" and task.mode == "execute":
            # Release the final task text only after the same complete
            # predecessor/artifact checks used by GET /result, including the
            # report itself. A valid numerical predecessor is insufficient.
            from app.services.research_tasks.coordinator import TaskError, _verified_step_result
            entries = []
            try:
                for step in sorted(steps, key=lambda row: row.position):
                    if step.dependencies != [entry["step_key"] for entry in entries]:
                        raise TaskError(409, "Plan dependency sequence is incomplete")
                    verified = await _verified_step_result(db, task, step, [
                        {key: value for key, value in entry.items() if key != "step_key"} for entry in entries])
                    entries.append({"step_key": step.key, "id": verified["job_id"], "tool": step.tool_name,
                                    "input": verified["input"], "result": verified["result"]})
            except TaskError:
                release = "withheld"
    return {"scientific_summary": summary, "scientific_status": summary["status"],
            "publication_ready": summary["publication_ready"], "text_release": release,
            "linked_records": links, "projected_status": lifecycle}, records


async def managed_job_release(db, job):
    """Release state of the executable task that governs this job, else None.

    The jobs API uses this so that a task-managed job's stored payload is not
    readable while the task result gate (the same checks as GET /result)
    withholds it. Record-only history and ordinary chat jobs are not governed.
    """
    from app.models.task_records import ResearchTask
    from app.services.research_tasks.coordinator import TaskError, _validate_context
    link = await db.scalar(select(ResearchTaskRecordLink).where(
        ResearchTaskRecordLink.record_kind == "job", ResearchTaskRecordLink.record_id == job.job_id))
    if link is not None:
        task_id, plan_version = link.task_id, link.plan_version
    else:
        # Alpha-1 executions predate explicit record links.
        ref = (await db.execute(select(ResearchTaskStep.task_id, ResearchTaskStep.plan_version)
                                .join(ResearchTaskExecutionRef, ResearchTaskExecutionRef.step_id == ResearchTaskStep.id)
                                .where(ResearchTaskExecutionRef.job_id == job.job_id).limit(1))).first()
        if ref is None:
            return None
        task_id, plan_version = ref
    task = await db.get(ResearchTask, task_id)
    if task is None or task.mode != "execute":
        return None
    try:
        if task.user_id != job.user_id:
            raise TaskError(409, "Historical execution ownership is invalid")
        await _validate_context(db, task)
        projection, _records = await project_task(
            db, task, plan_version if plan_version is not None else task.current_plan_version)
    except TaskError:
        return "withheld"
    return projection["text_release"]
