"""Historical association and rollback behavior, with independent real databases.

Synthetic records test ownership/lifecycle contracts only; they are never
scientific acceptance evidence or a substitute for a real Worker run.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
from pathlib import Path
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.database import Base
from app.models.claim_audit_records import ClaimAudit
from app.models.research_records import ResearchJob
from app.models.schemas import ChatSession, User
from app.models.task_records import ResearchTask, ResearchTaskEvent, ResearchTaskPlan, ResearchTaskRecordLink, ResearchTaskStep
from app.models.workspace_records import ResearchWorkspace
from app.services.research_tasks import coordinator as tasks
from app.services.research_tasks.contracts import TaskCreate
from app.services.research_tasks.legacy_records import backfill_legacy_job

ROOT = Path(__file__).resolve().parents[2]


def load_script():
    spec = importlib.util.spec_from_file_location("v2_task_migration_script", ROOT / "scripts" / "migrate-v2-tasks.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest_asyncio.fixture
async def history_store(tmp_path, monkeypatch):
    from app.config import settings
    for name in ("research_tasks_enabled", "research_tasks_record_enabled", "research_tasks_execution_enabled", "research_tasks_intake_enabled"):
        monkeypatch.setattr(settings, name, True)
    monkeypatch.setattr(settings, "local_storage_dir", str(tmp_path / "artifacts"))
    url = os.environ.get("V2_MIGRATION_TEST_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'history.db'}")
    if "V2_MIGRATION_TEST_DATABASE_URL" in os.environ and not url.rsplit("/", 1)[-1].startswith("standard_astro_v2_migration_test"):
        raise RuntimeError("Use an isolated standard_astro_v2_migration_test database")
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    owner = User(id=uuid.uuid4(), username="history_owner", email="owner@history.invalid", password_hash="unused")
    other = User(id=uuid.uuid4(), username="history_other", email="other@history.invalid", password_hash="unused")
    async with factory() as db:
        db.add_all([owner, other])
        await db.commit()
    yield factory, owner, other
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


async def legacy_job(factory, owner, **values):
    row = ResearchJob(job_id="history-" + uuid.uuid4().hex, user_id=owner.id,
                      tool_name="legacy_history_probe", inputs_hash="d" * 64,
                      args={"scope": "synthetic migration fixture"}, status="completed",
                      result={"publication_ready": False, "status": "WITHHELD"},
                      background_backend="celery", created_at=tasks.now())
    for key, value in values.items():
        setattr(row, key, value)
    async with factory() as db:
        db.add(row)
        await db.commit()
    return row


async def audit_for(factory, owner, jobs, **values):
    audit = ClaimAudit(id=uuid.uuid4(), user_id=owner.id, request_hash=uuid.uuid4().hex,
                       lifecycle_status="COMPLETED", scientific_verdict="WITHHELD", mode="registered",
                       claim_text="A synthetic historical record with its original limitation",
                       source_kind="registered", source_value="migration-fixture",
                       child_job_ids=[job.job_id for job in jobs], publication_ready=False)
    for key, value in values.items():
        setattr(audit, key, value)
    async with factory() as db:
        db.add(audit)
        await db.commit()
    return audit


@pytest.mark.asyncio
async def test_dry_run_does_not_create_tasks_or_rewrite_original_history(history_store):
    factory, owner, _ = history_store
    job = await legacy_job(factory, owner)
    async with factory() as db:
        preview = await backfill_legacy_job(db, owner.id, job.job_id, apply=False)
        assert preview["plan_reconstructed"] is False and preview["execution_takeover"] is False
        assert await db.scalar(select(func.count()).select_from(ResearchTask)) == 0
        assert await db.scalar(select(func.count()).select_from(ResearchTaskEvent)) == 0
        original = await db.get(ResearchJob, job.job_id)
        assert original.inputs_hash == "d" * 64 and original.attestation is None
        assert original.result == job.result and original.args == job.args


@pytest.mark.asyncio
async def test_backfill_is_idempotent_and_never_invents_plan_or_scientific_status(history_store):
    factory, owner, _ = history_store
    primary, verifier = await legacy_job(factory, owner), await legacy_job(factory, owner)
    audit = await audit_for(factory, owner, [primary], independent_verification_job_id=verifier.job_id)
    async with factory() as db:
        first = await backfill_legacy_job(db, owner.id, primary.job_id)
        second = await backfill_legacy_job(db, owner.id, verifier.job_id)
        third = await backfill_legacy_job(db, owner.id, primary.job_id)
        assert first.id == second.id == third.id
        assert first.mode == "record_only" and first.execution_protocol == "legacy-record/1"
        assert first.current_plan_version == 0 and first.budget_usage == {}
        assert await db.scalar(select(func.count()).select_from(ResearchTaskPlan)) == 0
        assert await db.scalar(select(func.count()).select_from(ResearchTaskStep)) == 0
        assert await db.scalar(select(func.count()).select_from(ResearchTaskEvent)) == 1
        refs = list(await db.scalars(select(ResearchTaskRecordLink)))
        assert {(ref.record_kind, ref.record_id) for ref in refs} == {
            ("job", primary.job_id), ("job", verifier.job_id), ("audit", str(audit.id))}
        old = await db.get(ClaimAudit, audit.id)
        assert old.scientific_verdict == "WITHHELD" and old.publication_ready is False


@pytest.mark.asyncio
async def test_concurrent_backfill_has_one_history_owner(history_store):
    factory, owner, _ = history_store
    job = await legacy_job(factory, owner)
    async def associate():
        async with factory() as db:
            return (await backfill_legacy_job(db, owner.id, job.job_id)).id
    ids = await asyncio.gather(associate(), associate())
    assert ids[0] == ids[1]
    async with factory() as db:
        assert await db.scalar(select(func.count()).select_from(ResearchTaskRecordLink)) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("relationship", ["job", "session", "workspace", "audit_child"])
async def test_cross_owner_relationships_are_rejected_without_partial_links(history_store, relationship):
    factory, owner, other = history_store
    job = await legacy_job(factory, other if relationship == "job" else owner)
    async with factory() as db:
        if relationship == "session":
            foreign = ChatSession(id=uuid.uuid4(), user_id=other.id, title="Private other session")
            db.add(foreign)
            await db.flush()
            (await db.get(ResearchJob, job.job_id)).session_id = foreign.id
        if relationship == "workspace":
            foreign = ResearchWorkspace(id=uuid.uuid4(), user_id=other.id, title="Private workspace")
            db.add(foreign)
            await db.flush()
            (await db.get(ResearchJob, job.job_id)).workspace_id = foreign.id
        await db.commit()
    if relationship == "audit_child":
        foreign_job = await legacy_job(factory, other)
        await audit_for(factory, owner, [job, foreign_job])
    async with factory() as db:
        with pytest.raises(tasks.TaskError):
            await backfill_legacy_job(db, owner.id, job.job_id)
        await db.rollback()
        assert await db.scalar(select(func.count()).select_from(ResearchTask)) == 0
        assert await db.scalar(select(func.count()).select_from(ResearchTaskRecordLink)) == 0


@pytest.mark.asyncio
async def test_ambiguous_audits_do_not_create_plausible_but_invented_history(history_store):
    factory, owner, _ = history_store
    job = await legacy_job(factory, owner)
    await audit_for(factory, owner, [job])
    await audit_for(factory, owner, [job])
    async with factory() as db:
        with pytest.raises(tasks.TaskError, match="ambiguous"):
            await backfill_legacy_job(db, owner.id, job.job_id)
        await db.rollback()
        assert await db.scalar(select(func.count()).select_from(ResearchTask)) == 0


@pytest.mark.asyncio
async def test_record_mode_does_not_take_over_active_legacy_execution(history_store):
    factory, owner, _ = history_store
    job = await legacy_job(factory, owner, status="queued")
    async with factory() as db:
        record = await backfill_legacy_job(db, owner.id, job.job_id)
    async def forbidden(_claim):
        pytest.fail("A historical projection must never execute")
    assert await tasks.run_pending_once(factory, executor=forbidden) == 0
    async with factory() as db:
        assert (await db.get(ResearchJob, job.job_id)).status == "queued"
        assert (await db.get(ResearchTask, record.id)).mode == "record_only"


@pytest.mark.asyncio
async def test_record_flag_and_deleted_account_fence_backfill(history_store, monkeypatch):
    from app.config import settings
    factory, owner, _ = history_store
    job = await legacy_job(factory, owner)
    monkeypatch.setattr(settings, "research_tasks_record_enabled", False)
    async with factory() as db:
        with pytest.raises(tasks.TaskError, match="disabled"):
            await backfill_legacy_job(db, owner.id, job.job_id)
        await db.rollback()
        monkeypatch.setattr(settings, "research_tasks_record_enabled", True)
        (await db.get(User, owner.id)).account_status = "DELETED"
        await db.commit()
        with pytest.raises(tasks.TaskError, match="not active"):
            await backfill_legacy_job(db, owner.id, job.job_id)


@pytest.mark.asyncio
async def test_closed_intake_keeps_existing_queue_and_scanner_drainable(history_store, monkeypatch):
    from app.config import settings
    factory, owner, _ = history_store
    async with factory() as db:
        row = await tasks.create_task(db, owner.id, TaskCreate(title="Drain QA", goal="Verify rollback lifecycle", idempotency_key="drain-qa-test"))
        row = await tasks.start_task(db, owner.id, row.id, row.version)
    monkeypatch.setattr(settings, "research_tasks_intake_enabled", False)
    async with factory() as db:
        with pytest.raises(tasks.TaskError):
            await tasks.create_task(db, owner.id, TaskCreate(title="No intake", goal="Must be rejected", idempotency_key="drain-block-new"))
        await db.rollback()
        report = await load_script().rollback_inventory(db)
        assert report["intake_open"] is False and report["coordinator_enabled"] is True
        assert report["safe_to_stop_coordinator"] is False
        assert report["drain_can_progress"] is True
    claim = None
    async with factory() as db:
        claim = await tasks._claim(db, row.id)
    assert claim is not None, "Closing intake must not prevent the existing queue from draining"
    async with factory() as db:
        await tasks._finish(db, claim, None, "Synthetic drain exercise ends without scientific execution", physical_stop_confirmed=True)
    async with factory() as db:
        report = await load_script().rollback_inventory(db)
        assert report["active_executions"] == [] and report["safe_to_stop_coordinator"] is True
        assert report["schema_downgrade_required"] is False


@pytest.mark.asyncio
async def test_unknown_execution_protocol_cannot_be_claimed_or_marked_drained(history_store):
    factory, owner, _ = history_store
    async with factory() as db:
        task = await tasks.create_task(db, owner.id, TaskCreate(title="Unknown protocol QA", goal="Preserve execution ownership", idempotency_key="unknown-protocol-test"))
        await tasks.start_task(db, owner.id, task.id, task.version)
        task.execution_protocol = "future-worker/99"
        await db.commit()
    async def forbidden(_claim):
        pytest.fail("An unknown protocol must not execute under this coordinator")
    await tasks.run_pending_once(factory, executor=forbidden)
    async with factory() as db:
        report = await load_script().rollback_inventory(db)
        current = await db.get(ResearchTask, task.id)
        assert current.execution_protocol == "future-worker/99"
        assert current.status != "completed"
        if current.status in tasks.ACTIVE:
            assert str(task.id) in report["unknown_protocol_task_ids"]
            assert report["drain_can_progress"] is False
        else:
            assert current.error or current.pending_reason


@pytest.mark.asyncio
async def test_human_review_wait_still_requires_matching_coordinator(history_store, monkeypatch):
    from app.config import settings
    factory, owner, _ = history_store
    async with factory() as db:
        task = await tasks.create_task(db, owner.id, TaskCreate(
            title="Review wait QA", goal="Preserve the post-review coordinator", idempotency_key="review-wait-rollback"))
        task.status = "waiting_for_input"
        task.pending_reason = "human_review_required"
        await db.commit()
    monkeypatch.setattr(settings, "research_tasks_intake_enabled", False)
    async with factory() as db:
        report = await load_script().rollback_inventory(db)
    assert report["safe_to_stop_coordinator"] is False
    assert report["required_action"] == "retain_matching_protocol_runtime_or_explicitly_cancel"
    assert report["waiting_for_input_task_ids"] == [str(task.id)]


@pytest.mark.parametrize("url", ["sqlite+aiosqlite:////tmp/old.db", "sqlite+aiosqlite:///:memory:",
                                "postgresql://localhost/astro", "postgresql://other-host/standard_astro_v2"])
def test_operational_script_refuses_old_or_remote_databases(url):
    with pytest.raises(ValueError):
        load_script().local_database_url(url)


def test_live_inventory_reads_existing_launcher_identity_without_replacing_it(tmp_path, monkeypatch):
    script = load_script()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "dev-v2.py").write_bytes((ROOT / "scripts" / "dev-v2.py").read_bytes())
    runtime = tmp_path / ".local" / "runtime"
    runtime.mkdir(parents=True)
    settings_file = runtime / "settings.env"
    settings_file.write_text("RESEARCH_TASKS_ENABLED=true\nRESEARCH_TASKS_INTAKE_ENABLED=false\n")
    identity = {key: "qa-only-existing-value-" + key + "x" * 32 for key in
                ("JWT_SECRET", "FERNET_KEY", "ADMIN_SECRET", "DELETION_TOMBSTONE_KEY", "EVIDENCE_SIGNING_KEY")}
    secret_file = runtime / "secrets.json"
    secret_file.write_text(json.dumps(identity))
    before = secret_file.read_bytes(), settings_file.read_bytes()
    monkeypatch.setattr(script, "ROOT", tmp_path)
    monkeypatch.setenv("JWT_SECRET", "foreign-env-value")
    environment = script.live_runtime_environment()
    assert environment["JWT_SECRET"] == identity["JWT_SECRET"]
    assert environment["RESEARCH_TASKS_INTAKE_ENABLED"] == "false"
    assert environment["DATABASE_URL"].endswith(str(runtime / "astro2.db"))
    assert before == (secret_file.read_bytes(), settings_file.read_bytes())


def test_missing_runtime_identity_is_not_silently_recreated(tmp_path, monkeypatch):
    script = load_script()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "dev-v2.py").write_bytes((ROOT / "scripts" / "dev-v2.py").read_bytes())
    monkeypatch.setattr(script, "ROOT", tmp_path)
    with pytest.raises(ValueError, match="existing private"):
        script.live_runtime_environment()
    assert not (tmp_path / ".local" / "runtime" / "secrets.json").exists()
