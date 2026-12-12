import uuid

from app.core.security import create_access_token
from app.db import models

API = "/api/v1"


def _organiser(db_session):
    organiser = models.Account(
        name="Org", email=f"org-{uuid.uuid4().hex[:8]}@example.com", role=models.UserRole.ORGANISER,
        pin_hash="x", is_approved=True,
    )
    db_session.add(organiser)
    db_session.commit()
    db_session.refresh(organiser)
    return organiser


def test_end_team_tournament_updates_career_stats_and_read_models(client, db_session):
    """Phase 3.1 regression: before this, end_tournament never updated career stats for a
    TEAM tournament at all (confirmed: only the INDIVIDUAL branch called anything)."""
    org = _organiser(db_session)
    headers = {"Authorization": f"Bearer {create_access_token({'sub': org.id, 'role': org.role.value})}"}

    tournament = models.Tournament(
        name="Club Cup", format=models.TournamentFormat.KNOCKOUT,
        tournament_type=models.TournamentType.TEAM,
        status=models.TournamentStatus.IN_PROGRESS, organiser_id=org.id,
    )
    db_session.add(tournament)
    db_session.flush()

    team1 = models.TournamentTeam(tournament_id=tournament.id, name="Team A")
    team2 = models.TournamentTeam(tournament_id=tournament.id, name="Team B")
    db_session.add_all([team1, team2])
    db_session.flush()

    a1 = models.Player(name="Asha")
    a2 = models.Player(name="Dev")
    db_session.add_all([a1, a2])
    db_session.flush()
    p1 = models.Entry(id=f"P_{uuid.uuid4().hex[:8]}", tournament_id=tournament.id, athlete_id=a1.id, name="Asha", team_id=team1.id)
    p2 = models.Entry(id=f"P_{uuid.uuid4().hex[:8]}", tournament_id=tournament.id, athlete_id=a2.id, name="Dev", team_id=team2.id)
    db_session.add_all([p1, p2])
    db_session.flush()

    tie = models.TeamTie(
        tournament_id=tournament.id, stage=models.MatchStage.KNOCKOUT, round_num=1,
        team1_id=team1.id, team2_id=team2.id, winner_team_id=team1.id, is_completed=True,
    )
    db_session.add(tie)
    db_session.flush()
    game = models.LiveMatch(
        id=f"M_{uuid.uuid4().hex[:8]}", tournament_id=tournament.id, tie_id=tie.id, order_in_tie=1,
        stage=models.LiveMatchStage.FRIENDLY, round_num=1,
        side1_entry1_id=p1.id, side2_entry1_id=p2.id,
        status=models.LiveMatchStatus.COMPLETED, result_type=models.MatchResultType.NORMAL, winner_side=1,
        games=[{"g": 1, "s1": 21, "s2": 15, "winner": 1}, {"g": 2, "s1": 21, "s2": 18, "winner": 1}],
    )
    db_session.add(game)
    db_session.commit()

    resp = client.post(f"{API}/tournaments/{tournament.id}/end", headers=headers)
    assert resp.status_code == 200, resp.text

    db_session.refresh(a1)
    db_session.refresh(a2)
    assert a1.matches_played == 1
    assert a1.matches_won == 1
    assert a1.tournaments_played == 1
    assert a2.matches_played == 1
    assert a2.matches_lost == 1

    profile = db_session.query(models.PlayerProfile).filter(models.PlayerProfile.player_id == a1.id).first()
    assert profile is not None
    assert profile.titles == 1

    summary = db_session.query(models.TournamentSummary).filter(models.TournamentSummary.tournament_id == tournament.id).first()
    assert summary is not None

    # Phase 2.0.3.6.2: end_tournament now archives this tournament's LiveMatch rows (including
    # team-tie games) into Match and deletes the LiveMatch rows.
    assert db_session.query(models.LiveMatch).filter(models.LiveMatch.tournament_id == tournament.id).count() == 0
    archived_game = db_session.query(models.Match).filter(models.Match.tie_id == tie.id).first()
    assert archived_game is not None
    assert archived_game.winner_side == 1
    assert archived_game.side1_names == "Asha"
