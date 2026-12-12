"""Team fixture results and standings, built on the existing fixture entrant model."""
from datetime import datetime
from dataclasses import dataclass
from typing import Dict, List, Optional, Union

from sqlalchemy.orm import Session

from app.db import models
from app.services import athlete_cache
from app.services.match_progression import scores_to_games

# A team tie's games can be LegacyTeamTieGame rows (a tie created before the Phase 2.0.3
# cutover -- in practice only ever seen in this project's own tests, since the real DB has
# zero team_ties), LiveMatch rows (every tie created by generate_tournament_schedule since
# 2.0.3.2, while its tournament is still active), or Match rows (archived at tournament close,
# Phase 2.0.3.6.2). The helpers below read/write any of the three shapes so team_tie_totals/
# complete_team_tie/calculate_team_standings don't need to care which one they were handed.
TeamGame = Union["models.LegacyTeamTieGame", "models.LiveMatch", "models.Match"]


def current_tie_games(tie: models.TeamTie, db: Session) -> List[TeamGame]:
    """Same `LiveMatch` (active) -> `Match` (archived) -> legacy fallback policy as
    `match_lookup.current_individual_matches`, scoped to one tie's games by `tie_id` instead
    of a whole tournament's individual matches."""
    live = db.query(models.LiveMatch).filter(models.LiveMatch.tie_id == tie.id).order_by(
        models.LiveMatch.order_in_tie
    ).all()
    if live:
        return live
    archived = db.query(models.Match).filter(models.Match.tie_id == tie.id).order_by(
        models.Match.order_in_tie
    ).all()
    if archived:
        return archived
    return tie.games


def _winner_team_id(game: TeamGame, tie: models.TeamTie) -> Optional[str]:
    """A LiveMatch/Match game has no team-id column of its own (side*_entry*_id are players,
    not teams) -- "which team won this game" only means something via the tie it belongs to,
    so it's derived from winner_side + the tie's own team1_id/team2_id instead."""
    if isinstance(game, (models.LiveMatch, models.Match)):
        if game.winner_side == 1:
            return tie.team1_id
        if game.winner_side == 2:
            return tie.team2_id
        return None
    return game.winner_team_id


def game_player_ids(game: TeamGame, side: int) -> Optional[List[str]]:
    if isinstance(game, (models.LiveMatch, models.Match)):
        e1 = game.side1_entry1_id if side == 1 else game.side2_entry1_id
        e2 = game.side1_entry2_id if side == 1 else game.side2_entry2_id
        if e1 is None:
            return None
        return [e1, e2] if e2 is not None else [e1]
    return game.team1_player_ids if side == 1 else game.team2_player_ids


def set_game_player_ids(game: TeamGame, side: int, player_ids: List[str]) -> None:
    if isinstance(game, models.LiveMatch):
        e1 = player_ids[0] if player_ids else None
        e2 = player_ids[1] if len(player_ids) > 1 else None
        if side == 1:
            game.side1_entry1_id, game.side1_entry2_id = e1, e2
        else:
            game.side2_entry1_id, game.side2_entry2_id = e1, e2
    elif side == 1:
        game.team1_player_ids = player_ids
    else:
        game.team2_player_ids = player_ids


def match_type_value(game: TeamGame) -> str:
    """`LiveMatch.match_type` is a real `MatchType` enum; `LegacyTeamTieGame.match_type` is a
    plain string column. A bare Enum (not `str, enum.Enum`) never equals a raw string via
    `==`, so every comparison against "SINGLES"/"DOUBLES"/"MIXED_DOUBLES" goes through this
    instead of comparing `game.match_type` directly."""
    return game.match_type.value if hasattr(game.match_type, "value") else game.match_type


def find_tie_game(game_id: str, db: Session) -> Optional[TeamGame]:
    """A single game, looked up by id, from whichever table it's actually in."""
    return (
        db.query(models.LegacyTeamTieGame).filter(models.LegacyTeamTieGame.id == game_id).first()
        or db.query(models.LiveMatch).filter(models.LiveMatch.id == game_id).first()
    )


def game_response_dict(game: TeamGame, tie: models.TeamTie) -> dict:
    """Shapes either game type into TeamTieGameResponse's exact field set. Needed because
    that schema is validated directly off `tie.games` today (empty for a `LiveMatch`-backed
    tie) -- callers override the auto-populated `games` list with these dicts instead."""
    return {
        "id": game.id,
        "order_num": game.order_num,
        "match_type": match_type_value(game),
        "team1_player_ids": game_player_ids(game, 1),
        "team2_player_ids": game_player_ids(game, 2),
        "winner_team_id": _winner_team_id(game, tie),
        "scores": game.scores,
        "court_id": game.court_id,
        "scheduled_start_time": game.scheduled_start_time,
        "scheduled_end_time": game.scheduled_end_time,
        "actual_start_time": game.actual_start_time,
        "actual_end_time": game.actual_end_time,
        "status": game.status.value if hasattr(game.status, "value") else game.status,
        "is_completed": game.is_completed,
        "is_skipped": game.is_skipped,
    }


def mark_game_started(game: TeamGame, operator_id: str) -> None:
    if isinstance(game, models.LiveMatch):
        game.status = models.LiveMatchStatus.IN_PROGRESS
        game.actual_start = datetime.utcnow()
    else:
        game.status = models.MatchStatus.IN_PROGRESS
        game.actual_start_time = datetime.utcnow()
    game.operator_id = operator_id


def finalize_game_score(game: TeamGame, winner_team_id: str, tie: models.TeamTie, scores: List[dict], operator_id: Optional[str]) -> None:
    if isinstance(game, models.LiveMatch):
        game.winner_side = 1 if winner_team_id == tie.team1_id else 2
        game.games = scores_to_games(scores)
        game.status = models.LiveMatchStatus.COMPLETED
        game.result_type = models.MatchResultType.NORMAL
        game.actual_end = datetime.utcnow()
    else:
        game.winner_team_id = winner_team_id
        game.scores = scores
        game.is_completed = True
        game.status = models.MatchStatus.COMPLETED
        game.actual_end_time = datetime.utcnow()
    if not game.operator_id and operator_id:
        game.operator_id = operator_id


@dataclass
class TeamStanding:
    team_id: str
    team_name: str
    seed: int
    matches_played: int = 0
    matches_won: int = 0
    matches_lost: int = 0
    matches_drawn: int = 0
    match_points: float = 0.0
    games_won: int = 0
    games_lost: int = 0
    points_won: int = 0
    points_lost: int = 0
    buchholz: float = 0.0
    sonneborn_berger: float = 0.0
    opponents_played: List[str] = None
    rank: int = 0

    def __post_init__(self):
        if self.opponents_played is None:
            self.opponents_played = []

    @property
    def game_difference(self) -> int:
        return self.games_won - self.games_lost

    @property
    def point_difference(self) -> int:
        return self.points_won - self.points_lost


def team_tie_totals(tie: models.TeamTie, games: List[TeamGame]) -> Dict[str, Dict[str, int]]:
    totals = {
        tie.team1_id: {"wins": 0, "games_won": 0, "games_lost": 0, "points_won": 0, "points_lost": 0},
        tie.team2_id: {"wins": 0, "games_won": 0, "games_lost": 0, "points_won": 0, "points_lost": 0},
    }
    for game in games:
        if game.is_skipped:
            continue
        winner_team_id = _winner_team_id(game, tie)
        if winner_team_id in totals:
            totals[winner_team_id]["wins"] += 1
        if not game.scores:
            continue
        for score in game.scores:
            p1, p2 = score.get("p1", 0), score.get("p2", 0)
            totals[tie.team1_id]["points_won"] += p1
            totals[tie.team1_id]["points_lost"] += p2
            totals[tie.team2_id]["points_won"] += p2
            totals[tie.team2_id]["points_lost"] += p1
            if p1 > p2:
                totals[tie.team1_id]["games_won"] += 1
                totals[tie.team2_id]["games_lost"] += 1
            elif p2 > p1:
                totals[tie.team2_id]["games_won"] += 1
                totals[tie.team1_id]["games_lost"] += 1
    return totals


def complete_team_tie(tie: models.TeamTie, completion_mode: str, games: List[TeamGame]) -> bool:
    """Resolve a tie once clinched or all scheduled games have finished."""
    if tie.is_completed:
        return True
    totals = team_tie_totals(tie, games)
    team1_wins = totals[tie.team1_id]["wins"]
    team2_wins = totals[tie.team2_id]["wins"]
    completed = sum(1 for game in games if game.is_completed and not game.is_skipped)
    remaining = sum(1 for game in games if not game.is_completed and not game.is_skipped)
    count = len(games)

    clinched = team1_wins > count // 2 or team2_wins > count // 2
    if completion_mode == "MAJORITY" and clinched:
        for game in games:
            if not game.is_completed:
                if isinstance(game, models.LiveMatch):
                    game.status = models.LiveMatchStatus.COMPLETED
                    game.result_type = models.MatchResultType.NO_RESULT
                else:
                    game.is_completed = True
                    game.is_skipped = True
                    game.status = models.MatchStatus.COMPLETED
        remaining = 0
    elif remaining:
        return False

    team1_diff = totals[tie.team1_id]["points_won"] - totals[tie.team1_id]["points_lost"]
    team2_diff = totals[tie.team2_id]["points_won"] - totals[tie.team2_id]["points_lost"]
    tie.is_draw = team1_wins == team2_wins and team1_diff == team2_diff
    if team1_wins != team2_wins:
        tie.winner_team_id = tie.team1_id if team1_wins > team2_wins else tie.team2_id
    elif team1_diff != team2_diff:
        tie.winner_team_id = tie.team1_id if team1_diff > team2_diff else tie.team2_id
    elif tie.stage == models.MatchStage.KNOCKOUT:
        # Seeds are unique within a tournament and assigned by the organiser.
        seeds = {team.id: team.seed or 999 for team in tie.tournament.teams}
        tie.winner_team_id = min((tie.team1_id, tie.team2_id), key=lambda team_id: seeds.get(team_id, 999))
    else:
        tie.winner_team_id = None
    tie.is_completed = True
    return True


def calculate_team_standings(teams: List[models.TournamentTeam], ties: List[models.TeamTie], db: Session, swiss: bool = False) -> List[TeamStanding]:
    standings = {
        team.id: TeamStanding(team.id, team.name, team.seed or 999)
        for team in teams
    }
    completed_ties = [tie for tie in ties if tie.is_completed]

    for tie in completed_ties:
        t1, t2 = tie.team1_id, tie.team2_id
        if t1 not in standings:
            continue
        s1, s2 = standings[t1], standings[t2]
        s1.matches_played += 1
        if t2 is None:
            s1.matches_won += 1
            s1.match_points += 1.0
            s1.games_won += 2
            continue
        if t2 not in standings:
            s1.matches_played -= 1
            continue
        s2.matches_played += 1
        s1.opponents_played.append(t2)
        s2.opponents_played.append(t1)
        totals = team_tie_totals(tie, current_tie_games(tie, db))
        for row, team_id in ((s1, t1), (s2, t2)):
            row.games_won += totals[team_id]["games_won"]
            row.games_lost += totals[team_id]["games_lost"]
            row.points_won += totals[team_id]["points_won"]
            row.points_lost += totals[team_id]["points_lost"]
        if tie.is_draw:
            s1.matches_drawn += 1
            s2.matches_drawn += 1
            s1.match_points += 1.0
            s2.match_points += 1.0
        elif tie.winner_team_id == t1:
            s1.matches_won += 1
            s2.matches_lost += 1
            s1.match_points += 1.0
        elif tie.winner_team_id == t2:
            s2.matches_won += 1
            s1.matches_lost += 1
            s2.match_points += 1.0

    if swiss:
        for row in standings.values():
            row.buchholz = sum(standings[opponent].match_points for opponent in row.opponents_played)
            for opponent in row.opponents_played:
                tie = next((tie for tie in completed_ties if {tie.team1_id, tie.team2_id} == {row.team_id, opponent}), None)
                if tie and tie.winner_team_id == row.team_id:
                    row.sonneborn_berger += standings[opponent].match_points
                elif tie and tie.is_draw:
                    row.sonneborn_berger += standings[opponent].match_points / 2
        ordered = sorted(standings.values(), key=lambda row: (
            -row.match_points, -row.buchholz, -row.sonneborn_berger,
            -row.game_difference, -row.point_difference, row.seed, row.team_id,
        ))
    else:
        def resolve_group(ids: List[str], criteria_index: int = 0) -> List[TeamStanding]:
            if len(ids) <= 1:
                return [standings[team_id] for team_id in ids]
            if len(ids) == 2:
                head_to_head = next((tie for tie in completed_ties if {tie.team1_id, tie.team2_id} == set(ids)), None)
                if head_to_head and head_to_head.winner_team_id:
                    ids = sorted(ids, key=lambda team_id: team_id != head_to_head.winner_team_id)
                else:
                    ids = sorted(ids, key=lambda team_id: (
                        -standings[team_id].game_difference,
                        -standings[team_id].point_difference,
                        standings[team_id].seed,
                        team_id,
                    ))
                return [standings[team_id] for team_id in ids]
            if criteria_index >= 2:
                return [standings[team_id] for team_id in sorted(ids, key=lambda team_id: (standings[team_id].seed, team_id))]
            key = (lambda team_id: standings[team_id].game_difference) if criteria_index == 0 else (lambda team_id: standings[team_id].point_difference)
            partitions: Dict[int, List[str]] = {}
            for team_id in ids:
                partitions.setdefault(key(team_id), []).append(team_id)
            if len(partitions) == 1:
                return resolve_group(ids, criteria_index + 1)
            result: List[TeamStanding] = []
            for value in sorted(partitions, reverse=True):
                result.extend(resolve_group(partitions[value], criteria_index + 1))
            return result

        by_match_points: Dict[float, List[str]] = {}
        for team_id, row in standings.items():
            by_match_points.setdefault(row.match_points, []).append(team_id)
        ordered = []
        for points in sorted(by_match_points, reverse=True):
            ordered.extend(resolve_group(by_match_points[points]))

    for index, row in enumerate(ordered, start=1):
        row.rank = index
    return ordered


def finalize_team_athlete_career_stats(tournament_id: str, db: Session) -> None:
    """TEAM-tournament equivalent of `match_progression.finalize_athlete_career_stats` --
    no such path existed before (confirmed: nothing in this module or routes_team_ties.py
    ever touched `models.Player`). Rolls each player's own personal win/loss across every
    team-tie game they played into their career `Player` totals -- a player's own record,
    not the team-level `TeamStanding` tally `calculate_team_standings` above produces.

    Lives here (not match_progression.py) to avoid a circular import: this module already
    imports from match_progression.py, so the reverse can't also be true.

    Team games are read from `LiveMatch` only (via `tie_id`), not the older
    `LegacyTeamTieGame` table `current_tie_games` falls back to -- every currently-running
    tournament already writes team games through `LiveMatch` (Phase 2.0.3.5's retargeting);
    a genuinely old, never-touched-since-cutover tournament is a backfill (Phase 3.2) concern.
    """
    ties = db.query(models.TeamTie).filter(
        models.TeamTie.tournament_id == tournament_id, models.TeamTie.is_completed == True,
    ).all()

    results_by_entry: Dict[str, List[bool]] = {}
    for tie in ties:
        games = db.query(models.LiveMatch).filter(
            models.LiveMatch.tie_id == tie.id, models.LiveMatch.status == models.LiveMatchStatus.COMPLETED,
        ).all()
        for game in games:
            if game.is_bye or game.is_no_result:
                continue
            winner_team_id = _winner_team_id(game, tie)
            if winner_team_id is None:
                continue
            for side, team_id in ((1, tie.team1_id), (2, tie.team2_id)):
                ids = game_player_ids(game, side)
                if not ids:
                    continue
                won = winner_team_id == team_id
                for entry_id in ids:
                    results_by_entry.setdefault(entry_id, []).append(won)

    players = db.query(models.Entry).filter(
        models.Entry.tournament_id == tournament_id, models.Entry.is_placeholder == False,
    ).all()
    for player in players:
        if not player.athlete_id:
            continue
        athlete = db.query(models.Player).filter(models.Player.id == player.athlete_id).first()
        if not athlete:
            continue
        results = results_by_entry.get(player.id, [])
        athlete.matches_played += len(results)
        athlete.matches_won += sum(1 for w in results if w)
        athlete.matches_lost += sum(1 for w in results if not w)
        athlete.tournaments_played += 1
        athlete_cache.invalidate(athlete.id)
