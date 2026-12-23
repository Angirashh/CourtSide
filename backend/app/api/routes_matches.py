from datetime import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, ensure_tournament_access, get_db, require_operator_or_organiser
from app.db import models
from app.live import registry
from app.live.recovery import build_match_state
from app.schemas.match import MatchResponse, MatchScoreSubmission
from app.services.live_updates import notify_tournament_changed
from app.services.match_progression import finalize_match_result, mark_match_no_result, scores_to_games

router = APIRouter(tags=["Matches"])


def _resync_live_store(match: models.LiveMatch) -> None:
    """Every mutation below writes straight to `LiveMatch` via this older one-shot API, but
    `app/live/routes.py::get_live_match` prefers whatever's already in the in-memory
    `registry.store` over the database (see `get_or_recover_match`'s docstring) -- if an
    earlier GET cached this match while e.g. still SCHEDULED, that stale entry shadows this
    commit forever, not just until some TTL. `start_live_match` already overwrites the cache
    unconditionally for the same reason; this mirrors that for the sibling one-shot routes so
    the live-scoring page doesn't keep showing pre-mutation state after an operator starts or
    scores a match through this API instead of the point-by-point one."""
    state = build_match_state(match, latest_point=None)
    registry.store.upsert_match(state)
    registry.store.mark_dirty(match.tournament_id, match.id)


# =====================================================================
# QUERY MATCHES
# =====================================================================
@router.get("/tournaments/{tournament_id}/matches", response_model=List[MatchResponse])
def list_tournament_matches(
    tournament_id: str,
    stage: Optional[models.MatchStage] = None,
    round_num: Optional[int] = None,
    court_id: Optional[str] = None,
    is_completed: Optional[bool] = None,
    match_status: Optional[models.MatchStatus] = None,
    current_user: CurrentUser = Depends(require_operator_or_organiser),
    db: Session = Depends(get_db)
):
    """
    Retrieves tournament matches with optional filtering by stage, round, court, or status.
    Used by court operators and referee scoreboards.
    """
    tournament = db.query(models.Tournament).filter(models.Tournament.id == tournament_id).first()
    if not tournament:
        raise HTTPException(status_code=404, detail="Tournament not found")
    ensure_tournament_access(tournament, current_user, db)

    # Individual (non-team) matches only -- tie_id is None -- same scoping used everywhere
    # else a LiveMatch query needs to exclude folded-in team-tie games.
    query = db.query(models.LiveMatch).filter(
        models.LiveMatch.tournament_id == tournament_id,
        models.LiveMatch.tie_id.is_(None),
    )

    # stage/match_status stay typed as the request-facing MatchStage/MatchStatus (5/3 values,
    # what a client can actually ask for) -- re-wrapped as the LiveMatchStage/LiveMatchStatus
    # the column actually holds, via .value, since every old value is a valid new one too.
    if stage:
        query = query.filter(models.LiveMatch.stage == models.LiveMatchStage(stage.value))
    if round_num is not None:
        query = query.filter(models.LiveMatch.round_num == round_num)
    if court_id:
        query = query.filter(models.LiveMatch.court_id == court_id)
    if is_completed is not None:
        completed = models.LiveMatchStatus.COMPLETED
        query = query.filter(models.LiveMatch.status == completed if is_completed else models.LiveMatch.status != completed)
    if match_status is not None:
        query = query.filter(models.LiveMatch.status == models.LiveMatchStatus(match_status.value))

    return query.order_by(models.LiveMatch.scheduled_start.asc().nullslast(), models.LiveMatch.id.asc()).all()


@router.get("/matches/{match_id}", response_model=MatchResponse)
def get_match(
    match_id: str,
    current_user: CurrentUser = Depends(require_operator_or_organiser),
    db: Session = Depends(get_db),
):
    """Fetches details for a single match."""
    match = db.query(models.LiveMatch).filter(models.LiveMatch.id == match_id).first()
    if not match:
        raise HTTPException(status_code=404, detail="Match not found")

    tournament = db.query(models.Tournament).filter(models.Tournament.id == match.tournament_id).first()
    ensure_tournament_access(tournament, current_user, db)
    return match


# =====================================================================
# START MATCH
# =====================================================================
@router.post("/matches/{match_id}/start", response_model=MatchResponse)
def start_match(
    match_id: str,
    current_user: CurrentUser = Depends(require_operator_or_organiser),
    db: Session = Depends(get_db),
):
    """Marks a match as underway on its assigned court."""
    match = db.query(models.LiveMatch).filter(models.LiveMatch.id == match_id).first()
    if not match:
        raise HTTPException(status_code=404, detail="Match not found")

    tournament = db.query(models.Tournament).filter(models.Tournament.id == match.tournament_id).first()
    ensure_tournament_access(tournament, current_user, db)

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
    notify_tournament_changed(db, match.tournament_id)
    db.commit()
    db.refresh(match)
    _resync_live_store(match)
    return match


def _ensure_scores_favor_winner(
    payload: MatchScoreSubmission,
    match: models.LiveMatch,
    best_of: int = 3,
) -> None:
    if len(payload.scores) > best_of:
        raise HTTPException(
            status_code=422,
            detail=f"Cannot submit more than {best_of} set(s) for a best-of-{best_of} tournament.",
        )
    p1_sets = sum(1 for s in payload.scores if s.p1 > s.p2)
    p2_sets = sum(1 for s in payload.scores if s.p2 > s.p1)
    winner_sets, loser_sets = (p1_sets, p2_sets) if payload.winner_id == match.player1_id else (p2_sets, p1_sets)
    if winner_sets <= loser_sets:
        raise HTTPException(
            status_code=400,
            detail="The scores don't match the selected winner: the winner must win more sets than the opponent."
        )


# =====================================================================
# SUBMIT SCORE & AUTOMATE PROGRESSION
# =====================================================================
@router.post("/matches/{match_id}/score", response_model=MatchResponse)
def submit_match_score(
    match_id: str,
    payload: MatchScoreSubmission,
    current_user: CurrentUser = Depends(require_operator_or_organiser),
    db: Session = Depends(get_db)
):
    """
    Court operator endpoint to record scores.
    Triggers dynamic winner advancement, group stage transitions,
    and automatic Swiss round pairing generation.
    """
    match = db.query(models.LiveMatch).filter(models.LiveMatch.id == match_id).first()
    if not match:
        raise HTTPException(status_code=404, detail="Match not found")

    tournament = db.query(models.Tournament).filter(models.Tournament.id == match.tournament_id).first()
    ensure_tournament_access(tournament, current_user, db)

    if match.is_completed:
        raise HTTPException(status_code=400, detail="Match score has already been submitted and finalized.")

    if payload.winner_id not in (match.player1_id, match.player2_id):
        raise HTTPException(
            status_code=400,
            detail=f"Winner {payload.winner_id} is not one of the participants ({match.player1_id}, {match.player2_id})"
        )

    best_of = (tournament.scoring or {}).get("best_of", 3)
    _ensure_scores_favor_winner(payload, match, best_of=best_of)

    # Direct result entry is supported by the shared operator workspace, so record
    # the scorer when the match was not started through the start endpoint.
    if match.operator_id is None:
        match.operator_id = current_user.id

    finalize_match_result(
        match,
        winner_id=payload.winner_id,
        db=db,
        scores=[score.model_dump() for score in payload.scores],
    )

    notify_tournament_changed(db, match.tournament_id)
    db.commit()
    db.refresh(match)
    _resync_live_store(match)
    return match


# =====================================================================
# NO RESULT (neither player showed up to play it)
# =====================================================================
@router.post("/matches/{match_id}/no-result", response_model=MatchResponse)
def mark_no_result(
    match_id: str,
    current_user: CurrentUser = Depends(require_operator_or_organiser),
    db: Session = Depends(get_db)
):
    """
    Resolves a match that will never be played -- both players no-showed -- without
    fabricating a winner. Restricted to ROUND_ROBIN/CROSSOVER: those have no bracket
    progression depending on a winner, unlike Group/Swiss/Knockout, where a winnerless
    match would leave nothing to advance.
    """
    match = db.query(models.LiveMatch).filter(models.LiveMatch.id == match_id).first()
    if not match:
        raise HTTPException(status_code=404, detail="Match not found")

    tournament = db.query(models.Tournament).filter(models.Tournament.id == match.tournament_id).first()
    ensure_tournament_access(tournament, current_user, db)

    if match.is_completed:
        raise HTTPException(status_code=400, detail="Match has already been completed.")
    if match.stage not in (models.LiveMatchStage.ROUND_ROBIN, models.LiveMatchStage.CROSSOVER):
        raise HTTPException(
            status_code=400,
            detail="No result is only available for Round Robin and Team Friendly matches."
        )

    mark_match_no_result(match, db)
    notify_tournament_changed(db, match.tournament_id)
    db.commit()
    db.refresh(match)
    _resync_live_store(match)
    return match


# =====================================================================
# CORRECT A MIS-ENTERED SCORE
# =====================================================================
@router.patch("/matches/{match_id}/score", response_model=MatchResponse)
def correct_match_score(
    match_id: str,
    payload: MatchScoreSubmission,
    current_user: CurrentUser = Depends(require_operator_or_organiser),
    db: Session = Depends(get_db)
):
    """
    Fixes a mis-entered score on an already-completed match (e.g. a typo'd set score).
    The winner can't change here: by the time a match is completed, that winner may already
    have advanced into a bracket, a Swiss pairing, or standings, so flipping it isn't a safe
    field-level edit -- only the recorded scores can be corrected, same winner as before.
    """
    match = db.query(models.LiveMatch).filter(models.LiveMatch.id == match_id).first()
    if not match:
        raise HTTPException(status_code=404, detail="Match not found")

    tournament = db.query(models.Tournament).filter(models.Tournament.id == match.tournament_id).first()
    ensure_tournament_access(tournament, current_user, db)

    if not match.is_completed:
        raise HTTPException(status_code=400, detail="This match hasn't been scored yet — submit a result first.")
    if match.is_bye:
        raise HTTPException(status_code=400, detail="Bye matches have no score to correct.")
    if match.is_walkover:
        raise HTTPException(status_code=400, detail="Walkovers have no recorded score to correct.")
    if match.is_no_result:
        raise HTTPException(status_code=400, detail="No-result matches have no recorded score to correct.")
    if payload.winner_id != match.winner_id:
        raise HTTPException(
            status_code=400,
            detail="The winner can't be changed here — only the recorded scores."
        )

    best_of = (tournament.scoring or {}).get("best_of", 3)
    _ensure_scores_favor_winner(payload, match, best_of=best_of)

    match.games = scores_to_games([score.model_dump() for score in payload.scores])
    notify_tournament_changed(db, match.tournament_id)
    db.commit()
    db.refresh(match)
    _resync_live_store(match)
    return match
