#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../backend"
# The player routine validates --production before selecting the baseline and writer policy.
exec ../.venv/bin/python -m ingestion.player_stats.routine "$@"
