"""Owner-scoped commands for the Standard Astro 2 task center."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user
from app.config import settings
from app.models.database import get_db
from app.models.schemas import User
from app.models.task_records import ResearchTask, ResearchTaskEvent
from app.services.research_tasks import coordinator as tasks
from app.services.research_tasks.contracts import PlanCreate, TaskCreate, TaskEventList, TaskList, TaskResultView, TaskView, VersionCommand

def require_task_feature():
    if not settings.research_tasks_enabled:
        raise HTTPException(status_code=404, detail="Research tasks are not enabled")


router = APIRouter(prefix="/api/research/tasks", tags=["research-tasks"], dependencies=[Depends(require_task_feature)])


async def _command(db, action, *args, **kwargs):
    try:
        return await action(db, *args, **kwargs)
    except tasks.TaskError as exc:
        await db.rollback()
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("", response_model=TaskList)
async def list_tasks(status: str | None = None, workspace_id: uuid.UUID | None = None, chat_session_id: uuid.UUID | None = None,
                     offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    filters = [ResearchTask.user_id == user.id]
    if status:
        filters.append(ResearchTask.status == status)
    if workspace_id:
        filters.append(ResearchTask.workspace_id == workspace_id)
    if chat_session_id:
        filters.append(ResearchTask.chat_session_id == chat_session_id)
    count = await db.scalar(select(func.count()).select_from(ResearchTask).where(*filters))
    rows = (await db.scalars(select(ResearchTask).where(*filters).order_by(ResearchTask.created_at.desc(), ResearchTask.id).offset(offset).limit(limit))).all()
    return {"items": [await _command(db, tasks.serialize_task, row, detailed=False) for row in rows], "total": int(count or 0)}


@router.post("", response_model=TaskView)
async def create_task(command: TaskCreate, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    task = await _command(db, tasks.create_task, user.id, command)
    return await tasks.serialize_task(db, task)


@router.get("/{task_id}", response_model=TaskView)
async def get_task(task_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    # A broken chat/record binding is reported inside the view, not as an error.
    return await _command(db, tasks.serialize_task, await _command(db, tasks.owned_task, user.id, task_id, validate_context=False))


@router.post("/{task_id}/plans", response_model=TaskView)
async def create_plan(task_id: uuid.UUID, command: PlanCreate, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return await tasks.serialize_task(db, await _command(db, tasks.add_plan, user.id, task_id, command))


@router.post("/{task_id}/start", response_model=TaskView)
async def start_task(task_id: uuid.UUID, command: VersionCommand, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return await tasks.serialize_task(db, await _command(db, tasks.start_task, user.id, task_id, command.expected_version))


@router.post("/{task_id}/cancel", response_model=TaskView)
async def cancel_task(task_id: uuid.UUID, command: VersionCommand, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return await tasks.serialize_task(db, await _command(db, tasks.cancel_task, user.id, task_id, command.expected_version))


@router.post("/{task_id}/retry", response_model=TaskView)
async def retry_task(task_id: uuid.UUID, command: VersionCommand, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return await tasks.serialize_task(db, await _command(db, tasks.retry_task, user.id, task_id, command.expected_version))


@router.get("/{task_id}/events", response_model=TaskEventList)
async def task_events(task_id: uuid.UUID, after_seq: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500),
                      db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    await _command(db, tasks.owned_task, user.id, task_id, validate_context=False)
    rows = (await db.scalars(select(ResearchTaskEvent).where(ResearchTaskEvent.task_id == task_id, ResearchTaskEvent.seq > after_seq)
                            .order_by(ResearchTaskEvent.seq).limit(limit))).all()
    return {"items": [{"seq": row.seq, "kind": row.kind, "state_version": row.state_version,
                        "payload": row.payload, "created_at": tasks._date(row.created_at)} for row in rows],
            "next_seq": rows[-1].seq if rows else after_seq}


@router.get("/{task_id}/result", response_model=TaskResultView)
async def task_result(task_id: uuid.UUID, plan_version: int | None = Query(None, ge=0),
                      db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return await _command(db, tasks.historical_result, user.id, task_id, plan_version)
