# Historical team punt attempts

The team game log and per-game team-stat responses expose nullable `punt_attempts` from the currently accepted pair. The definition is nflverse `pt_att`, summed from nflfastR stat IDs 29, 31 and 32. Stat ID 2 is reported in `pt_blocked` and excluded. Houston's 2024 Week 1 row against Indianapolis has `pt_att = 1` and `pt_blocked = 1`. [nflfastR calculation](https://github.com/nflverse/nflfastR/blob/master/R/calculate_stats.R) · [2024 CSV](https://github.com/nflverse/nflverse-data/releases/download/stats_team/stats_team_week_2024.csv).

## Source evidence

Retrieved December 14, 2026 in America/Phoenix (December 15 UTC). The local SHA-256 hashes matched the publisher's release listing. Each listed game ID had two team rows, and every inspected `pt_att` was a valid nonnegative integer. These are source snapshot counts before canonical admission. The 2026 file covers the regular season to date. [Weekly release assets and publisher digests](https://github.com/nflverse/nflverse-data/releases/expanded_assets/stats_team).

| Season / stage | Games | Known team rows | Zero | Unavailable |
| --- | ---: | ---: | ---: | ---: |
| 2024 REG | 272 | 544 | 12 | 0 |
| 2024 POST | 13 | 26 | 2 | 0 |
| 2025 REG | 272 | 544 | 14 | 0 |
| 2025 POST | 13 | 26 | 2 | 0 |
| 2026 REG | 207 | 414 | 9 | 0 |
| 2026 POST | 0 | 0 | 0 | 0 |

| Weekly CSV | Bytes | SHA-256 |
| --- | ---: | --- |
| [2024](https://github.com/nflverse/nflverse-data/releases/download/stats_team/stats_team_week_2024.csv) | 229751 | `922b9ebdbb99b61b8ea628a9401abfb3083a0e946db63f40ee0a39bab17e8185` |
| [2025](https://github.com/nflverse/nflverse-data/releases/download/stats_team/stats_team_week_2025.csv) | 229658 | `f27f6ae1d97cd606b34f25e653b3e1f590c61b8c4b3a7b4e120fe51e82467064` |
| [2026](https://github.com/nflverse/nflverse-data/releases/download/stats_team/stats_team_week_2026.csv) | 167860 | `50c8c2631d5b03b31558ef247db13ea9b1720899da375173e9e627cff9baadb1` |

Attribute the source data to nflverse, preserve the CC BY 4.0 license link and identify transformations. The app validates and projects the weekly count into canonically matched team records. Release downloads are mutable, and an accepted revision must use its original private archive. [nflverse-data license](https://github.com/nflverse/nflverse-data/blob/main/LICENSE.md) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## Validation, storage, and API

- New audit reports use version 2 in both the offline and refresh paths. They require `pt_att`, flag malformed, negative, and PostgreSQL integer overflow values, and report blanks and the existing `NA`/`NULL` markers as unavailable. The audit and review bind each validated value to its original CSV row. Version 1 reports replay using their original rules and require the archive backfill to validate and populate punts.
- Migration `0005_team_punts` adds `team_game_punt_revisions` with a composite foreign key to the exact team-stat revision. Known counts, including zero, insert in the same guarded transaction as a new pair and its selection. An identical replay keeps the original pair identity because the existing pair hash covers the original raw row. A punt-only source correction creates a normal revision. Logical rollback selects the previous pair and its count.
- `GET /api/teams/{team_id}/games` and `GET /api/games/{game_id}/team-stats` return one nullable count per team row. The API role receives SELECT on only `pair_id`, `team_id` and `punt_attempts` through the existing owner grant command. Aggregates and existing research continue to use their existing metrics.

## Owner-gated development review

Live migration, API grants, backfill and rollout require separate owner approval. See the [existing admin grant procedure](team-stats-api.md). Start with a private backup and preserve the matching snapshots volume. After the migration, preview from the ingestion service with the original archives mounted.

```bash
docker compose --profile ingestion run --rm ingestion \
  python -m ingestion.team_stats.ingest --backfill-punts
```

The private report includes proposed inserts, identical existing counts, unavailable rows and blockers by 2024–2026 season and stage. It includes every pair previously selected in the acceptance event chain, including revisions available to rollback. Each count is traced to its archived source line, row and pair hashes, and canonical game and teams. The report records a review token derived from the plan and baseline. A conflict, invalid value, failed provenance check, or stale token stops the apply. An exact repeat after success returns `unchanged`.

After reviewing the report and obtaining apply approval, pass its exact token using the guarded importer's stdin flow.

```bash
read -rs punts_review_token
printf '%s\n' "$punts_review_token" | docker compose --profile ingestion run -T --rm ingestion \
  python -m ingestion.team_stats.ingest --backfill-punts --apply --approval-stdin
unset punts_review_token
```

After the apply, rerun the preview to compare retained counts against the archives and confirm any reported gaps.

## Market Research

Game Preview offers **Team Punts** and **Total Game Punts** in Market Research.
The existing read-only research endpoint accepts `TEAM_PUNTS` and `TOTAL_GAME_PUNTS`.
Both reuse the selected team's same-season and same-stage history before the matchup's
kickoff, including the same bounded windows and head-to-head selection.

Team Punts uses the selected team's count. Total Game Punts requires both counts
from the same accepted pair. Zero is usable. An unavailable count leaves that
game in the chart and log as unavailable, without replacing it with an older game.
The manual line uses exact decimal comparisons. The selected-side hit rate uses
games with usable punt counts, including pushes in the denominator. Punt markets
offer no historical reference lines.

The API returns the two team counts and `punt_count` for the selected market.
Punt summaries report usable and unavailable counts separately from reported-score coverage.
Live research requires the owner-gated migration and API grants. Existing revisions
without stored counts will show gaps until they are backfilled.

## Development execution

On December 14, 2026 in America/Phoenix (December 15 UTC), the owner approved the
development migration, API grants, and backfill. A private PostgreSQL dump passed
catalog listing and archive-read checks before `nfl_research_dev` advanced from
`0004_player_identity_sources` to `0005_team_punts`. Grant inspection confirmed
column-only reads through `nfl_api` and denial of table-wide reads and writes.

The original archives covered all 3,512 team revisions in the accepted history.
The backfill inserted 1,554 counts for the 777 currently accepted games and
1,958 counts for superseded revisions. Verification independently matched the
dry-run dispositions and provenance against the database before apply. A second
preview matched all 3,512 stored counts to the archives with zero pending inserts,
gaps, or blockers. Schedule, pair, batch, and selection-history counts matched
their pre-migration totals.

| Season / stage | Team revision counts backfilled |
| --- | ---: |
| 2024 REG | 1,088 |
| 2024 POST | 52 |
| 2025 REG | 1,088 |
| 2025 POST | 52 |
| 2026 REG | 1,232 |
| 2026 POST | 0 |

The running development API passed readiness, the team game log, per-game team
stats, and both punt markets. Each market returned five usable observations for
the same 2026 regular-season matchup and matched the manual-line outcome for
every observation.

## Verification

The Market Research extension passed 205 focused backend tests and 86 frontend
tests, plus the TypeScript check and production build. Research verification used
synthetic history and API responses. Five PostgreSQL tests were outside that
focused run.

The focused suite passed 423 tests using disposable PostgreSQL 17, with one
separately gated development-target test skipped. The supplemental player CLI
test passed on retry in the disposable database's network namespace after a
host-to-container connection timeout. The retry kept its original endpoint and
role checks. The test database used a bounded statement timeout and disabled
nested loops and JIT to avoid a slow plan on the un-analyzed synthetic fixture.

The restricted ingestion login proposed 1,683 inserts across accepted and
superseded revisions, identified one identical existing count and reported two
blank source rows. After apply, all 1,684 stored counts matched the retained
source rows and a repeat apply returned `unchanged`. The tests also covered
stale review, a conflicting count, a changed archive, rollback to a previous zero
count, API permissions and atomic rollback after an import failure.
