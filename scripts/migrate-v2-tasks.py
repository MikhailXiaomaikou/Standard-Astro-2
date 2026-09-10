#!/usr/bin/env python3
"""Inspect task rollback readiness or append proven historical associations.

Read-only by default. This never imports another installation's accounts,
rewrites scientific records, changes runtime flags, or downgrades the schema.
Supply a project-local SQLite URL or a dedicated local PostgreSQL database via
V2_TASK_MIGRATION_DATABASE_URL. Backfill additionally requires --owner UUID;
--apply appends references only, with the application's record flag enabled.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
from pathlib import Path
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]


def local_database_url(value: str) -> str:
    from sqlalchemy.engine import make_url

    url = make_url(value)
    if url.drivername in {"sqlite", "sqlite+aiosqlite"}:
        path = Path(url.database or "").expanduser()
        local_root = ROOT / ".local"
        if not local_root.resolve().is_relative_to(ROOT.resolve()):
            raise ValueError("Project-local runtime must not redirect outside this checkout")
        if not path.is_absolute() or not path.resolve().is_relative_to(local_root.resolve()):
            raise ValueError("SQLite database must be inside this checkout's .local directory")
        if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1:
            raise ValueError("Use an existing regular project-local database")
        return str(url.set(drivername="sqlite+aiosqlite"))
    if url.drivername in {"postgresql", "postgresql+asyncpg"}:
        if url.host not in {"localhost", "127.0.0.1", "::1"} or not (url.database or "").startswith("standard_astro_v2"):
            raise ValueError("Use a dedicated local standard_astro_v2 PostgreSQL database")
        return url.set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)
    raise ValueError("Only project-local SQLite or PostgreSQL is supported")


def live_runtime_environment() -> dict[str, str]:
    """Read the existing launcher identity without creating/changing secrets."""
    spec = importlib.util.spec_from_file_location("v2_migration_launcher", ROOT / "scripts" / "dev-v2.py")
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    env = {key: value for key, value in os.environ.items() if key in launcher.SYSTEM_ENV}
    env.update(launcher.FIXED_ENV)
    env.update({key: str(launcher.inside_runtime(path)) for key, path in launcher.PATH_ENV.items()})
    env.update(launcher.local_settings())
    path = launcher.inside_runtime(launcher.RUNTIME / "secrets.json")
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("An existing private 2.0 runtime identity is required")
    secret_values = json.loads(path.read_text())
    if set(secret_values) != launcher.SECRET_KEYS or not all(isinstance(value, str) and len(value) >= 32 for value in secret_values.values()):
        raise ValueError("The existing runtime identity is invalid; it will not be replaced")
    env.update(secret_values)
    env["DELETION_TOMBSTONE_KEY_ID"] = "astro2-local-deletion-v1"
    env["EVIDENCE_SIGNING_KEY_ID"] = "astro2-local-evidence-v1"
    return env


async def rollback_inventory(db) -> dict:
    from sqlalchemy import select
    from app.config import settings
    from app.models.task_records import ResearchTask
    from app.services.research_tasks import coordinator

    # A paused review is still an accepted task: later approval needs the
    # matching coordinator to reconcile/finalize its original audit.
    unfinished = set(coordinator.ACTIVE) | {"waiting_for_input"}
    active = list(await db.scalars(select(ResearchTask).where(
        ResearchTask.status.in_(unfinished), ResearchTask.mode == "execute"
    ).order_by(ResearchTask.created_at)))
    supported = coordinator.SUPPORTED_EXECUTION_PROTOCOLS
    enabled = settings.research_tasks_enabled
    intake_open = enabled and settings.research_tasks_intake_enabled
    runner_enabled = enabled and settings.research_tasks_execution_enabled
    rows = [{"task_id": str(task.id), "status": task.status,
             "execution_protocol": task.execution_protocol,
             "supported_by_current_coordinator": task.execution_protocol in supported,
             "stop_confirmed": task.stop_confirmed} for task in active]
    unknown = [row["task_id"] for row in rows if not row["supported_by_current_coordinator"]]
    return {
        "intake_open": intake_open, "coordinator_enabled": runner_enabled,
        "record_associations_enabled": enabled and settings.research_tasks_record_enabled,
        "active_executions": rows, "unknown_protocol_task_ids": unknown,
        "waiting_for_input_task_ids": [row["task_id"] for row in rows if row["status"] == "waiting_for_input"],
        "safe_to_stop_coordinator": not intake_open and not rows,
        "drain_can_progress": runner_enabled and not unknown,
        "required_action": ("close_intake_keep_matching_coordinator_and_worker_running" if intake_open
                            else "retain_matching_protocol_runtime_or_explicitly_cancel" if rows
                            else "execution_drained_keep_schema_and_history"),
        "schema_downgrade_required": False,
        "running_process_configuration_verified": False,
        "requires_intake_config_applied_to_running_api": True,
    }


async def backfill(db, owner_id: uuid.UUID, job_ids: list[str], *, apply: bool) -> dict:
    from sqlalchemy import select
    from app.models.research_records import ResearchJob
    from app.services.research_tasks.legacy_records import backfill_legacy_job

    if not job_ids:
        job_ids = list(await db.scalars(select(ResearchJob.job_id).where(
            ResearchJob.user_id == owner_id).order_by(ResearchJob.created_at)))
    records = []
    for job_id in dict.fromkeys(job_ids):
        result = await backfill_legacy_job(db, owner_id, job_id, apply=apply)
        records.append({"job_id": job_id, "task_id": str(result.id)} if apply else result)
    return {"mode": "apply_references_only" if apply else "dry_run", "items": records,
            "scientific_records_changed": False, "historical_plans_invented": False}


async def run(arguments) -> dict:
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    value = os.environ.get(arguments.database_url_env, "")
    if not value:
        raise ValueError("Set the dedicated migration database URL environment variable")
    url = local_database_url(value)
    live_database = f"sqlite+aiosqlite:///{ROOT / '.local' / 'runtime' / 'astro2.db'}"
    if url == live_database:
        env = live_runtime_environment()
        os.environ.clear()
        os.environ.update(env)
    # Ensure app imports cannot fall through to a different default database.
    os.environ["DATABASE_URL"] = url
    sys.path.insert(0, str(ROOT / "backend"))
    engine = create_async_engine(url)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            if arguments.command == "inventory":
                return await rollback_inventory(db)
            return await backfill(db, arguments.owner, arguments.job, apply=arguments.apply)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url-env", default="V2_TASK_MIGRATION_DATABASE_URL")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("inventory", help="Inspect in-flight protocols; never change runtime flags")
    command = subparsers.add_parser("backfill", help="Associate existing owner-scoped records without execution")
    command.add_argument("--owner", required=True, type=uuid.UUID)
    command.add_argument("--job", action="append", default=[])
    command.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(asyncio.run(run(args)), indent=2))
    except Exception as exc:
        # Do not print DB URLs, SQL parameters, credentials, or source results.
        print(f"Migration operation failed ({type(exc).__name__}); no schema downgrade was attempted.", file=sys.stderr)
        raise SystemExit(1) from None
