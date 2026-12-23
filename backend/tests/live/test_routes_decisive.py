from app.core.security import create_access_token
from app.db import models
from app.live import registry

API = "/api/v1/live"
STANDARD_SCORING = {"points_to_win": 21, "win_by": 2, "cap": 30, "best_of": 3}


def _organiser_token(db_session, email="org-decisive@example.com"):
    organiser = models.Account(
        name="Org", email=email, role=models.UserRole.ORGANISER, pin_hash="x", is_approved=True,
    )
    db_session.add(organiser)
    db_session.commit()
    return create_access_token({"sub": organiser.id, "role": organiser.role.value})


def _operator_token(db_session, email="operator-decisive@example.com"):
    operator = models.Account(name="Op", email=email, role=models.UserRole.OPERATOR)
    db_session.add(operator)
    db_session.commit()
    return create_access_token({"sub": operator.id, "role": operator.role.value, "tournament_id": "irrelevant"})


def _tournament(db_session, stage=models.LiveMatchStage.KNOCKOUT, scoring=None):
    tournament = models.Tournament(
        name="Decisive Test", format=models.TournamentFormat.KNOCKOUT,
        status=models.TournamentStatus.IN_PROGRESS,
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


def _ready_match(db_session, tournament_id, stage=models.LiveMatchStage.KNOCKOUT, round_num=1):
    p1 = _entry(db_session, tournament_id, "Asha")
    p2 = _entry(db_session, tournament_id, "Dev")
    match = models.LiveMatch(
        tournament_id=tournament_id, stage=stage, round_num=round_num,
        status=models.LiveMatchStatus.SCHEDULED,
        side1_entry1_id=p1.id, side2_entry1_id=p2.id,
    )
    db_session.add(match)
    db_session.flush()
    return match


def _headers(db_session):
    return {"Authorization": f"Bearer {_organiser_token(db_session)}"}


def _start(client, headers, match_id):
    resp = client.post(f"{API}/matches/{match_id}/start", json={}, headers=headers)
    assert resp.status_code == 200, resp.text


def _complete_game(client, headers, match_id, game_no, seq, s1, s2):
    return client.post(
        f"{API}/matches/{match_id}/games/{game_no}/complete",
        json={"seq": seq, "s1": s1, "s2": s2}, headers=headers,
    )


# =====================================================================
# games/{n}/complete
# =====================================================================
def test_complete_game_not_deciding_the_match_yet(client, db_session):
    tournament = _tournament(db_session, scoring=STANDARD_SCORING)
    match = _ready_match(db_session, tournament.id)
    headers = _headers(db_session)
    _start(client, headers, match.id)

    resp = _complete_game(client, headers, match.id, 1, seq=1, s1=21, s2=15)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"accepted": True, "seq": 1, "reason": None, "current_seq": None, "state": None}

    db_session.refresh(match)
    assert match.status == models.LiveMatchStatus.IN_PROGRESS
    assert match.games == [{"g": 1, "s1": 21, "s2": 15, "winner": 1}]
    assert match.last_seq == 1

    live = client.get(f"{API}/matches/{match.id}", headers=headers).json()
    assert live["status"] == "IN_PROGRESS"
    # Advances to the next game at 0-0 (architecture.md S:6.5's documented shape) -- pinning
    # this at the just-completed game's own final score re-submits game 1 forever, since the
    # tapper adopts whatever the server reports as the "current" game.
    assert live["game_no"] == 2 and live["s1"] == 0 and live["s2"] == 0
    assert live["games"] == [{"g": 1, "s1": 21, "s2": 15, "winner": 1}]


def test_complete_game_then_continue_to_next_game(client, db_session):
    """Regression test: completing game 1 (not deciding the match) used to leave the live
    state pinned at game_no=1 with game 1's own final score, which made the operator's next
    "End game" submit game_no=1 again -- rejected forever by the game_no-must-be-next check.
    """
    tournament = _tournament(db_session, scoring=STANDARD_SCORING)
    match = _ready_match(db_session, tournament.id)
    headers = _headers(db_session)
    _start(client, headers, match.id)

    _complete_game(client, headers, match.id, 1, seq=1, s1=21, s2=15)

    resp = _complete_game(client, headers, match.id, 2, seq=2, s1=21, s2=18)
    assert resp.status_code == 200, resp.text
    assert resp.json()["accepted"] is True

    db_session.refresh(match)
    assert match.status == models.LiveMatchStatus.COMPLETED
    assert len(match.games) == 2


def test_complete_game_deciding_the_match(client, db_session):
    tournament = _tournament(db_session, scoring=STANDARD_SCORING)
    match = _ready_match(db_session, tournament.id)
    headers = _headers(db_session)
    _start(client, headers, match.id)

    _complete_game(client, headers, match.id, 1, seq=1, s1=21, s2=15)
    resp = _complete_game(client, headers, match.id, 2, seq=2, s1=21, s2=18)
    assert resp.status_code == 200, resp.text

    db_session.refresh(match)
    assert match.status == models.LiveMatchStatus.COMPLETED
    assert match.result_type == models.MatchResultType.NORMAL
    assert match.winner_side == 1
    assert len(match.games) == 2

    live = client.get(f"{API}/matches/{match.id}", headers=headers).json()
    assert live["status"] == "COMPLETED"
    assert len(live["games"]) == 2


def test_complete_game_requires_match_started(client, db_session):
    tournament = _tournament(db_session, scoring=STANDARD_SCORING)
    match = _ready_match(db_session, tournament.id)
    headers = _headers(db_session)

    resp = _complete_game(client, headers, match.id, 1, seq=1, s1=21, s2=15)
    assert resp.status_code == 400


def test_complete_game_rejects_wrong_game_no(client, db_session):
    tournament = _tournament(db_session, scoring=STANDARD_SCORING)
    match = _ready_match(db_session, tournament.id)
    headers = _headers(db_session)
    _start(client, headers, match.id)

    resp = _complete_game(client, headers, match.id, 2, seq=1, s1=21, s2=15)
    assert resp.status_code == 422


def test_complete_game_rejects_stale_seq(client, db_session):
    tournament = _tournament(db_session, scoring=STANDARD_SCORING)
    match = _ready_match(db_session, tournament.id)
    headers = _headers(db_session)
    _start(client, headers, match.id)
    client.put(f"{API}/matches/{match.id}/score", json={"seq": 5, "game_no": 1, "s1": 19, "s2": 15}, headers=headers)

    resp = _complete_game(client, headers, match.id, 1, seq=5, s1=21, s2=15)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["accepted"] is False and body["reason"] == "stale"

    db_session.refresh(match)
    assert match.games == []  # nothing was actually completed


def test_complete_game_rejects_tied_score(client, db_session):
    tournament = _tournament(db_session, scoring=STANDARD_SCORING)
    match = _ready_match(db_session, tournament.id)
    headers = _headers(db_session)
    _start(client, headers, match.id)

    resp = _complete_game(client, headers, match.id, 1, seq=1, s1=21, s2=21)
    assert resp.status_code == 422


def test_complete_game_rejects_score_below_points_to_win(client, db_session):
    tournament = _tournament(db_session, scoring=STANDARD_SCORING)
    match = _ready_match(db_session, tournament.id)
    headers = _headers(db_session)
    _start(client, headers, match.id)

    resp = _complete_game(client, headers, match.id, 1, seq=1, s1=19, s2=17)
    assert resp.status_code == 422


def test_complete_game_rejects_margin_below_win_by_under_cap(client, db_session):
    tournament = _tournament(db_session, scoring=STANDARD_SCORING)
    match = _ready_match(db_session, tournament.id)
    headers = _headers(db_session)
    _start(client, headers, match.id)

    resp = _complete_game(client, headers, match.id, 1, seq=1, s1=22, s2=21)
    assert resp.status_code == 422


def test_complete_game_allows_cap_win_without_win_by_margin(client, db_session):
    tournament = _tournament(db_session, scoring=STANDARD_SCORING)
    match = _ready_match(db_session, tournament.id)
    headers = _headers(db_session)
    _start(client, headers, match.id)

    resp = _complete_game(client, headers, match.id, 1, seq=1, s1=30, s2=29)
    assert resp.status_code == 200, resp.text


def test_complete_game_rejects_score_above_cap(client, db_session):
    tournament = _tournament(db_session, scoring=STANDARD_SCORING)
    match = _ready_match(db_session, tournament.id)
    headers = _headers(db_session)
    _start(client, headers, match.id)

    resp = _complete_game(client, headers, match.id, 1, seq=1, s1=31, s2=29)
    assert resp.status_code == 422


def test_complete_game_writes_a_match_point_row(client, db_session):
    tournament = _tournament(db_session, scoring=STANDARD_SCORING)
    match = _ready_match(db_session, tournament.id)
    headers = _headers(db_session)
    _start(client, headers, match.id)

    _complete_game(client, headers, match.id, 1, seq=1, s1=21, s2=15)
    points = db_session.query(models.MatchPoint).filter(models.MatchPoint.match_id == match.id).all()
    assert len(points) == 1
    assert (points[0].seq, points[0].s1, points[0].s2) == (1, 21, 15)


def test_complete_game_not_reachable_for_team_tie_games(client, db_session):
    tournament = _tournament(db_session, scoring=STANDARD_SCORING)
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
    game = models.LiveMatch(
        tournament_id=tournament.id, tie_id=tie.id, order_in_tie=1,
        stage=models.LiveMatchStage.FRIENDLY, round_num=1, status=models.LiveMatchStatus.IN_PROGRESS,
    )
    db_session.add(game)
    db_session.flush()
    headers = _headers(db_session)

    resp = _complete_game(client, headers, game.id, 1, seq=1, s1=21, s2=15)
    assert resp.status_code == 404


# =====================================================================
# walkover
# =====================================================================
def test_walkover_completes_the_match(client, db_session):
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id)
    headers = _headers(db_session)
    _start(client, headers, match.id)

    resp = client.post(f"{API}/matches/{match.id}/walkover", json={"winner_side": 1, "reason": "Opponent injured"}, headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "COMPLETED"
    assert body["games"] == []

    db_session.refresh(match)
    assert match.is_completed is True
    assert match.is_walkover is True
    assert match.winner_id == match.side1_entry1_id


def test_walkover_rejects_already_completed(client, db_session):
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id)
    headers = _headers(db_session)
    _start(client, headers, match.id)
    client.post(f"{API}/matches/{match.id}/walkover", json={"winner_side": 1}, headers=headers)

    resp = client.post(f"{API}/matches/{match.id}/walkover", json={"winner_side": 2}, headers=headers)
    assert resp.status_code == 400


def test_walkover_rejects_unresolved_side(client, db_session):
    tournament = _tournament(db_session)
    p1 = _entry(db_session, tournament.id, "Asha")
    match = models.LiveMatch(
        tournament_id=tournament.id, stage=models.LiveMatchStage.KNOCKOUT, round_num=1,
        status=models.LiveMatchStatus.PENDING, side1_entry1_id=p1.id, side2_source="TBD_Seed_2",
    )
    db_session.add(match)
    db_session.flush()
    headers = _headers(db_session)

    resp = client.post(f"{API}/matches/{match.id}/walkover", json={"winner_side": 2}, headers=headers)
    assert resp.status_code == 400


# =====================================================================
# no-result
# =====================================================================
def test_no_result_completes_a_round_robin_match(client, db_session):
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id, stage=models.LiveMatchStage.ROUND_ROBIN)
    headers = _headers(db_session)

    resp = client.post(f"{API}/matches/{match.id}/no-result", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "COMPLETED"

    db_session.refresh(match)
    assert match.is_no_result is True
    assert match.winner_id is None


def test_no_result_rejects_knockout_stage(client, db_session):
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id, stage=models.LiveMatchStage.KNOCKOUT)
    headers = _headers(db_session)

    resp = client.post(f"{API}/matches/{match.id}/no-result", headers=headers)
    assert resp.status_code == 400


def test_no_result_requires_organiser_not_operator(client, db_session):
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id, stage=models.LiveMatchStage.ROUND_ROBIN)
    headers = {"Authorization": f"Bearer {_operator_token(db_session)}"}

    resp = client.post(f"{API}/matches/{match.id}/no-result", headers=headers)
    assert resp.status_code == 403


# =====================================================================
# mark_dirty regression (Phase 2.3.0): `start`/`games/{n}/complete`/`walkover`/`no-result`
# all call `upsert_match` but, before this fix, never `mark_dirty` -- meaning none of these
# transitions ever reached the viewer API's delta-flush loop or got broadcast over SSE. Only
# `PUT .../score` (tested separately) did. Each test below exercises one of the four and
# confirms its tournament now shows up as dirty, the same observable effect the delta-flush
# loop itself relies on (see test_viewer_routes.py's `_flush_dirty_tournaments` tests).
# =====================================================================
def test_start_marks_tournament_dirty(client, db_session):
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id)
    headers = _headers(db_session)

    _start(client, headers, match.id)

    assert tournament.id in registry.store.list_dirty_tournaments()


def test_complete_game_marks_tournament_dirty(client, db_session):
    tournament = _tournament(db_session, scoring=STANDARD_SCORING)
    match = _ready_match(db_session, tournament.id)
    headers = _headers(db_session)
    _start(client, headers, match.id)
    registry.store.drain_dirty(tournament.id)  # clear the dirty flag `_start` just set

    resp = _complete_game(client, headers, match.id, 1, seq=1, s1=21, s2=15)
    assert resp.status_code == 200, resp.text

    assert tournament.id in registry.store.list_dirty_tournaments()


def test_walkover_marks_tournament_dirty(client, db_session):
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id)
    headers = _headers(db_session)
    _start(client, headers, match.id)
    registry.store.drain_dirty(tournament.id)

    resp = client.post(f"{API}/matches/{match.id}/walkover", json={"winner_side": 1}, headers=headers)
    assert resp.status_code == 200, resp.text

    assert tournament.id in registry.store.list_dirty_tournaments()


def test_no_result_marks_tournament_dirty(client, db_session):
    tournament = _tournament(db_session)
    match = _ready_match(db_session, tournament.id, stage=models.LiveMatchStage.ROUND_ROBIN)
    headers = _headers(db_session)

    resp = client.post(f"{API}/matches/{match.id}/no-result", headers=headers)
    assert resp.status_code == 200, resp.text

    assert tournament.id in registry.store.list_dirty_tournaments()
