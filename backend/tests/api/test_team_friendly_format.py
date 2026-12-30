import itertools
from collections import defaultdict

import pytest

from app.core.security import create_access_token
from app.db import models

API = "/api/v1"
_phone_seq = itertools.count(1)


def _unique_phone() -> str:
    return f"90001{next(_phone_seq):05d}"


@pytest.fixture
def mock_phone_verify(monkeypatch):
    """Stubs google_auth.verify_google_id_token so tests don't need a real Google token. The fake
    "id_token" a test sends is "email|First Last" -- the stub splits that into a verified profile."""
    def _fake_verify(id_token):
        email, _, name = id_token.partition("|")
        return {"email": email, "name": name or "Test Player", "email_verified": "true", "aud": "test-aud"}

    monkeypatch.setattr("app.api.routes_player_auth.verify_google_id_token", _fake_verify)


def _signup(client, phone="9123456780", first_name="Test", last_name="Player", email="player@example.com"):
    start = client.post(f"{API}/auth/player/google", json={"id_token": f"{email}|{first_name} {last_name}".strip()})
    assert start.status_code == 200, start.text
    body = start.json()
    assert body["account_exists"] is False, "test setup expects a brand-new signup"
    return client.post(
        f"{API}/auth/player/google/complete-signup",
        json={"signup_token": body["signup_token"], "phone": phone},
    )


def _organiser_token(db_session):
    organiser = models.Account(
        name="Org", email=f"org-{id(db_session)}@example.com", role=models.UserRole.ORGANISER,
        pin_hash="x", is_approved=True,
    )
    db_session.add(organiser)
    db_session.commit()
    return create_access_token({"sub": organiser.id, "role": organiser.role.value})


def _create_team_friendly_tournament(db_session):
    tournament = models.Tournament(
        name="Friendly Mixer", format=models.TournamentFormat.TEAM_FRIENDLY, status=models.TournamentStatus.DRAFT
    )
    db_session.add(tournament)
    db_session.flush()
    db_session.add(models.Court(tournament_id=tournament.id, name="Court 1", hourly_rate=0))
    db_session.commit()
    db_session.refresh(tournament)
    return tournament


def _add_player(client, headers, tournament_id, name, team=None):
    resp = client.post(
        f"{API}/tournaments/{tournament_id}/players",
        json={"name": name, "phone": _unique_phone()},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    player = resp.json()

    if team is not None:
        patch_resp = client.patch(
            f"{API}/tournaments/{tournament_id}/players/{player['id']}", json={"team": team}, headers=headers
        )
        assert patch_resp.status_code == 200, patch_resp.text
        player = patch_resp.json()
    return player


def _generate(client, tournament_id, headers, matches_per_player=None):
    """POSTs generate-schedule (now async -- WI-2) and polls the resulting run to completion.
    TestClient runs BackgroundTasks synchronously before .post() returns, so by the time the
    GET fires the run is already in a terminal state; no actual waiting happens."""
    payload = {"start_time": "2026-01-01T09:00:00"}
    if matches_per_player is not None:
        payload["matches_per_player"] = matches_per_player
    resp = client.post(f"{API}/tournaments/{tournament_id}/generate-schedule", json=payload, headers=headers)
    assert resp.status_code == 202, resp.text
    run_id = resp.json()["run_id"]
    return client.get(f"{API}/tournaments/{tournament_id}/schedule-runs/{run_id}", headers=headers).json()


def _bulk_assign(client, tournament_id, headers, assignments):
    return client.patch(
        f"{API}/tournaments/{tournament_id}/players/team-assignments",
        json={"assignments": assignments},
        headers=headers,
    )


def test_bulk_team_assignment_sets_team_and_captain(client, db_session):
    tournament = _create_team_friendly_tournament(db_session)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    a1 = _add_player(client, headers, tournament.id, "A1")
    a2 = _add_player(client, headers, tournament.id, "A2")
    b1 = _add_player(client, headers, tournament.id, "B1")

    resp = _bulk_assign(
        client, tournament.id, headers,
        [
            {"player_id": a1["id"], "team": "A", "is_captain": True},
            {"player_id": a2["id"], "team": "A", "is_captain": False},
            {"player_id": b1["id"], "team": "B", "is_captain": True},
        ],
    )
    assert resp.status_code == 200, resp.text
    by_id = {p["id"]: p for p in resp.json()}
    assert by_id[a1["id"]]["team"] == "A" and by_id[a1["id"]]["is_captain"] is True
    assert by_id[a2["id"]]["team"] == "A" and by_id[a2["id"]]["is_captain"] is False
    assert by_id[b1["id"]]["team"] == "B" and by_id[b1["id"]]["is_captain"] is True


def test_bulk_team_assignment_rejects_two_captains_same_team(client, db_session):
    tournament = _create_team_friendly_tournament(db_session)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    a1 = _add_player(client, headers, tournament.id, "A1")
    a2 = _add_player(client, headers, tournament.id, "A2")

    resp = _bulk_assign(
        client, tournament.id, headers,
        [
            {"player_id": a1["id"], "team": "A", "is_captain": True},
            {"player_id": a2["id"], "team": "A", "is_captain": True},
        ],
    )
    assert resp.status_code == 400
    assert "one captain" in resp.json()["detail"].lower()


def test_bulk_team_assignment_rejects_captain_without_team(client, db_session):
    tournament = _create_team_friendly_tournament(db_session)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    a1 = _add_player(client, headers, tournament.id, "A1")

    resp = _bulk_assign(
        client, tournament.id, headers,
        [{"player_id": a1["id"], "team": None, "is_captain": True}],
    )
    assert resp.status_code == 400
    assert "team" in resp.json()["detail"].lower()


def test_bulk_team_assignment_blocked_once_tournament_in_progress(client, db_session):
    tournament = _create_team_friendly_tournament(db_session)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    a1 = _add_player(client, headers, tournament.id, "A1", team="A")
    _add_player(client, headers, tournament.id, "A2", team="A")
    b1 = _add_player(client, headers, tournament.id, "B1", team="B")
    _add_player(client, headers, tournament.id, "B2", team="B")

    run = _generate(client, tournament.id, headers, matches_per_player=2)
    assert run["status"] == "APPLIED", run
    start = client.post(f"{API}/tournaments/{tournament.id}/start", headers=headers)
    assert start.status_code == 200, start.text

    resp = _bulk_assign(
        client, tournament.id, headers,
        [{"player_id": a1["id"], "team": "B", "is_captain": False}],
    )
    assert resp.status_code == 400


def test_update_player_rejects_invalid_team_value(client, db_session):
    tournament = _create_team_friendly_tournament(db_session)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    player = _add_player(client, headers, tournament.id, "P1")

    resp = client.patch(f"{API}/tournaments/{tournament.id}/players/{player['id']}", json={"team": "C"}, headers=headers)
    assert resp.status_code == 400


def test_generate_schedule_requires_matches_per_player(client, db_session):
    tournament = _create_team_friendly_tournament(db_session)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    _add_player(client, headers, tournament.id, "A1", team="A")
    _add_player(client, headers, tournament.id, "B1", team="B")

    run = _generate(client, tournament.id, headers)  # no matches_per_player
    assert run["status"] == "FAILED", run
    assert "matches" in run["error"].lower()


def test_generate_schedule_requires_team_assignment(client, db_session):
    tournament = _create_team_friendly_tournament(db_session)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    _add_player(client, headers, tournament.id, "P1")
    _add_player(client, headers, tournament.id, "P2")

    run = _generate(client, tournament.id, headers, matches_per_player=2)
    assert run["status"] == "FAILED", run
    assert "team" in run["error"].lower()


def test_generate_schedule_rejects_too_few_players_per_team(client, db_session):
    tournament = _create_team_friendly_tournament(db_session)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    _add_player(client, headers, tournament.id, "A1", team="A")
    _add_player(client, headers, tournament.id, "B1", team="B")

    run = _generate(client, tournament.id, headers, matches_per_player=1)
    assert run["status"] == "FAILED", run
    assert "at least 2 players" in run["error"].lower()


def test_generate_schedule_allows_unequal_team_sizes(client, db_session):
    tournament = _create_team_friendly_tournament(db_session)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    for name in ["A1", "A2", "A3"]:
        _add_player(client, headers, tournament.id, name, team="A")
    for name in ["B1", "B2"]:
        _add_player(client, headers, tournament.id, name, team="B")

    # Smaller team (B, 2 players) gets exactly `matches_per_player` each; the larger team (A, 3
    # players) splits that same total (4) as evenly as possible: one A player plays 2, two play 1.
    run = _generate(client, tournament.id, headers, matches_per_player=2)
    assert run["status"] == "APPLIED", run

    matches = db_session.query(models.LiveMatch).filter(models.LiveMatch.tournament_id == tournament.id).all()
    assert len(matches) == 4

    players = db_session.query(models.Entry).filter(models.Entry.tournament_id == tournament.id).all()
    team_by_id = {p.id: p.team for p in players}
    opponents = defaultdict(set)
    for m in matches:
        assert team_by_id[m.player1_id] != team_by_id[m.player2_id]
        opponents[m.player1_id].add(m.player2_id)
        opponents[m.player2_id].add(m.player1_id)

    b_counts = sorted(len(opponents[p.id]) for p in players if p.team == "B")
    a_counts = sorted(len(opponents[p.id]) for p in players if p.team == "A")
    assert b_counts == [2, 2]
    assert a_counts == [1, 1, 2]


def test_generate_schedule_rejects_quota_exceeding_team_size(client, db_session):
    tournament = _create_team_friendly_tournament(db_session)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    for name in ["A1", "A2"]:
        _add_player(client, headers, tournament.id, name, team="A")
    for name in ["B1", "B2"]:
        _add_player(client, headers, tournament.id, name, team="B")

    run = _generate(client, tournament.id, headers, matches_per_player=3)  # only 2 players per team
    assert run["status"] == "FAILED", run
    assert "isn't possible" in run["error"].lower()


def test_generate_schedule_rejects_quota_exceeding_larger_team_size(client, db_session):
    tournament = _create_team_friendly_tournament(db_session)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    for name in ["A1", "A2"]:
        _add_player(client, headers, tournament.id, name, team="A")
    for name in ["B1", "B2", "B3", "B4", "B5"]:
        _add_player(client, headers, tournament.id, name, team="B")

    # The smaller team (A, 2 players) can't each face 6 distinct opponents when the other team
    # (B) only has 5 players.
    run = _generate(client, tournament.id, headers, matches_per_player=6)
    assert run["status"] == "FAILED", run
    assert "isn't possible" in run["error"].lower()


def test_generate_schedule_produces_valid_crossover_matches(client, db_session):
    tournament = _create_team_friendly_tournament(db_session)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}

    for name in ["A1", "A2", "A3", "A4"]:
        _add_player(client, headers, tournament.id, name, team="A")
    for name in ["B1", "B2", "B3", "B4"]:
        _add_player(client, headers, tournament.id, name, team="B")

    run = _generate(client, tournament.id, headers, matches_per_player=3)
    assert run["status"] == "APPLIED", run

    matches = db_session.query(models.LiveMatch).filter(models.LiveMatch.tournament_id == tournament.id).all()
    assert len(matches) == 12  # 4 players/side * 3 matches each = 12 cross-team edges

    players = db_session.query(models.Entry).filter(models.Entry.tournament_id == tournament.id).all()
    team_by_id = {p.id: p.team for p in players}

    for m in matches:
        assert m.stage == models.LiveMatchStage.CROSSOVER
        assert team_by_id[m.player1_id] != team_by_id[m.player2_id]

    opponents = defaultdict(set)
    for m in matches:
        opponents[m.player1_id].add(m.player2_id)
        opponents[m.player2_id].add(m.player1_id)
    for p in players:
        assert len(opponents[p.id]) == 3


def test_regenerating_schedule_can_produce_a_different_draw(client, db_session):
    tournament = _create_team_friendly_tournament(db_session)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}

    for name in ["A1", "A2", "A3", "A4", "A5"]:
        _add_player(client, headers, tournament.id, name, team="A")
    for name in ["B1", "B2", "B3", "B4", "B5"]:
        _add_player(client, headers, tournament.id, name, team="B")

    seen_pairings = set()
    for _ in range(6):
        run = _generate(client, tournament.id, headers, matches_per_player=3)
        assert run["status"] == "APPLIED", run
        matches = db_session.query(models.LiveMatch).filter(models.LiveMatch.tournament_id == tournament.id).all()
        assert len(matches) == 15
        seen_pairings.add(frozenset((m.player1_id, m.player2_id) for m in matches))

    assert len(seen_pairings) > 1


def test_full_team_friendly_lifecycle_updates_career_stats(client, db_session, mock_phone_verify):
    tournament = _create_team_friendly_tournament(db_session)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}

    def _register_player(email, phone, name):
        first_name, _, last_name = name.partition(" ")
        token = _signup(
            client, phone=phone, first_name=first_name or name, last_name=last_name or name, email=email
        ).json()["access_token"]
        reg = client.post(
            f"{API}/tournaments/{tournament.id}/players/self-register",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert reg.status_code == 201, reg.text
        return reg.json()

    a1 = _register_player("a1@example.com", "9000000001", "A1")
    a2 = _register_player("a2@example.com", "9000000002", "A2")
    b1 = _register_player("b1@example.com", "9000000003", "B1")
    b2 = _register_player("b2@example.com", "9000000004", "B2")

    for p, team in [(a1, "A"), (a2, "A"), (b1, "B"), (b2, "B")]:
        resp = client.patch(
            f"{API}/tournaments/{tournament.id}/players/{p['id']}",
            json={"team": team},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text

    run = _generate(client, tournament.id, headers, matches_per_player=2)
    assert run["status"] == "APPLIED", run

    start = client.post(f"{API}/tournaments/{tournament.id}/start", headers=headers)
    assert start.status_code == 200, start.text

    matches = db_session.query(models.LiveMatch).filter(models.LiveMatch.tournament_id == tournament.id).all()
    assert len(matches) == 4  # complete bipartite K(2,2): each of 2v2 plays both opponents

    for m in matches:
        m.status = models.LiveMatchStatus.COMPLETED
        m.result_type = models.MatchResultType.NORMAL
        m.winner_side = 1  # Team A (side 1) always wins, for a deterministic assertion below
    db_session.commit()

    end = client.post(f"{API}/tournaments/{tournament.id}/end", headers=headers)
    assert end.status_code == 200, end.text

    a1_user = db_session.query(models.Account).filter(models.Account.email == "a1@example.com").first()
    a1_athlete = db_session.query(models.Player).filter(models.Player.id == a1_user.athlete_id).first()
    assert a1_athlete.tournaments_played == 1
    assert a1_athlete.matches_played == 2
    assert a1_athlete.matches_won == 2
    assert a1_athlete.matches_lost == 0

    b1_user = db_session.query(models.Account).filter(models.Account.email == "b1@example.com").first()
    b1_athlete = db_session.query(models.Player).filter(models.Player.id == b1_user.athlete_id).first()
    assert b1_athlete.matches_played == 2
    assert b1_athlete.matches_won == 0
    assert b1_athlete.matches_lost == 2


# =====================================================================
# MIXED DOUBLES TEAM-TIE SLOT/LINEUP TESTS
# =====================================================================
CORPORATE = models.TournamentCategory.CORPORATE


def _tournament(db_session, **kwargs):
    kwargs.setdefault("format", models.TournamentFormat.GROUP_KNOCKOUT)
    kwargs.setdefault("status", models.TournamentStatus.IN_PROGRESS)
    tournament = models.Tournament(name="Test Open", **kwargs)
    db_session.add(tournament)
    db_session.commit()
    db_session.refresh(tournament)
    return tournament


def _athlete(db_session, name, **kwargs):
    athlete = models.Player(name=name, **kwargs)
    db_session.add(athlete)
    db_session.commit()
    db_session.refresh(athlete)
    return athlete


def _player(db_session, tournament_id, athlete, **kwargs):
    player = models.Entry(tournament_id=tournament_id, athlete_id=athlete.id, name=athlete.name, **kwargs)
    db_session.add(player)
    db_session.commit()
    db_session.refresh(player)
    return player


def test_team_tie_config_accepts_a_mixed_doubles_slot():
    from app.schemas.tournament import TeamTieConfig

    config = TeamTieConfig(
        singles_matches=1, doubles_matches=0, mixed_doubles_matches=1,
        max_singles_per_player=1, max_doubles_per_player=0, max_mixed_doubles_per_player=1,
        match_order=["SINGLES", "MIXED_DOUBLES"],
    )
    assert config.mixed_doubles_matches == 1


def test_team_tie_config_rejects_match_order_missing_configured_mixed_doubles():
    from pydantic import ValidationError
    from app.schemas.tournament import TeamTieConfig

    with pytest.raises(ValidationError):
        TeamTieConfig(
            singles_matches=1, doubles_matches=0, mixed_doubles_matches=1,
            max_singles_per_player=1, max_doubles_per_player=0, max_mixed_doubles_per_player=1,
            match_order=["SINGLES"],
        )


def test_lineup_rejects_player_exceeding_mixed_doubles_cap(db_session):
    from fastapi import HTTPException
    from app.api.routes_team_ties import _validate_lineup
    from app.schemas.team_tie import TeamGameLineup, TeamLineupSubmission

    tournament = _tournament(
        db_session, tournament_type=models.TournamentType.TEAM,
        format=models.TournamentFormat.KNOCKOUT, category=CORPORATE,
        team_config={
            "singles_matches": 0, "doubles_matches": 0, "mixed_doubles_matches": 2,
            "max_singles_per_player": 0, "max_doubles_per_player": 0, "max_mixed_doubles_per_player": 1,
            "match_order": ["MIXED_DOUBLES", "MIXED_DOUBLES"], "completion_mode": "MAJORITY",
        },
    )
    team1 = models.TournamentTeam(tournament_id=tournament.id, name="Team A", seed=1)
    team2 = models.TournamentTeam(tournament_id=tournament.id, name="Team B", seed=2)
    db_session.add_all([team1, team2])
    db_session.commit()

    athletes = [_athlete(db_session, f"P{i}") for i in range(1, 5)]
    players = [
        _player(db_session, tournament.id, athletes[i], team_id=(team1.id if i < 2 else team2.id))
        for i in range(4)
    ]

    tie = models.TeamTie(
        tournament_id=tournament.id, stage=models.MatchStage.KNOCKOUT, round_num=1,
        team1_id=team1.id, team2_id=team2.id,
    )
    db_session.add(tie)
    db_session.commit()

    game1 = models.LegacyTeamTieGame(tie_id=tie.id, order_num=1, match_type="MIXED_DOUBLES")
    game2 = models.LegacyTeamTieGame(tie_id=tie.id, order_num=2, match_type="MIXED_DOUBLES")
    db_session.add_all([game1, game2])
    db_session.commit()
    db_session.refresh(tie)

    submission = TeamLineupSubmission(games=[
        TeamGameLineup(game_id=game1.id, player_ids=[players[0].id, players[1].id]),
        TeamGameLineup(game_id=game2.id, player_ids=[players[0].id, players[1].id]),
    ])

    with pytest.raises(HTTPException) as exc_info:
        _validate_lineup(tie, team1.id, submission, db_session)
    assert exc_info.value.status_code == 400
    assert "mixed doubles" in exc_info.value.detail.lower()
