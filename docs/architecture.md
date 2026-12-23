# CourtSide — Data & Architecture Plan (v1)

> **Audience:** Claude (or any engineer) implementing the rework of `github.com/Angirashh/CourtSide`.
> **Status:** agreed direction, 2026-12-05. Sections marked **OPEN** need a decision from the owner before coding that part.
> **Suggested location in repo:** `docs/ARCHITECTURE.md`. Treat this file as the source of truth for the rework; when code and this doc disagree, raise it rather than silently picking one.
> **Hosting is out of scope here.** Infrastructure, deployment, backups and the scheduler's runtime are specified in `docs/DEPLOYMENT_AWS.md`. This doc covers data, schema, live scoring and application behaviour only; on hosting questions that doc wins.

---

## 0. TL;DR for the implementer

1. **Live scores never touch Postgres on the read path.** Operators send the *full current score* with a sequence number; the backend keeps live state **in memory**, pushes batched deltas to viewers over **SSE**, and writes to Postgres only for durable events (match start, game end, match end) plus a batched point log.
2. **Postgres has two layers:**
   - a small **normalized core** (source of truth, written by the app), and
   - **denormalized read tables** built when a tournament **closes**; they're served by primary-key/index lookups with **no joins**. They are *never* edited directly — always rebuilt from the core by one idempotent function.
3. **In-progress vs finished:** matches of running tournaments live in `live_matches`; on close they move to `matches` (the archive) and the read tables are built.
4. **Profiles use SCD Type 4:** one current row per player in `player_profile` + per-tournament history in `player_tournament_results`.
5. **Runtime assumption:** the API runs as a **single async process** with Postgres on the same server (details in `docs/DEPLOYMENT_AWS.md`). The live-scoring design in §6 depends on this.
6. **Migrations move to Alembic.** The `ensure_*` startup functions in `app/db/migrations.py` are retired.

---

## 1. Requirements and priorities

### 1.1 Who uses what

| Actor | Does | Latency need |
|---|---|---|
| Public visitor (no login) | browses tournaments, watches live, views standings, leaderboard, player profiles | **fastest** |
| Player (logged in) | all of the above + own profile, history, head-to-head, self-registration, next match, captain lineups | fast |
| Operator (per tournament) | starts matches, sends live scores, ends games | **writes must be fast** (courtside phone, weak network) |
| Organiser / co-organiser | setup, roster, registration, scheduling, live control, corrections, cost review | can be slow |
| Superadmin | approves organiser signups | can be slow |

### 1.2 Read latency order (design target)

1. **Ongoing tournament** (live scores, court status, live standings) — served from memory, pushed via SSE.
2. **Player profile** — single row by PK, plus a pre-built public JSON copy (§8).
3. **Player history** (matches won/lost, per-tournament placements, head-to-head) — single indexed range scan, no joins.
4. **Tournament history** — single row by PK (bracket/standings as JSONB), plus a pre-built public JSON copy (§8).
5. Everything organiser/admin — normal normalized queries; seconds is fine; schedule generation may take minutes (async).

### 1.3 Scale assumptions (from owner)

- ≤ 32 tournaments/month, ≤ ~100 players/tournament, < 10,000 players over 2 years.
- ≤ ~1,000 concurrent visitors, mostly viewing past tournaments/rankings.
- Live: up to ~10 courts in parallel per tournament, point-by-point scoring.
- Derived sizes over 2 years: ~115k matches, ~230k `player_match_history` rows. **Tiny** — denormalization and duplication are free at this scale.

---

## 2. Conventions (apply to every table)

- **Postgres 16.** Use `jsonb` (not `json`), `timestamptz` (not naive `timestamp`), `numeric(10,2)` for money (not float).
- **Enums = `text` + `CHECK` constraint.** No native Postgres enum types (they caused the repeated `ALTER TYPE ... ADD VALUE` fixes). Python side keeps `enum.Enum` classes; SQLAlchemy `Enum(..., native_enum=False)` or plain `String` + validation.
- **IDs:** keep the existing prefixed text IDs (`PLR_xxxxxxxxxxxx`, `TRN_…`, `M_…`) so existing data and URLs survive. New IDs use 12 hex chars (`uuid4().hex[:12]`). Exception: append-only logs use `bigserial`.
- **Every FK declares `ON DELETE`** explicitly.
- **Timestamps:** `created_at timestamptz not null default now()`, `updated_at` where rows change.
- **Migrations: Alembic only.** First revision = baseline of the current production schema; then one revision per phase in §9. No `create_all()` in production startup.
- **Tests run against Postgres** (docker), not SQLite — the design uses `jsonb`, `DISTINCT ON`, partial indexes.

---

## 3. Schema — Layer A: normalized core (source of truth)

### 3.1 `accounts` — login identities (was `users`)

```sql
create table accounts (
  id            text primary key,                 -- ACC_…  (existing USR_… ids kept)
  role          text not null check (role in ('ORGANISER','OPERATOR','PLAYER')),
  name          text not null,
  email         text,
  phone         text,                             -- normalized +91XXXXXXXXXX
  pin_hash      text,                             -- ORGANISER only
  is_approved   boolean not null default true,    -- ORGANISER self-signup gate
  is_superadmin boolean not null default false,
  player_id     text references players(id) on delete set null,  -- PLAYER accounts only
  created_at    timestamptz not null default now()
);
create unique index ux_accounts_email_role on accounts (email, role) where email is not null;
create unique index ux_accounts_phone_role on accounts (phone, role) where phone is not null;
create index ix_accounts_player on accounts (player_id);
```

Dropped vs today: `first_name/last_name` (live on `players`), legacy `google_sub`.

### 3.2 `players` — global identity + editable profile (was `athletes`)

```sql
create table players (
  id                text primary key,             -- existing ATH_… ids kept
  first_name        text not null,
  last_name         text,
  display_name      text not null,                -- what UIs show; default "first last"
  email             text unique,
  phone             text unique,
  gender            text check (gender in ('MALE','FEMALE','OTHER')),
  dominant_hand     text check (dominant_hand in ('LEFT','RIGHT')),
  preferred_formats text[] not null default '{}', -- was comma-separated string
  club_or_city      text,
  bio               text,
  avatar_url        text,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now()
);
```

Career stats are **removed** from this table — they live in `player_profile` (§4.1), derived.
Profile fields are **SCD Type 1** (overwrite). Editing them updates `players` **and** `player_profile` in the same transaction.

### 3.3 `tournaments`

```sql
create table tournaments (
  id                      text primary key,
  organiser_id            text references accounts(id) on delete set null,
  name                    text not null,
  tournament_type         text not null default 'INDIVIDUAL' check (tournament_type in ('INDIVIDUAL','TEAM')),
  format                  text not null check (format in ('GROUP_KNOCKOUT','SWISS_KNOCKOUT','KNOCKOUT','TEAM_FRIENDLY','ROUND_ROBIN')),
  event_formats           jsonb,                  -- {"singles":"KNOCKOUT","doubles":"ROUND_ROBIN"}
  team_config             jsonb,
  category                text check (category in ('CORPORATE','COLLEGE','JUNIOR','FRIENDLY')),
  status                  text not null default 'DRAFT'
                            check (status in ('DRAFT','SCHEDULING','READY','IN_PROGRESS','COMPLETED','CANCELLED')),
  registration_status     text not null default 'NOT_OPEN' check (registration_status in ('NOT_OPEN','OPEN','CLOSED')),
  max_players             int,
  venue                   text,
  venue_link              text,
  starts_at               timestamptz,            -- replaces date-only tournament_date
  timezone                text not null default 'Asia/Kolkata',
  match_duration_minutes  int not null default 15,
  rest_time_minutes       int not null default 10,
  scoring                 jsonb not null default '{"points_to_win":21,"win_by":2,"cap":30,"best_of":3}',
  shuttle_cost            numeric(10,2) not null default 220,
  shuttle_matches_per_unit int not null default 3,
  created_at              timestamptz not null default now(),
  updated_at              timestamptz not null default now(),
  closed_at               timestamptz
);
create index ix_tournaments_status on tournaments (status, starts_at desc);
```

Dropped vs today: `registration_open` (legacy), `schedule_summary` (→ `schedule_runs`, §5.1).

### 3.4 `tournament_staff` — merges `operator_assignments` + `tournament_co_organisers`

```sql
create table tournament_staff (
  tournament_id text not null references tournaments(id) on delete cascade,
  account_id    text not null references accounts(id) on delete cascade,
  role          text not null check (role in ('CO_ORGANISER','OPERATOR')),
  pin_hash      text,                             -- OPERATOR only (tournament-scoped PIN)
  is_revoked    boolean not null default false,
  created_at    timestamptz not null default now(),
  primary key (tournament_id, account_id)
);
```

### 3.5 `courts`

```sql
create table courts (
  id                     text primary key,
  tournament_id          text not null references tournaments(id) on delete cascade,
  name                   text not null,
  hourly_rate            numeric(10,2) not null default 0,
  available_from_minutes int not null default 0
);
create index ix_courts_tournament on courts (tournament_id);
```

### 3.6 `teams`

```sql
create table teams (
  id               text primary key,
  tournament_id    text not null references tournaments(id) on delete cascade,
  name             text not null,
  seed             int,
  captain_entry_id text references entries(id) on delete set null   -- add FK after entries exists
);
create index ix_teams_tournament on teams (tournament_id);
```

### 3.7 `entries` — a player's slot in one tournament (was the `players` table)

```sql
create table entries (
  id                text primary key,             -- existing P_… ids kept
  tournament_id     text not null references tournaments(id) on delete cascade,
  player_id         text not null references players(id) on delete restrict,
  display_name      text not null,                -- snapshot at registration
  seed              int,
  team_id           text references teams(id) on delete set null,
  side              text check (side in ('A','B')),   -- TEAM_FRIENDLY legacy split
  is_captain        boolean not null default false,
  status            text not null default 'REGISTERED' check (status in ('REGISTERED','WITHDRAWN')),
  withdrawn_at      timestamptz,
  withdrawal_reason text,
  final_placement   int,                          -- set at close
  points_earned     numeric(10,2) not null default 0,
  registered_at     timestamptz not null default now(),
  unique (tournament_id, player_id)
);
create index ix_entries_player on entries (player_id);
```

**No more TBD placeholder rows.** Unresolved bracket slots are described on the match itself (`*_source`, §3.8).

### 3.8 `live_matches` — matches of tournaments not yet closed

One row per match (individual match, or one game-of-a-tie in team events). Singles and doubles share the shape: each side has up to two entries.

```sql
create table live_matches (
  id                 text primary key,            -- M_…
  tournament_id      text not null references tournaments(id) on delete cascade,
  tie_id             text references team_ties(id) on delete cascade,  -- team events only
  order_in_tie       int,
  match_type         text not null default 'SINGLES' check (match_type in ('SINGLES','DOUBLES')),
  stage              text not null check (stage in ('GROUP','SWISS','KNOCKOUT','CROSSOVER','ROUND_ROBIN','FRIENDLY')),
  round_num          int not null,
  group_id           text,
  bracket_pos        int,                         -- position within round, for bracket rendering

  side1_entry1_id    text references entries(id) on delete set null,
  side1_entry2_id    text references entries(id) on delete set null,   -- doubles partner
  side2_entry1_id    text references entries(id) on delete set null,
  side2_entry2_id    text references entries(id) on delete set null,
  side1_source       text,                        -- e.g. 'WINNER:M_ab12', 'GROUP:A:1' while unresolved
  side2_source       text,

  status             text not null default 'PENDING'
                       check (status in ('PENDING','SCHEDULED','IN_PROGRESS','COMPLETED')),
  result_type        text check (result_type in ('NORMAL','BYE','WALKOVER','NO_RESULT')),
  winner_side        smallint check (winner_side in (1,2)),
  games              jsonb not null default '[]', -- [{"g":1,"s1":21,"s2":18,"winner":1}, …]  completed games only
  last_seq           int not null default 0,      -- highest durable seq (see §6)

  court_id           text references courts(id) on delete set null,
  scheduled_start    timestamptz,
  scheduled_end      timestamptz,
  actual_start       timestamptz,
  actual_end         timestamptz,
  operator_id        text references accounts(id) on delete set null,
  updated_at         timestamptz not null default now()
);
create index ix_live_matches_tournament on live_matches (tournament_id, status);
create index ix_live_matches_court on live_matches (court_id, scheduled_start);
```

Replaces today's `matches` (`status` + `is_completed` + `is_bye` + `is_walkover` + `is_no_result` collapse into `status` + `result_type`) and `team_tie_games`.

### 3.9 `team_ties`

```sql
create table team_ties (
  id             text primary key,
  tournament_id  text not null references tournaments(id) on delete cascade,
  stage          text not null,
  round_num      int not null,
  group_id       text,
  team1_id       text references teams(id) on delete set null,
  team2_id       text references teams(id) on delete set null,
  team1_source   text,                            -- replaces 'TBD_*' strings in team ids
  team2_source   text,
  winner_team_id text references teams(id) on delete set null,
  is_draw        boolean not null default false,
  status         text not null default 'PENDING' check (status in ('PENDING','IN_PROGRESS','COMPLETED')),
  lineups_locked boolean not null default false
);
create index ix_team_ties_tournament on team_ties (tournament_id);
```

Ties are few; they are **not** split live/archive.

### 3.10 `match_points` — append-only point log (batched writes)

```sql
create table match_points (
  id          bigserial primary key,
  match_id    text not null,                      -- no FK: survives live→archive move
  seq         int  not null,
  game_no     smallint not null,
  s1          smallint not null,
  s2          smallint not null,
  recorded_at timestamptz not null,               -- server receive time
  operator_id text,
  unique (match_id, seq)
);
```

Written by the in-memory buffer every ~5 s and on every game end with `INSERT … ON CONFLICT DO NOTHING`. Used for crash recovery, momentum charts, "longest rally run" stats.

### 3.11 `matches` — archive of closed tournaments (the "final table")

Same columns as `live_matches` **plus** denormalized names so the archive is readable alone:

```sql
create table matches (like live_matches including defaults including constraints);
alter table matches
  add column side1_names text not null default '',  -- "Asha R / Dev K"
  add column side2_names text not null default '',
  add column court_name  text,
  add column archived_at timestamptz not null default now();
create index ix_matches_tournament on matches (tournament_id);
```

Rows move here at close (§7). Post-close score corrections edit `matches` and then rebuild the read tables for that tournament.

---

## 4. Schema — Layer B: read tables (denormalized, no joins, rebuildable)

**Rules for every table in this layer**
- Written **only** by `rebuild_tournament_read_models(tournament_id)` and `refresh_player_profile(player_id)` (plus the profile-edit sync).
- Every value needed to render the screen is in the row. No joins on the read path.
- Safe to delete and rebuild at any time.

### 4.1 `player_profile` — one row per player (SCD Type 4 "current" table)

```sql
create table player_profile (
  player_id          text primary key references players(id) on delete cascade,
  -- copied profile fields (Type 1, synced on edit)
  display_name       text not null,
  first_name         text, last_name text,
  avatar_url         text, club_or_city text, gender text, dominant_hand text,
  preferred_formats  text[] not null default '{}',
  bio                text,
  -- derived career stats
  rating             numeric(7,2) not null default 1500,
  ranking_points     numeric(10,2) not null default 0,
  global_rank        int,
  tournaments_played int not null default 0,
  matches_played     int not null default 0,
  wins               int not null default 0,
  losses             int not null default 0,
  win_pct            numeric(5,2) not null default 0,
  games_won          int not null default 0,
  games_lost         int not null default 0,
  points_won         int not null default 0,
  points_lost        int not null default 0,
  titles             int not null default 0,      -- 1st places
  podiums            int not null default 0,      -- top 3
  best_placement     int,
  current_streak     int not null default 0,      -- +3 = 3 wins in a row, -2 = 2 losses
  recent_form        text not null default '',    -- last 10 results, newest first: 'WWLWL…'
  last_played_at     timestamptz,
  last_tournament    jsonb,                       -- {"id","name","date","placement","label"}
  updated_at         timestamptz not null default now()
);
create index ix_player_profile_rating on player_profile (rating desc);
create index ix_player_profile_points on player_profile (ranking_points desc);
```

Leaderboard = `select … from player_profile order by rating desc limit 100` (also exported as static JSON).

### 4.2 `player_tournament_results` — one row per player per tournament (SCD Type 4 history)

```sql
create table player_tournament_results (
  player_id        text not null references players(id) on delete cascade,
  tournament_id    text not null,
  tournament_name  text not null,
  tournament_date  date not null,
  category         text, format text, venue text,
  entry_id         text not null,
  seed             int,
  field_size       int not null,
  final_placement  int,
  placement_label  text,                          -- 'Champion','Runner-up','Semi-finalist','Group stage'
  matches_played   int not null, wins int not null, losses int not null,
  games_won        int not null, games_lost int not null,
  points_won       int not null, points_lost int not null,
  ranking_points_earned numeric(10,2) not null default 0,
  rating_before    numeric(7,2), rating_after numeric(7,2),
  primary key (player_id, tournament_id)
);
create index ix_ptr_player_date on player_tournament_results (player_id, tournament_date desc);
```

### 4.3 `player_match_history` — one row per player per match (each match appears once per participant)

```sql
create table player_match_history (
  player_id          text not null references players(id) on delete cascade,
  match_id           text not null,
  tournament_id      text not null,
  tournament_name    text not null,
  played_at          timestamptz not null,        -- actual_end (fallback scheduled_start)
  stage              text not null,
  round_label        text,                        -- 'Final','Semi-final','Group A · R2'
  court_name         text,
  match_type         text not null,               -- SINGLES / DOUBLES
  partner_player_id  text, partner_name text,     -- doubles
  opponent_player_id text,                        -- opponent 1
  opponent_name      text not null,               -- "Ravi S" or "Ravi S / Neha P"
  opponent2_player_id text,
  result             text not null check (result in ('W','L','NR')),
  result_type        text not null,               -- NORMAL / WALKOVER / NO_RESULT
  score_summary      text,                        -- from THIS player's side: '21-18, 19-21, 21-15'
  games              jsonb not null,              -- [{"g":1,"me":21,"opp":18}, …]
  games_won int not null, games_lost int not null,
  points_won int not null, points_lost int not null,
  rating_before numeric(7,2), rating_after numeric(7,2),
  primary key (player_id, match_id)
);
create index ix_pmh_player_time on player_match_history (player_id, played_at desc);
create index ix_pmh_h2h on player_match_history (player_id, opponent_player_id, played_at desc);
```

- "My matches": `where player_id = $1 order by played_at desc limit 20` (keyset pagination on `played_at`).
- Head-to-head: add `and opponent_player_id = $2`; totals via `count(*) filter (where result='W')`. No separate H2H table needed at this size.
- `NO_RESULT` and `BYE` matches: BYE rows are **not** inserted; NO_RESULT rows are inserted with `result='NR'` and excluded from stats.

### 4.4 `tournament_summary` — one row per closed tournament

```sql
create table tournament_summary (
  tournament_id   text primary key,
  name            text not null,
  starts_at       timestamptz, venue text, category text, format text, tournament_type text,
  organiser_name  text,
  field_size      int not null,
  matches_played  int not null,
  champion        jsonb,      -- {"player_id"|"team_id","name"}
  podium          jsonb,      -- [{"place":1,…},{"place":2,…},{"place":3,…}]
  standings       jsonb,      -- final tables per group / overall, names inline
  bracket         jsonb,      -- every match: round, pos, side names, scores, winner — enough to render
  stats           jsonb,      -- {"longest_match":…,"biggest_upset":…,"total_points":…}
  closed_at       timestamptz not null,
  version         int not null default 1          -- bumped on every rebuild (cache-busting)
);
create index ix_tsum_starts on tournament_summary (starts_at desc);
```

Tournament history page = one PK read (or the static JSON copy).

---

## 5. Schema — Layer C: organiser, scheduling and cost (can be slow)

### 5.1 `schedule_runs` — replaces `tournaments.schedule_summary`

```sql
create table schedule_runs (
  id              text primary key,               -- SR_…
  tournament_id   text not null references tournaments(id) on delete cascade,
  requested_by    text references accounts(id) on delete set null,
  status          text not null default 'QUEUED' check (status in ('QUEUED','RUNNING','DONE','FAILED','APPLIED','SUPERSEDED')),
  params          jsonb not null,                 -- num_groups, start time, matches_per_player, …
  result          jsonb,                          -- makespan, per-match court/time, per-court windows
  error           text,
  lambda_request_id text,
  created_at      timestamptz not null default now(),
  finished_at     timestamptz
);
create index ix_schedule_runs_tournament on schedule_runs (tournament_id, created_at desc);
```

Flow: organiser requests → row `QUEUED` → solver runs asynchronously (where it runs, and how it reports back, is in `docs/DEPLOYMENT_AWS.md` WI-2/WI-3) → `DONE` → **apply** writes court/time into `live_matches` and `court_bookings(kind='PLANNED')`, status `APPLIED`. A newer request marks older runs `SUPERSEDED`. A "review before apply" step is a later enhancement; today's behaviour is auto-apply.

### 5.2 `court_bookings` — planned vs actual court usage

```sql
create table court_bookings (
  id            text primary key,
  tournament_id text not null references tournaments(id) on delete cascade,
  court_id      text references courts(id) on delete set null,
  court_name    text not null,
  kind          text not null check (kind in ('PLANNED','ACTUAL')),
  start_at      timestamptz not null,
  end_at        timestamptz not null,
  hourly_rate   numeric(10,2) not null,
  cost          numeric(10,2) not null
);
create index ix_court_bookings_t on court_bookings (tournament_id, kind);
```

- `PLANNED` rows: written when a schedule run is applied (or court rescheduled).
- `ACTUAL` rows: written at close from `min(actual_start)`/`max(actual_end)` per court (rounded to the booking grid), organiser may edit.

### 5.3 `tournament_expenses`

```sql
create table tournament_expenses (
  id            text primary key,
  tournament_id text not null references tournaments(id) on delete cascade,
  category      text not null check (category in ('COURT','SHUTTLE','PRIZE','REFRESHMENT','STAFF','OTHER')),
  description   text,
  quantity      numeric(10,2) not null default 1,
  unit_cost     numeric(10,2) not null,
  amount        numeric(10,2) not null,           -- quantity * unit_cost (app computes)
  is_estimate   boolean not null default false,
  created_at    timestamptz not null default now()
);
```

At close, the system inserts estimate rows: `COURT` (sum of ACTUAL bookings) and `SHUTTLE` (`ceil(matches_played / shuttle_matches_per_unit) * shuttle_cost`). Organiser can edit/replace them with real figures. **Cost report** (planned vs actual, per-player cost) is a plain query on these tables — no read model needed.

---

## 6. Live scoring

### 6.1 Principles

- Operator sends **full current state**, never "+1". Server keeps the **highest `seq` per match**; older/duplicate payloads are ignored → retries, out-of-order delivery and restarts are harmless.
- **Ephemeral** (memory only, point log batched): point-by-point score.
- **Durable** (Postgres transaction *before* broadcast): match start, game end, match end, walkover, no-result, corrections.
- Viewers get **snapshot + deltas** over SSE, batched every **500 ms** per tournament. Viewers never query Postgres during a tournament.
- **Single backend process** (one uvicorn worker, async). Live state is per-process. Hide it behind interfaces so it can move to Redis when a second server is added.

### 6.2 Operator API

All require operator/organiser auth scoped to the tournament.

| Method & path | Purpose | Durable? |
|---|---|---|
| `GET  /live/matches/{id}` | current state incl. `seq` (operator opens the match) | — |
| `POST /live/matches/{id}/start` | `{court_id}` → status IN_PROGRESS, `actual_start`, `operator_id` | yes |
| `PUT  /live/matches/{id}/score` | `{seq, game_no, s1, s2}` | memory + point-log buffer |
| `POST /live/matches/{id}/games/{n}/complete` | `{seq, s1, s2}` → validate vs `tournaments.scoring`, append to `games`; if match decided → complete match + progression **in the same transaction** | yes |
| `POST /live/matches/{id}/walkover` | `{winner_side, reason}` | yes |
| `POST /live/matches/{id}/no-result` | organiser only | yes |
| `PATCH /matches/{id}/score` | organiser correction (live or archived); archived → triggers rebuild | yes |

`PUT /score` responses:
- `200 {"accepted": true, "seq": 37}`
- `200 {"accepted": false, "reason": "stale", "current_seq": 41, "state": {...}}` — client adopts server state.
- `422` if score is impossible (negative, exceeds cap, game already completed).

**Why explicit game-complete:** a mis-tap at 20-19 → 21-19 must be undoable. Point updates are freely reversible; only the operator's "End game" confirmation is durable. **OPEN:** auto-complete on reaching a legal winning score instead (simpler UI, riskier).

`seq` rules: client starts from server `seq` returned by `GET`, increments by 1 per change (including undo). Server accepts iff `payload.seq > state.seq`.

### 6.3 Operator client (frontend) requirements

- Optimistic UI; every change → `PUT /score` with latest full state.
- Outbox in IndexedDB keyed by `match_id` — **only the latest payload per match** is kept; resend on reconnect/visibility change.
- "End game" / "End match" buttons are disabled while offline (durable actions need confirmation of success); show the offline banner.
- On `stale` response, replace local state with server state.

### 6.4 Server components (new package `app/live/`)

```
app/live/
  state.py        # LiveMatchState dataclass, TournamentLiveState (matches, version)
  store.py        # LiveStore protocol + InMemoryLiveStore   (Redis impl later)
  broadcaster.py  # Broadcaster protocol + InMemoryBroadcaster (per-tournament subscriber queues)
  point_buffer.py # batches match_points inserts (flush every 5 s / on game end / on shutdown)
  recovery.py     # rebuild memory state on startup
  routes.py       # operator endpoints + SSE endpoint
```

Behaviour:
- `apply_score(match_id, payload)` → seq check → update state → mark match dirty for its tournament → enqueue point-log row.
- Flush loop (asyncio task, every 500 ms): for each tournament with dirty matches → `version += 1` → build `{"type":"delta","version":v,"matches":[…changed…]}` → put on each subscriber queue (bounded, e.g. 50). If a queue is full, drop that subscriber (it reconnects and gets a fresh snapshot).
- Durable actions: run DB transaction → on commit, update memory state → mark dirty (and recompute live standings for that tournament in memory).
- `recovery.py` on startup: for every tournament `IN_PROGRESS`, load `live_matches`, then latest point per match:
  `select distinct on (match_id) * from match_points where match_id = any($1) order by match_id, seq desc`.
  Operators' outboxes fill any remaining gap.
- Graceful shutdown: flush point buffer.

### 6.5 Viewer API

| Endpoint | Returns |
|---|---|
| `GET /live/tournaments/{id}/snapshot` | full live state: matches (names inline), courts, live standings, `version` |
| `GET /live/tournaments/{id}/stream` (SSE) | first event `snapshot`, then `delta` events; `: ping` comment every 15 s |

Client: if `delta.version != last_version + 1` → refetch snapshot. Fallback when SSE unavailable: poll snapshot every 5 s.

Message shape (delta):
```json
{"type":"delta","version":412,"matches":[
  {"id":"M_ab12","status":"IN_PROGRESS","court":"Court 3","game_no":2,"s1":19,"s2":17,
   "games":[{"g":1,"s1":21,"s2":18}],"side1":"Asha R","side2":"Dev K"}]}
```

### 6.6 Capacity notes (single small server)

- Writes: ~1/s across 10 courts (point-by-point) → trivial.
- Fan-out: ≤ 2 small messages/s per viewer thanks to 500 ms batching; ~1,000 SSE connections fine for one async process.
- The reverse proxy in front of the API must not buffer SSE responses (deployment detail in `docs/DEPLOYMENT_AWS.md`).
- Deploys/restarts drop connections briefly → clients auto-reconnect; **don't deploy during a live tournament**.

---

## 7. Tournament close pipeline

Endpoint: `POST /tournaments/{id}/close` (organiser). Runs as a background task; status visible on the tournament.

**One DB transaction:**
1. Verify every `live_matches` row is `COMPLETED` (or explicitly NO_RESULT/WALKOVER).
2. Flush the point buffer for this tournament.
3. Compute final placements → `entries.final_placement`, `entries.points_earned`.
4. Copy `live_matches` → `matches` with `side1_names`, `side2_names`, `court_name`; delete from `live_matches`.
5. Insert `court_bookings(kind='ACTUAL')` and estimate `tournament_expenses` rows.
6. Call `rebuild_tournament_read_models(tournament_id)`.
7. `status='COMPLETED'`, `closed_at=now()`.

**After commit:** regenerate the public JSON files (§8), drop the tournament from memory.

### 7.1 `rebuild_tournament_read_models(tournament_id)` — idempotent

1. `delete from player_match_history where tournament_id=$1`; same for `player_tournament_results`, `tournament_summary`.
2. Compute ratings for this tournament's matches in `played_at` order (see 7.2).
3. Insert `player_match_history` (2 rows per singles match, 4 per doubles).
4. Insert `player_tournament_results` (1 per entry).
5. Upsert `tournament_summary` (`version = version + 1`).
6. For each affected player: `refresh_player_profile(player_id)` — recompute aggregates with `SUM/COUNT` over `player_tournament_results` / `player_match_history` (cheap at this size), `recent_form` from last 10 history rows, `current_streak`, `last_tournament`.
7. Recompute `global_rank` for all players (single `UPDATE … FROM (select player_id, rank() over (order by rating desc))`).

### 7.2 Ratings — **OPEN**

Default proposal: **Elo**, start 1500, K = 32 (K = 40 for first 10 matches), per match, doubles use the team average. Walkovers and no-results don't change rating.
Because Elo is order-dependent, a post-close correction in an older tournament requires a **full replay** job (`replay_all_ratings()` over `matches` in `played_at` order — ~115k rows, seconds). Run it in the background after any correction to an archived tournament, then rebuild affected read rows.
Alternatives to consider: Glicko-2 (better for infrequent players).

---

## 8. Pre-built public JSON

Hosting for these files (bucket, CDN, cache invalidation) belongs in `docs/DEPLOYMENT_AWS.md` and isn't built yet; the deployment plan keeps it as a later step, to add only if public-page latency needs it. This section defines **what** the files contain and **when** they change, so the read tables in §4 are designed for it.

Generated after close and after a profile edit (debounced). Public fields only — **never** email or phone.

| Path | Content | Regenerated when |
|---|---|---|
| `/static/players/{player_id}.json` | `player_profile` + last 20 `player_match_history` + all `player_tournament_results` | close (affected players), profile edit |
| `/static/tournaments/{id}.json` | `tournament_summary` row | close, correction |
| `/static/tournaments/index.json` | list of closed tournaments (id, name, date, champion) | close |
| `/static/leaderboard.json` | top 200 from `player_profile` | close |

Until these files are served, the API endpoints that read the §4 tables serve the same data. Once they are served, the frontend reads the JSON first and uses the API for pagination beyond the first page, head-to-head queries, and as a fallback.

---

## 9. Migration plan (do in this order; each phase shippable)

**Phase 0 — Foundations**
- Add Alembic; revision 0001 = baseline of current prod schema (autogenerate from models, then verify against prod).
- Remove `ensure_*` calls from `app/main.py`; drop legacy columns (`tournaments.registration_open`, `users.google_sub`).
- Switch tests to Postgres (docker service in CI).

**Phase 1 — Core schema** (single revision with data migration; take a backup first)
- Rename tables in this order to avoid the name clash: `players → entries`, then `athletes → players`, `users → accounts`.
- Convert enum columns to text + CHECK; drop native enum types.
- Move career stat columns off `players` (old athletes) — keep values until Phase 3 backfill verifies them.
- Merge `operator_assignments` + `tournament_co_organisers` → `tournament_staff`.
- Matches: rows of `COMPLETED` tournaments → `matches` (archive, names filled); others → `live_matches`. `scores` JSON → `games`. `is_bye/is_walkover/is_no_result/is_completed` → `status` + `result_type`. `player*_id` → `side*_entry1_id`.
- `team_tie_games` → `live_matches`/`matches` with `tie_id`; `team_tie_games.team*_player_ids` → side entry columns.
- TBD placeholder entries → `side*_source` on matches; delete placeholder entries.
- `preferred_format` CSV → `preferred_formats text[]`; `tournament_date` → `starts_at`.
- Update SQLAlchemy models, Pydantic schemas, services, routes; keep API response shapes stable where possible (frontend still works).

**Phase 2 — Live scoring**
- `app/live/` package, operator endpoints, SSE, recovery, point buffer.
- Frontend: operator scoring screen (outbox, seq), viewer page on SSE.
- Retire `services/live_listener.py` / `live_updates.py` (Postgres NOTIFY) — not needed with one process.

**Phase 3 — Read models**
- Create Layer B tables; implement close pipeline + rebuild + Elo.
- Backfill: run rebuild for every closed tournament in date order; compare totals with old athlete stats; then drop old stat columns.
- Switch profile, history, leaderboard, tournament-history endpoints to read tables.

**Phase 4 — Hosting move**
- Specified in `docs/DEPLOYMENT_AWS.md`. It works with the current schema, so it can ship before, after or alongside Phases 1–3.

**Phase 5 — Cost**
- `schedule_runs`, `court_bookings`, `tournament_expenses`; organiser cost report (planned vs actual).

---

## 10. Testing checklist

- Seq handling: stale, duplicate, out-of-order, undo across game boundary rejected.
- Game completion validation against `scoring` rules (21/2/30, best of 3; custom 15-point).
- Match completion + bracket progression in one transaction; broadcast only after commit.
- Restart recovery restores scores from `match_points`.
- Point buffer flush on interval, game end and shutdown.
- SSE: snapshot first, version continuity, slow subscriber dropped, heartbeat.
- `rebuild_tournament_read_models` is idempotent (run twice → identical rows).
- Correction to an archived match → read tables and public JSON updated; rating replay runs.
- Public JSON never contains email/phone.

---

## 11. Open decisions (ask the owner before implementing that part)

1. Rating system: Elo (default above) vs Glicko-2; K values.
2. Game end: explicit operator confirmation (default) vs automatic on legal winning score.
3. Default scoring rules per category (e.g. 15-point games for friendlies?).
4. Doubles in INDIVIDUAL tournaments (schema supports it; fixture engine doesn't yet).
5. ~~Frontend hosting~~: settled in `docs/DEPLOYMENT_AWS.md`.
6. When to add Redis + a second server (suggested trigger: > 1 tournament live at once regularly with > 500 viewers each, or need for zero-downtime deploys).
7. ~~Instance size/type~~: settled in `docs/DEPLOYMENT_AWS.md`. 