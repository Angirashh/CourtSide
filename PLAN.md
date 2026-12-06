# CourtSide architecture rework — tracking

Source of truth: `docs/architecture.md`. Work through phases in the order given in its §9;
tick off each step after it ships, with a short note on what was done; commit after each step
(only the files touched for that step — there's unrelated uncommitted work on this branch from
before this task, leave it alone).

## Phase 0 — Foundations
- [x] Add Alembic; revision 0001 = baseline of current prod schema (autogenerate, then verify against prod)
- [ ] Remove `ensure_*` calls from `app/main.py`; drop legacy columns (`tournaments.registration_open`, `users.google_sub`)
- [ ] Switch tests to Postgres (docker service in CI)

## Phase 1 — Core schema rename/rework
- [ ] Rename tables: `players → entries`, then `athletes → players`, then `users → accounts` (single data migration, backup first)
- [ ] Convert enum columns to text + CHECK; drop native enum types
- [ ] Move career stat columns off `players` (old `athletes`) — keep values until Phase 3 backfill verifies
- [ ] Merge `operator_assignments` + `tournament_co_organisers` → `tournament_staff`
- [ ] Matches: split `COMPLETED` tournaments' rows into `matches` (archive, names filled) vs `live_matches`; `scores` JSON → `games`; `is_bye/is_walkover/is_no_result/is_completed` → `status` + `result_type`; `player*_id` → `side*_entry1_id`
- [ ] `team_tie_games` → `live_matches`/`matches` with `tie_id`; team player ids → side entry columns
- [ ] TBD placeholder entries → `side*_source` on matches; delete placeholder entries
- [ ] `preferred_format` CSV → `preferred_formats text[]`; `tournament_date` → `starts_at`
- [ ] Update SQLAlchemy models, Pydantic schemas, services, routes; keep API response shapes stable where possible

## Phase 2 — Live scoring
- [ ] New `app/live/` package: `state.py`, `store.py`, `broadcaster.py`, `point_buffer.py`, `recovery.py`, `routes.py`
- [ ] Operator endpoints (§6.2) + viewer snapshot/SSE endpoints (§6.5)
- [ ] Frontend: operator scoring screen (IndexedDB outbox + seq), viewer page on SSE
- [ ] Retire `services/live_listener.py` / `live_updates.py` (Postgres NOTIFY) — not needed with one process

## Phase 3 — Read models
- [ ] Create Layer B tables: `player_profile`, `player_tournament_results`, `player_match_history`, `tournament_summary`
- [ ] Implement close pipeline (`POST /tournaments/{id}/close`) + `rebuild_tournament_read_models` + rating system
  - OPEN decision blocking this: Elo (default) vs Glicko-2, K values — confirm with owner before coding ratings
- [ ] Backfill: run rebuild for every closed tournament in date order; compare totals with old athlete stats; drop old stat columns
- [ ] Switch profile/history/leaderboard/tournament-history endpoints to read tables

## Phase 4 — Hosting move
- [ ] Specified in `docs/DEPLOYMENT_AWS.md` (doesn't exist in this repo yet — create or confirm location/contents before this phase). Independent of Phases 1–3; can ship before/after/alongside.

## Phase 5 — Cost
- [ ] `schedule_runs`, `court_bookings`, `tournament_expenses` tables
- [ ] Organiser cost report (planned vs actual, per-player cost) — plain query, no read model needed

## Open decisions (architecture.md §11) — resolve before the phase that needs them
1. Rating system: Elo (default) vs Glicko-2; K values — blocks Phase 3
2. Game end: explicit operator confirmation (default) vs auto-complete on legal winning score — blocks Phase 2 UI
3. Default scoring rules per category (e.g. 15-point for friendlies?)
4. Doubles in INDIVIDUAL tournaments — schema supports it, fixture engine doesn't yet
5. ~~Frontend hosting~~ — settled in `docs/DEPLOYMENT_AWS.md`
6. When to add Redis + a second server (trigger: >1 tournament live at once regularly with >500 viewers each, or need zero-downtime deploys)
7. ~~Instance size/type~~ — settled in `docs/DEPLOYMENT_AWS.md`

## Notes
(running log — update after every step with exactly where things stand)

- **2026-12-06, Phase 0 step 1 done.** Added `alembic` to `backend/requirements.txt`, scaffolded
  `backend/alembic/` (`alembic init`), wired `alembic/env.py` to `app.db.models.Base.metadata` and
  to `app.core.config.settings.DATABASE_URL` (with the same `postgres://` → `postgresql://` fixup
  `app/db/session.py` does), so migrations always target whatever DB the app itself is configured
  for — nothing hardcoded in `alembic.ini`. Generated revision `bfc3216e3834` ("baseline of current
  schema") by autogenerating against a throwaway empty SQLite file (not the real `.env`
  `DATABASE_URL` — never touched that), so the diff is "create everything in `models.py`" rather
  than a diff against real data. This was **not run/verified against the actual Supabase prod
  DB** — I have no credentials for it in this session. Before relying on this baseline:
  owner should run `alembic upgrade head` against a scratch Postgres (or diff the generated SQL
  by eye) and confirm it matches the live schema.
  - Backend test suite still green (139 passed) after this change — nothing in `app/` was touched,
    only new `alembic/` files + `requirements.txt`.
  - **Not done yet** (deliberately left for the next two checklist items, not bundled in here):
    `app/main.py` still calls `Base.metadata.create_all()` and all the `ensure_*` patch functions —
    those stay until the next step removes them. Local/existing dev DBs (including prod) should be
    `alembic stamp head` (not `upgrade head`) the first time, since their tables already exist;
    only a genuinely fresh empty DB should `upgrade head` to create tables via Alembic.
  - Next step: "Remove `ensure_*` calls from `app/main.py`; drop legacy columns
    (`tournaments.registration_open`, `users.google_sub`)" — note neither of those two legacy
    columns actually exists in current `models.py`/`migrations.py`, so that part of the item may
    already be moot; will confirm when picking this up.
