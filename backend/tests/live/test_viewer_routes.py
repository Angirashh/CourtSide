"""Tests for app/live/routes.py's viewer API (2.1.6): _build_snapshot, GET .../snapshot,
and the delta-flush loop's synchronous core (_flush_dirty_tournaments).

GET .../stream's actual SSE body is deliberately NOT exercised here beyond its 404 path.
Attempting to consume the real async generator through TestClient's httpx-based transport
hangs indefinitely (confirmed directly: even an explicit per-call httpx timeout doesn't
bound it, so this isn't a slow-but-finite call) -- the same reason the existing
routes_public.py::stream_tournament_events has no test coverage either. The route mirrors
that already-shipped route's exact subscribe/loop/unsubscribe shape, and its building blocks
(the broadcaster's subscribe/publish/unsubscribe, _build_snapshot, the flush loop's core) are
each tested directly instead.
"""
from app.db import models
from app.live import registry
from app.live.routes import _build_snapshot, _flush_dirty_tournaments
from app.live.state import LiveMatchState

API = "/api/v1/live"


def _tournament(db_session, status=models.TournamentStatus.IN_PROGRESS):
    tournament = models.Tournament(
        name="Viewer Routes Test", format=models.TournamentFormat.KNOCKOUT, status=status,
    )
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


# =====================================================================
# _build_snapshot
# =====================================================================
def test_build_snapshot_unknown_tournament_returns_none(db_session):
    assert _build_snapshot("does-not-exist", db_session) is None


def test_build_snapshot_empty_tournament(db_session):
    tournament = _tournament(db_session)
    snapshot = _build_snapshot(tournament.id, db_session)
    assert snapshot == {
        "type": "snapshot", "version": 0, "matches": [], "courts": [], "standings": [], "best_of": 3,
    }


def test_build_snapshot_includes_matches_and_courts(db_session):
    tournament = _tournament(db_session)
    court = models.Court(tournament_id=tournament.id, name="Court 1", hourly_rate=100)
    db_session.add(court)
    db_session.flush()
    p1 = _entry(db_session, tournament.id, "Asha")
    p2 = _entry(db_session, tournament.id, "Dev")
    match = _live_match(db_session, tournament.id, court_id=court.id, side1_entry1_id=p1.id, side2_entry1_id=p2.id)

    snapshot = _build_snapshot(tournament.id, db_session)
    assert snapshot["courts"] == [{"id": court.id, "name": "Court 1"}]
    assert len(snapshot["matches"]) == 1
    assert snapshot["matches"][0]["id"] == match.id
    assert snapshot["matches"][0]["side1"] == "Asha"


def test_build_snapshot_version_reflects_store(db_session):
    tournament = _tournament(db_session)
    match = _live_match(db_session, tournament.id)
    registry.store.upsert_match(LiveMatchState(id=match.id, tournament_id=tournament.id, status="SCHEDULED"))
    registry.store.get_tournament(tournament.id).version = 7

    snapshot = _build_snapshot(tournament.id, db_session)
    assert snapshot["version"] == 7


def test_build_snapshot_includes_team_tie_games_too(db_session):
    """Deliberate design choice (see this module's/routes.py's docstrings): the viewer API
    does not apply the operator API's tie_id IS NULL filter."""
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

    snapshot = _build_snapshot(tournament.id, db_session)
    assert [m["id"] for m in snapshot["matches"]] == [game.id]


# =====================================================================
# GET /live/tournaments/{id}/snapshot
# =====================================================================
def test_get_snapshot_happy_path(client, db_session):
    tournament = _tournament(db_session)
    _live_match(db_session, tournament.id)
    db_session.commit()

    resp = client.get(f"{API}/tournaments/{tournament.id}/snapshot")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["version"] == 0
    assert len(body["matches"]) == 1


def test_get_snapshot_unknown_tournament_404(client, db_session):
    resp = client.get(f"{API}/tournaments/does-not-exist/snapshot")
    assert resp.status_code == 404


def test_get_snapshot_requires_no_auth(client, db_session):
    """Spectator-facing, same as routes_public.py -- no Authorization header at all."""
    tournament = _tournament(db_session)
    db_session.commit()
    resp = client.get(f"{API}/tournaments/{tournament.id}/snapshot")
    assert resp.status_code == 200


# =====================================================================
# GET /live/tournaments/{id}/stream -- 404 path only, see module docstring
# =====================================================================
def test_stream_unknown_tournament_404(client, db_session):
    resp = client.get(f"{API}/tournaments/does-not-exist/stream")
    assert resp.status_code == 404


# =====================================================================
# _flush_dirty_tournaments (the 500ms flush loop's synchronous core)
# =====================================================================
class _RecordingBroadcaster:
    def __init__(self):
        self.published = []

    def publish(self, tournament_id, message):
        self.published.append((tournament_id, message))


def test_flush_dirty_tournaments_noop_when_nothing_dirty():
    broadcaster = _RecordingBroadcaster()
    _flush_dirty_tournaments(registry.store, broadcaster)
    assert broadcaster.published == []


def test_flush_dirty_tournaments_bumps_version_and_publishes_delta():
    state = LiveMatchState(id="M_1", tournament_id="T_1", status="IN_PROGRESS", s1=5, s2=3)
    registry.store.upsert_match(state)
    registry.store.mark_dirty("T_1", "M_1")
    broadcaster = _RecordingBroadcaster()

    _flush_dirty_tournaments(registry.store, broadcaster)

    assert len(broadcaster.published) == 1
    tournament_id, message = broadcaster.published[0]
    assert tournament_id == "T_1"
    assert message["type"] == "delta"
    assert message["version"] == 1
    assert message["matches"] == [state.to_delta_dict()]
    # Draining clears the dirty set -- a second flush with nothing newly marked publishes nothing.
    broadcaster.published.clear()
    _flush_dirty_tournaments(registry.store, broadcaster)
    assert broadcaster.published == []


def test_flush_dirty_tournaments_handles_multiple_tournaments_independently():
    registry.store.upsert_match(LiveMatchState(id="M_1", tournament_id="T_1", status="IN_PROGRESS"))
    registry.store.upsert_match(LiveMatchState(id="M_2", tournament_id="T_2", status="IN_PROGRESS"))
    registry.store.mark_dirty("T_1", "M_1")
    registry.store.mark_dirty("T_2", "M_2")
    broadcaster = _RecordingBroadcaster()

    _flush_dirty_tournaments(registry.store, broadcaster)

    published_tournaments = {tid for tid, _ in broadcaster.published}
    assert published_tournaments == {"T_1", "T_2"}
