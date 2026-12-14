# Player identity and recorded game statistics schema proposal

The six-table foundation is implemented by migration `0003_player_stats`. Future workflow decisions remain for owner review. The first slice stores recorded weekly
statistics with reviewed player identity and provenance. It supports a future
recorded-stat game log across team changes. Appearance-based research depends
on a separately approved evidence source and eligibility policy.

The design follows the [schedule models](../backend/app/models/schedule.py),
[team-stat models](../backend/app/models/team_stats.py),
[team-stat migration](../backend/alembic/versions/0002_team_stats.py) and
[guarded team-stat storage](../backend/ingestion/team_stats/storage.py). Source
and matching assumptions come from the [feasibility audit](player-stats-feasibility.md),
[offline validator](offline-player-stats-validator.md) and
[candidate preparation contract](player-candidate-preparation.md).

## 1. Tables and relationships

All fields below are required unless marked nullable. IDs are PostgreSQL UUIDs,
allocated once under the existing application UUID convention. Timestamps are
timestamptz, with server-recorded times for database events. Use explicit
restrictive foreign keys and no cascading deletes.

| Table | Fields and keys |
|---|---|
| `players` | `id` PK, `display_name` nullable text, `recorded_at`. Display names can repeat. |
| `player_identifiers` | `namespace` and `external_id` text composite PK, `player_id` FK to players, `source_artifact_id` FK to source_artifacts, `source_line`, `source_record_sha256`, `recorded_at`. Add UNIQUE `(namespace, external_id, player_id)` as the target for same-player revision FKs. Initial namespace is `gsis`, populated from the nflverse registry. |
| `player_stats_batches` | `id` PK, `kind` (IMPORT, ROLLBACK or RETRACT), `candidate_sha256` (operation fingerprint for rollback), `baseline_sha256`, `review_token` (review-plan digest), `evidence` JSONB object, `recorded_at`. Evidence binds the reviewed scope, archive digests and receipts, admission decision, and diff summary or rollback target. |
| `player_game_stat_revisions` | `id` PK, `player_id`, `game_id` FK to games, `team_id` FK to teams, `batch_id` FK to batches, `previous_revision_id` nullable, `identity_namespace`, `source_player_id`, `source_artifact_id` FK to source_artifacts, `source_line`, `source_record_sha256`, `content_sha256`, `definition_version`, `raw_source_record` JSONB object, `recorded_at`, and the metric columns below. UNIQUE `(id, player_id, game_id)` and `(batch_id, player_id, game_id)`. Composite FKs bind the predecessor to the same player/game and the source identifier to the mapped player. |
| `player_game_stats_accepted` | `(player_id, game_id)` PK, nullable `revision_id`, `batch_id` FK to batches, positive `generation`. Composite FK `(revision_id, player_id, game_id)` to the revision. |
| `player_game_stat_selection_events` | `(player_id, game_id, generation)` PK, `batch_id` FK to batches, `kind`, `actor` (session login), nullable `before_revision_id` and `after_revision_id`, `recorded_at`. Both revision FKs include the same player/game key. UNIQUE `(batch_id, player_id, game_id)`. INSERT goes from null to a revision, REPLACE changes the revision, and RETRACT clears the revision. Generation starts at 1 and continues across retraction. |

A player has many identifiers and many game revisions. A canonical game has
many players' revisions. Each revision has one historical team and one
statistics artifact. Each previously accepted player/game key retains one pointer row and a chain
of selection events. A null revision marks a retracted selection. The composite pointer and event FKs
bind revisions to the same player/game. Direct FKs also protect retracted pointer rows.

Season, season type, week and kickoff come from `games`. The opponent is the
other canonical participant. Keep the supplied context in archived source
evidence and the revision's raw row for audit, with one typed canonical game
reference. Historical team is revision data so a reviewed source team correction
can preserve both values. A trade naturally produces records for different
teams in different games with the same player UUID. The game log provides
observed team associations, without implying a complete roster or trade timeline.

| Group | Nullable signed PostgreSQL integer columns |
|---|---|
| Passing | `passing_yards`, `attempts`, `completions`, `passing_tds`, `passing_interceptions` |
| Rushing | `rushing_yards`, `carries`, `rushing_tds` |
| Receiving | `receiving_yards`, `receptions`, `targets`, `receiving_tds` |

Use no metric defaults. Yardage can be negative. Check count columns are
nonnegative and completions ≤ attempts and receptions ≤ targets when both
operands are known. Keep the existing all-twelve-known admission rule for v1
current selections. A partial source row stays in quarantine, with missing
fields preserved as null in validation. Nullable storage leaves room for a later
reviewed partial-data contract. A recorded zero remains zero. Combined rushing
and receiving TDs are derived only when both fields are known. Use one typed
set of metrics per revision. The raw JSON is audit evidence and archived bytes
are the authority for replay. Store raw source names and position there as
reported for the game.

Require nonblank namespace, external ID and any supplied display name, lowercase
64-character SHA-256 digests, source lines ≥ 2 for CSV inputs, and a recognized
stat definition version (proposed `nflverse_weekly_recorded_v1`). Reuse
`source_artifacts` for registry and statistics receipts, including byte hashes,
recorded/retrieved/provider timestamps when available, origin status, and
attribution. Bind revisions to the correct nflverse weekly-stat artifact and
identifier mappings to the approved registry artifact. Validate artifact kinds
and row bytes in admission, and enforce the supported provider and canonical
membership in database guards. A declared receipt remains declared unless the
existing verification criteria are satisfied.

## 2. Identity and admission rules

- Resolve the exact GSIS string via a unique registry entry and the canonical
  mapping. Preserve punctuation and leading zeros. Treat registry IDs as opaque
  text; the weekly feed's validated modern format is an input rule for that feed.
  A vetted new identity can receive one UUID and its initial mapping together
  under separate approval. Reuse that UUID on subsequent captures and serialize
  creation against concurrent imports.
- A provider namespace identifies the ID system, so another feed carrying GSIS
  uses the same namespace. Future independently reviewed IDs can use namespaces
  such as `pfr` with their own receipts. One external key maps to at most one
  player. Several external keys may map to the same player after review.
- Missing IDs, registry collisions, conflicting mappings and potential merge/split
  cases remain quarantined with evidence. Names serve display and search only.
  An unmapped trusted registry entry can be reviewed for creation. A missing or
  ambiguous source ID cannot enter accepted storage. Initial mappings are
  append-only. Identity reassignment and display-name maintenance need a
  separately reviewed procedure. Prior revisions must retain their original
  mapping evidence.
- Resolve exact canonical game by provider and source game ID, and team/opponent
  through `team_aliases`. Verify season, stage, week and both participants. The
  database checks membership and the expected supported source context at insert
  and selection. The guarded importer revalidates live aliases and identities
  against pinned inputs under the shared schedule lock. A later read must fail
  closed on inconsistent canonical context and surface a coverage issue. The API
  can use an owner-defined projection that checks source game/stage/week/team
  context against current games and aliases without exposing the private row.
  Use current canonical kickoff for chronology. The archive and pinned identity
  snapshot preserve the reviewed context even if schedule metadata changes.

## 3. Revision and acceptance workflow

1. Keep offline validation and prepare on pinned local bytes. A later exporter
   adapter uses the same restricted `nfl_api` read-only snapshot to export reviewed
   mappings and safe accepted-baseline fields, including the revision ID,
   generation, version, values and comparison hashes. An empty verified baseline
   differs from an unavailable one. Today the exporter stops for adapter review
   if the expected player schema appears. Existing provisional candidates and
   their prior-candidate comparisons cannot serve as acceptance plans.
2. For future review, produce sorted diffs keyed by canonical player/game.
   Canonical typed content hashes include player/game/team, definition version
   and all twelve named fields with explicit nulls. Compare provenance separately
   using stable source receipt facts, artifact digest, row hash and line. Keep
   provenance-only changes reviewable even when values match. Keep candidate
   hashing versioned and distinct from the current provisional content hash.
   Exclude volatile local paths, clocks and newly allocated revision IDs from
   content hashes. Bind the review digest to the pinned candidate, affected
   canonical context and current selection identities/generations. Classify
   first observation, changed values/context, provenance-only change and exact
   replay. Missing prior rows are coverage findings and never automatic removals.
3. In a later guarded transaction, verify archived inputs and eligibility/rights
   against the reviewed plan. Obtain the existing schedule advisory transaction
   lock `(202426, 1)` before reading the live baseline or locking pointer rows.
   Recompute the diff under lock and stop on stale approval or contradictory
   inputs. Write batch, provenance, revisions and pointers atomically. An exact
   replay is a no-op. Corrections, including reviewed provenance-only changes,
   append a revision linked to the current predecessor.
4. Follow the team-stat statement-level writer lock and row-level guard. Freeze
   the player/game key, require generation 1 for initial selection and exactly
   +1 thereafter, verify the prior pointer against the event chain head, and
   check that an IMPORT target belongs to the same batch and names the previous
   selection. A ROLLBACK target must be an earlier selected revision for that
   key, have no retraction event, and still pass the database identity and metric
   completeness checks. RETRACT requires the owner, an active pointer, and a
   reason and exact prior selection recorded in the batch. A trigger records the
   transition and database login. Batches, revisions and events reject UPDATE and DELETE. Pointers
   reject DELETE. The review digest binds the application plan; it is neither a
   runtime credential nor independent proof of source authority.

Synthetic example for one player/game, with all other fields unchanged:

| Generation | Stored revision | Receiving yards | Selection |
|---|---|---:|---|
| 1 | R1, artifact A, predecessor null | 38 | Initial import |
| 2 | R2, artifact B, predecessor R1 | 41 | Correction, current |

The current pointer selects R2. R1 remains stored, with events recording
null → R1 and R1 → R2. A separately reviewed rollback could append a third
event R2 → R1. Selection generations reflect local decisions, independently of
source publication or game finality.

## 4. Participation and missing records

Defer `player_game_participation_evidence` to a separately approved migration.
Proposed fields are UUID PK `id`; FKs `player_id`, `game_id`, `team_id`,
`source_artifact_id`; `source_line`, `source_record_sha256`, `source_evidence`
(attributed locator/detail), `status`, `recorded_at`, and nullable
`supersedes_evidence_id`. Check team membership and evidence provenance.
Use UNIQUE `(source_artifact_id, source_line)` for normalized single-assertion
rows and UNIQUE `(id, player_id, game_id)` for a same-key supersession FK.
Allow at most one successor per superseded assertion and require a previously
recorded assertion from the same evidence stream. Evidence is append-only and
can exist for a game with no statistic revision. Independently sourced conflicting
claims remain visible for review. Provider precedence, source-specific identifiers
and acceptable evidence types need approval before this table is implemented.

Use explicit statuses from the validator where applicable: `OFFENSE_CONFIRMED`,
`ST_ONLY_CONFIRMED`, `OTHER_UNIT_CONFIRMED`, `INACTIVE_REPORTED`,
`DNP_REPORTED`, `UNKNOWN`. Recognize generic `APPEARANCE_CONFIRMED` from
validated actions or other positive evidence that does not establish unit.
A DNP or inactive report establishes nonappearance only when accepted under a
reviewed, game-specific evidence contract. Missing rows, zero snaps and weekly
active roster reports leave status unknown by themselves. A bye requires separate
schedule and membership context. An offensive appearance can coexist with a
missing metric row. A supported played-zero case combines a recorded zero and
independent applicable appearance evidence. Positive participation alone cannot
supply a missing statistic. Statistics and evidence also have separate rights
and provenance gates.

For future offensive L5/L10, the proposed policy selects the latest N confirmed
eligible offensive appearances within the requested NFL season/stage and strictly
before the matchup kickoff, excluding the matchup and equal/later kickoffs.
Unknown chronology leaves a matchup window unavailable as appropriate. Select N
before dropping unknown metric values, with no backfill. Known zeroes qualify
under the same eligibility test as positive values. DNP/bye never contribute a
measurement. Report requested N, selected appearances, observed metrics, unknown
gaps, hits, pushes and the denominator. The proposed rate uses known observations
including pushes in the denominator, with pushes counted separately. Unknown
participation can change which games belong in the latest N. Mark incomplete
coverage and withhold a definitive appearance-based rate when eligibility cannot
be established. The first API can expose a recorded-stat log labeled accordingly.
Current values and earlier kickoff provide reconstructed history; publication and
completion before the cutoff require independent evidence.

## 5. Indexes and permissions

The pointer PK `(player_id, game_id)` supports fetching a player's current
rows and joining through `games.id` and the revision key. Use the existing
season/stage schedule index and sort the scoped player rows by kickoff descending
(nulls last) and game UUID as a stable tie-breaker. Add a game-leading
`(game_id, player_id)` pointer index for matchup lookups and canonical-context
checks. Add `player_identifiers(player_id)` for reverse lookup,
`player_game_stat_revisions(player_id, game_id)` for history and
`player_game_stat_revisions(source_artifact_id)` for provenance checks.
The revision and event batch-leading unique indexes support batch audit.
Use the selection event PK for history in generation order. Index deferred
evidence on `(player_id, game_id)`. Verify query plans on representative
synthetic volumes before adding denormalized season or kickoff indexes.

- `nfl_owner` retains NOLOGIN ownership. Run Alembic and approved ACL changes
  through the existing explicit administrator path.
- `nfl_api` gets SELECT only on an explicitly approved current-player projection
  and safe identity/baseline projections when required. Restrict exposed fields
  to approved IDs, labels, game context, typed metrics, generation and public
  provenance. Keep raw rows, archive paths, review data and selection history
  off player query surfaces. Existing schedule provenance ACLs already include
  table-wide SELECT on `source_artifacts`. Player references require a
  logical locator of the form `player-artifact://registry/<sha256>` or
  `player-artifact://weekly/<sha256>` and null `provenance_notes`. Shared
  artifact fields must contain only API-readable metadata. Keep private archive
  paths and receipts in owner-only batch evidence or the restricted archive.
  Real source admission must enforce these rules before inserting artifacts.
  The migration grants no runtime player access.
- Future `nfl_ingest` access uses the existing restricted role: explicit
  SELECT/INSERT on needed identity/batch/revision/pointer tables, updates only
  on pointer revision/batch/generation columns, and SELECT on events.
  Only owner-controlled triggers can append selection events. No runtime
  ownership, object creation, trigger disabling, DELETE or TRUNCATE. Revoke
  implicit PUBLIC access and direct EXECUTE on trigger functions. Qualify
  objects and fix the search path for any security-definer trigger. The current
  role provisioner rejects unlisted public tables/functions and reapplies ACLs;
  reconcile the inventory, grants and any new views in the approved migration
  work so re-provisioning stays safe. See [role provisioning](../backend/app/db/roles.py).

## 6. Migration, rollout and decisions for approval

Start with a forward-only additive migration after the current Alembic head.
Create empty player tables, indexes and constraints in dependency order, with
guarded acceptance and no data backfill. Test against an isolated PostgreSQL
database with synthetic rows, actual restricted roles and an upgrade from the
existing head. Exercise same-key FKs, stage/team mismatch, null/zero constraints,
immutable history, denied privileges, replay/stale generation and overlapping
schedule/pointer transactions. Check old schedule/team APIs and guard behavior.
Use bounded lock waits and transactional DDL. Deployment and runtime grants
require their own authorization.

An unsuccessful migration rolls back transactionally. After a successful
migration, application rollback can leave the additive schema in place. Drop
only empty player objects in an explicitly approved downgrade, in reverse
dependency order. Once history exists, preserve it and use forward fixes or
reviewed pointer rollback. A rollback requires a prior eligible revision. To remove an erroneous initial
fact from current selection, use the owner-only retraction below. Repairing a
mistaken identity mapping remains a separate approval.

Decisions requiring owner approval before implementation or activation:

1. Approve a procedure for correcting identity mappings and resolving
   conflicting same-game team assignments before accepting affected records.
2. Approve API projection fields and the real-artifact archival/admission procedure. Confirm dataset-specific rights for the
   intended storage, internal display and attribution. Existing manifests only
   declare research use. Unresolved snap/participation terms and incomplete
   coverage block appearance-based release.
3. Approve the later participation statuses, evidence precedence, offensive
   eligibility and denominator before computing appearance-based L5/L10 rates.
   The sparse weekly source and incomplete evidence cannot establish all
   appearances, nonappearances, or point-in-time publication.
4. Approve identity seeding, accepted-baseline export/prepare adapter and
   guarded import as later steps. An approved importer can consume the
   revalidated, canonicalized candidates after review. Then a read-only game-log
   API can return consistent scoped observations with provenance and holes.
   The dashboard can reuse the existing chart/log controls with one API
   observation contract and an explicit recorded-stat coverage label.

**Recommended next coding task for approval:** implement a restricted,
read-only canonical player identity and accepted-baseline exporter adapter.
Review its safe projection grants and test it against synthetic data before
authorizing identity seeding or import.

## 7. Owner-authorized retraction

Once there are accepted player records, an administrator with explicit owner
approval can retract a selection in one transaction under `SET LOCAL ROLE
nfl_owner`. Acquire the shared advisory transaction lock `(202426, 1)` before
reading or locking the selection. Insert a `RETRACT` batch with the reviewed
operation, baseline and review digests. Its evidence object must contain a
nonblank `reason`, the canonical `player_id` and `game_id`, and the expected
`revision_id` and `generation`. Update only the matching active pointer to
the new batch, null revision, and next generation. Check that exactly one
row changed before committing. The trigger independently checks the owner
role and the expected prior selection, and records what was withdrawn and
the session login. The rejected revision and previous events remain in history.
A later import requires a new revision. Rollback cannot restore a revision
that was explicitly withdrawn. A retracted pointer has no currently accepted
statistics. There is no runtime retraction endpoint or command.

## 8. Isolated PostgreSQL validation

From the repository root, using the existing project virtual environment:

```bash
docker run --rm -d --name nfl-player-schema-4ae9-test \
  --tmpfs /var/lib/postgresql/data -p 127.0.0.1:55479:5432 \
  -e POSTGRES_DB=nfl_research_test -e POSTGRES_PASSWORD=synthetic_schema_test_only \
  postgres:17-bookworm
docker exec nfl-player-schema-4ae9-test pg_isready -h 127.0.0.1 -U postgres -d nfl_research_test

env RUN_DATABASE_TESTS=1 APP_DB_HOST=127.0.0.1 APP_DB_PORT=55479 \
  APP_DB_NAME=nfl_research_test APP_DB_USER=postgres \
  APP_DB_PASSWORD=synthetic_schema_test_only \
  .venv/bin/pytest backend/tests/test_player_stats_schema.py \
  backend/tests/test_team_stats_security.py backend/tests/test_team_stats_api.py \
  backend/tests/test_health.py -q

docker stop nfl-player-schema-4ae9-test
```

Run the test command after the readiness probe reports that PostgreSQL is
accepting connections. The fixture provisions the test roles and applies
Alembic. The populated-upgrade test creates a uniquely named scratch database
inside the same disposable server, checks the migration from `0002_team_stats`
against synthetic accepted data, and removes that scratch database.
