"""Append owner-checked references to existing history, without inventing a plan.

This adapter never changes an original job, audit, result, signature or verdict.
The new event records when the association was established, not when the old
research allegedly happened. Record-only tasks can never execute or retry.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _source_records(db: AsyncSession, owner_id: uuid.UUID, job_id: str):
    from app.models.claim_audit_records import ClaimAudit, EvidencePack
    from app.models.research_records import ResearchJob
    from app.models.schemas import ChatSession
    from app.models.worker_records import ScienceExecutionAttempt
    from app.models.workspace_records import ResearchWorkspace, SourceDocument, SourceExtraction
    from app.services.research_tasks.coordinator import TaskError

    job = await db.get(ResearchJob, job_id)
    if job is None or job.user_id != owner_id:
        raise TaskError(404, "Research job not found")
    audits = [audit for audit in await db.scalars(select(ClaimAudit).where(ClaimAudit.user_id == owner_id))
              if job_id == audit.independent_verification_job_id or job_id in (audit.child_job_ids or [])]
    if len(audits) > 1:
        raise TaskError(409, "Historical job has ambiguous audit associations")
    audit = audits[0] if audits else None
    job_ids = {job_id}
    if audit:
        child_ids = audit.child_job_ids or []
        if not isinstance(child_ids, list) or not all(isinstance(value, str) and value for value in child_ids):
            raise TaskError(409, "Historical audit has invalid job references")
        job_ids.update(child_ids)
        if audit.independent_verification_job_id:
            job_ids.add(audit.independent_verification_job_id)
    if not all(isinstance(value, str) and value for value in job_ids):
        raise TaskError(409, "Historical audit has invalid job references")
    jobs = list(await db.scalars(select(ResearchJob).where(ResearchJob.job_id.in_(job_ids))))
    if len(jobs) != len(job_ids) or any(row.user_id != owner_id for row in jobs):
        raise TaskError(409, "Historical job association is missing or has a different owner")

    records = [("job", row.job_id) for row in jobs]
    if audit:
        records.append(("audit", str(audit.id)))
    workspaces = {row.workspace_id for row in [*jobs, *audits] if row.workspace_id is not None}
    sessions = {row.session_id for row in [*jobs, *audits] if row.session_id is not None}
    if len(workspaces) > 1 or len(sessions) > 1:
        raise TaskError(409, "Historical workspace or session association is ambiguous")
    for session_id in sessions:
        session = await db.get(ChatSession, session_id)
        if session is None or session.user_id != owner_id:
            raise TaskError(409, "Historical session is missing or has a different owner")
        if session.workspace_id is not None:
            workspaces.add(session.workspace_id)
    if len(workspaces) > 1:
        raise TaskError(409, "Historical session and job workspace disagree")
    for workspace_id in workspaces:
        workspace = await db.get(ResearchWorkspace, workspace_id)
        if workspace is None or workspace.user_id != owner_id:
            raise TaskError(409, "Historical workspace is missing or has a different owner")
    if audit and audit.source_document_id:
        source = await db.get(SourceDocument, audit.source_document_id)
        if source is None or source.user_id != owner_id or source.workspace_id not in workspaces:
            raise TaskError(409, "Historical source association is invalid")
        if audit.source_extraction_id:
            extraction = await db.get(SourceExtraction, audit.source_extraction_id)
            if extraction is None or extraction.user_id != owner_id or extraction.source_document_id != source.id:
                raise TaskError(409, "Historical extraction association is invalid")
    attempts = list(await db.scalars(select(ScienceExecutionAttempt).where(ScienceExecutionAttempt.job_id.in_(job_ids))))
    for attempt in attempts:
        if attempt.user_id != owner_id:
            raise TaskError(409, "Historical execution has a different owner")
        if attempt.audit_id and (audit is None or attempt.audit_id != audit.id):
            raise TaskError(409, "Historical execution has an inconsistent audit association")
        records.append(("attempt", str(attempt.id)))
    if audit:
        for pack in await db.scalars(select(EvidencePack).where(EvidencePack.audit_id == audit.id)):
            if pack.user_id != owner_id:
                raise TaskError(409, "Historical evidence pack has a different owner")
            records.append(("evidence_pack", str(pack.id)))
    return job, audit, sorted(set(records)), next(iter(workspaces), None), next(iter(sessions), None)


async def backfill_legacy_job(db: AsyncSession, owner_id: uuid.UUID, job_id: str, *, apply: bool = True):
    """Associate one proven historical lineage; return a task or dry-run summary.

    The owner write lock also fences concurrent creation and account deletion.
    Missing/ambiguous links fail closed, and repeated runs return the same task.
    Existing task execution ownership always wins over a record-only projection.
    """
    from app.config import settings
    from app.models.task_records import (
        ResearchTask, ResearchTaskEvent, ResearchTaskExecutionRef, ResearchTaskRecordLink, ResearchTaskStep,
    )
    from app.services.research_tasks.coordinator import TaskError, _lock_active_owner, _transition, digest, now

    if apply and not (settings.research_tasks_enabled and settings.research_tasks_record_enabled):
        raise TaskError(503, "Research task record associations are disabled")
    if not await _lock_active_owner(db, owner_id):
        raise TaskError(403, "Account is not active")
    job, audit, records, workspace_id, session_id = await _source_records(db, owner_id, job_id)
    task_ids = set()
    for kind, identity in records:
        link = await db.scalar(select(ResearchTaskRecordLink).where(
            ResearchTaskRecordLink.record_kind == kind, ResearchTaskRecordLink.record_id == identity))
        if link:
            task_ids.add(link.task_id)
    # Alpha 1 execution references predate RecordLink. Reuse their owner,
    # never create a second task that might appear to own the same execution.
    existing = list(await db.scalars(select(ResearchTaskStep.task_id).join(
        ResearchTaskExecutionRef, ResearchTaskExecutionRef.step_id == ResearchTaskStep.id
    ).where(ResearchTaskExecutionRef.job_id.in_([identity for kind, identity in records if kind == "job"]))))
    task_ids.update(existing)
    if len(task_ids) > 1:
        raise TaskError(409, "Historical records already belong to different research tasks")
    task = await db.get(ResearchTask, next(iter(task_ids))) if task_ids else None
    if task and task.user_id != owner_id:
        raise TaskError(409, "Historical task association has a different owner")
    if task and ((workspace_id and task.workspace_id and task.workspace_id != workspace_id)
                 or (session_id and task.chat_session_id and task.chat_session_id != session_id)):
        raise TaskError(409, "Historical task context disagrees with the source records")
    summary = {"job_id": job_id, "existing_task_id": str(task.id) if task else None,
               "record_refs": [{"kind": kind, "id": identity} for kind, identity in records],
               "workspace_id": str(workspace_id) if workspace_id else None,
               "chat_session_id": str(session_id) if session_id else None,
               "plan_reconstructed": False, "execution_takeover": False}
    if not apply:
        await db.rollback()
        return summary
    stamp = now()
    created = task is None
    if created:
        identity = {"owner_id": str(owner_id), "record_kind": "audit" if audit else "job",
                    "record_id": str(audit.id) if audit else job.job_id}
        request_hash = digest(identity)
        key = "legacy-job:" + job_id
        if len(key) > 128:
            key = "legacy-job:" + digest(job_id)
        task = ResearchTask(
            id=uuid.uuid4(), user_id=owner_id, title=(job.description or job.tool_name)[:180],
            goal=audit.claim_text if audit else (job.description or job.tool_name),
            workflow="legacy_record", status=job.status.lower(), version=1,
            current_plan_version=0, idempotency_key=key, request_hash=request_hash, event_seq=1,
            stop_confirmed=False, created_at=stamp, updated_at=stamp,
            workspace_id=workspace_id, chat_session_id=session_id, mode="record_only",
            execution_protocol="legacy-record/1", budget_limits={}, budget_usage={},
            pending_reason="historical_plan_unavailable",
        )
        db.add(task)
        await db.flush()
        db.add(ResearchTaskEvent(task_id=task.id, seq=1, state_version=1,
                                kind="migration.record_linked", payload={**summary, "source_identity": identity}, created_at=stamp))
    added = []
    for kind, identity in records:
        exists = await db.scalar(select(ResearchTaskRecordLink).where(
            ResearchTaskRecordLink.record_kind == kind, ResearchTaskRecordLink.record_id == identity))
        if not exists:
            db.add(ResearchTaskRecordLink(task_id=task.id, plan_version=None, record_kind=kind,
                                          record_id=identity, created_at=stamp))
            added.append({"kind": kind, "id": identity})
    if added and not created:
        await _transition(db, task, task.version, "migration.records_linked", payload={"record_refs": added})
    await db.commit()
    return task
