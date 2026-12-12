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


def test_ending_individual_tournament_archives_matches(client, db_session):
    """Phase 2.0.3.6.2: POST /tournaments/{id}/end must move this tournament's LiveMatch rows
    into the Match archive table and delete the LiveMatch rows, so current_individual_matches
    (and everything built on it -- standings, podium, the public page) keeps working once the
    tournament is closed."""
    org = _organiser(db_session)
    headers = {"Authorization": f"Bearer {create_access_token({'sub': org.id, 'role': org.role.value})}"}

    tournament = models.Tournament(
        name="Knockout Cup", format=models.TournamentFormat.KNOCKOUT,
        tournament_type=models.TournamentType.INDIVIDUAL,
        status=models.TournamentStatus.IN_PROGRESS, organiser_id=org.id,
    )
    db_session.add(tournament)
    db_session.flush()

    a1 = models.Player(name="Asha")
    a2 = models.Player(name="Dev")
    db_session.add_all([a1, a2])
    db_session.flush()
    p1 = models.Entry(id=f"P_{uuid.uuid4().hex[:8]}", tournament_id=tournament.id, athlete_id=a1.id, name="Asha")
    p2 = models.Entry(id=f"P_{uuid.uuid4().hex[:8]}", tournament_id=tournament.id, athlete_id=a2.id, name="Dev")
    db_session.add_all([p1, p2])
    db_session.flush()

    match = models.LiveMatch(
        id=f"M_{uuid.uuid4().hex[:8]}", tournament_id=tournament.id,
        stage=models.LiveMatchStage.KNOCKOUT, round_num=1,
        side1_entry1_id=p1.id, side2_entry1_id=p2.id,
        status=models.LiveMatchStatus.COMPLETED, result_type=models.MatchResultType.NORMAL, winner_side=1,
        games=[{"g": 1, "s1": 21, "s2": 15, "winner": 1}, {"g": 2, "s1": 21, "s2": 18, "winner": 1}],
    )
    db_session.add(match)
    db_session.commit()

    resp = client.post(f"{API}/tournaments/{tournament.id}/end", headers=headers)
    assert resp.status_code == 200, resp.text

    assert db_session.query(models.LiveMatch).filter(models.LiveMatch.tournament_id == tournament.id).count() == 0
    archived = db_session.query(models.Match).filter(models.Match.id == match.id).first()
    assert archived is not None
    assert archived.winner_side == 1
    assert archived.side1_names == "Asha"
    assert archived.side2_names == "Dev"

    # The tournament detail route must still show this match correctly after archiving --
    # current_individual_matches has to find it in Match now that LiveMatch is empty.
    detail = client.get(f"{API}/tournaments/{tournament.id}", headers=headers)
    assert detail.status_code == 200, detail.text
    returned_match = next(m for m in detail.json()["matches"] if m["id"] == match.id)
    assert returned_match["status"] == "COMPLETED"
