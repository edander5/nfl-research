# Player game-log API

`GET /api/players/{player_id}/games` accepts the canonical player UUID.
Optional query parameters `season` (2024–2026, the current canonical schedule
range) and `season_type` (`REG` or `POST`) filter independently. Omitted
filters include all available values. Each game retains its season and stage so
clients can keep research samples separate. The endpoint returns the entire
matching log for the current bounded schedule range.

The response contains these fields.

| Field | Contents |
| --- | --- |
| `data` | Accepted game observations, ordered by season, then ascending UTC kickoff with unknown kickoffs last within each season. Week, provider, source game ID and canonical game UUID break ties. |
| `data[].game_id`, `provider`, `source_game_id` | Internal canonical UUID and provider-qualified source identity. |
| `data[].season`, `season_type`, `game_type`, `week`, `scheduled_kickoff_utc`, `source_gameday`, `status` | Canonical game context. Kickoff and source date can be null. Game status is passed through from the schedule. |
| `data[].team`, `opponent`, `side` | Team and opponent each carry `id`, `code` and `name`. The selected revision supplies the player's team for that game. The canonical matchup supplies the opponent and `HOME` or `AWAY` side. |
| `data[].accepted_revision_id`, `selection_generation`, `definition_version` | Current revision UUID, pointer generation and recorded-statistics definition. |
| Passing | `passing_yards`, `attempts`, `completions`, `passing_tds`, `passing_interceptions` |
| Rushing | `rushing_yards`, `carries`, `rushing_tds` |
| Receiving | `receiving_yards`, `receptions`, `targets`, `receiving_tds` |
| `meta` | Canonical `player_id`, requested `season` and `season_type` (nullable), `returned_count` and `statistics_semantics`. |

Metric fields carry exact stored integers and preserve zero and negative
yardage. The response types allow null metrics, and the current acceptance
constraint requires complete metrics. Partial, unselected and retracted
revisions contribute no observations. Absence carries no participation or
DNP claim. Accepted rows reflect current corrections and can change between
requests. A chart can use the canonical game UUID as its key and the
revision UUID and generation to identify corrections. Any future prop-line
analysis needs its own approved sample and outcome rules.

A known player with no matching observations receives HTTP 200 and an empty
`data` array. Unknown UUIDs receive HTTP 404 with `PLAYER_NOT_FOUND`. Invalid
parameters receive 422, and missing database access or projection receives a
sanitized 503.

The [projection SQL](../backend/offline/player_game_log_projection.sql)
follows the owner-created exporter pattern. It joins the current accepted
pointer to the exact revision using its composite key and resolves the canonical
opponent from the scheduled matchup. A row whose revision team cannot be matched
to either side of the current game is omitted because its opponent cannot be
resolved. An internal empty row allows the query to distinguish known players
without observations. The endpoint reads existence and matching observations in
one statement inside a read-only transaction. The view grants only SELECT to
`nfl_api` and exposes no source player identifiers, raw records, batch evidence,
or historical revisions. It requires no direct player table grants, changes to
the [existing schema](player-statistics-schema-design.md), or exporter updates.

The projection and grant require separate owner approval for installation in
development or production. Real identity admission and accepted-statistics
ingestion remain separate rollout decisions.

## Canonical player search

`GET /api/players?search=QUERY&limit=20` accepts a trimmed query of 1–128
characters. The optional limit accepts 1–50 results. The response contains
`data` and `meta`. Each item contains `player_id`, nullable `gsis_id`,
nullable `display_name`, and `display_label_available`. Metadata contains
`limit`, `returned_count`, and `has_more`. No matches produce HTTP 200
with an empty array. Invalid input produces 422. Missing projection access
produces a sanitized 503.

UUID and GSIS lookups use exact identifiers. Name search uses a literal,
case-insensitive substring of the approved display label. Exact GSIS matches
sort first, followed by case-folded label (missing labels last) and UUID.
Each UUID appears once. If a player has multiple GSIS keys, the exact
matching key is returned when present. Otherwise the first key in C collation
is returned. Players without game observations remain searchable.

The [owner-run search projection](../backend/offline/player_search_projection.sql)
follows the identity export's GSIS namespace and exposes UUID, GSIS, and
approved labels only. The owner-managed label table starts empty and contains
only labels explicitly cleared for this API. Legacy `players.display_name`,
other identifier namespaces, and source evidence are excluded. The API role
receives SELECT on the new view only and uses a read-only transaction. Search
adds no permissions on existing identity objects and requires separate approval
for live installation and GSIS disclosure in the intended environment.

Player Research submits searches separately from the synthetic demo, then opens
the selected UUID through the existing game-log route. Search results use GSIS
or UUID to distinguish players with identical or missing labels. UUID deep
links remain available and the chart opens in SEASON.

### Development search activation

The owner approved development installation for Compose project
`nfl-research-dev` and database `nfl_research_dev` at
`0004_player_identity_sources`. The private custom-format backup passed
SHA-256 verification and restored into network-isolated PostgreSQL 17.
The restored schema, data fingerprints, and effective runtime permissions
matched the development baseline. All six player tables were empty.

The owner-run SQL installed `player_search_v1` and an empty
`player_search_labels` table in one transaction. Post-installation checks
matched the existing schema, data fingerprints, and permissions to the baseline.
The real `nfl_api` login read the search and game-log views. Private-table
reads and writes and view writes were denied. No player identities, labels,
or statistics were added. Existing identity export and game-log grants
remain in place.

The rebuilt API returned HTTP 200 with empty results for UUID, GSIS, and name
queries. The game-log route returned `PLAYER_NOT_FOUND` for an unknown UUID.
Chrome verified the live empty-search feedback, synthetic demo, and SEASON
default. Four focused PostgreSQL tests and eight Player Research tests
passed, including populated UUID and GSIS searches and selection with
synthetic fixtures. TypeScript and the production build passed.
Approval for development search activation does not authorize identity
admission, statistics imports, label publication, or production rollout.

### Development name search — December 14, 2026

All 2,546 imported players now have a search label. The original empty
projection described above is historical. Search by full or partial name,
GSIS ID or UUID on /players. Six case-insensitive names are shared by
multiple players. Use the GSIS identifier to distinguish results. Saved
links resolve the UUID through the existing search endpoint.

The private development backfill used player_id and player_display_name
from the [nflverse weekly releases](https://github.com/nflverse/nflverse-data/releases/tag/stats_player)
pinned in the [historical capture](routine-player-data-ingestion.md).
Source credit goes to nflverse and NFL GSIS. See the [repository license](https://github.com/nflverse/nflverse-data/blob/main/LICENSE.md)
and [upstream limitations](player-identity-admission-policy.md).
The offline player_labels helper trims outer whitespace, requires consistent
labels per exact GSIS key and rejects ambiguous mappings and conflicting
existing labels. Names never determine identity. The one-time owner
transaction inserted only missing search labels after a verified backup,
with no changes to grants, statistics or the private players table.
The private preview digest was
`3bd48470fe36a0449982855ed4c59806cff33539decc696dfbb412ec645190cc`.
Repeat preparation returned zero additions. Future admissions require
separate label review.

Seven synthetic label tests and 234 frontend tests passed, along with
type checking and the production build. Live Chrome verified three named
players, partial searches, UUID refresh, all twelve charts, all four sample
windows, a manual line with a push and an empty postseason.

### Position-aware player research — December 14, 2026

The development search view now also exposes nullable position from the
owner-managed search labels. The original private weekly capture supplied
one consistent position per exact GSIS ID across all 2,546 admitted players.
A verified backup preceded the transactional label extension. The complete
identity and accepted statistics snapshot remained unchanged.

The search API defaults to all positions. The dashboard sends
`offense_only=true` to filter before limiting results to 20. This covers
97 quarterbacks, 200 running backs, eight fullbacks, 315 wide receivers
and 173 tight ends. Search results show name and position. IDs stay
internal. Demo data is confined to tests. QBs see passing and rushing,
RBs and FBs rushing and receiving, and WRs and TEs receiving only.
Historical data remains available through the unfiltered API.
The updated installation SQL describes fresh installations. Do not rerun
CREATE TABLE on the existing development database.

Team displays support approved local PNGs in frontend/src/logos named
by the canonical team code. No official logo rights were established.
Full names and compact chart nicknames serve as fallbacks.
