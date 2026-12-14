# Vertical-Slice Implementation Roadmap

**2026-12-14 — Player Research recovery complete.** [Verified historical backfill](routine-player-data-ingestion.md#development-backfill-verification--2026-12-14) covers 2,546 players and 49,892 observations. Live identifier search and manual-line research work. [Full and partial name search](player-game-log-api.md#development-name-search--december-14-2026) is enabled for all 2,546 labels. Later Week 14 games remain outside the verified capture.

Current game-level planning: [Task 025 updated roadmap](research/task-025-game-research-roadmap.md).
Tasks 023/024 are implemented; Task 025 is documentation only. The new proposed
sequence is Game Total API/UI → Team Total API/UI → Moneyline/Spread API/UI →
supported matchup rankings, then optional reference/filter/navigation extensions.
It replaces unapproved game task numbering below. See the dated player update above.

Task 023: [backend team performance trends](team-performance-trends.md) implements
six L3/L5/L10 averages and optional matchup chronological exclusions. Task 024
frontend integration remains proposed for approval. True completed-before-kickoff
and as-published historical reconstruction remain unsupported.

Latest planning reference (2026-11-17): [Task 022 phased expansion tasks](research/task-022-roadmap.md)
and [verified current inventory](research/task-022-expansion-audit.md). The milestone
history below is retained; its earlier “current” labels are chronological. The new
roadmap is proposed, not blanket implementation approval.

**Status:** Owner reports Milestone 1 and offline team-statistics/reference validation complete. Current approved work is [Task 010 PostgreSQL statistics storage and guarded ingestion](agent-task-010.md). Implementation is written; isolated PostgreSQL runtime acceptance and separately approved development migration/import remain pending. No rankings, unattended scheduling or deployment is authorized.

## Preflight — Research gate (first agent task)

- Follow `docs/agent-task-001.md`; verify prospective free sources, actual data schemas, licensing and 2024–2026 coverage.
- Output documented findings and risks; **no application code**, installs, account creation, secret usage or deployment.
- Owner approval is required before any implementation work.

## Milestone 1 — Complete weekly NFL schedule (first functional vertical slice)

Last completed subset (owner-reported): [Task 009](agent-task-009.md), read-only refresh metadata and dashboard indicator. See [contract, limitations and verification](schedule-freshness.md). The owner reports the latest guarded refresh updated 29 records including 14 newly reported scores; those are user-reported prior-task results.

**Outcome:** The user runs the local environment, opens the app, selects 2024/2025/2026 and season stage/week, sees real game information and opens a basic matchup overview.

Suggested approved tasks (one at a time):

1. Approve source data contract and dev environment plan; inspect sample assets.
2. Establish minimal monorepo dev scaffolding, Docker Compose, config management, CI seed, development PostgreSQL, and migration workflow.
3. Model team/game/season/provider-ID relationships in SQLAlchemy, with Alembic migration and integrity tests.
4. Implement schedule import with validation, last-good-data preservation, idempotency, provenance and tests.
5. Implement FastAPI season/week schedule and lightweight matchup overview responses with API tests.
6. Implement React Router schedule page and basic matchup link with TanStack Query, loading and error states, frontend tests.
7. Run Playwright smoke test; document data counts, source caveats, latency, and all acceptance evidence.

**Acceptance:** All three seasons; regular and postseason selection; correct kickoff timestamps/timezones, home/away names, status and scores when completed; navigable stable game IDs; deep links; no mock production records; schema and import integrity; test results reported. If source has a real data gap, display it and document it, don't fabricate.

Decision 53 permits explicit UNKNOWN status and clearly labeled reported scores when finality is unverified; no invented in-progress/postponed state or kickoff-only finality. The [local validation report](schedule-validation-report.md) supports conditional readiness, subject to retaining declared provenance/digest warnings, handling nonunique `old_game_id` aliases, and rerunning validation on each imported snapshot. The 2026 postseason selector must disclose absent source matchups without synthetic game rows. This evidence does not itself authorize any implementation task.

## Milestone 2 — Team statistics, rankings, matchup context

Current subset: [Task 010 additive storage and guarded ingestion](team-stats-ingestion.md), based on the successful 705-pair real audit and independently reviewed negative sack adjustment. Schema is implemented but not applied in development; ingestion and rankings publication remain separate approval/runtime gates.

- Verify source semantics for passing/rushing yards and *yards allowed* at the game level.
- Add team game stats, canonical relationships and pregame-cutoff calculation endpoints.
- Four ranking definitions; denominators; reverse sorting; team logs and comparisons; matchup research tabs.
- Unit/integration tests for rankings, incomplete/zero games, cutoff correctness, before/after schedule changes.

**Acceptance:** For any 2024–2026 game, all eligible pregame team metrics use games completed before kickoff. Correct top/bottom ranks and sample sizes.

## Milestone 3 — Player research and all feasible player-stat markets

- Validate each of ten required fields and participation eligibility from actual source rows.
- Add player IDs/provider mappings, player/team timelines, player game logs, stat calculations.
- Implement unified player-first/market-first research view, line controls, Recharts charts, TanStack tables, last-5/last-10/season filters.
- Unit tests: DNP exclusion, played-zero inclusion, bye exclusion, integer-line pushes, trades, stage separation, pregame cutoff.

**Acceptance:** Correct sample denominators and push reporting; cached filters safe across players; no silent missing-to-zero conversions. Unsupported markets documented and not invented.

## Milestone 4 — Injury reports and full depth charts where available

- Validate provider update cadence, actual positions, practice participation and designation availability.
- Implement current-state ingesters, mapping, source timestamps and per-section UI with freshness/failure states.
- Mark historical limitations distinctly, avoiding present-day reports falsely represented as historical pregame.

**Acceptance:** Team-wide source-covered injury/depth records, clear coverage gaps, accurate last-updated labels, graceful outages.

## Milestone 5 — Optional free sportsbook integration and manual prop lines

- Reverify provider, quota, free markets, terms and cache/retention permission with explicit owner approval before credentials or paid-risk actions.
- Centralized FastAPI odds adapter with keyed dedup, cooldown, credits/budget cap, rate-limit handling, provider timestamps.
- On-demand only; no background odds refresh. Clear stale/unavailable labels, multiple books when free market coverage exists.
- Manual prop-line entry always operational, with correct hit-rate recalculation independent of odds.

**Acceptance:** Zero paid spend, no unsupported market claims, provider failures cannot break player stat features, quota controls verified against fixtures.

## Milestone 6 — Operational hardening and private deployment

- Daily/wk schedules, reconciliation, retry history, rejected-record review, health endpoints and structured logs.
- Backup retention 7 daily/4 weekly, independent storage and restore rehearsal.
- GitHub Actions CI; manually triggered controlled release with backup, approved migrations, smoke verification.
- Caddy + Tailscale private single origin; secret handling, closed admin/database ports, verified HTTPS, mobile usability.
- Performance benchmarks under controlled load: schedule/matchup p95 <500ms; ranking <1s; player <1.5s; historical comparison <2s.

**Acceptance:** Owner can install, verify, back up, restore, and update private app safely; documentation matches deployed architecture.

## General definition of done for each task

- Task scope and user acceptance criteria are approved.
- Required provider coverage and licensing checks documented.
- Data behavior and error handling match product/statistical invariants.
- Applicable automated tests executed with results reported; no fabricated passing claims.
- Docs and decisions updated, with known risks and user review checkpoint.


## Task 011

Current approved Task 011: read-only accepted statistics API and narrowly approved column SELECT grants. Owner reports Task 010 migrated/imported successfully (705 pairs/1,410 rows, 343 WSL tests). No rankings/frontend or new imports authorized. See [Task 011 acceptance and WSL checks](team-stats-api.md).


## Task 012

Current approved Task 012 implements read-only season category rankings and metadata with existing grants. Owner reports Task 011 complete/merged (374 WSL tests). Historical pregame rankings, frontend and data/permission/schema changes remain excluded. [Contract, acceptance commands and validation](team-rankings-api.md).


## Task 013 — visible rankings research

Current approved frontend slice adds `/rankings` and lightweight `/teams/{uuid}/research` using the existing verified APIs. Owner reports Task 012 merged. [Dashboard contract, changed files and actual validation](team-rankings-dashboard.md) define this review gate. No further backend setup, permissions, imports, historical pregame eligibility or frontend matchup expansion is authorized.


## Task 014 — guarded statistics refresh

Current approved scope: [prepare-only acquisition/validation/comparison and private freshness records](team-stats-refresh.md), using existing guards. Run isolated/runtime acceptance before considering separately authorized manual publication or future unattended-new-pair policy. No automatic scheduling/acceptance, frontend, schema/permission changes or real statistics import is authorized.


## Task 015 — scheduled preparation

Current approved slice: [opt-in dedicated daily scheduler for existing dry-run pipelines](scheduled-nfl-refresh.md), configurable 06:00/18:00 America/Phoenix, persisted private outcomes and no acceptance operations. Owner reports manual real-data pipelines working. Isolated/runtime/clock validation and owner review precede enablement. No source/statistical contract, permission/schema/data/frontend change or automatic publication is authorized.


## Task 016 — Game Preview vertical slice

Approved: extend `/games/:gameId` with four current accepted season comparison categories, ranks/averages/sample coverage and stage controls, plus responsive states/tests. [Scope, eligibility investigation, validation and owner acceptance](game-preview.md). Historical pregame rankings remain unavailable; no backend/schema/permissions/imports or automatic actions.


## Task 017 — game market references

Supported vertical slice: [existing nflverse reference values and exact provisional comparisons](game-betting-markets.md) in Game Preview. Current sportsbook offers and verified historical pregame snapshots are not supported by current evidence; new provider/storage contracts are explicitly approval-gated. Existing rankings/ingestion/data/security are unchanged.
