from datetime import datetime, timezone

import pytest

from app.db import models
from app.live.recovery import rebuild_state_on_startup
from app.live.store import InMemoryLiveStore


def _tournament(db_session, status=models.TournamentStatus.IN_PROGRESS):
    tournament = models.Tournament(
        name="Recovery Test", format=models.TournamentFormat.KNOCKOUT, status=status,
    )
    db_session.add(tournament)
    db_session.flush()
    return tournament


def _court(db_session, tournament_id, name="Court 1"):
    court = models.Court(tournament_id=tournament_id, name=name, hourly_rate=100)
    db_session.add(court)
    db_session.flush()
    return court


def _entry(db_session, tournament_id, name):
    entry = models.Entry(tournament_id=tournament_id, name=name)
    db_session.add(entry)
    db_session.flush()
    return entry


def _live_match(db_session, tournament_id, **kwargs):
    kwargs.setdefault("stage", models.LiveMatchStage.KNOCKOUT)
    kwargs.setdefault("round_num", 1)
    kwargs.setdefault("status", models.LiveMatchStatus.IN_PROGRESS)
    match = models.LiveMatch(tournament_id=tournament_id, **kwargs)
    db_session.add(match)
    db_session.flush()
    return match


def _point(db_session, match_id, seq, game_no, s1, s2):
    point = models.MatchPoint(
        match_id=match_id, seq=seq, game_no=game_no, s1=s1, s2=s2,
        recorded_at=datetime.now(timezone.utc),
    )
    db_session.add(point)
    db_session.flush()
    return point


@pytest.fixture
def store():
    return InMemoryLiveStore()


def test_no_in_progress_tournaments_recovers_nothing(db_session, store):
    _tournament(db_session, status=models.TournamentStatus.SCHEDULING)
    assert rebuild_state_on_startup(store, db_session) == 0
    assert store.list_dirty_tournaments() == []


def test_matches_from_a_non_in_progress_tournament_are_not_recovered(db_session, store):
    tournament = _tournament(db_session, status=models.TournamentStatus.COMPLETED)
    court = _court(db_session, tournament.id)
    _live_match(db_session, tournament.id, court_id=court.id)

    assert rebuild_state_on_startup(store, db_session) == 0
    assert store.get_tournament(tournament.id) is None


def test_match_with_no_points_recovers_as_zero_zero_game_one(db_session, store):
    tournament = _tournament(db_session)
    court = _court(db_session, tournament.id)
    p1 = _entry(db_session, tournament.id, "Asha")
    p2 = _entry(db_session, tournament.id, "Dev")
    match = _live_match(
        db_session, tournament.id, court_id=court.id,
        side1_entry1_id=p1.id, side2_entry1_id=p2.id,
    )

    recovered = rebuild_state_on_startup(store, db_session)
    assert recovered == 1

    state = store.get_match(match.id)
    assert state is not None
    assert state.status == "IN_PROGRESS"
    assert state.court_name == "Court 1"
    assert state.side1_name == "Asha"
    assert state.side2_name == "Dev"
    assert (state.game_no, state.s1, state.s2, state.seq) == (1, 0, 0, 0)
    assert state.games == []


def test_match_with_points_recovers_the_highest_seq_one(db_session, store):
    tournament = _tournament(db_session)
    match = _live_match(db_session, tournament.id, side1_source="TBD_A", side2_source="TBD_B")
    _point(db_session, match.id, seq=1, game_no=1, s1=1, s2=0)
    _point(db_session, match.id, seq=2, game_no=1, s1=2, s2=0)
    _point(db_session, match.id, seq=3, game_no=1, s1=2, s2=1)

    rebuild_state_on_startup(store, db_session)
    state = store.get_match(match.id)
    assert (state.game_no, state.s1, state.s2, state.seq) == (1, 2, 1, 3)


def test_unresolved_side_falls_back_to_source_string(db_session, store):
    tournament = _tournament(db_session)
    match = _live_match(db_session, tournament.id, side1_source="TBD_R1_M1_Win", side2_source=None)

    rebuild_state_on_startup(store, db_session)
    state = store.get_match(match.id)
    assert state.side1_name == "TBD_R1_M1_Win"
    assert state.side2_name == "TBD"


def test_doubles_pair_joined_with_slash(db_session, store):
    tournament = _tournament(db_session)
    a1 = _entry(db_session, tournament.id, "Asha")
    a2 = _entry(db_session, tournament.id, "Priya")
    b1 = _entry(db_session, tournament.id, "Dev")
    b2 = _entry(db_session, tournament.id, "Kabir")
    match = _live_match(
        db_session, tournament.id, match_type=models.MatchType.DOUBLES,
        side1_entry1_id=a1.id, side1_entry2_id=a2.id,
        side2_entry1_id=b1.id, side2_entry2_id=b2.id,
    )

    rebuild_state_on_startup(store, db_session)
    state = store.get_match(match.id)
    assert state.side1_name == "Asha / Priya"
    assert state.side2_name == "Dev / Kabir"


def test_team_tie_game_recovered_like_any_other_live_match(db_session, store):
    tournament = _tournament(db_session)
    team1 = models.TournamentTeam(tournament_id=tournament.id, name="Team A")
    team2 = models.TournamentTeam(tournament_id=tournament.id, name="Team B")
    db_session.add_all([team1, team2])
    db_session.flush()
    tie = models.TeamTie(
        tournament_id=tournament.id, stage=models.MatchStage.KNOCKOUT, round_num=1,
        team1_id=team1.id, team2_id=team2.id,
    )
    db_session.add(tie)
    db_session.flush()
    p1 = _entry(db_session, tournament.id, "Asha")
    p2 = _entry(db_session, tournament.id, "Dev")
    game = _live_match(
        db_session, tournament.id, tie_id=tie.id, order_in_tie=1,
        match_type=models.MatchType.SINGLES, stage=models.LiveMatchStage.FRIENDLY,
        side1_entry1_id=p1.id, side2_entry1_id=p2.id,
    )

    recovered = rebuild_state_on_startup(store, db_session)
    assert recovered == 1
    state = store.get_match(game.id)
    assert state.side1_name == "Asha"
    assert state.side2_name == "Dev"


def test_recovers_matches_across_multiple_in_progress_tournaments(db_session, store):
    t1 = _tournament(db_session)
    t2 = _tournament(db_session)
    m1 = _live_match(db_session, t1.id)
    m2 = _live_match(db_session, t2.id)

    recovered = rebuild_state_on_startup(store, db_session)
    assert recovered == 2
    assert store.get_match(m1.id) is not None
    assert store.get_match(m2.id) is not None
    assert store.get_tournament(t1.id) is not None
    assert store.get_tournament(t2.id) is not None


def test_completed_games_list_is_carried_over_from_live_match(db_session, store):
    tournament = _tournament(db_session)
    games = [{"g": 1, "s1": 21, "s2": 18, "winner": 1}]
    match = _live_match(db_session, tournament.id, games=games)

    rebuild_state_on_startup(store, db_session)
    state = store.get_match(match.id)
    assert state.games == games


def test_recovery_does_not_crash_on_sqlite(store):
    """DISTINCT ON isn't valid SQLite syntax at all -- a real IN_PROGRESS tournament's
    LiveMatch rows make match_ids non-empty regardless of whether match_points has any rows,
    so this must degrade gracefully (recovers at the 1/0/0/seq=0 defaults) rather than raise,
    the same philosophy as live_updates.notify_tournament_changed's own SQLite no-op."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session as SQLAlchemySession

    engine = create_engine("sqlite:///:memory:")
    models.Base.metadata.create_all(engine)
    sqlite_db = SQLAlchemySession(engine)

    tournament = models.Tournament(
        name="SQLite Recovery Test", format=models.TournamentFormat.KNOCKOUT,
        status=models.TournamentStatus.IN_PROGRESS,
    )
    sqlite_db.add(tournament)
    sqlite_db.flush()
    p1 = models.Entry(tournament_id=tournament.id, name="Asha")
    p2 = models.Entry(tournament_id=tournament.id, name="Dev")
    sqlite_db.add_all([p1, p2])
    sqlite_db.flush()
    match = models.LiveMatch(
        tournament_id=tournament.id, stage=models.LiveMatchStage.KNOCKOUT, round_num=1,
        status=models.LiveMatchStatus.IN_PROGRESS, side1_entry1_id=p1.id, side2_entry1_id=p2.id,
    )
    sqlite_db.add(match)
    sqlite_db.commit()

    recovered = rebuild_state_on_startup(store, sqlite_db)
    assert recovered == 1
    state = store.get_match(match.id)
    assert (state.game_no, state.s1, state.s2, state.seq) == (1, 0, 0, 0)
    sqlite_db.close()
