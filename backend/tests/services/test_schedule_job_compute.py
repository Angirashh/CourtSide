"""Unit tests for the DB-free, FastAPI-free `compute_schedule` (WI-1 of
docs/deployment_aws.md). No database session anywhere in this file -- that's the point: these
tests exercise exactly the function a future Lambda would call, with plain data in and out.
"""

from datetime import datetime

import pytest

from app.services.schedule_job.compute import compute_schedule
from app.services.schedule_job.errors import ScheduleComputationError
from app.services.schedule_job.inputs import CourtInput, EntryInput, ScheduleJobInput, TeamInput

START = datetime(2026, 1, 10, 9, 0)


def _courts(n: int = 2):
    return [CourtInput(id=f"CRT_{i}", hourly_rate=40.0) for i in range(1, n + 1)]


def _entries(n: int, team=None):
    return [EntryInput(id=f"P{i}", name=f"Player {i}", seed=i, team=team) for i in range(1, n + 1)]


def _individual_input(**overrides) -> ScheduleJobInput:
    base = dict(
        tournament_id="TOURN_test",
        tournament_type="INDIVIDUAL",
        format="GROUP_KNOCKOUT",
        start_time=START,
        match_duration_minutes=20,
        rest_time_minutes=10,
        courts=_courts(),
        entries=_entries(8),
        num_groups=2,
    )
    base.update(overrides)
    return ScheduleJobInput(**base)


def _team_input(**overrides) -> ScheduleJobInput:
    base = dict(
        tournament_id="TOURN_team",
        tournament_type="TEAM",
        format="GROUP_KNOCKOUT",
        start_time=START,
        match_duration_minutes=20,
        rest_time_minutes=10,
        courts=_courts(),
        teams=[TeamInput(id=f"TM{i}", name=f"Team {i}", seed=i) for i in range(1, 5)],
        num_groups=2,
        match_order=["SINGLES", "SINGLES", "DOUBLES"],
    )
    base.update(overrides)
    return ScheduleJobInput(**base)


# ---------------------------------------------------------------------------
# INDIVIDUAL formats
# ---------------------------------------------------------------------------
def test_group_knockout_produces_prefixed_matches_and_feasible_schedule():
    result = compute_schedule(_individual_input())
    assert result.status in ("OPTIMAL", "FEASIBLE")
    assert result.matches
    assert all(m.id.startswith("TOURN_test_") for m in result.matches)
    assert result.ties == []
    assert result.scheduled_matches_count > 0


def test_group_knockout_rejects_too_many_groups():
    with pytest.raises(ScheduleComputationError):
        compute_schedule(_individual_input(num_groups=5))  # 5*2=10 > 8 players


def test_swiss_knockout_rejects_too_many_rounds():
    with pytest.raises(ScheduleComputationError):
        compute_schedule(_individual_input(format="SWISS_KNOCKOUT", num_swiss_rounds=20))


def test_knockout_two_players_fully_resolved():
    result = compute_schedule(_individual_input(format="KNOCKOUT", entries=_entries(2), num_groups=None))
    assert len(result.matches) == 1
    m = result.matches[0]
    assert m.side1_entry1_id == "P1"
    assert m.side2_entry1_id == "P2"
    assert m.side1_source is None and m.side2_source is None
    assert m.status == "SCHEDULED"
    assert m.scheduled_start is not None
    assert m.court_ref is not None


def test_round_robin_quota_schedule():
    result = compute_schedule(_individual_input(format="ROUND_ROBIN", entries=_entries(6), matches_per_player=3))
    assert result.status in ("OPTIMAL", "FEASIBLE")
    assert len(result.matches) == 9  # 6 players x 3 matches each / 2 per match


def test_round_robin_rejects_infeasible_quota():
    with pytest.raises(ScheduleComputationError):
        # 5 players x 3 matches each = 15, odd -- impossible (every match counts for 2 players)
        compute_schedule(_individual_input(format="ROUND_ROBIN", entries=_entries(5), matches_per_player=3))


def test_team_friendly_requires_team_assignment():
    with pytest.raises(ScheduleComputationError):
        compute_schedule(_individual_input(format="TEAM_FRIENDLY", entries=_entries(6), matches_per_player=2))


def test_team_friendly_cross_team_schedule():
    team_a = _entries(3, team="A")
    team_b = [EntryInput(id=f"P{i}", name=f"Player {i}", seed=i, team="B") for i in range(4, 7)]
    result = compute_schedule(
        _individual_input(format="TEAM_FRIENDLY", entries=team_a + team_b, matches_per_player=2)
    )
    assert result.status in ("OPTIMAL", "FEASIBLE")
    assert len(result.matches) == 6  # 3 players x 2 matches each, cross-team only
    assert result.ties == []


def test_unsupported_format_rejected():
    with pytest.raises(ScheduleComputationError):
        compute_schedule(_individual_input(format="NOT_A_REAL_FORMAT"))


# ---------------------------------------------------------------------------
# TEAM tournaments (TournamentType.TEAM -- ties between TournamentTeam rows)
# ---------------------------------------------------------------------------
def test_team_group_knockout_produces_ties_and_games():
    result = compute_schedule(_team_input())
    assert result.status in ("OPTIMAL", "FEASIBLE")
    assert result.matches == []
    assert result.ties
    for tie in result.ties:
        if not tie.is_completed:
            assert len(tie.games) == 3
            assert all(g.stage == "FRIENDLY" for g in tie.games)
            assert all(g.tie_id == tie.id for g in tie.games)
            assert all(g.match_type in ("SINGLES", "DOUBLES") for g in tie.games)


def test_team_tournament_rejects_fewer_than_two_teams():
    with pytest.raises(ScheduleComputationError):
        compute_schedule(_team_input(teams=[TeamInput(id="TM1", name="Solo", seed=1)]))


def test_team_tournament_rejects_duplicate_seeds():
    with pytest.raises(ScheduleComputationError):
        compute_schedule(_team_input(teams=[
            TeamInput(id="TM1", name="A", seed=1),
            TeamInput(id="TM2", name="B", seed=1),
        ]))


def test_team_tournament_empty_match_order_yields_no_active_matches():
    # Validating that `match_order` is configured at all reads `tournament.team_config`, a DB
    # field, so it stays in the route (_build_team_schedule_input), not in compute_schedule --
    # compute_schedule just sees no games to schedule and reports it via `status`, the same
    # convention CourtScheduler.schedule_matches itself already uses for "nothing to do".
    result = compute_schedule(_team_input(match_order=[]))
    assert result.status == "NO_ACTIVE_MATCHES"
    assert result.ties == []
    assert result.matches == []
