#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

stage='locate the repository'
previous_commit='unavailable'
new_commit='unavailable'
backup='none verified'
cutover_started=false
project=nfl-research-prod
database_volume=nfl-research-prod-postgres
address=127.0.0.1:8788
compose=(docker compose --project-name "$project" --env-file .env.production -f compose.yaml -f compose.production.yaml)
admin=("${compose[@]}" -f compose.admin.yaml --profile ingestion)

finish() {
  local status=$?
  if (( status == 0 )); then
    printf 'Deployment succeeded.\n'
  else
    printf 'Deployment failed while attempting to %s (exit %s).\n' "$stage" "$status" >&2
    if "$cutover_started"; then
      "${compose[@]}" stop frontend api || printf 'Could not stop both NFL application services. Check their state.\n' >&2
    fi
  fi
  printf 'Previous checkout commit: %s\nNew checkout commit: %s\nVerified backup: %s\n' \
    "$previous_commit" "$new_commit" "$backup"
}

fail() {
  printf '%s\n' "$1" >&2
  exit 1
}

database_from_config() {
  "${compose[@]}" config --format json | python3 -c '
import json
import sys

project, expected_volume, address = sys.argv[1:]
host, port = address.split(":")
config = json.load(sys.stdin)
services = config["services"]
db, api, frontend = (services[name] for name in ("db", "api", "frontend"))
data_dir = "/var/lib/postgresql/data"
mounts = [mount for mount in db.get("volumes", []) if mount["target"] == data_dir]
port_bindings = frontend.get("ports", [])
database = db["environment"]["POSTGRES_DB"]
api_environment = api["environment"]

if (
    config["name"] != project
    or set(services) != {"db", "api", "frontend"}
    or db.get("image") != "postgres:17-bookworm"
    or not database or not (database[0].isascii() and database[0].isalpha())
    or not all(ch.isascii() and (ch.isalnum() or ch == "_") for ch in database)
    or len(mounts) != 1 or mounts[0]["type"] != "volume" or mounts[0].get("read_only")
    or any(mount["target"].startswith(data_dir + "/") for mount in db.get("volumes", []))
    or config["volumes"][mounts[0]["source"]] != {"name": expected_volume, "external": True}
    or not config["networks"]["database"].get("internal")
    or set(db["networks"]) != {"database"}
    or any(service.get("network_mode") for service in (db, api, frontend))
    or db.get("ports") or api.get("ports") or len(port_bindings) != 1
    or (port_bindings[0].get("host_ip"), str(port_bindings[0].get("published")),
        port_bindings[0].get("target"), port_bindings[0].get("protocol")) != (host, port, 80, "tcp")
    or (api_environment.get("APP_DB_HOST"), api_environment.get("APP_DB_NAME"),
        api_environment.get("APP_DB_USER"), api_environment.get("APP_DB_PURPOSE"))
        != ("db", database, "nfl_api", "runtime")
):
    sys.exit("Unexpected production Compose project, database, volume, or port binding.")
print(database)
' "$project" "$database_volume" "$address"
}

check_database_container() {
  local container state mounts
  container=$("${compose[@]}" ps --all --quiet db)
  [[ -n $container && $container != *$'\n'* ]] || fail 'Expected one existing production database container. See the first deployment runbook.'

  state=$(docker inspect --format '{{.State.Health.Status}} {{index .Config.Labels "com.docker.compose.project"}} {{index .Config.Labels "com.docker.compose.service"}}' "$container")
  [[ $state == "healthy $project db" ]] || fail 'Expected a healthy NFL production database container.'
  mounts=$(docker inspect --format '{{json .Mounts}}' "$container")
  python3 -c '
import json
import sys

data_dir = "/var/lib/postgresql/data"
mounts = json.load(sys.stdin)
data = [mount for mount in mounts if mount["Destination"] == data_dir]
if (len(data) != 1 or data[0]["Type"] != "volume" or data[0]["Name"] != sys.argv[1]
        or not data[0]["RW"] or any(mount["Destination"].startswith(data_dir + "/") for mount in mounts)):
    sys.exit("The running database must use the dedicated NFL production volume.")
' "$database_volume" <<< "$mounts"
  printf '%s\n' "$container"
}

check_writers_paused() {
  local services service
  services=$(docker ps --filter "label=com.docker.compose.project=$project" \
    --format '{{.Label "com.docker.compose.service"}} {{.Label "com.docker.compose.oneoff"}}')
  while IFS= read -r service; do
    case "$service" in
      'db False'|'api False'|'frontend False'|'') ;;
      *) fail 'Pause running NFL maintenance, ingestion, refresh, or scheduler containers before deploying.' ;;
    esac
  done <<< "$services"
}

verify_http() {
  local page response
  local curl_options=(--noproxy '*' --fail --silent --show-error --max-time 15)
  page=$(curl "${curl_options[@]}" "http://$address/") || return
  [[ $page == *'<div id="root">'* ]] || { printf 'NFL frontend index was not served.\n' >&2; return 1; }
  response=$(curl "${curl_options[@]}" "http://$address/api/ready") || return
  python3 -c 'import json, sys; sys.exit(json.load(sys.stdin).get("status") != "ready")' <<< "$response" || return
  response=$(curl "${curl_options[@]}" "http://$address/api/seasons") || return
  python3 -c '
import json
import sys

seasons = json.load(sys.stdin).get("data")
if not isinstance(seasons, list) or not seasons:
    sys.exit("The NFL seasons endpoint returned no imported seasons.")
' <<< "$response"
}

main() {
  local repo backup_root backup_dir database db_container updated_database fetched_commit changes
  trap finish EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  (( $# == 0 )) || fail 'Usage: ./scripts/deploy.sh'
  cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
  repo=$(pwd -P)
  export COMPOSE_PROFILES=

  stage='acquire the deployment lock'
  backup_root=$(realpath -m -- "$HOME/nfl-research-prod-backups")
  case "$backup_root/" in
    "$repo/"*) fail 'The backup directory must be outside the repository.' ;;
  esac
  mkdir -m 700 -p -- "$backup_root"
  [[ -O $backup_root && $(stat -c '%a' -- "$backup_root") == 700 ]] || fail 'The backup directory must be owned by you with mode 700.'
  exec 9>>"$backup_root/.deploy.lock"
  flock -n 9 || fail 'Another NFL deployment holds the lock.'

  stage='verify the checkout and production configuration'
  previous_commit=$(git rev-parse HEAD)
  new_commit=$previous_commit
  [[ $(git branch --show-current) == main ]] || fail 'Deploy from main.'
  changes=$(git status --porcelain --untracked-files=all)
  [[ -z $changes ]] || fail 'The checkout must be clean, including untracked files.'
  [[ -f .env.production && -O .env.production && $(stat -c '%a' -- .env.production) == 600 ]] || fail 'Create a private .env.production owned by you with mode 600.'
  database=$(database_from_config)
  db_container=$(check_database_container)
  check_writers_paused

  stage='pull origin/main with fast-forward only'
  git pull --ff-only origin main
  new_commit=$(git rev-parse HEAD)
  fetched_commit=$(git rev-parse FETCH_HEAD)
  [[ $new_commit == "$fetched_commit" ]] || fail 'Local main must match the fetched GitHub revision.'

  stage='validate the updated production configuration and build the images'
  updated_database=$(database_from_config)
  [[ $database == "$updated_database" ]] || fail 'The production database name changed.'
  "${admin[@]}" config --quiet
  "${compose[@]}" build api frontend

  stage='create and verify the pre-deployment PostgreSQL backup'
  [[ $(check_database_container) == "$db_container" ]] || fail 'The production database container changed.'
  check_writers_paused
  backup_dir=$(mktemp -d "$backup_root/deploy-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")
  docker exec "$db_container" sh -ceu '
    test "$POSTGRES_DB" = "$1"
    test "$(psql -X -w -Atq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1" \
      -c "SELECT current_setting('\''server_version_num'\'')::int / 10000 = 17 AND count(*) = 1 FROM public.alembic_version")" = t
    exec pg_dump -w -U "$POSTGRES_USER" -d "$1" --format=custom
  ' sh "$database" > "$backup_dir/database.dump"
  test -s "$backup_dir/database.dump"
  docker exec -i "$db_container" pg_restore --list < "$backup_dir/database.dump" > "$backup_dir/database.toc"
  docker exec -i "$db_container" pg_restore --exit-on-error --file=/dev/null < "$backup_dir/database.dump"
  (cd -- "$backup_dir" && sha256sum database.dump > database.dump.sha256)
  backup="$backup_dir/database.dump"

  stage='stop the NFL frontend and API'
  check_writers_paused
  cutover_started=true
  "${compose[@]}" stop frontend api

  stage='apply and verify the reviewed Alembic migrations'
  "${admin[@]}" run --rm --no-deps --pull never -T ingestion python -m admin.deploy_schema "$database"

  stage='start and verify the updated NFL frontend and API'
  "${compose[@]}" up -d --no-build --pull never --no-deps --force-recreate --wait --wait-timeout 120 api frontend
  verify_http
}

main "$@"
