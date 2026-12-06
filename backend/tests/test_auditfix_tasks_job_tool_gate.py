"""Chat job-status tools must not read a research task's stored result.

A task-managed job (``background_backend == "task_inline"``) is released only
through the task's own result gate. ``/api/jobs`` honours that gate; the chat
tools ``get_async_job_status`` and ``get_cosmology_run_status`` read the same
rows and must not be a second, ungated reader.
"""

from __future__ import annotations

import json

from app.services import async_tool_runtime as atr
from app.services.ai_tools import stellar_tools

_WITHHELD_PAYLOAD = {
    "success": True,
    "__tool_status__": "OK",
    "anchor_comparison": {"naive_independent_gaussian_tension_sigma": 4.2, "delta_h0": 5.6},
}


def _job(backend: str, status: str = "completed") -> dict:
    return {
        "job_id": "job-auditfix-1",
        "tool_name": "compare_h0_anchors",
        "status": status,
        "background_backend": backend,
        "result": dict(_WITHHELD_PAYLOAD),
    }


def test_task_managed_job_result_is_not_released_to_chat_tools():
    envelope = atr.format_status_for_tool(_job("task_inline"), requested_job_id="job-auditfix-1")

    assert envelope["success"] is False
    assert envelope["__tool_status__"] == "FAILED"
    assert envelope["__do_not_claim__"] is True
    assert envelope["error_class"] == "task_managed_job"
    serialized = json.dumps(envelope)
    assert "anchor_comparison" not in serialized
    assert "4.2" not in serialized and "5.6" not in serialized


def test_task_managed_job_is_withheld_in_every_status():
    for status in ("queued", "running", "completed", "failed", "cancelled"):
        envelope = atr.format_status_for_tool(
            _job("task_inline", status), requested_job_id="job-auditfix-1",
        )
        assert envelope["error_class"] == "task_managed_job", status
        assert "result" not in envelope, status


def test_ordinary_chat_job_result_still_passes_through():
    envelope = atr.format_status_for_tool(_job("celery"), requested_job_id="job-auditfix-1")

    assert envelope["success"] is True
    assert envelope["anchor_comparison"] == _WITHHELD_PAYLOAD["anchor_comparison"]
    assert envelope["job_id"] == "job-auditfix-1"


def test_job_status_tool_applies_the_gate(monkeypatch):
    monkeypatch.setattr(atr, "get_async_job", lambda job_id, owner_id=None: _job("task_inline"))

    envelope = stellar_tools._exec_get_async_job_status({"job_id": "job-auditfix-1"}, user_id="owner")

    assert envelope["error_class"] == "task_managed_job"
    assert "anchor_comparison" not in json.dumps(envelope)


# ── the task link, not the backend label, decides ───────────────────────────


def test_linked_task_job_on_another_backend_is_withheld(monkeypatch):
    # Formal-task jobs run on "https_worker" / "reference_verifier". The
    # label check alone would release their stored payload to chat tools.
    from app.services import durable_research_records as durable

    monkeypatch.setattr(durable, "job_is_task_governed", lambda job_id: job_id == "job-auditfix-1")

    for backend in ("https_worker", "reference_verifier", "celery"):
        envelope = atr.format_status_for_tool(_job(backend), requested_job_id="job-auditfix-1")
        assert envelope["error_class"] == "task_managed_job", backend
        assert "anchor_comparison" not in json.dumps(envelope), backend


def test_link_lookup_failure_does_not_block_ordinary_jobs(monkeypatch):
    from app.services import durable_research_records as durable

    def _broken(_job_id):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(durable, "job_is_task_governed", _broken)

    envelope = atr.format_status_for_tool(_job("celery"), requested_job_id="job-auditfix-1")
    assert envelope["success"] is True


def test_job_is_task_governed_reads_links_and_task_mode(monkeypatch, tmp_path):
    import uuid
    from datetime import datetime, timezone

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.config import settings
    from app.models.database import Base
    from app.models.schemas import User
    from app.models.task_records import ResearchTask, ResearchTaskRecordLink
    from app.services import durable_research_records as durable

    monkeypatch.setattr(
        settings, "database_url", f"sqlite+aiosqlite:///{tmp_path / 'links.db'}"
    )
    durable.reset_engine()
    engine = create_engine(f"sqlite:///{tmp_path / 'links.db'}")
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    try:
        with Session(engine) as db:
            tag = uuid.uuid4().hex[:8]
            owner = User(
                username=f"owner{tag}", email=f"owner{tag}@example.test",
                password_hash="test-only", account_status="ACTIVE",
            )
            db.add(owner)
            db.flush()
            tasks = {}
            for mode in ("execute", "record"):
                task = ResearchTask(
                    user_id=owner.id, mode=mode, title="t", goal="g", workflow="w",
                    status="completed", version=1, current_plan_version=1,
                    idempotency_key=f"k-{mode}", request_hash="0" * 64, event_seq=0,
                    created_at=now, updated_at=now,
                )
                db.add(task)
                db.flush()
                tasks[mode] = task.id
                db.add(ResearchTaskRecordLink(
                    task_id=task.id, plan_version=1, record_kind="job",
                    record_id=f"job-{mode}", created_at=now,
                ))
            db.commit()

        assert durable.job_is_task_governed("job-execute") is True
        # Record-only history is not governed by a result gate.
        assert durable.job_is_task_governed("job-record") is False
        assert durable.job_is_task_governed("job-unlinked") is False
    finally:
        engine.dispose()
        durable.reset_engine()
