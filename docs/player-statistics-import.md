# Guarded player-statistics importer

The default target is `nfl_research_test`, with synthetic evidence and a
dedicated test writer. A separate guarded path supports explicitly selected
`nfl_research_dev`. Development writer provisioning, real source use, and
any actual development import require separate owner approval.

## Disposable test workflow

From `backend/`, use a private workspace with directories mode 0700, files mode 0600, and
`umask 077`. Supply the private PostgreSQL
server IPv4 address and the server port observed in the synthetic test
deployment. A forwarded host port may differ from the server port. Set
`APP_DB_*` to the independent, restricted `nfl_api` connection to the same
disposable database before exporting.

```bash
../.venv/bin/python -m offline.player_identities --season 2026 \
  --output "$fixture/identities-v2.json"

inputs=(
  --stats "$fixture/stats.csv"
  --schedule "$fixture/schedule.csv"
  --players "$fixture/players.csv"
  --manifest "$fixture/manifest.json"
  --identities "$fixture/identities-v2.json"
)

../.venv/bin/python -m ingestion.player_stats prepare "${inputs[@]}" \
  --host "$TEST_DB_IP" --port 5432 --season 2026 \
  --manifest-sha256 "$MANIFEST_SHA256" --identity-sha256 "$IDENTITY_SHA256" \
  --output "$fixture/review.json"
```

The locally pinned version-1 manifest uses the offline validator's existing
receipts and adds `"environment": "synthetic_fixture"` for synthetic inputs.
This marker is an operator assertion, not proof of origin or a source-use
grant. The review binds the exact source bytes, manifest, v2 export and
seasons, endpoint, candidate cohort, and accepted-baseline digest. It
classifies first selections, corrections, unchanged records and quarantines.
The whole batch is blocked if any supplied row is quarantined or validation
finds a blocking integrity issue. Missing accepted rows are review findings
and cause no changes. Same metrics and team stay unchanged even when source
provenance differs. Review still exposes that difference. Numeric zeros and
negative yards are retained, and all twelve metrics must be present. Missing
participation stays unknown.

Both decision files require `version: 1`, `approved: true`, nonempty
`approver` and `reference`, and `valid_from` and `expires_at` in UTC
`YYYY-MM-DDTHH:MM:SSZ`. Their shared `binding` copies these exact fields
from the reviewed plan:

```text
target, review_sha256, cohort_sha256, manifest_sha256, identity_export_sha256,
canonical_snapshot_sha256, accepted_baseline_sha256
```

| Record | Additional required fields |
| --- | --- |
| `source-use.json` | `scope: "synthetic_player_statistics_import_and_retention"`, `archive_sha256` mapping every review archive filename to its SHA-256, `retain_full_weekly_rows: true`, and a nonempty `rights_basis` for the full raw rows and archived inputs. |
| `approval.json` | `scope: "player_stats_import"`, `one_time: true`, `source_use_sha256` of the exact source-use decision bytes, and `journal` set to the absolute canonical path of a new directory under the private workspace. Its validity window must fit inside the source-use window. |

Independently pin the exact approval file SHA-256. Only the designated
operator should hold the pins and writer credentials. The stdin token binds
the pinned approval and review. It does not authenticate the identity of the
approver by itself. Set `NFL_PLAYER_STATS_TEST_WRITER_URL` to an operator-held
`postgresql+psycopg` URL for the pinned test endpoint and role. Set
`NFL_PLAYER_STATS_TEST_API_PASSWORD` to the separate read-only credential.
Keep shell tracing disabled.

```bash
authority=(
  --review "$fixture/review.json"
  --source-use "$fixture/source-use.json"
  --approval "$fixture/approval.json"
  --approval-sha256 "$APPROVAL_SHA256"
  --journal "$fixture/import-journal"
)
token=$(../.venv/bin/python -m ingestion.player_stats token "${authority[@]}") &&
  printf '%s\n' "$token" |
  ../.venv/bin/python -m ingestion.player_stats apply "${authority[@]}" "${inputs[@]}"
unset token
```

Apply independently checks the API snapshot, then takes advisory transaction
lock `(202426, 1)` and checks the exact database, role, endpoint, revision,
and live v2 baseline. Under the lock it replays the original inputs and
rechecks all required approvals. It creates and fsyncs `pending.json` before DML,
writes one immutable batch, source receipts and revisions, and advances the
accepted selections atomically. Trigger-generated events are checked before
commit and read again afterward. The independent API login verifies the
entire scoped v2 export with only the planned pointer changes. Success
writes `verified.json`. An entirely unchanged cohort writes verification
receipts without creating a database batch.

The pending receipt consumes the approved journal path. After a known
rollback, preserve it, confirm the batch ID is absent, refresh or confirm the
baseline, and require new approval and a fresh journal. After a connection
failure near commit or failed verification, stop and query the batch,
revisions, and events by the pending receipt's batch UUID using an authorized
audit connection. Compare current generations and selected revision IDs
against a fresh API export before authorizing any retry. The batch ID is
deterministic for the review. A committed review also changes the baseline.
Import supplies no retraction or historical rollback command. Use the
separately approved owner workflow when correcting a mistaken selection.

## Database privileges

In disposable PostgreSQL, install the existing v2 read projections, then
run [selection.sql](../backend/ingestion/player_stats/selection.sql) as
`nfl_owner` inside a transaction. It provides the import-only publication
function. The existing selection trigger takes a game row lock, validates
the revision, batch kind, and predecessor, and advances generation history.
The function preserves those checks and the audit records the actual
login. It gives the writer neither game UPDATE privileges nor direct
pointer DML. The function rejects null revisions and non-import batches.

Create a dedicated, non-owner role with `NOLOGIN NOINHERIT NOSUPERUSER
NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 1`,
no memberships, and `CONNECT` on the intended database. Run
[writer-grants.sql](../backend/ingestion/player_stats/writer-grants.sql)
as `nfl_owner`, with psql variable `writer` set to the intended role.
The grant file scopes source-artifact and batch reads, baseline and audit
reads, artifact/batch/revision inserts, and function execution. Verify
effective grants, including privileges inherited through `PUBLIC`, before
enabling the short-lived login. There is no identity mutation, history
rewrite, owner retraction, game mutation, direct audit insertion, or
pointer-table DML grant. The SQL constraints enforce structural validity.
The credential holder could still submit structurally valid unapproved
imports through the granted inserts and function. Approval and byte-level
replay are enforced by the operator workflow, so the credential remains
operator-only.

## Private archive and backup rehearsal

Keep exact source captures, manifest, source receipts, documented provenance,
the reviewed v2 export and plan, owner records, and journals outside git and
API mounts. Use immutable run IDs and SHA-256-addressed source bytes, with
retention and backup access matching the source-use decision. The shared
artifact table stores a logical locator, hash, byte count and approved public
receipt metadata. Private rights evidence and archive paths are kept in the
private archive. The raw weekly row remains in the restricted revision
table. A hash verifies integrity and does not establish rights or origin.

Before a separately approved development rollout, close the writer window
and coordinate other writers for a consistent database and archive
checkpoint. Through the private Compose transport, take a custom-format
dump with an authorized backup login. Keep credentials in a private password
file or operator credential mechanism. With the approved relay socket
selected via `PGHOST` and the approved endpoint and database independently
verified, use:

```bash
pg_dump --format=custom --dbname=nfl_research_dev --file="$private_backup/database.dump"
pg_restore --list "$private_backup/database.dump" > "$private_backup/database.contents"
sha256sum "$private_backup/database.dump" > "$private_backup/database.dump.sha256"
```

Separately preserve the roles and ACL inventory, the private artifact
archive and its digest inventory. Store any protected role backup under
the same restricted access. Restore only into a newly created disposable
cluster with the reviewed role names and no live credentials. Confirm its
endpoint before running:

```bash
pg_restore --exit-on-error --single-transaction \
  --dbname=nfl_player_stats_restore_test "$private_backup/database.dump"
```

Verify the Alembic revision, effective grants, v2 snapshot, revision and
selection-event counts and chains, and reference-to-archive hashes. Confirm
the read-only API can read restored selections with its disposable
credential. Recovery of an existing database requires separate approval.

## Cohort-scoped preparation

Use a reviewed, nonempty JSON array of unique exact GSIS strings. Pin the
allowlist's original byte hash independently. From `backend/`, prepare
against the full parent file and its original manifest.

```bash
../.venv/bin/python -m ingestion.player_stats prepare \
  --target nfl_research_dev --host "$DEV_DB_IP" --port 5432 --season "$SEASON" \
  --stats "$WEEKLY_CSV" --schedule "$SCHEDULE_CSV" --manifest "$MANIFEST" \
  --manifest-sha256 "$MANIFEST_SHA256" --identities "$V2_EXPORT" \
  --identity-sha256 "$IDENTITY_SHA256" --weekly-only \
  --allowlist "$REVIEWED_ALLOWLIST" --allowlist-sha256 "$ALLOWLIST_SHA256" \
  --output "$PRIVATE_REVIEW"
```

`--weekly-only` requires the allowlist and omits the registry input. The
accepted v2 export still has to map every selected GSIS key to exactly one
canonical player UUID. A scoped registry-backed review can supply
`--players` instead. Without an allowlist, the existing full-source registry
workflow applies. A scoped development review may use an original research
manifest without an environment marker. The review records the explicitly
selected development target while preserving the manifest bytes and research
receipts.

The validator checks the entire file before filtering. File hash, CSV
structure, schedule integrity and source receipt failures block the review.
A selected-row problem or invalid selected identity mapping blocks apply.
Excluded rows are reported separately with source locators and any row-level
findings. Each selected candidate carries its original parent file and row
hashes, row locator, manifest and allowlist digests, canonical player and
game UUIDs, and historical team. The review compares selected rows with the
accepted baseline and reports new, corrected, unchanged, and quarantined
rows, plus any selected GSIS key missing a mapping or source observation.
The complete plan, including exclusions, is covered by the review digest.

For a cohort review, add `allowlist_sha256` to the shared approval binding
in every record and include the allowlist in the exact archive hash map.
The source-use decision must still cover the full parent capture and complete
raw rows. On apply, supply the same allowlist file, hash, and evidence mode
along with the original pinned inputs. The importer replays the whole review
under the lock and checks both live baselines before any write.

## Development target and approval records

Use `--target nfl_research_dev` on **prepare, token, and apply**. Development
apply requires `--compose-transport`. The shared private relay verifies the
unique healthy, non-one-off `db` and `api` services of `nfl-research-dev`
on its database network. The reviewed PostgreSQL endpoint is the database
container's private IPv4 and TCP port 5432. Both PostgreSQL sessions verify
the actual server address, port, database, current and session roles, and
Alembic revision `0004_player_identity_sources`. The expected roles are
`nfl_player_stats_dev_writer` and `nfl_api`. The relay uses a temporary
private Unix socket and passes raw PostgreSQL traffic through the API
container. No PostgreSQL port mapping or host networking is required.

Use `"environment": "development"` in a manifest for an approved real-data
review. The development target also accepts the `synthetic_fixture` marker
for disposable testing of this contract. The test target continues to require
`synthetic_fixture`. The marker records the operator's declaration. The
owner must review the exact inputs under the
[approved private-use policy](player-identity-admission-policy.md#approved-private-use-for-the-first-2024-cohort).
Preserve the original research-only receipts as provenance.

For development, all three version-1 records have `approved: true`, a
nonempty `approver` and `reference`, and UTC `valid_from` and `expires_at`.
Their identical `binding` contains the seven fields listed in the disposable
workflow above, plus `archive_sha256` (the exact filename-to-hash map from
`review.archives`) and `journal` (the absolute canonical new journal path
under an operator-private directory). The reviewed target includes the
database, Compose project and service, endpoint, revision, writer and verifier.
The canonical digest includes the v2 identity mappings, season game context
and selected statistics. The separate accepted-baseline digest binds the
current selected statistics for the reviewed seasons.

| Decision | Required fields beyond the shared binding |
| --- | --- |
| Source-use and retention | `scope: "development_player_statistics_import_and_retention"`, `archive_sha256` equal to the same map in the binding, `retain_full_weekly_rows: true`, and nonempty `rights_basis` covering every archived input and retention of exact raw weekly rows. |
| Writer provisioning | `scope: "player_statistics_development_writer_provisioning"` and `accepts_direct_import_inserts: true`. The owner acknowledges the database privilege boundary described above. |
| One-time import | `scope: "player_stats_import"`, `one_time: true`, `journal` equal to the binding path, and `source_use_sha256` and `provisioning_sha256` equal to the hashes of the two exact decision files. |

Pin the one-time approval hash independently through the owner-controlled
channel. It transitively pins the other two records. All three must be
currently valid. The import window must fit entirely inside both the
source-use and provisioning windows. Identity admission approvals have
different scopes and confer no statistics authority. Each changed artifact,
review, baseline, endpoint, or consumed journal requires a fresh decision
set before importing.

## Disposable verification

Run `pytest backend/tests/test_player_stats_import.py -q` from the repository
root. For both PostgreSQL cases, set `RUN_DATABASE_TESTS=1` and point all
`APP_DB_*` settings at a fresh, disposable PostgreSQL cluster starting with
`nfl_research_test`. Set `RUN_DISPOSABLE_PLAYER_STATS_DEV_TESTS=1` to enable
the development contract test. The fixture creates a second database named
`nfl_research_dev` in that cluster and fails if the name already exists.
Each case seeds only synthetic data. Use a private disposable network or
Unix-socket relay. The development test simulates the Compose service
metadata. Set `PLAYER_STATS_TEST_RELAY_CONTAINER` to a disposable
Python-capable container on the test database network to exercise the
shared relay implementation.

## Future development rollout

1. Record the applicable published license or other documented basis for
   each exact artifact and use in the separate statistics source-use
   decision. Include complete raw rows, matching and exact identifiers,
   derived metrics, archive and backup retention, and applicable upstream
   restrictions. Record the owner's acceptance of residual uncertainty where
   supported, and keep unresolved rights explicit. Document freshness or
   supersession evidence for corrections. Verify the schedule route before
   binding the archive. Confirm canonical identities exist for the cohort.
   [Pinned schedule finding](schedule-data-contract.md#pinned-2024-player-cohort-schedule).
2. Take the database and archive checkpoint and perform the disposable
   restore described above. Record the matching revision, role and effective
   ACL inventory, v2 snapshot, player revision and event chains, and archive
   digests. Record the schedule and accepted team-statistics fingerprints
   and counts for comparison after the import. Confirm the restored API
   login can read its approved projections. Resolve any mismatch before
   requesting writer activation.
3. Run the read-only target check with the development API credential
   `NFL_PLAYER_STATS_DEV_API_PASSWORD`, then export the fresh baseline
   through the existing restricted API service. From `backend/`, set
   `umask 077` first and
   capture the export to a new file in the private workspace.

   ```bash
   ../.venv/bin/python -m ingestion.player_stats verify-dev --host "$DEV_DB_IP"
   docker compose -p nfl-research-dev exec -T api \
     python -m offline.player_identities --season "$SEASON" --output - \
     > "$private_review/identities-v2.json"
   ../.venv/bin/python -m ingestion.player_stats prepare --target nfl_research_dev \
     "${inputs[@]}" --host "$DEV_DB_IP" --port 5432 --season "$SEASON" \
     --manifest-sha256 "$MANIFEST_SHA256" --identity-sha256 "$IDENTITY_SHA256" \
     --output "$private_review/review.json"
   ```

   Point `inputs` at the exact private captures and new export. Review the
   candidates, all missing/quarantined rows, predecessor generations and
   any changed metrics. Obtain the three development decisions over the
   same review and new journal path.
4. In the separately authorized provisioning window, create only
   `nfl_player_stats_dev_writer` with the role attributes in **Database
   privileges**, including `CONNECTION LIMIT 1`. Check the expected
   ownership and body of the publication function before installing
   `selection.sql` as `nfl_owner` in a transaction. Install
   `writer-grants.sql` with `writer=nfl_player_stats_dev_writer`. Reconcile
   the function with the role provisioner's fail-closed public-function
   inventory before any later run of that provisioner. Verify effective
   table, column, schema and function privileges, including `PUBLIC` and the
   read-only verifier. Confirm the writer cannot modify identities, schedule,
   team statistics, accepted pointers or audit history directly. Enable
   one operator-only, distinct SCRAM login with expiration at or before the
   provisioning deadline. Supply `NFL_PLAYER_STATS_DEV_WRITER_URL` and
   `NFL_PLAYER_STATS_DEV_API_PASSWORD` through the private operator credential
   mechanism with shell tracing disabled.
5. Use the disposable workflow's `authority` arguments with the development
   files, append `--target nfl_research_dev --provisioning "$private_review/provisioning.json"`
   to both commands, and add `--compose-transport` to apply. Generate the
   token from the independently pinned approval. Submit it once on stdin
   with the exact reviewed inputs. Preserve the pending and verified
   receipts. If verification is uncertain, stop and reconcile the batch
   before any retry.
6. Close the writer session immediately after the attempt. Disable login,
   clear its password, terminate any remaining sessions for the dedicated
   writer, and revoke the approved temporary grants and CONNECT. Confirm
   there are no sessions or residual writer privileges, including those from
   `PUBLIC`. Archive the decision set, inputs and journal according to the
   source-use record. Compare the post-commit read-only v2 export, selection
   events and schedule/team fingerprints against the reviewed expectations.
7. Query `GET /api/players/{player_id}/games?season={season}&season_type={stage}`
   using an approved canonical UUID. Check game IDs, historical team,
   selection generations, corrected values, explicit zeros, missing
   observations and stage filters against the verified selections. In Player
   Research, select that player and confirm the same games and values in the
   log and chart. Confirm no raw rows or private archive data are exposed.
   Record the results before requesting any additional import.

See the [source integrity policy](player-identity-admission-policy.md) and
[guarded team-statistics ingestion](team-stats-ingestion.md).
