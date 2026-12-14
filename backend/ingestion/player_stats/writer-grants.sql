-- Run as the object owner. Create the dedicated NOLOGIN role first.
-- In disposable tests use psql variable writer = nfl_player_stats_test_writer.
GRANT USAGE ON SCHEMA public TO :"writer";
GRANT SELECT (id, code, name) ON public.teams TO :"writer";
GRANT SELECT (provider, source_team_code, team_id) ON public.team_aliases TO :"writer";
GRANT SELECT (id, provider, source_game_id, season, season_type, week,
    home_team_id, away_team_id, scheduled_kickoff_utc, status,
    source_artifact_id, source_record_sha256, external_ids) ON public.games TO :"writer";
GRANT SELECT ON public.player_identity_export_v1, public.player_accepted_export_v1,
    public.alembic_version TO :"writer";
GRANT SELECT (id, provider, artifact_path, sha256, provenance_notes),
    INSERT (id, provider, artifact_path, sha256, byte_size, documented_source_url, license_url, attribution)
    ON public.source_artifacts TO :"writer";
GRANT SELECT (id, kind), INSERT (id, kind, candidate_sha256, baseline_sha256, review_token, evidence)
    ON public.player_stats_batches TO :"writer";
GRANT INSERT (id, player_id, game_id, team_id, batch_id, previous_revision_id, identity_namespace,
    source_player_id, source_artifact_id, source_line, source_record_sha256, content_sha256,
    definition_version, raw_source_record, passing_yards, attempts, completions, passing_tds,
    passing_interceptions, rushing_yards, carries, rushing_tds, receiving_yards, receptions,
    targets, receiving_tds) ON public.player_game_stat_revisions TO :"writer";
GRANT SELECT (player_id, game_id, generation, batch_id, kind, actor, before_revision_id, after_revision_id)
    ON public.player_game_stat_selection_events TO :"writer";
GRANT EXECUTE ON FUNCTION public.player_stats_check_artifact(uuid, text),
    public.player_stats_context_valid(public.player_game_stat_revisions),
    public.player_stats_publish_import(uuid, uuid, uuid, uuid, integer) TO :"writer";
