import uuid
from datetime import datetime, timezone

from app.db import models
from app.services.match_archive import archive_tournament_matches


def _tournament(db_session, tournament_type=models.TournamentType.INDIVIDUAL):
    t = models.Tournament(name="Archive Test", format=models.TournamentFormat.KNOCKOUT, tournament_type=tournament_type)
    db_session.add(t)
    db_session.flush()
    return t


def _entry(db_session, tournament_id, name):
    e = models.Entry(tournament_id=tournament_id, name=name)
    db_session.add(e)
    db_session.flush()
    return e


def _court(db_session, tournament_id, name="Court 1"):
    c = models.Court(tournament_id=tournament_id, name=name)
    db_session.add(c)
    db_session.flush()
    return c


def test_archives_individual_match_and_deletes_live_row(db_session):
    t = _tournament(db_session)
    p1 = _entry(db_session, t.id, "Asha")
    p2 = _entry(db_session, t.id, "Dev")
    court = _court(db_session, t.id)
    match = models.LiveMatch(
        id="M_archive1", tournament_id=t.id, stage=models.LiveMatchStage.KNOCKOUT, round_num=1,
        side1_entry1_id=p1.id, side2_entry1_id=p2.id, status=models.LiveMatchStatus.COMPLETED,
        result_type=models.MatchResultType.NORMAL, winner_side=1, court_id=court.id,
        games=[{"g": 1, "s1": 21, "s2": 15, "winner": 1}],
        actual_end=datetime.now(timezone.utc),
    )
    db_session.add(match)
    db_session.commit()

    archive_tournament_matches(t.id, db_session)
    db_session.commit()

    assert db_session.query(models.LiveMatch).filter(models.LiveMatch.id == "M_archive1").first() is None
    archived = db_session.query(models.Match).filter(models.Match.id == "M_archive1").first()
    assert archived is not None
    assert archived.side1_names == "Asha"
    assert archived.side2_names == "Dev"
    assert archived.court_name == "Court 1"
    assert archived.winner_side == 1
    assert archived.games == [{"g": 1, "s1": 21, "s2": 15, "winner": 1}]


def test_archives_team_tie_game_preserving_tie_id(db_session):
    t = _tournament(db_session, tournament_type=models.TournamentType.TEAM)
    team1 = models.TournamentTeam(tournament_id=t.id, name="Team A")
    team2 = models.TournamentTeam(tournament_id=t.id, name="Team B")
    db_session.add_all([team1, team2])
    db_session.flush()
    p1 = _entry(db_session, t.id, "Asha")
    p2 = _entry(db_session, t.id, "Dev")
    tie = models.TeamTie(
        tournament_id=t.id, stage=models.MatchStage.KNOCKOUT, round_num=1,
        team1_id=team1.id, team2_id=team2.id, winner_team_id=team1.id, is_completed=True,
    )
    db_session.add(tie)
    db_session.flush()
    game = models.LiveMatch(
        id="M_tiegame1", tournament_id=t.id, tie_id=tie.id, order_in_tie=1,
        stage=models.LiveMatchStage.FRIENDLY, round_num=1, side1_entry1_id=p1.id, side2_entry1_id=p2.id,
        status=models.LiveMatchStatus.COMPLETED, result_type=models.MatchResultType.NORMAL, winner_side=1,
        games=[{"g": 1, "s1": 21, "s2": 15, "winner": 1}],
        actual_end=datetime.now(timezone.utc),
    )
    db_session.add(game)
    db_session.commit()

    archive_tournament_matches(t.id, db_session)
    db_session.commit()

    assert db_session.query(models.LiveMatch).filter(models.LiveMatch.id == "M_tiegame1").first() is None
    archived = db_session.query(models.Match).filter(models.Match.id == "M_tiegame1").first()
    assert archived is not None
    assert archived.tie_id == tie.id


def test_no_op_when_nothing_to_archive(db_session):
    t = _tournament(db_session)
    archive_tournament_matches(t.id, db_session)
    db_session.commit()
    assert db_session.query(models.Match).filter(models.Match.tournament_id == t.id).count() == 0
