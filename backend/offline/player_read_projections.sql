-- Proposed owner-run DDL. Only isolated tests apply this file in this task.
CREATE VIEW public.player_identity_export_v1 AS
SELECT p.id AS player_id, i.namespace, i.external_id
FROM public.players p LEFT JOIN public.player_identifiers i ON i.player_id = p.id;

CREATE VIEW public.player_accepted_export_v1 AS
SELECT p.player_id, p.game_id, p.revision_id, p.generation,
       r.team_id, r.definition_version, r.content_sha256,
       r.passing_yards, r.attempts, r.completions, r.passing_tds,
       r.passing_interceptions, r.rushing_yards, r.carries, r.rushing_tds,
       r.receiving_yards, r.receptions, r.targets, r.receiving_tds,
       r.source_artifact_id, a.sha256 AS source_sha256, a.origin_status,
       a.documented_source_url, a.source_revision, a.license_url, a.attribution,
       r.source_record_sha256, r.source_line,
       CASE WHEN p.revision_id IS NOT NULL THEN coalesce(
           g.provider = 'nflverse'
           AND g.source_game_id = r.raw_source_record->>'game_id'
           AND g.season::text = r.raw_source_record->>'season'
           AND g.season_type = r.raw_source_record->>'season_type'
           AND g.week::text = r.raw_source_record->>'week'
           AND t.team_id = r.team_id
           AND ((t.team_id = g.home_team_id AND o.team_id = g.away_team_id)
             OR (t.team_id = g.away_team_id AND o.team_id = g.home_team_id)), false)
       END AS context_valid
FROM public.player_game_stats_accepted p
JOIN public.games g ON g.id = p.game_id
LEFT JOIN public.player_game_stat_revisions r
  ON (r.id, r.player_id, r.game_id) = (p.revision_id, p.player_id, p.game_id)
LEFT JOIN public.source_artifacts a ON a.id = r.source_artifact_id
LEFT JOIN public.team_aliases t ON t.provider = g.provider
 AND t.source_team_code = r.raw_source_record->>'team'
LEFT JOIN public.team_aliases o ON o.provider = g.provider
 AND o.source_team_code = r.raw_source_record->>'opponent_team';

REVOKE ALL ON public.player_identity_export_v1, public.player_accepted_export_v1
    FROM PUBLIC, nfl_api, nfl_ingest;
GRANT SELECT ON public.player_identity_export_v1, public.player_accepted_export_v1 TO nfl_api;
