"""Reuse the versioned task migration for unversioned SQLite dev databases."""

import importlib.util
from pathlib import Path
import sqlite3
import uuid

from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
import sqlalchemy as sa


def upgrade_legacy_task_schema(connection) -> bool:
    """Run before create_all so it cannot partially create the new schema.

    The local Alpha 1 launcher used metadata.create_all rather than stamping
    Alembic. Apply exactly the same additive migration, retaining all task IDs
    and their original execution protocol. Return whether unversioned dev
    metadata initialization is allowed. Versioned databases use only Alembic.
    """
    inspector = sa.inspect(connection)
    tables = set(inspector.get_table_names())
    versioned = "alembic_version" in tables
    if versioned:
        migrations = Path(__file__).resolve().parents[3] / "alembic"
        expected = set(ScriptDirectory(str(migrations)).get_heads())
        current = set(MigrationContext.configure(connection).get_current_heads())
        if current != expected:
            raise RuntimeError("Versioned database requires alembic upgrade head before startup")
        if "research_tasks" not in tables:
            raise RuntimeError("Incomplete task schema in versioned database; repair it with Alembic before startup")
    if "research_tasks" not in tables:
        return True
    if connection.dialect.name != "sqlite" and not versioned:
        return True
    columns = {column["name"] for column in inspector.get_columns("research_tasks")}
    if "execution_protocol" in columns:
        if not {"research_task_execution_refs", "research_task_plans"} <= tables:
            raise RuntimeError("Incomplete task schema migration; repair the saved database before startup")
        refs = {column["name"] for column in inspector.get_columns("research_task_execution_refs")}
        plans = {column["name"] for column in inspector.get_columns("research_task_plans")}
        if not (
            {"workspace_id", "chat_session_id", "mode", "budget_limits", "budget_usage", "pending_reason"} <= columns
            and {"science_attempt_id", "previous_execution_ref_id"} <= refs
            and "parent_version" in plans
            and "research_task_record_links" in inspector.get_table_names()
        ):
            raise RuntimeError("Incomplete task schema migration; restore or repair the saved database before startup")
        return not versioned
    if versioned:
        raise RuntimeError("Incomplete task schema in versioned database; repair it with Alembic before startup")
    database = connection.engine.url.database
    if database and database != ":memory:":
        source = Path(database).resolve()
        backup = source.with_name(f"{source.name}.before-task-v2-{uuid.uuid4().hex}.bak")
        backup.touch(mode=0o600, exist_ok=False)
        with sqlite3.connect(f"file:{source}?mode=ro", uri=True) as original:
            with sqlite3.connect(backup) as saved:
                original.backup(saved)
    path = Path(__file__).resolve().parents[3] / "alembic/versions/0b21c5d6e7f8_task_execution_links.py"
    spec = importlib.util.spec_from_file_location("task_execution_links_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with Operations.context(MigrationContext.configure(connection)):
        migration.upgrade()
    return True
