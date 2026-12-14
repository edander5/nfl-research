# Player identity admission and source integrity

Proposed policy for owner review. Source documentation checked 2026-11-22 UTC.
Development has the empty `0003_player_stats` foundation and read-only
projections. This proposal separates identity admission from statistics
acceptance and starts with a small, explicitly reviewed GSIS cohort.

## Identity admission

1. Pin the weekly recorded-stat files, registry, validator manifests and
   version-2 canonical export. Build the proposed cohort from an owner-selected
   list of GSIS IDs that have at least one validated, complete weekly record
   matching a canonical game, season, stage, week, team and opponent. Validate
   the weekly ID against its source contract and join exactly once to the
   registry's `gsis_id`. Preserve the ID as text, including leading zeros and
   punctuation. Compare the exact `(gsis, external_id)` key with the canonical
   export. Use names only for display and reviewer context.
2. Produce a deterministic plan sorted by GSIS key. For each proposed identity,
   show the registry artifact SHA-256, row hash and locator, the corroborating
   weekly records, and the current mapping or expected absence. Include source
   rights status and reasons for skipped or quarantined rows. Reuse existing
   UUIDs for matching mappings. Quarantine blank IDs, unresolved joins,
   inconsistent registry evidence, duplicate source rows, multiple candidate
   matches and potential ID reuse or merges. Review the cohort as an explicit
   allowlist. Never admit the full registry merely because it was discovered.
3. A later, separately approved identity admission action must revalidate the
   archived inputs and live mapping baseline while holding the existing shared
   schedule/statistics advisory transaction lock `(202426, 1)`. Recompute the
   reviewed plan before writing. For each approved new key, allocate one
   application UUIDv4 and insert the player and its unique identifier in the
   same transaction. The plan is deterministic without predicting UUIDs.
   A subsequent run reuses the committed mapping. A changed baseline requires
   fresh review. A uniqueness conflict aborts the batch and is investigated
   rather than silently reassigned. Journal evidence for the dedicated
   identity action in the private archive and link each mapping to the
   registry receipt and row hash. The current stats batch kinds
   are for statistics operations.
4. Leave missing canonical mappings quarantined in version-2 candidate
   preparation. The admission plan may review those unresolved keys using
   the original evidence. After confirmed admission, export a fresh snapshot
   and rerun offline prepare on pinned inputs. Require canonical UUIDs and
   compare with the latest accepted pointers and generations. Never promote a
   prior prepared candidate or a provisional player key into an accepted baseline.
5. Store historical team identity on each game-stat revision. A trade changes
   the team for subsequent games while the stable UUID follows the player.
   Quarantine contradictory team claims for the same canonical player/game
   pending review. A supported team correction for an existing fact belongs
   in a new statistics revision.

**Corrections.** A credible mapping dispute pauses admission and statistics
acceptance for the affected keys. Preserve the old registry evidence, UUID,
mapping and referenced revisions. Display-name fixes and any proposed alias
additions need reviewed evidence and a separate maintenance policy. An identifier
already mapped to the wrong UUID cannot be repointed under the current
append-only schema and same-player foreign keys. Review a dedicated,
audit-preserving repair design before any rekey, merge or split. Where an
incorrect mapping caused an accepted statistic, the existing owner-only
retraction can withdraw that selection after separate approval. Retraction
does not repair the identity or transfer its history to another UUID.

## Proposed weekly-only exception for the initial cohort

The official player-statistics dictionary defines `player_id` as GSIS,
`player_name` as a playstats abbreviation, and `player_display_name` as a
label from `load_players()`. The exact 2024 capture also provides `position`,
`position_group`, and season, stage, week, game, team and opponent context.
The headshot URL has no role in identity review. Repeated exact GSIS keys and
consistent metadata can support a narrow private proposal. Schedule matches
verify game and team context. They supply no independent proof that the player
appeared, that the upstream ID belongs to the named person, or that the key
was never reused. The display label shares registry lineage.
[nflreadr player-statistics dictionary](https://nflreadr.nflverse.com/articles/dictionary_player_stats.html)

| Consideration | Registry-backed | Weekly-only |
| --- | --- | --- |
| Identity accuracy | Explicit join between the weekly key and the registry's GSIS row, with potentially shared upstream lineage | Repeated exact GSIS observations in complete canonical games with stable names and position metadata |
| Duplicate and conflict detection | Checks registry GSIS duplicates, weekly player/game duplicates and canonical conflicts | Checks weekly player/game duplicates, intra-key metadata conflicts and canonical conflicts. Registry-only duplicates and consistent upstream misassignments can escape detection |
| Rights and provenance | Requires reviewed evidence for two source families | Uses the pinned weekly receipt and existing schedule evidence. Reusing its registry-derived display label still requires a field-specific use and retention decision before admission |
| Auditability | Registry and weekly artifact pins and original row evidence | Weekly artifact pins, row locators and hashes, per-game context and metadata, exact allowlist, and fresh baseline pin |
| Corrections and enrichment | Registry discrepancies can inform a separate maintenance review | Keep original evidence and UUIDs. Escalate apparent ID reuse, disputed mappings and enrichment to a separate reviewed source and correction task |

Approve any weekly-only policy exception for an explicit cohort and digest.
The review rule requires at least two distinct complete canonically matched
games, agreement within each of the four identity metadata fields, and no
quarantined selected weekly row. Teams remain game-specific and names never
form joins. This is a conservative review threshold with an acknowledged
single-source risk. The existing research-only receipt and general nflverse
release policy support this private evaluation. Before durable identity
admission, document the intended use and retention basis for the exact weekly
source fields, including the registry-derived display label and upstream NFL
material. Approval of this exception and a later reviewed admission action
are separate decisions.

## Source rights and attribution

### Approved private use for the first 2024 cohort

For the pinned 12-player cohort in `nfl_research_dev`, an applicable
published license or other documented basis for the exact artifact and use,
together with the owner's explicit acceptance of residual upstream
uncertainty, can satisfy the private-use review. Coverage of a published
license is sufficient within its scope. Separate written upstream
permission is required only if the proposed use depends on rights for
which the existing evidence supplies no adequate basis. Record the
applicable terms, exact input and archive hashes, fields and uses,
attribution, retention scope, known restrictions and open questions in
the existing separate identity and statistics source-use records.
`approved` records the owner's scoped decision. Record unverified
upstream rights as unresolved. A known applicable restriction or a
missing basis for an exact input blocks the affected operation.

Limit use to the owner's private, noncommercial research. Limit the
restricted private API to normalized player search and game-log fields
and the minimal identifiers those features need. Keep complete captures,
raw rows, manifests, hashes, audit history and backups in the
access-controlled archive outside git and public endpoints. Record the
retention scope and when to revisit it, and retain source and license
links, applicable credits, supplied notices and transformation notes.
Review public access, bulk exports and new sources separately.

The published weekly release terms provide the basis for the reviewed
private statistics and identity uses within the rights nflverse can
grant. Residual upstream uncertainty includes GSIS, player-game links
and embedded registry material. The exact schedule input has its own
source route and evidence. [Pinned schedule finding](schedule-data-contract.md#pinned-2024-player-cohort-schedule).

The nflverse organization states a general CC BY 4.0 policy for release data,
with dataset-specific exceptions and upstream credit where applicable. The
repository license supports that published policy. It covers rights the
licensor can grant. The prior audit records actual sampled filenames, retrieval
dates, digests and schema. The present review checked official notices and
loader routes without downloading new data. [nflverse licensing](https://github.com/nflverse#licensing),
[repository license](https://github.com/nflverse/nflverse-data/blob/main/LICENSE.md),
[pinned audit evidence](research/player-data-audit-2026-11-17.json).

| Dataset and source | Published terms and credit | Proposed project handling |
|---|---|---|
| Weekly recorded player statistics, `stats_player/stats_player_week_{2024,2025,2026}.csv`, nflverse-data | The release describes summaries generated by `nflfastR::calculate_stats()`. No separate license exception was found on the reviewed release. The general nflverse CC BY 4.0 notice supports use of the 12 audited numerical fields, with nflverse credit, source and license link, changes, and relevant upstream credit. | Candidate for narrowly approved private development storage and display. Public or commercial rollout should review upstream rights for the exact assets and outputs. A closed upstream-rights inquiry supplies no specific clearance. [Release](https://github.com/nflverse/nflverse-data/releases/tag/stats_player), [loader](https://raw.githubusercontent.com/nflverse/nflreadr/main/R/load_stats.R), [source inquiry](https://github.com/nflverse/nflverse-data/issues/101). |
| Canonical registry input, `players/players.csv`, nflverse-data, built by nflverse-players | General CC BY 4.0 release policy. The official loader identifies GSIS as the primary key and describes fields assembled from multiple providers. Credit nflverse and NFL GSIS for its identity fields where applicable. | Review the narrow GSIS and display-label use for private admission. Third-party identifiers, draft fields and media need a separate rights decision. Review permission to archive the original complete CSV because field minimization in the database does not narrow the contents of the private capture. [Release](https://github.com/nflverse/nflverse-data/releases/tag/players), [registry loader](https://github.com/nflverse/nflreadr/blob/main/R/load_players.R), [build repository](https://github.com/nflverse/nflverse-players). |
| Game-level PFR snap counts, `snap_counts/snap_counts_<season>.csv` | nflverse identifies Pro Football Reference as the source. The general nflverse notice does not resolve PFR/Sports Reference permissions for using or redistributing this particular bulk feed. The Sports Reference policy was indexed, but direct access returned HTTP 403 and no dataset-specific grant was verified. | **Unresolved.** Keep outside admission, accepted storage and publication. Require explicit evidence for intended retention and use. PFR attribution on its own does not establish permission. [Official loader](https://raw.githubusercontent.com/nflverse/nflreadr/main/R/load_snap_counts.R), [Sports Reference policy](https://www.sports-reference.com/data_use.html). |
| Play-level participation, `pbp_participation/pbp_participation_<season>.*` | Official loader documents CC BY-SA 4.0 and requires **FTN Data via nflverse** from 2023 onward and **NFL NextGenStats via nflverse** through 2022. FTN data arrives after the postseason. | Keep separate from the recorded-statistics import. Review ShareAlike for adaptations and database extracts before sharing or merging outputs. Historical NGS claims should retain their own attribution and be reviewed for the exact older asset selected. [Official loader](https://raw.githubusercontent.com/nflverse/nflreadr/main/R/load_participation.R), [CC BY-SA legal code](https://creativecommons.org/licenses/by-sa/4.0/legalcode.en). |
| Weekly rosters, `weekly_rosters/roster_weekly_<season>.csv` | General release policy is evidence for nflverse's distribution. Field-level upstream rights and game-specific participation semantics were outside this review. | Keep as research evidence only. Roster status does not establish appearance or DNP by itself. [Official loader](https://raw.githubusercontent.com/nflverse/nflreadr/main/R/load_rosters_weekly.R), [coverage audit](player-stats-feasibility.md). |

CC BY 4.0 permits reproduction, adaptation and sharing of the licensed
material, including commercial use within the license's scope. For shared
material, preserve supplied credits, notices, the source and license link
where practicable, and identify modifications. Example credit for the
numeric slice is “Weekly player statistics from nflverse, CC BY 4.0.
Selected fields normalized and joined to canonical game and player IDs.”
Add applicable upstream credits and a link to the exact release. CC BY-SA
adds terms for sharing adapted material, including rules for certain database
uses. Review the licensed material and the actual output rather than
assuming every downstream application or model is covered alike. Review
third-party rights, media and marks, public distribution, and any access
restrictions that would affect recipients' licensed rights before public
deployment. Owner approval of the app does not establish upstream rights.
[CC BY legal code](https://creativecommons.org/licenses/by/4.0/legalcode.en),
[CC BY-SA legal code](https://creativecommons.org/licenses/by-sa/4.0/legalcode.en).

## Private archive and provenance

- Use a dedicated operator-controlled archive outside git and API mounts.
  Store original bytes by SHA-256, and bundle reviewed manifests, validator
  reports, version-2 exports, candidate and plan digests, quarantines,
  approval receipts and post-apply verification under immutable run IDs.
  Publish files atomically to new names with restricted permissions such as
  directories `0700` and files `0600` where the storage supports them.
  Permit private access only to the authorized operator and the future
  guarded writer. Back up and restore-test the archive alongside database
  backups.
- Capture dataset, release, asset name, source URL, approved redirect host
  and sanitized retrieval receipt, observed UTC retrieval time, provider
  revision or update time if supplied, byte size, SHA-256, publisher digest
  if available, applicable terms and review date, attribution and permitted
  use. Retain source row locator/hash, normalized definition version and
  tooling version for replay. Recheck validator-read bytes against archived
  bytes and stop on mismatch. Separate file integrity, authenticated
  provenance, rights approval and database acceptance. Do not infer any
  missing publisher time from the retrieval time or claim verification from
  a locally computed hash alone.
- In shared `source_artifacts`, keep the approved logical
  `player-artifact://registry/<sha256>` or `player-artifact://weekly/<sha256>`
  reference, safe provenance fields and null `provenance_notes`. The
  existing API role can read the shared table. Use public documented URLs
  and stable source metadata there. Keep resolved archive paths,
  signed URL parameters, private rights correspondence, raw source rows,
  internal review details and approval tokens out of export/API/log
  projections. Do not retain credentials in evidence. Link private
  statistics batch evidence to its immutable archive receipt and hashes.
- Retain evidence for accepted and superseded revisions while needed for
  audit and recovery, within the approved rights and retention policy.
  Quarantined research material stays separate with a reviewable retention
  limit. Hold forensic evidence after an uncertain operation. Escalate
  rights conflicts or retention exceptions for review before purging
  referenced evidence or accepting additional rows.

## Future guarded statistics import

1. **Dry-run by default.** Use reviewed archives and a fresh restricted
   baseline export. Validate official source routes, manifest receipts and
   raw values with the existing offline validator. Preserve the original
   research-only receipts as provenance. Require the separate, independently
   reviewed source-use decision for any real operation and bind its exact
   private scope to the plan. Import only complete 12-field
   recorded stats and preserve zeros alongside missing-data quarantine.
2. **Review the exact plan.** Bind the operation, target database, scope,
   selected rows, definition and policy versions, archive hashes, reviewed
   rights decision, and the relevant live identity/game/team/pointer
   baseline to a deterministic plan digest. Show first selections,
   retracted keys, before/after corrections (including provenance-only
   differences), unchanged rows and quarantines. Treat missing prior
   rows as coverage findings. Missing or older captures cannot silently
   overwrite or withdraw facts. Revalidate any proposed subset and issue
   a fresh plan and approval. Skip writes on an exact replay.
3. **Explicit acceptance.** Require an owner-approved exact plan and
   private stdin acknowledgement after review. Keep that acknowledgement
   out of command arguments and routine logs. It binds the review and does
   not replace authentication, provenance or the rights gate. Grant
   any future restricted writer access through a separately reviewed
   role change. Never use the API role for writes.
4. **Revalidate and commit atomically.** Verify archives and recompute the
   plan under the shared advisory transaction lock with a bounded wait.
   Invalidate review on changes to source bytes, rights, identity mappings,
   game context, current revision or pointer generation. In one
   transaction insert provenance, the immutable batch and revisions, and
   advance the current pointers. Leave history to the existing triggers.
   A retracted key can return only through a newly reviewed revision.
   Preserve the previous revision when accepting a correction.
5. **Verify and recover.** Record a durable private pending receipt before
   the write attempt. After commit, read a fresh restricted export and
   verify affected UUIDs, generations, values and unrelated scope.
   Reconcile batch and event identifiers through a separately authorized
   audit read, and finalize the private receipt only after verification.
   A known transaction failure preserves the old database state and
   keeps staged evidence for diagnosis. A lost acknowledgement, uncertain
   commit or failed verification stops further acceptance. Inspect the
   actual batch and event chain before retrying. A historical correction
   or rollback needs another reviewed plan. For a bad first selection,
   use the separately authorized retraction workflow and preserve history.
   [Team storage guards](../backend/ingestion/team_stats/storage.py),
   [schedule refresh guards](../backend/ingestion/refresh_policy.py),
   [existing recovery policy](interactive-nfl-update.md),
   [player retraction](player-statistics-schema-design.md#7-owner-authorized-retraction).

## Approval gates and next task

Approve the initial GSIS cohort policy and handling of unresolved identities.
Apply the approved private-use standard to the exact inputs and retention
scope. Approve the archive and attribution terms in each applicable source-use
record. Keep PFR snaps, participation storage,
production/public use and rights to third-party identifiers outside the first
slice. Approve isolated write testing, runtime permission changes, any real
identity admission, and guarded statistics acceptance as separate steps.

**Recommended next coding task for approval:** implement a read-only identity
admission planner that emits a deterministic cohort, quarantine reasons,
pinned evidence and baseline-bound review digest. Use synthetic fixtures and
the existing offline inputs and exporter. Defer identity writes and the
statistics importer until the policy and first review artifact are approved.
