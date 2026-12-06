"""Audit fix T1/T8: a deleted chat session must never brick task views or the queue."""

import uuid

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.api.chat import delete_chat_session
from app.api.research_tasks import router as task_router
from app.auth import get_current_user
from app.models.database import get_db
from app.models.schemas import ChatSession, User
from app.models.task_records import ResearchTask, ResearchTaskEvent
from app.services.research_tasks import coordinator as tasks
from app.services.research_tasks.contracts import TaskCreate
from tests.test_research_tasks import task_store as task_store  # fixture


def _app(factory, user):
    app = FastAPI()
    app.include_router(task_router)

    async def _db():
        async with factory() as db:
            yield db

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: user
    return app


def _command(key, **kwargs):
    return TaskCreate(title="Compare published H0 anchors", goal="Inspect two published estimates",
                      idempotency_key=key, **kwargs)


async def _ok(_claim):
    return {"success": True, "__tool_status__": "PARTIAL", "publication_ready": False,
            "comparison_scope": "published_h0_anchors_only", "value": 67.4}


async def _chat(factory, owner):
    async with factory() as db:
        chat = ChatSession(id=uuid.uuid4(), user_id=owner.id, title="chat", messages=[])
        db.add(chat)
        await db.commit()
        return chat.id


async def _orphan_chat(factory, chat_id):
    """Reproduce rows written before the fix: the chat row vanished under its tasks."""
    async with factory() as db:
        await db.execute(delete(ChatSession).where(ChatSession.id == chat_id))
        await db.commit()


@pytest.mark.asyncio
async def test_deleting_chat_with_active_task_is_refused_and_task_still_runs(task_store):
    factory, owner, _ = task_store
    chat_id = await _chat(factory, owner)
    async with factory() as db:
        task = await tasks.create_task(db, owner.id, _command("active-chat-0001", chat_session_id=chat_id))
        task = await tasks.start_task(db, owner.id, task.id, task.version)
    async with factory() as db:
        with pytest.raises(HTTPException) as refused:
            await delete_chat_session(str(chat_id), db=db, user=owner)
    assert refused.value.status_code == 409
    assert "research task" in str(refused.value.detail).lower()
    async with factory() as db:
        assert await db.get(ChatSession, chat_id) is not None
    assert await tasks.run_pending_once(factory, executor=_ok) == 1
    async with factory() as db:
        assert (await db.get(ResearchTask, task.id)).status == "completed"


@pytest.mark.asyncio
async def test_deleting_chat_detaches_terminal_tasks_with_a_recorded_event(task_store):
    factory, owner, _ = task_store
    chat_id = await _chat(factory, owner)
    async with factory() as db:
        task = await tasks.create_task(db, owner.id, _command("done-chat-0001", chat_session_id=chat_id))
        task = await tasks.start_task(db, owner.id, task.id, task.version)
    assert await tasks.run_pending_once(factory, executor=_ok) == 1
    async with factory() as db:
        assert await delete_chat_session(str(chat_id), db=db, user=owner) == {"deleted": True}
    async with factory() as db:
        assert await db.get(ChatSession, chat_id) is None
        row = await db.get(ResearchTask, task.id)
        assert row.status == "completed" and row.chat_session_id is None
        kinds = list(await db.scalars(select(ResearchTaskEvent.kind).where(ResearchTaskEvent.task_id == task.id)
                                      .order_by(ResearchTaskEvent.seq)))
        assert kinds[-1] == "task.chat_session_deleted"
        # The accepted result stays readable; nothing was orphaned.
        result = await tasks.historical_result(db, owner.id, task.id)
        assert result["result"]["value"] == 67.4
    async with AsyncClient(transport=ASGITransport(app=_app(factory, owner)), base_url="http://t") as client:
        listing = await client.get("/api/research/tasks")
    assert listing.status_code == 200 and listing.json()["items"][0]["status"] == "completed"


@pytest.mark.asyncio
async def test_chat_without_tasks_is_still_deletable(task_store):
    factory, owner, other = task_store
    chat_id = await _chat(factory, owner)
    async with factory() as db:
        with pytest.raises(HTTPException) as foreign:
            await delete_chat_session(str(chat_id), db=db, user=other)
        assert foreign.value.status_code == 404
    async with factory() as db:
        assert await delete_chat_session(str(chat_id), db=db, user=owner) == {"deleted": True}


@pytest.mark.asyncio
async def test_preexisting_orphans_are_listed_as_failed_instead_of_breaking_the_list(task_store):
    factory, owner, _ = task_store
    chat_id = await _chat(factory, owner)
    async with factory() as db:
        draft = await tasks.create_task(db, owner.id, _command("orphan-draft-0001", chat_session_id=chat_id))
        queued = await tasks.create_task(db, owner.id, _command("orphan-queued-001", chat_session_id=chat_id))
        queued = await tasks.start_task(db, owner.id, queued.id, queued.version)
        plain = await tasks.create_task(db, owner.id, _command("plain-task-0001"))
    await _orphan_chat(factory, chat_id)
    async with AsyncClient(transport=ASGITransport(app=_app(factory, owner)), base_url="http://t") as client:
        listing = await client.get("/api/research/tasks")
        one = await client.get(f"/api/research/tasks/{queued.id}")
        events = await client.get(f"/api/research/tasks/{queued.id}/events")
        result = await client.get(f"/api/research/tasks/{queued.id}/result")
        cancel = await client.post(f"/api/research/tasks/{draft.id}/cancel", json={"expected_version": draft.version})
    assert listing.status_code == 200, listing.text
    items = {item["id"]: item for item in listing.json()["items"]}
    assert items[str(plain.id)]["status"] == "draft" and items[str(plain.id)]["can_start"] is True
    for orphan in (draft, queued):
        view = items[str(orphan.id)]
        assert view["status"] == "failed"
        assert "chat session was deleted" in view["error"]
        assert view["text_release"] == "withheld" and view["publication_ready"] is False
        assert (view["can_start"], view["can_cancel"], view["can_retry"]) == (False, False, False)
    assert one.status_code == 200 and one.json()["status"] == "failed"
    assert events.status_code == 200
    # Science and commands stay fail-closed for the orphan.
    assert result.status_code == 409 and cancel.status_code == 409
    assert "chat session was deleted" in cancel.json()["detail"]


@pytest.mark.asyncio
async def test_foreign_chat_binding_stays_fail_closed(task_store):
    factory, owner, other = task_store
    chat_id = await _chat(factory, owner)
    async with factory() as db:
        task = await tasks.create_task(db, owner.id, _command("foreign-chat-001", chat_session_id=chat_id))
        (await db.get(ChatSession, chat_id)).user_id = other.id
        await db.commit()
        with pytest.raises(tasks.TaskError, match="ownership is invalid"):
            await tasks.owned_task(db, owner.id, task.id)
        view = await tasks.serialize_task(db, await db.get(ResearchTask, task.id))
    assert view["status"] == "failed" and view["text_release"] == "withheld" and view["can_start"] is False


@pytest.mark.asyncio
async def test_ten_orphans_do_not_starve_another_users_task(task_store, monkeypatch):
    factory, owner, other = task_store
    monkeypatch.setattr(tasks, "MAX_ACTIVE_TASKS_PER_OWNER", 100, raising=False)
    chat_id = await _chat(factory, owner)
    orphan_ids = []
    async with factory() as db:
        for index in range(12):
            task = await tasks.create_task(db, owner.id, _command(f"orphan-key-{index:04d}", chat_session_id=chat_id))
            orphan_ids.append((await tasks.start_task(db, owner.id, task.id, task.version)).id)
    await _orphan_chat(factory, chat_id)
    async with factory() as db:
        victim = await tasks.create_task(db, other.id, _command("victim-key-0001"))
        victim = await tasks.start_task(db, other.id, victim.id, victim.version)
    assert await tasks.run_pending_once(factory, executor=_ok) == 1
    async with factory() as db:
        assert (await db.get(ResearchTask, victim.id)).status == "completed"
        for task_id in orphan_ids:
            row = await db.get(ResearchTask, task_id)
            assert row.status == "failed" and "chat session was deleted" in row.error
        kinds = set(await db.scalars(select(ResearchTaskEvent.kind).where(ResearchTaskEvent.task_id == orphan_ids[0])))
        assert "task.integrity_failed" in kinds
    # Nothing is left in the queued window.
    async with factory() as db:
        assert not list(await db.scalars(select(ResearchTask.id).where(ResearchTask.status == "queued")))


@pytest.mark.asyncio
async def test_scan_isolates_an_unexpected_error_on_one_task(task_store, monkeypatch):
    factory, owner, other = task_store
    async with factory() as db:
        broken = await tasks.create_task(db, owner.id, _command("broken-key-0001"))
        broken = await tasks.start_task(db, owner.id, broken.id, broken.version)
        healthy = await tasks.create_task(db, other.id, _command("healthy-key-001"))
        healthy = await tasks.start_task(db, other.id, healthy.id, healthy.version)
    real_claim = tasks._claim

    async def flaky_claim(db, task_id):
        if task_id == broken.id:
            raise RuntimeError("simulated storage outage")
        return await real_claim(db, task_id)

    monkeypatch.setattr(tasks, "_claim", flaky_claim)
    assert await tasks.run_pending_once(factory, executor=_ok) == 1
    async with factory() as db:
        assert (await db.get(ResearchTask, healthy.id)).status == "completed"
        # A transient infrastructure error is not a verdict on the task.
        assert (await db.get(ResearchTask, broken.id)).status == "queued"


@pytest.mark.asyncio
async def test_lingering_unclaimable_tasks_do_not_block_the_window(task_store, monkeypatch):
    factory, owner, other = task_store
    monkeypatch.setattr(tasks, "MAX_ACTIVE_TASKS_PER_OWNER", 100, raising=False)
    async with factory() as db:
        for index in range(11):
            task = await tasks.create_task(db, owner.id, _command(f"paused-key-{index:04d}"))
            await tasks.start_task(db, owner.id, task.id, task.version)
        # The owner requested deletion: these stay queued until erasure.
        (await db.get(User, owner.id)).account_status = "PENDING_DELETION"
        await db.commit()
        healthy = await tasks.create_task(db, other.id, _command("healthy-key-002"))
        healthy = await tasks.start_task(db, other.id, healthy.id, healthy.version)
    assert await tasks.run_pending_once(factory, executor=_ok) == 1
    async with factory() as db:
        assert (await db.get(ResearchTask, healthy.id)).status == "completed"


@pytest.mark.asyncio
async def test_active_task_cap_per_owner_returns_429_and_frees_on_completion(task_store, monkeypatch):
    factory, owner, other = task_store
    monkeypatch.setattr(tasks, "MAX_ACTIVE_TASKS_PER_OWNER", 2, raising=False)
    async with factory() as db:
        drafts = [await tasks.create_task(db, owner.id, _command(f"cap-key-{index:04d}")) for index in range(3)]
        draft_ids = [(draft.id, draft.version) for draft in drafts]
        for task_id, version in draft_ids[:2]:
            await tasks.start_task(db, owner.id, task_id, version)
    third_id, third_version = draft_ids[2]
    async with factory() as db:
        with pytest.raises(tasks.TaskError) as capped:
            await tasks.start_task(db, owner.id, third_id, third_version)
        assert capped.value.status_code == 429 and "limit" in capped.value.message
    async with factory() as db:
        assert (await db.get(ResearchTask, third_id)).status == "draft"
        # The cap is per account.
        foreign = await tasks.create_task(db, other.id, _command("cap-other-0001"))
        assert (await tasks.start_task(db, other.id, foreign.id, foreign.version)).status == "queued"
    assert await tasks.run_pending_once(factory, executor=_ok) == 3
    async with factory() as db:
        assert (await tasks.start_task(db, owner.id, third_id, third_version)).status == "queued"
    # A retry re-enters the queue and is capped in the same way.
    async with factory() as db:
        fourth = await tasks.create_task(db, owner.id, _command("cap-key-0003"))
        fourth = await tasks.start_task(db, owner.id, fourth.id, fourth.version)
        fourth = await tasks.cancel_task(db, owner.id, fourth.id, fourth.version)
        fifth = await tasks.create_task(db, owner.id, _command("cap-key-0004"))
        await tasks.start_task(db, owner.id, fifth.id, fifth.version)
        fourth_id, fourth_version = fourth.id, fourth.version
    async with factory() as db:
        with pytest.raises(tasks.TaskError) as capped_retry:
            await tasks.retry_task(db, owner.id, fourth_id, fourth_version)
        assert capped_retry.value.status_code == 429
