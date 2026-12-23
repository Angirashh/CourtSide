"""End-to-end integration test for Phase 2.1's live-scoring engine, exercising every piece
together the way main.py's lifespan (2.1.7) wires them in production: startup recovery, the
operator API, the 500ms delta-flush loop, the buffered point log, and progression -- as
opposed to each sub-step's own tests, which necessarily exercise one piece at a time.

Does NOT invoke app.main.lifespan itself: that function's recovery step binds its DB session
to settings.DATABASE_URL (the real Supabase DB, via SessionLocal), and conftest.py's own
TEST_DATABASE_URL docstring is explicit that tests must never run against that connection
string. Runs the same functions lifespan calls (rebuild_state_on_startup,
_flush_dirty_tournaments, point_buffer.flush), but against db_session/registry like every
other test in this package, which is what actually matters here: the engine's logic working
together is a different question from whether main.py's wiring calls the right functions in
the right order (that wiring was verified once this session with a real
`with TestClient(app) as client:` lifespan cycle against the real DB -- read-only, see
PLAN.md's note for 2.1.7 -- and is thin enough glue that it doesn't need its own repeated
automated test, consistent with how live_listener.run_listener's own lifespan wiring never
has either).
"""
from app.core.security import create_access_token
from app.db import models
from app.live import registry
from app.live.recovery import rebuild_state_on_startup
from app.live.routes import _flush_dirty_tournaments

API = "/api/v1/live"


def _organiser_token(db_session):
    organiser = models.Account(
        name="Org", email="org-e2e-live@example.com", role=models.UserRole.ORGANISER,
        pin_hash="x", is_approved=True,
    )
    db_session.add(organiser)
    db_session.commit()
    return create_access_token({"sub": organiser.id, "role": organiser.role.value})


def test_full_live_scoring_flow_end_to_end(client, db_session):
    # A tournament already mid-match, as if the server is restarting -- a KO_R1_M1 that
    # feeds a real downstream knockout slot, so progression has something to resolve later.
    tournament = models.Tournament(
        name="E2E Live Scoring", format=models.TournamentFormat.KNOCKOUT,
        status=models.TournamentStatus.IN_PROGRESS,
        scoring={"points_to_win": 21, "win_by": 2, "cap": 30, "best_of": 1},
    )
    db_session.add(tournament)
    db_session.flush()
    p1 = models.Entry(tournament_id=tournament.id, name="Asha")
    p2 = models.Entry(tournament_id=tournament.id, name="Dev")
    db_session.add_all([p1, p2])
    db_session.flush()
    match = models.LiveMatch(
        id="KO_R1_M1", tournament_id=tournament.id, stage=models.LiveMatchStage.KNOCKOUT,
        round_num=1, status=models.LiveMatchStatus.SCHEDULED,
        side1_entry1_id=p1.id, side2_entry1_id=p2.id,
    )
    downstream = models.LiveMatch(
        tournament_id=tournament.id, stage=models.LiveMatchStage.KNOCKOUT, round_num=2,
        status=models.LiveMatchStatus.PENDING, side1_source="TBD_R1_M1_Win", side2_source="TBD_Seed_1",
    )
    db_session.add_all([match, downstream])
    db_session.commit()

    # 1. Startup recovery (the same call main.py's lifespan makes) finds both rows.
    recovered = rebuild_state_on_startup(registry.store, db_session)
    assert recovered == 2

    headers = {"Authorization": f"Bearer {_organiser_token(db_session)}"}

    # 2. A viewer subscribes before anything happens, same as a spectator opening the live
    # page right as the match is about to start.
    viewer_queue = registry.broadcaster.subscribe(tournament.id)

    # 3. Operator starts the match and taps two points.
    resp = client.post(f"{API}/matches/{match.id}/start", json={}, headers=headers)
    assert resp.status_code == 200, resp.text
    client.put(f"{API}/matches/{match.id}/score", json={"seq": 1, "game_no": 1, "s1": 5, "s2": 3}, headers=headers)
    client.put(f"{API}/matches/{match.id}/score", json={"seq": 2, "game_no": 1, "s1": 10, "s2": 7}, headers=headers)

    # 4. The 500ms flush loop's synchronous core (run once here, not waiting the real
    # interval) picks up the dirty match and broadcasts a delta to the subscribed viewer.
    _flush_dirty_tournaments(registry.store, registry.broadcaster)
    assert viewer_queue.qsize() == 1
    delta = viewer_queue.get_nowait()
    assert delta["type"] == "delta"
    assert delta["matches"][0]["s1"] == 10 and delta["matches"][0]["s2"] == 7

    # 5. Operator completes the only game (best_of=1), which decides the match outright.
    resp = client.post(
        f"{API}/matches/{match.id}/games/1/complete", json={"seq": 3, "s1": 21, "s2": 15}, headers=headers,
    )
    assert resp.status_code == 200, resp.text

    # 6. Progression fired for real: the downstream knockout slot is resolved.
    db_session.refresh(downstream)
    assert downstream.side1_entry1_id == p1.id
    assert downstream.side1_source is None

    # 7. A manual point-buffer flush (not waiting the real 5s) durably persists the two
    # ephemeral taps from step 3 -- the completing point from step 5 was already written
    # directly, in the same transaction as the match completion.
    registry.point_buffer.flush(db=db_session)
    points = db_session.query(models.MatchPoint).filter(models.MatchPoint.match_id == match.id).order_by(models.MatchPoint.seq).all()
    assert [p.seq for p in points] == [1, 2, 3]

    # 8. A fresh viewer's snapshot (e.g. reconnecting after all of this) reflects the final
    # state correctly.
    snapshot = client.get(f"{API}/tournaments/{tournament.id}/snapshot").json()
    completed = next(m for m in snapshot["matches"] if m["id"] == match.id)
    assert completed["status"] == "COMPLETED"
    assert completed["games"] == [{"g": 1, "s1": 21, "s2": 15, "winner": 1}]
