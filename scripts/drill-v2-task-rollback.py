#!/usr/bin/env python3
"""Exercise additive migration and old-source ORM rollback in a new QA database.

The baseline is extracted from this repository's committed history, never from
another checkout or its runtime. Both programs use this project's interpreter.
No schema downgrade, deletion, model invocation or scientific acceptance claim
is made. The retained report identifies the actual baseline and database steps.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
BASELINE = "f147934"

# This same probe runs with different PYTHONPATH values in fresh interpreters.
# Thus the second read/write really uses the old committed SQLAlchemy models.
OLD_PROBE = r'''
import json, os, uuid
from datetime import datetime, timezone
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session
from app.models.schemas import User, ChatSession
from app.models.research_records import ResearchJob
identities = json.loads(os.environ["V2_DRILL_IDENTITIES"])
engine = create_engine(os.environ["DATABASE_URL"].replace("sqlite+aiosqlite:", "sqlite:"))
with Session(engine) as db:
    owner_id, session_id = uuid.UUID(identities["owner"]), uuid.UUID(identities["session"])
    if os.environ["V2_DRILL_PROBE"] == "seed":
        db.add(User(id=owner_id, username="rollback_qa_" + owner_id.hex[:12],
                    email=owner_id.hex + "@rollback.invalid", password_hash="not-a-login-password"))
        db.flush()
        db.add(ChatSession(id=session_id, user_id=owner_id, title="legacy before migration",
                           messages=[{"role":"assistant", "content":"Historical QA record", "_validation":{"status":"UNVERIFIED"}}]))
        db.flush()
        db.add(ResearchJob(job_id=identities["job"], user_id=owner_id, session_id=session_id,
                           tool_name="legacy_qa_record", inputs_hash="b" * 64,
                           args={"scope":"synthetic schema compatibility fixture"},
                           result={"publication_ready":False, "status":"WITHHELD"},
                           status="completed", background_backend="celery", created_at=datetime.now(timezone.utc)))
        db.commit()
    else:
        chat = db.get(ChatSession, session_id)
        job = db.get(ResearchJob, identities["job"])
        assert chat.messages[0]["_validation"] == {"status":"UNVERIFIED"}
        assert job.args == {"scope":"synthetic schema compatibility fixture"}
        assert job.inputs_hash == "b" * 64 and job.attestation is None
        assert job.result == {"publication_ready":False, "status":"WITHHELD"}
        chat.title = "written by old committed program after migration"
        job.progress_message = "legacy writer remains compatible"
        db.commit()
    tables = inspect(engine).get_table_names()
print(json.dumps({"old_program_tables":len(tables), "probe":os.environ["V2_DRILL_PROBE"]}))
engine.dispose()
'''

NEW_PROBE = r'''
import asyncio, json, os, uuid
from sqlalchemy import inspect, select
from app.models.database import engine, async_session
from app.models.schemas import ChatSession
from app.models.research_records import ResearchJob
from app.models.task_records import ResearchTask, ResearchTaskPlan, ResearchTaskRecordLink
from app.services.research_tasks.legacy_records import backfill_legacy_job
identities = json.loads(os.environ["V2_DRILL_IDENTITIES"])
async def check():
    async with async_session() as db:
        task = await backfill_legacy_job(db, uuid.UUID(identities["owner"]), identities["job"])
        repeated = await backfill_legacy_job(db, uuid.UUID(identities["owner"]), identities["job"])
        assert task.id == repeated.id
        assert task.mode == "record_only" and task.execution_protocol == "legacy-record/1"
        assert task.current_plan_version == 0
        assert list(await db.scalars(select(ResearchTaskPlan))) == []
        assert len(list(await db.scalars(select(ResearchTask)))) == 1
        assert len(list(await db.scalars(select(ResearchTaskRecordLink)))) == 1
        if os.environ["V2_DRILL_PROBE"] == "verify":
            assert (await db.get(ChatSession, uuid.UUID(identities["session"]))).title == "written by old committed program after migration"
            assert (await db.get(ResearchJob, identities["job"])).progress_message == "legacy writer remains compatible"
        async with engine.connect() as conn:
            tables = await conn.run_sync(lambda sync: inspect(sync).get_table_names())
        assert {"research_tasks","research_task_plans","research_task_steps","research_task_execution_refs","research_task_events","research_task_record_links"} <= set(tables)
        print(json.dumps({"task_id":str(task.id), "new_tables_retained":True, "legacy_writer_verified":os.environ["V2_DRILL_PROBE"] == "verify"}))
    await engine.dispose()
asyncio.run(check())
'''


def extract_baseline(output: Path, revision: str) -> tuple[str, dict]:
    resolved = subprocess.check_output(["git", "rev-parse", "--verify", f"{revision}^{{commit}}"], cwd=ROOT, text=True).strip()
    names = subprocess.check_output(["git", "ls-tree", "-r", "--name-only", resolved, "--",
                                     "backend/app/models", "backend/app/config.py", "backend/app/__init__.py",
                                     "backend/alembic", "backend/alembic.ini"], cwd=ROOT, text=True).splitlines()
    hashes = {}
    for name in names:
        data = subprocess.check_output(["git", "show", f"{resolved}:{name}"], cwd=ROOT)
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        hashes[name] = hashlib.sha256(data).hexdigest()
    return resolved, hashes


def drill(output: Path, *, baseline: str = BASELINE) -> dict:
    output = output.absolute()
    qa_root = ROOT / ".local" / "qa"
    if not output.resolve().is_relative_to(qa_root.resolve()) or output.exists():
        raise ValueError("Choose a new directory inside this checkout's .local/qa")
    if not qa_root.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError("QA directory must not redirect outside this project")
    output.mkdir(parents=True, mode=0o700)
    frozen = output / "baseline"
    revision, hashes = extract_baseline(frozen, baseline)
    identities = {"owner": str(uuid.uuid4()), "session": str(uuid.uuid4()), "job": "legacy-drill-" + uuid.uuid4().hex}
    # A curated subprocess environment cannot inherit provider credentials or
    # database/broker settings from a different installation.
    env = {key: value for key, value in os.environ.items() if key in {"PATH", "HOME", "LANG", "LC_ALL", "SYSTEMROOT"}}
    env.update({"DATABASE_URL": f"sqlite+aiosqlite:///{output / 'rollback.db'}", "ENV": "dev", "APP_ROLE": "migration",
                "ASTRO_SETTINGS_FILE": str(output / "empty.env"), "LOCAL_STORAGE_DIR": str(output / "artifacts"),
                "RESEARCH_TASKS_ENABLED": "true", "RESEARCH_TASKS_RECORD_ENABLED": "true",
                "RESEARCH_TASKS_EXECUTION_ENABLED": "false", "RESEARCH_TASKS_INTAKE_ENABLED": "false",
                "V2_DRILL_IDENTITIES": json.dumps(identities), "PYTHONDONTWRITEBYTECODE": "1"})
    (output / "empty.env").write_text("")
    for key, relative in (("XDG_CACHE_HOME", "cache"), ("XDG_CONFIG_HOME", "config"), ("TMPDIR", "tmp")):
        path = output / relative
        path.mkdir()
        env[key] = str(path)
    records = []

    def run(label: str, command: list[str], backend: Path, *, probe: str = ""):
        call_env = {**env, "PYTHONPATH": str(backend), "V2_DRILL_PROBE": probe}
        result = subprocess.run(command, cwd=backend, env=call_env, text=True, capture_output=True, timeout=90)
        (output / (label + ".log")).write_text(result.stdout + result.stderr)
        if result.returncode:
            raise RuntimeError(f"{label} failed; inspect the isolated QA log")
        records.append(label)
        print(label + ": passed", flush=True)

    old_backend, new_backend = frozen / "backend", ROOT / "backend"
    run("01_old_schema", [sys.executable, "-m", "alembic", "upgrade", "head"], old_backend)
    run("02_old_writer_seed", [sys.executable, "-c", OLD_PROBE], old_backend, probe="seed")
    run("03_additive_upgrade", [sys.executable, "-m", "alembic", "upgrade", "head"], new_backend)
    run("04_new_history_projection", [sys.executable, "-c", NEW_PROBE], new_backend, probe="link")
    run("05_old_writer_after_upgrade", [sys.executable, "-c", OLD_PROBE], old_backend, probe="verify")
    run("06_new_history_retained", [sys.executable, "-c", NEW_PROBE], new_backend, probe="verify")
    report = {"status": "passed", "baseline_revision": revision, "baseline_source_sha256": hashes,
              "checks": records, "database": str(output / "rollback.db"),
              "schema_downgraded": False, "old_checkout_accessed": False,
              "scientific_acceptance_test": False,
              "scope": "Actual old-source ORM compatibility and additive history retention; synthetic QA records only"}
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline", default=BASELINE)
    arguments = parser.parse_args()
    result = drill(arguments.output, baseline=arguments.baseline)
    print(json.dumps({"status": result["status"], "baseline_revision": result["baseline_revision"],
                      "checks": result["checks"], "report": str(arguments.output / "report.json")}, indent=2))
