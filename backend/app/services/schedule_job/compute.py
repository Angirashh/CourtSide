"""Pure, DB-free and FastAPI-free schedule computation.

`compute_schedule` runs the same fixture-building + CP-SAT court-scheduling logic that used to
live directly in `routes_tournaments.py`'s `generate_tournament_schedule`/`_generate_team_schedule`.
Nothing here touches a database session or raises `HTTPException` — callers (the API route today,
a Lambda handler later per docs/deployment_aws.md WI-3) build a `ScheduleJobInput` from whatever
their own environment has, and persist a `ScheduleJobResult` however their own environment needs
to. Validation errors raise `ScheduleComputationError`; the API route translates that back to an
`HTTPException`. A solver outcome that isn't OPTIMAL/FEASIBLE is NOT an exception — it comes back
as a `ScheduleJobResult` with that status and empty `matches`/`ties`, the same convention
`CourtScheduler.schedule_matches` itself already uses.
"""

import math
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from app.services.fixture_engine.datatypes import (
    Player as EnginePlayer,
    Match as EngineMatch,
    MatchStage as EngineMatchStage,
)
from app.services.fixture_engine.fixture_engine import FixtureEngine
from app.services.fixture_engine.generators.team_friendly import TeamFriendlyGenerator, InfeasibleQuotaError
from app.services.fixture_engine.generators.flexible_round_robin import FlexibleRoundRobinGenerator
from app.services.scheduling_engine.cp_sat_solver import CourtScheduler
from app.services.schedule_job.errors import ScheduleComputationError
from app.services.schedule_job.inputs import EntryInput, ScheduleJobInput, TeamInput
from app.services.schedule_job.outputs import CourtBookingResult, MatchResult, ScheduleJobResult, TeamTieResult

# Real courts are booked in fixed slots, not at an arbitrary minute — every generated match
# start, and every court booking window, is aligned to this grid (see CourtScheduler).
TIME_GRID_MINUTES = 30


def _round_datetime_up_to_grid(dt: datetime, grid_minutes: int = TIME_GRID_MINUTES) -> datetime:
    dt = dt.replace(second=0, microsecond=0)
    remainder = dt.minute % grid_minutes
    return dt if remainder == 0 else dt + timedelta(minutes=grid_minutes - remainder)


def _round_datetime_down_to_grid(dt: datetime, grid_minutes: int = TIME_GRID_MINUTES) -> datetime:
    dt = dt.replace(second=0, microsecond=0)
    remainder = dt.minute % grid_minutes
    return dt if remainder == 0 else dt - timedelta(minutes=remainder)


# =====================================================================
# Template-fixture builders (moved from routes_tournaments.py, logic unchanged)
# =====================================================================
def _build_group_template_matches(
    engine_players: List[EnginePlayer],
    num_groups: int,
    engine: FixtureEngine,
) -> List[EngineMatch]:
    """Generates all group matches followed by a full dynamic knockout bracket with TBDs."""
    template_matches: List[EngineMatch] = []

    group_fixtures = engine.setup_group_stage(engine_players, num_groups=num_groups)
    for pool_matches in group_fixtures.values():
        template_matches.extend(pool_matches)

    num_advancing = num_groups * 2
    current_field = [
        EnginePlayer(id=f"TBD_Seed_{i}", name=f"TBD Seed {i}", seed=i)
        for i in range(1, num_advancing + 1)
    ]
    template_matches.extend(_build_knockout_template_matches(current_field, engine))

    return template_matches


def default_swiss_rounds(num_players: int) -> int:
    padded = num_players + (num_players % 2)
    return max(1, math.ceil(math.log2(padded)))


def _build_swiss_template_matches(
    engine_players: List[EnginePlayer],
    engine: FixtureEngine,
    num_swiss_rounds: Optional[int] = None,
    num_qualifiers: int = 4,
) -> List[EngineMatch]:
    """Generates Swiss rounds with real R1 and TBD subsequent rounds + Top 4 Knockouts."""
    template_matches: List[EngineMatch] = []
    num_players = len(engine_players)
    num_swiss_rounds = num_swiss_rounds or default_swiss_rounds(num_players)
    playable_per_round = num_players // 2
    has_bye = num_players % 2 == 1

    r1_matches = engine.generate_swiss_round(engine_players, round_num=1)
    template_matches.extend(r1_matches)

    for r in range(2, num_swiss_rounds + 1):
        for m_idx in range(1, playable_per_round + 1):
            template_matches.append(EngineMatch(
                id=f"SWISS_R{r}_M{m_idx}",
                round_num=r,
                stage=EngineMatchStage.SWISS,
                player1_id=f"TBD_R{r}_{m_idx}A",
                player2_id=f"TBD_R{r}_{m_idx}B"
            ))
        if has_bye:
            template_matches.append(EngineMatch(
                id=f"SWISS_R{r}_BYE",
                round_num=r,
                stage=EngineMatchStage.SWISS,
                player1_id=f"TBD_R{r}_BYE",
                player2_id=None
            ))

    qualified = [
        EnginePlayer(id=f"TBD_Seed{i}", name=f"TBD Seed {i}", seed=i)
        for i in range(1, min(num_qualifiers, num_players) + 1)
    ]
    template_matches.extend(_build_knockout_template_matches(qualified, engine))

    return template_matches


def _build_knockout_template_matches(
    entrants: List[EnginePlayer], engine: FixtureEngine,
) -> List[EngineMatch]:
    """Builds every knockout round using the shared bracket generator for the seeded round 1,
    then pairs each later round's winners by bracket-tree adjacency (the winner of match i
    meets the winner of match i+1) instead of re-seeding from scratch. Re-running the seed-order
    formula on the winners' list position scrambles later rounds relative to the round-1 seeding
    — e.g. an 8-player bracket's semifinal would pair seed 1 vs seed 3 instead of seed 1 vs
    seed 4, since position in the winners list isn't the same thing as bracket-tree adjacency."""
    template: List[EngineMatch] = []
    current = entrants
    round_num = 1
    while len(current) > 1:
        if round_num == 1:
            generated = engine.generate_knockout_stage(current)
        else:
            generated = [
                EngineMatch(id="", round_num=round_num, stage=EngineMatchStage.KNOCKOUT,
                           player1_id=current[i].id, player2_id=current[i + 1].id)
                for i in range(0, len(current), 2)
            ]
        next_round = []
        for match_index, match in enumerate(generated, start=1):
            match.round_num = round_num
            match.id = f"KO_R{round_num}_M{match_index}"
            if match.is_bye:
                next_round.append(EnginePlayer(
                    id=match.player1_id, name=match.player1_id, seed=len(next_round) + 1,
                ))
                continue
            template.append(match)
            winner_slot = f"TBD_R{round_num}_M{match_index}_Win"
            next_round.append(EnginePlayer(id=winner_slot, name=winner_slot, seed=len(next_round) + 1))
        current = next_round
        round_num += 1
    return template


def _build_team_template_matches(
    format: str,
    teams: List[TeamInput],
    num_groups: int,
    num_swiss_rounds: Optional[int],
) -> List[EngineMatch]:
    if len(teams) < 2:
        raise ScheduleComputationError("At least 2 teams are required to schedule a team tournament.")
    if any(team.seed is None for team in teams):
        raise ScheduleComputationError("Assign a seed to every team before generating fixtures.")
    if len({team.seed for team in teams}) != len(teams):
        raise ScheduleComputationError("Team seeds must be unique.")
    engine_teams = [EnginePlayer(id=team.id, name=team.name, seed=team.seed or 999) for team in teams]
    engine = FixtureEngine()

    if format == "GROUP_KNOCKOUT":
        if num_groups < 1 or num_groups * 2 > len(teams):
            raise ScheduleComputationError("Each group needs at least 2 teams.")
        return _build_group_template_matches(engine_teams, num_groups, engine)
    if format == "SWISS_KNOCKOUT":
        rounds = num_swiss_rounds or default_swiss_rounds(len(teams))
        if rounds > len(teams) - 1:
            raise ScheduleComputationError("Teams can play at most team_count - 1 Swiss rounds.")
        return _build_swiss_template_matches(
            engine_teams, engine, num_swiss_rounds=rounds, num_qualifiers=min(4, len(teams)),
        )
    if format == "KNOCKOUT":
        return _build_knockout_template_matches(engine_teams, engine)
    raise ScheduleComputationError("Unsupported team tournament format.")


def _build_team_friendly_template_matches(
    entries: List[EntryInput],
    matches_per_player: Optional[int],
) -> List[EngineMatch]:
    """
    Validates the roster is ready for the TEAM_FRIENDLY format and generates the cross-team
    singles schedule. Teams don't need to be the same size: `matches_per_player` sets the exact
    match count for every player on the SMALLER team, and the larger team's players split that
    same total among themselves as evenly as possible (differing by at most one match each) —
    since every match has exactly one player from each side, this is the only way to keep both
    teams' totals equal, which is required for a valid assignment to exist.
    """
    if not matches_per_player or matches_per_player < 1:
        raise ScheduleComputationError("Set how many matches each player should play.")

    missing_team = [p.name for p in entries if p.team not in ("A", "B")]
    if missing_team:
        raise ScheduleComputationError(
            f"Assign a team (A or B) to every player first. Missing: {', '.join(missing_team)}"
        )

    team_a_db = [p for p in entries if p.team == "A"]
    team_b_db = [p for p in entries if p.team == "B"]
    if len(team_a_db) < 2 or len(team_b_db) < 2:
        raise ScheduleComputationError(
            "Each team needs at least 2 players for a cross-team friendly schedule."
        )

    smaller_db, larger_db = (
        (team_a_db, team_b_db) if len(team_a_db) <= len(team_b_db) else (team_b_db, team_a_db)
    )
    n_small, n_large = len(smaller_db), len(larger_db)
    if matches_per_player > n_large:
        raise ScheduleComputationError(
            f"{matches_per_player} matches per player isn't possible with {n_large} "
            "players on the other team — opponents can't repeat."
        )

    team_a = [EnginePlayer(id=p.id, name=p.name, seed=p.seed or 1) for p in team_a_db]
    team_b = [EnginePlayer(id=p.id, name=p.name, seed=p.seed or 1) for p in team_b_db]

    quotas = {p.id: matches_per_player for p in smaller_db}
    total_matches = matches_per_player * n_small
    base, remainder = divmod(total_matches, n_large)
    for idx, p in enumerate(larger_db):
        quotas[p.id] = base + (1 if idx < remainder else 0)

    try:
        return TeamFriendlyGenerator.generate_crossover_matches(team_a, team_b, quotas)
    except InfeasibleQuotaError as e:
        raise ScheduleComputationError(e.detail)


def _build_round_robin_template_matches(
    entries: List[EntryInput],
    matches_per_player: Optional[int],
) -> List[EngineMatch]:
    """
    Validates the roster is ready for the ROUND_ROBIN format and generates a quota-based
    pairing: every player gets exactly `matches_per_player` matches against distinct random
    opponents drawn from the whole roster (not necessarily everyone-plays-everyone).
    """
    if not matches_per_player or matches_per_player < 1:
        raise ScheduleComputationError("Set how many matches each player should play.")

    if matches_per_player > len(entries) - 1:
        raise ScheduleComputationError(
            f"{matches_per_player} matches per player isn't possible with "
            f"{len(entries)} players — opponents can't repeat."
        )

    engine_players = [EnginePlayer(id=p.id, name=p.name, seed=p.seed or 1) for p in entries]

    try:
        return FlexibleRoundRobinGenerator.generate_quota_matches(engine_players, matches_per_player)
    except InfeasibleQuotaError:
        raise ScheduleComputationError(
            f"{len(entries)} players × {matches_per_player} matches each isn't a "
            "valid schedule — that total must be an even number, since every match counts "
            "toward two players at once. Try an adjacent match count."
        )


def _empty_result(status: str) -> ScheduleJobResult:
    return ScheduleJobResult(
        status=status,
        makespan_minutes=0,
        total_billable_hours=0.0,
        total_estimated_cost=0.0,
        flat_booking_cost=0.0,
        savings=0.0,
        court_bookings={},
        matches=[],
        ties=[],
        scheduled_matches_count=0,
    )


# =====================================================================
# Top-level entry point
# =====================================================================
def compute_schedule(inp: ScheduleJobInput) -> ScheduleJobResult:
    if inp.tournament_type == "TEAM":
        return _compute_team_schedule(inp)
    return _compute_individual_schedule(inp)


def _compute_individual_schedule(inp: ScheduleJobInput) -> ScheduleJobResult:
    engine_players = [
        EnginePlayer(id=e.id, name=e.name, seed=e.seed or (idx + 1))
        for idx, e in enumerate(inp.entries)
    ]
    engine = FixtureEngine()

    if inp.format == "GROUP_KNOCKOUT":
        num_groups = inp.num_groups or 2
        if num_groups < 1 or num_groups * 2 > len(engine_players):
            raise ScheduleComputationError("Each group needs at least 2 players.")
        template_matches = _build_group_template_matches(engine_players, num_groups, engine)
    elif inp.format == "SWISS_KNOCKOUT":
        max_rounds = len(engine_players) - 1
        if inp.num_swiss_rounds and inp.num_swiss_rounds > max_rounds:
            raise ScheduleComputationError(
                f"{len(engine_players)} players can play at most {max_rounds} Swiss rounds "
                "without repeating an opponent."
            )
        template_matches = _build_swiss_template_matches(
            engine_players, engine, num_swiss_rounds=inp.num_swiss_rounds,
        )
    elif inp.format == "KNOCKOUT":
        template_matches = _build_knockout_template_matches(engine_players, engine)
    elif inp.format == "TEAM_FRIENDLY":
        # No seed is threaded through from the caller — leaving it unset lets the generator's
        # RNG draw fresh randomness each call, so "Regenerate schedule" naturally produces a
        # different valid draw every time without needing a new input field for this format.
        template_matches = _build_team_friendly_template_matches(inp.entries, inp.matches_per_player)
    elif inp.format == "ROUND_ROBIN":
        template_matches = _build_round_robin_template_matches(inp.entries, inp.matches_per_player)
    else:
        raise ScheduleComputationError("Unsupported tournament format")

    # Anchor to a grid boundary: each court's booking window is floored/ceiled to the grid
    # relative to this start time, so if the start time itself is off-grid (e.g. an organiser
    # picks 9:07), the very first court window would too. Rounding down never costs real time,
    # since nothing was scheduled before the first match anyway.
    start_time = _round_datetime_down_to_grid(inp.start_time)
    avg_court_rate = sum(c.hourly_rate for c in inp.courts) / len(inp.courts) if inp.courts else 40.0
    court_available_from = {
        idx + 1: c.available_from_minutes for idx, c in enumerate(inp.courts) if c.available_from_minutes
    }
    solver_result = CourtScheduler.schedule_matches(
        matches=template_matches,
        num_courts=len(inp.courts),
        match_duration=inp.match_duration_minutes,
        rest_time=inp.rest_time_minutes,
        court_hourly_cost=avg_court_rate,
        time_grid_minutes=TIME_GRID_MINUTES,
        court_available_from=court_available_from,
        max_time_seconds=inp.max_time_seconds,
    )

    if solver_result["status"] not in ("OPTIMAL", "FEASIBLE"):
        return _empty_result(solver_result["status"])

    schedule_lookup = {item["match_id"]: item for item in solver_result["schedule"]}
    court_index_map = {f"Court_{idx + 1}": c.id for idx, c in enumerate(inp.courts)}
    match_results: List[MatchResult] = []
    persisted_matches_count = 0

    for m in template_matches:
        sched_item = schedule_lookup.get(m.id)

        match_id = f"{inp.tournament_id}_{m.id}" if not m.id.startswith(inp.tournament_id) else m.id
        side1_resolved = m.player1_id if not str(m.player1_id).startswith("TBD") else None
        side2_resolved = m.player2_id if m.player2_id and not str(m.player2_id).startswith("TBD") else None

        if m.is_completed:
            live_status = "COMPLETED"
        elif sched_item:
            live_status = "SCHEDULED"
        else:
            live_status = "PENDING"

        court_ref = None
        scheduled_start = None
        scheduled_end = None
        if sched_item:
            court_ref = court_index_map.get(sched_item["court_id"])
            scheduled_start = (start_time + timedelta(minutes=sched_item["start_minute"])).replace(tzinfo=timezone.utc)
            scheduled_end = (start_time + timedelta(minutes=sched_item["end_minute"])).replace(tzinfo=timezone.utc)
            persisted_matches_count += 1

        match_results.append(MatchResult(
            id=match_id,
            match_type="SINGLES",
            stage=m.stage.value,
            round_num=m.round_num,
            group_id=m.group_id,
            side1_entry1_id=side1_resolved,
            side2_entry1_id=side2_resolved,
            side1_source=m.player1_id if side1_resolved is None else None,
            side2_source=m.player2_id if (m.player2_id and side2_resolved is None) else None,
            status=live_status,
            # Gated on is_completed too, not just is_bye: a future-round TBD bye slot (e.g.
            # Swiss round 2's "TBD_R2_BYE", built before the actual bye recipient is known)
            # also has player2_id=None (hence is_bye=True) but isn't resolved yet -- only an
            # already-decided bye (round 1's, auto-resolved at generation time) gets a result
            # here.
            result_type="BYE" if (m.is_bye and m.is_completed) else None,
            # A bye's "winner" is always side 1 -- is_bye means there was never a side 2 at
            # all, not an unresolved opponent, so side 1 advances automatically by definition.
            winner_side=1 if (m.is_bye and m.is_completed) else None,
            court_ref=court_ref,
            scheduled_start=scheduled_start,
            scheduled_end=scheduled_end,
        ))

    court_bookings = _build_court_bookings(solver_result, court_index_map, start_time)
    flat_booking_cost, savings = _flat_cost_and_savings(
        solver_result["makespan_minutes"], solver_result["total_cost"], len(inp.courts), avg_court_rate,
    )

    return ScheduleJobResult(
        status=solver_result["status"],
        makespan_minutes=solver_result["makespan_minutes"],
        total_billable_hours=solver_result["total_billable_hours"],
        total_estimated_cost=solver_result["total_cost"],
        flat_booking_cost=flat_booking_cost,
        savings=savings,
        court_bookings=court_bookings,
        matches=match_results,
        ties=[],
        scheduled_matches_count=persisted_matches_count,
    )


def _compute_team_schedule(inp: ScheduleJobInput) -> ScheduleJobResult:
    fixtures = _build_team_template_matches(
        inp.format, inp.teams, inp.num_groups or 2, inp.num_swiss_rounds,
    )
    if not fixtures:
        raise ScheduleComputationError("No team fixtures could be generated.")

    start_time = _round_datetime_down_to_grid(inp.start_time)
    avg_court_rate = sum(c.hourly_rate for c in inp.courts) / len(inp.courts)
    court_available_from = {
        idx + 1: c.available_from_minutes for idx, c in enumerate(inp.courts) if c.available_from_minutes
    }

    tie_fixture_data = {}
    schedule_games: List[EngineMatch] = []
    precedence = []
    parallel_match_pairs = []
    play_all = inp.completion_mode == "PLAY_ALL"
    for fixture in fixtures:
        tie_id = f"{inp.tournament_id}_{fixture.id}"
        team1_id = fixture.player1_id
        team2_id = fixture.player2_id
        tie_fixture_data[fixture.id] = {
            "id": tie_id,
            "stage": fixture.stage.value,
            "round_num": fixture.round_num,
            "group_id": fixture.group_id,
            "team1_id": team1_id,
            "team2_id": team2_id,
            "winner_team_id": team1_id if fixture.is_bye else None,
            "is_completed": fixture.is_bye,
        }
        if fixture.is_bye:
            continue
        previous_game_id = None
        tie_game_ids = []
        for order_num, match_type in enumerate(inp.match_order, start=1):
            game_id = f"{tie_id}_G{order_num}"
            schedule_games.append(EngineMatch(
                id=game_id, round_num=fixture.round_num,
                stage=EngineMatchStage(fixture.stage.value),
                group_id=fixture.group_id, player1_id=team1_id, player2_id=team2_id,
            ))
            if play_all:
                parallel_match_pairs.extend((previous_id, game_id) for previous_id in tie_game_ids)
            elif previous_game_id:
                precedence.append((previous_game_id, game_id))
            previous_game_id = game_id
            tie_game_ids.append(game_id)

    solver_result = CourtScheduler.schedule_matches(
        matches=schedule_games,
        num_courts=len(inp.courts),
        match_duration=inp.match_duration_minutes,
        rest_time=inp.rest_time_minutes,
        court_hourly_cost=avg_court_rate,
        time_grid_minutes=TIME_GRID_MINUTES,
        court_available_from=court_available_from,
        match_precedence=precedence,
        allow_overlap_pairs=parallel_match_pairs,
        max_time_seconds=inp.max_time_seconds,
    )
    if solver_result["status"] not in ("OPTIMAL", "FEASIBLE"):
        return _empty_result(solver_result["status"])

    schedule_lookup = {item["match_id"]: item for item in solver_result["schedule"]}
    court_index_map = {f"Court_{idx + 1}": c.id for idx, c in enumerate(inp.courts)}

    tie_results: List[TeamTieResult] = []
    for fixture in fixtures:
        tie_data = tie_fixture_data[fixture.id]
        games: List[MatchResult] = []
        if not fixture.is_bye:
            tie_id = tie_data["id"]
            for order_num, match_type in enumerate(inp.match_order, start=1):
                game_id = f"{tie_id}_G{order_num}"
                scheduled = schedule_lookup.get(game_id)
                games.append(MatchResult(
                    id=game_id,
                    match_type=match_type,
                    # Hardcoded, not fixture.stage.value: a tie's own bracket/group position
                    # lives on the TeamTie row; its games carry no bracket progression of
                    # their own, matching the pre-extraction route's literal
                    # `models.LiveMatchStage.FRIENDLY`.
                    stage="FRIENDLY",
                    round_num=fixture.round_num,
                    group_id=fixture.group_id,
                    status="SCHEDULED" if scheduled else "PENDING",
                    court_ref=court_index_map.get(scheduled["court_id"]) if scheduled else None,
                    scheduled_start=(
                        (start_time + timedelta(minutes=scheduled["start_minute"])).replace(tzinfo=timezone.utc)
                        if scheduled else None
                    ),
                    scheduled_end=(
                        (start_time + timedelta(minutes=scheduled["end_minute"])).replace(tzinfo=timezone.utc)
                        if scheduled else None
                    ),
                    tie_id=tie_id,
                    order_in_tie=order_num,
                ))
        tie_results.append(TeamTieResult(**tie_data, games=games))

    court_bookings = _build_court_bookings(solver_result, court_index_map, start_time)
    flat_booking_cost, savings = _flat_cost_and_savings(
        solver_result["makespan_minutes"], solver_result["total_cost"], len(inp.courts), avg_court_rate,
    )

    return ScheduleJobResult(
        status=solver_result["status"],
        makespan_minutes=solver_result["makespan_minutes"],
        total_billable_hours=solver_result["total_billable_hours"],
        total_estimated_cost=solver_result["total_cost"],
        flat_booking_cost=flat_booking_cost,
        savings=savings,
        court_bookings=court_bookings,
        matches=[],
        ties=tie_results,
        scheduled_matches_count=len(solver_result["schedule"]),
    )


def _build_court_bookings(solver_result: dict, court_index_map: dict, start_time: datetime) -> dict:
    """Keyed by DB court id (not the solver's `Court_N` label) — a court can be renamed at
    any time, and this key must keep resolving on the frontend regardless."""
    return {
        court_index_map.get(key, key): CourtBookingResult(
            booked_from=start_time + timedelta(minutes=b["booked_from_minute"]),
            booked_until=start_time + timedelta(minutes=b["booked_until_minute"]),
            duration_minutes=b["duration_minutes"],
            billed_hours=b["billed_hours"],
            court_cost=b["court_cost"],
        )
        for key, b in solver_result["court_bookings"].items()
    }


def _flat_cost_and_savings(makespan_minutes: int, total_cost: float, num_courts: int, avg_court_rate: float):
    """Cost comparison: the CP-SAT plan de-ramps courts as rounds finish, vs. the naive
    baseline of renting every court for the full tournament makespan."""
    flat_hours_per_court = math.ceil(makespan_minutes / TIME_GRID_MINUTES) * (TIME_GRID_MINUTES / 60)
    flat_booking_cost = flat_hours_per_court * num_courts * avg_court_rate
    savings = max(flat_booking_cost - total_cost, 0.0)
    return flat_booking_cost, savings
