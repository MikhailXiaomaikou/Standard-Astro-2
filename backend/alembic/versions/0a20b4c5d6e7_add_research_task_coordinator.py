"""Add independent 2.0 research task coordination records.

Revision ID: 0a20b4c5d6e7
Revises: f3a4b5c6d7e8
"""

from alembic import op
import sqlalchemy as sa
from app.models.schemas import JSONType, UUIDType

revision = "0a20b4c5d6e7"
down_revision = "f3a4b5c6d7e8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "research_tasks",
        sa.Column("id", UUIDType(), primary_key=True),
        sa.Column("user_id", UUIDType(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("title", sa.String(180), nullable=False),
        sa.Column("goal", sa.Text(), nullable=False),
        sa.Column("workflow", sa.String(100), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("current_plan_version", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("event_seq", sa.Integer(), nullable=False),
        sa.Column("lease_token", sa.String(36)),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("cancel_requested_at", sa.DateTime(timezone=True)),
        sa.Column("stop_confirmed", sa.Boolean(), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_task_owner_idempotency"),
    )
    op.create_index("ix_research_tasks_user_id", "research_tasks", ["user_id"])
    op.create_table(
        "research_task_plans",
        sa.Column("id", UUIDType(), primary_key=True),
        sa.Column("task_id", UUIDType(), sa.ForeignKey("research_tasks.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("inputs", JSONType(), nullable=False),
        sa.Column("inputs_hash", sa.String(64), nullable=False),
        sa.Column("runtime_manifest", JSONType(), nullable=False),
        sa.Column("steps", JSONType(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("task_id", "version", name="uq_task_plan_version"),
    )
    op.create_index("ix_research_task_plans_task_id", "research_task_plans", ["task_id"])
    op.create_table(
        "research_task_steps",
        sa.Column("id", UUIDType(), primary_key=True),
        sa.Column("task_id", UUIDType(), sa.ForeignKey("research_tasks.id"), nullable=False),
        sa.Column("plan_version", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(80), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("dependencies", JSONType(), nullable=False),
        sa.Column("tool_name", sa.String(100), nullable=False),
        sa.Column("inputs", JSONType(), nullable=False),
        sa.Column("inputs_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("result_job_id", sa.String(255), sa.ForeignKey("research_jobs.job_id")),
        sa.Column("error", sa.Text()),
        sa.ForeignKeyConstraint(["task_id", "plan_version"], ["research_task_plans.task_id", "research_task_plans.version"]),
        sa.UniqueConstraint("task_id", "plan_version", "key", name="uq_task_plan_step"),
    )
    op.create_index("ix_research_task_steps_task_id", "research_task_steps", ["task_id"])
    op.create_table(
        "research_task_execution_refs",
        sa.Column("id", UUIDType(), primary_key=True),
        sa.Column("step_id", UUIDType(), sa.ForeignKey("research_task_steps.id"), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.String(255), sa.ForeignKey("research_jobs.job_id"), nullable=False, unique=True),
        sa.Column("lease_token", sa.String(36), nullable=False),
        sa.Column("disposition", sa.String(32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("step_id", "attempt", name="uq_task_step_attempt"),
    )
    op.create_index("ix_research_task_execution_refs_step_id", "research_task_execution_refs", ["step_id"])
    op.create_table(
        "research_task_events",
        sa.Column("id", UUIDType(), primary_key=True),
        sa.Column("task_id", UUIDType(), sa.ForeignKey("research_tasks.id"), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("state_version", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(80), nullable=False),
        sa.Column("payload", JSONType(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("task_id", "seq", name="uq_task_event_sequence"),
    )
    op.create_index("ix_research_task_events_task_id", "research_task_events", ["task_id"])


def downgrade() -> None:
    for name in ("research_task_events", "research_task_execution_refs", "research_task_steps", "research_task_plans", "research_tasks"):
        op.drop_table(name)
