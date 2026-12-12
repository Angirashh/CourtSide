"""Phase 3.1: builds Layer B's denormalized read models for one tournament, once it's
completed -- architecture.md S:7.1, minus the rating step (backlogged, see Phase 3.0's own
note on `app/db/models.py`). Called once from `end_tournament`, in the same transaction as
`finalize_athlete_career_stats`/`finalize_team_athlete_career_stats`.

Scope notes, read before touching this file:
- Team-tie games are read from `LiveMatch` (via `tie_id`) only, not the older
  `LegacyTeamTieGame` table `current_tie_games` also knows how to fall back to. Every
  currently-running tournament already writes team games through `LiveMatch`
  (Phase 2.0.3.5's retargeting); a genuinely old, never-touched-since-cutover tournament's
  `LegacyTeamTieGame` rows are a backfill (Phase 3.2) concern, not this one.
- `placement_label` only ever resolves to 'Champion'/'Runner-up'/'Semi-finalist'/'Group stage'
  (architecture.md's own example set) for a knockout-containing format; nothing finer
  (e.g. "Quarter-finalist") is computed -- there's no established convention for it anywhere
  else in this codebase, and inventing one isn't this sub-step's job. `final_placement` is a
  real 1..N rank only for round-robin/pure-group formats (via `StandingsEngine`, which already
  produces one); it's otherwise only ever 1 or 2 (champion/runner-up), left `None` beyond that
  rather than guessed.
- This does **not** copy `LiveMatch` rows into the `Match` archive table (`matches_v2`,
  architecture.md S:7 step 4) -- that's a separate, not-yet-scoped piece of work; matches stay
  in `live_matches` after close, exactly like today's actual (not yet fully built) behavior.
"""
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional, Tuple, Union

from sqlalchemy.orm import Session

from app.db import models
from app.services.fixture_engine.datatypes import (
    Player as EnginePlayer,
    Match as EngineMatch,
    MatchStage as EngineMatchStage,
)
from app.services.match_lookup import current_individual_matches
from app.services.podium import compute_podium
from app.services.round_labels import build_round_label_fn
from app.services.standings import StandingsEngine
from app.services.team_competition import current_tie_games, game_player_ids, _winner_team_id

IndividualMatch = Union["models.LegacyMatch", "models.LiveMatch"]

# Formats whose bracket has a real knockout stage -- everything else (ROUND_ROBIN, and
# TEAM_FRIENDLY's crossover-only format) gets a full rank from StandingsEngine instead.
_KNOCKOUT_FORMATS = {
    models.TournamentFormat.KNOCKOUT,
    models.TournamentFormat.GROUP_KNOCKOUT,
    models.TournamentFormat.SWISS_KNOCKOUT,
}


@dataclass
class _Participation:
    """One player's involvement in one match/game -- the shared ingredient for a
    `player_match_history` row and for `player_tournament_results`'/`player_profile`'s
    aggregates."""
    entry_id: str
    athlete_id: str
    match_id: str
    played_at: datetime
    stage: str
    round_label: Optional[str]
    court_name: Optional[str]
    match_type: str
    partner_name: Optional[str]
    partner_athlete_id: Optional[str]
    opponent_name: str
    opponent_athlete_id: Optional[str]
    opponent2_athlete_id: Optional[str]
    result: str  # 'W' / 'L' / 'NR'
    result_type: str  # NORMAL / WALKOVER / NO_RESULT
    games: List[dict]  # [{"g":1,"me":21,"opp":18}, ...]
    games_won: int
    games_lost: int
    points_won: int
    points_lost: int


def _normalize_games(match) -> List[dict]:
    """Either match shape (LegacyMatch.scores or LiveMatch.games) into one common
    `[{"s1","s2","winner"}]` list. LegacyMatch never stored a per-game winner, so it's
    inferred from the two scores -- safe, since a badminton game can't end tied."""
    if isinstance(match, models.LegacyMatch):
        return [
            {"s1": g["p1"], "s2": g["p2"], "winner": 1 if g["p1"] > g["p2"] else 2}
            for g in (match.scores or [])
        ]
    return [{"s1": g["s1"], "s2": g["s2"], "winner": g.get("winner")} for g in (match.games or [])]


def _match_sides(match) -> Tuple[List[str], List[str]]:
    """Entry ids on each side -- 1 for singles, 2 for doubles. LegacyMatch never supported
    doubles, so it only ever has one id per side."""
    if isinstance(match, (models.LiveMatch, models.Match)):
        side1 = [e for e in (match.side1_entry1_id, match.side1_entry2_id) if e]
        side2 = [e for e in (match.side2_entry1_id, match.side2_entry2_id) if e]
    else:
        side1 = [match.player1_id] if match.player1_id else []
        side2 = [match.player2_id] if match.player2_id else []
    return side1, side2


def _result_type(match) -> str:
    if match.is_walkover:
        return "WALKOVER"
    if match.is_no_result:
        return "NO_RESULT"
    return "NORMAL"


def _build_participations(
    *,
    match_id: str,
    stage: str,
    round_label: Optional[str],
    court_name: Optional[str],
    match_type: str,
    played_at: Optional[datetime],
    result_type: str,
    side1: List[str], side2: List[str],
    games: List[dict],
    winner_side: Optional[int],  # 1, 2, or None (no-result)
    entries_by_id: Dict[str, "models.Entry"],
) -> List[_Participation]:
    """The part genuinely shared between an individual match and a team-tie game: given both
    sides' entry ids and the outcome, emit one `_Participation` per real (non-placeholder,
    athlete-linked) entry. `winner_side=None` means a no-result -- every participant gets
    result='NR' and zeroed stats, never 'L'."""
    if not side1 or not side2 or played_at is None:
        return []

    games_won = {1: sum(1 for g in games if g["winner"] == 1), 2: sum(1 for g in games if g["winner"] == 2)}
    points = {1: sum(g["s1"] for g in games), 2: sum(g["s2"] for g in games)}
    names = {
        1: " / ".join(entries_by_id[e].name for e in side1 if e in entries_by_id),
        2: " / ".join(entries_by_id[e].name for e in side2 if e in entries_by_id),
    }
    sides = {1: side1, 2: side2}

    out: List[_Participation] = []
    for side, own_ids in sides.items():
        opp_side = 2 if side == 1 else 1
        opp_ids = sides[opp_side]
        opp_athlete_ids = [entries_by_id[e].athlete_id for e in opp_ids if e in entries_by_id and entries_by_id[e].athlete_id]
        if winner_side is None:
            result = "NR"
        else:
            result = "W" if side == winner_side else "L"
        is_real = result != "NR"
        own_games = [{"g": i + 1, "me": g["s1"] if side == 1 else g["s2"], "opp": g["s2"] if side == 1 else g["s1"]} for i, g in enumerate(games)]
        for i, entry_id in enumerate(own_ids):
            entry = entries_by_id.get(entry_id)
            if not entry or not entry.athlete_id:
                continue
            partner_id = own_ids[1 - i] if len(own_ids) > 1 else None
            partner = entries_by_id.get(partner_id) if partner_id else None
            out.append(_Participation(
                entry_id=entry_id, athlete_id=entry.athlete_id, match_id=match_id,
                played_at=played_at, stage=stage, round_label=round_label, court_name=court_name,
                match_type=match_type, partner_name=partner.name if partner else None,
                partner_athlete_id=partner.athlete_id if partner else None,
                opponent_name=names[opp_side] or "TBD",
                opponent_athlete_id=opp_athlete_ids[0] if opp_athlete_ids else None,
                opponent2_athlete_id=opp_athlete_ids[1] if len(opp_athlete_ids) > 1 else None,
                result=result, result_type=result_type,
                games=own_games if is_real else [],
                games_won=games_won[side] if is_real else 0,
                games_lost=games_won[opp_side] if is_real else 0,
                points_won=points[side] if is_real else 0,
                points_lost=points[opp_side] if is_real else 0,
            ))
    return out


def _individual_participations(
    matches: List[IndividualMatch], entries_by_id: Dict[str, "models.Entry"], courts_by_id: Dict[str, str],
    fallback_played_at: datetime,
) -> List[_Participation]:
    completed = [m for m in matches if m.is_completed and not m.is_bye]
    label_fn = build_round_label_fn(completed)
    out: List[_Participation] = []
    for m in completed:
        side1, side2 = _match_sides(m)
        games = _normalize_games(m)
        match_type = "DOUBLES" if len(side1) > 1 or len(side2) > 1 else "SINGLES"
        winner_side = None
        if not m.is_no_result and m.winner_id is not None:
            winner_side = 1 if m.winner_id in side1 else 2 if m.winner_id in side2 else None
        out.extend(_build_participations(
            match_id=m.id, stage=m.stage.value, round_label=label_fn(m.stage, m.round_num, m.group_id),
            court_name=courts_by_id.get(m.court_id), match_type=match_type,
            # Falls back to the tournament's own start date when a match was never actually
            # timestamped (e.g. test fixtures, or data entered by some other means than the
            # normal start/score flow) -- `played_at` is NOT NULL on player_match_history, and
            # silently dropping the participation entirely (the old behavior here) meant a
            # genuinely completed match could vanish from career stats with no trace.
            played_at=m.actual_end_time or m.scheduled_start_time or fallback_played_at,
            result_type=_result_type(m),
            side1=side1, side2=side2, games=games, winner_side=winner_side, entries_by_id=entries_by_id,
        ))
    return out


def _team_participations(
    tournament_id: str, db: Session, entries_by_id: Dict[str, "models.Entry"], courts_by_id: Dict[str, str],
    fallback_played_at: datetime,
) -> List[_Participation]:
    ties = db.query(models.TeamTie).filter(
        models.TeamTie.tournament_id == tournament_id, models.TeamTie.is_completed == True,
    ).all()
    out: List[_Participation] = []
    for tie in ties:
        # current_tie_games (not a direct LiveMatch query) so a tie whose games have already
        # been archived to Match (Phase 2.0.3.6.2, e.g. on a rebuild run some time after the
        # tournament closed) is still found -- a plain LiveMatch-only query would silently
        # return nothing for it, since archiving deletes the LiveMatch rows.
        # Compared via .value, not enum identity -- a LegacyTeamTieGame's `status` is a
        # MatchStatus, not LiveMatchStatus, and the two enum classes never compare `==` even
        # for a matching string value (same reason podium.py compares `.stage.value`).
        games = [g for g in current_tie_games(tie, db) if g.status.value == "COMPLETED"]
        for game in games:
            if game.is_bye:
                continue
            side1 = game_player_ids(game, 1) or []
            side2 = game_player_ids(game, 2) or []
            games_list = _normalize_games(game)
            winner_team = None if game.is_no_result else _winner_team_id(game, tie)
            winner_side = None
            if winner_team is not None:
                winner_side = 1 if winner_team == tie.team1_id else 2 if winner_team == tie.team2_id else None
            round_label = f"{tie.stage.value.title()} R{tie.round_num} · Game {game.order_in_tie or 1}"
            out.extend(_build_participations(
                match_id=game.id, stage=tie.stage.value, round_label=round_label,
                court_name=courts_by_id.get(game.court_id), match_type=game.match_type.value,
                played_at=game.actual_end_time or game.scheduled_start_time or fallback_played_at,
                result_type=_result_type(game),
                side1=side1, side2=side2, games=games_list, winner_side=winner_side, entries_by_id=entries_by_id,
            ))
    return out


def _standings_placements(entries: List["models.Entry"], matches: List[IndividualMatch]) -> Dict[str, Tuple[Optional[int], Optional[str]]]:
    """Full 1..N rank from StandingsEngine, for formats with no knockout stage."""
    engine_players = [EnginePlayer(id=e.id, name=e.name, seed=e.seed or 99) for e in entries]
    engine_matches = [
        EngineMatch(
            id=m.id, round_num=m.round_num, stage=EngineMatchStage(m.stage.value), group_id=m.group_id,
            player1_id=m.player1_id, player2_id=m.player2_id, winner_id=m.winner_id,
            is_completed=m.is_completed, is_no_result=m.is_no_result,
        )
        for m in matches if m.is_completed
    ]
    standings = StandingsEngine.calculate_group_standings(engine_players, engine_matches, group_id=None)
    out: Dict[str, Tuple[Optional[int], Optional[str]]] = {}
    for s in standings:
        label = "Champion" if s.rank == 1 else "Runner-up" if s.rank == 2 else None
        out[s.player_id] = (s.rank, label)
    return out


def _knockout_placements(entries: List["models.Entry"], matches: List[IndividualMatch]) -> Dict[str, Tuple[Optional[int], Optional[str]]]:
    out: Dict[str, Tuple[Optional[int], Optional[str]]] = {}
    champion_id, runner_up_id = compute_podium(matches)
    if champion_id:
        out[champion_id] = (1, "Champion")
    if runner_up_id:
        out[runner_up_id] = (2, "Runner-up")

    ko_matches = [m for m in matches if m.stage.value == "KNOCKOUT"]
    if ko_matches:
        max_round = max(m.round_num for m in ko_matches)
        semis = [m for m in ko_matches if m.round_num == max_round - 1 and m.is_completed and m.winner_id]
        for m in semis:
            loser = m.player2_id if m.player1_id == m.winner_id else m.player1_id
            if loser and loser not in out:
                out[loser] = (None, "Semi-finalist")
        ko_participant_ids = {pid for m in ko_matches for pid in (m.player1_id, m.player2_id) if pid}
        for e in entries:
            if e.id not in out and e.id not in ko_participant_ids:
                out[e.id] = (None, "Group stage")
    return out


def _team_placements(tournament_id: str, entries: List["models.Entry"], db: Session) -> Dict[str, Tuple[Optional[int], Optional[str]]]:
    ties = db.query(models.TeamTie).filter(models.TeamTie.tournament_id == tournament_id).all()
    team_result: Dict[str, Tuple[Optional[int], Optional[str]]] = {}
    ko_ties = [t for t in ties if t.stage.value == "KNOCKOUT"]
    if ko_ties:
        max_round = max(t.round_num for t in ko_ties)
        final = next((t for t in ko_ties if t.round_num == max_round and t.is_completed and t.winner_team_id), None)
        if final:
            runner_up = final.team2_id if final.team1_id == final.winner_team_id else final.team1_id
            team_result[final.winner_team_id] = (1, "Champion")
            if runner_up:
                team_result[runner_up] = (2, "Runner-up")
        semis = [t for t in ko_ties if t.round_num == max_round - 1 and t.is_completed and t.winner_team_id]
        for t in semis:
            loser = t.team2_id if t.team1_id == t.winner_team_id else t.team1_id
            if loser and loser not in team_result:
                team_result[loser] = (None, "Semi-finalist")
        ko_team_ids = {tid for t in ko_ties for tid in (t.team1_id, t.team2_id) if tid}
        all_teams = db.query(models.TournamentTeam).filter(models.TournamentTeam.tournament_id == tournament_id).all()
        for team in all_teams:
            if team.id not in team_result and team.id not in ko_team_ids:
                team_result[team.id] = (None, "Group stage")
    # Else: no knockout tie exists for this tournament (a pure round-robin/group team format) --
    # team_competition.calculate_team_standings could give a full rank here, same idea as
    # _standings_placements above, but no current tournament format actually produces a team
    # tournament with no knockout stage, so this is left unresolved rather than guessed at.

    out: Dict[str, Tuple[Optional[int], Optional[str]]] = {}
    for e in entries:
        if e.team_id and e.team_id in team_result:
            out[e.id] = team_result[e.team_id]
    return out


def _score_summary(games: List[dict]) -> Optional[str]:
    if not games:
        return None
    return ", ".join(f"{g['me']}-{g['opp']}" for g in games)


def _organiser_name(tournament: "models.Tournament", db: Session) -> Optional[str]:
    if not tournament.organiser_id:
        return None
    account = db.query(models.Account).filter(models.Account.id == tournament.organiser_id).first()
    return account.name if account else None


def refresh_player_profile(athlete_id: str, db: Session) -> None:
    """Recomputes `player_profile` for one player from SUM/COUNT over their (now-current)
    `player_tournament_results`/`player_match_history` rows -- across every tournament
    they've ever played, not just the one that triggered this rebuild."""
    athlete = db.query(models.Player).filter(models.Player.id == athlete_id).first()
    if athlete is None:
        return

    results = db.query(models.PlayerTournamentResult).filter(
        models.PlayerTournamentResult.player_id == athlete_id
    ).all()
    history = db.query(models.PlayerMatchHistory).filter(
        models.PlayerMatchHistory.player_id == athlete_id
    ).order_by(models.PlayerMatchHistory.played_at.desc()).all()

    matches_played = sum(r.matches_played for r in results)
    wins = sum(r.wins for r in results)
    losses = sum(r.losses for r in results)
    placements = [r.final_placement for r in results if r.final_placement is not None]

    real_history = [h for h in history if h.result in ("W", "L")]
    recent = real_history[:10]
    recent_form = "".join(h.result for h in recent)
    current_streak = 0
    if recent:
        streak_result = recent[0].result
        for h in recent:
            if h.result != streak_result:
                break
            current_streak += 1
        if streak_result == "L":
            current_streak = -current_streak

    last_tournament = None
    if results:
        latest = max(results, key=lambda r: r.tournament_date)
        last_tournament = {
            "id": latest.tournament_id, "name": latest.tournament_name,
            "date": latest.tournament_date.date().isoformat(),
            "placement": latest.final_placement, "label": latest.placement_label,
        }

    profile = db.query(models.PlayerProfile).filter(models.PlayerProfile.player_id == athlete_id).first()
    if profile is None:
        profile = models.PlayerProfile(player_id=athlete_id)
        db.add(profile)

    profile.display_name = athlete.name
    profile.club_or_city = athlete.club_or_city
    profile.gender = athlete.gender
    profile.dominant_hand = athlete.dominant_hand
    profile.preferred_formats = list(athlete.preferred_formats or [])
    profile.bio = athlete.bio
    profile.tournaments_played = len(results)
    profile.matches_played = matches_played
    profile.wins = wins
    profile.losses = losses
    profile.win_pct = round(100 * wins / matches_played, 2) if matches_played else 0.0
    profile.games_won = sum(r.games_won for r in results)
    profile.games_lost = sum(r.games_lost for r in results)
    profile.points_won = sum(r.points_won for r in results)
    profile.points_lost = sum(r.points_lost for r in results)
    profile.titles = sum(1 for r in results if r.final_placement == 1)
    profile.podiums = sum(1 for r in results if r.final_placement in (1, 2))
    profile.best_placement = min(placements) if placements else None
    profile.current_streak = current_streak
    profile.recent_form = recent_form
    profile.last_played_at = history[0].played_at if history else None
    profile.last_tournament = last_tournament
    profile.updated_at = datetime.utcnow()


def rebuild_tournament_read_models(tournament_id: str, db: Session) -> None:
    """architecture.md S:7.1, minus the rating step. Idempotent -- always deletes this
    tournament's existing rows first, then rebuilds from the normalized core, so re-running it
    (e.g. after a later correction) never duplicates anything. Does not commit; the caller
    (`end_tournament`) commits once for the whole request."""
    tournament = db.query(models.Tournament).filter(models.Tournament.id == tournament_id).first()
    if tournament is None:
        return

    db.query(models.PlayerMatchHistory).filter(models.PlayerMatchHistory.tournament_id == tournament_id).delete()
    db.query(models.PlayerTournamentResult).filter(models.PlayerTournamentResult.tournament_id == tournament_id).delete()
    db.query(models.TournamentSummary).filter(models.TournamentSummary.tournament_id == tournament_id).delete()

    entries = db.query(models.Entry).filter(
        models.Entry.tournament_id == tournament_id, models.Entry.is_placeholder == False,
    ).all()
    entries_by_id = {e.id: e for e in entries}
    courts_by_id = {
        c.id: c.name for c in db.query(models.Court).filter(models.Court.tournament_id == tournament_id).all()
    }
    is_individual = tournament.tournament_type == models.TournamentType.INDIVIDUAL
    fallback_played_at = tournament.starts_at or datetime.utcnow()

    if is_individual:
        matches = current_individual_matches(tournament_id, db)
        participations = _individual_participations(matches, entries_by_id, courts_by_id, fallback_played_at)
        placements = (
            _knockout_placements(entries, matches) if tournament.format in _KNOCKOUT_FORMATS
            else _standings_placements(entries, matches)
        )
        field_size = len(entries)
    else:
        participations = _team_participations(tournament_id, db, entries_by_id, courts_by_id, fallback_played_at)
        placements = _team_placements(tournament_id, entries, db)
        field_size = db.query(models.TournamentTeam).filter(models.TournamentTeam.tournament_id == tournament_id).count()

    by_entry: Dict[str, List[_Participation]] = {}
    for p in participations:
        by_entry.setdefault(p.entry_id, []).append(p)
        db.add(models.PlayerMatchHistory(
            player_id=p.athlete_id, match_id=p.match_id, tournament_id=tournament_id,
            tournament_name=tournament.name, played_at=p.played_at, stage=p.stage,
            round_label=p.round_label, court_name=p.court_name, match_type=p.match_type,
            partner_player_id=p.partner_athlete_id, partner_name=p.partner_name,
            opponent_player_id=p.opponent_athlete_id, opponent_name=p.opponent_name,
            opponent2_player_id=p.opponent2_athlete_id,
            result=p.result, result_type=p.result_type, score_summary=_score_summary(p.games),
            games=p.games, games_won=p.games_won, games_lost=p.games_lost,
            points_won=p.points_won, points_lost=p.points_lost,
        ))

    affected_athlete_ids = set()
    for entry in entries:
        if not entry.athlete_id:
            continue
        affected_athlete_ids.add(entry.athlete_id)
        parts = [p for p in by_entry.get(entry.id, []) if p.result != "NR"]
        placement, label = placements.get(entry.id, (None, None))
        db.add(models.PlayerTournamentResult(
            player_id=entry.athlete_id, tournament_id=tournament_id,
            tournament_name=tournament.name,
            tournament_date=tournament.starts_at or datetime.utcnow(),
            category=tournament.category.value if tournament.category else None,
            format=tournament.format.value if tournament.format else None,
            venue=tournament.venue, entry_id=entry.id, seed=entry.seed,
            field_size=field_size, final_placement=placement, placement_label=label,
            matches_played=len(parts), wins=sum(1 for p in parts if p.result == "W"),
            losses=sum(1 for p in parts if p.result == "L"),
            games_won=sum(p.games_won for p in parts), games_lost=sum(p.games_lost for p in parts),
            points_won=sum(p.points_won for p in parts), points_lost=sum(p.points_lost for p in parts),
        ))

    unique_matches = {p.match_id for p in participations}
    # champion/podium/standings/bracket are left unpopulated this sub-step, deliberately, not
    # by oversight: nothing reads tournament_summary yet (3.3's endpoint switch is what would
    # first consume it), and champion/podium alone would need different shapes for INDIVIDUAL
    # (a player) vs TEAM (a team) -- building that well, plus the full standings/bracket JSON,
    # is a real, separable follow-up once something actually depends on it, not scope creep to
    # defer here. `field_size`/`matches_played`/`stats` are populated now because they're cheap
    # and format-agnostic.
    db.add(models.TournamentSummary(
        tournament_id=tournament_id, name=tournament.name, starts_at=tournament.starts_at,
        venue=tournament.venue, category=tournament.category.value if tournament.category else None,
        format=tournament.format.value if tournament.format else None,
        tournament_type=tournament.tournament_type.value,
        organiser_name=_organiser_name(tournament, db),
        field_size=field_size, matches_played=len(unique_matches),
        champion=None, podium=None, standings=None, bracket=None,
        stats={
            "total_matches": len(unique_matches),
            "total_points": sum(p.points_won for p in participations),
        },
        closed_at=datetime.utcnow(), version=1,
    ))

    # refresh_player_profile reads PlayerTournamentResult/PlayerMatchHistory back out via a
    # fresh query -- explicit flush rather than relying on the session's autoflush setting
    # (disabled in this project's own test harness, tests/conftest.py) to make those rows
    # visible first.
    db.flush()
    for athlete_id in affected_athlete_ids:
        refresh_player_profile(athlete_id, db)
