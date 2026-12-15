#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
fail() { printf '%s\n' "$1" >&2; exit 3; }

compose=(docker compose)
env_file=.env
target=
cli_args=()
for arg in "$@"; do
  case "$arg" in
    --development|--production)
      [[ -z "$target" || "$target" == "$arg" ]] || fail 'Select one deployment.'
      target=$arg
      ;;
    *) cli_args+=("$arg") ;;
  esac
done
if [[ "$target" == --production ]]; then
  env_file=.env.production
  # Compose gives exported values precedence over --env-file.
  unset POSTGRES_DB POSTGRES_USER POSTGRES_PASSWORD API_DB_PASSWORD INGEST_DB_PASSWORD
  compose+=(--project-name nfl-research-prod --env-file "$env_file" -f compose.yaml -f compose.production.yaml)
elif [[ "$target" == --development ]]; then
  compose+=(--project-name nfl-research-dev --env-file "$env_file" -f compose.yaml)
fi
scheduler_compose=("${compose[@]}" --profile scheduler)

command -v docker >/dev/null || fail 'Docker is missing. Install/configure Docker Desktop WSL integration first.'
docker compose version >/dev/null 2>&1 || fail 'Docker Compose is unavailable.'
"${scheduler_compose[@]}" config --quiet 2>/dev/null || fail "Compose configuration is invalid. Check the existing private $env_file; do not print credentials."
docker info >/dev/null 2>&1 || fail 'Docker daemon is unavailable or its socket is inaccessible.'
for service in db api; do
  container=$("${compose[@]}" ps -q "$service" 2>/dev/null) || fail "Cannot inspect required service $service."
  [[ -n "$container" ]] || fail "Required service $service is not running. Start the existing db/api services first."
  health=$(docker inspect --format '{{.State.Health.Status}}' "$container" 2>/dev/null) || fail "Cannot inspect health for $service."
  [[ "$health" == healthy ]] || fail "Required service $service is not healthy. Inspect its health before updating."
done
if [[ "${cli_args[0]:-}" != --status ]]; then
  daemon=$("${scheduler_compose[@]}" ps --status running -q scheduler 2>/dev/null) || fail 'Cannot inspect scheduler coordination state.'
  [[ -z "$daemon" ]] || fail "Recurring scheduler is running. Coordinate its shutdown with ${scheduler_compose[*]} stop scheduler, then retry. No locks were removed."
  [[ -t 0 && -t 1 ]] || fail 'Interactive terminal required. Use --status for read-only noninteractive inspection.'
  exec "${scheduler_compose[@]}" run --rm --no-deps scheduler python -m ingestion.update_cli "${cli_args[@]}"
fi
exec "${scheduler_compose[@]}" run -T --rm --no-deps scheduler python -m ingestion.update_cli "${cli_args[@]}"
