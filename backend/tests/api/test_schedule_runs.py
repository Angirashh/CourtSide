"""docs/deployment_aws.md WI-2: asynchronous schedule generation. Most existing format tests
already exercise the happy path end-to-end through the new 202 + poll flow (see their
_generate/_generate_schedule helpers) -- this file covers the WI-2 machinery itself: the
run lifecycle, supersession, the internal HMAC callback, and the stuck-run timeout.
"""
import hashlib
import hmac
from datetime import datetime, timedelta

from app.core.config import settings
from app.core.security import create_access_token
from app.db import models
from app.services.schedule_job.apply import handle_schedule_result
from app.services.schedule_job.outputs import ScheduleJobResult

API = "/api/v1"


def _organiser_token(db_session):
    organiser = models.Account(
        name="Org", email=f"org-{id(db_session)}@example.com", role=models.UserRole.ORGANISER,
        pin_hash="x", is_approved=True,
    )
    db_session.add(organiser)
    db_session.commit()
    return create_access_token({"sub": organiser.id, "role": organiser.role.value})


def _create_tournament(db_session, status=models.TournamentStatus.DRAFT):
    tournament = models.Tournament(name="Test Event", format=models.TournamentFormat.GROUP_KNOCKOUT, status=status)
    db_session.add(tournament)
    db_session.flush()
    db_session.add(models.Court(tournament_id=tournament.id, name="Court 1", hourly_rate=0))
    db_session.commit()
    db_session.refresh(tournament)
    return tournament


def _add_player(client, headers, tournament_id, name, seed):
    resp = client.post(
        f"{API}/tournaments/{tournament_id}/players",
        json={"name": name, "phone": f"9{seed:09d}"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _minimal_params(tournament_id):
    """A ScheduleJobInput, JSON-shaped, for a tournament with no players/courts -- enough to
    exercise ScheduleRun lifecycle plumbing without needing a real solve."""
    return {
        "tournament_id": tournament_id,
        "tournament_type": "INDIVIDUAL",
        "format": "GROUP_KNOCKOUT",
        "start_time": "2026-01-01T09:00:00",
        "match_duration_minutes": 20,
        "rest_time_minutes": 5,
        "courts": [],
        "entries": [],
        "teams": [],
        "match_order": [],
        "completion_mode": "MAJORITY",
    }


def _empty_result_json(status="OPTIMAL"):
    return ScheduleJobResult(
        status=status, makespan_minutes=0, total_billable_hours=0, total_estimated_cost=0,
        flat_booking_cost=0, savings=0, court_bookings={}, matches=[], ties=[],
        scheduled_matches_count=0,
    ).model_dump_json()


def test_generate_schedule_returns_202_with_run_id(client, db_session):
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    tournament = _create_tournament(db_session)
    _add_player(client, headers, tournament.id, "P1", 1)
    _add_player(client, headers, tournament.id, "P2", 2)

    resp = client.post(
        f"{API}/tournaments/{tournament.id}/generate-schedule",
        json={"start_time": "2026-01-01T09:00:00", "num_groups": 1},
        headers=headers,
    )
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["run_id"].startswith("SR_")
    assert body["status"] == "QUEUED"


def test_superseded_run_is_never_applied(client, db_session):
    """A run still QUEUED/RUNNING when a new generate-schedule request comes in for the same
    tournament is marked SUPERSEDED immediately. Even if its computation finishes afterwards,
    handle_schedule_result must no-op rather than apply a stale result."""
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    tournament = _create_tournament(db_session)

    stale_run = models.ScheduleRun(
        tournament_id=tournament.id, status="QUEUED", params=_minimal_params(tournament.id),
    )
    db_session.add(stale_run)
    db_session.commit()

    _add_player(client, headers, tournament.id, "P1", 1)
    _add_player(client, headers, tournament.id, "P2", 2)
    resp = client.post(
        f"{API}/tournaments/{tournament.id}/generate-schedule",
        json={"start_time": "2026-01-01T09:00:00", "num_groups": 1},
        headers=headers,
    )
    assert resp.status_code == 202, resp.text

    db_session.refresh(stale_run)
    assert stale_run.status == "SUPERSEDED"

    # The stale run's computation "finishes late" -- must be a no-op.
    handle_schedule_result(db_session, stale_run, ScheduleJobResult.model_validate_json(_empty_result_json()))
    db_session.commit()
    db_session.refresh(stale_run)
    assert stale_run.status == "SUPERSEDED"
    assert stale_run.result is None


def test_handle_schedule_result_fails_run_if_tournament_already_started(db_session):
    tournament = _create_tournament(db_session)
    run = models.ScheduleRun(
        tournament_id=tournament.id, status="QUEUED", params=_minimal_params(tournament.id),
    )
    db_session.add(run)
    db_session.commit()

    tournament.status = models.TournamentStatus.IN_PROGRESS
    db_session.commit()

    handle_schedule_result(db_session, run, ScheduleJobResult.model_validate_json(_empty_result_json()))
    db_session.commit()
    db_session.refresh(run)
    assert run.status == "FAILED"
    assert "no longer in a state" in run.error.lower()


def test_handle_schedule_result_fails_run_when_solver_infeasible(db_session):
    tournament = _create_tournament(db_session)
    run = models.ScheduleRun(
        tournament_id=tournament.id, status="QUEUED", params=_minimal_params(tournament.id),
    )
    db_session.add(run)
    db_session.commit()

    handle_schedule_result(db_session, run, ScheduleJobResult.model_validate_json(_empty_result_json(status="INFEASIBLE")))
    db_session.commit()
    db_session.refresh(run)
    assert run.status == "FAILED"
    assert "infeasible" in run.error.lower()


def test_duplicate_callback_is_a_noop(db_session):
    """A run already resolved (APPLIED/FAILED/SUPERSEDED) ignores a second result -- guards
    against the Lambda backend (WI-3) retrying a callback that already landed."""
    tournament = _create_tournament(db_session)
    run = models.ScheduleRun(
        tournament_id=tournament.id, status="QUEUED", params=_minimal_params(tournament.id),
    )
    db_session.add(run)
    db_session.commit()

    handle_schedule_result(db_session, run, ScheduleJobResult.model_validate_json(_empty_result_json()))
    db_session.commit()
    db_session.refresh(run)
    assert run.status == "APPLIED"
    first_finished_at = run.finished_at

    # A second, later result for the same run must change nothing.
    handle_schedule_result(db_session, run, ScheduleJobResult.model_validate_json(_empty_result_json(status="INFEASIBLE")))
    db_session.commit()
    db_session.refresh(run)
    assert run.status == "APPLIED"
    assert run.finished_at == first_finished_at


def test_internal_callback_rejects_bad_signature(client, db_session):
    body = _empty_result_json()
    resp = client.post(
        f"{API}/internal/schedule-runs/SR_doesnotexist/result",
        content=body,
        headers={"X-Schedule-Signature": "not-a-real-signature", "Content-Type": "application/json"},
    )
    assert resp.status_code == 401, resp.text


def test_internal_callback_applies_with_valid_signature(client, db_session):
    tournament = _create_tournament(db_session)
    run = models.ScheduleRun(
        tournament_id=tournament.id, status="QUEUED", params=_minimal_params(tournament.id),
    )
    db_session.add(run)
    db_session.commit()

    body = _empty_result_json().encode()
    signature = hmac.new(settings.SCHEDULER_CALLBACK_SECRET.encode(), body, hashlib.sha256).hexdigest()

    resp = client.post(
        f"{API}/internal/schedule-runs/{run.id}/result",
        content=body,
        headers={"X-Schedule-Signature": signature, "Content-Type": "application/json"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "APPLIED"


def test_get_schedule_run_marks_stuck_run_failed_after_timeout(client, db_session):
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    tournament = _create_tournament(db_session)
    run = models.ScheduleRun(
        tournament_id=tournament.id, status="RUNNING", params=_minimal_params(tournament.id),
        created_at=datetime.utcnow() - timedelta(minutes=20),
    )
    db_session.add(run)
    db_session.commit()

    resp = client.get(f"{API}/tournaments/{tournament.id}/schedule-runs/{run.id}", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "FAILED"
    assert "timed out" in body["error"].lower()
