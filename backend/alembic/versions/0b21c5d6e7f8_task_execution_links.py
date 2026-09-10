"""Add task associations, cumulative budgets and formal execution references.

Revision ID: 0b21c5d6e7f8
Revises: 0a20b4c5d6e7
"""
from alembic import op
import sqlalchemy as sa
from app.models.schemas import JSONType, UUIDType

revision = "0b21c5d6e7f8"
down_revision = "0a20b4c5d6e7"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("research_tasks") as batch:
        batch.add_column(sa.Column("workspace_id", UUIDType(), nullable=True))
        batch.add_column(sa.Column("chat_session_id", UUIDType(), nullable=True))
        batch.add_column(sa.Column("mode", sa.String(32), nullable=False, server_default="execute"))
        batch.add_column(sa.Column("execution_protocol", sa.String(80), nullable=False, server_default="standard-astro-task/1"))
        batch.add_column(sa.Column("budget_limits", JSONType(), nullable=False, server_default="{}"))
        batch.add_column(sa.Column("budget_usage", JSONType(), nullable=False, server_default="{}"))
        batch.add_column(sa.Column("pending_reason", sa.Text(), nullable=True))
        batch.create_foreign_key("fk_task_workspace", "research_workspaces", ["workspace_id"], ["id"])
        batch.create_foreign_key("fk_task_chat_session", "chat_sessions", ["chat_session_id"], ["id"])
    op.add_column("research_task_plans", sa.Column("parent_version", sa.Integer(), nullable=True))
    unique_name = next((item["name"] for item in sa.inspect(op.get_bind()).get_unique_constraints("research_task_execution_refs")
                        if item["column_names"] == ["job_id"]), None)
    with op.batch_alter_table("research_task_execution_refs", naming_convention={"uq": "uq_%(table_name)s_%(column_0_name)s"}) as batch:
        batch.alter_column("lease_token", type_=sa.String(128), existing_type=sa.String(36), existing_nullable=False)
        batch.drop_constraint(unique_name or "uq_research_task_execution_refs_job_id", type_="unique")
        batch.add_column(sa.Column("science_attempt_id", UUIDType(), nullable=True))
        batch.add_column(sa.Column("previous_execution_ref_id", UUIDType(), nullable=True))
        batch.create_unique_constraint("uq_task_science_attempt", ["science_attempt_id"])
        batch.create_foreign_key("fk_task_science_attempt", "science_execution_attempts", ["science_attempt_id"], ["id"])
        batch.create_foreign_key("fk_task_previous_execution", "research_task_execution_refs", ["previous_execution_ref_id"], ["id"])
    op.create_table("research_task_record_links",
        sa.Column("id", UUIDType(), primary_key=True),
        sa.Column("task_id", UUIDType(), sa.ForeignKey("research_tasks.id"), nullable=False),
        sa.Column("plan_version", sa.Integer(), nullable=True),
        sa.Column("record_kind", sa.String(32), nullable=False),
        sa.Column("record_id", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("record_kind", "record_id", name="uq_task_source_record"))
    op.create_index("ix_research_task_record_links_task_id", "research_task_record_links", ["task_id"])


def downgrade():
    # A schema rollback cannot erase active task protocols or multiple formal
    # attempts. Operators must drain and archive their task records first.
    bind = op.get_bind()
    count = bind.execute(sa.text("SELECT COUNT(*) FROM research_tasks WHERE execution_protocol != 'standard-astro-task/1' OR mode != 'execute'")).scalar()
    if count:
        raise RuntimeError("Task execution records require a forward-compatible application rollback; schema downgrade is unsafe")
    op.drop_table("research_task_record_links")
    with op.batch_alter_table("research_task_execution_refs") as batch:
        batch.alter_column("lease_token", type_=sa.String(36), existing_type=sa.String(128), existing_nullable=False)
        batch.drop_constraint("fk_task_previous_execution", type_="foreignkey")
        batch.drop_constraint("fk_task_science_attempt", type_="foreignkey")
        batch.drop_constraint("uq_task_science_attempt", type_="unique")
        batch.drop_column("science_attempt_id")
        batch.drop_column("previous_execution_ref_id")
        batch.create_unique_constraint("uq_research_task_execution_refs_job_id", ["job_id"])
    op.drop_column("research_task_plans", "parent_version")
    with op.batch_alter_table("research_tasks") as batch:
        batch.drop_constraint("fk_task_workspace", type_="foreignkey")
        batch.drop_constraint("fk_task_chat_session", type_="foreignkey")
        for name in ("workspace_id", "chat_session_id", "mode", "execution_protocol", "budget_limits", "budget_usage", "pending_reason"):
            batch.drop_column(name)
