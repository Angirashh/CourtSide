"""Operator invite/revoke and co-organiser add/remove, now backed by the merged
TournamentStaff table (was separate OperatorAssignment/TournamentCoOrganiser tables). No prior
test coverage existed for these endpoints before this rework -- added alongside the merge since
a significant rewrite with zero existing safety net is exactly when it's worth adding one.
"""
from app.core.security import create_access_token
from app.db import models

API = "/api/v1"


def _organiser_token(account_id: str) -> str:
    return create_access_token({"sub": account_id, "role": "ORGANISER"})


def _create_organiser(db_session, name="Owner", email="owner@example.com") -> models.Account:
    account = models.Account(name=name, email=email, role=models.UserRole.ORGANISER, is_approved=True)
    db_session.add(account)
    db_session.commit()
    return account


def _create_tournament(db_session, organiser_id: str) -> models.Tournament:
    tournament = models.Tournament(
        name="Test Open",
        format=models.TournamentFormat.KNOCKOUT,
        status=models.TournamentStatus.DRAFT,
        organiser_id=organiser_id,
    )
    db_session.add(tournament)
    db_session.commit()
    return tournament


def test_invite_operator_then_list_then_revoke(client, db_session):
    owner = _create_organiser(db_session)
    tournament = _create_tournament(db_session, owner.id)
    headers = {"Authorization": f"Bearer {_organiser_token(owner.id)}"}

    invite = client.post(
        f"{API}/auth/tournaments/{tournament.id}/operators/invite",
        json={"name": "Op One", "email": "op1@example.com"},
        headers=headers,
    )
    assert invite.status_code == 201, invite.text
    operator_id = invite.json()["operator_id"]

    listing = client.get(f"{API}/auth/tournaments/{tournament.id}/operators", headers=headers)
    assert listing.status_code == 200, listing.text
    [row] = listing.json()
    assert row["operator_id"] == operator_id
    assert row["is_revoked"] is False

    revoke = client.post(f"{API}/auth/tournaments/{tournament.id}/operators/{operator_id}/revoke", headers=headers)
    assert revoke.status_code == 200, revoke.text

    listing = client.get(f"{API}/auth/tournaments/{tournament.id}/operators", headers=headers)
    [row] = listing.json()
    assert row["is_revoked"] is True


def test_operator_login_fails_once_revoked(client, db_session):
    owner = _create_organiser(db_session)
    tournament = _create_tournament(db_session, owner.id)
    headers = {"Authorization": f"Bearer {_organiser_token(owner.id)}"}

    invite = client.post(
        f"{API}/auth/tournaments/{tournament.id}/operators/invite",
        json={"name": "Op One", "email": "op1@example.com"},
        headers=headers,
    )
    operator_id = invite.json()["operator_id"]

    login = client.post(
        f"{API}/auth/operator/login", json={"identifier": "op1@example.com", "tournament_id": tournament.id}
    )
    assert login.status_code == 200, login.text

    client.post(f"{API}/auth/tournaments/{tournament.id}/operators/{operator_id}/revoke", headers=headers)

    login = client.post(
        f"{API}/auth/operator/login", json={"identifier": "op1@example.com", "tournament_id": tournament.id}
    )
    assert login.status_code == 401


def test_re_inviting_revoked_operator_restores_access(client, db_session):
    owner = _create_organiser(db_session)
    tournament = _create_tournament(db_session, owner.id)
    headers = {"Authorization": f"Bearer {_organiser_token(owner.id)}"}

    invite = client.post(
        f"{API}/auth/tournaments/{tournament.id}/operators/invite",
        json={"name": "Op One", "email": "op1@example.com"},
        headers=headers,
    )
    operator_id = invite.json()["operator_id"]
    client.post(f"{API}/auth/tournaments/{tournament.id}/operators/{operator_id}/revoke", headers=headers)

    reinvite = client.post(
        f"{API}/auth/tournaments/{tournament.id}/operators/invite",
        json={"name": "Op One", "email": "op1@example.com"},
        headers=headers,
    )
    assert reinvite.status_code == 201, reinvite.text
    assert reinvite.json()["operator_id"] == operator_id

    listing = client.get(f"{API}/auth/tournaments/{tournament.id}/operators", headers=headers)
    [row] = listing.json()
    assert row["is_revoked"] is False


def test_add_list_and_remove_co_organiser(client, db_session):
    owner = _create_organiser(db_session, name="Owner", email="owner@example.com")
    co = _create_organiser(db_session, name="Co", email="co@example.com")
    tournament = _create_tournament(db_session, owner.id)
    owner_headers = {"Authorization": f"Bearer {_organiser_token(owner.id)}"}
    co_headers = {"Authorization": f"Bearer {_organiser_token(co.id)}"}

    add = client.post(
        f"{API}/auth/tournaments/{tournament.id}/co-organisers",
        json={"identifier": "co@example.com"},
        headers=owner_headers,
    )
    assert add.status_code == 201, add.text
    assert add.json()["organiser_id"] == co.id

    # Co-organiser now has owner-level access, per ensure_tournament_access.
    detail = client.get(f"{API}/tournaments/{tournament.id}", headers=co_headers)
    assert detail.status_code == 200, detail.text

    listing = client.get(f"{API}/auth/tournaments/{tournament.id}/co-organisers", headers=owner_headers)
    assert listing.status_code == 200, listing.text
    [row] = listing.json()
    assert row["organiser_id"] == co.id

    remove = client.delete(f"{API}/auth/tournaments/{tournament.id}/co-organisers/{co.id}", headers=owner_headers)
    assert remove.status_code == 200, remove.text

    # Access revoked now that the co-organiser row is gone.
    detail = client.get(f"{API}/tournaments/{tournament.id}", headers=co_headers)
    assert detail.status_code == 403
