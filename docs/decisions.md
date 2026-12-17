# Architecture and Product Decision Register

**Approved through Decision 59 (2026-11-09).** Decision numbers reflect the design conversation. If a number compresses multiple earlier sub-decisions, the binding source is the consolidated specification below; the agent must not invent unrecorded approvals.

| ID | Decision |
|---|---|
| 01–22 | Core product choices: personal MVP, 2024–2026 schedules, no prediction/bet-tracking/accounts, 4 yardage-based team rankings, 10 prop stat categories, player appearance/push/team/stage semantics, local PostgreSQL and free source constraints, Python/FastAPI/React/TypeScript/Vite monorepo, Docker Compose/Tailscale, canonical IDs and dynamic pregame cutoff calculations. See PRD and data model for detail. |
| 23 | Hybrid FastAPI: lightweight game overview + independent data detail endpoints. |
| 24 | TanStack Query for frontend server data and caching. |
| 25 | React Router with bookmarkable matchups/research states. |
| 26 | Tailwind CSS + shadcn/ui. |
| 27 | Recharts + TanStack Table. |
| 28 | SQLAlchemy + Alembic for PostgreSQL. |
| 29 | Initial historical backfill + incremental imports + periodic reconciliation. |
| 30 | Dedicated Docker scheduler independent of FastAPI. |
| 31 | Data-specific cadence: schedules/stats/depth daily, injuries ~6h *if supported*, reconciliation weekly, odds on demand. |
| 32 | Automatic controlled retries, ingestion history and last-good-data preservation. |
| 33 | Automated backups on separate physical storage; periodic restoration tests. Initial plan: daily + 7 daily / 4 weekly retained, monthly restore rehearsal. |
| 34 | Layered pytest/PostgreSQL/FastAPI/ingest/Vitest/Playwright tests. |
| 35 | Strict source validation, duplicate/foreign key/null handling, rejected record tracking. |
| 36 | Tailscale-only private network, no separate app login for personal MVP. |
| 37 | Caddy reverse proxy; one private frontend/API origin. |
| 38 | Separate development/production configuration via Pydantic Settings and safe `.env.example`. |
| 39 | GitHub Actions CI; manual deployments. |
| 40 | Manually triggered controlled release: backup, migrations, Docker update, health/smoke checks. |
| 41 | Optimized PostgreSQL first, selective measured backend caching; no initial Redis. |
| 42 | Balanced p95 API response objectives under controlled conditions. |
| 43 | Structured logs + lightweight metrics, no full monitoring stack. |
| 44 | External data last-known display when legally permitted, explicit stale/freshness warnings; never block historical or manual research. |
| 45 | Centralized sportsbook API quota manager: dedup, cooldown, credit monitor, configurable hard budget. |
| 46 | Build in complete vertical slices with data foundation. |
| 47 | First slice is full 2024–2026 schedule with regular/postseason and basic matchup navigation. |
| 48 | Pregame reconstruction with provider/version/import/cutoff/correction provenance. |
| 49 | Preliminary data-source audit before coding, deeper verification at each milestone. |
| 50 | Structured docs and AGENTS.md. |
| 51 | Agent autonomy limited to approved tasks; approval gates for major decisions, changes, deployments. |
| 52 | Produce a complete planning package and first agent-ready task; **no application code yet**. |
| 53 | Owner approved the limited Milestone 1 game-status contract (2026-11-05): never infer finality solely from kickoff; use explicit UNKNOWN when finality cannot reliably be established; do not invent in-progress or postponed states. Rationale: the schedule artifact lacks authoritative status/finality fields. Retain reported scores separately from confirmed-final results. Scope is schedule display only; historical cutoff rules remain unchanged. Contract, PRD, data model and roadmap synchronized; future implementation tests must cover unknown status, reported-score labeling and prohibition on time-only finality. Owner authorized dataset validation only, not application implementation. |
| 54 | Owner subsequently approved Milestone 1 development foundation and schedule schema only (Task 002). Implement PostgreSQL/FastAPI Compose development services, Pydantic Settings, SQLAlchemy, initial Alembic migration and tests. Internal UUIDs plus unique provider/source game IDs preserve links; `old_game_id` stays nonunique. Separate artifact provenance distinguishes declared origin from verified matching-hash evidence. UNKNOWN defaults and explicit final-evidence constraints preserve Decision 53. No importer/frontend/stats/odds/deployment. Runtime tests and migrations remain unexecuted due environment blockers, as recorded in development.md. No new business/statistical definition or full-milestone authorization is implied. |

| 55 | Owner approved Task 004 on 2026-11-06 after reporting successful WSL foundation validation: development-only schedule ingestion on `feature/schedule-ingestion`, preserving Decision 53, UNKNOWN/reported scores, nonunique legacy IDs and declared-origin limitations. Use transactional full-snapshot reconciliation, canonical UUIDs, immutable raw artifact snapshots and correction receipts in existing artifact notes; no schema change or new dependency. Ambiguous identity changes and disappearing existing records reject the batch rather than guessing or deleting. No API/frontend, production, deployment, commit or merge authorization. See [Task 004](agent-task-004.md) and [ingestion guide](schedule-ingestion.md) for implementation and actual test limitations. |

| 56 | Owner approved Task 005 on 2026-11-07 on `feature/schedule-api`, after reporting 842 development games imported, idempotent reimport (0/0/842) and 78 passing tests. Implement read-only season coverage, stage/week/round schedule selection and canonical UUID lookup with typed JSON/OpenAPI, provenance and explicit reported-score/finality semantics. Preserve Decision 53; no schema/dependency/infrastructure changes or status inference. Use bounded single-season eager reads so schedule coverage and returned games share a statement snapshot. No frontend, editing/ingestion triggers, unrelated features, commit, merge, push or deployment. See [API guide](schedule-api.md) for actual new-test evidence and pending WSL checks. |

| 57 | Owner approved Task 006 React weekly schedule dashboard on `feature/schedule-dashboard`, reporting API/backend merged and 139 tests passed/two warnings. Use approved React/TypeScript/Vite, React Router, TanStack Query, Tailwind/shadcn primitives, current GET schemas and loopback development Compose integration. Preserve nulls, UNKNOWN/reported-score semantics, declared provenance and missing POST coverage. No schema/ingestion/API contract changes, unrelated features or deployment. Author tests and report blocked package/build/browser checks honestly; no commit/merge/push. See [dashboard guide](schedule-dashboard.md). |

| 58 | Owner approved Task 007 on `feature/schedule-auto-updates`: unscheduled, development-only guarded refresh using the approved release CSV, immutable archives and existing reconciliation. Dry-run first, then saved-candidate apply bound to operator review of source/DB diff; new scores remain UNKNOWN. Removed scores, ambiguous/disappearing identities and changed FINAL records cannot be overridden. Reuse existing schema with actual retrieval provenance and durable operational journal/commit recovery; no new dependencies, frontend, API/schema changes, scheduling, production or git publication. See [refresh guide](schedule-refresh.md) for commands, evidence and remaining runtime blocks. |

| 59 | Owner approved Task 008 frontend usability only: home defaults to the current available NFL season/week/round from actual API kickoff dates in America/New_York; explicit URL choices are preserved. Implementation uses documented dated-group spans, upcoming/latest offseason selection and disclosed undated fallback rather than opener arithmetic. These are navigation assumptions for review, not changes to statistical eligibility or UNKNOWN/finality. No backend/schema/source/dependency/refresh changes or git publication. See [dashboard policy and tests](schedule-dashboard.md#task-008--current-week-home-default). |

| 60 | Owner approved Task 009 on `feature/schedule-freshness`: expose a sanitized read-only projection of the existing runner checkpoint through GET `/api/data-status/schedule`, with the shared volume mounted read-only in API. Distinguish checks, successful applies (including unchanged reconciliation), and observed changes; timestamps do not establish source publication or game finality. Dashboard loads once with explicit manual reload, local-time timestamps and unavailable/stale/error states. Default check-age warning is 36 hours, an operational display policy rather than a data-completeness promise. No schema/dependency/refresh/scheduler changes or git publication. See [freshness guide](schedule-freshness.md). |

| 61 | Owner approved offline NFL team-statistics validation on `feature/team-stats-feasibility`: NET team passing including sacks, with gross passing and original signed sack values preserved. Derive allowed yards from reciprocal opponent records. Establish the sign using actual artifacts and reviewed reference totals before calculating net values; no sign assumption or absolute-value repair. Source capture/audit and read-only canonical identity exports only; completion eligibility stays unverified without evidence. No statistics ingestion, schema changes, ranking publication, new API/frontend, jobs or git publication. See [validator guide](team-stats-validation.md). |

| 62 | Owner approved PostgreSQL team-statistics storage/guarded ingestion on `feature/team-stats-ingestion`, after successful real audit 705 pairs/1,410 rows. Add five tables: immutable batches, pair and team revisions, accepted pair pointers and selection events, with new-table-only PostgreSQL guards. Revalidate original artifacts/receipts/references, compare canonical identities under the existing schedule transaction lock, bind every changing apply to an explicit reviewed token and retain prior pairs for logical rollback. Preserve declared origin, nullable storage, non-null accepted pairs, NET definition and UNKNOWN/completion separation. No schedule schema/logic, API/frontend, scheduler changes, real development migration/import/correction, or git publication without separate approval. See [Task 010](agent-task-010.md) and [schema/runbook](team-stats-ingestion.md). |

| 63 | Owner approved focused Task 010 security hardening after independent NO-GO: trigger-generated same-game acceptance chains, complete candidate/receipt/byte binding at apply, and native PostgreSQL owner/API/ingestion role separation within the existing container. Keep bootstrap administrator for explicit provisioning only; NOLOGIN `nfl_owner` owns schema, `nfl_api` reads schedule and revision, `nfl_ingest` has workflow-specific DML and cannot fabricate events/disable triggers/truncate history. New explicit admin Compose override and transactional existing-volume runbook; no new infrastructure. Migration 0002 remains unapplied and requires isolated restricted-login validation plus owner approval. Complete fingerprint version 2 invalidates previous review tokens. This changes security enforcement, not statistical definitions, statuses, APIs, schedule behavior or ranking eligibility. See [hardening report](team-stats-security-hardening.md). |

| 64 | Owner approved Task 011 read-only accepted team statistics API on `feature/team-stats-api`, including column-level SELECT on three stats tables for nfl_api. Keep batches/raw records/private history and all writes inaccessible. No schema/migration or ingestion-role changes; existing-volume grants are explicitly owner-executed through a dedicated idempotent CLI. Logs require explicit season/REG or POST, bounded offset pagination and deterministic known-kickoff/null-last order. Summaries expose per-metric non-null denominators, opponent-derived allowed yards and separate reported/verified-final points; no completion or pregame-ranking inference. See [API contract/security/tests](team-stats-api.md). |

| 65 | Owner approved Task 012 read-only reconstructed NFL season rankings on `feature/team-rankings`: four separate NET pass/rush offense/defense categories; offense descending, defense ascending; competition ties on exact unrounded total/count ratios with stable code/UUID sort. REG default, POST and explicit same-season COMBINED; league ranks precede optional team filter. Universe is requested-season NFL schedule teams across either stage, with zero-value-count teams explicitly unranked. Coverage compares accepted pairs to stored selected-stage schedule and per-metric null counts; never proves completion/upstream completeness or historical pregame eligibility. One SQL aggregate snapshot plus standard-library Fraction ranking, existing nfl_api column permissions only; no schema, permission, ingestion, frontend or jobs. See [rankings contract](team-rankings-api.md). |

| 66 | Owner approved Task 013 frontend-only Team Rankings Dashboard on `feature/team-rankings-dashboard`: existing React/Router/Query/Tailwind UI, semantic sortable table for the bounded league, no new dependency/backend changes. Preserve API row order/rank numbers, competition ties and nulls; display sorting is URL state, not another ranking calculation. Season/stage/category remain bookmarkable; default latest supported season 2026/REG/passing offense, combined explicitly selected. No existing team detail route exists, so add lightweight accepted team game logs with separate REG/POST sections for combined mode and preserved return filters. Coverage/browser fetch time cannot establish freshness, finality or pregame eligibility; retain attribution and source limitations. See [dashboard behavior and validation](team-rankings-dashboard.md). |

| 67 | Owner approved Task 014 on `feature/team-stats-refresh`: manually invoked prepare-only full 2024–2026 team-source refresh using existing downloader, validators, candidate admission and guarded canonical comparison. Reuse existing refresh container/snapshots volume and atomic JSON/locking primitives; private stats namespace records acquisition evidence, classifications, last checks/validation and actual visible IMPORT observation without claiming publication/completion. No new apply path: later publication requires separate operator approval and original guarded importer. Corrections/missing/invalid pairs never auto-accepted/deleted; all new pairs are reviewed initially. No schema, permissions, API/frontend, schedule/ranking definitions or automatic jobs. See [workflow and future policy recommendation](team-stats-refresh.md). |

| 68 | Owner approved Task 015 on `feature/scheduled-nfl-refresh`: opt-in dedicated scheduler service reusing existing backend image, restricted credentials and volumes. Fixed explicit dry-run invocations only; configurable daily HH:MM times and IANA zone (06:00/18:00 America/Phoenix default), standard-library scheduling/no queue dependencies. Independent bounded workers, persistent at-most-once local slot claims and existing manual refresh locks; no startup catch-up, repeated in-slot retries or automatic token acknowledgement. Private structured outcomes/status and source-native timestamp observations, with heartbeat distinct from source success. Preserve original acceptance/manual workflows and disclose standalone-import/alternate-state-path locking gaps. No enablement against real data before review, automatic apply/import, schema/permission/data/frontend changes or external services. See [scheduler policy and validation](scheduled-nfl-refresh.md). |

## Change control

New architectural or scope decisions are **proposals** until explicitly approved. Record each change, date, rationale, downstream docs/tests to update, and author/reviewer. Do not silently substitute providers, accept paid tiers, change rank definitions or increase agent autonomy.

## Known unresolved decisions, not blockers to document creation

- Exact source artifacts, provenance licenses, and per-season column coverage.
- Final database columns/indexes, detailed API schema contracts and error schema.
- Exact six-hour injury polling usefulness vs nightly source releases.
- Precise odds credit caps, account quota resets, retention permissions and market-by-market NFL availability.
- Deployment-specific HTTPS/Tailscale setup and separate backup storage medium.

These must be settled in approved task scopes, based on evidence.


## Decision 69 — Task 016 Game Preview fallback

Owner approved a matchup comparison using existing data/APIs, with current-season comparison or unavailable labels when historical pregame accuracy cannot be supported. Current accepted revisions and kickoff metadata do not prove completion before a selected kickoff; the existing rankings endpoint has no cutoff contract. Reuse that endpoint once for all four categories, restrict display by canonical team IDs, default to game season/stage and offer explicit supported stage overrides. Clearly label the result as a current accepted comparison within the matchup season, potentially including the matchup/later games. No pregame eligibility/ranking definition, backend, schema or permission changes. See [investigation and tests](game-preview.md).


## Decision 70 — Task 017 supported reference slice

Owner authorized source feasibility then the smallest supported market slice, with a stop before new providers/migrations/material ingestion changes. Official nflverse spread convention is home handicap = negative source spread; bookmaker and pregame quote timing are unsupported. Implement only an existing-source reference projection and exact hypothetical score comparisons, always provisional; tied moneylines are undetermined without market rules. Do not relabel revised source rows as closing quotes, infer FINAL, or change intentional season rankings. Current offers and immutable provider quote storage require separate approval. [Evidence and implementation](game-betting-markets.md).


## Decision 71 — Task 020 interactive operator workflow

Owner approved a single manual Bash/Python CLI wrapping existing prepare-only schedule/statistics workflows, independently reviewed guarded imports and read-only verification. Reuse callable schedule APIs and the original statistics CLI with stdin approval rather than duplicating validation/publication logic. The Task 020 instruction explicitly authorizes internal token handling after separate pipeline-specific interactive approval, superseding earlier runbook instructions against automated extraction only for this reviewed interactive workflow. Default/Enter/status/skip never imports; changed baselines invalidate review, hard blockers remain mandatory, and uncertain outcomes stop without retries. Use existing restricted credentials, Compose image/mounts and original scheduler/process/transaction locks. No administrator overrides, automatic updates, new services/dependencies/sources, schema/permission/finality changes or git publication. Rationale: remove repetitive path/token/Docker handling while retaining the original safety boundary. See [implementation and acceptance](interactive-nfl-update.md).


## Decision 72 — Task 021 guided updater presentation

Owner approved replacing Task 020's JSON/menu/typed-phrase interaction with readable summaries and guided schedule-then-statistics review. Both pipelines use `Approve import? [y/N]` after their own labeled review. Only explicit y/yes at each pipeline's default-no import prompt authorizes the original guarded apply; Enter can show details but never import. Preserve candidate/baseline revalidation, private internal tokens and stdin transport, read-only accepted-state verification, original journals/locks and indeterminate stops. The existing --status JSON interface remains compatible. Counts are validated game-change counts; source-only/EPA corrections stay distinguishable from stored yardage corrections. Website availability messages require a successful apply plus verification; skipped/failed/unverified pipelines produce an incomplete/partial result. This is presentation/orchestration only, with no importer contracts, scheduler behavior, schema, permissions, frontend, dependencies or deployment changes. See [operator flow and tests](interactive-nfl-update.md).


## Decision 73 — Schedule and Game Preview presentation

Owner approved frontend-only layout changes: refresh history follows the schedule;
four comparisons pair each passing/rushing offense with the opposing defense;
API ranks 1–5/6–27/28–32 use green/gray/red respectively. Existing offensive and
defensive definitions, averages and sample sizes are preserved. Markets move below
the summary scores as compact team rows with spread, moneyline and game total
columns; grading/provenance remain inspectable in a secondary disclosure. These
remain unverified nflverse references, never live offers. Rationale: prioritize
games and make opposing strengths and source values easier to scan without
changing APIs or calculations. Game logs remain unchanged. No backend, ingestion,
schema, dependencies or deployment changes. See [validation](schedule-preview-ui.md).


## Decision 74 — Frontend theme preference

Owner approved Light / Dark / System theming without a new dependency. Default
to System, persist explicit choices in browser localStorage and follow OS changes
only while System is selected. Use the shadcn `.dark` convention, Tailwind v4
variant/tokens and shared CSS variables alongside existing custom styles. A small
blocking public head script applies the preference before styles/React for first
paint; React handles subsequent interaction and cross-tab synchronization. Storage
failures fall back safely to system defaults and leave session controls usable.
Rationale: consistent readable pages and no initial wrong-theme flash, with no
API/data/calculation changes. See [implementation and validation](dark-mode.md).

## Decision 75 — Task 022 audit authorization and proposal boundary

2026-11-17: owner approved a documentation-only implementation audit, independent
data-source feasibility review and phased expansion roadmap, prioritizing existing
game research before player foundation/research/discovery and advanced context.
Use the existing Buckets to Bucks report as feature evidence only; no copied code,
private endpoints or captured production data, and no new REA investigation without
approval. No application/database/ingestion/dependency/Compose or publication changes
are authorized. Rationale: establish actual reusable capabilities and source/semantic
gates before adding features. [Audit](research/task-022-expansion-audit.md),
[sources](research/task-022-data-sources.md), [roadmap](research/task-022-roadmap.md)
and [REA backlog](research/task-022-rea-followups.md) distinguish verified evidence
from proposals. Task 023 and later items, including window/denominator policies,
remain proposals for separate owner approval; this entry approves no new provider,
statistical definition, schema or implementation task.

## Decision 76 — Task 023 accepted team performance trends

2026-11-17: owner approved backend-only L3/L5/L10 performance trends for 2024–2026,
including existing NET passing/rushing for/allowed and source-reported points
for/allowed, explicit REG/POST and actual samples. Use latest accepted reciprocal
dated team-game rows, select N before per-metric non-null averages, preserve zeros,
negatives and unknowns. The new instruction extends the earlier Task 022 proposal
to six metrics and matchup chronology: optional canonical matchup UUID excludes
itself and equal/later kickoffs; unknown anchor kickoff yields unavailable trends.
Rationale: support the future preview without leaking selected/later dated games
or changing rankings/finality. Current accepted revisions and earlier kickoff do
not prove completion before cutoff or values as originally published; expose this
limitation explicitly. Reuse existing APIs/projections/privileges with one snapshot
statement plus identity lookup; no frontend, schema/migration, permission, data,
ingestion, source, dependency or Compose changes. [Contract/tests/WSL checks](team-performance-trends.md).
Task 024 remains a proposal requiring separate approval.

## Decision 77 — Task 024 Game Preview trends integration

Owner approved frontend-only integration of the existing Task 023 trends endpoint.
Use a shared L3/L5/L10 selector (L5 default) and independent per-team Query keys,
always sending matchup season/stage/window/ID. Pair each team's passing, rushing
and source-reported points offense with opposing defense, displaying API averages
and metric sample counts without client statistical calculations or rankings.
Rationale: make recent comparisons usable while preserving chronology, missing
values and optional-section failure isolation. Unknown matchup kickoff remains
unavailable; no unanchored fallback or FINAL inference. Reuse theme tokens and
comparison styles with mobile wrapping; preserve other preview sections. No
backend/data/ingestion/Docker/dependency changes. [UI behavior and actual validation](team-performance-trends-ui.md).
Task 025 remains proposed for separate approval.

## Decision 78 — Task 025 frontend-research planning and game-first priority

Owner assigned Task 025 to planning/documentation using the seven NFL tab briefs in
`docs/research/nfl/`, superseding the earlier unapproved Task 025 calculation-API
proposal. Prioritize Game Total, Team Total, Moneyline/Spread and supported matchup
rankings before player research/props, reusing existing canonical IDs, accepted
statistics, API layers, theme and frontend components. Rationale: validate common
chart/filter/line/summary/log behavior in incremental game-level slices instead of
duplicating dashboards or starting over. [Gap analysis](research/task-025-frontend-gap-analysis.md),
[component proposal](research/task-025-component-architecture.md),
[feasibility](research/task-025-data-feasibility.md) and
[roadmap](research/task-025-game-research-roadmap.md) distinguish current code,
reported observations and proposals. No code, data, dependency, source, additional
REA, Docker or publication changes are authorized. Proposed Task 026 onward,
new rate/window/rank definitions and Recharts installation each require explicit
approval in their implementation scope; none is adopted by this planning entry.

## Decision 79 — Task 026 Game Total historical research

Owner approved backend-only Game Total history and exact optional manual line
research, extending the first Task 025 proposal to L20, SEASON, same-season H2H
and available historical reference totals. Use existing accepted reciprocal rows,
explicit 2024–2026 season/REG or POST, required canonical matchup and strict
before-kickoff chronology. SEASON means all eligible games in the requested scope;
H2H means all against the canonical matchup opponent within that same scope, not
cross-season/combined-stage history. Unknown chronology/identity returns unavailable.
Select N before checking scores, preserve nulls and zeros, and expose observation
IDs/provenance for a future synchronized chart/log. Exact Decimal outcomes and
counts remain separate from per-game identity/hash-validated source reference
lines. Hit rate is selected-side hits / usable-score count including pushes; null
on empty denominator. Without a line, custom counts/outcomes/rates are unavailable,
never fabricated losses. Rationale: supply one reusable, reviewable research
contract from existing data without a second pipeline. UNKNOWN/finality and
unknown quote timing are unchanged; no certified closing/prepublication snapshots.
No frontend, physical schema/migration/permissions, ingestion, provider, dependency,
Docker configuration or accepted NFL records changed. [Contract/tests/WSL commands](game-total-research-api.md).
Task 027 UI and any Recharts installation require separate approval.

## Decision 80 — Task 027 interactive Game Total dashboard

Owner approved frontend-only Game Preview integration of the Task 026 contract.
Use a single selected-team query with complete matchup/control keys and cancellation,
L5 default, unset manual line, explicit Apply/Clear and half-point steps. Render
backend summaries/outcomes without new statistical calculations; pushes stay in
its documented denominator. Chart and log share observations, with chronological
chart presentation and newest-first table. Native SVG supplies the bounded bar
series, threshold and keyboard details without adding a dependency. Existing
preview sections and theme tokens remain intact. Reference totals, source finality
and pregame snapshot uncertainty remain explicit. No backend, data, dependency or
Docker changes. See [implementation and verification](game-total-research-ui.md).
Task 028 Team Total backend is the next proposal, requiring separate approval.

## Decision 81 — Collapsible shared navigation

Owner approved a frontend-only navigation improvement after Task 027. Extract the
shared sidebar without changing routes or page requests. Desktop collapse uses an
80px icon rail, persisted under `nfl-research-sidebar-collapsed`; accessible link
names/titles and the native Light/Dark/System selector remain available. Mobile
uses a closed-by-default, in-flow disclosure at 760px, keeping content unobscured
without a modal focus trap. Escape and navigation close it and return focus to the
menu button. Desktop preference is independent of the transient mobile state.
No dependencies, backend, data, Docker or publication changes. Existing theme
preference and first-paint behavior remain unchanged. See [navigation guide](sidebar-navigation.md).


## Decision 82 — Team Total research adapter

Extend the existing research market parameter with TEAM_TOTAL and typed team-point
observations/averages; preserve Game Total defaults and shared accepted chronology.
Compare the selected team's available score with the manual Decimal line; opponent
score completeness is independent. Keep pushes in the usable-score denominator.
Reuse one dashboard with a market selector, clearing the line on market changes.
No inferred team-total offers or new data pipeline. See the [contract extension](game-total-research-api.md#team-total-extension).


## Decision 83 — Descriptive Moneyline and selected-team Spread research

Owner approved the shared research adapter/UI for MONEYLINE and SPREAD. Both use
selected-team margin and unchanged accepted chronology. Signed Decimal handicap
plus margin determines COVER/FAIL/PUSH; Moneyline score sign determines WIN/LOSS/TIE,
not settlement. Rates include usable score pairs with pushes/ties explicitly in
the denominator. Reuse existing source spread signs/provenance, no invented prices.
Extend the signed SVG axis and market labels rather than duplicate dashboards.
See the [contract and verification](game-total-research-api.md#moneyline-and-spread-extension).


## Decision 84 — Player source validation before ingestion

The approved documentation-only audit measured official stats_player weekly CSVs
and auxiliary identity/participation evidence. Retain nflverse as the primary
recorded-stat candidate, but do not infer appearances, DNP or zero from absent
rows. Defer schemas/imports until eligibility, permitted participation evidence
and accepted-schedule matching are reviewed. The next proposal is an offline
validator/coverage report, not ingestion. See [findings and evidence](player-stats-feasibility.md).


## Decision 85 — Independent offline player validation

Owner approved a stdlib local-file validator before PostgreSQL player ingestion.
Use hash-bound declared research provenance, exact identity/game joins, separate
metric/participation coverage and deterministic JSON/Markdown reports. Never infer
zero/DNP from absence. Distinguish valid supplied inputs, incomplete evidence and
blocked integrity. Research-only unresolved snap rights remain incomplete, not
production permission. See [usage and actual sample results](offline-player-stats-validator.md).


## Decision 86 — Read-only identities and prepare-only player candidates

Owner approved canonical schedule/team export through restricted nfl_api in
REPEATABLE READ/READ ONLY and local pinned-evidence candidate preparation.
Reuse validator checks, exact provider aliases/game IDs and immutable hashes;
quarantine unresolved rows. With no player schema or accepted baseline, preserve
GSIS-based provisional keys and null internal UUIDs. Prior-candidate comparisons
are explicitly research artifact comparisons, never accepted corrections.
No apply/DDL/grants or acceptance path. See [contract, commands and integration evidence](player-candidate-preparation.md).

## Decision 87 — Inactive player database foundation

Owner approved the six-table SQLAlchemy/Alembic foundation and isolated PostgreSQL
tests. The schema reuses canonical games, teams and artifact references, keeps
the twelve recorded metrics nullable, and requires all twelve for accepted
selections. Pointer changes record an immutable generation and actor. An
owner-reviewed retraction clears the pointer and preserves the full chain.
Player artifact references require safe logical locators and no shared private
receipt notes. Migration leaves both runtime roles without player table access.
Identity seeding, candidate/export adapter, player ingestion, API activation,
participation storage and rollout require separate approval.
[Schema and isolated validation](player-statistics-schema-design.md).

## Decision 88 — Read-only player baseline reconciliation

Owner approved schema-aware identity and accepted-pointer projections plus
offline comparison against a pinned export. Use the existing restricted
read-only transaction and propose two explicit SELECT-only views. Version 2
separates empty, active and retracted selections, retains provider IDs and
historical team, and quarantines inconsistent or ambiguous mappings. Version 1
retains the prior research-only artifact comparison. Projection DDL and grants
run only in isolated synthetic validation in this task. Live rollout, player
seeding, import and API activation remain separately gated.
[Projection and comparison contract](player-candidate-preparation.md).

## Decision 89 — Development player foundation rollout

Owner authorized the development API compatibility rebuild and guarded rollout.
The verified Compose database `nfl_research_dev` advanced from
`0002_team_stats` to `0003_player_stats` after a private backup restored
successfully in network-isolated PostgreSQL. All nine legacy fingerprints
matched before, after, and on the restored copy. The six player tables are
empty. Only `nfl_api` has SELECT on the two player projection views. Runtime
roles have no direct player table access. Health, readiness, seasons, an
accepted team-stat endpoint, and the restricted player exporter passed.
Player seeding and import remain separately gated.
[Verification and recovery procedure](player-database-rollout-readiness.md).

## Decision 90 — Read-only identity admission planning

Owner approved an offline review planner for an explicit GSIS allowlist using
the existing validator and a pinned version-2 canonical export. Keep one
cohort entry per GSIS across seasons and teams, require a unique registry
join and complete canonically corroborated weekly evidence, and quarantine
conflicts. Bind the source manifest, evidence, allowlist and baseline to a
reproducible plan digest for private review. Source rights, retention and
actual identity admission remain separately gated.
[Planner contract and usage](player-identity-admission-planner.md).

## Minimal GSIS extract for the first private cohort review

The offline planner supports an allowlist-bound CSV containing exact GSIS
keys and display labels, with an original record ordinal and hash for each
row. Its pinned manifest binds the extract to a separately selected original
registry version and a documented private creation and retention decision.
Duplicate source mappings remain conflicts even when the display labels agree.

The 2026-11-22 review found that nflverse's release policy documents CC BY
4.0 for its rights in the dataset. The registry build documentation traces
GSIS and basic player data to upstream sources, and the review found no
specific upstream clearance covering creation and retention of this extract.
The real registry was kept out of the review pending that evidence. The
publisher lists a newer players.csv SHA-256
`9196f8e58b60648c975c57ea785a4f45c06bcd551271e070efa429182c935166`
than the audited
`07d69a7df6fe8ef7e0d104d3414ef145cd4354bd471a4235b05e30800021fe5d`.
The versions require separate source evidence. See the
[release metadata](https://github.com/nflverse/nflverse-data/releases/expanded_assets/players),
[nflverse licensing](https://github.com/nflverse#licensing) and
[registry contributor guide](https://github.com/nflverse/nflverse-players/blob/master/.github/CONTRIBUTING.md).

## First weekly-only cohort review — owner decision pending

The field-level review traces the GSIS and short label to playstats and the
display name, position, and position group to the player registry join.
Published release rights support private evaluation within the rights nflverse
can grant. Exact upstream permission for durable retention and admission
remains unresolved. The original pins, development 0004, restricted export
and deterministic replay were verified. All 12 keys are eligible for review.
Recommend the exception for the reproduced digest, subject to the owner
accepting the single-source risk and separately approving source rights.
[Field review, decision draft and readiness](player-identity-cohort-readiness.md).

## Minimal first-cohort identity storage — proposal v2

The 0004 schema permits a UUID-only player row and an exact GSIS mapping
with full source provenance. Propose retaining the original evidence checks
and review digest, omitting the display name from the player insert and
journal, and narrowing the development writer grant to `players.id`.
Implementation, field and archive rights, writer provisioning and one-time
admission remain pending.
[Versioned proposal and owner decision requirements](player-identity-minimal-admission.md).

The disposable guarded writer now implements the UUID-only write contract
for both weekly and registry evidence. A v2 approval and confirmation token
bind the review and write proposal. Pending and verified receipts retain row
provenance and omit source identity labels. The dedicated writer needs only
`INSERT (id)` on `players`. The focused disposable PostgreSQL run passed 63
tests. Development target enablement, grants and admission remain pending.
[Guarded writer runbook](player-identity-admission-apply.md).

## Guarded development identity target — implemented, rollout pending

The writer accepts an explicit development target for the original weekly-only
cohort and UUID-only write proposal. It verifies the Compose database service
and live PostgreSQL identity, and requires an independently pinned policy,
source-rights, provisioning and one-time admission decision. The admission
decision binds a single private journal path and time window. The existing
disposable target retains both evidence modes. Live admission and role grants
remain pending. The current WSL operator host could inspect Compose but
could not reach the database container's private address.
[Development writer and approval contract](player-identity-admission-apply.md#development-target-and-approval-envelope).

## Private WSL runner for development identity admission

The internal Docker Desktop bridge and absent PostgreSQL host publication
are intentional. WSL operator commands can keep the exact approved database
endpoint and use a temporary private Unix socket relayed through the
existing Compose API service. The target checks still bind the database
server address and the independent read-only verifier. The live read-only
probe confirmed development 0004 and reproduced the pinned snapshot.
Data, ACL and role fingerprints matched the trusted rollout evidence.
[Trusted runner procedure](player-identity-admission-apply.md#development-target-and-approval-envelope).

## Player game-log API foundation

Owner approved a read-only API over current accepted player-game revisions,
verified in disposable PostgreSQL with synthetic records. Use canonical game
and historical team IDs, nullable response fields for recorded metrics, and
independent season and stage filters. The dedicated owner-created projection
gives `nfl_api` SELECT access to game-log fields without direct player table
access. This lets charts and future prop research share a stable observation
contract while preserving the existing acceptance and retraction rules. Live
projection installation and real data admission remain separately gated.
[API contract and projection](player-game-log-api.md).

## Canonical player search

The approved search API keeps UUID-only admission and uses a separate read-only
projection. An owner-managed label list lets the owner clear specific labels
for display without treating stored legacy names as approved. Player Research
uses the selected UUID for accepted game logs, with GSIS or UUID as fallback
labels. Live projection installation and permissions remain separately gated.
[Search contract and projection](player-game-log-api.md#canonical-player-search).

### Development search activation

The owner approved local activation on `nfl_research_dev` after a verified
backup and disposable restore. The rollout installed the search view, empty
approved-label table, and narrow SELECT grant at the existing 0004 revision.
Existing records and permissions matched the baseline. Live search starts
with empty results pending a separate identity admission decision.
[Development verification](player-game-log-api.md#development-search-activation).

## Guarded player-statistics importer foundation

The importer replays the existing offline validator and candidate
reconciliation against a pinned v2 snapshot, requires separately pinned
source-use and one-time approval records, and applies only to disposable
PostgreSQL with synthetic evidence. A dedicated writer uses a narrow
owner-owned import selection function to preserve the existing game lock,
revision checks and trigger-generated audit history without game or direct
selection-table write privileges. Real source rights, a development-specific
approval contract, writer provisioning and real admission remain separately
gated. [Importer workflow and rollout](player-statistics-import.md).

### Guarded development player-statistics target

The owner approved development-target support and synthetic disposable
verification. Development requires explicit target selection, the identity
runner's private Compose relay, and separate source-use, writer-provisioning
and one-time statistics-import decisions bound to a single review and journal.
The dedicated writer and independent API connections verify the target and
effective role boundaries. Installing the function or grants in live
development, issuing the writer credential, and importing real rows each
remain gated by the rollout procedure.
[Development import contract](player-statistics-import.md#development-target-and-approval-records).

### Cohort-scoped player-statistics preparation

An independently pinned exact GSIS allowlist limits selection from the
original captured weekly bytes after file-wide validation. Weekly-only
preparation uses canonical UUIDs from the v2 baseline without registry
input. Selected row failures block apply and other row findings are
reported separately. All approval records bind the allowlist, and apply
replays the same evidence against the current baselines under the shared
lock. Real identity admission, source rights and real statistics apply
remain separate decisions.
[Scoped workflow](player-statistics-import.md#cohort-scoped-preparation).

### Private nflverse use for the first 2024 cohort

The owner approved a limited private-use standard for the 12-player
development cohort. The applicable published terms may support an
evidence-backed source-use decision with documented owner acceptance of
residual upstream uncertainty. Each workflow retains its own pinned
source-use record. Known restrictions and missing evidence for a specific
input still block affected uses. Keep attribution and raw evidence in the
private archive, limit API exposure, and review public use separately.
The existing writer, backup, one-time approval and database integrity
controls continue to apply.

The original raw schedule capture remains historical evidence. The
reviewed official schedules-release copy matches every 2024 game field
and has its own published license basis. Its full-file hash differs.
Approve and re-pin the replacement before either writing workflow.
[Approved policy](player-identity-admission-policy.md#approved-private-use-for-the-first-2024-cohort) ·
[Schedule comparison and affected pins](schedule-data-contract.md#pinned-2024-player-cohort-schedule).

### Official schedule pin for the first 2024 identity cohort

The owner approved the exact schedules-release capture with SHA-256
`5998f6845540c3222b30c1caa7ef5f37806e5fc0065bde5851e16dbdd567488c`
for future replay. All 285 schedule rows for 2024 matched. Two offline
planner runs produced identical reports with the same 12 GSIS keys and
216 selected rows, zero selected quarantines, and the same restricted
canonical snapshot. The legacy direct capture and its original review
remain historical evidence.

| Binding | SHA-256 |
| --- | --- |
| Replacement manifest | `b6e2494ba8b834f128a595e0c9eeffcac516070d37dd720960911bfc4daec622` |
| Identity review | `0160fc7698b3036c56ccce730e6ef9496a04fa80635d23f8e817db88286e9e61` |
| Version-2 UUID-only write proposal | `22133d2bb368550e556fdc62d1bfc42490614f25b50266586550722f8299ce79` |

The development admission guard pins the new review and proposal. The
weekly file and 12-key allowlist retain their original pins. The four
separate owner decisions and envelope remain unsigned, and no writer
access or data changes were authorized in this task.
[Source comparison and historical input](schedule-data-contract.md#pinned-2024-player-cohort-schedule).

### Historical player backfill completed and verified — 2026-12-14

Owner approval covered temporary restricted development writers and the
pinned December 12 historical cohort. Both phases committed and verified.
The [recovery review](routine-player-data-ingestion.md#development-backfill-verification--2026-12-14)
confirmed an unchanged replay after interruption, so no repeat import or
rollback was required. Historical evidence was scoped to the included
games. Schedule finality and routine FINAL-only safeguards remain unchanged.
Display-name publication and future writes require separate decisions.

### Private development player search labels — December 14, 2026

The owner requested name search for the imported cohort. Reuse the pinned
weekly display names and existing owner-managed search-label table to keep
canonical identity, statistical revisions and runtime grants unchanged.
The [completed name search](player-game-log-api.md#development-name-search--december-14-2026)
covers private research only. This does not authorize public redistribution,
automatic name changes or additional player fields.

### Position filters and player interface — December 14, 2026

Use a consistent weekly position matched by exact GSIS ID for private
display and metric selection. Preserve the unfiltered API and all stored
statistics. The [position-aware dashboard](player-game-log-api.md#position-aware-player-research--december-14-2026)
uses live data exclusively. Repeated methodology text moves into disclosures.
Logo files require independent rights review before inclusion.

### Local team logos

Use nflverse team metadata to resolve existing app abbreviations in the shared
frontend component. Serve approved artwork from the frontend build and keep
team text readable when a file is unavailable. The names and codes were checked
against the official release for all 32 current teams. Source provenance and the
outstanding artwork review are recorded in the
[frontend third-party notices](../frontend/THIRD_PARTY_NOTICES.md#nflverse-team-metadata).

### Game Preview and League Schedule layout

Use section links and a compact market card beside the matchup score. Show
source reference lines and moneylines in the card, with provisional results
and attribution in a disclosure. Keep comparison ranks labeled as season
ranks and use team logos with accessible names beside the metric labels.

Show one team game log per tab with every accepted game from the matchup's
season and stage, newest first. Remove the three summary cards above the
League Schedule controls.

### Game Preview summaries and season trends — December 14, 2026

Summarize the active team's displayed log using its existing provisional market
results. Count pushes in the spread and total denominators and exclude missing
lines and undetermined outcomes. Use recorded yardage for the averages and highs,
including zero and passing yards net of sacks. Show opponent nicknames beside
the existing logos and home/away markers in game links.

Use two equal columns for the ranks and trends comparisons. Keep Last 5 Games
as the default and add All Season Games through the read-only trends endpoint.
`SEASON` uses a null requested count and includes every eligible accepted game
in the selected season and stage. In Game Preview the sample excludes the
selected matchup and all kickoffs at or after it. An unknown matchup kickoff
makes trends unavailable. [Trends API](team-performance-trends.md) ·
[Game Preview trends](team-performance-trends-ui.md).

## Historical team punt counts

Owner approved validation of nflverse weekly `pt_att`, append-only counts tied to
team-stat revisions, an archive-verified backfill under the shared import lock, and
nullable counts in existing team-stat reads. Keep pair identity and preserve zero
as a known count. The migration, grants, and backfill on a live database require
separate approval. See [source evidence and review procedure](team-punts.md).

## Team Punts and Total Game Punts research

Owner approved both punt markets in the shared Game Preview Market Research section.
Use the existing pre-matchup history selection, exact manual thresholds and
push-inclusive samples. Total Game Punts requires both sides of one accepted revision.
See [the punt research contract](team-punts.md#market-research).

## Development activation of team punts

Owner approved the development migration, column-only API grants, and guarded
backfill on December 14, 2026 in America/Phoenix. Development advanced to
`0005_team_punts` after a private backup. The archive review and verification
covered all 3,512 team revisions with zero gaps. The running development API served
both punt markets. [Execution record](team-punts.md#development-execution).

## Private laptop deployment

Owner approved an NFL-only production Compose override and a manual release
command for hosting alongside All-Trackr. A separate Compose project and loopback
port isolate the apps. Caddy serves the compiled NFL frontend and proxies its
same-origin API. Windows Tailscale Serve terminates private HTTPS. PostgreSQL 17
uses a dedicated external volume and retains the existing restricted runtime and
migration roles. The release takes and verifies a logical backup before changing
the live schema or application containers. The database move, grants and data
applies, and live cutover retain their owner review steps.
[Deployment and database transfer](laptop-deployment.md)

## Production NFL data updater

Owner approved an explicit `--production` target for the guarded schedule and
team-statistics updater. The launcher uses the laptop deployment's Compose project,
override and private environment file for readiness, scheduler coordination and
one-shot execution. The production scheduler uses its existing restricted runtime
role and project-specific state volumes. The source database name and independent
default-no import confirmations continue to apply. Production verification is
read-only. [Operator commands](interactive-nfl-update.md)

## Production player data updater

The separate player updater supports explicit production dry run, apply and
recovery. Production uses its own Compose target, private state directory,
standing policy and short-lived restricted writer credentials. The existing
finality, archive, approval, locking and read-only verification contracts apply.
Production provisioning and real writes retain their owner authorization gates.
[Laptop operator commands](routine-player-data-ingestion.md#laptop-production-updates)

## Unified manual NFL update

The unified launcher checks, reviews and applies schedule, team statistics and
player statistics in dependency order. A decline or failure stops later stages.
It resolves the player's approved policy and independent SHA-256 from private
configuration, then reviews and replays one verified capture. Existing default-no
approvals, restricted credentials, transaction locks, finality and recovery
rules continue to apply. [Operator setup](routine-player-data-ingestion.md#laptop-production-updates)

## Policy-bound production player credentials

Owner approved keeping the two existing restricted production logins enabled
between manual updates, with PostgreSQL password expiration at the approved
player policy deadline. The guided setup uses the existing laptop bootstrap
access only after separate operator confirmation. It verifies both writer
roles and the independent API reader, then saves the approved policy, its pin
and private credentials. Routine updates use the existing restricted grants
and operator approvals. Setup and rotation stop while a player journal needs
recovery. Development keeps its short-lived login procedure.
[Laptop setup](routine-player-data-ingestion.md#one-time-setup)


## Routine player ingestion with game completion evidence — 2026-12-15

The owner approved one reviewed player workflow for 2024–2026 across the two
launchers and both environments. Use verified canonical FINAL or a finished
nflverse game ID corroborated by a matching captured schedule record and both
scores. This supports weekly updates while preserving canonical schedule and
chronology. Require eligible, validated games for weekly identity
corroboration. Keep one default-no confirmation for changing player reviews.

The migration allows routine weekly identity rows to keep review and manifest
digests with a null approval digest. This supersedes the earlier routine
policy, manual historical bounds and policy-linked writer expiry. Preserve
previous approval evidence, restricted writer roles and grants, source
archives, audited corrections and both generations of recovery journals.
Manual import and retraction retain their separate authorization contracts.
[Operator steps](routine-player-data-ingestion.md)

## Current-season depth charts and injuries

The owner approved one routine refresh from the nflverse depth charts, weekly
rosters, and injury releases for the current NFL season. Store the latest
team snapshots together in a single PostgreSQL transaction. Use canonical team
aliases and exact GSIS matches across sources. Project rank-one players in their
published formation and position slot and show deeper players as possible
replacements when appropriate. Weekly injury and practice information applies to
the same season, stage, week, and team. A missing game designation is unknown.
Roster designations do not establish game-day activation. Use separate source
asset dates and show the depth chart observation time. Game Preview shows the
snapshot for upcoming matchups. [Feature and updater](depth-charts-and-injuries.md)

### Team tabs and reported injury badges

Show one team's depth chart at a time. Put QB, RB, and WR first within each
offensive formation. Fill an unlisted starter from the same slot's first
reported player and disclose the projection and source rank. Keep Q, D, and O
bound to the matchup-week NFL report. Preserve the specific weekly roster code
in the current snapshot to show IR for verified injured reserve statuses,
including after an identical-source refresh of an older roster projection.
[Coverage and roster evidence](depth-charts-and-injuries.md)
