#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../backend"
if [[ ! -x ../.venv/bin/python ]]; then
  printf '%s\n' 'Set up the repository .venv with backend/requirements.txt before running the player update.' >&2
  exit 3
fi
exec ../.venv/bin/python -m ingestion.player_stats.routine "$@"
