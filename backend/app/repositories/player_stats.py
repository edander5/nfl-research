from uuid import UUID

from sqlalchemy import Integer, Text, bindparam, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Session

from app.schemas.player_stats import PlayerGameLogFilters, PlayerSearchFilters


# Prefer exact GSIS matches and collapse multiple GSIS keys to one result per UUID.
PLAYER_SEARCH = text("""
    SELECT player_id, gsis_id, display_name, position, display_name IS NOT NULL AS display_label_available
    FROM (
        SELECT DISTINCT ON (player_id) player_id, gsis_id, display_name, position,
               CASE WHEN gsis_id = :search THEN 0 ELSE 1 END AS match_rank
        FROM public.player_search_v1
        WHERE (NOT :offense_only OR position IN ('QB','RB','FB','WR','TE'))
          AND (player_id = :player_id
           OR gsis_id = :search
           OR (:player_id IS NULL AND strpos(lower(display_name), lower(:search)) > 0))
        ORDER BY player_id, match_rank, gsis_id COLLATE "C" NULLS LAST
    ) AS matches
    ORDER BY match_rank, lower(display_name) COLLATE "C" NULLS LAST, player_id
    LIMIT :limit
""").bindparams(
    bindparam("player_id", type_=PGUUID),
    bindparam("search", type_=Text),
    bindparam("limit", type_=Integer),
)


# One SELECT distinguishes an unknown player from a known player with no matches,
# using the same snapshot for both the existence check and the accepted log.
GAME_LOG = text("""
    SELECT log.*
    FROM (
        SELECT player_id FROM public.player_game_log_v1
        WHERE player_id = :player_id LIMIT 1
    ) AS player
    LEFT JOIN public.player_game_log_v1 AS log
      ON log.player_id = player.player_id
      AND log.game_id IS NOT NULL
      AND (:season IS NULL OR log.season = :season)
      AND (:season_type IS NULL OR log.season_type = :season_type)
    ORDER BY log.season, log.scheduled_kickoff_utc NULLS LAST,
             log.week, log.provider, log.source_game_id, log.game_id
""").bindparams(
    bindparam("player_id", type_=PGUUID),
    bindparam("season", type_=Integer),
    bindparam("season_type", type_=Text),
)


class PlayerStatsRepository:
    def __init__(self, session: Session):
        self.session = session

    def search(self, filters: PlayerSearchFilters):
        try:
            player_id = UUID(filters.search)
        except ValueError:
            player_id = None
        self.session.execute(text("SET TRANSACTION READ ONLY"))
        return self.session.execute(PLAYER_SEARCH, {
            "player_id": player_id,
            "search": filters.search,
            "offense_only": filters.offense_only,
            "limit": filters.limit + 1,
        }).mappings().all()

    def games(self, player_id: UUID, filters: PlayerGameLogFilters):
        self.session.execute(text("SET TRANSACTION READ ONLY"))
        return self.session.execute(GAME_LOG, {
            "player_id": player_id,
            "season": filters.season,
            "season_type": filters.season_type,
        }).mappings().all()
