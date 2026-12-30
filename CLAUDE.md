# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## How to work on multi-step tasks
- Before starting any non-trivial task, write a plan to PLAN.md as a checklist.
- Do one step at a time. After finishing each step, tick it off in PLAN.md
  and add a short note about what was done.
- At the start of every session, check PLAN.md. If it has unchecked steps,
  read the notes and continue from the first unchecked step. Don't redo finished steps.
- If you stop mid-step, write in "Notes" exactly where you stopped.

## 1. What the app does

**Courtside** is a racquet-sport (badminton-style, 21-point games) tournament management platform with three
user roles:
- **Organiser** — creates tournaments, manages the roster, configures courts, generates the match
  schedule, invites operators/co-organisers, and runs the event end-to-end.
- **Operator** — court-side staff who log in with a tournament-scoped PIN and score matches on a
  tablet/phone (start match → enter game scores → submit).
- **Player** — signs in with Google, builds a public athlete profile with lifetime career stats, registers
  for tournaments, and tracks their next match / team lineup.

It supports individual formats (`GROUP_KNOCKOUT`, `SWISS_KNOCKOUT`, `KNOCKOUT`, `ROUND_ROBIN`) and a team
format (`TEAM_FRIENDLY`, singles/doubles "ties" between two sides), with a CP-SAT solver assigning
matches to courts/time slots to minimize both tournament duration and court rental cost. Spectators get a
public, no-login tournament page with live score updates.

## 2. Tech stack

**Backend** (`backend/`) — Python 3.11, FastAPI, SQLAlchemy (sync), Pydantic v2 (`pydantic-settings`).
- DB: Postgres everywhere (`DATABASE_URL`) — Lightsail Postgres 17 in production, Supabase on the
  backup stack (see Hosting), a local Postgres for dev/tests. Schema is managed by Alembic
  (`backend/alembic/`).
- Scheduling: Google OR-Tools (`ortools`) CP-SAT solver + `networkx`.
- Async jobs: no persistent worker/broker. Schedule generation (`app/services/schedule_job/`) is
  a pure `compute_schedule` function dispatched either by a FastAPI `BackgroundTasks` callback in
  this same process (`SCHEDULER_BACKEND=local`, dev) or an AWS Lambda invoked via `boto3`
  (`SCHEDULER_BACKEND=lambda`, prod — `backend/scheduler_lambda/`), reporting back over an
  HMAC-signed internal callback route (`routes_internal.py`). No Celery/Redis any more.
- Auth: custom JWT (`pyjwt`, HS256) for organiser/operator sessions; PIN hashed with PBKDF2-HMAC-SHA256
  (`app/core/security.py`). Player auth is Google Identity Services (ID token verified against Google's
  `tokeninfo` endpoint, `app/services/google_auth.py`) — no password.
- Realtime: Postgres `LISTEN`/`NOTIFY` fanned out over SSE (see Architecture).
- Error tracking: Sentry (`sentry-sdk[fastapi]`), only initializes if `SENTRY_DSN` is set.
- File import: `pandas` + `openpyxl` for Excel/CSV roster uploads.
- Testing: `pytest` (backend/tests/) against a real Postgres (`TEST_DATABASE_URL`, default
  `postgresql://localhost:5432/courtside_test`); CI runs a Postgres service container.

**Frontend** (`frontend/`) — React 19 + TypeScript + Vite 8.
- Styling: Tailwind CSS v4 (`@tailwindcss/vite`, CSS-first `@theme` tokens in `src/index.css`), Radix UI
  primitives hand-rolled shadcn-style in `src/components/ui/`.
- Server state: TanStack React Query v5 (all server data — no Redux/global data store).
- Client state: Zustand (`src/stores/auth-store.ts`) — just auth session, persisted to localStorage.
- Forms: react-hook-form + zod (`@hookform/resolvers`).
- Routing: react-router-dom v7, `createBrowserRouter`, route-level `lazy()` code splitting.
- Animation: framer-motion; `@react-three/fiber` + `@react-three/drei` + `three` for a 3D court visual.
- HTTP: axios (`src/lib/api/client.ts`), bearer token injected via interceptor.
- Fonts: Hanken Grotesk is current brand (see `frontend_design_philosophy` — Bebas Neue/Fraunces/Barlow
  packages are still installed but no longer the active brand font).
- Lint: `oxlint` (not ESLint). Build: `tsc -b && vite build`.
- Toasts: `sonner`.

**Hosting**: two stacks run side by side. Both use the same Vercel project and build, and the same
Google OAuth client ID. Which backend a request reaches depends only on the domain it came in on
(host-conditional rewrites in `frontend/vercel.json`).

*Production (AWS)*: `https://courtsidesport.com` (+ `www`). Live since 2026-12-30.
- Frontend: Vercel; `/api/*` on these two hosts is proxied to `https://api.courtsidesport.com`.
- Backend: one AWS Lightsail instance (ap-south-1, `/opt/courtside`) running
  `deploy/docker-compose.prod.yml`: `postgres` (17-alpine, no published ports), `api`
  (`backend/Dockerfile`), `caddy` (TLS for `api.courtsidesport.com`, `deploy/Caddyfile`), and `backup`
  (hourly `pg_dump` → S3 bucket `courtside-backups-<account-id>`).
- Scheduling: AWS Lambda `courtside-scheduler` (`backend/scheduler_lambda/`, arm64 image in ECR).
- Setup/ops reference: `deploy/aws/README.md`; restore: `deploy/scripts/restore.sh`; the one-time
  migration procedure: `deploy/CUTOVER.md`; design: `docs/deployment_aws.md`.
- DNS: BigRock. `@` and `www` → Vercel, `api` → the Lightsail static IP.

*Backup (Render + Supabase)*: `https://courtside-psi.vercel.app`. Kept permanently as a cold
fallback (owner decision) — do not delete `render.yaml` or the Render/Supabase projects.
- Frontend: the same Vercel project; every host not matched above falls through to the Render rule.
- Backend: Render (`render.yaml`, `backend/Dockerfile`, free plan — sleeps after 15 min idle).
- DB: Supabase Postgres. Its data is frozen as of the 2026-12-30 migration — production writes go
  only to Lightsail, so the two databases drift apart from then on.

## 3. How to run it

**Backend** (from `backend/`):
```
pip install -r requirements.txt
uvicorn app.main:app --reload          # dev server, http://127.0.0.1:8000, docs at /docs
python -m pytest tests                 # full suite
python -m pytest tests/api/test_match_score_correction.py   # single file
python -m pytest tests -k test_name    # single test by name
```
Schema changes go through Alembic (`backend/alembic/versions/`): `alembic revision -m "..."`, then
`alembic upgrade head`. The app no longer creates or patches tables at startup. In deployed
environments the container's `CMD` runs `alembic upgrade head` before starting uvicorn
(`backend/Dockerfile`), so a deploy applies pending migrations.

**Frontend** (from `frontend/`):
```
npm install
npm run dev        # Vite dev server, http://localhost:5173
npm run build      # tsc -b && vite build
npm run lint        # oxlint
npm run preview
```
No frontend test runner is configured (no Jest/Vitest in `package.json`); `frontend/.verify/` holds
Playwright-driven manual verification scripts (`drive.mjs`, `drive-operator.mjs`) that screenshot flows,
not a `test` script wired into CI.

**CI** (`.github/workflows/ci.yml`): on push/PR to `main`/`dev` — backend job runs `pytest tests` and
fails if `app.main`'s import graph pulls in `ortools`; `lambda-image` job builds the scheduler Lambda image
(arm64, no push) and runs `tests/test_lambda_package_isolation.py`; frontend job runs
`npm run lint && npm run build`. No E2E/Playwright step in CI.

**Deploy** — what a merge to `main` does on each stack:
- *Frontend (both stacks)*: Vercel deploys automatically. One build serves both domains.
- *Production backend (Lightsail)*: **not automatic** — one click: GitHub → Actions → "Deploy API to
  Lightsail" → Run workflow (`.github/workflows/deploy-api.yml`; SSHes in with a deploy-only key, pulls
  `main`, rebuilds `api`, waits for `/health`). Manual fallback from the Lightsail browser console:
  `cd /opt/courtside && git pull --ff-only && cd deploy && sudo docker compose -f
  docker-compose.prod.yml up -d --build api`. Restarting `api` drops open SSE connections — never deploy
  during a live tournament.
- *Production scheduler (Lambda)*: `.github/workflows/deploy-scheduler.yml` runs on pushes touching
  `fixture_engine/`, `scheduling_engine/`, `schedule_job/` or `scheduler_lambda/` (or manually), but only
  works once the `AWS_DEPLOY_ROLE_ARN` repo secret exists (not set up yet).
- *Backup backend (Render)*: auto-deploys on any `backend/**` change (`render.yaml` `buildFilter`), and
  so applies new Alembic migrations to Supabase on its own.

**Required env vars** — backend (`backend/.env`, see `backend/.env.example`):
`DATABASE_URL`, `JWT_SECRET_KEY`, `GOOGLE_CLIENT_ID`, `MSG91_AUTH_KEY`,
`MSG91_OTP_TEMPLATE_ID`, `SENTRY_DSN`, `SENTRY_ENVIRONMENT`, `LISTEN_DATABASE_URL`, `CORS_ORIGINS`, `DEBUG`.
On Lightsail production (`docs/deployment_aws.md` WI-4), also `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`,
`SCHEDULER_BACKEND`, `SCHEDULER_LAMBDA_NAME`, `SCHEDULER_CALLBACK_URL`, `SCHEDULER_CALLBACK_SECRET`,
`AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` — see `deploy/.env.example`.

**Required env vars** — frontend (`frontend/.env`): `VITE_GOOGLE_CLIENT_ID` (read in
`components/auth/google-signin-button.tsx`; must match the backend's `GOOGLE_CLIENT_ID`). Note:
`frontend/.env.example` doesn't actually list this var — it only has a stray commented-out
`CLIENT_SECRET` line — so don't rely on that file alone when setting up a new environment.

## 4. Folder structure

```
backend/
  app/
    main.py              FastAPI app: lifespan (DB migrations + SSE listener startup), CORS, routers
    core/                config.py (Settings/env vars), security.py (JWT/PIN hashing), exceptions.py,
                          phone.py (phone normalization, dormant OTP path)
    db/
      models.py          SQLAlchemy models (single source of truth for the schema)
      session.py         Engine/SessionLocal setup
    api/                 routes_*.py — one FastAPI router per resource; dependencies.py (auth/DB deps)
    schemas/             Pydantic request/response models, one file per resource
    services/
      fixture_engine/    Pure-logic match generators (group/swiss/knockout/round-robin/team) — no DB
      scheduling_engine/ cp_sat_solver.py (OR-tools court/time assignment), heuristics.py
      match_progression.py   Resolves a match result, propagates knockout winners, transitions stages
      standings.py        BWF group standings + Swiss Buchholz/Sonneborn-Berger tiebreakers
      team_competition.py / team_progression.py   Team-tie equivalents of the two above
      live_listener.py / live_updates.py   Postgres LISTEN/NOTIFY -> SSE fan-out
      athlete_cache.py    In-process exact-invalidation cache for athlete profile reads
      court_queues.py, podium.py, round_labels.py, google_auth.py, otp_service.py
      schedule_job/      compute.py (pure, DB/FastAPI-free schedule computation), apply.py/backend.py
                          (ScheduleRun persistence + local/lambda dispatch) — docs/deployment_aws.md
  tests/                 pytest; api/ (route-level) and services/ (engine unit tests)
  scripts/               One-off dev scripts (simulate_tournament.py, play_tournament.py, reset_db.py,
                          test_scheduler.py, etc.) — not part of the app, run manually
  scheduler_lambda/      AWS Lambda package wrapping schedule_job/compute.py for prod (own
                          Dockerfile/requirements, no FastAPI/SQLAlchemy — docs/deployment_aws.md WI-3)
  sample_data/, scripts_output/   Sample roster files / generated output for the scripts above

frontend/
  src/
    pages/               Route-level screens, grouped by role: organiser/, operator/, player/, public/, auth/
    components/
      layout/             app-shell.tsx (organiser), operator-shell.tsx, public-shell.tsx — per-role chrome
      tournament/         Organiser-facing tournament-detail tabs (roster, schedule, courts, operators...)
      fixtures/           Bracket tree, group standings, swiss ladder, team fixture visualizer
      player/, public/, auth/, brand/, three/   Role- or feature-scoped components
      ui/                 Hand-rolled Radix-based primitives (button, dialog, select, tabs, ...)
    hooks/                One file per resource, wraps React Query (useTournaments, useMatches, ...)
    lib/api/              One file per resource: typed axios calls (tournamentsApi, matchesApi, ...)
    lib/client.ts          axios instance + auth header interceptor + error extraction
    stores/auth-store.ts   Zustand, persisted session (token/user/tournamentId)
    routes/               router.tsx (route tree), protected-route.tsx (role gate)
    types/api.ts          Shared TS types mirroring backend Pydantic schemas
  public/                 Static assets (brand SVGs, favicon, hero images)
  .verify/                Manual Playwright screenshot-driven verification scripts, not CI tests

docs/API_REFERENCE.md     Authoritative endpoint list + realtime push architecture — read this first
backend/alembic/          Alembic migrations (schema source of truth for deployed DBs)
deploy/                   Production (Lightsail) stack: docker-compose.prod.yml, Caddyfile, postgres.conf,
                          backup/ (hourly pg_dump → S3), scripts/ (bootstrap, restore, row-count compare),
                          aws/ (IAM/budget JSON + setup README), CUTOVER.md (one-time migration runbook)
render.yaml               Backup stack's Render blueprint (backend only) — keep, see Hosting
```

Not part of the app (gitignored, skip when exploring): `Tournament-Hub/` (a separate nested git repo/side
project), `Test Data/` (scratch CSVs), `brag-output/` (generated promo-video artifacts).

## 5. Architecture

**Request flow** (production): Vercel-hosted SPA on `courtsidesport.com` → axios (`baseURL: /api/v1`) →
Vercel rewrite → Caddy on Lightsail (`api.courtsidesport.com`) → FastAPI → SQLAlchemy sync session →
Lightsail Postgres. (Backup stack: `courtside-psi.vercel.app` → Vercel rewrite → FastAPI on Render →
Supabase.) All routes live under `settings.API_V1_STR` (`/api/v1`),
mounted in `main.py`. Auth is a bearer JWT decoded per-request in `api/dependencies.py`
(`get_current_user`), carrying `role` and, for operators, a `tournament_id` the token is scoped to.
Authorization for tournament-scoped actions goes through `ensure_tournament_access()` in the same file.

**Realtime**: a handful of mutating routes (match/game score, start, no-result, player withdraw, court
reschedule, schedule generation, start/end tournament) call
`live_updates.notify_tournament_changed(db, tournament_id)` right before commit, which does a
`pg_notify`. One long-lived background task (`live_listener.run_listener`, started in `main.py`'s
`lifespan`) holds a dedicated session-mode Postgres connection, `LISTEN`s, and fans each notification out
to in-process `asyncio.Queue`s per tournament. The public SSE route
(`GET /public/tournaments/{id}/events`, `routes_public.py`) streams from that queue; the frontend's
`useLiveTournamentEvents` (`use-public.ts`) opens an `EventSource` and invalidates the relevant React
Query keys on every message (the message carries no payload — it's just a wake-up). Everything not on
this push path falls back to interval polling (see `docs/API_REFERENCE.md` for exact intervals per hook).
If `LISTEN_DATABASE_URL` is unset, the listener never starts and the frontend's polling carries the app.

**Key data flows:**

1. **Creating a tournament & generating the schedule** — `create-tournament-page.tsx` →
   `useCreateTournament` → `POST /tournaments` (`routes_tournaments.py::create_tournament`), then roster
   import/registration (`routes_players.py`), then `schedule-dialog.tsx` →
   `POST /tournaments/{id}/generate-schedule` (`routes_tournaments.py::generate_tournament_schedule`,
   the largest route in the file, ~265 lines) — builds per-format template matches
   (`_build_group_template_matches` / `_build_swiss_template_matches` / `_build_knockout_template_matches`
   / `_build_team_template_matches` / `_build_round_robin_template_matches`), which call into
   `FixtureEngine` (`services/fixture_engine/fixture_engine.py`), then hands the match list to
   `CourtScheduler.schedule_matches` (`services/scheduling_engine/cp_sat_solver.py`) for court/time
   assignment, persists `Match`/`TeamTieGame` rows and a `schedule_summary` JSON snapshot on `Tournament`.
2. **Scoring a match (operator)** — `operator-matches-page.tsx` → `score-dialog.tsx` →
   `useSubmitMatchScore` → `POST/PATCH /matches/{id}/score` (`routes_matches.py`) →
   `match_progression.finalize_match_result` — sets winner/scores, flushes, then
   `_propagate_knockout_winner` (fills the next bracket match's TBD slot) and, for GROUP/SWISS stages,
   `_check_and_transition_groups` / `_check_and_transition_swiss` (advances to the next stage once every
   match in the current one is done) — then notifies via `live_updates`.
3. **Player self-registration & profile** — Google sign-in (`google-signin-button.tsx`) →
   `POST /auth/player/google` (`routes_player_auth.py`) → `google_auth.verify_google_id_token` → creates
   or links a `User(role=PLAYER)` to an `Athlete` by email → `POST
   /tournaments/{id}/players/self-register` (`routes_players.py`) creates a `Player` roster row linked to
   that `Athlete`.
4. **Live spectating** — `tournament-live-page.tsx` → `usePublicTournament` (SSE via
   `useLiveTournamentEvents` + 45s polling backstop) → `GET /public/tournaments/{id}` /
   `.../standings` / `.../team-standings` (`routes_public.py`, no auth) — standings computed on read by
   `StandingsEngine` / `team_competition.py`, not stored.
5. **Ending a tournament** — `tournament-lifecycle-actions.tsx` → `POST /tournaments/{id}/end`
   (`routes_tournaments.py::end_tournament`) — the single point where `Athlete` lifetime career stats
   (`matches_played`/`won`/`lost`, `ranking_points`, `tournaments_played`) are updated and
   `athlete_cache` entries invalidated.

## 6. Data model

All in `backend/app/db/models.py` (SQLAlchemy, string PK IDs with type-prefixed UUIDs, e.g. `TOURN_`,
`M_`, `P_`, `ATH_`, `USR_`):

- **User** — login identity for all three roles (`UserRole`: ORGANISER/OPERATOR/PLAYER). Organisers have
  `pin_hash`; operators authenticate via `OperatorAssignment.pin_hash` instead; players via Google (no
  password). `is_approved`/`is_superadmin` gate organiser self-signup. `athlete_id` links a PLAYER user to
  the global `Athlete` registry.
- **OperatorAssignment** — grants a User(OPERATOR) a PIN scoped to one `Tournament`; revocable.
- **TournamentCoOrganiser** — grants a second ORGANISER full parity on someone else's tournament (no PIN,
  just a link).
- **Athlete** — global registry independent of any tournament: lifetime `ranking_points`,
  `tournaments_played`, `matches_played/won/lost`, contact info for dedup.
- **Tournament** — format (`TournamentFormat`), `tournament_type` (INDIVIDUAL/TEAM), `status` lifecycle
  (DRAFT → SCHEDULING → IN_PROGRESS → COMPLETED), `registration_status` (separate gate for public
  self-registration), `schedule_summary` JSON snapshot of the last CP-SAT run, owns `Court`/`Player`/
  `TournamentTeam`/`TeamTie`/`Match`/`OperatorAssignment`/`TournamentCoOrganiser` (cascade-deleted).
- **Court** — belongs to a Tournament; `available_from_minutes` lets individual courts open later.
- **Player** — a tournament-specific **roster slot**, not the person: `athlete_id` nullable (NULL =
  unresolved TBD bracket placeholder, e.g. `"TBD_Seed_1"`). Carries per-tournament `seed`,
  `is_withdrawn`, `final_placement`. `team`/`is_captain`/`team_id` are TEAM_FRIENDLY-only fields.
- **TournamentTeam** — a team within a TEAM tournament; `players` is its roster.
- **TeamTie** — a fixture between two `TournamentTeam`s (team_type tournaments' equivalent of `Match`);
  owns ordered **TeamTieGame** rows (one singles/doubles game each, with its own court/scores/status).
- **Match** — the individual-format fixture: `stage` (GROUP/SWISS/KNOCKOUT/CROSSOVER/ROUND_ROBIN),
  `player1_id`/`player2_id`/`winner_id` (FKs to `Player`, i.e. roster slots), `scores` JSON
  (`[{"p1":21,"p2":18}, ...]`), `is_bye`/`is_walkover`/`is_no_result` flags distinguishing why a match has
  no real result, `operator_id` audit trail.

Relations: `Tournament 1—N Court/Player/TournamentTeam/TeamTie/Match`; `TournamentTeam 1—N Player` (via
`team_id`) and `1—N TeamTie` (via team1_id/team2_id, loosely typed as strings to allow unresolved `TBD_*`
knockout placeholders); `Athlete 1—N Player` across tournaments (career history); `User 1—N
OperatorAssignment` and `1—N Tournament` (as organiser).

## 7. External integrations

- **Google Identity Services** — player sign-in. Frontend: `components/auth/google-signin-button.tsx`.
  Backend: `services/google_auth.py` verifies the ID token via Google's `tokeninfo` endpoint;
  `api/routes_player_auth.py` consumes it. Config: `GOOGLE_CLIENT_ID` (backend) must exactly match
  `VITE_GOOGLE_CLIENT_ID` (frontend).
- **MSG91** (SMS OTP) — wired but dormant (`services/otp_service.py`, `core/phone.py` for `+91` number
  normalization, `MSG91_AUTH_KEY`/`MSG91_OTP_TEMPLATE_ID`). Kept for reintroducing phone-based sign-in at
  scale; no live route currently calls it.
- **Sentry** — error/perf tracking, initialized conditionally in `app/main.py` on `SENTRY_DSN` presence
  (10% trace sampling). Backend only; no frontend Sentry integration found.
- **Postgres** — production is the `postgres` container on Lightsail, where `DATABASE_URL` and
  `LISTEN_DATABASE_URL` both point straight at it (no pooler). The backup stack uses **Supabase Postgres**,
  accessed two ways: `DATABASE_URL` (transaction-mode pooler, port 6543, normal request traffic) and
  `LISTEN_DATABASE_URL` (session-mode pooler, port 5432, dedicated to the `live_listener` background task —
  transaction pooling can't hold a `LISTEN` connection open).
- **AWS Lambda scheduler** (`SCHEDULER_BACKEND=lambda`, prod) — `backend/scheduler_lambda/` packages
  `schedule_job/compute.py` into a container image; the API invokes it via `boto3`
  (`AWS_REGION`/`SCHEDULER_LAMBDA_NAME`), and it POSTs its HMAC-signed result back to
  `routes_internal.py` (`SCHEDULER_CALLBACK_URL`/`SCHEDULER_CALLBACK_SECRET`). See
  `docs/deployment_aws.md` WI-2/WI-3 and `deploy/aws/README.md` for setup.
- **Figma MCP server** (`.mcp.json`) — dev tooling only (figma-developer-mcp), not an app runtime
  integration.

## 8. Conventions

- **File/module naming**: kebab-case for frontend files (`score-dialog.tsx`), snake_case for backend
  (`routes_matches.py`). One router/schema/hook/api file per resource, mirrored by name across
  `api/routes_X.py` ↔ `schemas/X.py` ↔ `lib/api/X.ts` ↔ `hooks/use-X.ts`.
- **IDs**: every table's PK is `default=lambda: f"{PREFIX}_{uuid.uuid4().hex[:8]}"` — short, typed,
  human-greppable string IDs, not raw UUIDs or autoincrement ints.
- **Error handling (backend)**: domain errors raise a `TournamentAppException` subclass
  (`SchedulingConflictError`, `TournamentStateError`, `ResourceNotFoundError` — `core/exceptions.py`),
  caught by a single registered handler that returns a consistent `{error, message, path}` JSON body.
  Plain `HTTPException` is used for auth/authorization failures (`api/dependencies.py`).
- **Error handling (frontend)**: `extractErrorMessage()` (`lib/api/client.ts`) normalizes any axios error
  (FastAPI validation errors, `TournamentAppException` bodies, network errors) into one string for
  toast display; 401 responses clear the auth session via the axios response interceptor.
- **State management**: server data is **always** React Query, never duplicated into component state or
  Zustand; Zustand is reserved for the single cross-cutting client concern (auth session). Query keys
  follow a `{resource}Keys.all` / `{resource}Keys.detail(id)` factory pattern per hook file (see
  `hooks/use-tournaments.ts`).
- **Comments as rationale, not description**: both backend and frontend lean heavily on docstrings/comments
  explaining *why* a non-obvious decision was made (migration ordering, pooler port choices, cache
  invalidation timing) rather than restating what the code does — match this style rather than terse code
  with no comments.
- **Schema changes ship as Alembic migrations**: any model change needs a matching revision in
  `backend/alembic/versions/` — the app never creates or alters tables itself.
- **Pure logic kept out of the DB layer**: `services/fixture_engine/` and parts of `standings.py` operate
  on plain dataclasses (`services/fixture_engine/datatypes.py`), not SQLAlchemy models, so bracket/standing
  logic is unit-testable without a DB (see `tests/services/`).

## 9. Current state

- Backend has substantial test coverage (`backend/tests/api/` + `tests/services/`, run in CI) covering
  auth, player import, round-robin/team-friendly formats, score correction, withdrawals, court
  rescheduling. No frontend automated tests — `.verify/` is manual Playwright screenshotting, not asserted
  CI coverage.
- No TODO/FIXME/HACK markers found anywhere in `backend/app` or `frontend/src` — the codebase appears to
  have intentionally resolved rather than parked incomplete work. Treat any oddity as deliberate (check the
  surrounding comment) rather than assuming it's unfinished.
- **Schedule generation is asynchronous, not synchronous** — `generate_tournament_schedule` queues a
  `ScheduleRun` row and returns 202 immediately; the actual CP-SAT solve happens via `schedule_job/`,
  dispatched either to a same-process `BackgroundTasks` callback (dev) or an AWS Lambda (prod) — see
  `docs/deployment_aws.md` WI-1/WI-2/WI-3. There is no Celery/Redis in this codebase any more.
- **MSG91 OTP phone sign-in is dormant** — fully implemented (`otp_service.py`, `phone.py`,
  config vars) but no current route path uses it; Google sign-in is the live player-auth method.
- **Realtime push degrades gracefully** — if `LISTEN_DATABASE_URL` is unset (often true in local dev),
  live push is silently off and the frontend's polling backstops carry the whole app; this is intentional,
  not broken.
- Frontend brand/design system was recently repainted (charcoal + "ember" orange, Hanken Grotesk,
  rounded corners) — old token names (`navy-*`, `cream-*`) are kept for a few still-referenced roles even
  though they're no longer the primary page-surface palette; see the large comment block atop
  `frontend/src/index.css`.

## 10. Gotchas

- **Two Supabase connection strings, not one** (backup stack only): `DATABASE_URL` must be the
  transaction-mode pooler (port 6543); `LISTEN_DATABASE_URL` must be the session-mode pooler (port 5432). Using the wrong one for
  `LISTEN_DATABASE_URL` breaks live push silently (it just reconnects forever) rather than erroring loudly.
- **`User` uniqueness is per-role, not global**: the same email/phone can have both an ORGANISER account
  and a PLAYER account (see the comment on `ix_users_email_role` in `models.py`) — don't assume one
  email = one user.
- **`Player` is a roster slot, not a person**: a `Player` row can be a TBD placeholder
  (`is_placeholder=True`, `athlete_id=None`) waiting for a knockout slot to resolve. Always check
  `athlete_id`/`is_placeholder` before treating `Player.name` as a real identity.
- **Only two routes are truly `async def`** (the SSE stream and the file upload) — everything else is sync
  `def` and relies on FastAPI's thread pool; don't assume `async def` by default when adding routes, follow
  the existing pattern per `docs/API_REFERENCE.md`'s explicit table.
- **`registration_status` and `status` are independent gates**: a tournament can be `DRAFT` while
  `registration_status=OPEN` (still being set up but already taking public signups). Don't conflate them.
- **`is_walkover` vs `is_no_result` vs `is_bye`** on `Match` are three distinct "no real result" reasons
  with different downstream behavior (`is_no_result` matches are excluded from standings/stats entirely
  and are only valid for ROUND_ROBIN/CROSSOVER, which have no bracket to break).
- **Migrations reach the two stacks at different times** — Render auto-deploys any `backend/**` change and
  runs `alembic upgrade head` on Supabase straight away; Lightsail only migrates when someone deploys it by
  hand. Keep migrations backward-compatible with the code already running on the stack that hasn't
  deployed yet.
- **Production backend deploys are manual** — merging to `main` updates the frontend on both domains
  right away, but the Lightsail API keeps running the old code until it's redeployed. A frontend change
  that needs a new API endpoint will break on `courtsidesport.com` until then.
- **Lightsail and Supabase use the same Postgres major version (17)** — the dump/restore and backup
  tooling (`postgres:17-alpine`) must match the server, or `pg_dump` aborts with a version mismatch.
- **Rewrite order in `frontend/vercel.json` matters** — Vercel uses the first match, so the
  `courtsidesport.com` host rules must stay above the catch-all Render rule.
- **`frontend/.env.example` is stale** — it doesn't list `VITE_GOOGLE_CLIENT_ID`, the one env var the
  frontend actually reads (`import.meta.env.VITE_GOOGLE_CLIENT_ID`), even though it's required for
  player sign-in to work.
- **`Tournament-Hub/` at the repo root is an unrelated nested project** (own `.git`, pnpm workspace,
  Replit config) — gitignored and explicitly called out in `.gitignore` as not part of this app; don't
  explore it when answering questions about "the codebase."
- **No single deploy manifest** — production backend is `deploy/docker-compose.prod.yml` (+ the scheduler
  Lambda), backup backend is `render.yaml`, and the frontend for both is `frontend/vercel.json`.

## 11. UI work: follow the Courtside design system

**Before building or changing any UI, read `docs/design-system.md`.** Token values are in
`frontend/src/index.css`.

Courtside's design system **takes priority over any generic design skill** in this repo (impeccable,
minimalist-ui, industrial-brutalist-ui, apple-design, high-end-visual-design, gpt-taste,
redesign-existing-projects, etc.). Use those skills for craft and review, but never to introduce new
colours, fonts, radii or a different visual style. "Bolder" or "more delightful" means within this
system.

Non-negotiables:
- **Mobile first**: design at 390px wide. Courtside is used on phones in sports halls on weak Wi-Fi.
- **Tokens only**: no hex/rgb values, no `bg-[#…]`, no raw Tailwind palette colours (`bg-amber-400`).
  Missing colour → add a named token to `index.css` first.
- **Tap targets ≥ 44px** (`h-11` / `size-11`), primary CTAs 48px (`h-12`).
- **Text ≥ 11px**, prefer `text-xs` for labels. **No text fainter than `text-court-cream/60`.**
- **One `ember-500` primary action per view.** `signal` green = live only.
- **Reuse `frontend/src/components/ui/`** before creating components.
- **Every data view handles loading, empty, error and offline** (see section 6 of the doc). Never show
  "Nothing live right now" when a request failed.
- Scores, ranks and countdowns use `tabular-nums`.
- Warm, brief, sentence-case copy (section 10 of the doc).

**Checks:**
- A Claude Code hook runs `frontend/scripts/check-design.mjs` after every edit. **If it reports
  violations, fix them before moving on.** Only use a `design-allow: <reason>` comment for genuine
  exceptions (third-party brand colours, WebGL).
- Before finishing frontend work, run in `frontend/`: `npm run lint`, `npm run lint:design`,
  `npm run build`.
- For UI changes, run `/courtside-ui-review` before you say you're done.
- Never grow `frontend/scripts/design-baseline.json`. Only shrink it, with `--update-baseline`, after
  fixing items.
