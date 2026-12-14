"""Add the inactive player identity and recorded-stat foundation."""

from alembic import op

revision = "0003_player_stats"
down_revision = "0002_team_stats"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE players (
    id UUID NOT NULL,
    display_name TEXT,
    recorded_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_players PRIMARY KEY (id),
    CONSTRAINT ck_players_name_nonblank CHECK (btrim(display_name) <> '')
)
""")
    op.execute("""CREATE TABLE player_identifiers (
    namespace TEXT NOT NULL,
    external_id TEXT NOT NULL,
    player_id UUID NOT NULL,
    source_artifact_id UUID NOT NULL,
    source_line INTEGER NOT NULL,
    source_record_sha256 TEXT NOT NULL,
    recorded_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_player_identifiers PRIMARY KEY (namespace, external_id),
    CONSTRAINT uq_player_identifiers_key_player UNIQUE (namespace, external_id, player_id),
    CONSTRAINT ck_player_identifiers_key_nonblank CHECK (btrim(namespace) <> '' AND btrim(external_id) <> ''),
    CONSTRAINT ck_player_identifiers_source_line CHECK (source_line >= 2),
    CONSTRAINT ck_player_identifiers_source_record_sha256 CHECK (source_record_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT fk_player_identifiers_player_id_players FOREIGN KEY(player_id) REFERENCES players (id) ON DELETE RESTRICT,
    CONSTRAINT fk_player_identifiers_source_artifact_id_source_artifacts FOREIGN KEY(source_artifact_id) REFERENCES source_artifacts (id) ON DELETE RESTRICT
)
""")
    op.execute('CREATE INDEX ix_player_identifiers_player_id ON player_identifiers (player_id)')
    op.execute("""CREATE TABLE player_stats_batches (
    id UUID NOT NULL,
    kind TEXT NOT NULL,
    candidate_sha256 TEXT NOT NULL,
    baseline_sha256 TEXT NOT NULL,
    review_token TEXT NOT NULL,
    evidence JSONB NOT NULL,
    recorded_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_player_stats_batches PRIMARY KEY (id),
    CONSTRAINT ck_player_stats_batches_kind CHECK (kind IN ('IMPORT', 'ROLLBACK', 'RETRACT')),
    CONSTRAINT ck_player_stats_batches_evidence_object CHECK (jsonb_typeof(evidence) = 'object'),
    CONSTRAINT ck_player_stats_batches_retraction_reason CHECK (kind <> 'RETRACT' OR (jsonb_typeof(evidence->'reason') = 'string' AND coalesce(btrim(evidence->>'reason'), '') <> '')),
    CONSTRAINT ck_player_stats_batches_candidate_sha256 CHECK (candidate_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_player_stats_batches_baseline_sha256 CHECK (baseline_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_player_stats_batches_review_token CHECK (review_token ~ '^[0-9a-f]{64}$')
)
""")
    op.execute("""CREATE TABLE player_game_stat_revisions (
    id UUID NOT NULL,
    player_id UUID NOT NULL,
    game_id UUID NOT NULL,
    team_id UUID NOT NULL,
    batch_id UUID NOT NULL,
    previous_revision_id UUID,
    identity_namespace TEXT NOT NULL,
    source_player_id TEXT NOT NULL,
    source_artifact_id UUID NOT NULL,
    source_line INTEGER NOT NULL,
    source_record_sha256 TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    definition_version TEXT NOT NULL,
    raw_source_record JSONB NOT NULL,
    recorded_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    passing_yards INTEGER,
    attempts INTEGER,
    completions INTEGER,
    passing_tds INTEGER,
    passing_interceptions INTEGER,
    rushing_yards INTEGER,
    carries INTEGER,
    rushing_tds INTEGER,
    receiving_yards INTEGER,
    receptions INTEGER,
    targets INTEGER,
    receiving_tds INTEGER,
    CONSTRAINT pk_player_game_stat_revisions PRIMARY KEY (id),
    CONSTRAINT uq_player_stat_revision_key UNIQUE (id, player_id, game_id),
    CONSTRAINT uq_player_stat_revision_batch_key UNIQUE (batch_id, player_id, game_id),
    CONSTRAINT fk_player_stat_revision_previous FOREIGN KEY(previous_revision_id, player_id, game_id) REFERENCES player_game_stat_revisions (id, player_id, game_id) ON DELETE RESTRICT,
    CONSTRAINT fk_player_stat_revision_identifier FOREIGN KEY(identity_namespace, source_player_id, player_id) REFERENCES player_identifiers (namespace, external_id, player_id) ON DELETE RESTRICT,
    CONSTRAINT ck_player_game_stat_revisions_definition CHECK (definition_version = 'nflverse_weekly_recorded_v1'),
    CONSTRAINT ck_player_game_stat_revisions_source_line CHECK (source_line >= 2),
    CONSTRAINT ck_player_game_stat_revisions_raw_object CHECK (jsonb_typeof(raw_source_record) = 'object'),
    CONSTRAINT ck_player_game_stat_revisions_counts CHECK ((attempts >= 0 OR attempts IS NULL) AND (completions >= 0 OR completions IS NULL) AND (passing_tds >= 0 OR passing_tds IS NULL) AND (passing_interceptions >= 0 OR passing_interceptions IS NULL) AND (carries >= 0 OR carries IS NULL) AND (rushing_tds >= 0 OR rushing_tds IS NULL) AND (receptions >= 0 OR receptions IS NULL) AND (targets >= 0 OR targets IS NULL) AND (receiving_tds >= 0 OR receiving_tds IS NULL)),
    CONSTRAINT ck_player_game_stat_revisions_completions_attempts CHECK (completions <= attempts),
    CONSTRAINT ck_player_game_stat_revisions_receptions_targets CHECK (receptions <= targets),
    CONSTRAINT ck_player_game_stat_revisions_source_record_sha256 CHECK (source_record_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_player_game_stat_revisions_content_sha256 CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT fk_player_game_stat_revisions_player_id_players FOREIGN KEY(player_id) REFERENCES players (id) ON DELETE RESTRICT,
    CONSTRAINT fk_player_game_stat_revisions_game_id_games FOREIGN KEY(game_id) REFERENCES games (id) ON DELETE RESTRICT,
    CONSTRAINT fk_player_game_stat_revisions_team_id_teams FOREIGN KEY(team_id) REFERENCES teams (id) ON DELETE RESTRICT,
    CONSTRAINT fk_player_game_stat_revisions_batch_id_player_stats_batches FOREIGN KEY(batch_id) REFERENCES player_stats_batches (id) ON DELETE RESTRICT,
    CONSTRAINT fk_player_game_stat_revisions_source_artifact_id_source_e326 FOREIGN KEY(source_artifact_id) REFERENCES source_artifacts (id) ON DELETE RESTRICT
)
""")
    op.execute('CREATE INDEX ix_player_game_stat_revisions_source_artifact_id ON player_game_stat_revisions (source_artifact_id)')
    op.execute('CREATE INDEX ix_player_stat_revision_player_game ON player_game_stat_revisions (player_id, game_id)')
    op.execute("""CREATE TABLE player_game_stats_accepted (
    player_id UUID NOT NULL,
    game_id UUID NOT NULL,
    revision_id UUID,
    batch_id UUID NOT NULL,
    generation INTEGER NOT NULL,
    CONSTRAINT pk_player_game_stats_accepted PRIMARY KEY (player_id, game_id),
    CONSTRAINT fk_player_stat_accepted_revision FOREIGN KEY(revision_id, player_id, game_id) REFERENCES player_game_stat_revisions (id, player_id, game_id) ON DELETE RESTRICT,
    CONSTRAINT ck_player_game_stats_accepted_generation CHECK (generation >= 1),
    CONSTRAINT fk_player_game_stats_accepted_player_id_players FOREIGN KEY(player_id) REFERENCES players (id) ON DELETE RESTRICT,
    CONSTRAINT fk_player_game_stats_accepted_game_id_games FOREIGN KEY(game_id) REFERENCES games (id) ON DELETE RESTRICT,
    CONSTRAINT fk_player_game_stats_accepted_batch_id_player_stats_batches FOREIGN KEY(batch_id) REFERENCES player_stats_batches (id) ON DELETE RESTRICT
)
""")
    op.execute('CREATE INDEX ix_player_stat_accepted_game_player ON player_game_stats_accepted (game_id, player_id)')
    op.execute("""CREATE TABLE player_game_stat_selection_events (
    player_id UUID NOT NULL,
    game_id UUID NOT NULL,
    generation INTEGER NOT NULL,
    batch_id UUID NOT NULL,
    kind TEXT NOT NULL,
    actor TEXT NOT NULL,
    before_revision_id UUID,
    after_revision_id UUID,
    recorded_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_player_game_stat_selection_events PRIMARY KEY (player_id, game_id, generation),
    CONSTRAINT fk_player_stat_event_before FOREIGN KEY(before_revision_id, player_id, game_id) REFERENCES player_game_stat_revisions (id, player_id, game_id) ON DELETE RESTRICT,
    CONSTRAINT fk_player_stat_event_after FOREIGN KEY(after_revision_id, player_id, game_id) REFERENCES player_game_stat_revisions (id, player_id, game_id) ON DELETE RESTRICT,
    CONSTRAINT uq_player_stat_event_batch_key UNIQUE (batch_id, player_id, game_id),
    CONSTRAINT ck_player_game_stat_selection_events_generation CHECK (generation >= 1 AND (generation > 1 OR kind = 'INSERT')),
    CONSTRAINT ck_player_game_stat_selection_events_transition CHECK ((kind = 'INSERT' AND before_revision_id IS NULL AND after_revision_id IS NOT NULL) OR (kind = 'REPLACE' AND before_revision_id IS NOT NULL AND after_revision_id IS NOT NULL AND before_revision_id <> after_revision_id) OR (kind = 'RETRACT' AND before_revision_id IS NOT NULL AND after_revision_id IS NULL)),
    CONSTRAINT fk_player_game_stat_selection_events_player_id_players FOREIGN KEY(player_id) REFERENCES players (id) ON DELETE RESTRICT,
    CONSTRAINT fk_player_game_stat_selection_events_game_id_games FOREIGN KEY(game_id) REFERENCES games (id) ON DELETE RESTRICT,
    CONSTRAINT fk_player_game_stat_selection_events_batch_id_player_st_0d8c FOREIGN KEY(batch_id) REFERENCES player_stats_batches (id) ON DELETE RESTRICT
)
""")

    op.execute("""
CREATE FUNCTION public.player_stats_append_only() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    RAISE EXCEPTION 'Player history is append-only' USING ERRCODE = '23514';
END $$;
CREATE FUNCTION public.player_stats_check_artifact(artifact uuid, kind text) RETURNS boolean
LANGUAGE sql STABLE SET search_path = pg_catalog AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.source_artifacts a
        WHERE a.id = artifact AND a.provider = 'nflverse'
          AND a.artifact_path = 'player-artifact://' || kind || '/' || a.sha256
          AND a.provenance_notes IS NULL
    )
$$;
CREATE FUNCTION public.player_stats_check_identifier() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    IF NOT public.player_stats_check_artifact(NEW.source_artifact_id, 'registry') THEN
        RAISE EXCEPTION 'Unsupported player identifier provenance' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
CREATE FUNCTION public.player_stats_context_valid(r public.player_game_stat_revisions) RETURNS boolean
LANGUAGE sql STABLE SET search_path = pg_catalog AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.games g
        JOIN public.team_aliases t ON t.provider = g.provider
             AND t.source_team_code = r.raw_source_record->>'team'
        JOIN public.team_aliases o ON o.provider = g.provider
             AND o.source_team_code = r.raw_source_record->>'opponent_team'
        WHERE g.id = r.game_id AND g.provider = 'nflverse'
          AND g.source_game_id = r.raw_source_record->>'game_id'
          AND g.season::text = r.raw_source_record->>'season'
          AND g.season_type = r.raw_source_record->>'season_type'
          AND g.week::text = r.raw_source_record->>'week'
          AND t.team_id = r.team_id
          AND ((t.team_id = g.home_team_id AND o.team_id = g.away_team_id)
            OR (t.team_id = g.away_team_id AND o.team_id = g.home_team_id))
    )
$$;
CREATE FUNCTION public.player_stats_check_revision() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    IF NEW.identity_namespace <> 'gsis'
       OR NEW.source_player_id IS DISTINCT FROM NEW.raw_source_record->>'player_id'
       OR NEW.previous_revision_id = NEW.id
       OR NOT EXISTS (SELECT 1 FROM public.player_stats_batches b WHERE b.id = NEW.batch_id AND b.kind = 'IMPORT')
       OR NOT public.player_stats_check_artifact(NEW.source_artifact_id, 'weekly')
       OR NOT public.player_stats_context_valid(NEW) THEN
        RAISE EXCEPTION 'Player revision provenance or canonical context mismatch' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
CREATE FUNCTION public.player_stats_lock_selection() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    PERFORM pg_catalog.pg_advisory_xact_lock(202426, 1);
    RETURN NULL;
END $$;
CREATE FUNCTION public.player_stats_check_selection() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
DECLARE
    prior public.player_game_stat_selection_events%ROWTYPE;
    target public.player_game_stat_revisions%ROWTYPE;
    batch_kind text;
    batch_evidence jsonb;
    before_id uuid;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Player selections require an audited transition' USING ERRCODE = '23514';
    END IF;
    SELECT * INTO prior FROM public.player_game_stat_selection_events
      WHERE player_id = NEW.player_id AND game_id = NEW.game_id
      ORDER BY generation DESC LIMIT 1;
    IF TG_OP = 'UPDATE' THEN
        before_id := OLD.revision_id;
        IF (NEW.player_id, NEW.game_id) IS DISTINCT FROM (OLD.player_id, OLD.game_id)
           OR NEW.generation IS DISTINCT FROM OLD.generation + 1
           OR (prior.generation, prior.after_revision_id, prior.batch_id)
              IS DISTINCT FROM (OLD.generation, OLD.revision_id, OLD.batch_id)
           OR NEW.revision_id IS NOT DISTINCT FROM before_id THEN
            RAISE EXCEPTION 'Invalid player selection chain' USING ERRCODE = '23514';
        END IF;
    ELSIF prior.generation IS NOT NULL OR NEW.generation IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION 'Player selection must begin at generation one' USING ERRCODE = '23514';
    END IF;

    SELECT kind, evidence INTO batch_kind, batch_evidence
    FROM public.player_stats_batches WHERE id = NEW.batch_id;
    IF NEW.revision_id IS NULL THEN
        IF batch_kind IS DISTINCT FROM 'RETRACT' OR before_id IS NULL OR current_user <> 'nfl_owner'
           OR (batch_evidence->>'player_id', batch_evidence->>'game_id',
               batch_evidence->>'revision_id', batch_evidence->>'generation')
              IS DISTINCT FROM (OLD.player_id::text, OLD.game_id::text, before_id::text, OLD.generation::text) THEN
            RAISE EXCEPTION 'Player retraction requires owner authorization and an active selection' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;

    PERFORM 1 FROM public.games WHERE id = NEW.game_id FOR UPDATE;
    SELECT * INTO target FROM public.player_game_stat_revisions
      WHERE id = NEW.revision_id AND player_id = NEW.player_id AND game_id = NEW.game_id;
    IF target.id IS NULL OR NOT public.player_stats_context_valid(target)
       OR num_nonnulls(
           target.passing_yards, target.attempts, target.completions, target.passing_tds,
           target.passing_interceptions, target.rushing_yards, target.carries, target.rushing_tds,
           target.receiving_yards, target.receptions, target.targets, target.receiving_tds
       ) <> 12 THEN
        RAISE EXCEPTION 'Player selection requires a complete same-key canonical revision' USING ERRCODE = '23514';
    END IF;

    IF batch_kind = 'IMPORT'
       AND target.batch_id = NEW.batch_id
       AND target.previous_revision_id IS NOT DISTINCT FROM before_id THEN
        RETURN NEW;
    END IF;
    IF batch_kind = 'ROLLBACK' AND before_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM public.player_game_stat_selection_events
        WHERE player_id = NEW.player_id AND game_id = NEW.game_id
          AND after_revision_id = NEW.revision_id AND generation < NEW.generation
    ) AND NOT EXISTS (
        SELECT 1 FROM public.player_game_stat_selection_events
        WHERE player_id = NEW.player_id AND game_id = NEW.game_id
          AND kind = 'RETRACT' AND before_revision_id = NEW.revision_id
    ) THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'Invalid player selection batch or predecessor' USING ERRCODE = '23514';
END $$;
CREATE FUNCTION public.player_stats_record_selection() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    before_id uuid;
BEGIN
    IF TG_TABLE_SCHEMA <> 'public' OR TG_TABLE_NAME <> 'player_game_stats_accepted' OR TG_WHEN <> 'AFTER' THEN
        RAISE EXCEPTION 'Player selection history is trigger managed' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'UPDATE' THEN
        before_id := OLD.revision_id;
    END IF;
    INSERT INTO public.player_game_stat_selection_events
      (player_id, game_id, generation, batch_id, kind, actor, before_revision_id, after_revision_id)
    VALUES (NEW.player_id, NEW.game_id, NEW.generation, NEW.batch_id,
            CASE WHEN NEW.revision_id IS NULL THEN 'RETRACT'
                 WHEN before_id IS NULL THEN 'INSERT' ELSE 'REPLACE' END,
            session_user, before_id, NEW.revision_id);
    RETURN NEW;
END $$;
""")
    for table in ("players", "player_identifiers", "player_stats_batches",
                  "player_game_stat_revisions", "player_game_stat_selection_events"):
        op.execute(f"""
CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE ON public.{table}
FOR EACH ROW EXECUTE FUNCTION public.player_stats_append_only()
""")
    op.execute("""
CREATE TRIGGER player_identifier_provenance BEFORE INSERT ON public.player_identifiers
FOR EACH ROW EXECUTE FUNCTION public.player_stats_check_identifier();
CREATE TRIGGER player_revision_context BEFORE INSERT ON public.player_game_stat_revisions
FOR EACH ROW EXECUTE FUNCTION public.player_stats_check_revision();
CREATE TRIGGER player_selection_lock BEFORE INSERT OR UPDATE OR DELETE ON public.player_game_stats_accepted
FOR EACH STATEMENT EXECUTE FUNCTION public.player_stats_lock_selection();
CREATE TRIGGER player_selection_guard BEFORE INSERT OR UPDATE OR DELETE ON public.player_game_stats_accepted
FOR EACH ROW EXECUTE FUNCTION public.player_stats_check_selection();
CREATE TRIGGER player_selection_audit AFTER INSERT OR UPDATE ON public.player_game_stats_accepted
FOR EACH ROW EXECUTE FUNCTION public.player_stats_record_selection();
REVOKE ALL ON public.players, public.player_identifiers, public.player_stats_batches,
    public.player_game_stat_revisions, public.player_game_stats_accepted,
    public.player_game_stat_selection_events FROM PUBLIC, nfl_api, nfl_ingest;
REVOKE ALL ON FUNCTION public.player_stats_append_only(),
    public.player_stats_check_artifact(uuid, text), public.player_stats_check_identifier(),
    public.player_stats_context_valid(public.player_game_stat_revisions),
    public.player_stats_check_revision(), public.player_stats_lock_selection(),
    public.player_stats_check_selection(), public.player_stats_record_selection()
    FROM PUBLIC, nfl_api, nfl_ingest;
""")


def downgrade():
    raise RuntimeError("Player history removal requires a separately approved migration.")
