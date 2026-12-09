"""Phase 2.1's live-scoring operator API. See docs/architecture.md S:6.2.

This sub-step (2.1.5a) covers the three non-decisive operator actions: viewing a match's
current state, starting it, and tapping points. The decisive actions --
`games/{n}/complete`, `walkover`, `no-result`, which write durably and trigger knockout/
group/Swiss progression -- are 2.1.5b, not yet built.

Scoped to individual matches only (`tie_id IS NULL`) for now, same exclusion
`routes_matches.py::list_tournament_matches` already applies when a `LiveMatch` query needs
to skip folded-in team-tie games. Team-tie games have their own, considerably richer
preconditions in `team_competition.py`/`routes_team_ties.py` (locked lineups, configured play
order, eligible-player checks) that this engine doesn't replicate yet -- deliberately deferred
rather than silently half-implemented; which of the two paths should own team-game scoring
long-term is an open question for a later sub-step, not decided here.
"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, ensure_tournament_access, get_db, require_operator_or_organiser
from app.db import models
from app.live import registry
from app.live.recovery import build_match_state, get_or_recover_match
from app.live.schemas import LiveMatchStateResponse, ScoreUpdatePayload, ScoreUpdateResponse, StartLiveMatchPayload

router = APIRouter(prefix="/live", tags=["Live Scoring"])


def _load_individual_match(match_id: str, db: Session) -> models.LiveMatch:
    match = db.query(models.LiveMatch).filter(
        models.LiveMatch.id == match_id, models.LiveMatch.tie_id.is_(None),
    ).first()
    if not match:
        raise HTTPException(status_code=404, detail="Match not found")
    return match


@router.get("/matches/{match_id}", response_model=LiveMatchStateResponse)
def get_live_match(
    match_id: str,
    current_user: CurrentUser = Depends(require_operator_or_organiser),
    db: Session = Depends(get_db),
):
    match = _load_individual_match(match_id, db)
    tournament = db.query(models.Tournament).filter(models.Tournament.id == match.tournament_id).first()
    ensure_tournament_access(tournament, current_user, db)

    state = get_or_recover_match(match_id, registry.store, db)
    return state.to_operator_dict()


@router.post("/matches/{match_id}/start", response_model=LiveMatchStateResponse)
def start_live_match(
    match_id: str,
    payload: StartLiveMatchPayload,
    current_user: CurrentUser = Depends(require_operator_or_organiser),
    db: Session = Depends(get_db),
):
    match = _load_individual_match(match_id, db)
    tournament = db.query(models.Tournament).filter(models.Tournament.id == match.tournament_id).first()
    ensure_tournament_access(tournament, current_user, db)

    # Same preconditions as the existing one-shot routes_matches.py::start_match -- both
    # write the same LiveMatch columns, so they need to agree on when starting is allowed.
    if match.is_bye:
        raise HTTPException(status_code=400, detail="Bye matches resolve automatically and cannot be started.")
    if match.is_completed:
        raise HTTPException(status_code=400, detail="Match has already been completed.")
    if match.status == models.LiveMatchStatus.IN_PROGRESS:
        raise HTTPException(status_code=400, detail="Match has already been started.")
    if match.side1_entry1_id is None or match.side2_entry1_id is None:
        raise HTTPException(status_code=400, detail="Both players must be finalized before this match can start.")

    match.status = models.LiveMatchStatus.IN_PROGRESS
    match.actual_start = datetime.utcnow()
    match.operator_id = current_user.id
    if payload.court_id is not None:
        match.court_id = payload.court_id
    db.commit()
    db.refresh(match)

    # Rebuild from the freshly-committed row and overwrite the cache unconditionally --
    # get_or_recover_match's "prefer the cache" policy would be wrong here, since an earlier
    # GET could have cached this match while it was still PENDING/SCHEDULED; a durable
    # mutation like this must win over that stale entry, not be shadowed by it. No prior
    # match_points can exist for a match reaching here (blocked from PENDING/SCHEDULED only
    # by the checks above), so latest_point=None's 1/0/0 defaults are always correct.
    state = build_match_state(match, latest_point=None)
    registry.store.upsert_match(state)
    return state.to_operator_dict()


@router.put("/matches/{match_id}/score", response_model=ScoreUpdateResponse)
def update_live_match_score(
    match_id: str,
    payload: ScoreUpdatePayload,
    current_user: CurrentUser = Depends(require_operator_or_organiser),
    db: Session = Depends(get_db),
):
    match = _load_individual_match(match_id, db)
    tournament = db.query(models.Tournament).filter(models.Tournament.id == match.tournament_id).first()
    ensure_tournament_access(tournament, current_user, db)

    state = get_or_recover_match(match_id, registry.store, db)
    if state.status != "IN_PROGRESS":
        raise HTTPException(status_code=400, detail="Start the match before recording points.")

    if payload.seq <= state.seq:
        return ScoreUpdateResponse(
            accepted=False, reason="stale", current_seq=state.seq, state=state.to_operator_dict(),
        )

    completed_games = len(match.games or [])
    if payload.game_no != completed_games + 1:
        raise HTTPException(
            status_code=422,
            detail=f"game_no must be {completed_games + 1}, the next game to be played.",
        )

    cap = (tournament.scoring or {}).get("cap", 30)
    if payload.s1 > cap or payload.s2 > cap:
        raise HTTPException(status_code=422, detail=f"A game's score cannot exceed the cap ({cap}).")

    # Ephemeral: memory + buffered point log only -- no DB write/commit for the match row
    # itself (architecture.md S:6.1). Durable completion is games/{n}/complete's job (2.1.5b).
    state.s1, state.s2, state.game_no, state.seq = payload.s1, payload.s2, payload.game_no, payload.seq
    registry.store.upsert_match(state)
    registry.store.mark_dirty(match.tournament_id, match.id)
    registry.point_buffer.enqueue(
        match_id=match.id, seq=payload.seq, game_no=payload.game_no,
        s1=payload.s1, s2=payload.s2, operator_id=current_user.id,
    )
    return ScoreUpdateResponse(accepted=True, seq=payload.seq)
