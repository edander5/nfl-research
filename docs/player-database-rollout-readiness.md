# Player database development rollout readiness

**CONDITIONALLY READY for development.** The additive `0002_team_stats` →
`0003_player_stats` upgrade and the two SELECT-only projections can be rehearsed
with synthetic data. The target's live revision, role grants, archive backup,
and restored copy must pass preflight after the owner approves the rollout.
Player tables stay empty at rollout.

## Review findings

- Revision `0003_player_stats` depends on `0002_team_stats` and the existing
  owner/runtime roles. It creates six tables, four explicit indexes, and player
  functions and triggers. Its only write to an existing table advances the
  Alembic revision. Canonical games, team identities, and artifact receipts
  are referenced through restrictive FKs. The upgrade rehearsal verifies the
  old schedule and team tables row for row, including the previous team
  revision, current corrected pointer, and selection events.
- The two owner-managed views grant SELECT only to `nfl_api`. They expose
  namespaced identity keys and current player pointers, including a generation
  for retracted keys. Raw source rows, archive paths, batch evidence and
  historical revisions are absent. Both runtime roles lack base player table
  access. Existing schedule and team permissions stay in place.
- Inserts and replacements enforce canonical player/game context, completeness
  of the 12 metrics, and the next generation. Retraction requires `nfl_owner`,
  a reason, and the exact prior key, revision and generation. The trigger
  records the actor and transition in append-only history. Rollback cannot
  select a withdrawn revision. Pointer changes serialize with the existing
  schedule writer lock. An owner-level account can administer the schema and
  must remain outside routine connections.
- The existing role provisioner inventories tables and functions. The views
  and their ACLs remain separately managed. Recheck them after any role
  transition or restore. Existing shared `source_artifacts` reads remain
  available to the API. Future player imports must put only API-readable
  metadata there. Private receipts and archive paths belong in restricted
  storage.

References: [migration](../backend/alembic/versions/0003_player_stats.py),
[projection SQL](../backend/offline/player_read_projections.sql),
[identity and baseline contract](player-candidate-preparation.md),
[role provisioning](team-stats-security-hardening.md).

## Isolated validation result

The focused player schema, projection, candidate, and team security/API suite
passed **82 tests** on PostgreSQL 17. The populated upgrade test retained all
nine legacy tables, including both generations of a synthetic team-stat
selection, and exported an empty player baseline using a real `nfl_api` login.
A separate test covered populated player mappings, current revisions, retraction,
and denied permissions using synthetic player data. The runbook SQL passed on
the disposable database. A custom-format dump restored to a second database
in the same disposable server, with matching legacy fingerprints and verified
ACLs. The development database was outside the validation scope.

## WSL runbook for the approved maintenance window

Run in Bash at the repository root with the existing private `.env` and Docker
Compose. Record which writers were running, pause the schedule/team scheduler
and manual refresh/ingestion, and keep them paused through verification. Use
the current development volume. The following commands are for later approval.

### 1. Preflight and backup

```bash
set -euo pipefail
umask 077
mkdir -p "$HOME/nfl-research-backups"
rollout_dir=$(mktemp -d "$HOME/nfl-research-backups/player-0003.XXXXXX")
admin=(docker compose -f compose.yaml -f compose.admin.yaml --profile ingestion)
dev_psql() {
  docker compose exec -T db sh -ceu '
    test "$POSTGRES_DB" = nfl_research_dev
    exec psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" "$@"
  ' sh "$@"
}
docker compose config --quiet
docker compose ps
docker compose --profile scheduler stop scheduler
# Finish any one-shot refresh/ingestion separately before proceeding.
docker compose up -d --wait db
previous_api=$(docker compose ps -aq api)
if [ -n "$previous_api" ]; then
  docker inspect --format '{{.Image}}' "$previous_api" > "$rollout_dir/previous-api-image.txt"
fi
docker compose --profile ingestion build api ingestion
"${admin[@]}" run --rm --no-deps ingestion python -m admin.roles
"${admin[@]}" run --rm --no-deps ingestion python -m admin.team_stats_api
"${admin[@]}" run -T --rm --no-deps ingestion \
  alembic upgrade 0002_team_stats:0003_player_stats --sql > "$rollout_dir/0003-review.sql"

test "$(dev_psql -Atc 'SELECT version_num FROM public.alembic_version')" = 0002_team_stats
dev_psql -c '
  SELECT current_database(), current_setting($$server_version$$);
  SELECT schemaname, tablename, tableowner FROM pg_tables WHERE schemaname = $$public$$ ORDER BY tablename;
  SELECT schemaname, viewname, viewowner FROM pg_views WHERE schemaname = $$public$$ ORDER BY viewname;
  SELECT rolname, rolcanlogin, rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls,
         pg_has_role(rolname, $$nfl_owner$$, $$MEMBER$$) AS owner_member
  FROM pg_roles WHERE rolname IN ($$nfl_owner$$, $$nfl_api$$, $$nfl_ingest$$);
  SELECT tgname, tgenabled FROM pg_trigger
  WHERE tgrelid = $$public.team_stats_accepted$$::regclass AND NOT tgisinternal
  ORDER BY tgname;
  SELECT pid, usename, state, wait_event_type FROM pg_stat_activity
  WHERE datname = current_database() AND pid <> pg_backend_pid();
'
```

Expect PostgreSQL 17, `nfl_research_dev`, revision `0002_team_stats`, existing
project tables owned by `nfl_owner`, and the team grant checker reporting the
existing safe SELECT grants and denied private access. Verify the team pointer
lock, guard and audit triggers are enabled (compare against migration 0002).
Stop on unexpected objects, owners, runtime memberships, or an active writer.
Review the rendered DDL. Keep the exact previous API image and its launch
configuration available before rebuilding. If it rejects revision 0003 on
`/api/ready`, use an API build with the 0003 compatibility check for recovery.

```bash
cat > "$rollout_dir/legacy-fingerprints.sql" <<'SQL'
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL TIME ZONE 'UTC';
SELECT format(
  $$SELECT %L, count(*), md5(coalesce(string_agg(h, '' ORDER BY h), ''))
    FROM (SELECT md5(to_jsonb(t)::text) AS h FROM public.%I t) AS fingerprints$$, name, name
)
FROM unnest(ARRAY['teams','team_aliases','source_artifacts','games',
  'team_stats_batches','team_stats_pairs','team_game_stat_revisions',
  'team_stats_accepted','team_stats_selection_events']) WITH ORDINALITY AS a(name, ord)
ORDER BY ord
\gexec
COMMIT;
SQL
dev_psql -qAt < "$rollout_dir/legacy-fingerprints.sql" > "$rollout_dir/before.txt"
docker compose exec -T db sh -ceu '
  test "$POSTGRES_DB" = nfl_research_dev
  exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc
' > "$rollout_dir/development.dump"
test -s "$rollout_dir/development.dump"
docker compose exec -T db pg_restore --list < "$rollout_dir/development.dump" > "$rollout_dir/backup.toc"
sha256sum "$rollout_dir/development.dump" > "$rollout_dir/development.dump.sha256"
```

Keep the backup private and retain the existing source snapshot and refresh
volumes using the established backup procedure. Keep the private role/bootstrap
configuration available for recovery. Restore the dump to a disposable
PostgreSQL 17 instance before proceeding. This drill creates no database in the
development cluster:

```bash
bootstrap_role=$(docker compose exec -T db printenv POSTGRES_USER)
restore_container="nfl-player-restore-$(basename "$rollout_dir")"
restore_password=$(cat /proc/sys/kernel/random/uuid)
docker run --rm -d --network none --name "$restore_container" \
  --tmpfs /var/lib/postgresql/data -e POSTGRES_USER="$bootstrap_role" \
  -e POSTGRES_PASSWORD="$restore_password" -e POSTGRES_DB=nfl_player_restore \
  postgres:17-bookworm -c timezone=UTC
unset restore_password
# Wait for "accepting connections" before continuing.
docker exec "$restore_container" pg_isready -h 127.0.0.1 -U "$bootstrap_role" -d nfl_player_restore
docker exec "$restore_container" psql -X -v ON_ERROR_STOP=1 \
  -U "$bootstrap_role" -d nfl_player_restore \
  -c 'CREATE ROLE nfl_owner NOLOGIN; CREATE ROLE nfl_api NOLOGIN; CREATE ROLE nfl_ingest NOLOGIN;'
docker exec -i "$restore_container" pg_restore --exit-on-error --single-transaction \
  -U "$bootstrap_role" -d nfl_player_restore < "$rollout_dir/development.dump"
docker exec -i "$restore_container" psql -X -v ON_ERROR_STOP=1 -qAt \
  -U "$bootstrap_role" -d nfl_player_restore \
  < "$rollout_dir/legacy-fingerprints.sql" > "$rollout_dir/restored.txt"
diff -u "$rollout_dir/before.txt" "$rollout_dir/restored.txt"
docker stop "$restore_container"
```

Stop for any failed restore, unexpected role referenced by the dump, or
fingerprint mismatch. A successful archive listing alone does not verify
recoverability. The disposable roles preserve object ownership and ACL targets
for the rehearsal without using live runtime passwords.

### 2. Apply the migration and then the separately approved projections

The Alembic command uses the existing owner path, checks the target revision
inside the same transaction, and bounds lock and statement waits. Use
`python -` on the one-shot ingestion service with the explicit admin override:

```bash
"${admin[@]}" run -T --rm --no-deps ingestion python - <<'PY'
from alembic import command
from alembic.config import Config
from app.core.config import Settings
from app.db.session import make_engine

settings = Settings()
if (settings.db_host, settings.db_name, settings.db_purpose) != ("db", "nfl_research_dev", "migration"):
    raise SystemExit("Unexpected migration configuration")
engine = make_engine(settings)
try:
    with engine.begin() as connection:
        connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
        connection.exec_driver_sql("SET LOCAL statement_timeout = '60s'")
        connection.exec_driver_sql("SELECT pg_advisory_xact_lock(202426, 1)")
        if connection.exec_driver_sql(
            "SELECT current_database(), current_user, current_schema()"
        ).one() != ("nfl_research_dev", "nfl_owner", "public"):
            raise SystemExit("Unexpected migration target or owner")
        if connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() != "0002_team_stats":
            raise SystemExit("Unexpected starting revision")
        cfg = Config("alembic.ini")
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, "0003_player_stats")
finally:
    engine.dispose()
PY
test "$(dev_psql -Atc 'SELECT version_num FROM public.alembic_version')" = 0003_player_stats

{
  printf '%s\n' "SET LOCAL ROLE nfl_owner;" "SET LOCAL lock_timeout = '5s';" \
    "SET LOCAL statement_timeout = '60s';"
  cat backend/offline/player_read_projections.sql
} | dev_psql --single-transaction --file=-
```

Keep application and ingestion services on base Compose credentials. The
projection step grants only SELECT on the two views, under the same owner.
Player table write grants and role reprovisioning are outside this rollout.

### 3. Verify and resume

```bash
dev_psql -qAt < "$rollout_dir/legacy-fingerprints.sql" > "$rollout_dir/after.txt"
diff -u "$rollout_dir/before.txt" "$rollout_dir/after.txt"
"${admin[@]}" run --rm --no-deps ingestion python -m admin.roles
"${admin[@]}" run --rm --no-deps ingestion python -m admin.team_stats_api
dev_psql <<'SQL'
BEGIN READ ONLY;
DO $verify$
DECLARE
    role_name text;
    object_name text;
    qualified text;
    present bigint;
BEGIN
    FOREACH role_name IN ARRAY ARRAY['nfl_api','nfl_ingest'] LOOP
        IF pg_has_role(role_name, 'nfl_owner', 'MEMBER')
            OR has_schema_privilege(role_name, 'public', 'CREATE') THEN
            RAISE EXCEPTION 'Unexpected runtime role privileges: %', role_name;
        END IF;
        FOREACH object_name IN ARRAY ARRAY['players','player_identifiers','player_stats_batches',
            'player_game_stat_revisions','player_game_stats_accepted','player_game_stat_selection_events',
            'player_identity_export_v1','player_accepted_export_v1'] LOOP
            qualified := 'public.' || object_name;
            IF has_any_column_privilege(role_name, qualified, 'INSERT,UPDATE,REFERENCES')
                OR has_table_privilege(role_name, qualified, 'DELETE,TRUNCATE,TRIGGER')
                OR has_any_column_privilege(role_name, qualified, 'SELECT') IS DISTINCT FROM
                    (role_name = 'nfl_api' AND object_name IN ('player_identity_export_v1','player_accepted_export_v1')) THEN
                RAISE EXCEPTION 'Unexpected player ACL: % on %', role_name, qualified;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_class WHERE oid = to_regclass(qualified)
                           AND relowner = 'nfl_owner'::regrole) THEN
                RAISE EXCEPTION 'Unexpected player object owner: %', qualified;
            END IF;
            EXECUTE format('SELECT count(*) FROM %s', qualified) INTO present;
            IF present <> 0 THEN
                RAISE EXCEPTION 'Unexpected rows during empty foundation rollout: %', qualified;
            END IF;
        END LOOP;
        IF EXISTS (
            SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
            WHERE n.nspname = 'public' AND p.proname LIKE 'player_stats_%'
              AND (has_function_privilege(role_name, p.oid, 'EXECUTE') OR p.proowner <> 'nfl_owner'::regrole)
        ) THEN
            RAISE EXCEPTION 'Unexpected player routine access or ownership: %', role_name;
        END IF;
    END LOOP;
END
$verify$;
COMMIT;
SQL
docker compose up -d --wait api
curl --fail --silent --show-error http://127.0.0.1:8000/api/health
curl --fail --silent --show-error http://127.0.0.1:8000/api/ready
curl --fail --silent --show-error http://127.0.0.1:8000/api/seasons
docker compose exec -T api python -m offline.player_identities \
  --season 2024 --season 2025 --season 2026 --output - > "$rollout_dir/identity-export.json"
docker compose exec -T api python -c '
import json, sys
x = json.load(sys.stdin)
assert x["version"] == 2 and x["seasons"] == [2024, 2025, 2026]
assert x["origin"]["transaction_read_only"] and x["origin"]["role"] == "nfl_api"
assert x["games"] and x["player_mappings"] == x["accepted_player_baseline"] == []
print(x["snapshot_sha256"])
' < "$rollout_dir/identity-export.json"
sha256sum "$rollout_dir/identity-export.json"
```

Compare the season response with the existing scope. Resume only services
previously running after the owner accepts the results. Existing team and
schedule features can run with the empty player foundation.

### Recovery

- If Alembic fails, stop and inspect the revision from a fresh session. Expect
  `0002_team_stats` and no player objects after a transaction rollback.
  Recheck legacy fingerprints. If client status was indeterminate, establish
  the committed state before retrying.
- If the schema is committed and projection or export checks fail, keep
  `0003_player_stats` and the compatible API. Leave the player layer inactive.
  If the grants committed and require containment, run the following only
  with explicit owner approval. Diagnose before regranting.

  ```bash
  dev_psql --single-transaction --file=- <<'SQL'
  SET LOCAL ROLE nfl_owner;
  REVOKE SELECT ON public.player_identity_export_v1, public.player_accepted_export_v1 FROM nfl_api;
  SQL
  ```

- If legacy fingerprints differ or existing features fail, keep writers paused
  and retain the backup, fingerprints and logs. Compare against the verified
  restored copy and get approval for a forward fix or controlled restore.
  Revision 0003 disables destructive downgrade. Preserve the original volume
  and any new writes for diagnosis. Live restoration requires separate approval.

## Gates before actual player data

Approve the development migration and projection grants as separate rollout
steps. Review source rights and attribution for registry/statistics use, archive
handling, and identity admission and correction policy before seeding. Approve
a guarded prepare/review/apply design that revalidates the pinned baseline and
rights under the shared lock. Keep participation sources, eligibility, and a
player game-log API under separate review.
