"""Private Mr–SFR studies, separate from reviewed research jobs and evidence packs."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, Integer, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.database import Base
from app.models.schemas import UUIDType


class GalaxyProject(Base):
    __tablename__ = "galaxy_projects"

    id: Mapped[uuid.UUID] = mapped_column(UUIDType(), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUIDType(), ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class GalaxyExperiment(Base):
    __tablename__ = "galaxy_experiments"

    id: Mapped[uuid.UUID] = mapped_column(UUIDType(), primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(UUIDType(), ForeignKey("galaxy_projects.id"), index=True)
    source: Mapped[str] = mapped_column(String(12))
    z_min: Mapped[float] = mapped_column(Float)
    z_max: Mapped[float] = mapped_column(Float)
    n: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Archive the exact result, inputs and analysis code together. Lists never load this blob.
    archive: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    archive_sha256: Mapped[str] = mapped_column(String(64))
