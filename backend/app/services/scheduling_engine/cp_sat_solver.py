import collections
import math
from typing import List, Dict, Any, Optional, Tuple
from app.services.fixture_engine.datatypes import Match, MatchStage


class CourtScheduler:
    @staticmethod
    def schedule_matches(
        matches: List[Match],
        num_courts: int,
        match_duration: int = 35,
        rest_time: int = 25,
        court_hourly_cost: float = 40.0,
        time_grid_minutes: int = 30,
        court_available_from: Optional[Dict[int, int]] = None,
        match_precedence: Optional[List[Tuple[str, str]]] = None,
        allow_overlap_pairs: Optional[List[Tuple[str, str]]] = None,
        max_time_seconds: Optional[float] = None,
    ) -> Dict[str, Any]:
        # Imported lazily so `ortools` only loads when a schedule is actually being computed —
        # importing this module (or anything that imports it, like `app.main`) must not pull in
        # ortools, since the AWS deploy moves this computation to a separate Lambda package.
        from ortools.sat.python import cp_model
        """
        Assigns matches to courts and time slots.
        Optimizes for both tournament duration (makespan) and court rental cost
        by de-ramping courts and booking each court only for its required window.

        Individual matches are still packed back-to-back at whatever cadence the format
        needs (no artificial gaps between them) — only each court's overall booking WINDOW
        (its first match's start, its last match's end) is snapped to a `time_grid_minutes`
        boundary, since that's the part an organiser actually has to call a venue and book.
        Snapping every match's start to that same grid would insert idle time between every
        single match whenever the real match+rest cycle is shorter than the grid (e.g. a
        12-minute match on a 30-minute grid), which defeats minimizing idle time.

        `court_available_from` (1-indexed by court number, matching the `Court_{n}` IDs this
        returns) lets individual courts open later than the others — e.g. 3 courts free from the
        tournament's start but a 4th not booked for another 30 minutes. A court with no entry (or
        this left as None entirely) is available from minute 0, same as before this existed.
        """
        active_matches = [m for m in matches if not m.is_bye and not m.is_completed]
        if not active_matches:
            return {
                "status": "NO_ACTIVE_MATCHES",
                "makespan_minutes": 0,
                "total_cost": 0.0,
                "court_bookings": {},
                "schedule": []
            }

        court_available_from = court_available_from or {}
        match_precedence = match_precedence or []
        allow_overlap_pairs = {frozenset(pair) for pair in (allow_overlap_pairs or [])}
        max_available_from = max(court_available_from.values(), default=0)
        horizon = len(active_matches) * (match_duration + rest_time) + max_available_from
        model = cp_model.CpModel()

        match_starts = {}
        match_ends = {}
        court_intervals = collections.defaultdict(list)
        player_intervals = collections.defaultdict(list)
        player_match_ids = collections.defaultdict(list)
        player_match_vars = collections.defaultdict(list)
        padded_ends = {}
        match_presences = {}

        # 1. Variables & Interval Setup
        for m in active_matches:
            start_var = model.NewIntVar(0, horizon, f"start_{m.id}")
            end_var = model.NewIntVar(0, horizon, f"end_{m.id}")
            model.NewIntervalVar(start_var, match_duration, end_var, f"interval_{m.id}")

            match_starts[m.id] = start_var
            match_ends[m.id] = end_var

            court_presences_for_m = []
            for c in range(1, num_courts + 1):
                presence = model.NewBoolVar(f"pres_{m.id}_C{c}")
                court_presences_for_m.append(presence)
                match_presences[(m.id, c)] = presence

                opt_interval = model.NewOptionalIntervalVar(
                    start_var, match_duration, end_var, presence, f"court_int_{m.id}_C{c}"
                )
                court_intervals[c].append(opt_interval)

            model.AddExactlyOne(court_presences_for_m)

            # Player rest intervals
            padded_end_var = model.NewIntVar(0, horizon + rest_time, f"padded_end_{m.id}")
            model.Add(padded_end_var == start_var + match_duration + rest_time)
            padded_ends[m.id] = padded_end_var

            if m.player1_id and not str(m.player1_id).startswith("TBD"):
                p1_int = model.NewIntervalVar(start_var, match_duration + rest_time, padded_end_var, f"p1_{m.id}")
                player_intervals[m.player1_id].append(p1_int)
                player_match_ids[m.player1_id].append(m.id)
                player_match_vars[m.player1_id].append((start_var, end_var, m.id))

            if m.player2_id and not str(m.player2_id).startswith("TBD"):
                p2_int = model.NewIntervalVar(start_var, match_duration + rest_time, padded_end_var, f"p2_{m.id}")
                player_intervals[m.player2_id].append(p2_int)
                player_match_ids[m.player2_id].append(m.id)
                player_match_vars[m.player2_id].append((start_var, end_var, m.id))

        # 2. Overlap Constraints
        for c in range(1, num_courts + 1):
            model.AddNoOverlap(court_intervals[c])

        for pid, intervals in player_intervals.items():
            if len(intervals) > 1:
                match_ids = player_match_ids[pid]
                if not any(pair.issubset(match_ids) for pair in allow_overlap_pairs):
                    model.AddNoOverlap(intervals)
                    continue
                for index, first_id in enumerate(match_ids):
                    for second_id in match_ids[index + 1:]:
                        if frozenset((first_id, second_id)) in allow_overlap_pairs:
                            continue
                        ordered = model.NewBoolVar(f"player_order_{pid}_{first_id}_{second_id}")
                        model.Add(match_starts[first_id] >= padded_ends[second_id]).OnlyEnforceIf(ordered)
                        model.Add(match_starts[second_id] >= padded_ends[first_id]).OnlyEnforceIf(ordered.Not())

        for before_id, after_id in match_precedence:
            if before_id in match_ends and after_id in match_starts:
                model.Add(match_starts[after_id] >= match_ends[before_id] + rest_time)

        # 2b. Player Rest Preference
        # The no-overlap constraint above only guarantees a player's matches are at
        # least `rest_time` apart — it says nothing about whether that's the ONLY gap
        # they get. Left alone, the solver is just as happy to slot a player's next
        # match in the instant their minimum rest ends, match after match with no
        # breathing room. We can't fix that by leaving a court idle (makespan/cost
        # above stay the priority), but with several courts and far more matches
        # overall than any one player is in, there's almost always another player's
        # match that can fill what would otherwise be a back-to-back slot — at zero
        # cost to court utilization, just a different assignment of the same matches.
        # `touch` fires whenever two of a player's matches land exactly `rest_time`
        # apart (the tightest the no-overlap constraint allows), in either order; the
        # objective below nudges the solver away from that when a free swap exists.
        consecutive_play_penalties = []
        for pid, pmatches in player_match_vars.items():
            for i in range(len(pmatches)):
                s_i, e_i, match_i = pmatches[i]
                for j in range(i + 1, len(pmatches)):
                    s_j, e_j, match_j = pmatches[j]
                    if frozenset((match_i, match_j)) in allow_overlap_pairs:
                        continue

                    touch_fwd = model.NewBoolVar(f"touch_{pid}_{i}_{j}_fwd")
                    model.Add(s_j - e_i != rest_time).OnlyEnforceIf(touch_fwd.Not())
                    consecutive_play_penalties.append(touch_fwd)

                    touch_bwd = model.NewBoolVar(f"touch_{pid}_{i}_{j}_bwd")
                    model.Add(s_i - e_j != rest_time).OnlyEnforceIf(touch_bwd.Not())
                    consecutive_play_penalties.append(touch_bwd)

        # 3. Round Precedence Constraints
        # GROUP-stage round-robin pairings are fixed in advance and don't depend on
        # other rounds' results, so a group's rounds are only chained against its
        # OWN matches -- this must never force one group to wait on another group's
        # matches just because they share the round number label, or courts sit
        # idle for no real reason. SWISS and KNOCKOUT rounds genuinely depend on the
        # previous round's results (next round's pairings/participants aren't known
        # until it finishes), so those stay globally synchronized across every court.
        group_matches = [m for m in active_matches if m.stage == MatchStage.GROUP]
        swiss_matches = [m for m in active_matches if m.stage == MatchStage.SWISS]
        knockout_matches = [m for m in active_matches if m.stage == MatchStage.KNOCKOUT]

        feeder_stage_end = None  # last group/swiss round's completion, gates knockout round 1

        if group_matches:
            by_group_round = collections.defaultdict(list)
            for m in group_matches:
                by_group_round[(m.group_id, m.round_num)].append(m)

            rounds_by_group = collections.defaultdict(set)
            for (gid, rnd) in by_group_round:
                rounds_by_group[gid].add(rnd)

            group_final_ends = []
            for gid, rounds in rounds_by_group.items():
                sorted_rounds = sorted(rounds)
                round_end_vars = {}
                for rnd in sorted_rounds:
                    ms = by_group_round[(gid, rnd)]
                    round_end = model.NewIntVar(0, horizon, f"grp_{gid}_r{rnd}_end")
                    model.AddMaxEquality(round_end, [match_ends[m.id] for m in ms])
                    round_end_vars[rnd] = round_end

                for i in range(len(sorted_rounds) - 1):
                    curr_end = round_end_vars[sorted_rounds[i]]
                    for m in by_group_round[(gid, sorted_rounds[i + 1])]:
                        model.Add(match_starts[m.id] >= curr_end + rest_time)

                group_final_ends.append(round_end_vars[sorted_rounds[-1]])

            feeder_stage_end = model.NewIntVar(0, horizon, "group_stage_end")
            model.AddMaxEquality(feeder_stage_end, group_final_ends)

        if swiss_matches:
            by_round = collections.defaultdict(list)
            for m in swiss_matches:
                by_round[m.round_num].append(m)
            sorted_rounds = sorted(by_round.keys())
            round_end_vars = {}
            for rnd in sorted_rounds:
                round_end = model.NewIntVar(0, horizon, f"swiss_r{rnd}_end")
                model.AddMaxEquality(round_end, [match_ends[m.id] for m in by_round[rnd]])
                round_end_vars[rnd] = round_end

            for i in range(len(sorted_rounds) - 1):
                curr_end = round_end_vars[sorted_rounds[i]]
                for m in by_round[sorted_rounds[i + 1]]:
                    model.Add(match_starts[m.id] >= curr_end + rest_time)

            feeder_stage_end = round_end_vars[sorted_rounds[-1]]

        if knockout_matches:
            by_round = collections.defaultdict(list)
            for m in knockout_matches:
                by_round[m.round_num].append(m)
            sorted_rounds = sorted(by_round.keys())
            round_end_vars = {}
            for rnd in sorted_rounds:
                round_end = model.NewIntVar(0, horizon, f"ko_r{rnd}_end")
                model.AddMaxEquality(round_end, [match_ends[m.id] for m in by_round[rnd]])
                round_end_vars[rnd] = round_end

            for i in range(len(sorted_rounds) - 1):
                curr_end = round_end_vars[sorted_rounds[i]]
                for m in by_round[sorted_rounds[i + 1]]:
                    model.Add(match_starts[m.id] >= curr_end + rest_time)

            if feeder_stage_end is not None:
                for m in by_round[sorted_rounds[0]]:
                    model.Add(match_starts[m.id] >= feeder_stage_end + rest_time)

        # 4. Court-Specific Booking Windows (Cost Efficiency)
        court_start_vars = {}
        court_end_vars = {}
        court_used_vars = {}
        court_durations = []

        court_packing_penalties = []

        for c in range(1, num_courts + 1):
            court_used = model.NewBoolVar(f"court_used_{c}")
            court_used_vars[c] = court_used

            available_from = court_available_from.get(c, 0)
            c_start = model.NewIntVar(available_from, horizon, f"c_start_{c}")
            c_end = model.NewIntVar(0, horizon, f"c_end_{c}")
            court_start_vars[c] = c_start
            court_end_vars[c] = c_end

            # If match m is on court c, it constrains court start/end
            for m in active_matches:
                p = match_presences[(m.id, c)]
                # Link usage
                model.Add(court_used >= p)
                # Link window boundaries conditionally
                model.Add(c_start <= match_starts[m.id]).OnlyEnforceIf(p)
                model.Add(c_end >= match_ends[m.id]).OnlyEnforceIf(p)
                # A court that isn't free yet can't host a match before it opens — this is the
                # only change needed to support staggered court availability: the existing
                # "start every used court as early as possible" objective term already pulls
                # each court toward its own floor instead of absolute zero once this exists.
                if available_from:
                    model.Add(match_starts[m.id] >= available_from).OnlyEnforceIf(p)

                # Penalty: higher court index costs slightly more to force matches onto Court 1/2 first
                court_packing_penalties.append(p * (c * 5))

            # Duration for this specific court
            c_dur = model.NewIntVar(0, horizon, f"c_dur_{c}")
            model.Add(c_dur == c_end - c_start).OnlyEnforceIf(court_used)
            model.Add(c_dur == 0).OnlyEnforceIf(court_used.Not())
            court_durations.append(c_dur)

        # 5. Multi-Objective Function:
        # Primary: Minimize tournament makespan
        # Secondary: Minimize total court minutes booked across all courts
        # Tertiary: Avoid back-to-back matches for the same player where a free
        #           (cost-neutral) alternative exists
        # Quaternary: Start every used court as close to time zero as possible — or to its own
        #             `court_available_from` floor, for a court that isn't free until later —
        #             so any slack a court can't avoid collects at the END of its booking window
        #             rather than sitting empty right after it opens. A court idle right when it
        #             became available reads as broken, one that frees up early after its last
        #             match does not. Weighted at 10 (not 1) because empirically, with a weak
        #             weight CP-SAT would settle for small, unforced gaps (e.g. a court starting
        #             2-10 minutes late with no scheduling reason) rather than reliably finding
        #             the equally-good aligned solution; verified against a real multi-court/
        #             12-player tournament across 10 random seeds, weight 10 closed every gap to
        #             zero without ever increasing makespan or total court minutes.
        # Quinary: Pack lower court index numbers first
        makespan = model.NewIntVar(0, horizon, "makespan")
        model.AddMaxEquality(makespan, [match_ends[m.id] for m in active_matches])

        total_court_minutes = model.NewIntVar(0, horizon * num_courts, "total_court_minutes")
        model.Add(total_court_minutes == sum(court_durations))

        model.Minimize(
            (makespan * 100) +
            (total_court_minutes * 10) +
            (sum(consecutive_play_penalties) * 1) +
            (sum(court_start_vars[c] for c in range(1, num_courts + 1)) * 10) +
            sum(court_packing_penalties)
        )

        # 6. Solve
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = (
            max_time_seconds if max_time_seconds is not None else 10.0
        )
        status = solver.Solve(model)

        # 7. Structure Output with Booking Plan
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            schedule = []
            for m in active_matches:
                for c in range(1, num_courts + 1):
                    if solver.Value(match_presences[(m.id, c)]):
                        schedule.append({
                            "match_id": m.id,
                            "stage": m.stage.value,
                            "round_num": m.round_num,
                            "court_id": f"Court_{c}",
                            "start_minute": solver.Value(match_starts[m.id]),
                            "end_minute": solver.Value(match_ends[m.id])
                        })

            schedule.sort(key=lambda x: (x["start_minute"], x["court_id"]))

            # Calculate individual court booking windows & hourly cost
            court_bookings = {}
            total_billable_hours = 0.0

            for c in range(1, num_courts + 1):
                if solver.Value(court_used_vars[c]):
                    first_match_start = solver.Value(court_start_vars[c])
                    last_match_end = solver.Value(court_end_vars[c])
                    # The real first-start/last-end rarely land on a grid line — round the
                    # booking window out to the slots an organiser would actually reserve
                    # (never in, which would either start the booking after play began or
                    # end it before the last match finished).
                    start_min = math.floor(first_match_start / time_grid_minutes) * time_grid_minutes
                    end_min = math.ceil(last_match_end / time_grid_minutes) * time_grid_minutes
                    dur_min = end_min - start_min
                    billed_hours = dur_min / 60.0
                    total_billable_hours += billed_hours

                    court_bookings[f"Court_{c}"] = {
                        "booked_from_minute": start_min,
                        "booked_until_minute": end_min,
                        "duration_minutes": dur_min,
                        "billed_hours": billed_hours,
                        "court_cost": billed_hours * court_hourly_cost
                    }

            total_cost = total_billable_hours * court_hourly_cost

            return {
                "status": solver.StatusName(status),
                "makespan_minutes": solver.Value(makespan),
                "total_court_minutes": solver.Value(total_court_minutes),
                "total_billable_hours": total_billable_hours,
                "total_cost": total_cost,
                "court_bookings": court_bookings,
                "schedule": schedule
            }

        return {
            "status": solver.StatusName(status),
            "makespan_minutes": 0,
            "total_cost": 0.0,
            "court_bookings": {},
            "schedule": []
        }
