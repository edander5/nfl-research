from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Integer, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AvailabilitySnapshot(Base):
    __tablename__ = 'availability_snapshots'

    season: Mapped[int] = mapped_column(Integer, primary_key=True)
    depth_observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    depth_artifact_id: Mapped[UUID] = mapped_column(ForeignKey('source_artifacts.id', ondelete='RESTRICT'))
    roster_artifact_id: Mapped[UUID] = mapped_column(ForeignKey('source_artifacts.id', ondelete='RESTRICT'))
    injury_artifact_id: Mapped[UUID] = mapped_column(ForeignKey('source_artifacts.id', ondelete='RESTRICT'))


class TeamAvailability(Base):
    __tablename__ = 'team_availability'

    season: Mapped[int] = mapped_column(ForeignKey('availability_snapshots.season', ondelete='RESTRICT'),
                                        primary_key=True)
    team_id: Mapped[UUID] = mapped_column(ForeignKey('teams.id', ondelete='RESTRICT'), primary_key=True)
    depth: Mapped[list] = mapped_column(JSONB)
    roster: Mapped[dict] = mapped_column(JSONB)
    injuries: Mapped[dict] = mapped_column(JSONB)
