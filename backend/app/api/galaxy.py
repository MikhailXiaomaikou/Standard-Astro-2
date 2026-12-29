"""Account-scoped exploratory studies. No input here grants scientific evidence status."""

import asyncio
import hashlib
import io
import json
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID
from zipfile import ZipFile

from fastapi import APIRouter, Depends, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, StringConstraints
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.research_tasks import require_task_feature
from app.auth import get_current_user
from app.models.database import get_db
from app.models.galaxy_records import GalaxyExperiment, GalaxyProject
from app.models.schemas import User
from app.services import galaxy_sdss
from app.services.galaxy_catalogue import MAX_BYTES
from app.services.galaxy_experiment import build_experiment, compare_redshifts
from app.services.research_tasks.coordinator import _lock_active_owner

router = APIRouter(prefix="/api/galaxy", tags=["galaxy"], dependencies=[Depends(require_task_feature)])
DB = Annotated[AsyncSession, Depends(get_db)]
Owner = Annotated[User, Depends(get_current_user)]
# Limit simultaneous fits and five-band photometry transforms per API process.
_fit_slots = asyncio.Semaphore(2)


class ProjectInput(BaseModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\x00-\x1f]+$")]


def _iso(value: datetime) -> str:
    # SQLite returns naive UTC even for timezone-aware columns.
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()


def _project_view(p: GalaxyProject) -> dict:
    return {"id": str(p.id), "title": p.title, "created_at": _iso(p.created_at)}


async def _require_project(db: DB, owner_id: UUID, project_id: UUID) -> None:
    owned = await db.scalar(select(GalaxyProject.id).where(
        GalaxyProject.id == project_id, GalaxyProject.user_id == owner_id,
    ))
    if not owned:
        raise HTTPException(404, "研究项目不存在。")


async def _lock_owner(db: DB, owner_id: UUID) -> None:
    if not await _lock_active_owner(db, owner_id):
        raise HTTPException(403, "账户不可用。")


@router.get("/sdss")
async def query_info(user: Owner):
    return galaxy_sdss.sdss_source()


@router.get("/projects")
async def projects(db: DB, user: Owner):
    rows = await db.scalars(select(GalaxyProject).where(GalaxyProject.user_id == user.id)
                            .order_by(GalaxyProject.created_at.desc(), GalaxyProject.id))
    return [_project_view(row) for row in rows]


@router.post("/projects", status_code=201)
async def create_project(command: ProjectInput, db: DB, user: Owner):
    await _lock_owner(db, user.id)
    project = GalaxyProject(user_id=user.id, title=command.title)
    db.add(project)
    await db.commit()
    return _project_view(project)


@router.delete("/projects/{project_id}", status_code=204)
async def delete_project(project_id: UUID, db: DB, user: Owner):
    await _lock_owner(db, user.id)
    await _require_project(db, user.id, project_id)
    await db.execute(delete(GalaxyExperiment).where(GalaxyExperiment.project_id == project_id))
    await db.execute(delete(GalaxyProject).where(GalaxyProject.id == project_id, GalaxyProject.user_id == user.id))
    await db.commit()


@router.get("/projects/{project_id}/experiments")
async def history(project_id: UUID, db: DB, user: Owner):
    await _require_project(db, user.id, project_id)
    runs = await db.scalars(select(GalaxyExperiment).where(GalaxyExperiment.project_id == project_id)
                            .order_by(GalaxyExperiment.created_at.desc(), GalaxyExperiment.id))
    return [{
        "id": str(row.id), "project_id": str(row.project_id), "source": row.source,
        "n": row.n, "z_min": row.z_min, "z_max": row.z_max, "created_at": _iso(row.created_at),
    } for row in runs]


@router.post("/projects/{project_id}/experiments", status_code=201)
async def run_experiment(
    project_id: UUID, db: DB, user: Owner,
    source: Annotated[Literal["sample", "csv", "sdss"], Form()],
    z_min: Annotated[float, Form()], z_max: Annotated[float, Form()],
    file: UploadFile | None = None,
):
    owner_id = user.id
    await _require_project(db, owner_id, project_id)
    if not 0 <= z_min < z_max <= 1:
        raise HTTPException(422, "请设置 0 ≤ 红移下限 < 红移上限 ≤ 1。")
    if (source == "csv") != (file is not None):
        raise HTTPException(422, "仅 CSV 导入需要上传一个数据文件。")
    # Release the read transaction before waiting for SkyServer or CPU work.
    await db.commit()
    content = await file.read(MAX_BYTES + 1) if file else b""
    official = None
    try:
        async with _fit_slots:
            if source == "sdss":
                text, official = await galaxy_sdss.fetch_sdss_sample()
                content = text.encode("utf-8")
            result, archive = await asyncio.to_thread(
                build_experiment, project_id, source, z_min, z_max, content, official,
            )
    except galaxy_sdss.SdssSampleError as exc:
        raise HTTPException(503 if source == "sdss" else 422, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    # Recheck under the same account lock as deletion. A project removed
    # during analysis must never be recreated by a late result.
    await _lock_owner(db, owner_id)
    await _require_project(db, owner_id, project_id)
    db.add(GalaxyExperiment(
        id=UUID(result["id"]), project_id=project_id, source=source, n=result["n"],
        z_min=z_min, z_max=z_max, created_at=datetime.fromisoformat(result["created_at"]),
        archive=archive, archive_sha256=hashlib.sha256(archive).hexdigest(),
    ))
    await db.commit()
    return result


async def _owned_archive(db: DB, owner_id: UUID, experiment_id: UUID) -> bytes:
    row = (await db.execute(
        select(GalaxyExperiment.archive, GalaxyExperiment.archive_sha256)
        .join(GalaxyProject).where(GalaxyExperiment.id == experiment_id, GalaxyProject.user_id == owner_id)
    )).one_or_none()
    if row is None:
        raise HTTPException(404, "实验不存在。")
    if hashlib.sha256(row.archive).hexdigest() != row.archive_sha256:
        raise HTTPException(409, "实验文件校验失败，无法读取。")
    return row.archive


@router.get("/experiments/{experiment_id}")
async def read_experiment(experiment_id: UUID, db: DB, user: Owner):
    data = await _owned_archive(db, user.id, experiment_id)
    with ZipFile(io.BytesIO(data)) as bundle:
        return json.loads(bundle.read("result.json"))


@router.get("/experiments/{experiment_id}/redshift-split")
async def redshift_split(experiment_id: UUID, db: DB, user: Owner, response: Response):
    data = await _owned_archive(db, user.id, experiment_id)
    await db.commit()
    response.headers["Cache-Control"] = "private, no-store"
    try:
        async with _fit_slots:
            return await asyncio.to_thread(compare_redshifts, data)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/experiments/{experiment_id}/export")
async def export_experiment(experiment_id: UUID, db: DB, user: Owner):
    data = await _owned_archive(db, user.id, experiment_id)
    return Response(data, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="Mr-SFR-{experiment_id}.zip"',
        "Cache-Control": "private, no-store",
    })
