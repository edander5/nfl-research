# Guarded player identity admission

The apply command supports `nfl_research_test` with
`nfl_identity_test_writer` and the explicitly selected development target
`nfl_research_dev` with `nfl_identity_dev_writer`. Tests use synthetic
fixtures in disposable PostgreSQL. Both modes write UUID-only player rows.
Revision `0004_player_identity_sources` supplies identifier provenance.

## Prepare, review and approve in disposable PostgreSQL

From `backend/`, use a private directory containing synthetic fixture files
and a fresh version-2 SELECT-only export from disposable PostgreSQL. The
capitalized shell variables are independently reviewed SHA-256 pins.

```bash
umask 077
../.venv/bin/python -m offline.player_identities --season 2026 --output "$fixture/identities-v2.json"
../.venv/bin/python -m offline.player_admission \
  --stats "$fixture/stats.csv" --schedule "$fixture/schedule.csv" \
  --players "$fixture/players.csv" --registry-source-sha256 "$ORIGINAL_REGISTRY_SHA256" \
  --manifest "$fixture/manifest.json" --manifest-sha256 "$MANIFEST_SHA256" \
  --identities "$fixture/identities-v2.json" --identity-sha256 "$IDENTITY_SHA256" \
  --allowlist "$fixture/allowlist.json" --season 2026 --output-dir "$fixture/review"
```

The operator reviews both reports and all pinned inputs. Every selected
identity must be new and unambiguous, and selected weekly rows must be clear
of quarantine. The operator then records the exact review digest, version-2 write
proposal digest, and separate policy and source-rights decisions in a private
`approval.json`. Compute the disposable write proposal digest from `backend/`.

```bash
../.venv/bin/python -c 'import json, sys; from offline.player_identity_apply import fingerprint, write_proposal; print(fingerprint(write_proposal(json.load(sys.stdin))))' < "$fixture/review/plan.json"
```

```json
{
  "version": 2,
  "operation": "player_identity_admission",
  "database": "nfl_research_test",
  "review_sha256": "REVIEW_SHA256",
  "write_proposal_sha256": "WRITE_PROPOSAL_SHA256",
  "policy": {
    "approved": true,
    "scope": "registry_extract_identity_admission",
    "reference": "Reference to the explicit policy approval"
  },
  "source_rights": {
    "approved": true,
    "scope": "private_identity_admission_and_retention",
    "manifest_sha256": "MANIFEST_SHA256",
    "reference": "Reference to the decision covering these exact inputs"
  }
}
```

Pin the approval's exact file hash through the trusted operator. The writer
derives the proposal from the review, target and UUID-only write contract,
checks the approval's proposal digest, and binds both digests into the
confirmation token. Version-1 approvals require a new operator review.

For a weekly-only plan, replace both `--players` and
`--registry-source-sha256` with `--weekly-only` in the prepare and apply
commands. Set the policy scope to `weekly_only_identity_admission` and the
source-rights scope to `private_weekly_identity_admission_and_retention`.
Keep the exact manifest pin and add this `fields` array under
`source_rights` in the approval record.

```json
[
  "player_id", "player_name", "player_display_name", "position",
  "position_group", "season", "season_type", "week", "game_id",
  "team", "opponent_team"
]
```

The reference must cover private identity admission and retention of the
listed fields from the pinned weekly capture and every archived input. Under
the [approved private-use policy](player-identity-admission-policy.md#approved-private-use-for-the-first-2024-cohort),
an applicable published license and recorded owner acceptance of residual
uncertainty can support the scoped decision. Record the limits of that basis,
including unresolved registry or upstream rights. The planner's research receipt
and the proposed weekly-only policy exception require separate approval
records before apply.

## Apply and verify in disposable PostgreSQL

Configure `NFL_IDENTITY_TEST_WRITER_URL` with the dedicated disposable writer
connection and `NFL_IDENTITY_TEST_API_PASSWORD` with the API login password
for the same PostgreSQL endpoint. The exporter above uses the existing
`APP_DB_*` runtime settings for `nfl_api`. Avoid shell tracing.

```bash
token=$(../.venv/bin/python -m offline.player_identity_apply token \
  --review "$fixture/review/plan.json" --approval "$fixture/approval.json" \
  --approval-sha256 "$APPROVAL_SHA256")

printf '%s\n' "$token" | ../.venv/bin/python -m offline.player_identity_apply apply \
  --review "$fixture/review/plan.json" --approval "$fixture/approval.json" \
  --approval-sha256 "$APPROVAL_SHA256" \
  --stats "$fixture/stats.csv" --schedule "$fixture/schedule.csv" \
  --players "$fixture/players.csv" --registry-source-sha256 "$ORIGINAL_REGISTRY_SHA256" \
  --manifest "$fixture/manifest.json" --identities "$fixture/identities-v2.json" \
  --allowlist "$fixture/allowlist.json" --journal "$fixture/admission-attempt"
unset token
```

The writer takes the shared transaction advisory lock `(202426, 1)`, checks
the live canonical snapshot, and recomputes the pinned plan under the lock.
It allocates UUIDv4s and saves and syncs a private pending receipt before
inserting the safe logical source artifact, players, and exact GSIS mappings
in one transaction. Each identifier references the original source record
hash and locator. A weekly identifier anchors to its first corroborating row
in the planner's source-file and record order. The private plan retains every
corroborating row. The receipt binds the review and artifact hashes to the
mappings and records the write proposal digest. The database uniqueness
constraint backs up the application check. Player display names remain
NULL in both modes. Pending and verified receipts omit source names,
positions and position groups. The original evidence stays in its private
archive, and historical team evidence stays on game records.

After commit, a fresh read-only repeatable-read export via `nfl_api` must
equal the reviewed snapshot plus the intended mappings. Success writes
`verified.json`. A pending receipt without a verified receipt requires
operator reconciliation through the read-only exporter. Preserve the
pending receipt. After confirmed rollback, a new journal can be used for a
retry if the baseline and review still match. A committed plan becomes stale
and an already-mapped key is rejected even with a fresh review.

## Permission boundary

The test fixture exercises a separate unprivileged login with no role
memberships. It grants only schema usage, SELECT of the canonical projection
columns and views, SELECT of the source columns required by the existing
provenance check, EXECUTE of that check, and column-scoped INSERT on
`source_artifacts`, `players` (only `id`), and `player_identifiers`. There are no
UPDATE or DELETE grants. This workflow issues no player-statistics or
accepted schedule/team writes. Direct INSERT grants are scoped by column.
Any future live role design must separately decide whether database-side
operation restrictions are needed before granting those writes. API and
ingest role definitions remain unchanged. There is no live provisioning
command in this workflow.

## Migration and future development rollout

Revision `0004_player_identity_sources` follows `0003_player_stats`.
Previously, the identifier INSERT trigger hard-coded `registry`. Its
artifact helper required an nflverse artifact with a matching
`player-artifact://registry/<sha256>` locator and null provenance notes.
The apply command accepted only registry-extract reviews and used an original
registry row for every identifier.

The new revision adds `source_type` (`registry` or `weekly`) and the
`review_sha256`, `manifest_sha256`, and `approval_sha256` columns. The
trigger checks the artifact against the declared type using the existing
helper. Existing rows default to registry and retain all original evidence.
Legacy registry inserts may omit the three digests. The guarded writer
always stores all three. Weekly rows require all three and an exact GSIS
key. The unique namespace/identifier key, UUIDs, foreign keys, append-only
trigger and read-only projection shape remain in place. Downgrade refuses to
remove stored admission provenance after a pinned identity is admitted.

## Development target and approval envelope

Select `--target nfl_research_dev` explicitly on both `token` and `apply`.
From the trusted WSL operator host, add `--compose-transport` to
`apply`. Keep `NFL_IDENTITY_DEV_WRITER_URL` and all approvals pinned to
the literal private IPv4 address of `db` on `nfl-research-dev_database`,
port 5432. The flag uses a temporary host Unix socket in a private directory.
Each PostgreSQL connection crosses `docker exec -i` into the existing healthy
`api` service and opens TCP to the approved database address. Credentials,
approvals and journals stay under operator control. The relay passes
PostgreSQL protocol bytes through standard input and output. No credentials
appear in the Docker command line. The socket directory is removed when
the writer exits.

The WSL host can inspect Docker Desktop, but its route to the bridge subnet
goes through the WSL gateway. The bridge is internal, and PostgreSQL has no
published host port. The host's private-address probe timed out and its
loopback probe was refused. Inside the API container, Compose DNS resolved
`db` to the same address and TCP succeeded. The relay needs no port
publication, firewall change, or Docker socket mount in the API container.

The writer still checks the Compose project, database service, health,
one-off flag and address. The relay also checks the API service and private
network membership. The writer and restricted read-only verifier both check
the PostgreSQL server address, and the verifier checks the database, role and
0004 revision. A changed database address requires new approvals.

Use the original weekly-only cohort and write proposal pins. Development
requires an independently pinned version-2 envelope with these fields.

| Field | Required value |
| --- | --- |
| `version`, `operation`, `database` | `2`, `player_identity_admission`, `nfl_research_dev` |
| `review_sha256`, `write_proposal_sha256` | Exact digests in the [reviewed proposal](player-identity-minimal-admission.md) |
| `target` | Object containing `database`, `compose_project` = `nfl-research-dev`, `environment` = `development`, `role` = `nfl_identity_dev_writer`, `host` = approved container IPv4, and numeric `port` = `5432` |
| `records` | Object with keys `policy`, `source_rights`, `provisioning`, and `admission`, mapping to the exact file SHA-256 values of the four same-named sibling JSON files |

Each owner record uses `version: 1`, `approved: true`, nonempty
`approver` and `reference`, and UTC `valid_from` and `expires_at` in
`YYYY-MM-DDTHH:MM:SSZ` format. Each has the same `binding` object
containing `target`, `review_sha256`, `write_proposal_sha256`,
`manifest_sha256`, `allowlist_sha256`, `identity_export_sha256`, and
`canonical_snapshot_sha256`. Record the actual signed decision particulars
from the reviewed proposal in the referenced owner evidence.

| File | `scope` | Additional checked fields |
| --- | --- | --- |
| `policy.json` | `weekly_only_identity_admission` | `cohort_size: 12`, `accepts_single_source_risk: true` |
| `source_rights.json` | `private_weekly_identity_admission_and_retention` | `review_fields` (the exact weekly fields above, sorted), `durable_identity_fields: ["player_id"]`, `source_sha256` (source filename to SHA-256 map), nonempty `rights_basis` and `archive_scope` |
| `provisioning.json` | `player_identity_writer_provisioning` | `schema_revision: "0004_player_identity_sources"`, `accepts_direct_inserts: true` |
| `admission.json` | `player_identity_admission` | `cohort_size: 12`, `prior_records` (other three file SHA-256 values keyed as above), `journal` (exact absolute canonical path, initially absent). The admission window must fit the provisioning window. |

Keep these private until the owner has made all four decisions. Follow the
[minimum grants and credential lifecycle](player-identity-minimal-admission.md#minimum-development-writer-provisioning)
only after separate provisioning approval. Supply the operator-held
`NFL_IDENTITY_DEV_WRITER_URL` and `NFL_IDENTITY_DEV_API_PASSWORD` without
shell tracing. With the weekly-only commands above, pass
`--target nfl_research_dev` and the same approved `--journal` to both
`token` and `apply`. Pass `--compose-transport` only to `apply`.
Use a fresh read-only version-2 export and replay the
pinned plan before applying. A baseline change stops this cohort rollout and
requires a separately reviewed replacement binding.

The writer checks all records again under the lock and checks the approval
window before commit. The pending receipt consumes the approved journal path.
Retain it even after confirmed rollback. A retry then requires a new owner
admission decision and a fresh journal. For an uncertain outcome, reconcile
the actual mappings first. The verified receipt pins the four owner records
and the independent post-commit export digest.

Run the focused tests through the existing `RUN_DATABASE_TESTS=1` fixture
using a fresh disposable `nfl_research_test` PostgreSQL instance.
To verify without migrations, load the existing 0004 schema only and set
`TEST_USE_RESTORED_SCHEMA=1` after verifying the disposable revision row.
Use the disposable container's private IPv4 endpoint to exercise the
development-target endpoint checks.

```bash
../.venv/bin/pytest tests/test_player_identity_apply.py \
  tests/test_player_admission.py tests/test_player_candidates.py -q
```
