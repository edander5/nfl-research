# First 12-player identity cohort readiness

**CONDITIONALLY READY.** All 12 identities passed the read-only review.
Admission requires the owner policy and source-rights decisions, a guarded
development writer, and separate authorization to apply the exact plan.

## Field-level rights review

Source checked November 23, 2026. The intended source is the nflverse 2024
`stats_player_week_2024.csv` release asset. The public build code provides the
lineage below. The exact cohort capture matches the original byte and manifest pins.
The public code does not identify the exact upstream registry snapshot used
to build those bytes.
[Weekly release](https://github.com/nflverse/nflverse-data/releases/tag/stats_player),
[release pipeline](https://github.com/nflverse/nflverse-pbp),
[weekly aggregation and registry join](https://github.com/nflverse/nflfastR/blob/master/R/calculate_stats.R),
[field dictionary](https://nflreadr.nflverse.com/articles/dictionary_player_stats.html).

For each row below, the published evidence includes the nflverse release
policy and CC BY 4.0 legal code. They support private copying and processing
within the rights nflverse can grant. The field dispositions assess the proposed
internal use on that basis. Durable retention of the complete capture and
identity admission remain pending an explicit, capture-bound source-rights
decision. NFL.com terms permit individual noncommercial informational use
of covered services and provide no documented permission chain for this
nflverse capture. The weekly release licensing inquiry was closed without a
published upstream clarification. Preserve source attribution, license,
file hashes and transformation notes with any approved private archive.
[nflverse licensing](https://github.com/nflverse#licensing),
[repository license](https://github.com/nflverse/nflverse-data/blob/main/LICENSE.md),
[CC BY 4.0 legal code](https://creativecommons.org/licenses/by/4.0/legalcode),
[NFL terms](https://www.nfl.com/legal/terms/),
[licensing inquiry](https://github.com/nflverse/nflverse-data/issues/101).

| Weekly field | Known derivation and upstream uncertainty | Private retention and matching disposition | Essential and fallback |
| --- | --- | --- | --- |
| `player_id` | Playstats `gsis_player_id` renamed for weekly aggregation, also the key for registry enrichment. nflreadr identifies GSIS as an NFL identifier. Direct NFL permission and authoritative proof against ID reuse or misassignment remain unverified. | Publisher-level support for limited private retention and exact text matching. Use only the GSIS namespace and preserve all characters. | Essential. Obtain a rights-reviewed source explicitly mapping the same GSIS keys, or defer. A local UUID cannot supply the source crosswalk. |
| `player_name` | Playstats short label. The current aggregator chooses the most frequent nonmissing label in the group, with first occurrence breaking ties. The source label's underlying feed terms and assignment history remain unverified. | Publisher-level support for private corroboration. Check agreement within each GSIS key. | Required by this exception's current planner, optional for the mapping itself. If unresolved, propose dropping this check and using an independently rights-reviewed identity cross-check. |
| `player_display_name` | Registry `display_name` from `load_players()`, joined on GSIS. The registry documents basic metadata as mostly GSIS and combines sources. Exact per-row display label origin and permission remain unresolved. | Publisher-level support for private corroboration. Hold durable display-label storage pending a source-rights decision. The writer copies this value to the player row. | Required by the current planner and writer. Use an independently rights-reviewed label tied to the same exact GSIS, or seek approval for a reviewed application-generated label and a revised workflow. |
| `position` | Registry `position` carried through the same GSIS join. Registry documentation identifies basic position metadata and separate PFF fields. The weekly field has no per-row upstream credit or historical effective date. | Publisher-level support for private agreement checking as registry metadata. | Required by the current exception, optional for exact matching and absent from the player insert. Seek approval to omit it or use an independently rights-reviewed roster field. |
| `position_group` | Registry `position_group` carried through the same join. The weekly aggregation does not compute this classification. The exact registry build and upstream classification input for these rows remain unverified. | Publisher-level support for private agreement checking as registry metadata. | Required by the current exception, optional for exact matching and absent from the player insert. Seek approval to omit it or derive an explicitly local group from a separately cleared position. |
| `season`, `season_type`, `week`, `game_id`, `team`, `opponent_team` | Weekly playstats grouping and play-by-play game context. The build takes the reported team and derives the opponent from the offensive and defensive teams. The NFL feed terms for the underlying player-to-team observation remain unverified. The canonical schedule corroborates only the game and team pairing. | Publisher-level support for private game/team comparison as corroboration of a GSIS observation. Keep team context game-specific. | Essential to the current two-game evidence rule. Use canonical game/team IDs downstream and obtain a rights-reviewed source that ties each exact GSIS key to those games if the weekly linkage remains unresolved. Schedule rows alone supply no such linkage. |

[nflreadr registry loader and source scope](https://github.com/nflverse/nflreadr/blob/main/R/load_players.R),
[registry contributor guide](https://github.com/nflverse/nflverse-players/blob/master/.github/CONTRIBUTING.md),
[planner rules](player-identity-admission-planner.md#weekly-only-review),
[guarded writer behavior](player-identity-admission-apply.md#apply-and-verify).

## Weekly-only policy decision for owner review

**Recommendation: approve the exception for this digest if the owner accepts
the single-source identity risk and separately approves source rights.
Owner decision: pending.**
Bind the exception to `nfl_research_dev`, the original 12-key allowlist hash,
the original manifest and source hashes, and the refreshed review digest.
Require all 12 to be new and eligible, with at least two distinct complete
canonical games each, exact GSIS identity, agreement on all four metadata
fields, and zero selected-row quarantine. The safeguards are proportionate
for this private cohort if the owner explicitly accepts the residual
single-source risk and independently approves rights. Consistent upstream
misassignment or registry-only duplicates can escape weekly-only review.
Canonical game agreement provides no proof of player participation or
ownership of a GSIS key.

| Approval record item | Proposed value |
| --- | --- |
| Operation and target | `player_identity_admission`, `nfl_research_dev` |
| Policy scope | `weekly_only_identity_admission` |
| Cohort binding | `6b9ad35bd3582bb3da842e624f0445be22554fcce2661bd042152a0bb231e8ac` |
| Source binding | Original manifest and source file SHA-256 values below |
| Review binding | `5c80b633c11ceb204498d95bf006d81200c9c1f74e499574d7807484d937dff4` |
| Owner approval and reference | Pending |
| Separate source-rights decision | `private_weekly_identity_admission_and_retention`, exact manifest and all 11 fields, archive scope and upstream basis pending |

This table is a decision draft. A later executable approval must be
independently pinned by the operator and bound to the reviewed plan.

## Read-only verification

Development DB and API containers reported healthy. A read-only query as
`nfl_api` confirmed `nfl_research_dev` at `0004_player_identity_sources`.
A fresh 2024 version-2 export from a restricted repeatable-read read-only
transaction returned 285 games, 32 teams, zero GSIS or other player mappings
and zero accepted player pointers in scope. The export is private and
mode 0600. Its file SHA-256 is
`86b99cb5e402bfeb236f9e03b32563601b76569ba61e421d55931ca74918b239`
and its canonical snapshot SHA-256 is
`17125797dc9ab8f4aec9946b30b354edf5ce33e078a9b51eb72e2a7fb012b4f4`.

The original files were recovered from the WSL private archive at
`~/.local/state/nfl-research-private/cohort-2024-C7QyePrw/`. Both archived
report pairs match each other. The manifest and all source hashes match
the prior plan and the supplied historical pins where available.

| Original file | SHA-256 |
| --- | --- |
| `weekly-schedule-manifest.json` | `77e9410a9906c4f10636ddf067ecfb34e5e966263819eed7db634568305523ee` |
| `stats_player_week_2024.csv` | `3ddc45a84f759aa348ce465ae001752c530575455717657cdfe1f8abfcdb4759` |
| `games.csv` | `66f7a71b12eeb8da8a5c332cfadb245da693aa66e2064fba734983dc41e68fd5` |

Both fresh planner runs matched each other and the archived reports
byte-for-byte. The fresh baseline export also matched the archive byte-for-byte.
The logical review digest therefore remains
`5c80b633c11ceb204498d95bf006d81200c9c1f74e499574d7807484d937dff4`.
It hashes canonical plan content with the digest field omitted. The serialized
`plan.json` file SHA-256 is
`c8e092cf18104126097f7a295b16904993d0dab0a59b87c8df37d96df7d3a8e4`.

All 12 exact allowlisted keys are eligible for review. Admitted, conflicting,
missing and quarantined selected keys each total zero. Verified 216 supporting
rows and 14–20 distinct canonical games per key. Every row matched the canonical
game, season, stage, week and team/opponent pair. There are 22 unidentified
weekly rows outside the selected cohort. The broader validator still reports
incomplete participation and registry coverage. The 59 focused offline tests
passed.

The refreshed private export and both report pairs are in
`/tmp/nfl-admission-readiness.nqcqNv/`, with 0700 directories and 0600 files.
The durable archive was read in place.

## Development writer and next approval

The disposable writer fixture is the minimum tested privilege pattern.
Use a dedicated unprivileged, non-owner login with no role memberships and
connection access to the intended database. It needs `USAGE` on `public`,
column-scoped `SELECT` on teams, aliases, games and source evidence columns,
`SELECT` on the two player projection views, and `EXECUTE` on
`player_stats_check_artifact(uuid, text)`. Limit `INSERT` to the tested
columns of `source_artifacts`, `players`, and `player_identifiers`, including
the 0004 source type and three evidence digests. No table mutation privileges
beyond those inserts are needed. Preserve a separate restricted `nfl_api`
verification connection. Review how development direct inserts will be
constrained before provisioning. The current writer guards only support
`nfl_research_test`.
[Exact fixture columns](../backend/tests/test_player_identity_apply.py#L43),
[development writer gate](player-identity-admission-apply.md#migration-and-future-development-rollout).

Review the reproduced digest and record the separate policy and source-rights
decisions. Then approve a development-target guarded writer and its narrow
privileges before separately authorizing a one-time admission of this exact
cohort. The development writer must revalidate the reviewed plan against a fresh
baseline under the shared lock.
