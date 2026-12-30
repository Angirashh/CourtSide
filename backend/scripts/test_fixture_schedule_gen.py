"""
Stress test for fixture generation and court scheduling across every format.

Runs the REAL builder functions from app.api.routes_tournaments (the same code the
/generate-schedule endpoint calls) and the real CourtScheduler, over a grid of inputs,
then checks every result against format rules. No database needed.

Usage (from backend/):
    python scripts/stress_test_generators.py fixtures                 # all formats, every input combination
    python scripts/stress_test_generators.py fixtures --formats SWISS # one format
    python scripts/stress_test_generators.py schedule                 # court scheduling grid, ~10 s per case
    python scripts/stress_test_generators.py schedule --quick         # small grid for CI
    python scripts/stress_test_generators.py all --limit 5            # smoke run
Exit code is 1 if any case fails, so it can gate CI.

Results: stress_results/<phase>.csv (one row per case) and a printed summary.
Outcome per case:
    OK               valid input, every check passed
    REJECTED_OK      invalid input, cleanly rejected with HTTP 400
    REJECTED_VALID   valid input but the builder refused it            -> bug
    ACCEPTED_INVALID invalid input that was accepted                   -> bug (needs validation)
    CRASH            unexpected exception                              -> bug
    CHECK_FAIL       output broke a rule (listed in `problems`)        -> bug
    SCHED_FAIL       scheduler returned no schedule                    -> bug
    SLOW / POOR      schedule valid but slow (>12 s) / far from the lower bound
Rest time is held constant (REST below); it is not varied.
"""
import argparse
import collections
import csv
import math
import os
import re
import sys
import time
import traceback
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi import HTTPException  # noqa: E402
from app.services.schedule_job import compute as rt  # noqa: E402
from app.services.schedule_job.errors import ScheduleComputationError  # noqa: E402
from app.db import models  # noqa: E402
from app.services.fixture_engine.datatypes import Player as EP, MatchStage  # noqa: E402
from app.services.fixture_engine.fixture_engine import FixtureEngine  # noqa: E402
from app.services.scheduling_engine.cp_sat_solver import CourtScheduler  # noqa: E402

DUR = 15          # match duration, minutes
REST = 10         # held constant on purpose
SLOW_SECONDS = 12
POOR_RATIO = 1.5  # makespan / lower bound above this is flagged

OUT_DIR = os.path.join(os.path.dirname(__file__), "..", "stress_results")


# ----------------------------------------------------------------------------- helpers
def players(n):
    return [EP(id=f"P{i}", name=f"P{i}", seed=i) for i in range(1, n + 1)]


def db_players(n, team_a=None):
    """Stand-ins for models.Player rows (id, name, seed, team)."""
    return [SimpleNamespace(id=f"P{i}", name=f"P{i}", seed=i,
                            team=None if team_a is None else ("A" if i <= team_a else "B"))
            for i in range(1, n + 1)]


def is_real(pid):
    return bool(pid) and not str(pid).startswith("TBD")


def playable(ms):
    return [m for m in ms if not m.is_bye and not m.is_completed]


def common_checks(ms, real_ids):
    p = []
    ids = [m.id for m in ms]
    dup = [i for i, c in collections.Counter(ids).items() if c > 1]
    if dup:
        p.append(f"duplicate match ids {dup[:3]}")
    for m in ms:
        if m.player1_id and m.player1_id == m.player2_id:
            p.append(f"{m.id}: player plays self")
        if not m.player1_id:
            p.append(f"{m.id}: empty player1")
    seen = {pid for m in ms for pid in (m.player1_id, m.player2_id) if is_real(pid)}
    missing = set(real_ids) - seen
    if missing:
        p.append(f"{len(missing)} players never appear (e.g. {sorted(missing)[:3]})")
    unknown = seen - set(real_ids)
    if unknown:
        p.append(f"unknown player ids {sorted(unknown)[:3]}")
    return p


def check_bracket(ms, seed_of):
    """Play the knockout out with the higher seed always winning ("chalk"). In a correctly
    seeded bracket, every round of size 2^k then pairs seed s with seed 2^k+1-s, and no
    placeholder points at a match that doesn't exist."""
    p = []
    ko = [m for m in ms if m.stage == MatchStage.KNOCKOUT]
    if not ko:
        return p
    by_id = {m.id: m for m in ko}
    winners = {}

    def resolve(pid):
        if pid is None:
            return None
        mm = re.fullmatch(r"TBD_R(\d+)_M(\d+)_Win", str(pid))
        if mm:
            src = f"KO_R{mm.group(1)}_M{mm.group(2)}"
            if src not in by_id:
                p.append(f"placeholder {pid} points at missing match {src}")
                return None
            return winners.get(src)
        return pid

    rounds = sorted({m.round_num for m in ko})
    for r in rounds:
        field = []
        for m in sorted((m for m in ko if m.round_num == r), key=lambda m: m.id):
            a, b = resolve(m.player1_id), resolve(m.player2_id)
            if a is None or b is None:
                continue
            sa, sb = seed_of(a), seed_of(b)
            winners[m.id] = a if sa < sb else b
            field.append(tuple(sorted((sa, sb))))
        entrants = sorted(s for pair in field for s in pair)
        # only check full power-of-two rounds once byes are absorbed
        size = len(entrants)
        if size >= 4 and size & (size - 1) == 0 and entrants == list(range(1, size + 1)):
            bad = [f"{a}v{b}" for a, b in field if a + b != size + 1]
            if bad:
                p.append(f"KO round {r} (last {size}) pairs seeds {bad[:3]}; expected s v {size + 1}-s")
    finals = [m for m in ko if m.round_num == rounds[-1]]
    if len(finals) != 1:
        p.append(f"last KO round has {len(finals)} matches, expected 1")
    return p


def ko_seed_of(real_seed):
    def f(pid):
        m = re.fullmatch(r"TBD_Seed_?(\d+)", str(pid))
        return int(m.group(1)) if m else real_seed[pid]
    return f


# ----------------------------------------------------------------------------- formats
# Each returns (expected_valid, builder, checker)

def case_knockout(n):
    ps = players(n)

    def build():
        return rt._build_knockout_template_matches(ps, FixtureEngine())

    def check(ms):
        p = common_checks(ms, [x.id for x in ps])
        if len(playable(ms)) != n - 1:
            p.append(f"{len(playable(ms))} playable matches, expected {n - 1}")
        p += check_bracket(ms, ko_seed_of({x.id: x.seed for x in ps}))
        return p
    return n >= 2, build, check


def case_group_ko(n, g):
    ps = players(n)

    def build():
        return rt._build_group_template_matches(ps, g, FixtureEngine())

    def check(ms):
        p = common_checks(ms, [x.id for x in ps])
        grp = [m for m in ms if m.stage == MatchStage.GROUP]
        members = collections.defaultdict(set)
        pairs = collections.Counter()
        for m in grp:
            for pid in (m.player1_id, m.player2_id):
                if pid:
                    members[m.group_id].add(pid)
            if not m.is_bye:
                pairs[frozenset((m.player1_id, m.player2_id))] += 1
        if len(members) != g:
            p.append(f"{len(members)} non-empty groups, expected {g}")
        sizes = sorted(len(s) for s in members.values())
        if sizes and sizes[-1] - sizes[0] > 1:
            p.append(f"group sizes uneven {sizes}")
        if sizes and sizes[0] < 2:
            p.append(f"a group has {sizes[0]} player(s)")
        for gid, mem in members.items():
            for a in mem:
                for b in mem:
                    if a < b and pairs[frozenset((a, b))] != 1:
                        p.append(f"{gid}: {a} v {b} played {pairs[frozenset((a, b))]} times")
                        break
        top = {m.group_id for m in grp for pid in (m.player1_id,) if pid in {f'P{i}' for i in range(1, g + 1)}}
        if g <= n and len(top) != min(g, len(members)):
            p.append("top seeds not spread one per group")
        ko = playable([m for m in ms if m.stage == MatchStage.KNOCKOUT])
        if len(ko) != 2 * g - 1:
            p.append(f"{len(ko)} KO matches, expected {2 * g - 1} for {2 * g} qualifiers")
        if 2 * g > n:
            p.append(f"{2 * g} KO qualifiers but only {n} players")
        p += check_bracket(ms, ko_seed_of({x.id: x.seed for x in ps}))
        return p
    return (g >= 1 and 2 * g <= n), build, check


def case_swiss(n, r):
    ps = players(n)

    def build():
        if r > n - 1:  # mirrors the route's validation, which lives outside the builder
            raise HTTPException(400, "too many rounds")
        return rt._build_swiss_template_matches(ps, FixtureEngine(), num_swiss_rounds=r)

    def check(ms):
        p = common_checks(ms, [x.id for x in ps])
        sw = [m for m in ms if m.stage == MatchStage.SWISS]
        r1 = [m for m in sw if m.round_num == 1]
        cnt = collections.Counter(pid for m in r1 for pid in (m.player1_id, m.player2_id) if pid)
        if any(c != 1 for c in cnt.values()) or len(cnt) != n:
            p.append("round 1: not every player exactly once")
        if sum(1 for m in r1 if m.is_bye) != n % 2:
            p.append("round 1: wrong number of byes")
        for rr in range(2, r + 1):
            k = len(playable([m for m in sw if m.round_num == rr]))
            if k != n // 2:
                p.append(f"round {rr}: {k} matches, expected {n // 2}")
        if max((m.round_num for m in sw), default=0) != r:
            p.append(f"{max((m.round_num for m in sw), default=0)} Swiss rounds, expected {r}")
        q = min(4, n)
        if len(playable([m for m in ms if m.stage == MatchStage.KNOCKOUT])) != q - 1:
            p.append(f"KO stage should have {q - 1} matches")
        p += check_bracket(ms, ko_seed_of({x.id: x.seed for x in ps}))
        return p
    return 1 <= r <= n - 1, build, check


def case_round_robin(n, k):
    ps = db_players(n)

    def build():
        return rt._build_round_robin_template_matches(ps, k)

    def check(ms):
        p = common_checks(ms, [x.id for x in ps])
        cnt = collections.Counter(pid for m in ms for pid in (m.player1_id, m.player2_id))
        wrong = [pid for pid in (x.id for x in ps) if cnt[pid] != k]
        if wrong:
            p.append(f"{len(wrong)} players don't have exactly {k} matches")
        pairs = collections.Counter(frozenset((m.player1_id, m.player2_id)) for m in ms)
        if any(c > 1 for c in pairs.values()):
            p.append("repeated opponent")
        return p
    return 1 <= k <= n - 1 and (n * k) % 2 == 0, build, check


def case_team_friendly(a, b, k):
    ps = db_players(a + b, team_a=a)

    def build():
        return rt._build_team_friendly_template_matches(ps, k)

    def check(ms):
        p = common_checks(ms, [x.id for x in ps])
        team = {x.id: x.team for x in ps}
        if any(team[m.player1_id] == team[m.player2_id] for m in ms):
            p.append("teammates paired")
        cnt = collections.Counter(pid for m in ms for pid in (m.player1_id, m.player2_id))
        small = [x.id for x in ps if team[x.id] == ("A" if a <= b else "B")]
        if any(cnt[pid] != k for pid in small):
            p.append(f"smaller team: not every player has {k} matches")
        large = [cnt[x.id] for x in ps if x.id not in small]
        if large and max(large) - min(large) > 1:
            p.append(f"larger team quotas uneven {min(large)}..{max(large)}")
        pairs = collections.Counter(frozenset((m.player1_id, m.player2_id)) for m in ms)
        if any(c > 1 for c in pairs.values()):
            p.append("repeated opponent")
        return p
    return min(a, b) >= 2 and 1 <= k <= max(a, b), build, check


# ----------------------------------------------------------------------------- runner
def run_fixture_case(fmt, params, case):
    valid, build, check = case
    t = time.perf_counter()
    try:
        ms = build()
    except (HTTPException, ScheduleComputationError) as e:
        return dict(outcome="REJECTED_OK" if not valid else "REJECTED_VALID",
                    seconds=time.perf_counter() - t, problems=str(e.detail)[:200]), None
    except Exception as e:  # noqa: BLE001
        return dict(outcome="CRASH", seconds=time.perf_counter() - t,
                    problems=f"{type(e).__name__}: {e}"[:200] + " @ " + traceback.format_exc().splitlines()[-3].strip()), None
    secs = time.perf_counter() - t
    try:
        problems = check(ms)
    except Exception as e:  # noqa: BLE001
        problems = [f"checker crashed: {type(e).__name__}: {e}"]
    if not valid:
        outcome = "ACCEPTED_INVALID"
    elif problems:
        outcome = "CHECK_FAIL"
    else:
        outcome = "OK"
    return dict(outcome=outcome, seconds=secs, matches=len(playable(ms)),
                problems="; ".join(problems)[:400]), ms


def fixture_grid():
    for n in range(2, 129):  # the route itself rejects < 2 players before any builder runs
        yield "KNOCKOUT", dict(players=n), case_knockout(n)
    for n in range(2, 101):
        for g in range(1, n + 2):
            yield "GROUP_KNOCKOUT", dict(players=n, groups=g), case_group_ko(n, g)
    for n in range(2, 101):
        rounds = range(1, n + 1) if n <= 40 else sorted({1, 2, 3, rt.default_swiss_rounds(n), 10, n - 1, n})
        for r in rounds:
            yield "SWISS_KNOCKOUT", dict(players=n, rounds=r), case_swiss(n, r)
    for n in range(2, 101):
        # Full sweep for small rosters. For larger ones, sample, keeping only ONE odd-total
        # (impossible) case per roster: each of those currently burns the solver's 5 s cap.
        if n <= 12:
            ks = range(0, n + 1)
        else:
            ks = {1, 2, 3, 4, 5, 6, n // 2, n - 2, n - 1, n}
            ks = sorted(k for k in ks if (n * k) % 2 == 0 or k == n) + ([3] if n % 2 else [])
            ks = sorted(set(ks))
        for k in ks:
            yield "ROUND_ROBIN", dict(players=n, matches_per_player=k), case_round_robin(n, k)
    sizes = [1, 2, 3, 4, 5, 7, 8, 12, 20, 35, 50]
    for a in sizes:
        for b in sizes:
            if a > b:
                continue
            ks = range(0, b + 2) if b <= 8 else sorted({1, 2, 3, a, b // 2, b, b + 1})
            for k in ks:
                yield "TEAM_FRIENDLY", dict(team_a=a, team_b=b, matches_per_player=k), case_team_friendly(a, b, k)


# ----------------------------------------------------------------------------- scheduling
def lower_bound(ms, courts):
    act = playable(ms)
    if not act:
        return 0
    lb_total = math.ceil(len(act) / courts) * DUR
    per_player = collections.Counter(pid for m in act for pid in (m.player1_id, m.player2_id) if is_real(pid))
    lb_player = max(((c * DUR + (c - 1) * REST) for c in per_player.values()), default=0)

    def seq(stage_ms):
        rounds = collections.Counter(m.round_num for m in stage_ms)
        if not rounds:
            return 0
        return sum(math.ceil(c / courts) * DUR for c in rounds.values()) + (len(rounds) - 1) * REST

    grp = [m for m in act if m.stage == MatchStage.GROUP]
    grp_lb = 0
    if grp:
        per_group_rounds = collections.defaultdict(set)
        for m in grp:
            per_group_rounds[m.group_id].add(m.round_num)
        grp_lb = max(math.ceil(len(grp) / courts) * DUR,
                     max(len(r) * DUR + (len(r) - 1) * REST for r in per_group_rounds.values()))
    sw = seq([m for m in act if m.stage == MatchStage.SWISS])
    ko = seq([m for m in act if m.stage == MatchStage.KNOCKOUT])
    feeder = grp_lb or sw
    chain = feeder + (REST if feeder and ko else 0) + ko
    return max(lb_total, lb_player, chain)


def check_schedule(ms, res, courts, avail, precedence=(), parallel=()):
    p = []
    act = {m.id: m for m in playable(ms)}
    sched = {s["match_id"]: s for s in res["schedule"]}
    if set(sched) != set(act):
        p.append(f"{len(set(act) - set(sched))} matches unscheduled, {len(set(sched) - set(act))} extra")
    by_court = collections.defaultdict(list)
    by_player = collections.defaultdict(list)
    for mid, s in sched.items():
        if s["end_minute"] - s["start_minute"] != DUR:
            p.append(f"{mid}: wrong duration")
        c = int(s["court_id"].split("_")[1])
        if not 1 <= c <= courts:
            p.append(f"{mid}: court {c} out of range")
        if s["start_minute"] < avail.get(c, 0):
            p.append(f"{mid}: starts before {s['court_id']} opens")
        by_court[c].append((s["start_minute"], s["end_minute"], mid))
        m = act.get(mid)
        if m:
            for pid in (m.player1_id, m.player2_id):
                if is_real(pid):
                    by_player[pid].append((s["start_minute"], s["end_minute"], mid))
    for c, iv in by_court.items():
        iv.sort()
        for x, y in zip(iv, iv[1:]):
            if y[0] < x[1]:
                p.append(f"Court_{c}: {x[2]} overlaps {y[2]}")
                break
    allowed = {frozenset(x) for x in parallel}
    for pid, iv in by_player.items():
        iv.sort()
        for i, x in enumerate(iv):
            for y in iv[i + 1:]:
                if frozenset((x[2], y[2])) in allowed:
                    continue
                if y[0] < x[1] + REST:
                    p.append(f"{pid}: {x[2]} and {y[2]} too close")
                    break
    # stage / round order
    def ends(pred):
        return [sched[i]["end_minute"] for i, m in act.items() if i in sched and pred(m)]

    def starts(pred):
        return [sched[i]["start_minute"] for i, m in act.items() if i in sched and pred(m)]
    for stage in (MatchStage.SWISS, MatchStage.KNOCKOUT):
        rounds = sorted({m.round_num for m in act.values() if m.stage == stage})
        for a, b in zip(rounds, rounds[1:]):
            e = ends(lambda m: m.stage == stage and m.round_num == a)
            s = starts(lambda m: m.stage == stage and m.round_num == b)
            if e and s and min(s) < max(e) + REST:
                p.append(f"{stage.value} round {b} starts before round {a} ends")
    groups = {m.group_id for m in act.values() if m.stage == MatchStage.GROUP}
    for g in groups:
        rounds = sorted({m.round_num for m in act.values() if m.group_id == g})
        for a, b in zip(rounds, rounds[1:]):
            e = ends(lambda m: m.group_id == g and m.round_num == a)
            s = starts(lambda m: m.group_id == g and m.round_num == b)
            if e and s and min(s) < max(e) + REST:
                p.append(f"{g} round {b} starts before round {a} ends")
    feeder = ends(lambda m: m.stage in (MatchStage.GROUP, MatchStage.SWISS))
    ko1 = [m.round_num for m in act.values() if m.stage == MatchStage.KNOCKOUT]
    if feeder and ko1:
        s = starts(lambda m: m.stage == MatchStage.KNOCKOUT and m.round_num == min(ko1))
        if s and min(s) < max(feeder) + REST:
            p.append("knockout starts before group/Swiss stage ends")
    for a, b in precedence:
        if a in sched and b in sched and sched[b]["start_minute"] < sched[a]["end_minute"] + REST:
            p.append(f"tie game {b} starts before {a} ends")
    # booking windows must cover their matches
    for name, w in res["court_bookings"].items():
        c = int(name.split("_")[1])
        for s0, e0, mid in by_court.get(c, []):
            if s0 < w["booked_from_minute"] or e0 > w["booked_until_minute"]:
                p.append(f"{mid} outside {name} booking window")
                break
    return p


def run_schedule_case(fmt, params, ms, courts, avail=None, precedence=(), parallel=()):
    avail = avail or {}
    t = time.perf_counter()
    try:
        res = CourtScheduler.schedule_matches(
            matches=ms, num_courts=courts, match_duration=DUR, rest_time=REST,
            court_hourly_cost=400, time_grid_minutes=rt.TIME_GRID_MINUTES,
            court_available_from=avail, match_precedence=list(precedence),
            allow_overlap_pairs=list(parallel))
    except Exception as e:  # noqa: BLE001
        return dict(outcome="CRASH", seconds=time.perf_counter() - t, problems=f"{type(e).__name__}: {e}"[:300])
    secs = time.perf_counter() - t
    lb = lower_bound(ms, courts)
    row = dict(seconds=secs, matches=len(playable(ms)), solver_status=res["status"],
               makespan=res["makespan_minutes"], lower_bound=lb,
               ratio=round(res["makespan_minutes"] / lb, 2) if lb else "")
    if res["status"] == "NO_ACTIVE_MATCHES":
        row["outcome"] = "OK"
        return row
    if res["status"] not in ("OPTIMAL", "FEASIBLE"):
        row.update(outcome="SCHED_FAIL", problems=f"solver status {res['status']}")
        return row
    problems = check_schedule(ms, res, courts, avail, precedence, parallel)
    if problems:
        row.update(outcome="CHECK_FAIL", problems="; ".join(problems)[:400])
    elif lb and res["makespan_minutes"] > POOR_RATIO * lb:
        row["outcome"] = "POOR"
    elif secs > SLOW_SECONDS:
        row["outcome"] = "SLOW"
    else:
        row["outcome"] = "OK"
    return row


def team_tie_games(fixtures, games_per_tie, play_all):
    """Same expansion as app/services/schedule_job/apply.py's _apply_team_result: each tie becomes N games."""
    from app.services.fixture_engine.datatypes import Match
    games, precedence, parallel = [], [], []
    for f in fixtures:
        if f.is_bye:
            continue
        prev, ids = None, []
        for k in range(1, games_per_tie + 1):
            gid = f"{f.id}_G{k}"
            games.append(Match(id=gid, round_num=f.round_num, stage=f.stage, group_id=f.group_id,
                               player1_id=f.player1_id, player2_id=f.player2_id))
            if play_all:
                parallel += [(i, gid) for i in ids]
            elif prev:
                precedence.append((prev, gid))
            prev = gid
            ids.append(gid)
    return games, precedence, parallel


def schedule_grid(quick):
    P = [2, 3, 5, 8, 12, 16, 24, 32, 48, 64, 100] if not quick else [3, 8, 16, 32]
    C = [1, 2, 4, 6, 10] if not quick else [1, 4, 10]
    for n in P:
        groups = sorted({g for g in (1, 2, max(1, n // 4), n // 2) if 1 <= g and 2 * g <= n})
        swiss = sorted({r for r in (1, rt.default_swiss_rounds(n), min(n - 1, 8)) if 1 <= r <= n - 1})
        rr = sorted({k for k in (1, 3, 5, n - 1 if n <= 16 else 0) if 1 <= k <= n - 1 and n * k % 2 == 0})
        tf = sorted({k for k in (1, 3, n - n // 2) if n >= 4 and 1 <= k <= n - n // 2})
        for c in C:
            yield "KNOCKOUT", dict(players=n, courts=c), case_knockout(n)
            for g in groups:
                yield "GROUP_KNOCKOUT", dict(players=n, groups=g, courts=c), case_group_ko(n, g)
            for r in swiss:
                yield "SWISS_KNOCKOUT", dict(players=n, rounds=r, courts=c), case_swiss(n, r)
            for k in rr:
                yield "ROUND_ROBIN", dict(players=n, matches_per_player=k, courts=c), case_round_robin(n, k)
            for k in tf:
                yield "TEAM_FRIENDLY", dict(team_a=n // 2, team_b=n - n // 2, matches_per_player=k, courts=c), \
                    case_team_friendly(n // 2, n - n // 2, k)


def team_schedule_grid(quick):
    T = [2, 3, 4, 6, 8, 12, 16] if not quick else [4, 8]
    C = [1, 2, 4, 8] if not quick else [2, 4]
    for t in T:
        teams = [SimpleNamespace(id=f"T{i}", name=f"T{i}", seed=i) for i in range(1, t + 1)]
        for fmt in ("GROUP_KNOCKOUT", "SWISS_KNOCKOUT", "KNOCKOUT"):
            tour = SimpleNamespace(format=getattr(models.TournamentFormat, fmt))
            for c in C:
                for games, play_all in ((3, False), (5, False), (5, True)):
                    yield fmt, dict(teams=t, courts=c, games_per_tie=games, play_all=play_all), tour, teams


# ----------------------------------------------------------------------------- main
def write(path, rows):
    keys = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def summarise(name, rows):
    print(f"\n=== {name}: {len(rows)} cases ===")
    tab = collections.defaultdict(collections.Counter)
    for r in rows:
        tab[r["format"]][r["outcome"]] += 1
    for fmt, c in tab.items():
        print(f"  {fmt:16s} " + ", ".join(f"{k}={v}" for k, v in sorted(c.items())))
    bad = [r for r in rows if r["outcome"] not in ("OK", "REJECTED_OK")]
    seen = set()
    for r in bad:
        key = (r["format"], r["outcome"], re.sub(r"\d+", "#", str(r.get("problems", "")))[:90])
        if key in seen:
            continue
        seen.add(key)
        n_same = sum(1 for x in bad if (x["format"], x["outcome"],
                     re.sub(r"\d+", "#", str(x.get("problems", "")))[:90]) == key)
        params = {k: v for k, v in r.items() if k not in ("format", "outcome", "problems", "seconds")}
        print(f"  [{r['outcome']}] {r['format']} x{n_same}  e.g. {params}\n      {r.get('problems', '')}")


BAD = ("REJECTED_VALID", "ACCEPTED_INVALID", "CRASH", "CHECK_FAIL", "SCHED_FAIL")


def wanted(fmt, formats):
    return not formats or any(fmt.replace("TEAM_", "").startswith(f) or fmt.startswith(f) for f in formats)


def phase_fixtures(formats, limit):
    rows = []
    path = os.path.join(OUT_DIR, "fixtures.csv")
    last = time.perf_counter()
    for fmt, params, case in fixture_grid():
        if not wanted(fmt, formats):
            continue
        if limit and len(rows) >= limit:
            break
        res, _ = run_fixture_case(fmt, params, case)
        res["seconds"] = round(res["seconds"], 3)
        rows.append(dict(format=fmt, **params, **res))
        if res["outcome"] in BAD or res["seconds"] > 1:
            print(f"{fmt:15s} {params} -> {res['outcome']} {res['seconds']}s {res.get('problems', '')[:120]}", flush=True)
        if time.perf_counter() - last > 5:  # save progress every few seconds
            write(path, rows)
            print(f"  ... {len(rows)} fixture cases done (at {fmt} {params})", flush=True)
            last = time.perf_counter()
    write(path, rows)
    summarise("FIXTURES", rows)
    return rows


def phase_schedule(quick, formats, limit):
    rows = []
    path = os.path.join(OUT_DIR, "schedule.csv")
    for fmt, params, case in schedule_grid(quick):
        if not wanted(fmt, formats):
            continue
        if limit and len(rows) >= limit:
            break
        courts = params["courts"]
        res, ms = run_fixture_case(fmt, params, case)
        if res["outcome"] == "OK":
            res = run_schedule_case(fmt, params, ms, courts)
        res["seconds"] = round(res["seconds"], 2)
        rows.append(dict(format=fmt, **params, **res))
        print(f"{fmt:15s} {params} -> {res['outcome']} {res.get('makespan', '')}/{res.get('lower_bound', '')} "
              f"{res['seconds']}s", flush=True)
        write(path, rows)
    # staggered court opening (last court opens 45 min late)
    for fmt, params, case in [("GROUP_KNOCKOUT", dict(players=24, groups=6), case_group_ko(24, 6)),
                              ("ROUND_ROBIN", dict(players=16, matches_per_player=3), case_round_robin(16, 3))]:
        if not wanted(fmt, formats) or (limit and len(rows) >= limit):
            continue
        for c in (2, 4):
            res, ms = run_fixture_case(fmt, params, case)
            res = run_schedule_case(fmt, params, ms, c, avail={c: 45})
            res["seconds"] = round(res["seconds"], 2)
            rows.append(dict(format=fmt + "+LATE_COURT", **params, courts=c, **res))
            write(path, rows)
    for fmt, params, tour, teams in team_schedule_grid(quick):
        if not wanted("TEAM_" + fmt, formats) or (limit and len(rows) >= limit):
            continue
        t0 = time.perf_counter()
        try:
            fixtures = rt._build_team_template_matches(tour.format.value, teams, 2, None)
            games, prec, par = team_tie_games(fixtures, params["games_per_tie"], params["play_all"])
            res = run_schedule_case(fmt, params, games, params["courts"], precedence=prec, parallel=par)
        except (HTTPException, ScheduleComputationError) as e:
            res = dict(outcome="REJECTED_OK" if params["teams"] < 4 and fmt == "GROUP_KNOCKOUT" else "REJECTED_VALID",
                       seconds=time.perf_counter() - t0, problems=str(e.detail))
        except Exception as e:  # noqa: BLE001
            res = dict(outcome="CRASH", seconds=time.perf_counter() - t0, problems=f"{type(e).__name__}: {e}")
        res["seconds"] = round(res["seconds"], 2)
        rows.append(dict(format="TEAM_" + fmt, **params, **res))
        print(f"TEAM_{fmt:15s} {params} -> {res['outcome']} {res['seconds']}s", flush=True)
        write(path, rows)
    summarise("SCHEDULE", rows)
    return rows


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Stress-test fixture generation and court scheduling.")
    ap.add_argument("phase", choices=["fixtures", "schedule", "all"])
    ap.add_argument("--quick", action="store_true", help="small scheduling grid (for CI)")
    ap.add_argument("--formats", nargs="*", default=[],
                    help="only these formats, e.g. KNOCKOUT GROUP_KNOCKOUT SWISS ROUND_ROBIN TEAM_FRIENDLY TEAM_")
    ap.add_argument("--limit", type=int, default=0, help="stop after N cases per phase (smoke run)")
    a = ap.parse_args()
    os.makedirs(OUT_DIR, exist_ok=True)
    all_rows = []
    if a.phase in ("fixtures", "all"):
        all_rows += phase_fixtures(a.formats, a.limit)
    if a.phase in ("schedule", "all"):
        all_rows += phase_schedule(a.quick, a.formats, a.limit)
    failures = sum(1 for r in all_rows if r["outcome"] in BAD)
    print(f"\n{failures} failing case(s). Details: {os.path.abspath(OUT_DIR)}")
    sys.exit(1 if failures else 0)