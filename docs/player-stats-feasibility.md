# NFL player data feasibility and integrity validation

Audit date: **2026-11-17 America/Phoenix** (downloads/analysis completed
2026-11-18 UTC). Research and planning only. No PostgreSQL access, imports,
application changes, migrations, dependency installations or accepted-data changes.

## Decision and evidence boundaries

**nflverse `stats_player` is a feasible $0 acquisition source for recorded player
statistics, but is not a complete appearance/zero-stat/DNP population.** A guarded
player foundation is viable; accurate full L5/L10 appearance denominators remain
gated on participation evidence and metric completeness. Do not label recorded-row
windows as all played games.

**Measured:** downloaded complete official weekly CSVs for 2024–2026, official
schedule and player registry, 2024/2026 snaps, and 2026 weekly rosters. Parsed with
Python standard-library CSV, Decimal and Counter only. Raw files remain in
`/tmp/nfl-player-audit/`, outside ingestion/archive paths, and are not production
inputs. [Machine-readable audit evidence](research/player-data-audit-2026-11-17.json)
contains URLs, byte sizes, SHA-256 hashes, acquisition completion times, field
profiles, validation counts and examples. Its local acquisition times are not
source publication timestamps. Research scripts ran in `/tmp`, not application code.

**Documented:** official loaders, dictionary and cadence below. **Proposed:** schema,
eligibility policy and future tasks. No longitudinal correction replay, independent
NFL box-score reconciliation, Parquet physical-type inspection or accepted-database
join was performed. Fresh-source schedule agreement is not proof that current
PostgreSQL has the same rows or that reported results are independently FINAL.

## 1. Verified release coverage

Use [the stats_player release](https://github.com/nflverse/nflverse-data/releases/tag/stats_player),
not a similarly named legacy `player_stats` tag. Official
[loader source](https://raw.githubusercontent.com/nflverse/nflreadr/main/R/load_stats.R)
selects `summary_level="week"`; season aggregates REG/POST/combined are separate
assets, not extra player games. Metadata lists weekly CSV seasons 1999–2026;
only the requested three years were body-audited. CSV and Parquet assets are
listed; CSV was chosen to avoid a new dependency.

| Weekly asset | Bytes | Asset `updated_at` UTC | Rows / nonblank distinct GSIS | Stages / weeks / distinct games |
|---|---:|---|---|---|
| `stats_player_week_2024.csv` | 8,470,040 | 2026-08-13 16:49:11 | 18,983 / 2,001 | 18,130 REG + 853 POST; weeks 1–22; 285 games |
| `stats_player_week_2025.csv` | 8,656,387 | 2026-08-13 16:51:22 | 19,422 / 2,024 | 18,540 REG + 882 POST; weeks 1–22; 285 games |
| `stats_player_week_2026.csv` | 4,648,944 | 2026-11-17 18:31:27 | 10,446 / 1,806 | REG only; weeks 1–10; 150 games |

All have **150 identical column names**. Each byte size and SHA-256 matched its
GitHub release-asset metadata digest. The release container's 2025 publication
date is not the age of the continually replaced 2026 asset. URLs follow
`https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_<season>.csv`.

The downloaded schedule has 285, 285 and 150 source-reported score pairs for
these seasons, respectively; every such game's ID appears in that season's player
file. For 2026 the latest such scheduled gameday is November 16. This is a
**snapshot consistency check**, not a claim that a partially elapsed season or
every player's statistics are complete. 2026 POST is unavailable in this snapshot.

[Official update policy](https://nflreadr.nflverse.com/articles/nflverse_data_schedule.html):
player/team stats follow PBP's nightly/game-day processing, with corrections
rechecked Wednesday night into Thursday. These are policies, not an observed SLA.
No player-row update timestamp, completion status, snap count or game finality
field was found among these CSV headers. Archive observation time, provider asset
update time and future database acceptance time must remain different concepts.

## 2. Field and type mapping

The [official JSON dictionary](https://raw.githubusercontent.com/nflverse/nflreadr/main/data-raw/dictionary_player_stats.json)
defines IDs/names as character and these statistics as numeric. CSV itself has no
physical types: **all 12 requested numeric fields parsed as finite integral
Decimals, with zero null tokens and zero fractional values, in all three full
files**. Proposed storage is nullable integer, never an unconditional NOT NULL or
zero default based solely on this sample. Missing/invalid values in future files
must be distinct from valid zero. Preserve signed yardage; counts/TDs should be
nonnegative, subject to reviewed source definitions.

| Research value | Exact field(s) | Measured zero rows: 2024 / 2025 / 2026 |
|---|---|---|
| Passing yards | `passing_yards` | 18,315 / 18,771 / 10,110 |
| Passing attempts | `attempts` | 18,286 / 18,738 / 10,097 |
| Completions | `completions` | 18,315 / 18,769 / 10,107 |
| Passing TDs | `passing_tds` | 18,524 / 18,963 / 10,205 |
| Interceptions thrown | `passing_interceptions` | 18,702 / 19,125 / 10,279 |
| Rushing yards | `rushing_yards` | 16,682 / 17,137 / 9,279 |
| Rushing attempts | `carries` | 16,625 / 17,067 / 9,244 |
| Rushing TDs | `rushing_tds` | 18,534 / 18,997 / 10,208 |
| Receiving yards | `receiving_yards` | 15,004 / 15,405 / 8,336 |
| Receptions | `receptions` | 14,968 / 15,363 / 8,321 |
| Targets | `targets` | 14,529 / 14,889 / 8,049 |
| Receiving TDs | `receiving_tds` | 18,229 / 18,659 / 10,044 |
| Rushing + receiving TDs | Derived `rushing_tds + receiving_tds` when both known | No dedicated combined column; do not add passing/ST TDs |

Zero counts include unidentified rows and all positions, not just prop candidates.
See evidence JSON for null/zero/negative/min/max profiles. Negative yardage rows
(passing/rushing/receiving) are **3/161/58**, **1/157/73**, **1/62/43** by season.
Do not clamp them or subtract team sacks from player passing yards. Sack-loss
fields remain separate. Advanced fields have different completeness:
`passing_epa` is null in 18,276 / 18,731 / 10,096 rows; basic-field completeness
must not be generalized to EPA/CPOE or future usage metrics.

| Identity/context | Source field | Integration meaning |
|---|---|---|
| Stable provider player ID | `player_id` | GSIS string, join to `players.gsis_id`; retain leading zeros/hyphen |
| Display labels | `player_name`, `player_display_name` | Abbreviated/display strings; never primary keys |
| Position | `position`, `position_group` | Preserve historical source values, not one permanently fixed player position |
| Game identity | `game_id` | Present in actual CSV; exact provider game-ID join is available |
| Scope | `season`, `week`, `season_type` | Integral season/week; exact REG/POST strings |
| Historical membership | `team`, `opponent_team` | Actual row's team/opponent, independent of latest roster team |
| Media | `headshot_url` | Not needed for this foundation; availability is not permission to display images |

## 3. Game and player identity validation

Measured over the three full files:

- **Zero** malformed nonblank GSIS IDs (observed format `00-` plus seven digits),
  duplicate nonblank `(player_id, game_id)` keys, or duplicate nonblank
  `(player_id, season, season_type, week)` keys. The latter is an observation,
  not a proposed universal player-week constraint: trades/postponements could
  create a legitimate second game in a nominal week.
- **22 / 22 / 10 rows have blank player IDs**, names and positions. They retain
  game/team context and contain unattributed-looking penalties/defensive values.
  Example: 2024 week 1, `2024_01_BAL_KC`, BAL, blank player ID, `penalties=23`.
  Their upstream aggregation meaning is unverified. Quarantine them; never create
  an anonymous canonical player or merge all blank IDs.
- **Zero** mismatches across all rows for exact `game_id`, season, week, REG/POST
  and unordered team/opponent pair against the downloaded schedule. All 32 team
  abbreviations match the existing validator's allowlist, including **LA** and
  **WAS**. Still use `TeamAlias(provider, source_team_code)`; do not invent LAR/WSH
  aliases without source-specific evidence/review.
- Player registry: **24,869 rows, zero blank/duplicate GSIS keys, zero ambiguous
  nonblank PFR keys**. Every identified statistics row matches exactly one registry
  GSIS. Shared IDs across 2024–25 / 2025–26 / 2024–26: **1,539 / 1,446 / 1,191**.
  This supports stability, not an immutable lifetime guarantee; mapping corrections
  remain reviewable. [Official registry scope](https://nflreadr.nflverse.com/reference/load_players.html)
  identifies GSIS as primary and supplies PFR/ESPN/etc mappings.
- Multi-team players within a season: **75 / 88 / 23**. This demonstrates why
  `latest_team` cannot orient old games; it does not establish that every change
  was a trade. 2024 examples: Hopkins (`00-0030564`, TEN/KC), Adams
  (`00-0031381`, LV/NYJ), Cooper (`00-0031544`, CLE/BUF). Aaron Rodgers retains
  `00-0023459` across NYJ 2024 and PIT 2025/2026 rows.

**Proposed join:** `(provider=nflverse, player.game_id) → games.source_game_id →
games.id UUID`, then verify season/stage/week and resolve both teams through
provider aliases, comparing to the canonical home/away participants. Require
exactly one game and one canonical player mapping. Historical team must be one
of that game's participants and opponent must be the other. Never join on player
name or silently fall back to approximate name/week matching. Keep any
team/week/opponent fallback as diagnostic-only quarantine output. Unknown game,
wrong opponent, multiple matches, duplicate facts and unmapped player IDs block
acceptance for affected scope. **No live PostgreSQL match counts are claimed.**
POST weeks 19–22 in inspected files agree with current model round constraints;
January games retain their NFL season, not calendar year. REG/POST stay separate.

Representative source observations (not independently reconciled NFL box scores):
2024 Stafford QB/LA week 1 passing yards 317; Patterson RB/PIT rushing yards 13;
Thielen WR/CAR receiving yards 49; Ertz TE/WAS receiving yards 28. In 2025 week 1,
Thielen WR/MIN has targets **1**, receptions **0**, receiving yards **0**: a
recorded offensive action with a legitimate zero receiving result. 2026 week 1
Kelce TE/KC has receiving yards 71. Kicker/CB records with all these offensive
metrics zero also exist; that does not make them offensive prop appearances.

## 4. Participation, DNP, zero and bye findings

The weekly statistics source has no explicit appeared/inactive/DNP flag. Its
identified rows with **all 12 requested offensive metrics zero** number
13,378 / 13,772 / 7,501, including defensive/special-teams players. Even existing
all-zero rows do not establish the applicable market's participation rule.
Missing rows are more serious:

| Actual downloaded snap sample | 2024 | 2026 |
|---|---:|---:|
| Snap rows / distinct games | 26,615 / 285 | 14,004 / 150 |
| PFR IDs unmatched to registry (rows) | 42 | 25 |
| Ambiguous PFR mappings (rows) | 0 | 0 |
| Uniquely mapped rows with positive total snaps | 26,572 | 13,978 |
| Positive-snap rows absent from stats within common games | **7,625** | **3,568** |
| Of those: QB / RB / WR / TE positions in snap file | 20 / 176 / 358 / 506 | 11 / 63 / 136 / 276 |

Join was unique `snap.pfr_player_id → players.pfr_id → gsis_id`, then
`(gsis_id, game_id, team)`, never name. These counts reflect agreement between
source artifacts, not independent verification of snap accuracy. Missing snaps
also cannot prove DNP: feeds can be incomplete, ID mappings can be absent, and
one mapped all-zero-snap row exists in each snap sample. 2025 snaps were not
body-audited; do not extrapolate these exact counts to that season.

Concrete missing-stat examples: Tip Reiman, ARI, `2024_01_ARI_BUF`, GSIS
`00-0039737`, **20 offense + 11 ST snaps**, no statistics row; Skyy Moore, KC,
`2024_01_BAL_KC`, **10 offense snaps**, no statistics row. In 2026,
Kimani Vidal/LAC in `2026_01_ARI_LAC` has **4 offense + 1 ST** snaps and no stat
row. KeAndre Lambert-Smith/LAC has **0 offense + 2 ST** snaps and no stat row in
that game: generic participation and offensive participation are different.
These missing metrics remain **unknown**, not fabricated zeroes.

[Snap documentation](https://nflreadr.nflverse.com/reference/load_snap_counts.html)
identifies PFR as upstream, game-level coverage since 2012, and offense/defense/ST
counts. It uses PFR IDs, not GSIS. [Cadence](https://nflreadr.nflverse.com/articles/nflverse_data_schedule.html)
is nominally four daily runs, dependent on PFR availability. Terms review below
is a separate adoption gate. Public distribution is not a guarantee of complete
current-season reporting or unrestricted downstream rights.

The 2026 weekly roster sample contains **26,649 rows, weeks 1–11, REG only**;
**12 blank GSIS rows** and no duplicate nonblank `(GSIS, team, week, game_type)`
keys. All 10,436 identified 2026 stat rows have a matching weekly roster identity
and team. Status counts include ACT 15,778, INA 1,884, DEV 5,059 and RES 3,003;
remaining values/counts are in the evidence JSON. **436 ACT rows have no mapped
snap record even within covered team-weeks**. Active roster status therefore is
not proof of participation. No positive-snap/INA conflicts were observed in this
snapshot, but that does not validate INA as a universal game-day inactive list.
The [dictionary](https://raw.githubusercontent.com/nflverse/nflreadr/main/data-raw/dictionary_rosters.csv)
describes roster status rather than an independently timed game participation
record. Use [weekly rosters](https://nflreadr.nflverse.com/reference/load_rosters_weekly.html)
for historical membership, not the season loader's latest row. Historical roster
bodies for 2024/2025 and publication timing still need validation.

[FTN participation](https://nflreadr.nflverse.com/reference/load_participation.html)
is documented as play-level, with on-field IDs. From 2023 it arrives only after
all postseason games, not during the season. It therefore cannot solve 2026 live
appearance eligibility. This task did not download large participation/PBP files.
A future positively identified play/snap can establish an appearance; absence
cannot establish nonparticipation without an independently complete population.

| Question | Safe source interpretation / proposed handling |
|---|---|
| Played with zero in a metric | Accept an explicit source zero only with positive relevant participation evidence; the Thielen example proves a receiving zero can be real. Preserve the evidence and metric separately. |
| Inactive | Store attributed roster/game-day inactive evidence with source/time; no generic missing-stat inference. The weekly INA field is a roster observation until game-specific semantics are validated. |
| Did not play | Require explicit permitted game-specific DNP evidence. ACT + no stats/snaps remains unknown, not DNP. |
| Stats missing | Preserve null/unavailable even when positive snaps prove participation. Do not construct zero from absence. |
| Bye | No team game in a validated complete season/stage schedule plus applicable historical membership supports a bye classification; no player row alone does not. Unknown roster/game coverage stays unknown. |
| Special teams only | Store separately from offensive appearance. Whether it counts for a particular prop is a market/settlement-policy decision, not a data-cleaning shortcut. |

### Proposed L5/L10/season eligibility contract — requires implementation approval

1. Resolve player/game/team exactly; scope to selected NFL season and REG or POST.
   Retain existing strict before-matchup kickoff rules and disclaim that earlier
   kickoff is not independently verified completed-before-cutoff availability.
2. Store participation separately: `OFFENSE_CONFIRMED`, `ST_ONLY_CONFIRMED`,
   `OTHER_UNIT_CONFIRMED`, `INACTIVE_REPORTED`, `DNP_REPORTED`, or `UNKNOWN` with
   raw evidence. Positive offensive action or validated positive offensive snaps
   may prove offensive participation. Roster ACT, zero snaps, and missing rows do
   not prove it. Conflicting evidence is quarantined/flagged.
3. Proposed default for offensive prop research: **confirmed offensive
   appearances**, independent of whether the chosen metric is positive. Do not
   require a reception/carry/target in that specific market to admit a zero.
   This policy and special-teams-only treatment need owner approval; sportsbook
   settlement remains separate.
4. Select latest N confirmed relevant appearances **before** dropping missing
   metric values. No backfill with older scored appearances. Return requested N,
   selected appearances, metric-known observations and excluded/unknown gaps.
   Unknown appearances can alter which are truly last N: mark the window
   incomplete/eligibility-unverified, never claim definitive “last N games.”
5. Compute averages/hit rates only from known source metrics in selected eligible
   appearances, with explicit actual denominator and pushes separate. Derived
   rushing+receiving TDs require both inputs. Preserve legitimate zero/negative
   yards. Unknown/DNP/bye never enters as a zero.
6. If participation or metric coverage is insufficient, expose source logs with
   explicit coverage and an unavailable canonical appearance-based result. Any
   optional “known-stat records only” view must be separately approved and labeled;
   it is not a substitute for complete appearance denominators.

## 5. Licensing, freshness and integrity limitations

The [nflverse-data repository license](https://github.com/nflverse/nflverse-data/blob/main/LICENSE.md)
publishes **CC BY 4.0**. Preserve nflverse/source attribution, license link,
modification/derivation notices and version provenance; API access is public with
no paid subscription required for the audited files. This is evidence of the
published license, not an unconditional clearance of every upstream right.
[nflreadr](https://nflreadr.nflverse.com/) points users to dataset owners. A
[specific stats_player licensing question](https://github.com/nflverse/nflverse-data/issues/101)
was closed as not planned without substantive clarification visible on the issue;
that closure is neither approval nor proof of a prohibition. Keep unresolved
upstream-use questions explicit, especially before public/commercial expansion.

FTN participation is explicitly **CC BY-SA 4.0**, attributed to FTN Data via
nflverse for 2023 onward; do not treat it as the repository's general BY license.
Snap counts are PFR-derived. The official Sports Reference data-use page
`https://www.sports-reference.com/data_use.html` returned **403** to the research
browser; no bypass was attempted. Dataset-specific upstream permission and
redistribution/retention terms for snaps remain an adoption blocker. No PFR site
scraping is proposed. Photos/headshots and logos are outside the statistics grant
assessment and are excluded from this foundation proposal.

Confirmed quality strengths: exact artifact digest/size matches for stats, stable
cross-season IDs in the sample, no duplicate known player/game keys, actual game
IDs, complete requested basic fields within existing rows, direct source-schedule
agreement. Confirmed weaknesses: blank-ID rows, sparse appearance population,
missing snap mappings, roster ACT ambiguity, advanced-stat nulls and no row-level
publication/correction timeline. Observed old-asset update timestamps do not prove
what changed. Correction detection requires repeated archived bytes and reviewed
row diffs, not invented revision dates. No independent accuracy certification,
service availability guarantee or complete future/current season is inferred.

## 6. Integration proposal using existing guards

Repository findings: `app/models/schedule.py` already has canonical team/game UUIDs,
provider aliases, unique provider/source game ID, schedule stage/week constraints
and `SourceArtifact` integrity/origin timestamps. `app/models/team_stats.py` and
`ingestion/team_stats/{source,validation,candidate,storage}.py` implement bounded
allowlisted source acquisition, immutable evidence/record hashes, audit-bound
candidates, dry runs, baseline/review-token checks, shared advisory locking,
append-only correction revisions and accepted pointers/events. Apply revalidates
archives and current baseline. Original schedule/team pipelines are **not** edited
or invoked by this task. No current player models/importer were found in inspected
model/ingestion paths.

Proposed logical tables, **not created**:

| Table/domain | Minimal relationships and purpose |
|---|---|
| `players` | Internal UUID and display identity, independent of team |
| `player_provider_ids` | `(provider, id_type, source_id)` unique → player UUID; GSIS/PFR/ESPN mappings, reviewed correction evidence |
| `player_roster_observations` | Player + season/stage/week/team UUID, source roster status and row provenance; never overwrite historical team from latest roster |
| `player_game_stat_revisions` | Player/game/team/opponent UUIDs, nullable requested metrics, historical position, artifact/row hash/line, definition version, previous revision; raw source evidence |
| `player_game_participation_revisions` | Player/game/unit evidence and attributed observed status, snap/action fields, evidence artifact; independently versioned from metric availability |
| `player_stats_batches`, accepted pointers and selection events | Candidate/baseline/review binding, one current accepted revision per player/game/domain, append-only before/after generation history and explicit correction review |

Reuse `SourceArtifact` rather than create a parallel blob/provenance service.
Player-game uniqueness is canonical player + game, not name or player-week.
Provider disagreements/multiple game teams require quarantine; do not silently
collapse or invent split games. Use separate stat/participation acceptance so a
new roster observation cannot silently certify or overwrite a statistic.

Proposed guarded workflow:

1. Bounded explicit acquisition of approved official assets into immutable archived
   bytes and receipts; URLs/redirects, season, size, asset ID/digest and license
   evidence validated. Preserve original bytes/header/row values. Capture current
   source metadata per version; a matching digest verifies bytes, not every fact.
2. Offline prepare validates schema/types/nulls/IDs/duplicates and accepted
   schedule/team mapping against a reviewed read-only export. Generate quarantine,
   per-game/per-position coverage and participation-gap reports. Reject schema
   drift/ambiguity; never synthesize missing players from blanks.
3. Dry-run produces new/unchanged/corrected/deleted-or-missing source diffs and
   affected samples, bound to candidate and current accepted baseline. Absence
   cannot automatically delete accepted history or mean zero/DNP. A partial season
   snapshot cannot replace full accepted history indiscriminately.
4. Explicit owner review and approval before apply, using existing token/stdin
   and privilege boundaries. Recheck hashes, schedule/identity baseline and lock
   before one atomic acceptance transaction. Concurrent/stale review or indeterminate
   commit stops. Keep corrections append-only with old values/provenance.
5. Incremental means compare changed player/game hashes within approved snapshots,
   not assume weekly files only append. Include a scheduled-by-policy **manual**
   correction recheck after Thursday updates; do not enable a new scheduler.
6. Read-only APIs query accepted revisions and eligibility metadata, using stable
   IDs, season/stage/cutoff and explicit missingness. No live provider request in a
   research page and no sportsbook lines in this ingestion domain.

## 7. Blockers and next small task

**Before production player ingestion:** reconcile an approved accepted-schedule
read-only export; approve appearance/zero/DNP definitions; validate snap-specific
rights and remaining GSIS/PFR gaps or choose another permitted evidence strategy;
validate 2024/2025 weekly rosters; establish source snapshot/correction completeness
rules. Independent authoritative box-score checks and a historical correction
replay remain unperformed. These are not solved by listing a release asset.

**Recommended next coding task for approval: offline player-stat validator and
coverage report, with no database writes or acquisition/importer.** Accept explicit
archived CSV/manifest/player-ID inputs and an owner-provided read-only schedule
export. Test field drift, signed yards, null/zero, blank IDs, trades, ambiguous IDs,
POST, duplicates, missing appearances and partial source snapshots. Produce
normalized candidate observations plus quarantine/coverage artifacts; no accepted
pointers, migrations, imports or player UI. Pin format/definition versions and
use synthetic fixtures. This makes the observed quality gates executable before
schema work, while source-permission and participation decisions remain explicit.

Validation performed for this task: complete-file byte/hash checks, full CSV field
profiles, uniqueness/identity/context scans, registry joins, snap anti-joins and
weekly-roster cross-checks. No application test suite was run because application
code was unchanged. See evidence JSON for exact counts, source URLs and hashes;
all quoted source behavior above is linked to its official documentation.
