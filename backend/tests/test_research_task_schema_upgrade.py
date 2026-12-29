"""Upgrade an existing Alpha 1 task database through the real migration."""

import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
import sqlalchemy as sa
import pytest


def test_sqlite_alpha_task_schema_upgrade_preserves_history_and_constraints(tmp_path):
    from app.services.research_tasks.schema import upgrade_legacy_task_schema

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    migrations = Path(__file__).resolve().parents[1] / "alembic/versions"
    initial = next(migrations.glob("0a20b4c5d6e7_*.py"))
    spec = importlib.util.spec_from_file_location("alpha_task_schema", initial)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with engine.begin() as connection:
        # These referenced original tables belong to the retained old schema.
        for name in ("users", "chat_sessions", "research_workspaces", "science_execution_attempts"):
            connection.exec_driver_sql(f"CREATE TABLE {name} (id CHAR(36) PRIMARY KEY)")
        connection.exec_driver_sql("CREATE TABLE research_jobs (job_id VARCHAR(255) PRIMARY KEY)")
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        connection.exec_driver_sql(
            "INSERT INTO research_tasks (id,user_id,title,goal,workflow,status,version,current_plan_version,idempotency_key,request_hash,event_seq,stop_confirmed,created_at,updated_at) "
            "VALUES ('task','owner','Saved study','Original goal','desi_dr2_bao_lcdm','completed',7,2,'stable-key','original-hash',9,1,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"
        )
    with engine.begin() as connection:
        upgrade_legacy_task_schema(connection)
        upgrade_legacy_task_schema(connection)
        row = connection.execute(sa.text("SELECT title,status,version,execution_protocol FROM research_tasks")).one()
        assert tuple(row) == ("Saved study", "completed", 7, "standard-astro-task/1")
        inspector = sa.inspect(connection)
        assert "research_task_record_links" in inspector.get_table_names()
        columns = {column["name"]: column for column in inspector.get_columns("research_task_execution_refs")}
        assert columns["lease_token"]["type"].length == 128
        constraints = inspector.get_unique_constraints("research_task_execution_refs")
        assert not any(item["column_names"] == ["job_id"] for item in constraints)
        assert any(item["column_names"] == ["science_attempt_id"] for item in constraints)
        assert {item["referred_table"] for item in inspector.get_foreign_keys("research_tasks")} >= {"users", "research_workspaces", "chat_sessions"}
        connection.exec_driver_sql("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.exec_driver_sql("INSERT INTO alembic_version VALUES ('0b21c5d6e7f8')")
        with pytest.raises(RuntimeError, match="alembic upgrade head"):
            upgrade_legacy_task_schema(connection)
        galaxy_path = next(migrations.glob("0c32d6e7f809_*.py"))
        spec = importlib.util.spec_from_file_location("galaxy_schema", galaxy_path)
        galaxy = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(galaxy)
        with Operations.context(MigrationContext.configure(connection)):
            galaxy.upgrade()
        inspector = sa.inspect(connection)
        assert inspector.get_foreign_keys("galaxy_projects")[0]["referred_table"] == "users"
        assert inspector.get_foreign_keys("galaxy_experiments")[0]["referred_table"] == "galaxy_projects"
        connection.exec_driver_sql("UPDATE alembic_version SET version_num='0c32d6e7f809'")
        assert upgrade_legacy_task_schema(connection) is False
        assert connection.exec_driver_sql("SELECT title FROM research_tasks").scalar_one() == "Saved study"
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "0c32d6e7f809"
    engine.dispose()
    backups = list(tmp_path.glob("legacy.db.before-task-v2-*.bak"))
    assert len(backups) == 1
    saved = sa.create_engine(f"sqlite:///{backups[0]}")
    with saved.connect() as connection:
        assert connection.execute(sa.text("SELECT title FROM research_tasks")).scalar_one() == "Saved study"
        assert "execution_protocol" not in {c["name"] for c in sa.inspect(connection).get_columns("research_tasks")}
    saved.dispose()


def test_partial_migration_is_not_silently_accepted(tmp_path):
    from app.services.research_tasks.schema import upgrade_legacy_task_schema

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'partial.db'}")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE research_tasks (execution_protocol TEXT)")
        connection.exec_driver_sql("CREATE TABLE research_task_execution_refs (job_id TEXT)")
        connection.exec_driver_sql("CREATE TABLE research_task_plans (version INTEGER)")
        with pytest.raises(RuntimeError, match="Incomplete task schema"):
            upgrade_legacy_task_schema(connection)
    engine.dispose()


def test_empty_database_needs_no_legacy_upgrade(tmp_path):
    from app.services.research_tasks.schema import upgrade_legacy_task_schema

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    with engine.begin() as connection:
        assert upgrade_legacy_task_schema(connection) is True
        assert sa.inspect(connection).get_table_names() == []
    engine.dispose()


def test_versioned_pre_task_database_requires_alembic_before_metadata(tmp_path):
    from app.services.research_tasks.schema import upgrade_legacy_task_schema

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'versioned.db'}")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.exec_driver_sql("INSERT INTO alembic_version VALUES ('f3a4b5c6d7e8')")
    with engine.begin() as connection:
        with pytest.raises(RuntimeError, match="alembic upgrade head"):
            upgrade_legacy_task_schema(connection)
        assert sa.inspect(connection).get_table_names() == ["alembic_version"]
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "f3a4b5c6d7e8"
    assert not list(tmp_path.glob("*.bak"))
    engine.dispose()


def test_versioned_head_with_missing_task_schema_is_rejected(tmp_path):
    from app.services.research_tasks.schema import upgrade_legacy_task_schema

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'incomplete-versioned.db'}")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.exec_driver_sql("INSERT INTO alembic_version VALUES ('0c32d6e7f809')")
        with pytest.raises(RuntimeError, match="Incomplete task schema"):
            upgrade_legacy_task_schema(connection)
    engine.dispose()
