from app.core.security import create_access_token
from app.db import models
from app.services.schedule_job.compute import _build_knockout_template_matches
from app.services.fixture_engine.datatypes import Player as EnginePlayer
from app.services.fixture_engine.fixture_engine import FixtureEngine

API = "/api/v1"


def _organiser_token(db_session):
    organiser = models.Account(
        name="Org", email=f"org-{id(db_session)}@example.com", role=models.UserRole.ORGANISER,
        pin_hash="x", is_approved=True,
    )
    db_session.add(organiser)
    db_session.commit()
    return create_access_token({"sub": organiser.id, "role": organiser.role.value})


def _create_tournament(db_session, fmt):
    tournament = models.Tournament(name="Test Event", format=fmt, status=models.TournamentStatus.DRAFT)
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


def _generate_schedule(client, headers, tournament_id, payload):
    """POSTs generate-schedule (now async -- WI-2) and polls the resulting run to completion.
    TestClient runs BackgroundTasks synchronously before .post() returns, so by the time this
    GET fires the run is already in a terminal state; no actual waiting happens."""
    resp = client.post(f"{API}/tournaments/{tournament_id}/generate-schedule", json=payload, headers=headers)
    assert resp.status_code == 202, resp.text
    run_id = resp.json()["run_id"]
    return client.get(f"{API}/tournaments/{tournament_id}/schedule-runs/{run_id}", headers=headers).json()


def test_generate_schedule_rejects_too_many_groups_for_roster(client, db_session):
    """3 players can't fill 3 groups of >=2 each. The team-tournament path already rejects this
    (see _build_team_template_matches), but the individual GROUP_KNOCKOUT path had no
    equivalent check and would silently build 1-player groups instead of a clean 400."""
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    tournament = _create_tournament(db_session, models.TournamentFormat.GROUP_KNOCKOUT)
    for i in range(1, 4):
        _add_player(client, headers, tournament.id, f"P{i}", i)

    run = _generate_schedule(client, headers, tournament.id, {"start_time": "2026-01-01T09:00:00", "num_groups": 3})
    assert run["status"] == "FAILED", run
    assert "at least 2 players" in run["error"].lower()


def test_knockout_bracket_pairs_adjacent_round_winners_beyond_round_one():
    """Round 2+ of a knockout must pair adjacent round-1 match winners (winner of match 1 vs
    winner of match 2, winner of match 3 vs winner of match 4, ...) to preserve standard
    bracket seeding. Re-deriving a fresh seed order from the winners' list position instead --
    the previous behavior -- scrambles this: an 8-player bracket's semifinal paired seed 1 vs
    seed 3 instead of seed 1 vs seed 4."""
    players = [EnginePlayer(id=f"P{i}", name=f"P{i}", seed=i) for i in range(1, 9)]
    matches = _build_knockout_template_matches(players, FixtureEngine())
    by_id = {m.id: m for m in matches}

    assert (by_id["KO_R2_M1"].player1_id, by_id["KO_R2_M1"].player2_id) == ("TBD_R1_M1_Win", "TBD_R1_M2_Win")
    assert (by_id["KO_R2_M2"].player1_id, by_id["KO_R2_M2"].player2_id) == ("TBD_R1_M3_Win", "TBD_R1_M4_Win")
    assert (by_id["KO_R3_M1"].player1_id, by_id["KO_R3_M1"].player2_id) == ("TBD_R2_M1_Win", "TBD_R2_M2_Win")
