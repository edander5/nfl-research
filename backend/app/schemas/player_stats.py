"""Recorded game observations for player charts and prop-line research."""
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.schedule import SeasonType, TeamView


class PlayerSearchFilters(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    offense_only: bool = False
    search: str = Field(min_length=1, max_length=128, pattern=r"^[^\x00]+$")
    limit: int = Field(default=20, ge=1, le=50)


class PlayerSearchResult(BaseModel):
    player_id: UUID
    gsis_id: str | None
    position: str | None = None
    display_name: str | None
    display_label_available: bool


class PlayerSearchMeta(BaseModel):
    limit: int
    returned_count: int
    has_more: bool


class PlayerSearchResponse(BaseModel):
    data: list[PlayerSearchResult]
    meta: PlayerSearchMeta


class PlayerGameLogFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    season: int | None = Field(default=None, ge=2024, le=2026)
    season_type: SeasonType | None = None


class PlayerGameStats(BaseModel):
    game_id: UUID
    provider: str
    source_game_id: str
    season: int
    season_type: SeasonType
    game_type: Literal["REG", "WC", "DIV", "CON", "SB"]
    week: int
    scheduled_kickoff_utc: datetime | None
    source_gameday: date | None
    status: Literal["UNKNOWN", "FINAL"]
    team: TeamView
    opponent: TeamView
    side: Literal["HOME", "AWAY"]
    accepted_revision_id: UUID
    selection_generation: int
    definition_version: str
    passing_yards: int | None
    attempts: int | None
    completions: int | None
    passing_tds: int | None
    passing_interceptions: int | None
    rushing_yards: int | None
    carries: int | None
    rushing_tds: int | None
    receiving_yards: int | None
    receptions: int | None
    targets: int | None
    receiving_tds: int | None


class PlayerGameLogMeta(PlayerGameLogFilters):
    player_id: UUID
    returned_count: int
    statistics_semantics: str = "Current accepted recorded statistics only. Missing games do not establish participation."


class PlayerGameLogResponse(BaseModel):
    data: list[PlayerGameStats]
    meta: PlayerGameLogMeta
