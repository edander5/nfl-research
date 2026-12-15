# Routine player-data ingestion

**Development backfill verified December 14, 2026.** See [completion and replay](#development-backfill-verification--2026-12-14) before using the historical rollout instructions.

The manual updater defaults to the private development deployment.
`--production` selects the private laptop deployment. Both deployments retain
the source database name `nfl_research_dev`. Dry runs use read-only access. The apply path requires
an explicitly configured standing policy and existing restricted credentials.
Future writes require their own active authorization.

## Laptop production updates

From the repository root in Ubuntu WSL, run the unified updater:

```bash
./scripts/update-nfl.sh --production
```

Use `./scripts/update-nfl.sh` for development. The updater checks and reviews
schedule and scores first, then team statistics, then player statistics. An
unchanged stage continues automatically. Each stage with importable changes
has a separate default-no approval. A decline, failure or interrupted
verification stops before the next stage. Earlier verified imports remain
accepted. Exit codes from the underlying updater are preserved, with exit 4
for a declined import.

The player stage captures the official releases once. It prepares the review,
displays candidate and hold counts, and reports the private review path. After
approval it verifies the same manifest and source checksums, replays the
review and retains the original baseline, restricted-writer and audit checks.
The configured policy covers 2024–2026. Only its explicit historical bounds
allow games with `UNKNOWN` finality. Other games must be canonically `FINAL`.

### One-time setup

- Use the existing production checkout, private `.env.production`, healthy
  `db` and `api`, and the existing player API projections. The repo's
  `.venv` needs `backend/requirements.txt`; create it with
  `python3 -m venv .venv` and install with
  `.venv/bin/python -m pip install -r backend/requirements.txt` if needed.
- Build the scheduler image after updating the checkout. Leave the recurring
  scheduler paused while running the unified update. If recurrence is active,
  coordinate its pause using the commands below.
- Save the approved production policy as `policy.json` and the independently
  approved SHA-256 as a single line in `policy.sha256`. Put both in
  `~/.config/nfl-research/player-update/production/` with mode `600`.
  Use the [policy schema below](#apply-configuration) with
  `target.compose_project` set to `nfl-research-prod`, the private database
  IP as `target.host`, and the absolute private production `state_dir`.
  The updater reads the state directory from that verified policy. An expired
  policy or changed endpoint requires a refreshed, independently pinned
  approval.
- Provide the three player credentials through the existing private
  operator mechanism, or place them in the optional private
  `credentials.json` in the same directory. Its only allowed keys are
  `NFL_PLAYER_ROUTINE_PROD_API_PASSWORD`, `NFL_IDENTITY_PROD_WRITER_URL` and
  `NFL_PLAYER_STATS_PROD_WRITER_URL`. Environment values take precedence.
  The API password is the production `nfl_api` password. The writer URLs must
  use `nfl_identity_prod_writer` and `nfl_player_stats_prod_writer` with active
  short-lived logins. Use the existing separately approved
  [identity writer grants](player-identity-minimal-admission.md#minimum-development-writer-provisioning)
  and [statistics writer grants and publishing procedure](player-statistics-import.md#future-development-rollout).
  Keep the file owner-only (mode `600`) and rotate credentials under the
  existing lifecycle. The unified updater checks authorization and does not
  create or renew writer logins.

```bash
install -d -m 700 ~/.config/nfl-research/player-update/production
prod=(docker compose --project-name nfl-research-prod --env-file .env.production -f compose.yaml -f compose.production.yaml)
(unset POSTGRES_DB POSTGRES_USER POSTGRES_PASSWORD API_DB_PASSWORD INGEST_DB_PASSWORD
 "${prod[@]}" --profile scheduler build scheduler)
# Only if the recurring scheduler is running:
"${prod[@]}" --profile scheduler stop scheduler
docker inspect --format '{{(index .NetworkSettings.Networks "nfl-research-prod_database").IPAddress}}' "$("${prod[@]}" ps -q db)"
```

For development, use the parallel `development/` configuration directory and
the existing development target, policy and credential names below. Both modes
also accept the existing policy path and pin environment variables as a pair
instead of the default files.

The stand-alone launchers remain available for troubleshooting.
`./scripts/update-nfl-data.sh --production --status` reads schedule and team
status. For an unresolved player commit, use the stand-alone
`--production --recover RUN_ID` procedure with its original policy and state
directory before running the unified updater again. The unified command does
not retry or recover automatically.

## Dry-run usage

`./scripts/update-nfl-player-data.sh --backfill --dry-run` reviews the
2024–2026 captures together. Each of `--season 2024`, `--season 2025`
and `--season 2026` with `--dry-run` applies the routine FINAL-only
rule. Add the same policy configuration used for apply to preview its
exact historical boundary.

To replay a reviewed local manifest, pass `--manifest PATH` and
`--manifest-sha256 SHA256`. Place the pinned weekly files
(`stats_player_week_<season>.csv`) and official release `games.csv`
beside the manifest. The command checks the exact files for the requested
scope without downloading them. Keep the manifest and source files
immutable. The default private report directory is
`~/.local/state/nfl-research-private/player-updater`, which may be
overridden with `--state-dir` pointing to a private directory.

The command reads the current v2 baseline through the existing Compose API
service in a repeatable-read, read-only `nfl_api` transaction. It checks
the database, revision and private endpoint, and confirms the baseline
again before finalizing the report. Review artifacts include a private
JSON plan, a text summary, capture metadata and a v2 export. UUID proposals
are deterministic review identifiers. They are never persisted as canonical
player IDs by Phase 1. Captures with a conflicting or older publisher
revision are reported as blocked. Source-file pins are printed for each
run, and per-row provenance and every quarantine reason are retained.

## Apply configuration

Set `NFL_PLAYER_ROUTINE_POLICY` and `NFL_PLAYER_ROUTINE_POLICY_SHA256`, or
supply `--policy` and `--policy-sha256`. Save the owner-approved JSON in a
private operator-owned file. Use the same private `--state-dir` for every
apply and recovery. The policy includes:

- `version: 1`, `approved: true`, `scope: "routine_private_player_ingestion"`,
  `approver`, `reference`, and UTC `valid_from` and `expires_at` in
  `YYYY-MM-DDTHH:MM:SSZ`.
- `target` containing `compose_project: "nfl-research-dev"`,
  `database: "nfl_research_dev"`, the exact private `host`, numeric
  `port: 5432`, `revision: "0004_player_identity_sources"`, and
  `reader: "nfl_api"`. Supply the absolute canonical `state_dir`.
- `seasons: [2024, 2025, 2026]` and `source_urls` mapping
  `games.csv` to the official schedules release and
  `stats_player_week_<season>.csv` to the exact official weekly release
  URL for each season. Record `rights_basis`, `archive_scope` and
  `backup_reference` to the verified restore rehearsal. Set
  `retain_full_weekly_rows`, `accepts_weekly_only_identity_risk` and
  `accepts_restricted_writer_boundary` only from the corresponding decisions.
- `historical_weeks` mapping keys such as `"2024/REG"` to the last
  approved historical week in that stage. Backfill may accept `UNKNOWN`
  in those explicit bounds. Other observations require `FINAL`.

Use `NFL_IDENTITY_DEV_WRITER_URL`, `NFL_PLAYER_STATS_DEV_WRITER_URL` and
`NFL_PLAYER_ROUTINE_API_PASSWORD` from the private credential mechanism.
The updater opens only the needed phase's restricted writer and closes
its connections when the phase completes. Provision, enable and tear
down temporary credentials under the existing operator procedure. This
command neither issues credentials nor alters grants.

If an identity commit was verified and statistics never started, rerun
apply against the original pinned capture to reuse the admitted UUIDs.
If a phase has a pending journal without a verification receipt, all apply
runs stop. `--recover RUN_ID` compares the exact baseline and intended
result under the shared lock through the independent API reader. Statistics
recovery also reads batch and audit evidence using its restricted writer in
a read-only transaction. Recovery only writes a local verification or
rollback receipt. A mismatch requires a manual audit. After reconciliation,
start a new apply. A correction without a verified predecessor capture
and newer publisher evidence stays in quarantine. This includes legacy
selections whose source chronology is unavailable.

## Reuse the existing pipeline

| Component | Reuse |
| --- | --- |
| Weekly validator and player candidate matcher | Validate full captures and all twelve metrics. Resolve exact GSIS, canonical game, stage, week and historical team. Retain original row locators and hashes. |
| Weekly-only identity planner and writer | Reuse exact key, collision and corroboration checks and UUID-only inserts. Keep names and positions as private review evidence. Leave display names NULL and use the existing GSIS search. |
| Player-statistics importer | Reuse baseline comparison, batch and revision writes, generation-checked selection function, append-only triggers, and independent read-only post-commit verification. |
| Team-statistics updater | Reuse the official release acquisition pattern, bounded downloads, immutable capture, run state, locking and stale/superseded asset checks. Keep schedule and team-statistics writes outside the player command. |
| Player schema and clients | Keep the six tables, current projections, FastAPI search and game-log endpoints, and Player Research UI. Verify existing views and permissions during rollout. |

## Standing authority

Approve one versioned policy for the official nflverse weekly player release
assets for 2024–2026 and the official schedule-release route. Record exact
allowed routes, private uses, full-row and file retention, attribution,
residual upstream uncertainties, finality rules, review and expiry date,
and the operator and target. The current private-use decision covers the
first 2024 cohort. The expanded seasons and scope need an explicit source
decision before the first routine write. Preserve source receipts and the
weekly release's research provenance.

Use the policy in a distinct routine path. Record its digest, current
source, manifest, selected-set, plan and baseline digests and target in
each private receipt. For weekly identity provenance, bind the existing
approval digest field to the per-run authorization receipt derived from
the policy. Keep the guarded one-time path and exact 12-player pins.
The routine path replaces the per-run source, identity and statistics
approval forms and operator token entry with a policy check. Retain dry-run
and explicit operator write invocation. Scope changes, public distribution,
monetization, destructive migrations, ambiguous identity corrections,
retractions and restores of retracted records remain separately authorized.

Verify the exact healthy private Compose target, database, endpoint,
division of roles, and schema revision for every write. Use the existing
private transport and distinct restricted identity and statistics writers.
Keep credentials out of arguments and archives. Approve provisioning and
teardown once as part of rollout. Use scoped short-lived login access
through the local operator procedure and verify effective grants before
activation. The updater receives only the phase credential. It runs with
neither owner credentials nor a combined writer. Keep API access read-only
and no published database port.

## One command and two transactions

Run from the repository root.

```bash
./scripts/update-nfl-player-data.sh --backfill --dry-run
./scripts/update-nfl-player-data.sh --backfill --apply
./scripts/update-nfl-player-data.sh --season 2026 --apply
./scripts/update-nfl-player-data.sh --season 2026 --manifest /private/capture/manifest.json --manifest-sha256 "$MANIFEST_SHA256" --dry-run
./scripts/update-nfl-player-data.sh --recover RUN_ID
```

Backfill is fixed to 2024–2026 under this policy. Ordinary runs require an
explicit season, and writes require `--apply`. With no local manifest,
fetch the official weekly season file. With a manifest, read its exact pinned
local artifacts and evidence. Record acquisition time, exact bytes, hashes,
license and attribution, along with publisher asset metadata where available.
A local capture's hash alone cannot establish official origin or freshness.

1. Capture and validate the full source. Stop on untrusted or mismatched
   receipts, malformed file structure, conflicting schedule evidence, or
   unresolved commit state. Report row-level skips and quarantine with full
   private provenance. A row-specific problem can exclude a key or observation
   without preventing eligible observations in the same capture from applying.
   Never omit a finding or fail open on a source-wide error.
2. Export the restricted v2 baseline. For an exact GSIS key with one
   unambiguous mapping, reuse its UUID. For a new key, require the existing
   weekly-only corroboration rule, including at least two distinct complete
   canonical games, consistent required identity evidence, and no conflicting
   mappings. Check the existing mapping and its reverse under shared advisory
   lock `(202426, 1)` before assigning a UUID. A first-game rookie without
   enough evidence waits. Never use names to join or to resolve ambiguity.
   The schema permits an external key across different UUIDs for representing
   conflicts, so the cooperating writers must enforce these checks.
3. Commit the identity phase atomically, close its writer session, and verify
   independently as `nfl_api`. Then export again, prepare the statistics
   plan, and publish it atomically through the existing statistics writer.
   Recheck exact inputs, policy and both live baselines under the shared
   lock before writing. On stale baseline, stop the write and rebuild from
   the same pinned source after a fresh export. A confirmed identity commit
   remains useful if statistics later stop. The next run reuses those UUIDs.
4. Store a durable pending receipt before each commit attempt. An uncertain
   commit stops automatic retry until recovery reconciles the database and
   receipts. Verify statistics through the separate read-only API snapshot
   and selection audit checks, close writer access, and report new, corrected,
   unchanged, deferred and quarantined counts. Keep a verified database and
   private archive checkpoint before the first write. Coordinate a stable
   backup window for rollout and keep subsequent backups and restore rehearsals
   under the existing recovery procedure.

## Corrections and finality

A new, complete player-game observation uses the canonical game and game-side
team. A game for the same player before a trade can keep its original team.
A changed numerical record with reliable newer publisher evidence appends a
revision linked to its predecessor and advances the accepted pointer with a
`REPLACE` event. A changed historical team for the *same* game is a conflict
for review. A missing prior row leaves the accepted revision in place.
Equal metrics and team create no revision or pointer change, even when a
file or row hash has changed. Detect superseded captures and hold changed
rows without reliable freshness evidence. An explicit zero is a statistic.
A missing metric, row or identity does not establish DNP or a zero game.

For backfill, the standing policy can permit complete historical recorded
observations in a fixed, explicitly approved 2024–2026 historical scope whose
schedule finality is `UNKNOWN`. Preserve and show that status and keep
regular season and postseason separate. For ongoing updates and the live
edge of 2026, validate and archive captures as they arrive, but defer
publication of a game until the existing schedule evidence marks it
`FINAL`. Scores, kickoff, file arrival and weekly records supply no
independent finality. Corrections do not promote a game's status.
nflverse documents nightly stats updates after game days and recommends a
midweek recheck for corrections. Use that as a polling cue, not a guarantee.
[Publisher update schedule](https://nflreadr.nflverse.com/articles/nflverse_data_schedule.html).

## First live rollout (historical procedure)

1. Confirm the final owner policy, approved historical week boundaries,
   exact source and archive scope, and a stable backup and restore window.
   Inventory canonical games, independently verified finality, and source
   and archive retention evidence for the full 2024–2026 scope.
2. Verify the live projections, publication function and restricted writer
   grants. Stage the policy and credentials privately. Run a read-only
   policy-scoped preview and confirm the intended coverage and dispositions.
3. Use the existing scoped one-time workflow for the reviewed 12-player
   pilot if limiting the first write to that allowlist. Verify Player
   Research search and game logs before enabling broader routine apply.
   Backfill in a controlled window and use manual incremental updates and
   correction rechecks before scheduling.

## Development readiness review — 2026-12-12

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
