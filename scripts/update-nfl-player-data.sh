#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../backend"
exec ../.venv/bin/python -m ingestion.player_stats.routine "$@"
