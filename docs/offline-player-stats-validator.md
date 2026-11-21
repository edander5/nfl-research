# Offline NFL player statistics validator

Standalone stdlib tool: `backend/offline/player_stats.py`. It reads explicit local
CSV/JSON inputs and creates **new** JSON/Markdown reports. No network, database,
model migrations, imports into production, or accepted-data changes. It reuses
only the pure schedule validator's canonical team-code constants. No dependencies
were added. See [source feasibility](player-stats-feasibility.md).

## Command

From the project root in WSL, using existing research samples:

```bash
cd backend
../.venv/bin/python -m offline.player_stats \
  --stats /tmp/nfl-player-audit/stats_player_week_2024.csv \
  --schedule /tmp/nfl-player-audit/games.csv \
  --players /tmp/nfl-player-audit/players.csv \
  --snaps /tmp/nfl-player-audit/snap_counts_2024.csv \
  --manifest /tmp/player-validator-results/manifest.json \
  --season 2024 \
  --json-report /tmp/player-validator-results/new-2024.json \
  --markdown-report /tmp/player-validator-results/new-2024.md
```

`--stats`, `--snaps`, `--participation` and `--season` are repeatable. Season is
optional; otherwise infer scope from supplied statistics. No fixed 2024–2026 year
list is used (a 2031 synthetic test passes). Schedule rows outside selected years
are ignored; participation outside observed season/stage scopes is excluded.
Reports refuse existing destinations, input paths and identical output paths.
Choose new output names for repeat runs. Temporary research samples may disappear;
no automatic download or manifest generation is hidden in the tool.

Exit **0 valid**, **1 incomplete**, **2 blocked**. CLI syntax/output failures also
use 2. Valid means no detected integrity/coverage gaps in the supplied population;
it is neither production import approval nor proof of every NFL appearance.

## Required provenance manifest

Explicit JSON version 1, indexed by exact input basename. Each input needs its
own reviewed receipt; identical basenames with different contents cannot share a
receipt. For example (hash and bytes below are placeholders, not runnable evidence):

```json
{
  "version": 1,
  "files": {
    "stats_player_week_2024.csv": {
      "kind": "stats_player",
      "url": "https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_2024.csv",
      "sha256": "<reviewed SHA-256>",
      "bytes": 8470040,
      "usage_scope": "research_only",
      "attribution": "nflverse",
      "license_status": "documented",
      "license_url": "https://github.com/nflverse/nflverse-data/blob/main/LICENSE.md"
    }
  }
}
```

Add receipts for schedule, registry and each optional evidence/map file. Supported
`kind` values: `stats_player`, `schedule`, `players`, `snap_counts`, `participation`,
`team_map`. Expected hashes/sizes must come from reviewed archived receipts or the
prior audit; computing a new digest does not certify where a file originated.
URLs must be HTTPS under the official nflverse GitHub/raw namespace. Local hash
matching verifies bytes against declarations, **not** independent source authority;
reports retain `origin_status=DECLARED`. Licensing metadata is likewise declared,
not automatically legal clearance. Only research-only scope is supported.

`license_status=unresolved` with a nullable `license_url` is allowed **only as an
explicit incomplete research finding**. It does not grant production use. The
2024/2026 snap samples retain unresolved PFR-specific rights. Missing metadata,
wrong hashes/sizes/kinds, unsupported source URLs or unsupported manifest versions
block validation; there is no ignore-provenance switch. No blocked web access is
bypassed, and this command never retrieves or scrapes a provider.

## Inputs and matching

- Weekly stats CSV: `player_id`, `player_name`, `player_display_name`, `game_id`,
  `season`, `week`, `season_type`, `team`, `opponent_team`, plus all twelve fields
  in `METRICS` (passing yards/attempts/completions/TD/INT; rushing yards/carries/TD;
  receiving yards/receptions/targets/TD). Additional columns are retained only in
  memory for the audit, not written as bulk source data.
- Schedule CSV: `game_id`, `season`, `week`, `game_type`, `home_team`, `away_team`,
  `home_score`, `away_score`. Exact game ID plus season/week/stage and both teams
  must agree. POST round codes WC/DIV/CON/SB are normalized for schedule and snap
  files; stats season_type remains REG/POST. Score presence is only a coverage
  indicator, never FINAL or independently verified completion.
- Optional player registry: `gsis_id`, `pfr_id`. Exact GSIS joins; known statistics
  use observed modern GSIS format. Registry IDs remain opaque safe strings because
  the actual all-era registry also contains historical IDs such as `ABB498348`.
  Duplicate GSIS/PFR ambiguity is not resolved by names. Missing registry is an
  explicit incomplete format-only audit, not a verified identity join.
- Optional snap CSV: `game_id`, `season`, `week`, `game_type`, `team`, `opponent`,
  `pfr_player_id`, `offense_snaps`, `defense_snaps`, `st_snaps`. Registry is required
  to map PFR to GSIS. Zero snaps do not prove nonappearance. Unmapped identities
  are reported, not name-matched. All duplicate participation evidence is blocked.
- Optional normalized participation CSV: `game_id`, `season`, `week`,
  `season_type`, `team`, `gsis_id`, `status`, `source_evidence`. Supported statuses:
  OFFENSE_CONFIRMED, ST_ONLY_CONFIRMED, OTHER_UNIT_CONFIRMED, INACTIVE_REPORTED,
  DNP_REPORTED, UNKNOWN. A nonempty source-evidence reference and receipt are
  mandatory; a normalized file does not acquire additional rights by conversion.
  This is a local evidence contract, not a claim to parse arbitrary FTN/PBP files.
- Optional `--team-map`: version-1 JSON with `provider: "nflverse"` and `aliases`
  entries `{source_team_code, canonical_team_code}`. Both its bytes and attribution
  need a manifest receipt. Canonical codes reuse existing TEAM_CODES; no LAR/WSH
  or other alias is silently invented. Conflicting/duplicate aliases block.

The command never connects to PostgreSQL or fabricates UUIDs. It reports
`database_identity_verified=false`; matching the source schedule does not verify
an accepted canonical database snapshot. A future export adapter is separate work.

## Counts and eligibility interpretation

Counts intentionally overlap; they are not one partition of input CSV rows.

- `valid_identified_player_game_records`: unique resolved player/game match with
  all twelve metrics known and valid. `unique_identified_game_matches` also
  includes unique records with missing/invalid metrics. Every repeated player/game
  row is excluded, not first-row-wins; player/week is not a uniqueness constraint.
- `unidentified_records`: blank player IDs, quarantined separately. Unresolved
  registry matches have their own count/examples. `duplicate_or_ambiguous_records`
  counts affected statistics rows; schedule/registry/evidence problems also have
  issue counts.
- `missing_or_invalid_statistics`: matched identified input rows with unknown or
  invalid metric fields; profiles exclude earlier identity/context quarantine.
  Duplicate rows can appear in profiles, but never valid-record counts. Integral
  finite signed yards are preserved; counts must be nonnegative, within int32;
  fractional/nonfinite values and impossible completions/receptions block.
- `confirmed_participation_with_statistics`: distinct player/game keys with a
  matched stat row and positive evidence from snaps/explicit evidence or a positive
  recorded attempt/carry/target. A stat row may still lack some metrics; see its
  independent field coverage. Statistical actions prove generic APPEARANCE_CONFIRMED,
  not offensive-unit participation: fake punts can also record attempts/carries.
  Unit confirmation requires its own evidence. Recorded zero is not positive appearance evidence.
- `confirmed_participation_without_statistics`: proven appearance keys without a
  unique matched stat row. **No metric row or zero is constructed.** The report
  retains representative IDs/game/team references only for these gaps.
- `unknown_participation`: union of supplied stat/evidence keys without positive
  proof or explicit attributed nonappearance, including all-zero snap records.
  Missing players outside that union cannot be enumerated; the report never
  claims a complete roster-derived appearance population.
- `reported_nonappearances`: explicit sourced DNP/inactive reports, not independently
  verified game-day conclusions. Missing rows are never put in this category.
  Contradictory positive/negative participation or ST-only/offense evidence blocks.

Empty/unidentified/missing-value/coverage/unmapped evidence, unresolved rights and
missing optional files produce incomplete status. Missing required files, bad
structure, invalid values, inconsistent context and ambiguous keys block. Basic
field nulls (empty/NA/NAN/NULL) stay unknown. Genuine zero stays zero, including
with positive participation; absence cannot create zero or DNP. No
averages, prop hit rates, L5/L10 eligibility decisions or production candidates
are published by this tool.

## Actual research-sample run

[Persisted structured results](research/offline-player-validator-samples.json)
contain complete JSON reports. Human reports were generated at
`/tmp/player-validator-results/verified/{2024,2025,2026}.md`; JSON counterparts use
`.json`. The reviewed research manifest is
`/tmp/player-validator-results/manifest.json`. All source receipt hashes matched
[the prior audit](research/player-data-audit-2026-11-17.json).

| Count | 2024 | 2025 | 2026 |
|---|---:|---:|---:|
| Statistics input rows | 18,983 | 19,422 | 10,446 |
| Valid identified player-game records | 18,961 | 19,400 | 10,436 |
| Unidentified / quarantine | 22 | 22 | 10 |
| Duplicate/ambiguous statistics records | 0 | 0 | 0 |
| Unmatched schedule records | 0 | 0 | 0 |
| Missing/invalid requested statistics in matched rows | 0 | 0 | 0 |
| Confirmed participation with statistics | 18,949 | 5,628 | 10,419 |
| Confirmed participation without statistics | 7,625 | 0* | 3,568 |
| Unknown participation | 13 | 13,772 | 18 |
| Unresolved snap-player mapping rows | 42 | not supplied | 25 |
| Result / exit | incomplete / 1 | incomplete / 1 | incomplete / 1 |

*2025 has no supplied snap/participation file: zero established missing-stat
appearances is **not zero actual gaps**. Only recorded statistical actions establish
its positive participation counts. For 2024/2026, counts include all units; they
are not automatically eligible offensive prop samples. Unknown counts include a
mapped zero-snap-only key outside the statistics rows in each snap season, so
with-statistics + unknown need not equal valid statistics rows.

2024 and 2025 match 285 source schedule games (REG+POST); 2026 matches 150 REG
games, with 122 additional REG schedule games lacking reported scores. Those
122 are not presumed DNP or completed missing-stat games. No scored schedule
games lacked any statistics rows, but this does not prove every player's coverage.
Unidentified source rows and participation gaps remain quarantined/incomplete.
PFR snap rights remain unresolved; no external fetch, database access or imports
occurred during validation. Do not turn these incomplete reports into approval to
publish complete player research windows.

## Tests and proposed next task

Focused tests:

```bash
cd backend
RUN_DATABASE_TESTS=0 ../.venv/bin/pytest tests/test_offline_player_stats.py -q
```

Validation completed: **33 focused tests passed**; module compilation and diff checks passed.
No application/backend-wide or database test suite was run.

Tests cover valid/zero/signed/missing/invalid data, identity/registry/game ambiguity,
positive snaps without statistics, unknown/nonappearance conflicts, missing files,
provenance/licensing failures, incomplete scope, POST rounds, future season,
explicit aliases, player-week trades, report determinism and output protection.

Next task **for approval**: canonical read-only identity-export adapter plus guarded
player candidate preparation/dry-run. Bind candidates to archived evidence and an
approved accepted-schedule/player mapping baseline; preserve quarantine and missing
participation rather than import invented zeros. No apply workflow, database schema
or accepted-pointer publication should proceed until its own reviewed scope and
participation/rights gates are approved.


Subsequent approved work: [canonical identity export and prepare-only candidates](player-candidate-preparation.md)
now implements that next step. It does not import records; internal player identity
and accepted-baseline schema remain unavailable and require separate approval.
