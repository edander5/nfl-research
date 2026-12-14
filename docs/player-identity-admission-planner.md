# Read-only player identity admission planner

The planner proposes an owner-selected GSIS cohort for review. It reads local
evidence, reruns the offline validator, and compares exact GSIS keys with an
existing version-2 canonical export. It allocates no player IDs and opens no
database or network connection. See the [admission and source integrity policy](player-identity-admission-policy.md)
and the [canonical export contract](player-candidate-preparation.md#current-projection-contract).

## Run from the repository root

Use the existing reviewed local files and the independently reviewed SHA-256
pins for the validator manifest and the canonical export file. Supply an owner-selected
JSON array of distinct GSIS strings in `allowlist.json`, for example
`["00-0030001", "00-0030002"]` (illustrative IDs). Supply each included weekly CSV
with a repeated `--stats` and each included season with a repeated `--season`.
Use weekly inputs scoped to those seasons.

```bash
cd backend
../.venv/bin/python -m offline.player_admission \
  --stats /private/player-archive/stats_player_week_2024.csv \
  --schedule /private/player-archive/games.csv \
  --players /private/player-archive/players.csv \
  --manifest /private/player-archive/manifest.json \
  --manifest-sha256 REVIEWED_MANIFEST_FILE_SHA256 \
  --identities /private/player-archive/identities-v2.json \
  --identity-sha256 REVIEWED_EXPORT_FILE_SHA256 \
  --allowlist /private/player-archive/allowlist.json \
  --season 2024 --output-dir /private/player-archive/review-001
```

The destination must be a new directory under an existing operator-controlled
private archive, outside git and API mounts. The CLI creates it with mode
`0700` and publishes each report with mode `0600`. Keep the reviewed originals
in the private archive by SHA-256 subject to the applicable retention rights.
The reports reference their digests and do not copy the full registry or any
raw source rows. Retain `review.md`, `plan.json`, the exact allowlist bytes,
manifest, export, and the source artifacts together for replay.

## Minimal GSIS registry extract

For a rights-reviewed extract, pass its CSV path to `--players` and add
`--registry-source-sha256 REVIEWED_ORIGINAL_REGISTRY_SHA256`. The exact CSV
columns are `gsis_id`, `display_name`, `original_source_line`, and
`original_record_sha256`. Include all matching source records for the pinned
allowlist, including duplicates. Preserve the original display label and exact
GSIS string. The original line is the CSV record ordinal with the header at
ordinal 1. Compute the original record digest with
`ingestion.validation.record_hash` over the parsed source row before projecting
its fields. The extract retains the digest and locator as evidence.

Use the existing pinned manifest receipt with kind `players_gsis_extract`,
the extract's own byte length and SHA-256, standard attribution and license
evidence, and the following additional fields.

- `allowlist_sha256` hashes the exact allowlist bytes.
- `original_registry` contains `url` (the official nflverse `players.csv`
  asset URL), `sha256`, and `bytes`. The receipt URL matches that source URL.
- `rights_review` contains `scope` set to
  `private_extract_creation_and_retention` and `reference` citing the reviewed
  rights decision. Use a reference suitable for inclusion in the private plan.

The planner checks the extract byte receipt, exact columns, original digest
pin, allowlist binding, and row evidence format. The pinned extract receipt
must establish that the producer searched the complete original registry for
the selected keys and checked the original row hashes. The planner cannot
independently prove source completeness, provenance, or legal permissions
from the reduced file alone. Independently review the original version and
permissions before creating an extract. A newer digest requires a new source
review and pin.

## Weekly-only review

Use `--weekly-only` in place of `--players`. Supply the same pinned weekly
and schedule receipts, explicit allowlist, and freshly exported version-2
canonical baseline. This mode requires two distinct complete canonical games
per proposed identity, consistent nonblank source names and position labels,
and no quarantined selected weekly row. The plan retains per-row metadata and
historical team and opponent context. The review digest binds the evidence
mode and minimum game count. The report records a separate policy approval
gate. The table below describes the registry-backed mode. In weekly-only
mode, missing means the selected exact key is absent from the weekly rows.
Conflicting names or positions for the same key are conflicts, and
incomplete metadata, too few corroborating games, or selected row integrity
findings quarantine otherwise unresolved keys.
See the [proposed policy exception](player-identity-admission-policy.md#proposed-weekly-only-exception-for-the-initial-cohort).

## Review rules

| Classification | Rule |
| --- | --- |
| `new_eligible_for_review` | Explicitly allowlisted exact GSIS with one registry row, at least one validated complete weekly row corroborated against canonical game/season/stage/week/team/opponent, absent canonical GSIS mapping, and clear integrity gates. |
| `already_admitted` | One unambiguous, exact canonical GSIS mapping. Reuse the existing UUID as baseline evidence. Source evidence gaps still appear as findings. |
| `missing_or_unidentified` | Unmapped selected key lacks a matching registry row or weekly record. Blank, malformed or unidentified weekly and registry rows appear in row quarantine. |
| `conflicting_or_ambiguous` | Duplicate registry GSIS, duplicate weekly GSIS/game (including contradictory teams), multiple canonical matches, duplicate canonical mapping rows, multiple GSIS keys for one canonical UUID, or conflicting game context. |
| `quarantined` | Selected unresolved key has no complete canonical corroboration or has a source-wide blocker, such as a rejected file receipt or unresolved source licensing. |

Per-row findings and corroborating rows retain the source artifact SHA-256, CSV
record number and deterministic source row hash. Canonical corroboration
retains the game and historical team/opponent IDs. Teams, seasons and name
changes do not split a GSIS identity. The planner makes no inferred joins
from names or third-party IDs and cannot establish an undocumented merge or
ID reuse. A row finding stays visible even when another row supports the
same identity. Duplicate or contradictory claims quarantine the affected key
even if another weekly record is complete. Source-wide failures suppress the
entire proposed cohort.

The review digest hashes the full JSON payload with `review_sha256` omitted,
using the exporter's canonical JSON encoding. It binds the season scope, exact
allowlist bytes, manifest and input hashes, version-2 export file and snapshot
hashes, classifications, and reported evidence. Changing the baseline or any
reviewed input requires a fresh digest. Paths and timestamps generated by the
planner are excluded. The validator's manifest verification demonstrates byte
integrity against declared source receipts. Independent provenance, legal
rights and continued live baseline freshness require separate evidence.

Exit **0** means the review-only reports were generated, including when every
selected key was skipped or quarantined. Exit **2** means the report is
source-blocked or the planner could not produce a report because of a rejected
input or output error. The license and attribution fields describe the declared
research receipts. Private use and complete-file retention must still be
approved. The review digest provides a reproducible reference for owner review.
Identity admission and statistics acceptance each require separate approval.

## Focused verification

```bash
cd backend
RUN_DATABASE_TESTS=0 ../.venv/bin/pytest \
  tests/test_player_admission.py tests/test_player_candidates.py \
  tests/test_offline_player_stats.py -q
```
