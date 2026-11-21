# Player identity export and prepare-only candidates

This task adds two tools without player tables, migrations, accepted-data changes,
new dependencies, API routes or apply commands. Sources remain the already
reviewed nflverse artifacts described in [feasibility](player-stats-feasibility.md)
and the [offline validator](offline-player-stats-validator.md).

## 1. Read-only canonical export

`offline.player_identities` uses existing SQLAlchemy models and `make_engine`
runtime-role checks, but insists on **nfl_api**, never nfl_ingest/owner/admin. It
opens one PostgreSQL **REPEATABLE READ / READ ONLY** transaction, checks those
server settings and current/session role, and only selects canonical teams,
provider aliases and scoped games. A 15-second session-local statement timeout
bounds queries. No schema/ACL changes or attempted DML, even as a rollback test.

Export fields: UUID game/team IDs, provider/source game IDs, season/REG or POST/week,
home/away, UTC kickoff, stored UNKNOWN/FINAL status, source artifact/record hash,
and existing external IDs. Neither reported scores nor player names infer status
or identity. Sorted content has `snapshot_sha256`; it contains no volatile clock
field. Same relevant database state gives the same export. This is a point-in-time
identity baseline, not an assurance it will still be current at future apply time.

There are no player identity/stat tables in this repository/database. Export
explicitly says `player_identity_state=not_implemented`, empty player mappings,
and no accepted player baseline. If the expected player tables appear later, the
exporter stops for adapter review rather than pretend they are absent.

With API runtime environment already configured:

```bash
cd backend
../.venv/bin/python -m offline.player_identities \
  --season 2024 --season 2025 --season 2026 \
  --output /tmp/new-player-identities.json
```

Alternatively, from the root, use the **existing** API container/environment:

```bash
docker compose exec -T api python - \
  --season 2024 --season 2025 --season 2026 --output - \
  < backend/offline/player_identities.py > /tmp/new-player-identities.json
sha256sum /tmp/new-player-identities.json
```

This feeds the exporter source over stdin; it does not rebuild/deploy, copy files
inside containers, expose ports or override the container user. Use a fresh host
output path; shell redirection itself can overwrite a previous stdout export.
The ordinary file-output command refuses an existing destination. Credentials
stay in the existing runtime environment; error output omits driver details.

## 2. Prepare offline

Review/export hashes before use. Replace `REVIEWED_EXPORT_SHA256` below with the
reviewed file digest, not an unverified new value chosen to silence a mismatch.
Paths here refer to existing research samples; nothing is downloaded automatically.

```bash
cd backend
../.venv/bin/python -m offline.player_candidates \
  --stats /tmp/nfl-player-audit/stats_player_week_2024.csv \
  --schedule /tmp/nfl-player-audit/games.csv \
  --players /tmp/nfl-player-audit/players.csv \
  --snaps /tmp/nfl-player-audit/snap_counts_2024.csv \
  --manifest /tmp/player-validator-results/manifest.json \
  --identities /tmp/new-player-identities.json \
  --identity-sha256 REVIEWED_EXPORT_SHA256 \
  --season 2024 --output-dir /tmp/new-player-candidate-2024
```

`--stats`, `--season`, `--snaps`, `--participation` repeat as in the validator.
Registry is required. No database/network access occurs in prepare. It reruns the
existing validator (not a trusted uploaded success report), using exact provider
aliases from the pinned canonical export. Existing validator CLI output is unchanged;
new optional detail collection exposes complete row locators and findings to this
prepare workflow. This does not relax its provenance, licensing or identity checks.

Artifacts in a **new** output directory:

- `candidate.json`: recorded statistics, reconciliation, complete quarantined-row
  locators/reasons, validation/coverage, proposed changes, blockers, warnings and ID.
- `review.md`: concise unapproved/unimported review with counts and quarantine reasons.
- `validation.json`: original typed-by-convention validator report and separate
  participation counts; no fabricated metric rows for missing-stat appearances.
- `inputs/<sha256>.bin`: original stats, schedule, registry, participation, manifest,
  identity-export and optional prior-candidate bytes, deduplicated by content hash.

The manifest still requires explicit research-only provenance/license declarations.
Expected input hashes are checked; source receipts, raw row hashes and record line
numbers remain attached. Inputs are compared before/after validation and validator read receipts must match
the archived bytes; a changed or transiently replaced input aborts. The candidate ID hashes deterministic content and every input
archive digest, including identity and review manifests. No timestamps/random UUIDs
or output-directory paths are put into that ID. Snap rights can remain explicitly
unresolved only as research evidence and a readiness blocker, never import permission.

## Identity and readiness rules

1. Source GSIS must resolve uniquely in the supplied registry. Blank IDs, unknown
   players and registry collisions are retained in quarantine, not name-matched.
2. Exact `(nflverse, source_game_id)` selects one canonical game. Season/stage/week
   and the two provider-mapped team UUIDs must agree with that game. Missing accepted
   games or ambiguous game IDs are quarantined; no approximate week/name fallback.
3. GSIS becomes provisional key `nflverse:gsis:<source-id>`, **canonical_player_id=null**.
   No accepted/proposed random internal UUID is created. Historical team/opponent,
   position and game context are per record; trades never rewrite earlier membership.
4. A ready **recorded-statistics** row is a unique identified row with all twelve
   metrics valid and known and an exact canonical game/team match. Ready does not
   mean approved, imported, appearance-eligible or production-licensed. Partial
   metrics, duplicate stats and unresolved records stay quarantined with archived
   bytes. Whole-source parse/provenance rejections are separately retained as findings.
5. Positive participation without statistics remains evidence-only; no zeros are
   invented. Statistical actions prove appearance, not necessarily offensive-unit
   snaps (fake punts can carry/pass). Market appearance eligibility is unapproved.
6. Kickoff/status are preserved from the export; unknown kickoff is a warning.
   Completion-before-cutoff and historical pregame availability remain explicitly
   unverified. No new cutoff/statistical business rule is introduced.

Prepared candidates have exit **1 / prepared_with_blockers** because internal player
identity and accepted player baseline are unavailable. Integrity-blocked validator
results use **2 / blocked**; changed pins, unsupported exports/baselines or I/O failures
use 2 and may abort before artifact creation. There is no successful-import exit,
approval token for apply, automatic acceptance or administrative bypass.

## Baseline comparisons

Optional `--baseline PATH --baseline-sha256 REVIEWED_SHA256` compares a pinned prior
**prepare-only** candidate whose identity/content hashes validate. It is not an
accepted PostgreSQL player baseline. Without it, actions are
`provisional_insert_accepted_baseline_unknown`; they cannot establish actual newness.
With it, changes are explicitly `new_relative_to_prior_candidate`,
`unchanged_relative_to_prior_candidate`, or
`potential_correction_relative_to_prior_candidate`. Changed statistics include
before/after values; provenance-only revisions remain distinguishable. Missing prior
rows produce a warning/list, **never deletion proposals**. Canonical game-ID drift
for the same player/source game blocks comparison; other canonical snapshot changes
are disclosed. An actual accepted-player comparison needs a later schema/export
adapter and its own approval. Hash-pinning is an artifact-integrity declaration,
not proof of source authority or an assertion the prior candidate was approved.

## Validation performed

Focused tests (no database fixture, role provisioning or migrations):

```bash
cd backend
RUN_DATABASE_TESTS=0 ../.venv/bin/pytest \
  tests/test_player_candidates.py tests/test_offline_player_stats.py -q
```

**49 focused tests passed**, plus module compilation and diff checks.

Tests exercise exact/ambiguous/missing games, canonical context mismatch, reviewed
aliases, GSIS collisions, trades, unidentified/invalid rows, prior-candidate
corrections/unchanged/missing records, changed pins/source bytes, deterministic
artifacts, no-overwrite and read-only/role/isolation guards.

A live read-only integration export through the existing API container succeeded:
**32 teams, 32 aliases, 842 games** (2024/2025: 272 REG + 13 POST each; 2026: 272 REG).
No role/permission changes were needed. Export SHA-256:
`c56d1d224b5d6e8212c216729ac8aec2cab79afa7a1bb019ae2c159f2ec76baa`.
This is the audited export pin, not a perpetual constant for future exports.

| Sample | Ready recorded-stat rows | Quarantined | Provisional players |
|---|---:|---:|---:|
| 2024 | 18,961 | 22 | 2,001 |
| 2025 | 19,400 | 22 | 2,024 |
| 2026 | 10,436 | 10 | 1,806 |

Actual candidates are in `/tmp/player-candidates/review-<year>/` and the export in
`/tmp/player-candidates/identities.json`. [Persisted summary](research/player-candidate-preparation-results.json)
binds IDs/counts to that export. Quarantine is unidentified source rows in these
samples; no canonical game mismatch or duplicate statistics was found. Participation
and current-season completeness remain the validator's separate incomplete results;
2025 has no supplied snap file. No actual accepted-player inserts/corrections or
unchanged-record counts can be certified. A pinned 2024 prior-candidate comparison found 18,961 unchanged research-artifact
records; it did not establish accepted-data equality. Synthetic correction tests
exercise changed-value comparisons without modifying accepted records.

Next task **for approval**: review the minimal internal player identity and
recorded-stat revision/acceptance schema and API privilege boundaries. Do not
apply migrations or implement/import player records merely because prepare works.
Participation policy, source-rights restrictions and accepted-baseline handling
remain explicit gates for any later apply workflow.
