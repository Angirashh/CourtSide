"""
Derived, match-level career insights for an athlete's profile page -- streaks, recent form,
game/point totals, deciding-game record, rivals, etc.

Phase 3.3: computed on read from the Layer B read models (`player_match_history`/
`player_tournament_results`), not from raw match tables -- same scope those tables are already
built with (COMPLETED tournaments only; byes are never inserted there at all, no-results are
inserted with `result='NR'` and are filtered out below, same as this module always did).
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from app.db import models
from app.schemas.athlete import (
    AthleteFormResult,
    AthleteInsights,
    AthleteRival,
)

RECENT_FORM_LIMIT = 10
RIVALS_LIMIT = 3
CLOSE_GAME_MARGIN = 2  # a game won/lost by 2 points (i.e. any deuce/setting game) is "close"

_STAGE_ORDER = {
    models.MatchStage.GROUP.value: 0,
    models.MatchStage.SWISS.value: 0,
    models.MatchStage.ROUND_ROBIN.value: 0,
    models.MatchStage.CROSSOVER.value: 1,
    models.MatchStage.KNOCKOUT.value: 2,
}


@dataclass
class PlayedMatch:
    """One genuinely-played `player_match_history` row -- 'genuinely played' meaning
    `result` is 'W' or 'L', never 'NR'. Already oriented from the athlete's own point of view,
    since that's how `rebuild_tournament_read_models` writes every history row."""
    history: models.PlayerMatchHistory
    won: bool
    games: List[Tuple[int, int]]  # (mine, theirs) per game
    sort_key: tuple = field(default=())

    @property
    def opponent_key(self) -> str:
        return self.history.opponent_player_id or f"name:{self.history.opponent_name.strip().lower()}"


def collect_played_matches(history: List["models.PlayerMatchHistory"]) -> List[PlayedMatch]:
    """Turns `player_match_history` rows into PlayedMatch records, oldest first. `history`
    is assumed already scoped to one athlete (every row's own `games` is already from their
    point of view, so no orientation logic is needed here, unlike the pre-Layer-B version of
    this module that read raw `LegacyMatch` rows).

    Only genuinely-played matches count, same rule this module always applied: a no-result
    row (`result='NR'`) is excluded here same as it's excluded from every other stat. A bye is
    never inserted into player_match_history at all (read_models.py), so there's nothing to
    filter for that case. A walkover row IS inserted (it's a real result for career-stats
    purposes, same as `finalize_athlete_career_stats`/`finalize_team_athlete_career_stats`
    treat it), but is excluded here specifically -- a walkover has no actual rally played, so
    it says nothing about how the athlete plays, the exact reason this module's docstring
    gives for excluding it."""
    out: List[PlayedMatch] = []
    for h in history:
        if h.result not in ("W", "L") or h.result_type != models.MatchResultType.NORMAL.value:
            continue
        games = [(g["me"], g["opp"]) for g in (h.games or [])]
        out.append(PlayedMatch(
            history=h, won=h.result == "W", games=games,
            sort_key=(h.played_at, _STAGE_ORDER.get(h.stage, 0)),
        ))
    out.sort(key=lambda pm: pm.sort_key)
    return out


def _form_result(pm: PlayedMatch) -> AthleteFormResult:
    h = pm.history
    return AthleteFormResult(
        match_id=h.match_id,
        won=pm.won,
        opponent_name=h.opponent_name,
        opponent_athlete_id=h.opponent_player_id,
        tournament_id=h.tournament_id,
        tournament_name=h.tournament_name,
        stage=h.stage,
        games=[[a, b] for a, b in pm.games],
    )


def build_insights(
    played: List[PlayedMatch],
    placements: List[Optional[int]],
) -> AthleteInsights:
    """`played` must be oldest-first (as returned by collect_played_matches); `placements` is
    the final_placement of every tournament in scope (None for formats with no podium)."""
    real_placements = [p for p in placements if p is not None and p > 0]

    # --- Streaks ---------------------------------------------------------------------------
    longest_win = run = 0
    for pm in played:
        run = run + 1 if pm.won else 0
        longest_win = max(longest_win, run)

    current_kind: Optional[str] = None
    current_len = 0
    for pm in reversed(played):
        kind = "W" if pm.won else "L"
        if current_kind is None:
            current_kind = kind
        if kind != current_kind:
            break
        current_len += 1

    # --- Games & points --------------------------------------------------------------------
    games_won = games_lost = points_won = points_lost = 0
    close_played = close_won = 0
    straight_wins = deciding_played = deciding_won = comeback_wins = 0
    biggest: Optional[PlayedMatch] = None
    biggest_margin = 0

    for pm in played:
        mine_games = sum(1 for a, b in pm.games if a > b)
        their_games = len(pm.games) - mine_games
        games_won += mine_games
        games_lost += their_games
        for a, b in pm.games:
            points_won += a
            points_lost += b
            if abs(a - b) <= CLOSE_GAME_MARGIN:
                close_played += 1
                close_won += a > b

        if len(pm.games) >= 2:
            if pm.won and their_games == 0:
                straight_wins += 1
            # Deciding game: level on games going into the final game.
            before = pm.games[:-1]
            if len(pm.games) >= 3 and sum(1 for a, b in before if a > b) * 2 == len(before):
                deciding_played += 1
                deciding_won += pm.won
            if pm.won and pm.games[0][0] < pm.games[0][1]:
                comeback_wins += 1

        if pm.won and pm.games:
            margin = sum(a - b for a, b in pm.games)
            if margin > biggest_margin:
                biggest_margin, biggest = margin, pm

    total_games = games_won + games_lost

    # --- Knockout record -------------------------------------------------------------------
    ko = [pm for pm in played if pm.history.stage == models.MatchStage.KNOCKOUT.value]

    # --- Rivals ----------------------------------------------------------------------------
    by_opp: Dict[str, List[PlayedMatch]] = {}
    for pm in played:
        by_opp.setdefault(pm.opponent_key, []).append(pm)
    rivals_sorted = sorted(
        by_opp.values(),
        # Most-played first; ties broken by most recent meeting.
        key=lambda ms: (len(ms), ms[-1].sort_key),
        reverse=True,
    )
    rivals = [
        AthleteRival(
            opponent_name=ms[-1].history.opponent_name,
            opponent_athlete_id=ms[-1].history.opponent_player_id,
            played=len(ms),
            won=sum(1 for m in ms if m.won),
            lost=sum(1 for m in ms if not m.won),
        )
        for ms in rivals_sorted
        if len(ms) >= 2  # one meeting isn't a rivalry
    ][:RIVALS_LIMIT]

    return AthleteInsights(
        titles=sum(1 for p in real_placements if p == 1),
        runner_ups=sum(1 for p in real_placements if p == 2),
        podiums=sum(1 for p in real_placements if p <= 3),
        best_finish=min(real_placements) if real_placements else None,
        current_streak_kind=current_kind,
        current_streak_length=current_len,
        longest_win_streak=longest_win,
        recent_form=[_form_result(pm) for pm in reversed(played[-RECENT_FORM_LIMIT:])],
        games_won=games_won,
        games_lost=games_lost,
        game_win_rate_percentage=round(games_won / total_games * 100.0, 1) if total_games else 0.0,
        points_won=points_won,
        points_lost=points_lost,
        avg_point_margin_per_game=round((points_won - points_lost) / total_games, 1) if total_games else 0.0,
        straight_game_wins=straight_wins,
        comeback_wins=comeback_wins,
        deciding_games_played=deciding_played,
        deciding_games_won=deciding_won,
        close_games_played=close_played,
        close_games_won=close_won,
        knockout_matches_played=len(ko),
        knockout_matches_won=sum(1 for pm in ko if pm.won),
        opponents_faced=len(by_opp),
        biggest_win=_form_result(biggest) if biggest else None,
        rivals=rivals,
    )
