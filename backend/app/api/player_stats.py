from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.schedule import validate_query_keys
from app.db.session import get_session
from app.repositories.player_stats import PlayerStatsRepository
from app.schemas.player_stats import (
    PlayerGameLogFilters, PlayerGameLogMeta, PlayerGameLogResponse, PlayerGameStats,
    PlayerSearchFilters, PlayerSearchMeta, PlayerSearchResponse, PlayerSearchResult,
)
from app.schemas.schedule import ErrorResponse


class PlayerNotFound(Exception):
    pass


router = APIRouter(
    prefix="/api/players", tags=["player statistics"], dependencies=[Depends(validate_query_keys)],
    responses={status: {"model": ErrorResponse} for status in (404, 405, 422, 503)},
)


@router.get("", response_model=PlayerSearchResponse)
def search_players(
    filters: Annotated[PlayerSearchFilters, Query()],
    session: Session = Depends(get_session),
):
    """Find canonical players by UUID, exact GSIS key, or approved display label."""
    rows = PlayerStatsRepository(session).search(filters)
    data = [PlayerSearchResult.model_validate(row) for row in rows[:filters.limit]]
    return PlayerSearchResponse(
        data=data,
        meta=PlayerSearchMeta(limit=filters.limit, returned_count=len(data), has_more=len(rows) > filters.limit),
    )


@router.get("/{player_id}/games", response_model=PlayerGameLogResponse)
def player_games(
    player_id: UUID,
    filters: Annotated[PlayerGameLogFilters, Query()],
    session: Session = Depends(get_session),
):
    """Return accepted observations in season and kickoff order. Both filters are optional."""
    rows = PlayerStatsRepository(session).games(player_id, filters)
    if not rows:
        raise PlayerNotFound
    games = [PlayerGameStats.model_validate(row) for row in rows if row["game_id"] is not None]
    return PlayerGameLogResponse(
        data=games,
        meta=PlayerGameLogMeta(player_id=player_id, returned_count=len(games), **filters.model_dump()),
    )
