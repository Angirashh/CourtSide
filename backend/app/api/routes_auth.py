from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.api.dependencies import CurrentUser, ensure_tournament_access, get_current_user, get_db, require_organiser, require_superadmin
from app.core.security import create_access_token, generate_invite_code, hash_pin, verify_pin
from app.db import models
from app.schemas.auth import (
    CoOrganiserAddRequest,
    CoOrganiserResponse,
    OperatorCourtInfo,
    OperatorInviteRequest,
    OperatorInviteResponse,
    OperatorLogin,
    OperatorStatusResponse,
    OrganiserLogin,
    OrganiserSignup,
    OrganiserSignupResponse,
    PendingOrganiserResponse,
    TokenResponse,
    UserResponse,
)

router = APIRouter(prefix="/auth", tags=["Auth"])


def _find_user_by_identifier(identifier: str, role: models.UserRole, db: Session) -> models.Account:
    """
    Scoped to a single role: email/phone are now unique per role rather than globally (an
    organiser can also hold a separate PLAYER account on the same email), so an unscoped
    lookup could non-deterministically return the wrong one of two same-email rows instead of
    the ORGANISER/OPERATOR row the caller actually wants.
    """
    return db.query(models.Account).filter(
        or_(models.Account.email == identifier, models.Account.phone == identifier), models.Account.role == role
    ).first()


# =====================================================================
# ORGANISER SIGNUP / LOGIN
# =====================================================================
@router.post("/organiser/signup", response_model=OrganiserSignupResponse, status_code=status.HTTP_201_CREATED)
def organiser_signup(payload: OrganiserSignup, db: Session = Depends(get_db)):
    """
    Registers an organiser's request for an account, identified by email and/or phone and
    secured with a PIN. The account starts unapproved and can't log in until a superadmin
    approves it from the pending-requests queue, so no token is issued here.
    """
    existing = None
    if payload.email:
        existing = db.query(models.Account).filter(
            models.Account.email == payload.email, models.Account.role == models.UserRole.ORGANISER
        ).first()
    if not existing and payload.phone:
        existing = db.query(models.Account).filter(
            models.Account.phone == payload.phone, models.Account.role == models.UserRole.ORGANISER
        ).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An organiser account with this email/phone already exists.")

    user = models.Account(
        name=payload.name,
        email=payload.email,
        phone=payload.phone,
        role=models.UserRole.ORGANISER,
        pin_hash=hash_pin(payload.pin),
        is_approved=False,
    )
    db.add(user)
    db.commit()

    return OrganiserSignupResponse()


@router.post("/organiser/login", response_model=TokenResponse)
def organiser_login(payload: OrganiserLogin, db: Session = Depends(get_db)):
    user = _find_user_by_identifier(payload.identifier, models.UserRole.ORGANISER, db)
    if not user or not user.pin_hash or not verify_pin(payload.pin, user.pin_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials.")
    if not user.is_approved:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Your account is pending approval from the tournament admin.")

    token = create_access_token({"sub": user.id, "role": user.role.value})
    return TokenResponse(access_token=token, role=user.role, user=UserResponse.model_validate(user))


# =====================================================================
# ORGANISER APPROVAL QUEUE (SUPERADMIN ONLY)
# =====================================================================
@router.get("/organiser/pending", response_model=List[PendingOrganiserResponse])
def list_pending_organisers(
    current_user: CurrentUser = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    """Superadmin-only. Every organiser signup awaiting approval, oldest first."""
    return (
        db.query(models.Account)
        .filter(models.Account.role == models.UserRole.ORGANISER, models.Account.is_approved == False)
        .order_by(models.Account.created_at.asc())
        .all()
    )


@router.post("/organiser/{user_id}/approve", status_code=status.HTTP_200_OK)
def approve_organiser(
    user_id: str,
    current_user: CurrentUser = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    """Superadmin-only. Grants a pending organiser signup the ability to log in."""
    user = db.query(models.Account).filter(models.Account.id == user_id, models.Account.role == models.UserRole.ORGANISER).first()
    if not user:
        raise HTTPException(status_code=404, detail="No such organiser request.")
    user.is_approved = True
    db.commit()
    return {"message": "Organiser approved."}


@router.post("/organiser/{user_id}/reject", status_code=status.HTTP_200_OK)
def reject_organiser(
    user_id: str,
    current_user: CurrentUser = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    """
    Superadmin-only. Declines a pending organiser signup and removes the request. Safe to
    delete outright: a pending account owns no tournaments and was never able to log in.
    """
    user = db.query(models.Account).filter(
        models.Account.id == user_id, models.Account.role == models.UserRole.ORGANISER, models.Account.is_approved == False
    ).first()
    if not user:
        raise HTTPException(status_code=404, detail="No such organiser request.")
    db.delete(user)
    db.commit()
    return {"message": "Organiser request rejected."}


# =====================================================================
# OPERATOR INVITE / LOGIN
# =====================================================================
@router.post(
    "/tournaments/{tournament_id}/operators/invite",
    response_model=OperatorInviteResponse,
    status_code=status.HTTP_201_CREATED,
)
def invite_operator(
    tournament_id: str,
    payload: OperatorInviteRequest,
    current_user: CurrentUser = Depends(require_organiser),
    db: Session = Depends(get_db),
):
    """
    Organiser-only. Grants (or re-invites) someone as a court operator for this tournament,
    returning a one-time PIN they use to log in via /auth/operator/login.
    """
    tournament = db.query(models.Tournament).filter(models.Tournament.id == tournament_id).first()
    if not tournament:
        raise HTTPException(status_code=404, detail="Tournament not found")
    if tournament.organiser_id and tournament.organiser_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not own this tournament.")

    operator = None
    if payload.email:
        operator = db.query(models.Account).filter(
            models.Account.email == payload.email, models.Account.role == models.UserRole.OPERATOR
        ).first()
    if not operator and payload.phone:
        operator = db.query(models.Account).filter(
            models.Account.phone == payload.phone, models.Account.role == models.UserRole.OPERATOR
        ).first()

    if not operator:
        operator = models.Account(
            name=payload.name,
            email=payload.email,
            phone=payload.phone,
            role=models.UserRole.OPERATOR,
        )
        db.add(operator)
        db.flush()

    invite_code = generate_invite_code()
    staff_row = db.query(models.TournamentStaff).filter(
        models.TournamentStaff.account_id == operator.id,
        models.TournamentStaff.tournament_id == tournament_id,
    ).first()

    if staff_row and staff_row.role != models.TournamentStaffRole.OPERATOR:
        # Shouldn't happen in practice (operator accounts are role-locked at creation above),
        # but the composite (tournament_id, account_id) primary key only allows one role per
        # account per tournament, so a conflicting row needs a clear error rather than a
        # PK-violation crash on the insert below.
        raise HTTPException(status_code=400, detail=f"{operator.name} already has co-organiser access to this tournament.")

    if staff_row:
        staff_row.pin_hash = hash_pin(invite_code)
        staff_row.is_revoked = False
    else:
        staff_row = models.TournamentStaff(
            account_id=operator.id,
            tournament_id=tournament_id,
            role=models.TournamentStaffRole.OPERATOR,
            pin_hash=hash_pin(invite_code),
        )
        db.add(staff_row)

    db.commit()

    return OperatorInviteResponse(
        operator_id=operator.id,
        name=operator.name,
        tournament_id=tournament_id,
        invite_code=invite_code,
    )


@router.get(
    "/tournaments/{tournament_id}/operators",
    response_model=List[OperatorStatusResponse],
)
def list_tournament_operators(
    tournament_id: str,
    current_user: CurrentUser = Depends(require_organiser),
    db: Session = Depends(get_db),
):
    """Organiser-only. Every operator invited to this tournament, with live busy/idle status."""
    tournament = db.query(models.Tournament).filter(models.Tournament.id == tournament_id).first()
    if not tournament:
        raise HTTPException(status_code=404, detail="Tournament not found")
    if tournament.organiser_id and tournament.organiser_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not own this tournament.")

    assignments = (
        db.query(models.TournamentStaff)
        .options(joinedload(models.TournamentStaff.account))
        .filter(
            models.TournamentStaff.tournament_id == tournament_id,
            models.TournamentStaff.role == models.TournamentStaffRole.OPERATOR,
        )
        .order_by(models.TournamentStaff.created_at.desc())
        .all()
    )
    if not assignments:
        return []

    # Whichever match(es) are currently in progress on this tournament, keyed by the
    # operator who started them — that's how we tell "on Court 2" apart from "idle".
    # Phase 2.0.3 transition: a tournament's real individual matches live in LegacyMatch
    # (pre-cutover) or LiveMatch (post-cutover), never a mix -- checking only LegacyMatch
    # here would silently show every operator as idle on a LiveMatch-backed tournament.
    active_matches = (
        db.query(models.LegacyMatch)
        .options(joinedload(models.LegacyMatch.court))
        .filter(
            models.LegacyMatch.tournament_id == tournament_id,
            models.LegacyMatch.status == models.MatchStatus.IN_PROGRESS,
            models.LegacyMatch.operator_id.isnot(None),
        )
        .all()
    ) + (
        db.query(models.LiveMatch)
        .options(joinedload(models.LiveMatch.court))
        .filter(
            models.LiveMatch.tournament_id == tournament_id,
            models.LiveMatch.status == models.LiveMatchStatus.IN_PROGRESS,
            models.LiveMatch.operator_id.isnot(None),
        )
        .all()
    )
    busy_by_operator = {m.operator_id: m for m in active_matches}

    results = []
    for assignment in assignments:
        live_match = busy_by_operator.get(assignment.account_id)
        results.append(
            OperatorStatusResponse(
                operator_id=assignment.account_id,
                name=assignment.account.name,
                email=assignment.account.email,
                phone=assignment.account.phone,
                invited_at=assignment.created_at,
                is_revoked=assignment.is_revoked,
                is_busy=live_match is not None,
                current_court=(
                    OperatorCourtInfo(id=live_match.court.id, name=live_match.court.name)
                    if live_match and live_match.court else None
                ),
                current_match_id=live_match.id if live_match else None,
            )
        )
    return results


@router.post(
    "/tournaments/{tournament_id}/operators/{operator_id}/revoke",
    status_code=status.HTTP_200_OK,
)
def revoke_operator(
    tournament_id: str,
    operator_id: str,
    current_user: CurrentUser = Depends(require_organiser),
    db: Session = Depends(get_db),
):
    """Organiser-only. Immediately invalidates an operator's access to this tournament."""
    tournament = db.query(models.Tournament).filter(models.Tournament.id == tournament_id).first()
    if not tournament:
        raise HTTPException(status_code=404, detail="Tournament not found")
    if tournament.organiser_id and tournament.organiser_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not own this tournament.")

    assignment = db.query(models.TournamentStaff).filter(
        models.TournamentStaff.account_id == operator_id,
        models.TournamentStaff.tournament_id == tournament_id,
        models.TournamentStaff.role == models.TournamentStaffRole.OPERATOR,
    ).first()
    if not assignment:
        raise HTTPException(status_code=404, detail="No such operator assignment for this tournament.")

    assignment.is_revoked = True
    db.commit()
    return {"message": "Operator access revoked."}



# =====================================================================
# CO-ORGANISER MANAGEMENT
# =====================================================================
@router.get(
    "/tournaments/{tournament_id}/co-organisers",
    response_model=List[CoOrganiserResponse],
)
def list_co_organisers(
    tournament_id: str,
    current_user: CurrentUser = Depends(require_organiser),
    db: Session = Depends(get_db),
):
    """Anyone with access to this tournament (owner or co-organiser) can see who else has it."""
    tournament = db.query(models.Tournament).filter(models.Tournament.id == tournament_id).first()
    if not tournament:
        raise HTTPException(status_code=404, detail="Tournament not found")
    ensure_tournament_access(tournament, current_user, db)

    rows = (
        db.query(models.TournamentStaff)
        .options(joinedload(models.TournamentStaff.account))
        .filter(
            models.TournamentStaff.tournament_id == tournament_id,
            models.TournamentStaff.role == models.TournamentStaffRole.CO_ORGANISER,
        )
        .order_by(models.TournamentStaff.created_at.asc())
        .all()
    )
    return [
        CoOrganiserResponse(
            organiser_id=row.account_id,
            name=row.account.name,
            email=row.account.email,
            phone=row.account.phone,
            added_at=row.created_at,
        )
        for row in rows
    ]


@router.post(
    "/tournaments/{tournament_id}/co-organisers",
    response_model=CoOrganiserResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_co_organiser(
    tournament_id: str,
    payload: CoOrganiserAddRequest,
    current_user: CurrentUser = Depends(require_organiser),
    db: Session = Depends(get_db),
):
    """
    Grants an existing, approved organiser account the same standing as the tournament's
    owner — full fixtures/roster/schedule/operator access. Unlike operators, co-organisers
    already have their own login, so this is a lookup + grant, not a PIN issuance.
    """
    tournament = db.query(models.Tournament).filter(models.Tournament.id == tournament_id).first()
    if not tournament:
        raise HTTPException(status_code=404, detail="Tournament not found")
    ensure_tournament_access(tournament, current_user, db)

    target = _find_user_by_identifier(payload.identifier, models.UserRole.ORGANISER, db)
    if not target:
        raise HTTPException(status_code=404, detail="No organiser account found with that email/phone.")
    if not target.is_approved:
        raise HTTPException(status_code=400, detail=f"{target.name}'s organiser account is still pending approval.")
    if target.id == tournament.organiser_id or target.id == current_user.id:
        raise HTTPException(status_code=400, detail=f"{target.name} already has access to this tournament.")

    existing = db.query(models.TournamentStaff).filter(
        models.TournamentStaff.tournament_id == tournament_id,
        models.TournamentStaff.account_id == target.id,
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail=f"{target.name} already has access to this tournament.")

    row = models.TournamentStaff(
        tournament_id=tournament_id, account_id=target.id, role=models.TournamentStaffRole.CO_ORGANISER
    )
    db.add(row)
    db.commit()

    return CoOrganiserResponse(
        organiser_id=target.id, name=target.name, email=target.email, phone=target.phone, added_at=row.created_at
    )


@router.delete(
    "/tournaments/{tournament_id}/co-organisers/{organiser_id}",
    status_code=status.HTTP_200_OK,
)
def remove_co_organiser(
    tournament_id: str,
    organiser_id: str,
    current_user: CurrentUser = Depends(require_organiser),
    db: Session = Depends(get_db),
):
    """Anyone with access to this tournament can remove a co-organiser (including themselves)."""
    tournament = db.query(models.Tournament).filter(models.Tournament.id == tournament_id).first()
    if not tournament:
        raise HTTPException(status_code=404, detail="Tournament not found")
    ensure_tournament_access(tournament, current_user, db)

    row = db.query(models.TournamentStaff).filter(
        models.TournamentStaff.tournament_id == tournament_id,
        models.TournamentStaff.account_id == organiser_id,
        models.TournamentStaff.role == models.TournamentStaffRole.CO_ORGANISER,
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="No such co-organiser for this tournament.")
    db.delete(row)
    db.commit()
    return {"message": "Co-organiser access removed."}


@router.post("/operator/login", response_model=TokenResponse)
def operator_login(payload: OperatorLogin, db: Session = Depends(get_db)):
    operator = _find_user_by_identifier(payload.identifier, models.UserRole.OPERATOR, db)
    if not operator:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials.")

    assignment = db.query(models.TournamentStaff).filter(
        models.TournamentStaff.account_id == operator.id,
        models.TournamentStaff.tournament_id == payload.tournament_id,
        models.TournamentStaff.role == models.TournamentStaffRole.OPERATOR,
        models.TournamentStaff.is_revoked == False,
    ).first()
    # PIN check disabled for now — email/phone + tournament ID is enough to log in while we're
    # small. Re-enable this line once invite PINs are emailed directly to operators (see
    # OperatorLogin.pin and generate_invite_code) instead of being relayed by the organiser.
    # if not assignment or not verify_pin(payload.pin, assignment.pin_hash):
    if not assignment:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials.")

    token = create_access_token({
        "sub": operator.id,
        "role": operator.role.value,
        "tournament_id": payload.tournament_id,
    })
    return TokenResponse(
        access_token=token,
        role=operator.role,
        user=UserResponse.model_validate(operator),
        tournament_id=payload.tournament_id,
    )


# =====================================================================
# CURRENT SESSION
# =====================================================================
@router.get("/me", response_model=UserResponse)
def read_current_user(current_user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    user = db.query(models.Account).filter(models.Account.id == current_user.id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user
