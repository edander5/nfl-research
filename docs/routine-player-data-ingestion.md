# Routine NFL player ingestion

Use a terminal in the repository with the backend dependencies installed in
`.venv`. Both commands review 2024, 2025 and 2026 by default.

```bash
./scripts/update-nfl-player-data.sh
./scripts/update-nfl-player-data.sh --production
./scripts/update-nfl.sh
./scripts/update-nfl.sh --production
```

The unified command runs the existing schedule and team workflow first, with
its separate confirmations. A decline, failure or indeterminate commit stops
the sequence. The player stage shows new, corrected, deferred and quarantined
counts and gives the path to a private review. It requests one default-no
confirmation when eligible changes remain. A review with no eligible writes
exits successfully without a prompt. A declined write exits with code 4.

## Scope and replay

```bash
./scripts/update-nfl-player-data.sh --season 2026 --dry-run
./scripts/update-nfl-player-data.sh --production --dry-run
./scripts/update-nfl-player-data.sh --dry-run \
  --manifest /private/capture/manifest.json --manifest-sha256 "$manifest_sha256"
```

Include `--season` with a single-season manifest. Use the same command without
`--dry-run` to review and confirm writes from a pinned capture. The manifest
must include the finished-game list next to the captured schedule and weekly
statistics. Use a new capture if an older archive lacks the list. Keep prior
archives and verified journals in place because they document accepted data
and provide publisher metadata for corrections.

| Environment | Default private state directory | Persistent override |
| --- | --- | --- |
| Development | `~/.local/state/nfl-research-private/player-updater` | `NFL_PLAYER_ROUTINE_STATE_DIR` |
| Production | `~/.local/state/nfl-research-private/player-updater-prod` | `NFL_PLAYER_ROUTINE_PROD_STATE_DIR` |

Use `--state-dir` for an explicit path on a direct invocation. If the previous
configuration used a custom directory, read its `state_dir` from the archived
policy or prior invocation and set the matching environment variable for both
launchers. Keep the directory private and owned by the operator. Do this before
running the new workflow so it sees pending journals and accepted source
history. Keep old policy files, review digests, and approvals as historical
records.

## Completion evidence and corrections

The archived nflverse list uses one `game_id` per row. The workflow selects
provider games with a FINAL status and a reported home score before releasing
raw play-by-play and adding their IDs. The sample retrieved December 15, 2026
contained 285 IDs each for 2024 and 2025 and 208 for 2026, without duplicates.
Its SHA-256 was `b5fdd21eed1a43fd083399b95e8d494e6bf5afad5368b9807e54c122e40de5e0`.
Archive the list for private research under the owner-approved scope. The
separate schedule and player releases retain their existing source and rights
receipts. [Published list](https://github.com/nflverse/nflverse-pbp-internal/blob/main/released_games.csv) ·
[Publisher workflow](https://raw.githubusercontent.com/nflverse/nflverse-pbp-internal/main/auto/release_raw.R) ·
[Weekly player release](https://github.com/nflverse/nflverse-data/releases/tag/stats_player) ·
[Private source-use review](player-identity-admission-policy.md)

A candidate must pass weekly metric validation and canonical game checks.
Completion comes from canonical FINAL or an exact list match backed by two
scores in the captured schedule. The schedule must agree with the canonical
season, stage, week and home/away teams. Reviews retain the relevant list and
schedule lines and the source digests. Missing or conflicting evidence defers
the game. Failure to fetch, parse, or verify the list blocks the capture.
Only validated rows for eligible games corroborate new identities. Completion
evidence leaves canonical schedule status and chronology as recorded.

Corrections require a changed weekly source with a strictly newer publisher
timestamp and a verified receipt for the current revision. The preview
quarantines unverified corrections. Disappearing rows preserve existing
selections and retractions are honored. All changing transactions retain the
original shared lock, baseline checks, audit events and post-commit checks.

## Recovery

Pause routine writes if a phase has a pending receipt without a verified or
rolled-back receipt. Run recovery in the original environment and state
directory. Use the same Compose target and the same restricted logins.

```bash
./scripts/update-nfl-player-data.sh --recover RUN_ID
./scripts/update-nfl-player-data.sh --production --recover RUN_ID
```

Recovery compares the recorded target, pre-transaction and expected
post-transaction snapshot digests, and statistics batch events. It marks the
phase committed or rolled back after read-only verification. Both archived
policy-era receipts and current receipts are supported. A mismatch or changed
database endpoint requires manual audit before retrying. After recovery, a new
run reviews the remaining work.

## Development rollout

Keep the existing private state and resolve pending journals first. After a
verified private backup, use the development owner migration path to apply
`0006_player_routine_review`. For missing development writers, run the
credential-only setup on the local development checkout. It provisions missing
restricted roles with the existing narrow grants and stores the credentials
in a private file. The setup command prompts before using the bootstrap role. If setup is
interrupted, inspect role presence and the private `credentials.pending.json`
before retrying so any committed login retains its generated credential.

```bash
./scripts/update-nfl-player-data.sh --provision-dev-writers
./scripts/update-nfl-player-data.sh --check-writers
./scripts/update-nfl-player-data.sh --dry-run
```

For routine runs the default credentials file is
`~/.config/nfl-research/player-update/development/credentials.json`. Production
uses the corresponding `production/credentials.json`. Keep its existing
contents private. The routine uses the restricted writer URLs and independent
API reader configuration. The development environment keys are
`NFL_IDENTITY_DEV_WRITER_URL`, `NFL_PLAYER_STATS_DEV_WRITER_URL` and
`NFL_PLAYER_ROUTINE_API_PASSWORD`. Production uses
`NFL_IDENTITY_PROD_WRITER_URL`, `NFL_PLAYER_STATS_PROD_WRITER_URL` and
`NFL_PLAYER_ROUTINE_PROD_API_PASSWORD`.

## Laptop production updates

Resolve pending journals before migration. Identify the existing private state
directory, including any custom path, and retain it and the production
credentials file. Pause writers and use the reviewed [backed-up deployment
procedure](laptop-deployment.md). It applies the new migration under the owner
role. The migration preserves historical identity evidence and grants.

These commands inspect the production laptop from its existing WSL checkout.
The first prints the revision and role metadata using a read-only API
transaction. Run it before deployment to inspect the revision and password
deadlines, and again after deployment to confirm `0006_player_routine_review`.

```bash
prod=(docker compose --project-name nfl-research-prod --env-file .env.production \
  -f compose.yaml -f compose.production.yaml)
"${prod[@]}" exec -T api python - <<'PYCODE'
from app.core.config import Settings
from app.db.session import make_engine

engine = make_engine(Settings())
try:
    with engine.begin() as connection:
        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
        print(connection.exec_driver_sql(
            "SELECT current_database(), current_user, version_num FROM public.alembic_version"
        ).one())
        print(connection.exec_driver_sql("""
            SELECT rolname, rolcanlogin, rolvaliduntil FROM pg_catalog.pg_roles
            WHERE rolname IN ('nfl_identity_prod_writer', 'nfl_player_stats_prod_writer')
            ORDER BY rolname
        """).all())
finally:
    engine.dispose()
PYCODE
```

### Remove a former policy deadline

If the read-only role query identified a former policy deadline, use the same
`prod` Compose array defined above and run this once. It selects only the two
known production roles that have a finite deadline. It preserves passwords
and grants. Rerun the role query to confirm the updated deadline.

```bash
"${prod[@]}" exec -T db sh -ceu '
  test "$POSTGRES_DB" = nfl_research_dev
  exec psql -X -w -v ON_ERROR_STOP=1 --single-transaction -U "$POSTGRES_USER" -d "$POSTGRES_DB"
' <<'SQL'
SELECT format('ALTER ROLE %I VALID UNTIL %L', rolname, 'infinity')
FROM pg_catalog.pg_roles
WHERE rolname IN ('nfl_identity_prod_writer', 'nfl_player_stats_prod_writer')
  AND isfinite(rolvaliduntil)
\gexec
SQL
```

### Deploy the reviewed release

Run from the existing clean WSL `main` checkout after the reviewed release is
available on `origin/main`. Pause NFL writers for the entire deployment.
If the previous policy named a custom `state_dir`, export that exact absolute
path as `NFL_PLAYER_ROUTINE_PROD_STATE_DIR` before this block. Otherwise the block
uses the existing default path. The guard stops before deployment if a phase
still needs recovery.

```bash
(
  set -e
  export NFL_PLAYER_ROUTINE_PROD_STATE_DIR="${NFL_PLAYER_ROUTINE_PROD_STATE_DIR:-$HOME/.local/state/nfl-research-private/player-updater-prod}"
  test -d "$NFL_PLAYER_ROUTINE_PROD_STATE_DIR"
  for pending in "$NFL_PLAYER_ROUTINE_PROD_STATE_DIR"/run-*/*/pending.json; do
    [[ -f "$pending" ]] || continue
    phase=${pending%/*}
    if [[ ! -f "$phase/verified.json" && ! -f "$phase/rolled-back.json" ]]; then
      printf 'Recover this phase before deploy: %s\n' "$phase" >&2
      exit 1
    fi
  done
  ./scripts/deploy.sh
  ./scripts/update-nfl-player-data.sh --production --check-writers
  ./scripts/update-nfl-player-data.sh --production --dry-run
)
```

After the dry-run review is approved, run `./scripts/update-nfl.sh --production`
with the same state-directory setting. Review and confirm each stage separately.

## Live development rollout — 2026-12-15

The owner authorized backup, migration, and credential-only provisioning.
The backup at
`~/.local/state/nfl-research-private/backups/player-routine-rollout-20261216T005145Z-1CuXLi/database.dump`
passed its SHA-256 and full archive-read checks. The API reports ready on
`0006_player_routine_review`. Row counts and content fingerprints matched
before migration and after provisioning for all 17 data tables, including 842
games, 777 accepted team selections, 2,546 player mappings and 49,892 accepted
player selections. Both dedicated development writers and the independent
API reader passed the read-only writer check.

With the former policy variables unset, dry run `run-hpv_p12k` used the existing
private state directory. It found 945 new statistics candidates, 49,892
unchanged selections, 215 deferred rows, and 1,772 quarantined rows. There
were zero eligible corrections and nine identity proposals. The review
SHA-256 is `1c8541bc46b73eca899b90526572844f8925b486d2ef2b84f34ae6b72aec634a`.
The rollout stopped at the preview before any player import.

## Pre-rollout verification — 2026-12-15

A read-only check of the development deployment found revision `0005_team_punts`,
842 canonical games, 2,546 player mappings, 49,892 accepted player selections,
and neither dedicated development writer. A three-season preview with current
official sources and a fresh temporary state directory found 945 new rows,
49,892 unchanged, 215 deferred and 1,772 quarantined, with nine identity
proposals. That preview used a fresh archive, so the operator's normal
state directory is needed to verify freshness against previous captures.
The development database was at `0005_team_punts` during that preview. The focused suite
passed 127 tests against disposable PostgreSQL 17, including both restricted
role sets, upgrade with existing data, and recovery before and after commit.
The production laptop remains pending live verification.

## Historical development readiness review — 2026-12-12

**Preflight decision at the time — hold live apply.** The read-only backfill preview against development
revision 0004 used a fresh private state directory without a policy or prior
capture history. This estimates maximum coverage. It cannot establish
freshness relative to other operator archives or authorize historical weeks.

| Season | Source rows | Distinct source GSIS | Eligible players | New rows | Unchanged | Deferred | Quarantined |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2024 | 18,983 | 2,001 | 1,858 | 17,977 | 216 | 88 | 702 |
| 2025 | 19,422 | 2,024 | 1,904 | 18,680 | 0 | 65 | 677 |
| 2026 through week 14 | 13,455 | 1,893 | 1,779 | 13,019 | 0 | 67 | 369 |

All 49,892 eligible rows contain all twelve metrics and have UNKNOWN
game status. Across years there are 12 canonical players and 2,534 proposed
identities. No duplicates, corrections or missing prior selections surfaced.
Each year's distinct nonempty GSIS keys had at least one source display
name. The writer stores UUIDs only. Name publication requires separate
field approval, conflict review and provenance.

Each deferred row represents a separate identity lacking corroboration
across distinct games. Quarantine reasons overlap. Counts in season order
are inconsistent player name (628/616/325), display name (30/22/17),
position (22/17/13), position group (4/5/5), and incomplete, unidentified
rows with missing or invalid GSIS (22/22/14). Preserve these holds.

The FINAL-only rule admits zero of these observations for incremental
publication. Obtain independent finality evidence for ongoing games.
For backfill first approve explicit season/stage week limits, archive and
rights scope, restore evidence and restricted writers. Repeat the pinned
preview in the operator state directory before any separate apply decision.
The pilot already exists. Preserve its 216 selections.

Retrieved [schedule](https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv)
and [weekly releases](https://github.com/nflverse/nflverse-data/releases/tag/stats_player)
on December 12 under the [private-use review](player-identity-admission-policy.md).
Publisher updates were November 28 for 2024/2025 and December 12 for
2026 and schedule. Week 14 coverage may be partial. Manifest SHA-256
`c2dec227edadfec06b3362b082af17d27a2e98a8daf3a0ccba9512dc375c3443`.

Eight focused routine tests passed with disposable PostgreSQL 17,
including unchanged replay, newer corrections and interrupted phase recovery.
This verifies synthetic writes only. No development writes occurred.

### Historical backfill preflight — 2026-12-12

Stopped before writer provisioning and apply. The private capture passed
all four manifest checks. The authoritative private evidence inventory
is `player-backfills/2026-12-12/by-week/confirmed-games.json` under the
operator state root. Use this exact inventory, not intermediate redirect
results. It matches all 49,892 candidate observations to 764 distinct
games using explicit FINAL labels on NFL schedule cards by season, round,
away and home team. Sources include [2024 postseason](https://www.nfl.com/schedules/2024/by-week/wild-card-weekend),
[2025 postseason](https://www.nfl.com/schedules/2025/by-week/super-bowl-sunday)
and [2026 Week 14](https://www.nfl.com/schedules/2026/by-week/week-14).
Only Minnesota at New England is in the Week 14 capture. No schedule
status was changed.

The password-free role inventory and development dump passed checksum
checks. An isolated PostgreSQL 17 restore matched revision 0004, schedule,
team selection, player revision and event counts, and both API projection
fingerprints under nfl_api. Before apply recheck the baseline and finish
archive linkage, permission and audit chain verification. Both restricted
development writer roles were absent. Separate provisioning is required.
No application occurred during this initial preflight. The subsequent approved run is recorded below.

## Development backfill verification — 2026-12-14

The owner subsequently authorized temporary restricted writers. On December 12
run `run-pszpa34s` verified 2,534 admissions and 49,676 new selections. Both
phases have commit-intent and verification receipts. The interrupted run
`run-6i_083w0` was a subsequent dry run. Do not recover or reapply the
completed import.

On December 14 PostgreSQL completed automatic recovery after an unclean
shutdown. Database, API and frontend became healthy without rebuilding.
The live v2 snapshot matched the interrupted preview snapshot and the
verified statistics digest at revision `0004_player_identity_sources`.
All 12 pilot mappings and 216 accepted observations were preserved.

| Season | REG | POST | Total |
| --- | ---: | ---: | ---: |
| 2024 | 17,386 | 807 | 18,193 |
| 2025 | 17,826 | 854 | 18,680 |
| 2026 | 13,019 | 0 | 13,019 |

The 2,546 players span 764 games and 49,892 unique player-game pairs.
Each has a generation-one selection matching its audit event. Schedule
(842 games), accepted team statistics (749), team revisions (3,440) and
team events (1,720) matched pre-import counts and content fingerprints.
Neither temporary writer role nor the temporary publication function
remained. The API role had no effective insert, update, delete or truncate
privileges on public tables or views.

The write window expired. Verification used the routine review function
directly with the pinned December 12 manifest, prior capture history,
fresh read-only snapshots before and after review, and archived boundaries
(REG 18 and POST 22 for 2024 and 2025, REG 14 for 2026). The private
report under `player-backfills/2026-12-12/verification-5d1z_imq` has digest
`706a594ccf53a8ca96333a83c9ae884b4fad9bff6fc8ef344a5a4e57c1e7fdb9`.
All 49,892 selections were unchanged. Zero identity proposals, new rows,
corrections or missing prior selections. All 220 deferred and 1,748
quarantined records matched their original dispositions exactly.

Live HTTP checks found the same player by GSIS and UUID. All twelve metrics,
team, opponent, season, stage and status matched reviewed data across
50 game logs. The 2026 postseason was empty as expected. Headless Chrome
checked 12 metrics against the 12 recorded 2026 regular-season games for
that player, the L5 chart and log, a manual line with a push and the empty
postseason state. Seven focused updater tests and eight Player Research
tests passed, including synthetic missing-value coverage. Migration-backed
fixtures were excluded. No database write or migration was run for recovery.

Only Minnesota at New England is included for Week 14. No display names
are populated. Name publication, newer games and routine finality evidence
remain separate work. The historical boundaries grant no ongoing exception.
