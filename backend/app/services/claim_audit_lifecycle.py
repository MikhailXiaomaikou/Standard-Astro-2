"""Composable original Audit cancellation, shared by old API and task commands."""
from datetime import datetime, timezone
from sqlalchemy import select
from app.models.claim_audit_records import ClaimAudit
from app.models.research_records import ResearchJob
from app.models.worker_records import ScienceExecutionAttempt


class AuditLifecycleError(RuntimeError):
    def __init__(self, *, status_code, detail):
        super().__init__(detail)
        self.status_code, self.detail = status_code, detail


async def cancel_owned_audit(db, *, user_id, audit_id, commit=True, task_command=False):
    if not task_command:
        from app.services.research_tasks.budgets import managed_task_for_audit
        if await managed_task_for_audit(db, audit_id) is not None:
            raise AuditLifecycleError(status_code=409, detail="Cancel this Audit through its research task")
    from app.storage import lock_active_storage_owner

    try:
        await lock_active_storage_owner(db, user_id)
    except PermissionError as exc:
        raise AuditLifecycleError(status_code=409, detail="Account is not active") from exc
    audit = await db.scalar(
        select(ClaimAudit)
        .where(ClaimAudit.id == audit_id, ClaimAudit.user_id == user_id)
        .with_for_update()
    )
    if audit is None or audit.lifecycle_status not in {"QUEUED", "RUNNING"}:
        raise AuditLifecycleError(
            status_code=409, detail="Claim Audit is no longer cancellable"
        )
    cancelled_at = datetime.now(timezone.utc)
    child_rows: list[ResearchJob] = []
    if audit.child_job_ids:
        child_rows = list(
            (
                await db.execute(
                    select(ResearchJob)
                    .where(
                        ResearchJob.user_id == user_id,
                        ResearchJob.job_id.in_(audit.child_job_ids),
                    )
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
    _locked_attempts = list(
        (
            await db.execute(
                select(ScienceExecutionAttempt)
                .where(
                    ScienceExecutionAttempt.user_id == user_id,
                    ScienceExecutionAttempt.audit_id == audit.id,
                )
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    audit.lifecycle_status = "CANCELLED"
    audit.worker_lease_id = None
    audit.lease_expires_at = None
    audit.completed_at = cancelled_at
    for child in child_rows:
        if child.status in {"queued", "running", "QUEUED", "RUNNING"}:
            child.status = "CANCELLED" if child.status.isupper() else "cancelled"
            child.progress_message = "Parent Claim Audit was cancelled"
            child.error = None
            child.error_class = None
            child.completed_at = cancelled_at
            child.attestation = None
    if commit:
        await db.commit()
        await db.refresh(audit)
    else:
        await db.flush()
    return audit
