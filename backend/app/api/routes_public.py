import asyncio
import time
from typing import AsyncIterator, Callable, Dict, List, Optional, Tuple, TypeVar, Union

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, selectinload

from app.api.dependencies import get_db
from app.db import models
from app.services.live_listener import subscribe, unsubscribe
from app.schemas.public import (
    PublicTournamentSummary,
    PublicTournamentDetail,
    PublicStandingRow,
    PublicHubStats,
    PublicLiveMatch,
    TeamFriendlyResult,
    PublicTeamStandingRow,
)
from app.services.fixture_engine.datatypes import (
    Player as EnginePlayer,
    Match as EngineMatch,
    MatchStage as EngineMatchStage,
)
from app.schemas.match import MatchResponse
from app.schemas.tournament import TeamTieGameResponse
from app.services.court_queues import build_court_queues
from app.services.podium import compute_podium
from app.services.round_labels import build_round_label_fn
from app.services.standings import StandingsEngine
from app.services.team_competition import calculate_team_standings, current_tie_games, game_response_dict, match_type_value
from app.services.match_lookup import current_individual_matches

router = APIRouter(prefix="/public", tags=["Public Showcase"])

T = TypeVar("T")


class _TTLCache:
    """Tiny in-process cache for read-heavy public GET endpoints.

    The showcase homepage is hit far more often than tournament data actually
    changes, so a few seconds of caching removes most of the repeat DB round
    trips without making live scores feel stale. Good enough for a single
    backend instance; a multi-instance deploy would want Redis instead.
    """

    def __init__(self) -> None:
        self._store: Dict[str, tuple[float, object]] = {}

    def get_or_set(self, key: str, ttl_seconds: float, compute: Callable[[], T]) -> T:
        now = time.monotonic()
        cached = self._store.get(key)
        if cached is not None and now < cached[0]:
            return cached[1]  # type: ignore[return-value]
        value = compute()
        self._store[key] = (now + ttl_seconds, value)
        return value


_cache = _TTLCache()


# =====================================================================
# TOURNAMENT DISCOVERY (read-only, unauthenticated)
# =====================================================================
@router.get("/tournaments", response_model=List[PublicTournamentSummary])
def list_public_tournaments(response: Response, db: Session = Depends(get_db)):
    """Every tournament, for the public showcase/discovery page. No organiser-only fields."""
    response.headers["Cache-Control"] = "public, max-age=5"
    return _cache.get_or_set("tournaments", 5.0, lambda: _load_public_tournaments(db))


def _load_public_tournaments(db: Session) -> List[PublicTournamentSummary]:
    # selectinload issues one extra query per relationship (players, courts, matches)
    # instead of joinedload's single query joining all three at once — joining three
    # sibling one-to-many collections in one go multiplies their row counts together
    # (players × courts × matches per tournament), which for even a modest tournament
    # balloons into thousands of duplicate rows. selectinload keeps each query flat.
    tournaments = (
        db.query(models.Tournament)
        .options(
            selectinload(models.Tournament.players),
            selectinload(models.Tournament.courts),
            selectinload(models.Tournament.matches),
            selectinload(models.Tournament.teams),
            selectinload(models.Tournament.team_ties).selectinload(models.TeamTie.games),
        )
        .order_by(models.Tournament.starts_at.desc().nullslast(), models.Tournament.created_at.desc())
        .all()
    )

    result = []
    for t in tournaments:
        players_by_id = {p.id: p.name for p in t.players}
        courts_by_id = {c.id: c.name for c in t.courts}
        # Phase 2.0.3 transition: whichever table holds this tournament's real data (see
        # match_lookup.current_individual_matches) -- individual-match status/stage below are
        # compared via .value, not enum identity, since LegacyMatch/LiveMatch use different
        # Enum classes. Deliberately not the eagerly-loaded `t.matches` relationship even
        # though it's already fetched with no extra query -- that "optimization" is exactly
        # what caused the 2026-12-11 bug this function's docstring describes: it silently
        # wins over LiveMatch whenever LegacyMatch happens to be non-empty, hiding every
        # started/scored match for a tournament that hasn't fully cut over.
        current_matches = current_individual_matches(t.id, db)

        live_matches = []
        # Same Phase 2.0.3 transition policy, per tie this time: team_tie_games were folded
        # into LiveMatch via tie_id (Phase 2.0.2b/2.0.3.5), so a tie's real games may be in
        # the legacy `tie.games` relationship or in LiveMatch depending on when it was
        # (re)generated -- current_tie_games resolves whichever one actually holds them.
        team_games_by_tie = {tie.id: current_tie_games(tie, db) for tie in t.team_ties}
        team_games = [game for games in team_games_by_tie.values() for game in games]
        if t.status == models.TournamentStatus.IN_PROGRESS:
            round_label = build_round_label_fn(current_matches)
            for m in current_matches:
                if m.status.value != "IN_PROGRESS":
                    continue
                live_matches.append(
                    PublicLiveMatch(
                        id=m.id,
                        stage=m.stage.value,
                        round_num=m.round_num,
                        round_label=round_label(m.stage, m.round_num, m.group_id),
                        court_name=courts_by_id.get(m.court_id),
                        player1_name=players_by_id.get(m.player1_id, "TBD"),
                        player2_name=players_by_id.get(m.player2_id, "TBD"),
                    )
                )
            team_map = {team.id: team.name for team in t.teams}
            for tie in t.team_ties:
                for game in team_games_by_tie[tie.id]:
                    game_status = game.status.value if hasattr(game.status, "value") else game.status
                    if game_status != "IN_PROGRESS":
                        continue
                    stage_label = tie.group_id.replace("_", " ") if tie.group_id else tie.stage.value.title()
                    live_matches.append(PublicLiveMatch(
                        id=game.id, stage=tie.stage.value, round_num=tie.round_num,
                        round_label=f"{stage_label} · {match_type_value(game).title()} {game.order_num}",
                        court_name=courts_by_id.get(game.court_id),
                        player1_name=team_map.get(tie.team1_id, "TBD"),
                        player2_name=team_map.get(tie.team2_id, "TBD"),
                    ))

        # Shown as soon as the knockout final is actually decided, even if the organiser
        # hasn't clicked "End tournament" yet — compute_podium only returns names once
        # that final match has a real winner, so this is safe to try unconditionally.
        champion_name = runner_up_name = None
        team_friendly_result = None
        team_champion_name = team_runner_up_name = None
        if t.status in (models.TournamentStatus.IN_PROGRESS, models.TournamentStatus.COMPLETED):
            if t.tournament_type == models.TournamentType.TEAM:
                final_ties = [tie for tie in t.team_ties if tie.stage == models.MatchStage.KNOCKOUT]
                if final_ties:
                    final_round = max(tie.round_num for tie in final_ties)
                    final = next((tie for tie in final_ties if tie.round_num == final_round and tie.is_completed), None)
                    if final and final.winner_team_id:
                        teams_by_id = {team.id: team for team in t.teams}
                        champion = teams_by_id.get(final.winner_team_id)
                        runner_up_id = final.team2_id if final.winner_team_id == final.team1_id else final.team1_id
                        runner_up = teams_by_id.get(runner_up_id)
                        team_champion_name = champion.name if champion else None
                        team_runner_up_name = runner_up.name if runner_up else None
            else:
                if t.format == models.TournamentFormat.ROUND_ROBIN:
                    champion_id, runner_up_id = _compute_round_robin_podium(t, current_matches)
                else:
                    champion_id, runner_up_id = compute_podium(current_matches)
                champion_name = players_by_id.get(champion_id) if champion_id else None
                runner_up_name = players_by_id.get(runner_up_id) if runner_up_id else None
                team_friendly_result = _compute_team_friendly_result(t, current_matches)

        scheduled_starts = [m.scheduled_start_time for m in current_matches if m.scheduled_start_time]
        scheduled_starts.extend(game.scheduled_start_time for game in team_games if game.scheduled_start_time)
        earliest_match_start_time = min(scheduled_starts) if scheduled_starts else None

        result.append(
            PublicTournamentSummary(
                id=t.id,
                name=t.name,
                format=t.format,
                category=t.category,
                status=t.status,
                venue=t.venue,
                venue_link=t.venue_link,
                tournament_date=t.tournament_date,
                earliest_match_start_time=earliest_match_start_time,
                tournament_type=t.tournament_type,
                players_count=len(t.teams) if t.tournament_type == models.TournamentType.TEAM else len([p for p in t.players if not p.is_placeholder]),
                participant_names=(
                    [team.name for team in t.teams][:3]
                    if t.tournament_type == models.TournamentType.TEAM
                    else [p.name for p in t.players if not p.is_placeholder][:3]
                ),
                courts_count=len(t.courts),
                registration_status=t.registration_status,
                max_players=t.max_players,
                created_at=t.created_at,
                live_matches=live_matches,
                court_queues=build_court_queues(t, current_matches, team_games) if t.status == models.TournamentStatus.IN_PROGRESS else [],
                matches_completed=len([m for m in current_matches if m.is_completed]) + len([g for g in team_games if g.is_completed]),
                matches_total=len(current_matches) + len(team_games),
                champion_name=team_champion_name if t.tournament_type == models.TournamentType.TEAM else champion_name,
                runner_up_name=team_runner_up_name if t.tournament_type == models.TournamentType.TEAM else runner_up_name,
                team_friendly_result=team_friendly_result,
            )
        )
    return result


@router.get("/tournaments/{tournament_id}", response_model=PublicTournamentDetail)
def get_public_tournament(tournament_id: str, response: Response, db: Session = Depends(get_db)):
    """A single tournament's fixtures/roster for the public live view. No cost/financial data."""
    response.headers["Cache-Control"] = "public, max-age=3"
    tournament = (
        db.query(models.Tournament)
        .options(
            selectinload(models.Tournament.courts),
            selectinload(models.Tournament.players),
            selectinload(models.Tournament.matches),
            selectinload(models.Tournament.teams),
            selectinload(models.Tournament.team_ties).selectinload(models.TeamTie.games),
        )
        .filter(models.Tournament.id == tournament_id)
        .first()
    )
    if not tournament:
        raise HTTPException(status_code=404, detail="Tournament not found")
    response_model = PublicTournamentDetail.model_validate(tournament)
    # Phase 2.0.3 transition: the auto-populated `matches`/`team_ties[].games` fields above
    # came off tournament.matches/tie.games (the legacy relationships), empty for a
    # tournament/tie scheduled after the cutover -- override both with whichever table
    # actually holds the real data, same policy as everywhere else in this rework. Never
    # short-circuit on the raw `tournament.matches` relationship itself -- see
    # current_individual_matches's own docstring for why that bypasses its LiveMatch-first
    # preference entirely.
    current_matches = current_individual_matches(tournament_id, db)
    response_model.matches = [MatchResponse.model_validate(m) for m in current_matches]
    for tie_row, tie in zip(tournament.team_ties, response_model.team_ties):
        games = current_tie_games(tie_row, db)
        tie.games = [TeamTieGameResponse(**game_response_dict(game, tie_row)) for game in games]
        tie_started = any(game.actual_start_time for game in games)
        if tie_started:
            continue
        for game in tie.games:
            game.team1_player_ids = None
            game.team2_player_ids = None
    return response_model


@router.get("/tournaments/{tournament_id}/events")
async def stream_tournament_events(tournament_id: str, request: Request):
    """
    Server-Sent Events stream: pings connected spectators the instant something changes for
    this tournament (see app/services/live_updates.py / live_listener.py), instead of making
    every client poll on a fixed interval. The event carries no payload -- the frontend just
    refetches the existing REST endpoints on receiving one, which stay the single source of
    truth for the actual data.
    """
    queue = subscribe(tournament_id)

    async def event_stream() -> AsyncIterator[str]:
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    await asyncio.wait_for(queue.get(), timeout=20)
                    yield "event: update\ndata: {}\n\n"
                except asyncio.TimeoutError:
                    # Keep-alive comment -- keeps intermediary proxies from closing an
                    # otherwise-idle connection; ignored by EventSource as a non-event.
                    yield ": keep-alive\n\n"
        finally:
            unsubscribe(tournament_id, queue)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# =====================================================================
# STANDINGS (derived live from persisted matches, not stored)
# =====================================================================
def _to_engine_match(m: "Union[models.LegacyMatch, models.LiveMatch]") -> EngineMatch:
    """`m` can be either row type during the Phase 2.0.3 transition -- `.stage.value` (not
    enum identity) and the `scores`/`player*_id`/`winner_id` shims make this work unchanged
    for a `LiveMatch` row the same way it already did for `LegacyMatch`."""
    engine_match = EngineMatch(
        id=m.id,
        round_num=m.round_num,
        stage=EngineMatchStage(m.stage.value),
        group_id=m.group_id,
        player1_id=m.player1_id,
        player2_id=m.player2_id,
        winner_id=m.winner_id,
        is_completed=m.is_completed,
        is_no_result=m.is_no_result,
    )
    engine_match.scores = [(s.get("p1"), s.get("p2")) for s in (m.scores or [])]
    return engine_match


def _compute_round_robin_podium(
    tournament: models.Tournament,
    matches: "List[Union[models.LegacyMatch, models.LiveMatch]]",
) -> Tuple[Optional[str], Optional[str]]:
    """None until every ROUND_ROBIN-stage match is decided. ROUND_ROBIN has no final match to
    read a winner off of (unlike compute_podium's knockout final) -- the champion is whoever
    tops the standings table, using the same BWF tiebreak order (StandingsEngine) the group
    stage and the /standings endpoint already use."""
    rr_matches = [m for m in matches if m.stage.value == "ROUND_ROBIN"]
    if not rr_matches or not all(m.is_completed for m in rr_matches):
        return None, None

    real_players = [
        EnginePlayer(id=p.id, name=p.name, seed=p.seed or 99) for p in tournament.players if not p.is_placeholder
    ]
    engine_matches = [_to_engine_match(m) for m in rr_matches]
    standings = StandingsEngine.calculate_group_standings(real_players, engine_matches, group_id=None)
    if not standings:
        return None, None
    champion_id = standings[0].player_id
    runner_up_id = standings[1].player_id if len(standings) > 1 else None
    return champion_id, runner_up_id


def _compute_team_friendly_result(
    tournament: models.Tournament,
    matches: "List[Union[models.LegacyMatch, models.LiveMatch]]",
) -> Optional[TeamFriendlyResult]:
    """None until every crossover match is decided — mirrors the live detail page's
    "show it the moment it's decided, don't wait for End tournament" behavior."""
    crossover_matches = [m for m in matches if m.stage.value == "CROSSOVER"]
    if not crossover_matches or not all(m.is_completed for m in crossover_matches):
        return None

    players_by_id = {p.id: p for p in tournament.players}
    totals = {"A": {"matches_won": 0, "point_diff": 0}, "B": {"matches_won": 0, "point_diff": 0}}
    for m in crossover_matches:
        p1, p2 = players_by_id.get(m.player1_id), players_by_id.get(m.player2_id)
        if not p1 or not p2 or p1.team not in ("A", "B") or p2.team not in ("A", "B"):
            continue
        if m.winner_id == p1.id:
            totals[p1.team]["matches_won"] += 1
        elif m.winner_id == p2.id:
            totals[p2.team]["matches_won"] += 1
        for s in m.scores or []:
            diff = s.get("p1", 0) - s.get("p2", 0)
            totals[p1.team]["point_diff"] += diff
            totals[p2.team]["point_diff"] -= diff

    a, b = totals["A"], totals["B"]
    if a["matches_won"] != b["matches_won"]:
        winner = "A" if a["matches_won"] > b["matches_won"] else "B"
    elif a["point_diff"] != b["point_diff"]:
        winner = "A" if a["point_diff"] > b["point_diff"] else "B"
    else:
        winner = None

    return TeamFriendlyResult(
        winner=winner,
        team_a_matches_won=a["matches_won"],
        team_b_matches_won=b["matches_won"],
        team_a_point_diff=a["point_diff"],
        team_b_point_diff=b["point_diff"],
    )


def _standing_rows(standings) -> List[PublicStandingRow]:
    return [
        PublicStandingRow(
            rank=s.rank,
            player_id=s.player_id,
            player_name=s.player_name,
            matches_played=s.matches_played,
            matches_won=s.matches_won,
            matches_lost=s.matches_lost,
            games_won=s.games_won,
            games_lost=s.games_lost,
            points_won=s.points_won,
            points_lost=s.points_lost,
            match_points=s.match_points,
        )
        for s in standings
    ]


@router.get("/tournaments/{tournament_id}/standings", response_model=Dict[str, List[PublicStandingRow]])
def get_public_standings(tournament_id: str, db: Session = Depends(get_db)):
    """
    Live-computed standings, keyed by group name (GROUP_KNOCKOUT) or "SWISS" (SWISS_KNOCKOUT).
    Nothing here is persisted — it's recalculated from completed matches on every call, the
    same engine the tournament's own group/round advancement logic uses internally.
    """
    tournament = db.query(models.Tournament).filter(models.Tournament.id == tournament_id).first()
    if not tournament:
        raise HTTPException(status_code=404, detail="Tournament not found")

    real_players = {
        p.id: EnginePlayer(id=p.id, name=p.name, seed=p.seed or 99)
        for p in tournament.players
        if not p.is_placeholder
    }
    matches = [_to_engine_match(m) for m in current_individual_matches(tournament_id, db)]

    if tournament.format == models.TournamentFormat.SWISS_KNOCKOUT:
        swiss_matches = [m for m in matches if m.stage == EngineMatchStage.SWISS]
        return {
            "SWISS": _standing_rows(
                StandingsEngine.calculate_swiss_standings(list(real_players.values()), swiss_matches)
            )
        }

    group_ids = sorted({m.group_id for m in matches if m.stage == EngineMatchStage.GROUP and m.group_id})
    result = {}
    for gid in group_ids:
        group_matches = [m for m in matches if m.stage == EngineMatchStage.GROUP and m.group_id == gid]
        pool_player_ids = {m.player1_id for m in group_matches} | {m.player2_id for m in group_matches}
        pool_players = [real_players[pid] for pid in pool_player_ids if pid in real_players]
        result[gid] = _standing_rows(StandingsEngine.calculate_group_standings(pool_players, group_matches, group_id=gid))
    return result


@router.get("/tournaments/{tournament_id}/team-standings", response_model=Dict[str, List[PublicTeamStandingRow]])
def get_public_team_standings(tournament_id: str, db: Session = Depends(get_db)):
    tournament = db.query(models.Tournament).options(
        selectinload(models.Tournament.teams),
        selectinload(models.Tournament.team_ties).selectinload(models.TeamTie.games),
    ).filter(models.Tournament.id == tournament_id).first()
    if not tournament:
        raise HTTPException(status_code=404, detail="Tournament not found")
    if tournament.tournament_type != models.TournamentType.TEAM:
        return {}
    if tournament.format == models.TournamentFormat.KNOCKOUT:
        return {}
    if tournament.format == models.TournamentFormat.SWISS_KNOCKOUT:
        groups = {"SWISS": [tie for tie in tournament.team_ties if tie.stage == models.MatchStage.SWISS]}
        is_swiss = True
    else:
        groups = {
            group_id: [tie for tie in tournament.team_ties if tie.stage == models.MatchStage.GROUP and tie.group_id == group_id]
            for group_id in sorted({tie.group_id for tie in tournament.team_ties if tie.stage == models.MatchStage.GROUP and tie.group_id})
        }
        is_swiss = False
    result = {}
    for group_id, ties in groups.items():
        ids = {team_id for tie in ties for team_id in (tie.team1_id, tie.team2_id) if team_id and not team_id.startswith("TBD")}
        teams = [team for team in tournament.teams if team.id in ids]
        rows = calculate_team_standings(teams, ties, db, swiss=is_swiss)
        result[group_id] = [PublicTeamStandingRow(
            rank=row.rank, team_id=row.team_id, team_name=row.team_name,
            matches_played=row.matches_played, matches_won=row.matches_won,
            matches_lost=row.matches_lost, matches_drawn=row.matches_drawn,
            games_won=row.games_won, games_lost=row.games_lost,
            points_won=row.points_won, points_lost=row.points_lost,
            match_points=row.match_points,
        ) for row in rows]
    return result


# =====================================================================
# HUB-WIDE ACTIVITY STATS (for the landing page's "at a glance" tiles)
# =====================================================================
@router.get("/stats", response_model=PublicHubStats)
def get_public_hub_stats(response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "public, max-age=10"
    return _cache.get_or_set("hub_stats", 10.0, lambda: _load_public_hub_stats(db))


def _load_public_hub_stats(db: Session) -> PublicHubStats:
    live_tournaments = db.query(models.Tournament).filter(
        models.Tournament.status == models.TournamentStatus.IN_PROGRESS
    ).options(selectinload(models.Tournament.players)).all()

    upcoming_tournaments = db.query(models.Tournament).filter(
        models.Tournament.status.in_([models.TournamentStatus.DRAFT, models.TournamentStatus.SCHEDULING])
    ).count()

    # Phase 2.0.3 transition: whichever table holds this tournament's real data (see
    # match_lookup.current_individual_matches) -- is_completed/court_id are plain bool/column
    # reads either way (no enum-identity concern here, unlike stage/status elsewhere in this
    # file). Not the eagerly-loaded `t.matches` relationship -- see current_individual_
    # matches's own docstring for the bug that shortcut caused.
    matches_by_tournament = {t.id: current_individual_matches(t.id, db) for t in live_tournaments}
    matches_completed = sum(len([m for m in ms if m.is_completed]) for ms in matches_by_tournament.values())
    courts_in_use = len({m.court_id for ms in matches_by_tournament.values() for m in ms if m.court_id})
    athletes_in_competition = len({p.id for t in live_tournaments for p in t.players if not p.is_placeholder})

    return PublicHubStats(
        live_tournaments=len(live_tournaments),
        upcoming_tournaments=upcoming_tournaments,
        matches_completed_live=matches_completed,
        courts_in_use=courts_in_use,
        athletes_in_competition=athletes_in_competition,
    )
