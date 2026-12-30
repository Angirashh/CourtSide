# CourtSide — AWS Deployment Plan (v1)

> **Audience:** Claude Code (or any engineer) implementing the move of `github.com/Angirashh/CourtSide` from Render + Vercel + Supabase to AWS.
> **Status:** agreed with the owner on 2026-12-05.
> **Suggested location in repo:** `docs/DEPLOYMENT_AWS.md`.
> **Relationship to `docs/ARCHITECTURE.md`:** that document is the long-term data and architecture rework. This one is the **hosting plan**, and it expands Phase 4 ("AWS move") of that rework. It also settles two open decisions there: #5, frontend hosting (now **Amplify**), and #7, instance size (now **Lightsail 1 GB**). It deliberately works with the **current** schema and code, so it can ship before Phases 1–3. Where the two documents disagree on hosting, this one wins; on data or schema questions, ARCHITECTURE.md wins.
> If code and this document disagree, raise it instead of silently picking one.

---

## 0. TL;DR

| Part | Choice | Approx. cost / month |
|---|---|---|
| API + database server | **Amazon Lightsail, 1 GB plan, Mumbai (`ap-south-1`)** running Docker Compose: Caddy + FastAPI + Postgres 16 | $7 (fixed price, includes disk, public IPv4 and data transfer) |
| Fixture + court-schedule solver | **AWS Lambda** (container image, OR-Tools), invoked asynchronously, **no DB access** | $0 (within Lambda's permanent free tier) |
| Database backups | **S3** bucket, hourly `pg_dump`, 30-day lifecycle, versioning on | a few cents |
| Frontend | **AWS Amplify Hosting**, auto-deploys from GitHub, proxies `/api/*` to the server | ~$0–1 |
| Removed | Render, Supabase, Celery, Redis (Vercel after cutover) | — |

**Total ≈ $7–8/month** plus 18% GST. The free-tier credits on a new AWS account cover the first months.

### Why this shape (constraints from the owner)
- Data is tiny: about 40 MB a year realistically, under 350 MB in the worst case. 384 tournaments/yr × ≤100 players, <10k players in 2 years. A managed database isn't worth $15/month at this size; backups to S3 cover the risk.
- Traffic: ≤1,000 concurrent visitors, mostly reading past tournaments and rankings. One small async server handles this.
- The heavy job, OR-Tools scheduling, runs only when an organiser generates fixtures, and **it may take 1–2+ minutes**: only organisers wait for it, never players. So it moves to Lambda and the always-on server can stay at 1 GB.

---

## 1. Target topology

```
Browser / PWA
   │
   ▼
Amplify Hosting (React/Vite build)
   │  /api/*  ── 200 rewrite (proxy) ──►  https://api.<domain>
   ▼
Lightsail 1 GB, ap-south-1, static IP, 2 GB swap
   ├─ caddy     (TLS via Let's Encrypt, reverse proxy, SSE-friendly)
   ├─ api       (FastAPI, uvicorn, 1 worker)
   ├─ postgres  (16, tuned for 1 GB, not exposed publicly)
   └─ backup    (cron: pg_dump -Fc hourly → S3)
          │
          │ async Invoke (IAM user creds)                 HTTPS callback, HMAC-signed
          ▼                                                        │
   Lambda "courtside-scheduler" (container, arm64) ────────────────┘
          (fixture_engine + scheduling_engine, pure compute)
```

---

## 2. Current state of the code (what exists today)

Read these before changing anything:

- `render.yaml`: the API is deployed on Render from `backend/Dockerfile`; Postgres is on Supabase (`DATABASE_URL` = transaction pooler on port 6543, `LISTEN_DATABASE_URL` = session pooler on port 5432).
- `frontend/vercel.json`: the frontend is on Vercel, and `/api/:path*` is rewritten to the Render URL. **Keep this same-origin proxy pattern** on Amplify so no CORS or cookie changes are needed.
- `backend/app/api/routes_tournaments.py`:
  - `POST /tournaments/{id}/generate-schedule` (`generate_tournament_schedule`, ~line 682) runs the fixture engine and `CourtScheduler.schedule_matches` **synchronously inside the request**, then deletes and re-inserts matches and placeholder players.
  - `_generate_team_schedule` (~line 420) is a second solver call path, for TEAM tournaments.
  - The module imports `CourtScheduler` (and therefore `ortools`) at import time.
- `backend/app/services/scheduling_engine/cp_sat_solver.py`: `solver.parameters.max_time_in_seconds = 10.0` (hard-coded).
- `backend/app/worker/` (Celery task `generate_tournament_schedule_task`) and `docker-compose.yml` (redis, web, celery_worker): **nothing in the API enqueues to Celery today.** This plan removes them.
- `backend/app/db/session.py`: `pool_size=10, max_overflow=20` (too many for a 1 GB box).
- `backend/app/services/live_listener.py`: live score push over Postgres `LISTEN`. It works unchanged when Postgres is on the same box; point `LISTEN_DATABASE_URL` at the local Postgres.
- `backend/app/main.py`: runs `ensure_*` migration helpers at startup. Leave them as they are; switching to Alembic is ARCHITECTURE.md Phase 0, not part of this plan.
- `.github/workflows/ci.yml`: backend pytest and frontend lint/build. Extend it; don't replace it.

---

## 3. Work items (implement in this order; each is shippable)

### WI-1 — Extract the scheduling computation into a pure, JSON-in/JSON-out function

**Goal:** the same code runs inside the API (local/dev/tests) and inside Lambda (prod), with no DB or FastAPI dependency.

1. Create `backend/app/services/schedule_job/` containing:
   - `inputs.py`: a Pydantic model `ScheduleJobInput` holding everything the engines need. That includes tournament id, type, format, match duration, rest time, the `payload` fields (start time, num_groups, num_swiss_rounds, matches_per_player, …), real players (id, name, seed), teams (for TEAM), courts (index, id, name, hourly_rate, available_from_minutes), `time_grid_minutes`, and `solver_max_seconds`.
   - `outputs.py`: `ScheduleJobResult` holding status (`OPTIMAL|FEASIBLE|INFEASIBLE|ERROR`), template matches (including placeholder/TBD structure exactly as the current persistence code needs it), the solver schedule (`match_id → court index, start/end minutes`), `makespan_minutes`, `total_billable_hours`, `total_cost`, per-court windows, and an `error` message.
   - `compute.py`: `def compute_schedule(inp: ScheduleJobInput) -> ScheduleJobResult`. Move the template-building branches (`_build_group_template_matches`, `_build_swiss_template_matches`, `_build_knockout_template_matches`, `_build_team_friendly_template_matches`, `_build_round_robin_template_matches`, and the team path's solver preparation) and the `CourtScheduler.schedule_matches` call here.
     - **Validation that raises `HTTPException` stays in the route** (player count, Swiss round limit, infeasible quota, status checks). `compute.py` raises plain `ScheduleInputError(message)` for anything detectable only during computation, and the route or callback converts it.
     - Inputs that need the DB (e.g. `real_db_players` passed to the team-friendly and round-robin builders) must be converted to plain data in `inputs.py` first.
2. Make the solver time limit a parameter: add `max_time_seconds: float = 10.0` to `CourtScheduler.schedule_matches` and pass `inp.solver_max_seconds`.
3. **Import OR-Tools lazily.** After this change, `import app.main` must not import `ortools`. Move `from app.services.scheduling_engine.cp_sat_solver import CourtScheduler` inside `compute.py` functions, or make sure only `compute.py` imports it and the API imports `compute.py` lazily.
   - Acceptance: `python -X importtime -c "import app.main" 2>&1 | grep -c ortools` prints `0`.
4. `compute_schedule` must be **deterministic given its input**, except for formats that intentionally use RNG (TEAM_FRIENDLY). Accept an optional `seed` in the input for tests.

**Tests:** for each format, `compute_schedule(inp)` returns the same matches and schedule as the current route did for the same data. Use existing fixtures in `backend/tests` where possible.

### WI-2 — Make schedule generation asynchronous (job + polling)

1. **New table `schedule_runs`.** This is a subset of ARCHITECTURE.md §5.1; use the same name and columns so Phase 5 needs no rename. Add it through the current migration mechanism (an `ensure_schedule_runs_table` helper in `app/db/migrations.py` called from `main.py`), or through Alembic if Phase 0 has already shipped.
   ```sql
   create table schedule_runs (
     id                text primary key,              -- SR_ + 12 hex
     tournament_id     text not null references tournaments(id) on delete cascade,
     requested_by      text references users(id) on delete set null,
     status            text not null default 'QUEUED'
                         check (status in ('QUEUED','RUNNING','DONE','FAILED','APPLIED','SUPERSEDED')),
     params            jsonb not null,                -- the full ScheduleJobInput
     result            jsonb,
     error             text,
     lambda_request_id text,
     created_at        timestamptz not null default now(),
     finished_at       timestamptz
   );
   create index ix_schedule_runs_tournament on schedule_runs (tournament_id, created_at desc);
   ```
2. **`POST /tournaments/{id}/generate-schedule`** now does:
   - All existing access and validation checks, unchanged (same 400/404 messages).
   - Build `ScheduleJobInput` from the DB.
   - Mark any earlier `QUEUED`/`RUNNING`/`DONE` runs for this tournament as `SUPERSEDED`.
   - Insert a `QUEUED` run and dispatch it via `SchedulerBackend` (below).
   - Return **`202 {"run_id", "status": "QUEUED"}`**.
3. **`GET /tournaments/{id}/schedule-runs/{run_id}`** returns `{run_id, status, error, summary}`, where `summary` is the same shape the old `ScheduleGenerationResponse` returned, once the run is `APPLIED`. If a run has been `QUEUED`/`RUNNING` for more than 15 minutes, mark it `FAILED` ("timed out") when it's read.
4. **`SchedulerBackend`** (`backend/app/services/schedule_job/backend.py`), selected by the env var `SCHEDULER_BACKEND`:
   - `local` (default for dev and tests): runs `compute_schedule` in a thread (`asyncio.to_thread` or FastAPI `BackgroundTasks`), then calls `handle_schedule_result(run_id, result)` directly.
   - `lambda` (prod): `boto3.client("lambda").invoke(FunctionName=SCHEDULER_LAMBDA_NAME, InvocationType="Event", Payload=json.dumps({"run_id", "callback_url", "input"}))`, then sets status `RUNNING` and stores `lambda_request_id`. Keep the payload well under the async-invoke size limit; at this scale it's a few KB.
5. **Callback `POST /internal/schedule-runs/{run_id}/result`:**
   - Header `X-Courtside-Signature: sha256=<hex>`, an HMAC-SHA256 of the raw body using `SCHEDULER_CALLBACK_SECRET`. Compare with `hmac.compare_digest`. Reject with 401 on mismatch.
   - Idempotent: accept only if the run is `QUEUED` or `RUNNING`. Otherwise return `200 {"ignored": true}`. This makes Lambda async retries harmless.
   - Calls `handle_schedule_result`.
6. **`handle_schedule_result(run_id, result)`:**
   - Store `result`. If the status is not `OPTIMAL`/`FEASIBLE`, mark the run `FAILED` with the same message the current 422 used.
   - Otherwise **auto-apply**, keeping today's behaviour where generating replaces the schedule. In one transaction:
     - Re-check that the tournament status is still `DRAFT`/`SCHEDULING`, that there are still no recorded results (same queries as the current route), and that this run is the newest non-superseded one. If any check fails, mark the run `FAILED` with a clear reason.
     - Run the **existing persistence code**: delete old matches and placeholders, insert new ones, set court times and `schedule_summary`. Move it unchanged from the route into `apply_schedule_result(db, tournament, inp, result)`, for both the individual and team paths.
     - Mark the run `APPLIED` and set `finished_at`.
   - A "review before apply" step (ARCHITECTURE.md §5.1) is a later enhancement. Don't build it now.
7. **Frontend** (`frontend/src/lib/api/tournaments.ts`, `frontend/src/hooks/use-tournaments.ts`, and the component that calls the generate mutation):
   - `generateSchedule` now returns `{run_id, status}`.
   - Add `getScheduleRun(tournamentId, runId)`, polled with TanStack Query (`refetchInterval: 3000` while `QUEUED`/`RUNNING`).
   - Show a progress state: "Generating fixtures and court schedule… this can take up to 2 minutes." Disable the Generate button while a run is active.
   - On `APPLIED`, invalidate the same queries the old mutation's `onSuccess` invalidated and show the same summary. On `FAILED`, show `error`.
   - Keep `ScheduleGenerationResponse` as the type of `summary`.
8. **Solver time:** `SOLVER_MAX_SECONDS` env var, default `10` locally and `90` in Lambda.

**Tests:**
- 202 is returned.
- The local backend reaches `APPLIED`, and the resulting matches equal the old synchronous output.
- A superseded run is not applied.
- A bad HMAC gets 401, and a duplicate callback is ignored.
- A run is refused if the tournament started in between.
- A timeout is marked `FAILED`.

### WI-3 — Lambda scheduler package

1. `backend/scheduler_lambda/`:
   - `handler.py`: `def handler(event, context)`. Parse `ScheduleJobInput`, run `compute_schedule`, catch every exception into `ScheduleJobResult(status="ERROR", error=...)`, and POST the JSON to `event["callback_url"]` with the HMAC header. Use `urllib.request` or `httpx` with a 30 s timeout and 3 retries with backoff. The secret comes from the Lambda env var `SCHEDULER_CALLBACK_SECRET`.
   - `Dockerfile`: `FROM public.ecr.aws/lambda/python:3.11`. Install **only** what the engines need (`ortools`, `networkx`, `pydantic`, `httpx`) from a separate `requirements-lambda.txt`, so FastAPI, SQLAlchemy and pandas stay out of the image. Copy `app/services/fixture_engine`, `app/services/scheduling_engine` and `app/services/schedule_job`, keeping the `app.services…` import paths (add empty `app/__init__.py` and `app/services/__init__.py`). `CMD ["scheduler_lambda.handler.handler"]`.
   - `compute.py` and the engines **must not import** `app.db`, `app.api` or `app.core.config`. Add a CI test that imports `app.services.schedule_job.compute` with those packages blocked.
2. AWS resources (document them in `deploy/aws/README.md` with exact CLI commands; don't add Terraform or CDK for now):
   - ECR repository `courtside-scheduler` with a lifecycle policy that keeps the last 5 images.
   - Lambda `courtside-scheduler`: package type Image, **arm64**, memory **2048 MB** (CPU scales with memory; tune after measuring), timeout **600 s**, async invoke `MaximumRetryAttempts=1`, env `SCHEDULER_CALLBACK_SECRET`, `SOLVER_MAX_SECONDS=90`. Region `ap-south-1`.
   - The Lambda execution role needs only basic CloudWatch Logs permissions. It needs **no VPC and no DB access.**
3. GitHub Action `deploy-scheduler.yml` (manual `workflow_dispatch`, plus push to `main` touching `backend/app/services/**` or `backend/scheduler_lambda/**`): build arm64 with buildx, push to ECR, then `aws lambda update-function-code`. AWS credentials come from GitHub OIDC (preferred) or repository secrets.

**Acceptance:** invoking the Lambda with a recorded `ScheduleJobInput` for a 100-player GROUP_KNOCKOUT tournament results in the API marking the run `APPLIED`. Log the duration and peak memory in the PR description.

### WI-4 — Production server on Lightsail

1. **Instance:** Lightsail, Linux/Unix, **Ubuntu 24.04 LTS**, **1 GB plan ($7)**, region **ap-south-1 (Mumbai)**. Attach a **static IP** (free while attached). Firewall: allow 80 and 443 from anywhere, and 22 only from the owner's IP (or use Lightsail's browser SSH). Turn on automatic snapshots only if the owner asks; S3 dumps are the primary backup.
2. **Host setup** (script it as `deploy/scripts/bootstrap.sh`, idempotent):
   - Create a 2 GB swapfile with `vm.swappiness=10`.
   - Install Docker Engine and the compose plugin.
   - Enable unattended-upgrades.
   - `/opt/courtside` = git checkout of the repo; `/opt/courtside/deploy/.env` with mode `600`.
3. **`deploy/docker-compose.prod.yml`**. Services:
   - `postgres`: `postgres:17-alpine`, a named volume, `command: postgres -c config_file=/etc/postgresql/postgresql.conf` mounting `deploy/postgres.conf`, and a healthcheck with `pg_isready`. **No published ports.**
   - `api`: build `./backend`, `command: uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips='*'`, `depends_on: postgres (healthy)`, env from `.env`, `restart: unless-stopped`, `mem_limit: 450m`.
   - `caddy`: `caddy:2-alpine`, ports 80 and 443, mounting `deploy/Caddyfile` plus volumes for `/data` and `/config`.
   - `backup`: see WI-5.
4. **`deploy/Caddyfile`:**
   ```
   api.{$DOMAIN} {
       encode gzip
       reverse_proxy api:8000 {
           flush_interval -1
       }
   }
   ```
5. **`deploy/postgres.conf`** (1 GB box, tiny data):
   `listen_addresses='*'` (Docker network only), `max_connections=30`, `shared_buffers=128MB`, `effective_cache_size=384MB`, `work_mem=4MB`, `maintenance_work_mem=32MB`, `wal_level=replica`, `max_wal_size=256MB`, `log_min_duration_statement=500`.
6. **Connection pool:** read `DB_POOL_SIZE` (default 5) and `DB_MAX_OVERFLOW` (default 5) in `backend/app/db/session.py` instead of the hard-coded 10/20. Together with the LISTEN connection, this stays under `max_connections`.
7. **Env vars** (`deploy/.env.example`, committed without values):
   ```
   DOMAIN=                       # e.g. courtside.in  → API at api.courtside.in
   POSTGRES_DB=courtside
   POSTGRES_USER=courtside
   POSTGRES_PASSWORD=
   DATABASE_URL=postgresql+psycopg2://courtside:<pw>@postgres:5432/courtside
   LISTEN_DATABASE_URL=postgresql://courtside:<pw>@postgres:5432/courtside
   DB_POOL_SIZE=5
   DB_MAX_OVERFLOW=5
   JWT_SECRET_KEY=
   GOOGLE_CLIENT_ID=
   CORS_ORIGINS=["https://<amplify-or-custom-domain>"]
   DEBUG=false
   SENTRY_DSN=
   SENTRY_ENVIRONMENT=production
   SCHEDULER_BACKEND=lambda
   SCHEDULER_LAMBDA_NAME=courtside-scheduler
   SCHEDULER_CALLBACK_URL=https://api.<domain>/api/internal/schedule-runs/{run_id}/result
   SCHEDULER_CALLBACK_SECRET=
   AWS_REGION=ap-south-1
   AWS_ACCESS_KEY_ID=            # IAM user courtside-server (see §4)
   AWS_SECRET_ACCESS_KEY=
   BACKUP_S3_BUCKET=courtside-backups-<suffix>
   ```
   Check how `config.py` reads the scheme of `DATABASE_URL` and the route prefix (`/api`?), and match `SCHEDULER_CALLBACK_URL` to the real mounted path.
8. **Remove Celery/Redis:** delete `backend/app/worker/`, the `celery` and `redis` entries in `requirements.txt` (if nothing else imports them), the `CELERY_BROKER_URL` setting, and the redis/celery services in `backend/docker-compose.yml`. Keep that dev compose file working with `web` + a local `postgres` service.

**Acceptance:**
- `docker compose -f deploy/docker-compose.prod.yml up -d` serves `https://api.<domain>/health` over valid TLS.
- `free -m` shows total used memory under 700 MB at idle.
- Live score push works (the LISTEN connection is established, which you can see in the logs).

### WI-5 — Backups to S3

1. **S3 bucket** `courtside-backups-<suffix>` in `ap-south-1`:
   - Block all public access.
   - **Versioning on.**
   - Lifecycle: expire objects under `pg/` after 30 days, and noncurrent versions after 7 days.
   - Default encryption SSE-S3.
2. **`backup` compose service:** a small image (`postgres:17-alpine` + `aws-cli`) running cron.
   - **Hourly:** `pg_dump -Fc -h postgres -U $POSTGRES_USER $POSTGRES_DB | aws s3 cp - s3://$BACKUP_S3_BUCKET/pg/$(date -u +%Y/%m/%d/%H%M).dump`
   - Exit non-zero on failure and report to Sentry, or at least to the container logs.
3. **Pre-close dump:** when a tournament is ended (`POST /tournaments/{id}/end`), trigger an immediate dump. A simple way is a `backup-now` file flag the backup container watches, or calling the same script with `docker compose exec backup /backup.sh` from a deploy hook. Pick whichever is simpler, but it must not block the request.
4. **`deploy/scripts/restore.sh <s3-key|latest>`:** downloads the dump and runs `pg_restore --clean --if-exists --no-owner` into the running postgres container. Document the full disaster-recovery runbook in `deploy/aws/README.md`:
   1. Create a new Lightsail instance.
   2. Run the bootstrap.
   3. Copy `.env`.
   4. `restore.sh latest`.
   5. Move the static IP.

   Target: **under 30 minutes, with at most 1 hour of data lost.**
5. **Restore test:** `deploy/scripts/restore-test.sh` restores the latest dump into a throwaway `postgres` container and prints row counts for `tournaments`, `athletes`, `players` and `matches`. Document running it monthly.

### WI-6 — Frontend on Amplify Hosting

1. Create an Amplify app connected to the GitHub repo, branch `main`, **app root `frontend`**. `amplify.yml` at the repo root (or the monorepo setting):
   ```yaml
   version: 1
   applications:
     - appRoot: frontend
       frontend:
         phases:
           preBuild:
             commands: [npm ci]
           build:
             commands: [npm run build]
         artifacts:
           baseDirectory: dist
           files: ['**/*']
         cache:
           paths: [node_modules/**/*]
   ```
2. **Rewrites and redirects** (mirror `frontend/vercel.json`, in this order):
   - `/api/<*>` → `https://api.<domain>/api/<*>` with **status 200** (proxy, same-origin for the browser).
   - SPA fallback: `</^[^.]+$|\.(?!(css|gif|ico|jpg|js|png|txt|svg|woff|woff2|ttf|map|json|webmanifest)$)([^.]+$)/>` → `/index.html` with status 200.
3. **Custom headers:** `Cache-Control: no-cache` for `/index.html` and `/sw.js` (the PWA service worker must update).
4. Copy the frontend env vars (`VITE_GOOGLE_CLIENT_ID`, etc.) into Amplify. Add the Amplify and custom domains to the Google OAuth client's authorized JavaScript origins and to `CORS_ORIGINS`.
5. **Check whether live score push (SSE or long-poll, if any) works through the Amplify proxy.** If streaming is buffered or cut off, point only the streaming endpoint straight at `https://api.<domain>`, which needs CORS for that path, and document the reason.
6. Keep `frontend/vercel.json` until cutover is verified, then delete it.

### WI-7 — CI/CD

- **CI (extend `ci.yml`):**
  - Add a job that builds the Lambda image (no push) and runs the "compute imports no DB/API modules" test.
  - Add the `importtime` check that `app.main` doesn't import ortools.
- **API deploy** `deploy-api.yml`:
  - **`workflow_dispatch` only (manual).** Restarts drop live connections, so **never deploy during a live tournament**; put that warning in the workflow description.
  - Steps: SSH to Lightsail (key in repo secrets), `cd /opt/courtside && git pull && docker compose -f deploy/docker-compose.prod.yml up -d --build api`, then poll `/health` for 60 s and fail the job if it isn't healthy.
- **Lambda deploy:** see WI-3.
- **Frontend:** Amplify auto-builds on push to `main`.
- After cutover, delete `render.yaml` and the `deploy-to-vercel` skill references, if the owner agrees.

### WI-8 — Monitoring and cost guardrails

- **AWS Budgets:** a monthly budget of **$15** with email alerts at 50%, 80% and 100% (actual), plus 100% forecasted.
- **Lightsail metric alarms** (free tier of alarms): CPU utilization > 80% for 10 min; status check failed.
- **Disk:** a cron line in `backup` (or a separate tiny script) warns to the logs and Sentry when `/` is > 80% used.
- **Sentry:** unchanged; set `SENTRY_ENVIRONMENT=production`. Add Sentry to the Lambda handler too (optional DSN env var).
- **Health:** keep `/health`. Have it also check DB connectivity (`select 1`).

### WI-9 — Cutover runbook (do it between tournaments)

1. Freeze: tell organisers there will be no tournament activity for about 1 hour.
2. Take a final dump from Supabase, using the **session pooler on port 5432, or a direct connection**:
   `pg_dump -Fc --no-owner --no-acl "$SUPABASE_SESSION_URL" > supabase-final.dump`
3. Restore on Lightsail: `restore.sh` with the local file. Compare row counts against Supabase for every table.
4. Point the Amplify `/api/<*>` rewrite at `https://api.<domain>`, deploy, and smoke-test: login, tournament list, a past tournament, a player profile, generating a schedule on a test tournament (Lambda path), a live score update.
5. Switch the custom domain DNS to Amplify, if one is used.
6. Keep Render and Supabase untouched (read-only) for **2 weeks** as a fallback, then delete them.

---

## 4. IAM and secrets

The Lightsail instance cannot use an EC2 instance role, so the server uses a dedicated **IAM user `courtside-server`** with access keys in `.env`. Its only permissions:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    { "Effect": "Allow", "Action": "lambda:InvokeFunction",
      "Resource": "arn:aws:lambda:ap-south-1:<acct>:function:courtside-scheduler" },
    { "Effect": "Allow", "Action": "s3:PutObject",
      "Resource": "arn:aws:s3:::courtside-backups-<suffix>/pg/*" }
  ]
}
```

- **No `s3:DeleteObject`.** If the server is compromised, the attacker can't wipe the backups, and versioning protects against overwrites.
- The restore scripts run with the **owner's** credentials (or a separate `courtside-restore` user that has `s3:GetObject`/`ListBucket`), not the server's.
- `SCHEDULER_CALLBACK_SECRET`: 32+ random bytes, the same value in the server `.env` and the Lambda env.
- `.env` is never committed. ARCHITECTURE.md §8.2 mentions SSM Parameter Store; that's an optional later hardening and isn't required now.

---

## 5. Capacity notes (why 1 GB is enough)

Expected memory with OR-Tools moved to Lambda:

| Process | Expected |
|---|---|
| OS + Docker | ~150 MB |
| FastAPI, 1 worker, no OR-Tools | ~200–250 MB |
| Postgres (small data, ≤ ~10 open connections) | ~100–200 MB |
| Caddy + backup cron | ~30 MB |
| **Total** | **~450–600 MB** of 1 GB, plus 2 GB swap as a safety net |

- **Reads:** ≤1,000 concurrent visitors, mostly reading past tournaments and rankings; fine for one async worker. If p95 latency on public pages becomes a problem, the next step is caching public GET responses, or the static JSON on S3 + CloudFront from ARCHITECTURE.md §8.4. Don't build that now.
- **Scale-up path:** move to the 2 GB Lightsail plan ($12) in place by snapshotting and creating a larger instance. Revisit a managed DB or a second server only if ARCHITECTURE.md open decision #6 triggers.

---

## 6. Acceptance checklist (whole plan)

- [ ] `generate-schedule` returns 202. The organiser UI shows progress and then the same summary as before. With `SCHEDULER_BACKEND=lambda` the solve happens in Lambda, which you can confirm in CloudWatch logs.
- [ ] The API process never imports `ortools`.
- [ ] A bad HMAC callback is rejected, duplicate callbacks are ignored, and superseded runs are never applied.
- [ ] `https://api.<domain>/health` is green; Postgres isn't reachable from the internet (`nc -z <ip> 5432` fails).
- [ ] Hourly dumps appear in S3. `restore-test.sh` prints matching row counts.
- [ ] The frontend is served by Amplify; `/api/*` is proxied; PWA updates (`sw.js` no-cache); live score push works.
- [ ] Idle memory on the server is < 700 MB; a 100-player schedule generation doesn't change server memory noticeably.
- [ ] AWS Budget alert exists; Lightsail alarms exist.
- [ ] Celery/Redis are removed; dev `docker-compose.yml` still works; CI is green.
- [ ] `render.yaml` and `vercel.json` are removed only after the 2-week fallback window.

---

## 7. Out of scope here (see ARCHITECTURE.md)

Schema rework (Phases 1 and 3), in-memory live scoring over SSE (Phase 2), Alembic (Phase 0), static public JSON on CloudFront, the cost-tracking tables (Phase 5), the schedule "review before apply" step, Redis, and a second server.

## 8. Open questions for the owner (ask before the step that needs them)

1. **Domain name** for the frontend and `api.` subdomain (needed for WI-4 TLS and WI-6). Until then, use the Amplify default domain plus the Lightsail static IP with `sslip.io` (e.g. `api.<ip>.sslip.io`) for testing.
2. Confirm **auto-apply** of the generated schedule (current behaviour, assumed here) rather than a review step.
3. Backup frequency: **hourly** is assumed. Should it be every 15 min on days with a tournament `IN_PROGRESS`?
4. Delete Render and Supabase after the 2-week fallback, or keep the Supabase free project as a cold standby?