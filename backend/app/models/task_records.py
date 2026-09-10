"""Durable task coordination; scientific results remain in ResearchJob records."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, ForeignKeyConstraint, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.database import Base
from app.models.schemas import JSONType, UUIDType


class ResearchTask(Base):
    __tablename__ = "research_tasks"
    id: Mapped[uuid.UUID] = mapped_column(UUIDType(), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUIDType(), ForeignKey("users.id"), nullable=False, index=True)
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(UUIDType(), ForeignKey("research_workspaces.id"))
    chat_session_id: Mapped[uuid.UUID | None] = mapped_column(UUIDType(), ForeignKey("chat_sessions.id"))
    mode: Mapped[str] = mapped_column(String(32), nullable=False, default="execute", server_default="execute")
    execution_protocol: Mapped[str] = mapped_column(String(80), nullable=False, default="standard-astro-task/1", server_default="standard-astro-task/1")
    budget_limits: Mapped[dict] = mapped_column(JSONType(), nullable=False, default=dict, server_default="{}")
    budget_usage: Mapped[dict] = mapped_column(JSONType(), nullable=False, default=dict, server_default="{}")
    pending_reason: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    workflow: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    current_plan_version: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    event_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    lease_token: Mapped[str | None] = mapped_column(String(36))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stop_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (UniqueConstraint("user_id", "idempotency_key", name="uq_task_owner_idempotency"),)


class ResearchTaskPlan(Base):
    __tablename__ = "research_task_plans"
    id: Mapped[uuid.UUID] = mapped_column(UUIDType(), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(UUIDType(), ForeignKey("research_tasks.id"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_version: Mapped[int | None] = mapped_column(Integer)
    inputs: Mapped[dict] = mapped_column(JSONType(), nullable=False)
    inputs_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    runtime_manifest: Mapped[dict] = mapped_column(JSONType(), nullable=False)
    steps: Mapped[list] = mapped_column(JSONType(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (UniqueConstraint("task_id", "version", name="uq_task_plan_version"),)


class ResearchTaskStep(Base):
    __tablename__ = "research_task_steps"
    id: Mapped[uuid.UUID] = mapped_column(UUIDType(), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(UUIDType(), ForeignKey("research_tasks.id"), nullable=False, index=True)
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False)
    key: Mapped[str] = mapped_column(String(80), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    dependencies: Mapped[list] = mapped_column(JSONType(), nullable=False)
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    inputs: Mapped[dict] = mapped_column(JSONType(), nullable=False)
    inputs_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    result_job_id: Mapped[str | None] = mapped_column(String(255), ForeignKey("research_jobs.job_id"))
    error: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        ForeignKeyConstraint(["task_id", "plan_version"], ["research_task_plans.task_id", "research_task_plans.version"]),
        UniqueConstraint("task_id", "plan_version", "key", name="uq_task_plan_step"),
    )


class ResearchTaskExecutionRef(Base):
    __tablename__ = "research_task_execution_refs"
    id: Mapped[uuid.UUID] = mapped_column(UUIDType(), primary_key=True, default=uuid.uuid4)
    step_id: Mapped[uuid.UUID] = mapped_column(UUIDType(), ForeignKey("research_task_steps.id"), nullable=False, index=True)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    job_id: Mapped[str] = mapped_column(String(255), ForeignKey("research_jobs.job_id"), nullable=False)
    science_attempt_id: Mapped[uuid.UUID | None] = mapped_column(UUIDType(), ForeignKey("science_execution_attempts.id"), unique=True)
    previous_execution_ref_id: Mapped[uuid.UUID | None] = mapped_column(UUIDType(), ForeignKey("research_task_execution_refs.id"))
    lease_token: Mapped[str] = mapped_column(String(128), nullable=False)
    disposition: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("step_id", "attempt", name="uq_task_step_attempt"),)


class ResearchTaskEvent(Base):
    __tablename__ = "research_task_events"
    id: Mapped[uuid.UUID] = mapped_column(UUIDType(), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(UUIDType(), ForeignKey("research_tasks.id"), nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    state_version: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(80), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONType(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (UniqueConstraint("task_id", "seq", name="uq_task_event_sequence"),)


class ResearchTaskRecordLink(Base):
    """Owner-validated references, never replacement scientific records.

    A source record has one task controller. Polymorphic identifiers are checked
    against their authoritative table on every projection and mutation.
    """

    __tablename__ = "research_task_record_links"
    id: Mapped[uuid.UUID] = mapped_column(UUIDType(), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(UUIDType(), ForeignKey("research_tasks.id"), nullable=False, index=True)
    plan_version: Mapped[int | None] = mapped_column(Integer)
    record_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    record_id: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (UniqueConstraint("record_kind", "record_id", name="uq_task_source_record"),)
