from app.core.security import create_access_token
from app.db import models
from app.live import registry

API = "/api/v1/live"


def _organiser_token(db_session, email="org-live@example.com"):
    organiser = models.Account(
        name="Org", email=email, role=models.UserRole.ORGANISER, pin_hash="x", is_approved=True,
    )
    db_session.add(organiser)
    db_session.commit()
    return create_access_token({"sub": organiser.id, "role": organiser.role.value})


def _tournament(db_session, status=models.TournamentStatus.IN_PROGRESS, scoring=None):
    tournament = models.Tournament(
        name="Live Routes Test", format=models.TournamentFormat.KNOCKOUT, status=status,
    )
    if scoring is not None:
        tournament.scoring = scoring
    db_session.add(tournament)
    db_session.flush()
    return tournament


def _entry(db_session, tournament_id, name):
    entry = models.Entry(tournament_id=tournament_id, name=name)
    db_session.add(entry)
    db_session.flush()
    return entry


def _live_match(db_session, tournament_id, **kwargs):
    kwargs.setdefault("stage", models.LiveMatchStage.KNOCKOUT)
    kwargs.setdefault("round_num", 1)
    kwargs.setdefault("status", models.LiveMatchStatus.SCHEDULED)
    match = models.LiveMatch(tournament_id=tournament_id, **kwargs)
    db_session.add(match)
    db_session.flush()
    return match


def _ready_match(db_session, tournament_id):
    p1 = _entry(db_session, tournament_id, "Asha")
    p2 = _entry(db_session, tournament_id, "Dev")
    return _live_match(db_session, tournament_id, side1_entry1_id=p1.id, side2_entry1_id=p2.id)


def test_get_pending_match_before_start(client, db_session):
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}

    resp = client.get(f"{API}/matches/{match.id}", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "SCHEDULED"
    assert body["side1"] == "Asha" and body["side2"] == "Dev"
    assert (body["game_no"], body["s1"], body["s2"], body["seq"]) == (1, 0, 0, 0)
    assert body["games"] == []


def test_get_unknown_match_404(client, db_session):
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    resp = client.get(f"{API}/matches/does-not-exist", headers=headers)
    assert resp.status_code == 404


def test_start_match_happy_path(client, db_session):
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}

    resp = client.post(f"{API}/matches/{match.id}/start", json={}, headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "IN_PROGRESS"
    assert (body["game_no"], body["s1"], body["s2"], body["seq"]) == (1, 0, 0, 0)

    db_session.refresh(match)
    assert match.status == models.LiveMatchStatus.IN_PROGRESS
    assert match.actual_start is not None


def test_start_match_overrides_court(client, db_session):
    tournament = _tournament(db_session)
    court = models.Court(tournament_id=tournament.id, name="Court 9", hourly_rate=100)
    db_session.add(court)
    db_session.flush()
    match = _ready_match(db_session, tournament.id)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}

    resp = client.post(f"{API}/matches/{match.id}/start", json={"court_id": court.id}, headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["court"] == "Court 9"
    db_session.refresh(match)
    assert match.court_id == court.id


def test_start_match_rejects_already_in_progress(client, db_session):
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    client.post(f"{API}/matches/{match.id}/start", json={}, headers=headers)

    resp = client.post(f"{API}/matches/{match.id}/start", json={}, headers=headers)
    assert resp.status_code == 400


def test_start_match_rejects_unresolved_players(client, db_session):
    tournament = _tournament(db_session)
    p1 = _entry(db_session, tournament.id, "Asha")
    match = _live_match(db_session, tournament.id, side1_entry1_id=p1.id, side2_source="TBD_Seed_2")
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}

    resp = client.post(f"{API}/matches/{match.id}/start", json={}, headers=headers)
    assert resp.status_code == 400


def test_start_match_overwrites_a_stale_cached_pending_state(client, db_session):
    """Regression check: a GET before start caches a PENDING/SCHEDULED entry. start must
    overwrite it, not be shadowed by the cache's "prefer the store" policy."""
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}

    pre_start = client.get(f"{API}/matches/{match.id}", headers=headers)
    assert pre_start.json()["status"] == "SCHEDULED"

    resp = client.post(f"{API}/matches/{match.id}/start", json={}, headers=headers)
    assert resp.json()["status"] == "IN_PROGRESS"

    post_start = client.get(f"{API}/matches/{match.id}", headers=headers)
    assert post_start.json()["status"] == "IN_PROGRESS"


def test_team_tie_game_is_not_reachable_through_these_routes(client, db_session):
    tournament = _tournament(db_session)
    team1 = models.TournamentTeam(tournament_id=tournament.id, name="A")
    team2 = models.TournamentTeam(tournament_id=tournament.id, name="B")
    db_session.add_all([team1, team2])
    db_session.flush()
    tie = models.TeamTie(
        tournament_id=tournament.id, stage=models.MatchStage.KNOCKOUT, round_num=1,
        team1_id=team1.id, team2_id=team2.id,
    )
    db_session.add(tie)
    db_session.flush()
    game = _live_match(db_session, tournament.id, tie_id=tie.id, order_in_tie=1)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}

    assert client.get(f"{API}/matches/{game.id}", headers=headers).status_code == 404
    assert client.post(f"{API}/matches/{game.id}/start", json={}, headers=headers).status_code == 404


def _start(client, headers, match_id):
    resp = client.post(f"{API}/matches/{match_id}/start", json={}, headers=headers)
    assert resp.status_code == 200, resp.text


def test_score_update_rejects_before_match_started(client, db_session):
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}

    resp = client.put(
        f"{API}/matches/{match.id}/score", json={"seq": 1, "game_no": 1, "s1": 1, "s2": 0}, headers=headers,
    )
    assert resp.status_code == 400


def test_score_update_accepted_and_reflected_in_get(client, db_session):
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    _start(client, headers, match.id)

    resp = client.put(
        f"{API}/matches/{match.id}/score", json={"seq": 1, "game_no": 1, "s1": 5, "s2": 3}, headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"accepted": True, "seq": 1, "reason": None, "current_seq": None, "state": None}

    live = client.get(f"{API}/matches/{match.id}", headers=headers).json()
    assert (live["s1"], live["s2"], live["seq"]) == (5, 3, 1)


def test_score_update_does_not_write_to_the_match_row(client, db_session):
    """Ephemeral: memory + buffered point log only, no DB write for the match itself."""
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    _start(client, headers, match.id)

    client.put(f"{API}/matches/{match.id}/score", json={"seq": 1, "game_no": 1, "s1": 5, "s2": 3}, headers=headers)
    db_session.refresh(match)
    assert match.games == []


def test_score_update_rejects_stale_seq(client, db_session):
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    _start(client, headers, match.id)

    client.put(f"{API}/matches/{match.id}/score", json={"seq": 5, "game_no": 1, "s1": 10, "s2": 8}, headers=headers)
    resp = client.put(
        f"{API}/matches/{match.id}/score", json={"seq": 5, "game_no": 1, "s1": 11, "s2": 8}, headers=headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body == {
        "accepted": False, "seq": None, "reason": "stale", "current_seq": 5,
        "state": body["state"],
    }
    assert body["state"]["s1"] == 10  # unchanged -- the stale payload's s1=11 was ignored


def test_score_update_rejects_wrong_game_no(client, db_session):
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    _start(client, headers, match.id)

    resp = client.put(
        f"{API}/matches/{match.id}/score", json={"seq": 1, "game_no": 2, "s1": 1, "s2": 0}, headers=headers,
    )
    assert resp.status_code == 422


def test_score_update_rejects_score_above_cap(client, db_session):
    tournament = _tournament(db_session, scoring={"points_to_win": 21, "win_by": 2, "cap": 30, "best_of": 3})
    match = _ready_match(db_session, tournament.id)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    _start(client, headers, match.id)

    resp = client.put(
        f"{API}/matches/{match.id}/score", json={"seq": 1, "game_no": 1, "s1": 31, "s2": 29}, headers=headers,
    )
    assert resp.status_code == 422


def test_score_update_rejects_negative_score(client, db_session):
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    _start(client, headers, match.id)

    resp = client.put(
        f"{API}/matches/{match.id}/score", json={"seq": 1, "game_no": 1, "s1": -1, "s2": 0}, headers=headers,
    )
    assert resp.status_code == 422


def test_score_update_enqueues_a_point_for_the_buffer(client, db_session):
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id)
    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}
    _start(client, headers, match.id)

    assert registry.point_buffer.pending_count() == 0
    client.put(f"{API}/matches/{match.id}/score", json={"seq": 1, "game_no": 1, "s1": 1, "s2": 0}, headers=headers)
    assert registry.point_buffer.pending_count() == 1
