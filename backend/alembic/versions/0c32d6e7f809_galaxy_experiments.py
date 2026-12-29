"""Add owner-scoped galaxy projects and exploratory analysis snapshots."""

from alembic import op
import sqlalchemy as sa

from app.models.schemas import UUIDType

revision = "0c32d6e7f809"
down_revision = "0b21c5d6e7f8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "galaxy_projects",
        sa.Column("id", UUIDType(), primary_key=True),
        sa.Column("user_id", UUIDType(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_galaxy_projects_user_id", "galaxy_projects", ["user_id"])
    op.create_table(
        "galaxy_experiments",
        sa.Column("id", UUIDType(), primary_key=True),
        sa.Column("project_id", UUIDType(), sa.ForeignKey("galaxy_projects.id"), nullable=False),
        sa.Column("source", sa.String(12), nullable=False),
        sa.Column("z_min", sa.Float(), nullable=False),
        sa.Column("z_max", sa.Float(), nullable=False),
        sa.Column("n", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("archive", sa.LargeBinary(), nullable=False),
        sa.Column("archive_sha256", sa.String(64), nullable=False),
    )
    op.create_index("ix_galaxy_experiments_project_id", "galaxy_experiments", ["project_id"])


def downgrade() -> None:
    op.drop_table("galaxy_experiments")
    op.drop_table("galaxy_projects")
