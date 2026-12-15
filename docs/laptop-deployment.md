# Private laptop deployment

Run the Docker and Git commands in Ubuntu WSL2 using Docker Desktop’s Ubuntu integration. Keep the checkout, private environment file, and backup work directory on the Ubuntu filesystem. All-Trackr uses its own Compose project and Caddy container. Its `docs/docker.md` uses Windows loopback `8787` and Tailscale HTTPS `8443`. NFL uses project `nfl-research-prod`, Windows loopback `127.0.0.1:8788`, and Tailscale HTTPS `8444`. Confirm these listener choices against the actual laptop before cutover. [Docker Desktop WSL integration](https://docs.docker.com/desktop/features/wsl/)

The NFL production override requires Docker Compose 2.24.4 or newer. Use an up-to-date Docker Desktop and confirm `docker version` and `docker compose version` from WSL. Check that Docker Desktop starts at Windows sign-in and that the laptop remains awake while serving. The production services use `unless-stopped`. [Compose merge rules](https://docs.docker.com/reference/compose-file/merge/) · [Docker port publishing](https://docs.docker.com/engine/network/port-publishing/)

Run each command block in order. Stop for a failed command or comparison before continuing to the next block.

## 1. Capture and rehearse on the desktop

From the desktop NFL checkout, identify the actual source project, PostgreSQL major version, database and bootstrap role, Alembic revision, and mounted volumes. Adjust the `docker compose` prefix below if the desktop uses different Compose options. The accepted-data move assumes the source is PostgreSQL 17 and retains its database and bootstrap role names. Repository records show revision `0005_team_punts`. Use the actual source revision and its matching code for the first start. [Recorded migration](team-punts.md#development-execution)

Run this capture once for rehearsal, then repeat it into a new bundle for cutover. For the final capture, stop the desktop NFL API, frontend, and scheduler if running. Finish or stop any one-shot refresh, ingestion, admin, or host-side player job. Keep PostgreSQL running and keep writers paused through the final capture and cutover. Temporarily pausing those jobs also gives the archive and database checks a common cutoff.

```bash
umask 077
mkdir -p "$HOME/nfl-research-transfer"
bundle=$(mktemp -d "$HOME/nfl-research-transfer/capture.XXXXXXXX")
source_db=$(docker compose ps -q db)
docker inspect --format '{{range .Mounts}}{{println .Name .Destination}}{{end}}' "$source_db"
docker compose exec -T db sh -ceu '
  exec psql -X -w -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
    -c "SELECT current_database(), current_user, version_num FROM public.alembic_version" \
    -c "SHOW server_version"
'
docker compose exec -T db sh -ceu '
  exec pg_dump -w -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom
' > "$bundle/database.dump"
docker compose exec -T db sh -ceu '
  exec pg_dumpall -w -U "$POSTGRES_USER" --roles-only --no-role-passwords
' > "$bundle/roles.sql"
test -s "$bundle/database.dump"
docker compose exec -T db pg_restore --list < "$bundle/database.dump" > "$bundle/database.toc"
docker compose exec -T db pg_restore --exit-on-error --file=/dev/null < "$bundle/database.dump"
```

Resolve the snapshot and refresh-state volume names from the **source** Compose config and confirm them with `docker volume inspect`. The names below are the desktop defaults. Archive their contents with numeric owners so the app’s permissions carry across. Include any separately retained player input archives, review evidence, and local `data/raw` inputs needed for future reviewed workflows. Keep these transfers and the bundle private. [NFL archive and restore procedure](player-database-rollout-readiness.md)

```bash
source_snapshots=nfl-research-dev_schedule_snapshots
source_refresh=nfl-research-dev_schedule_refresh
docker volume inspect "$source_snapshots" "$source_refresh" >/dev/null
docker run --rm --network none --mount "type=volume,src=$source_snapshots,dst=/tree,readonly,volume-nocopy" \
  postgres:17-bookworm tar --numeric-owner -C /tree -cpf - . > "$bundle/snapshots.tar"
docker run --rm --network none --mount "type=volume,src=$source_refresh,dst=/tree,readonly,volume-nocopy" \
  postgres:17-bookworm tar --numeric-owner -C /tree -cpf - . > "$bundle/refresh-state.tar"
```

Save this read-only fingerprint query as `fingerprint.sql` in the bundle. It records counts and fingerprints across all public tables, including the accepted schedule, team, player, and history tables. Use the same query and UTC timezone on both hosts.

```sql
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL TIME ZONE 'UTC';
SELECT version_num FROM public.alembic_version;
SELECT format(
  $$SELECT %L, count(*), md5(coalesce(string_agg(h, '' ORDER BY h COLLATE "C"), ''))
    FROM (SELECT md5(to_jsonb(t)::text) AS h FROM public.%I t) AS rows$$,
  tablename, tablename
)
FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename COLLATE "C"
\gexec
COMMIT;
```

```bash
docker compose exec -T db sh -ceu '
  exec psql -X -w -Atq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"
' < "$bundle/fingerprint.sql" > "$bundle/desktop.txt"
(cd "$bundle" && sha256sum database.dump database.toc roles.sql snapshots.tar refresh-state.tar \
  fingerprint.sql desktop.txt > SHA256SUMS)
```

Transfer the bundle over a private tailnet connection or encrypted removable storage. On the receiving side, run `(cd "$bundle" && sha256sum -c SHA256SUMS)`. Rehearse the role setup and `pg_restore --create --exit-on-error` below in a separate disposable PostgreSQL 17 container with `--network none` and its own storage. Initialize it with `POSTGRES_DB=postgres` and the same bootstrap role name, using a disposable password. Compare the restored fingerprints before authorizing final cutover. [PostgreSQL role export](https://www.postgresql.org/docs/17/app-pg-dumpall.html) · [PostgreSQL archive restoration](https://www.postgresql.org/docs/17/app-pgrestore.html)

## 2. Restore onto the laptop

From the laptop NFL checkout, create `.env.production` with mode `600`, using `.env.example` as a field reference. Set `POSTGRES_DB` and `POSTGRES_USER` to the source values. Use new, distinct local passwords for the bootstrap account, `nfl_api`, and `nfl_ingest`. Use the same production options in every command. `prod` and `admin` below are Bash arrays for the current WSL session.

```bash
export COMPOSE_PROFILES=
prod=(docker compose --project-name nfl-research-prod --env-file .env.production -f compose.yaml -f compose.production.yaml)
admin=("${prod[@]}" -f compose.admin.yaml --profile ingestion)
"${prod[@]}" config --quiet
"${admin[@]}" config --quiet
```

For a first restore, verify that the production project and its volume are unused. The expected state is an empty `ps` result and a `no such volume` result from the inspect command. If an existing production database or volume is present, stop and review it before creating or restoring anything.

```bash
"${prod[@]}" ps --all
docker volume inspect nfl-research-prod-postgres
```

Provision the dedicated external volume and start only PostgreSQL with `postgres` as the initial database. This gives `pg_restore --create` a maintenance database and room to restore the original application database with its original database settings and ACLs. [Compose external volume lifecycle](https://docs.docker.com/reference/compose-file/volumes/) · [PostgreSQL restore options](https://www.postgresql.org/docs/17/app-pgrestore.html)

```bash
docker volume create nfl-research-prod-postgres
POSTGRES_DB=postgres "${prod[@]}" up -d --wait db
```

Make a private working copy of `roles.sql`. Review the exported role attributes and memberships, removing the single `CREATE ROLE` statement for the bootstrap role already created by the image. Keep its applicable `ALTER ROLE` attributes. Stop for unexpected roles, privileged runtime memberships, or role settings you cannot account for. Keep `nfl_owner` as `NOLOGIN` and the runtime roles unprivileged. Run the following only with the reviewed copy, named `roles.reviewed.sql` here. Restore only a trusted dump from your own desktop.

```bash
"${prod[@]}" exec -T db sh -ceu '
  exec psql -X -w -v ON_ERROR_STOP=1 --single-transaction -U "$POSTGRES_USER" -d postgres
' < "$bundle/roles.reviewed.sql"
"${prod[@]}" exec db sh -ceu 'exec psql -X -U "$POSTGRES_USER" -d postgres'
```

At the `psql` prompt, use `\password nfl_api` and `\password nfl_ingest` to enter the corresponding values from `.env.production`. Exit with `\q`. Restore the database using `--create` and `--exit-on-error` to retain owners, database settings, and grants. If restore fails, leave the failed volume for diagnosis and rehearse again on a fresh volume before retrying. [PostgreSQL psql password command](https://www.postgresql.org/docs/17/app-psql.html) · [PostgreSQL pg_restore](https://www.postgresql.org/docs/17/app-pgrestore.html)

```bash
"${prod[@]}" exec -T db sh -ceu '
  exec pg_restore -w --create --exit-on-error -U "$POSTGRES_USER" -d postgres
' < "$bundle/database.dump"
"${prod[@]}" up -d --wait db
"${prod[@]}" exec -T db sh -ceu '
  exec psql -X -w -Atq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"
' < "$bundle/fingerprint.sql" > "$bundle/laptop.txt"
diff -u "$bundle/desktop.txt" "$bundle/laptop.txt"
```

Restore the two filesystem archives into new empty volumes before starting the API. The first API start and future explicit ingestion runs use the same volume names. Verify both tar contents against the extracted files. Keep archived review tokens and pending proposals private. Generate new review evidence for future applies.

```bash
restore_archive() {
  local volume_key=$1 archive=$2 volume
  volume="nfl-research-prod_$volume_key"
  if docker volume inspect "$volume" >/dev/null 2>&1; then
    printf 'Restore requires a fresh volume: %s\n' "$volume" >&2
    return 1
  fi
  docker volume create --label com.docker.compose.project=nfl-research-prod \
    --label "com.docker.compose.volume=$volume_key" "$volume" &&
    docker run --rm -i --network none --mount "type=volume,src=$volume,dst=/tree,volume-nocopy" \
      postgres:17-bookworm tar --numeric-owner -C /tree -xpf - < "$archive" &&
    docker run --rm -i --network none --mount "type=volume,src=$volume,dst=/tree,readonly,volume-nocopy" \
      postgres:17-bookworm tar --numeric-owner -C /tree -df - < "$archive"
}
restore_archive schedule_snapshots "$bundle/snapshots.tar" &&
  restore_archive schedule_refresh "$bundle/refresh-state.tar"
```

With fingerprints matching and the archives restored, build and start the matching checkout. Confirm readiness and populated seasons through Caddy. Open a known game URL directly and refresh it. Compare its team stats and an existing player game log with the desktop. Run `"${prod[@]}" ps` to verify that Caddy is the only NFL service with a published port.

```bash
"${prod[@]}" up -d --build --wait db api frontend
curl --fail --silent --show-error http://127.0.0.1:8788/api/ready
curl --fail --silent --show-error http://127.0.0.1:8788/api/seasons
```

Verify the runtime role over TCP with the configured API password when prompted. The privilege query should return `true` for `schedule_read` and `false` for each of the other fields.

```bash
"${prod[@]}" exec db sh -ceu '
  exec psql -X -h 127.0.0.1 -U nfl_api -d "$POSTGRES_DB" -c "SELECT
    has_table_privilege(current_user, '\''public.games'\'', '\''SELECT'\'') AS schedule_read,
    has_table_privilege(current_user, '\''public.games'\'', '\''INSERT, UPDATE, DELETE, TRUNCATE'\'') AS schedule_write,
    has_column_privilege(current_user, '\''public.team_game_stat_revisions'\'', '\''raw_source_record'\'', '\''SELECT'\'') AS private_team_rows,
    has_table_privilege(current_user, '\''public.player_game_stat_selection_events'\'', '\''SELECT'\'') AS private_player_history"
'
```

## 3. Enable private access and cut over

From Administrator PowerShell, confirm both apps answer on Windows loopback, inspect the current Serve listeners, and add the NFL listener. Use the existing tailnet’s access policy to limit TCP `8444` to the intended users or devices. Keep Funnel disabled for NFL. [Tailscale Serve CLI](https://tailscale.com/docs/reference/tailscale-cli/serve)

```powershell
curl.exe --fail http://127.0.0.1:8787/api/health
curl.exe --fail http://127.0.0.1:8788/api/ready
tailscale serve status
tailscale serve --bg --https=8444 http://127.0.0.1:8788
tailscale serve status
```

Use the URL printed by Serve on an authorized phone over cellular with Tailscale connected. Test both apps together, then verify NFL access fails with Tailscale disconnected. Confirm both apps return after restarting Docker Desktop. The laptop becomes the only NFL writer after cutover. Keep the desktop data and final backup intact until recovery on the laptop has been rehearsed. Any laptop writes after cutover must be accounted for before reverting to the desktop. To remove only NFL access, use `tailscale serve --https=8444 off`.

## Updates and recovery

For routine data refreshes on a running deployment, execute
`./scripts/update-nfl.sh --production` after completing the
[one-time private policy setup](routine-player-data-ingestion.md#laptop-production-updates).

From the existing production checkout on clean `main`, pause NFL writers and invoke `./scripts/deploy.sh` after reviewing the release. Keep the WSL account and Docker context consistent. The deploy lock coordinates copies of the deploy script. It also checks for running Compose maintenance containers. Coordinate host-side writers separately and keep them paused for the whole run. The script pulls `origin/main` with fast-forward only, builds, verifies a pre-migration dump, stops the NFL app services, runs the Alembic upgrade under the owner path and shared writer lock, and checks readiness and schedule data through Caddy. Backups are stored under `~/nfl-research-prod-backups`. A dump that passes archive-read and checksum checks still needs a restore rehearsal.

If an update fails before stopping the app, review the reported stage and fix the issue before retrying. If it fails during or after cutover, check `"${prod[@]}" ps` and `"${prod[@]}" logs --tail=100 api frontend db`. Confirm the live Alembic revision before restarting. A compatible application revision can use the current database. A database recovery uses a separately approved restore into a fresh volume, with the current volume and failed release’s backup retained. Recheck the main API data and the Tailscale URL after recovery.

Copy verified backups and corresponding archives to separate physical storage. Use the project’s daily/weekly retention policy for routine backups, with seven daily and four weekly copies and a monthly isolated restore rehearsal. The deploy script creates pre-deployment database backups. Routine backup scheduling and off-device copies are operator-managed. [Backup policy](decisions.md)
