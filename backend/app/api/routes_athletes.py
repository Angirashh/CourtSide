import uuid
from typing import Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from sqlalchemy import or_

from app.api.dependencies import CurrentUser, get_db, require_organiser, require_player
from app.db import models
from app.services import athlete_cache
from app.services.athlete_insights import PlayedMatch, build_insights, collect_played_matches
from app.schemas.athlete import (
    AthleteCreate,
    AthleteUpdate,
    AthleteProfileUpdate,
    AthleteResponse,
    AthleteLeaderboardEntry,
    AthleteDetailResponse,
    AthleteTournamentHistory,
    AthleteCategoryStats,
)

router = APIRouter(prefix="/athletes", tags=["Athletes & Leaderboard"])


# =====================================================================
# GLOBAL LEADERBOARD
# =====================================================================
@router.get("/leaderboard", response_model=List[AthleteLeaderboardEntry])
def get_global_leaderboard(
    limit: int = Query(default=50, ge=1, le=200, description="Top N athletes"),
    offset: int = Query(default=0, ge=0, description="Pagination offset"),
    db: Session = Depends(get_db)
):
    """
    Returns global leaderboard sorted by ranking points, followed by matches won.
    Computes real-time dynamic rank and career win-rate percentage.
    """
    athletes = (
        db.query(models.Player)
        .order_by(
            models.Player.ranking_points.desc(),
            models.Player.matches_won.desc(),
            models.Player.name.asc()
        )
        .offset(offset)
        .limit(limit)
        .all()
    )

    leaderboard = []
    for idx, ath in enumerate(athletes, start=offset + 1):
        win_rate = (
            round((ath.matches_won / ath.matches_played) * 100.0, 1)
            if ath.matches_played > 0
            else 0.0
        )
        leaderboard.append(
            AthleteLeaderboardEntry(
                rank=idx,
                id=ath.id,
                name=ath.name,
                club_or_city=ath.club_or_city,
                ranking_points=ath.ranking_points,
                tournaments_played=ath.tournaments_played,
                matches_won=ath.matches_won,
                matches_lost=ath.matches_lost,
                win_rate_percentage=win_rate
            )
        )

    return leaderboard


# =====================================================================
# ATHLETE DIRECTORY & SEARCH
# =====================================================================
@router.get("", response_model=List[AthleteResponse])
def list_athletes(
    search: Optional[str] = Query(None, description="Search by name, email, or club"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db)
):
    """Lists registered athletes with optional text searching."""
    query = db.query(models.Player)

    if search:
        search_fmt = f"%{search.strip()}%"
        query = query.filter(
            or_(
                models.Player.name.ilike(search_fmt),
                models.Player.email.ilike(search_fmt),
                models.Player.club_or_city.ilike(search_fmt)
            )
        )

    return query.order_by(models.Player.name.asc()).offset(offset).limit(limit).all()


@router.post("", response_model=AthleteResponse, status_code=status.HTTP_201_CREATED)
def create_athlete(
    payload: AthleteCreate,
    current_user: CurrentUser = Depends(require_organiser),
    db: Session = Depends(get_db),
):
    """Registers a new global athlete profile. Organiser-only: this creates a row that
    `_claim_or_create_athlete` (routes_player_auth.py) later matches signups against by
    email/phone, so an anonymous caller could otherwise seed contact info that hijacks a
    future player's account-linking."""
    # Check for existing email or phone conflicts
    if payload.email:
        existing_email = db.query(models.Player).filter(models.Player.email == payload.email).first()
        if existing_email:
            raise HTTPException(status_code=400, detail="An athlete with this email already exists.")

    if payload.phone:
        existing_phone = db.query(models.Player).filter(models.Player.phone == payload.phone).first()
        if existing_phone:
            raise HTTPException(status_code=400, detail="An athlete with this phone number already exists.")

    athlete = models.Player(
        id=f"ATH_{uuid.uuid4().hex[:8]}",
        name=payload.name,
        email=payload.email,
        phone=payload.phone,
        club_or_city=payload.club_or_city,
    )
    db.add(athlete)
    db.commit()
    db.refresh(athlete)
    return athlete


# =====================================================================
# CAREER PROFILE & TOURNAMENT HISTORY
# =====================================================================
def _compute_stats_by_category(
    results: List["models.PlayerTournamentResult"], played: List[PlayedMatch],
) -> List[AthleteCategoryStats]:
    """
    Breaks the athlete's career record down per tournament category. Phase 3.3: reads
    straight off the precomputed `player_tournament_results` rows (Layer B, built by
    `rebuild_tournament_read_models` at tournament close) instead of re-querying/re-tallying
    raw match rows on every request -- `results`/`played` are fetched once by the caller and
    passed in here, and again into `build_insights` per category, to avoid querying twice.
    """
    buckets: Dict[Optional[str], List["models.PlayerTournamentResult"]] = {}
    for r in results:
        buckets.setdefault(r.category, []).append(r)

    stats = []
    for category, rows in buckets.items():
        matches_played = sum(r.matches_played for r in rows)
        matches_won = sum(r.wins for r in rows)
        tournament_ids = {r.tournament_id for r in rows}
        cat_played = [pm for pm in played if pm.history.tournament_id in tournament_ids]
        stats.append(AthleteCategoryStats(
            category=category,
            tournaments_played=len(rows),
            matches_played=matches_played,
            matches_won=matches_won,
            matches_lost=matches_played - matches_won,
            win_rate_percentage=round((matches_won / matches_played) * 100.0, 1) if matches_played else 0.0,
            insights=build_insights(cat_played, [r.final_placement for r in rows]),
        ))
    return stats


def _build_athlete_detail(athlete_id: str, db: Session) -> AthleteDetailResponse:
    athlete = db.query(models.Player).filter(models.Player.id == athlete_id).first()
    if not athlete:
        raise HTTPException(status_code=404, detail="Athlete not found")

    # Phase 3.3: reads the Layer B read models (built by `rebuild_tournament_read_models` at
    # tournament close, see app/services/read_models.py) instead of live-joining
    # Entry/Tournament/LegacyMatch on every request. Same scope as before -- these tables are
    # only ever populated for COMPLETED tournaments, matching the old query's own explicit
    # `status == COMPLETED` filter (an in-progress tournament's matches still don't show up
    # here until the organiser closes it, for the same reason the old comment gave: career
    # totals on `athlete` itself only update at close too, so showing more here than that would
    # be an inconsistency within this same response).
    results = (
        db.query(models.PlayerTournamentResult)
        .filter(models.PlayerTournamentResult.player_id == athlete_id)
        .order_by(models.PlayerTournamentResult.tournament_date.desc())
        .all()
    )
    history_rows = (
        db.query(models.PlayerMatchHistory)
        .filter(models.PlayerMatchHistory.player_id == athlete_id)
        .order_by(models.PlayerMatchHistory.played_at)
        .all()
    )
    played = collect_played_matches(history_rows)

    history = [
        AthleteTournamentHistory(
            tournament_id=r.tournament_id,
            tournament_name=r.tournament_name,
            tournament_date=r.tournament_date,
            category=r.category,
            format=r.format,
            tournament_status=models.TournamentStatus.COMPLETED,
            seed=r.seed,
            final_placement=r.final_placement,
            # Rating/points system is backlogged (Phase 3.0's own owner decision) -- no
            # points-earned column exists on player_tournament_results to read instead of a
            # literal 0 here, matching the pre-port value (the frontend already shows this as
            # disabled, see profile-meta.ts).
            points_earned=0.0,
            matches_played=r.matches_played,
            matches_won=r.wins,
            win_rate_percentage=round((r.wins / r.matches_played) * 100.0, 1) if r.matches_played else 0.0,
        )
        for r in results
    ]

    win_rate = (
        round((athlete.matches_won / athlete.matches_played) * 100.0, 1)
        if athlete.matches_played > 0
        else 0.0
    )

    insights = build_insights(played, [r.final_placement for r in results])
    stats_by_category = _compute_stats_by_category(results, played)

    return AthleteDetailResponse(
        id=athlete.id,
        name=athlete.name,
        email=athlete.email,
        phone=athlete.phone,
        club_or_city=athlete.club_or_city,
        gender=athlete.gender,
        dominant_hand=athlete.dominant_hand,
        preferred_formats=athlete.preferred_formats,
        bio=athlete.bio,
        ranking_points=athlete.ranking_points,
        tournaments_played=athlete.tournaments_played,
        matches_played=athlete.matches_played,
        matches_won=athlete.matches_won,
        matches_lost=athlete.matches_lost,
        win_rate_percentage=win_rate,
        history=history,
        stats_by_category=stats_by_category,
        insights=insights,
        created_at=athlete.created_at,
        updated_at=athlete.updated_at
    )


def _get_athlete_detail_cached(athlete_id: str, db: Session) -> AthleteDetailResponse:
    cached = athlete_cache.get(athlete_id)
    if cached is not None:
        return cached  # type: ignore[return-value]
    detail = _build_athlete_detail(athlete_id, db)
    athlete_cache.put(athlete_id, detail)
    return detail


@router.get("/me", response_model=AthleteDetailResponse)
def get_my_athlete_profile(
    current_user: CurrentUser = Depends(require_player),
    db: Session = Depends(get_db),
):
    """Returns the signed-in player's own career record and tournament history."""
    user = db.query(models.Account).filter(models.Account.id == current_user.id).first()
    if not user or not user.athlete_id:
        raise HTTPException(status_code=404, detail="No athlete record linked to this account.")
    return _get_athlete_detail_cached(user.athlete_id, db)


@router.patch("/me", response_model=AthleteDetailResponse)
def update_my_athlete_profile(
    payload: AthleteProfileUpdate,
    current_user: CurrentUser = Depends(require_player),
    db: Session = Depends(get_db),
):
    """Lets the signed-in player edit their own public profile fields (gender, dominant
    hand, preferred format, bio). Deliberately a separate, authenticated endpoint from
    `PATCH /{athlete_id}` below, which has no ownership check."""
    user = db.query(models.Account).filter(models.Account.id == current_user.id).first()
    if not user or not user.athlete_id:
        raise HTTPException(status_code=404, detail="No athlete record linked to this account.")

    athlete = db.query(models.Player).filter(models.Player.id == user.athlete_id).first()
    if not athlete:
        raise HTTPException(status_code=404, detail="Athlete not found")

    update_data = payload.model_dump(exclude_unset=True)
    for field, val in update_data.items():
        setattr(athlete, field, val)

    db.commit()
    db.refresh(athlete)
    athlete_cache.invalidate(athlete.id)
    return _get_athlete_detail_cached(athlete.id, db)


@router.get("/{athlete_id}", response_model=AthleteDetailResponse)
def get_athlete_profile(athlete_id: str, db: Session = Depends(get_db)):
    """
    Returns detailed athlete career record, statistics,
    and a chronological timeline of all tournaments played.
    """
    return _get_athlete_detail_cached(athlete_id, db)


@router.patch("/{athlete_id}", response_model=AthleteResponse)
def update_athlete(
    athlete_id: str,
    payload: AthleteUpdate,
    current_user: CurrentUser = Depends(require_organiser),
    db: Session = Depends(get_db),
):
    """Updates basic athlete biographical details. Organiser-only: this is the endpoint that
    edits email/phone, which `_claim_or_create_athlete` (routes_player_auth.py) uses to match
    a Google/phone signup onto an existing Athlete record -- an unauthenticated caller could
    rewrite a victim's contact info and get a new login bound to that victim's competitive
    history. Self-service profile edits go through the separate, ownership-scoped
    `PATCH /athletes/me`."""
    athlete = db.query(models.Player).filter(models.Player.id == athlete_id).first()
    if not athlete:
        raise HTTPException(status_code=404, detail="Athlete not found")

    update_data = payload.model_dump(exclude_unset=True)
    for field, val in update_data.items():
        setattr(athlete, field, val)

    db.commit()
    db.refresh(athlete)
    athlete_cache.invalidate(athlete.id)
    return athlete
