"""Phase 2.1's live-scoring API. See docs/architecture.md S:6.2/S:6.5.

Two halves: the operator API (2.1.5a/b -- `GET`/`start`/`PUT .../score`/
`games/{n}/complete`/`walkover`/`no-result`) and the viewer API (2.1.6 --
`GET .../snapshot`/`GET .../stream`, plus the 500ms delta-flush loop that's what actually
turns a dirty match into something a subscribed viewer receives).

The operator API is scoped to individual matches only (`tie_id IS NULL`) for now, same
exclusion `routes_matches.py::list_tournament_matches` already applies when a `LiveMatch`
query needs to skip folded-in team-tie games. Team-tie games have their own, considerably
richer preconditions in `team_competition.py`/`routes_team_ties.py` (locked lineups,
configured play order, eligible-player checks) that this engine doesn't replicate yet --
deliberately deferred rather than silently half-implemented; which of the two paths should
own team-game scoring long-term is an open question for a later sub-step, not decided here.
The viewer API does NOT apply this same filter -- see `_build_snapshot`'s docstring for why.
"""
import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import AsyncIterator, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, ensure_tournament_access, get_db, require_operator_or_organiser, require_organiser
from app.db import models
from app.live import registry
from app.live.broadcaster import Broadcaster
from app.live.recovery import build_match_state, get_or_recover_match
from app.live.store import LiveStore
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
    registry.store.mark_dirty(match.tournament_id, match.id)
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

    # Phase 2.4 (investigated, not removed): this is NOT superseded by this module's own
    # mark_dirty/delta-flush below. That channel only ever carries this one match's live
    # game-state (architecture.md S:6.5's deliberate scope). finalize_match_result's
    # knockout-winner propagation / group-swiss stage transitions write to OTHER matches'
    # rows (see match_progression.py) and never call mark_dirty for them -- the public
    # bracket/standings/final-score views (tournament-live-page.tsx) only learn about those
    # through this NOTIFY. Removing it would make the live page feel slower, not cleaner.
    notify_tournament_changed(db, match.tournament_id)
    db.commit()
    db.refresh(match)

    new_state = build_match_state(match, latest_point=None)
    if decided:
        # No next game to tap into -- match.status is now COMPLETED, so the operator UI hides
        # the tapper entirely and these values are never read as a "current game" tally.
        new_state.game_no, new_state.s1, new_state.s2, new_state.seq = game_no, payload.s1, payload.s2, payload.seq
    else:
        # Must advance to the next game, 0-0 -- leaving this pinned at the just-completed
        # game's final score (e.g. game_no=1, 11-21) makes the tapper's "adopt the server's
        # state" effect re-show that as the live tally, so the next "End game" tap re-submits
        # game_no=1 and the game_no-must-be-next-game check above rejects it forever.
        new_state.game_no, new_state.s1, new_state.s2, new_state.seq = game_no + 1, 0, 0, payload.seq
    registry.store.upsert_match(new_state)
    registry.store.mark_dirty(match.tournament_id, match.id)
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
    # Phase 2.4 (investigated, not removed) -- same reasoning as complete_live_match_game's
    # own call above: this is the only thing that pushes this walkover's knockout-progression/
    # standings effects on OTHER matches to spectators; this module's mark_dirty below only
    # ever covers this one match's live game-state.
    notify_tournament_changed(db, match.tournament_id)
    db.commit()
    db.refresh(match)

    state = build_match_state(match, latest_point=None)
    registry.store.upsert_match(state)
    registry.store.mark_dirty(match.tournament_id, match.id)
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
    # Phase 2.4 (investigated, not removed) -- same reasoning as the two calls above: drives
    # the public bracket/standings/final-score views, which this module's mark_dirty below
    # never covers for matches other than this one.
    notify_tournament_changed(db, match.tournament_id)
    db.commit()
    db.refresh(match)

    state = build_match_state(match, latest_point=None)
    registry.store.upsert_match(state)
    registry.store.mark_dirty(match.tournament_id, match.id)
    return state.to_operator_dict()


# =====================================================================
# VIEWER API (architecture.md S:6.5)
# =====================================================================
logger = logging.getLogger(__name__)


def _build_snapshot(tournament_id: str, db: Session) -> Optional[dict]:
    """The full live state for one tournament: every current `LiveMatch` (names inline),
    its courts, and `version`. Shared by both `GET .../snapshot` and `GET .../stream`'s
    first event, so they can never drift apart in shape.

    Deliberately does NOT apply the operator API's `tie_id IS NULL` filter -- a viewer
    should see whatever's genuinely live for the tournament, and `recovery.py`'s bulk
    startup pass already recovers team-tie games into the store uniformly alongside
    individual matches (team-tie games just never get *updated* yet, since no operator
    route touches them -- see this module's docstring). Excluding them here would just mean
    a viewer sees nothing at all for a team tournament rather than a static-but-accurate
    last-known state, which is worse.
    """
    tournament = db.query(models.Tournament).filter(models.Tournament.id == tournament_id).first()
    if tournament is None:
        return None

    match_ids = [
        row[0] for row in db.query(models.LiveMatch.id).filter(
            models.LiveMatch.tournament_id == tournament_id
        ).all()
    ]
    matches = [get_or_recover_match(match_id, registry.store, db) for match_id in match_ids]

    tournament_state = registry.store.get_tournament(tournament_id)
    version = tournament_state.version if tournament_state is not None else 0

    return {
        "type": "snapshot",
        "version": version,
        "matches": [m.to_delta_dict() for m in matches if m is not None],
        "courts": [{"id": court.id, "name": court.name} for court in tournament.courts],
        # Static per-tournament setting, not per-match state -- included once here rather
        # than on every delta, since the public live card needs it to know whether to render
        # a 1-set or best-of-N scoreboard and it never changes mid-tournament.
        "best_of": (tournament.scoring or {}).get("best_of", 3),
        # Live, partial-tournament standings (architecture.md S:6.5's "live standings") are
        # deliberately deferred -- computing them correctly for GROUP/SWISS/ROUND_ROBIN
        # formats from in-progress matches is a separate, non-trivial feature on top of the
        # existing StandingsEngine (built for *completed* matches), not yet designed. The key
        # exists so callers can rely on its presence; it's empty until that's built.
        "standings": [],
    }


@router.get("/tournaments/{tournament_id}/snapshot")
def get_live_tournament_snapshot(tournament_id: str, db: Session = Depends(get_db)):
    """No auth -- a spectator-facing read, same as `routes_public.py`'s existing endpoints."""
    snapshot = _build_snapshot(tournament_id, db)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="Tournament not found")
    return snapshot


@router.get("/tournaments/{tournament_id}/stream")
async def stream_live_tournament(tournament_id: str, request: Request, db: Session = Depends(get_db)):
    """Server-Sent Events: first event is a full `snapshot`, then `delta` events as the
    500ms flush loop (`run_delta_flush_loop`, below) publishes them. Mirrors
    `routes_public.py::stream_tournament_events`'s exact shape (subscribe -> loop with a
    disconnect check and a timeout-based keep-alive -> unsubscribe in `finally`), just with
    real payloads instead of a bare wake-up ping, and architecture.md S:6.5's 15s ping
    interval rather than that route's 20s.

    Building the initial snapshot here, synchronously, with the route's own injected `db`
    session, does briefly block the event loop -- acceptable at this app's stated scale
    (architecture.md S:6.6: a single small server, connections trickling in rather than
    arriving all at once), not something to engineer around prematurely.
    """
    snapshot = _build_snapshot(tournament_id, db)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="Tournament not found")

    queue = registry.broadcaster.subscribe(tournament_id)

    async def event_stream() -> AsyncIterator[str]:
        try:
            yield f"event: snapshot\ndata: {json.dumps(snapshot)}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    message = await asyncio.wait_for(queue.get(), timeout=15)
                    yield f"event: delta\ndata: {json.dumps(message)}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            registry.broadcaster.unsubscribe(tournament_id, queue)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def run_delta_flush_loop(
    store: Optional[LiveStore] = None,
    broadcaster: Optional[Broadcaster] = None,
    interval_seconds: float = 0.5,
) -> None:
    """Long-lived background task (started from `main.py`'s lifespan, 2.1.7): every 500ms
    (architecture.md S:6.4), for each tournament with dirty matches, bumps its `version` and
    broadcasts a delta of just the changed matches. Without this, `PUT /score`/
    `games/{n}/complete` marking a match dirty (`store.mark_dirty`) has nowhere to go --
    nothing else ever reads that flag. Mirrors `point_buffer.run_periodic_flush()`'s shape:
    a failed tick is logged and retried next cycle, not left to crash the loop.

    `store`/`broadcaster` default to the real singletons (`registry.store`/
    `registry.broadcaster`) when omitted; tests pass their own so this is driven on demand
    rather than needing the real 500ms wall-clock wait."""
    store = store if store is not None else registry.store
    broadcaster = broadcaster if broadcaster is not None else registry.broadcaster
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            _flush_dirty_tournaments(store, broadcaster)
        except Exception:
            logger.exception("Live delta flush failed, will retry next cycle.")


def _flush_dirty_tournaments(store: LiveStore, broadcaster: Broadcaster) -> None:
    for tournament_id in store.list_dirty_tournaments():
        dirty_matches = store.drain_dirty(tournament_id)
        if not dirty_matches:
            continue
        tournament_state = store.get_tournament(tournament_id)
        if tournament_state is None:
            continue
        tournament_state.version += 1
        broadcaster.publish(tournament_id, {
            "type": "delta",
            "version": tournament_state.version,
            "matches": [m.to_delta_dict() for m in dirty_matches],
        })
