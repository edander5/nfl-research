-- Owner-run DDL, applied only to disposable PostgreSQL in this task.
-- A player without current selections has a row with null game columns.
CREATE VIEW public.player_game_log_v1 AS
SELECT p.id AS player_id, g.id AS game_id, g.provider, g.source_game_id,
       g.season, g.season_type, g.game_type, g.week, g.scheduled_kickoff_utc,
       g.source_gameday, g.status,
       jsonb_build_object('id', t.id, 'code', t.code, 'name', t.name) AS team,
       jsonb_build_object('id', o.id, 'code', o.code, 'name', o.name) AS opponent,
       CASE WHEN r.team_id = g.home_team_id THEN 'HOME'
            WHEN r.team_id = g.away_team_id THEN 'AWAY' END AS side,
       r.id AS accepted_revision_id, a.generation AS selection_generation,
       r.definition_version,
       r.passing_yards, r.attempts, r.completions, r.passing_tds, r.passing_interceptions,
       r.rushing_yards, r.carries, r.rushing_tds,
       r.receiving_yards, r.receptions, r.targets, r.receiving_tds
FROM public.players p
LEFT JOIN (
    public.player_game_stats_accepted a
    JOIN public.player_game_stat_revisions r
      ON (r.id, r.player_id, r.game_id) = (a.revision_id, a.player_id, a.game_id)
    JOIN public.games g ON g.id = a.game_id AND r.team_id IN (g.home_team_id, g.away_team_id)
    JOIN public.teams t ON t.id = r.team_id
    JOIN public.teams o ON o.id = CASE WHEN t.id = g.home_team_id THEN g.away_team_id
                                     ELSE g.home_team_id END
) ON a.player_id = p.id;

REVOKE ALL ON public.player_game_log_v1 FROM PUBLIC, nfl_api, nfl_ingest;
GRANT SELECT ON public.player_game_log_v1 TO nfl_api;
