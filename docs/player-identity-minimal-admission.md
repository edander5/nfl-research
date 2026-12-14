# Minimal player identity admission proposal v2

The original direct-schedule proposal and digests below are historical.
Use the [official schedule decision and current pins](decisions.md#official-schedule-pin-for-the-first-2024-identity-cohort)
for future admission review. The UUID-only contract still applies.

**Deployment status: BLOCKED.** The 0004 schema supports UUID and GSIS-only
identity storage with required provenance. The current guarded writer copies
the weekly display name into both PostgreSQL and the private journal, and its
target, login, approval and verification guards are restricted to the
disposable test database. A reviewed writer change and owner decisions are
required before development admission.

## Identity record and evidence

| Storage | Minimum for the proposed workflow |
| --- | --- |
| `players` | Application-generated UUIDv4 in `id`, with the existing server default for `recorded_at`. Omit nullable `display_name`. |
| `player_identifiers` | Exact `(gsis, external_id)` key, player UUID, weekly source artifact ID, CSV record ordinal and original row SHA-256, `source_type = 'weekly'`, review, manifest and approval SHA-256 values, and the existing server default for `recorded_at`. |
| `source_artifacts` | One reviewed weekly artifact receipt for this cohort with its UUID, nflverse provider, logical locator, original SHA-256, byte size, source URL, license URL and attribution. |
| Operation journal | Reviewed bindings, allocated UUIDs and exact GSIS keys, artifact receipts, row locators and hashes, and post-commit verification receipt. Omit source labels and positions. |
| Private review archive | Keep the original allowlist, source receipts, exact file and row evidence, original reports and canonical baseline. Durable archive use requires a separate rights decision covering the actual stored bytes. |

The primary key and foreign keys bind the exact source identifier to the
stable UUID. Names and positions never determine the join, and player
projection v2 exports the mapping without a display name. `position` and
`position_group` already stay out of the player insert. The proposed writer
also omits `player_display_name` from the player insert and journal. The short
label and historical game/team context stay in private review evidence.
Preserve exact text, including the leading zeros and hyphen.
[Schema](../backend/alembic/versions/0003_player_stats.py),
[0004 provenance constraints](../backend/alembic/versions/0004_player_identity_sources.py),
[projection SQL](../backend/offline/player_read_projections.sql),
[current writer](../backend/offline/player_identity_apply.py).

Keep the existing reviewed evidence requirements for these 12 keys.
The four metadata consistency checks, two distinct complete canonical games,
exact key checks and selected-row quarantine rules still apply. This preserves
their ability to catch inconsistent labels or contradictory context. Consistent
upstream errors and registry-only duplicates can escape the weekly-only review.
Canonical schedule agreement confirms game and team context. Player-to-game
association still comes from the weekly stats source.

The original cohort review digest remains
`5c80b633c11ceb204498d95bf006d81200c9c1f74e499574d7807484d937dff4`.
Proposal v2 independently binds the new **write contract** to that review
and the original source and baseline pins. Its digest is a design identifier.
The future development writer must verify both bindings, alongside the exact
owner approval envelope, before issuing any writes. If a future proposal
removes metadata from evidence collection or changes eligibility, it must carry
a new version and a newly replayed cohort review digest before owner approval.

Proposal SHA-256 `68f05f864346ff7bcdca1840c7b16134f92b14b377ea959a4ce8e5b897828b60`, computed with the exporter's canonical
JSON fingerprint over the object below.

```json
{
  "allowlist_sha256": "6b9ad35bd3582bb3da842e624f0445be22554fcce2661bd042152a0bb231e8ac",
  "canonical_snapshot_sha256": "17125797dc9ab8f4aec9946b30b354edf5ce33e078a9b51eb72e2a7fb012b4f4",
  "cohort_size": 12,
  "database": "nfl_research_dev",
  "durable_source_identity_fields": [
    "player_id"
  ],
  "evidence_contract": "preserve_original_review_and_replay",
  "identity_evidence_mode": "weekly_only",
  "identity_export_sha256": "86b99cb5e402bfeb236f9e03b32563601b76569ba61e421d55931ca74918b239",
  "journal_contains_source_labels_or_positions": false,
  "manifest_sha256": "77e9410a9906c4f10636ddf067ecfb34e5e966263819eed7db634568305523ee",
  "operation": "player_identity_admission",
  "player_insert_columns": [
    "id"
  ],
  "review_sha256": "5c80b633c11ceb204498d95bf006d81200c9c1f74e499574d7807484d937dff4",
  "schedule_source_sha256": "66f7a71b12eeb8da8a5c332cfadb245da693aa66e2064fba734983dc41e68fd5",
  "schema_revision": "0004_player_identity_sources",
  "seasons": [
    2024
  ],
  "version": 2,
  "weekly_source_sha256": "3ddc45a84f759aa348ce465ae001752c530575455717657cdfe1f8abfcdb4759",
  "writer_role": "nfl_identity_dev_writer"
}
```

## Published rights and remaining permission

Apply the [approved private-use standard](player-identity-admission-policy.md#approved-private-use-for-the-first-2024-cohort)
when documenting a sufficient basis for the uses below. An applicable
published grant may supply that basis without a separate upstream letter.
The [pinned schedule finding](schedule-data-contract.md#pinned-2024-player-cohort-schedule)
addresses the schedule capture separately.

- **Exact GSIS key.** The 2024 weekly release derives `player_id` from
  playstats `gsis_player_id`. nflreadr identifies GSIS as an NFL identifier. nflverse
  publishes a CC BY 4.0 release policy. That supports private reproduction
  and matching to the extent nflverse holds the relevant rights. The
  published material does not establish the upstream permission chain
  for durable GSIS use in this capture. Obtain a documented sufficient
  basis for that use or defer admission. [Weekly asset](https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_2024.csv),
  [aggregation source](https://github.com/nflverse/nflfastR/blob/master/R/calculate_stats.R),
  [registry source scope](https://github.com/nflverse/nflreadr/blob/main/R/load_players.R).
- **Provenance.** UUIDs, locations within the reviewed CSV, and hashes
  are generated locally. The receipt preserves publisher attribution,
  source URL, license URL, file size and digest. CC BY 4.0 covers only
  rights the licensor can grant. The reviewed NFL.com terms govern its
  covered services and supply no permission chain for the upstream feed
  behind this asset. [nflverse release policy](https://github.com/nflverse#licensing),
  [repository license](https://github.com/nflverse/nflverse-data/blob/main/LICENSE.md),
  [license legal code](https://creativecommons.org/licenses/by/4.0/legalcode),
  [NFL terms](https://www.nfl.com/legal/terms/).
- **Private evidence.** Rights must cover processing the 11 review fields
  and retaining the exact approved archive materials, including the full
  weekly CSV and schedule capture if they remain replay inputs. This
  includes registry-derived display name, position and position group.
  The current receipts specify research-only use. An owner decision must
  cite the permission or other sufficient basis for the private
  admission, matching and retention scopes. If that basis excludes
  any required review field or raw archive bytes, bring back a newly
  versioned evidence proposal with replacement audit safeguards and
  a new cohort digest. [Exact field lineage and alternatives](player-identity-cohort-readiness.md#field-level-rights-review).

## Minimum development writer provisioning

This procedure is for a separately approved operator change after the writer
implementation passes disposable PostgreSQL tests. It changes grants only.
Keep the test writer and development target guards distinct. Pin the reviewed
code revision, target database and endpoint, role, proposal and cohort review.
Run the role and grants in one transaction against `nfl_research_dev`,
using the role administrator for role creation and the authorized object
owner for schema/object grants. Confirm 0004, endpoint, expected owner and
absence of the proposed role first. The following is a provisioning draft.

```sql
CREATE ROLE nfl_identity_dev_writer NOLOGIN NOINHERIT NOSUPERUSER
    NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 1;
GRANT CONNECT ON DATABASE nfl_research_dev TO nfl_identity_dev_writer;
GRANT USAGE ON SCHEMA public TO nfl_identity_dev_writer;
GRANT SELECT (id, code, name) ON public.teams TO nfl_identity_dev_writer;
GRANT SELECT (provider, source_team_code, team_id)
    ON public.team_aliases TO nfl_identity_dev_writer;
GRANT SELECT (id, provider, source_game_id, season, season_type, week,
    home_team_id, away_team_id, scheduled_kickoff_utc, status,
    source_artifact_id, source_record_sha256, external_ids)
    ON public.games TO nfl_identity_dev_writer;
GRANT SELECT ON public.player_identity_export_v1, public.player_accepted_export_v1
    TO nfl_identity_dev_writer;
GRANT SELECT (id, provider, artifact_path, sha256, provenance_notes)
    ON public.source_artifacts TO nfl_identity_dev_writer;
GRANT EXECUTE ON FUNCTION public.player_stats_check_artifact(uuid, text)
    TO nfl_identity_dev_writer;
GRANT INSERT (id, provider, artifact_path, sha256, byte_size,
    documented_source_url, license_url, attribution)
    ON public.source_artifacts TO nfl_identity_dev_writer;
GRANT INSERT (id) ON public.players TO nfl_identity_dev_writer;
GRANT INSERT (namespace, external_id, player_id, source_artifact_id,
    source_line, source_record_sha256, source_type, review_sha256,
    manifest_sha256, approval_sha256)
    ON public.player_identifiers TO nfl_identity_dev_writer;
```

Before activation, verify effective privileges, including grants inherited
through PUBLIC, and verify role attributes, zero memberships and zero owned
objects. Confirm there is no effective INSERT on `players.display_name`,
no broader writes, no player-statistics mutation rights, and no runtime role
changes. Limit network access to the approved private route. Direct INSERT
grants do not enforce the allowlist or the token inside PostgreSQL. Use a
dedicated operator-held short-lived credential, with LOGIN enabled only for
the separately authorized operation. If direct grants are unacceptable,
return for approval of a database-enforced operation boundary before
provisioning. Close the writer session after use, set NOLOGIN and remove the
temporary grants and credential under the same approved lifecycle. Keep the
independent `nfl_api` verification connection.

Before apply, the development writer must fail closed on wrong target,
role, mode, approval, expired window or changed evidence. Preserve lock
`(202426, 1)`, live baseline comparison, full planner replay, exact
12-key eligibility, atomic writes and fsynced private pending receipt.
Verify the new mappings via a fresh restricted v2 export, with all other
baseline content unchanged. Test UUID-only insertion and metadata-free
journal output in disposable PostgreSQL. After an uncertain result, close
the write window and reconcile the journal and actual mappings before
considering a new approval. [Existing guard and recovery runbook](player-identity-admission-apply.md).

## Owner records required

The following specifies the fields for four owner decisions. Record each
decision independently with approver, UTC decision time, explicit decision
and evidence reference. Every record must identify the target database, the
proposal digest, original cohort review digest and allowlist SHA-256. These
requirements are for a future development contract. The current test approval
format remains specific to the disposable writer.

| Required decision | Additional fields the owner must record |
| --- | --- |
| Weekly-only policy | Scope `weekly_only_identity_admission`, exact 12-key allowlist, 2024 season, pinned manifest and baseline, two distinct complete canonical games per key, four metadata agreement checks, zero selected quarantine, and explicit acceptance of single-source identity risk. |
| Source-field rights | Scope `private_weekly_identity_admission_and_retention`, manifest and exact artifact SHA-256 values, `player_id` as the only durable source identity value in PostgreSQL, required receipt and row provenance, and the exact review field list below. Record permitted uses, permission or other documented basis, upstream limitations, archive files and retention scope, and attribution requirements. |
| Development writer provisioning | Operation `player_identity_writer_provisioning`, approved logical endpoint, expected migration, exact implementation and privilege procedure revisions, role name, approved operator, effective grant allowlist, direct-insert boundary decision, verification method, credential window and deprovisioning authority. |
| One-time admission | Operation `player_identity_admission`, explicit approval to insert exactly 12 new mappings once, code revision, pinned baseline export and snapshot digests, manifest and allowlist hashes, intended role and endpoint, time window, exact hashes of the other three owner records, guarded apply and verification procedure, and immutable journal location. |

The source-rights record review fields are `player_id`, `player_name`,
`player_display_name`, `position`, `position_group`, `season`,
`season_type`, `week`, `game_id`, `team`, and `opponent_team`.
The operator independently pins exact owner-record bytes. The development
approval envelope and confirmation token must bind those hashes, the
proposal and review digests, and the target. The writer stores the
envelope SHA-256 in the existing `approval_sha256` column.

## Verification

The healthy development database identified itself as `nfl_research_dev` at
`0004_player_identity_sources` through the restricted `nfl_api` connection.
Read-only catalog checks verified that `display_name` is nullable, identifier
key and provenance constraints are validated, and both the provenance and
immutability triggers are enabled. The fresh restricted 2024 v2 export
reproduced the pinned file SHA-256 in proposal v2. The current planner replay
and existing cohort digest verify the evidence path. The current apply
implementation still requires a display name and rejects the development
target. Compatibility of the proposed writer's actual INSERT and journal
still requires disposable verification after implementation. The focused
suite passed 59 tests. Four PostgreSQL write tests were skipped because
their fixtures provision and migrate an isolated database.

## Next action

Approve the UUID-only development writer retrofit and disposable verification
as a bounded implementation task. Resolve and record source rights before
provisioning. The one-time admission remains a separate decision.
