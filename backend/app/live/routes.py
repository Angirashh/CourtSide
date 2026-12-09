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
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, ensure_tournament_access, get_db, require_operator_or_organiser, require_organiser
from app.db import models
from app.live import registry
from app.live.recovery import build_match_state, get_or_recover_match
from app.live.schemas import (
    GameCompletePayload,
    LiveMatchStateResponse,
    ScoreUpdatePayload,
    ScoreUpdateResponse,
    StartLiveMatchPayload,
    WalkoverPayload,
)
from app.services.live_updates import notify_tournament_changed
from app.services.match_progression import finalize_match_result, mark_match_no_result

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


def _validate_game_score(s1: int, s2: int, scoring: dict) -> int:
    """Returns the winning side (1 or 2) if `s1`/`s2` is a legal completed-game score under
    `scoring`'s `points_to_win`/`win_by`/`cap`, else raises a 422. No existing function for
    this anywhere in the codebase -- today's one-shot flow never validates point values at
    all (`routes_matches.py::_ensure_scores_favor_winner` only counts games won, never
    inspects the scores themselves), so this is the first place a single game's legality is
    actually enforced."""
    points_to_win = scoring.get("points_to_win", 21)
    win_by = scoring.get("win_by", 2)
    cap = scoring.get("cap", 30)

    if s1 > cap or s2 > cap:
        raise HTTPException(status_code=422, detail=f"A game's score cannot exceed the cap ({cap}).")
    if s1 == s2:
        raise HTTPException(status_code=422, detail="A completed game can't end in a tie.")

    winner, loser = (s1, s2) if s1 > s2 else (s2, s1)
    if winner < points_to_win:
        raise HTTPException(status_code=422, detail=f"Neither side has reached {points_to_win} points yet.")
    if winner < cap and winner - loser < win_by:
        raise HTTPException(
            status_code=422,
            detail=f"The winner must lead by at least {win_by} points, unless the game reaches the {cap}-point cap.",
        )
    return 1 if s1 > s2 else 2


@router.post("/matches/{match_id}/games/{game_no}/complete", response_model=ScoreUpdateResponse)
def complete_live_match_game(
    match_id: str,
    game_no: int,
    payload: GameCompletePayload,
    current_user: CurrentUser = Depends(require_operator_or_organiser),
    db: Session = Depends(get_db),
):
    """Durably completes one game. Same seq-based accept/reject semantics as `PUT /score`
    (a stale/duplicate `seq` is a safe no-op) -- the difference is that an accepted call
    here appends to `match.games`, and if that decides the match (a majority of `best_of`),
    completes the match and triggers progression, all in the same transaction."""
    match = _load_individual_match(match_id, db)
    tournament = db.query(models.Tournament).filter(models.Tournament.id == match.tournament_id).first()
    ensure_tournament_access(tournament, current_user, db)

    state = get_or_recover_match(match_id, registry.store, db)
    if state.status != "IN_PROGRESS":
        raise HTTPException(status_code=400, detail="Start the match before completing a game.")

    completed_games = len(match.games or [])
    if game_no != completed_games + 1:
        raise HTTPException(
            status_code=422,
            detail=f"game_no must be {completed_games + 1}, the next game to be played.",
        )

    if payload.seq <= state.seq:
        return ScoreUpdateResponse(
            accepted=False, reason="stale", current_seq=state.seq, state=state.to_operator_dict(),
        )

    scoring = tournament.scoring or {}
    winner_side = _validate_game_score(payload.s1, payload.s2, scoring)

    updated_games = (match.games or []) + [
        {"g": game_no, "s1": payload.s1, "s2": payload.s2, "winner": winner_side}
    ]
    side1_wins = sum(1 for g in updated_games if g["winner"] == 1)
    side2_wins = sum(1 for g in updated_games if g["winner"] == 2)
    best_of = scoring.get("best_of", 3)
    decided = side1_wins > best_of // 2 or side2_wins > best_of // 2

    # The completing point is written directly into the same transaction as the match
    # mutation below, not through point_buffer -- it must be durable in lockstep with the
    # completion it causes, not batched/retried independently of it.
    db.add(models.MatchPoint(
        match_id=match.id, seq=payload.seq, game_no=game_no, s1=payload.s1, s2=payload.s2,
        recorded_at=datetime.now(timezone.utc), operator_id=current_user.id,
    ))
    match.last_seq = payload.seq

    if decided:
        winner_id = match.side1_entry1_id if side1_wins > side2_wins else match.side2_entry1_id
        finalize_match_result(match, winner_id, db, games=updated_games, is_walkover=False)
    else:
        match.games = updated_games

    notify_tournament_changed(db, match.tournament_id)
    db.commit()
    db.refresh(match)

    new_state = build_match_state(match, latest_point=None)
    new_state.game_no, new_state.s1, new_state.s2, new_state.seq = game_no, payload.s1, payload.s2, payload.seq
    registry.store.upsert_match(new_state)
    return ScoreUpdateResponse(accepted=True, seq=payload.seq)


@router.post("/matches/{match_id}/walkover", response_model=LiveMatchStateResponse)
def walkover_live_match(
    match_id: str,
    payload: WalkoverPayload,
    current_user: CurrentUser = Depends(require_operator_or_organiser),
    db: Session = Depends(get_db),
):
    match = _load_individual_match(match_id, db)
    tournament = db.query(models.Tournament).filter(models.Tournament.id == match.tournament_id).first()
    ensure_tournament_access(tournament, current_user, db)

    if match.is_completed:
        raise HTTPException(status_code=400, detail="Match has already been completed.")

    winner_id = match.side1_entry1_id if payload.winner_side == 1 else match.side2_entry1_id
    if winner_id is None:
        raise HTTPException(status_code=400, detail="That side has no resolved player to award the walkover to.")

    finalize_match_result(match, winner_id, db, is_walkover=True)
    notify_tournament_changed(db, match.tournament_id)
    db.commit()
    db.refresh(match)

    state = build_match_state(match, latest_point=None)
    registry.store.upsert_match(state)
    return state.to_operator_dict()


@router.post("/matches/{match_id}/no-result", response_model=LiveMatchStateResponse)
def no_result_live_match(
    match_id: str,
    current_user: CurrentUser = Depends(require_organiser),
    db: Session = Depends(get_db),
):
    """Organiser only (architecture.md S:6.2 -- tighter than the old one-shot
    `routes_matches.py::mark_no_result`, which allows operator or organiser). Resolves a
    match that will never be played without fabricating a winner."""
    match = _load_individual_match(match_id, db)
    tournament = db.query(models.Tournament).filter(models.Tournament.id == match.tournament_id).first()
    ensure_tournament_access(tournament, current_user, db)

    if match.is_completed:
        raise HTTPException(status_code=400, detail="Match has already been completed.")
    if match.stage not in (models.LiveMatchStage.ROUND_ROBIN, models.LiveMatchStage.CROSSOVER):
        raise HTTPException(
            status_code=400,
            detail="No result is only available for Round Robin and Crossover matches.",
        )

    mark_match_no_result(match, db)
    notify_tournament_changed(db, match.tournament_id)
    db.commit()
    db.refresh(match)

    state = build_match_state(match, latest_point=None)
    registry.store.upsert_match(state)
    return state.to_operator_dict()
