from datetime import datetime
from typing import List, Optional, Set
from sqlalchemy.orm import Session

from app.db import models
from app.services.fixture_engine.datatypes import (
    Player as EnginePlayer,
    Match as EngineMatch,
    MatchStage as EngineMatchStage,
)
from app.services.fixture_engine.fixture_engine import FixtureEngine
from app.services.standings import StandingsEngine
from app.services import athlete_cache


def scores_to_games(scores: Optional[List[dict]]) -> list:
    """Converts the old [{"p1":21,"p2":18}] score shape (still what routes_matches.py's
    MatchScoreSubmission hands in) into LiveMatch.games's shape
    ([{"g":1,"s1":21,"s2":18,"winner":1}]) -- keeps finalize_match_result's public signature
    unchanged while it writes the new column."""
    if not scores:
        return []
    games = []
    for idx, s in enumerate(scores, start=1):
        s1, s2 = s.get("p1", 0), s.get("p2", 0)
        winner = 1 if s1 > s2 else (2 if s2 > s1 else None)
        games.append({"g": idx, "s1": s1, "s2": s2, "winner": winner})
    return games


def _to_engine_match(m: models.LiveMatch) -> EngineMatch:
    """LiveMatch -> the fixture engine's own Match dataclass -- the one conversion point
    standings.py/fixture_engine need, since their internal vocabulary (player1_id/player2_id/
    winner_id/is_completed/is_no_result) is deliberately untouched by Phase 2.0.3. Only valid
    for individual-tournament rows (tie_id is None); a folded-in team-tie game's `stage`
    (FRIENDLY) has no EngineMatchStage equivalent, but nothing here ever feeds one in."""
    return EngineMatch(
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


def _promote_if_both_resolved(match: models.LiveMatch) -> None:
    """Once both sides of a previously-TBD slot are resolved, a match that already has a
    court/time slot (the solver assigns one regardless of TBD-ness at generation time) is
    now actually playable -- promote it out of PENDING. A still-PENDING match with no
    court/time yet stays PENDING; nothing here ever regresses SCHEDULED/IN_PROGRESS/COMPLETED."""
    if (
        match.side1_entry1_id is not None
        and match.side2_entry1_id is not None
        and match.status == models.LiveMatchStatus.PENDING
        and (match.scheduled_start or match.court_id)
    ):
        match.status = models.LiveMatchStatus.SCHEDULED


def finalize_match_result(
    match: models.LiveMatch,
    winner_id: str,
    db: Session,
    scores: Optional[List[dict]] = None,
    is_walkover: bool = False,
) -> None:
    """
    Single entry point for resolving a match, whether by a real submitted score or an
    automatic walkover. Handles knockout winner propagation and group/Swiss stage
    transitions identically either way.
    """
    if winner_id == match.side1_entry1_id:
        match.winner_side = 1
    elif winner_id == match.side2_entry1_id:
        match.winner_side = 2
    else:
        match.winner_side = None
    match.games = scores_to_games(scores)
    match.status = models.LiveMatchStatus.COMPLETED
    match.actual_end = datetime.utcnow()
    match.result_type = models.MatchResultType.WALKOVER if is_walkover else models.MatchResultType.NORMAL
    db.flush()

    _propagate_knockout_winner(match, db)
    if match.stage == models.LiveMatchStage.GROUP:
        _check_and_transition_groups(match.tournament_id, db)
    elif match.stage == models.LiveMatchStage.SWISS:
        _check_and_transition_swiss(match.tournament_id, match.round_num, db)


def mark_match_no_result(match: models.LiveMatch, db: Session) -> None:
    """
    Resolves a match where neither player showed up to play it: no winner, no scores,
    excluded entirely from standings/career stats (see StandingsEngine). Deliberately
    separate from finalize_match_result rather than threading winner_id=None through it --
    there's no knockout winner to propagate and no group/Swiss transition to check, since
    this only ever applies to ROUND_ROBIN/CROSSOVER matches (enforced by the caller).
    """
    match.winner_side = None
    match.games = []
    match.status = models.LiveMatchStatus.COMPLETED
    match.actual_end = datetime.utcnow()
    match.result_type = models.MatchResultType.NO_RESULT
    db.flush()


def resolve_pending_walkovers(tournament_id: str, db: Session) -> List[models.LiveMatch]:
    """
    Auto-completes any pending match where both participants are resolved (non-TBD)
    players and exactly one of them has withdrawn. Runs to a fixed point, since
    walking over one match can propagate a winner into a downstream match that is
    itself now resolvable (e.g. the new opponent also withdrew).

    Matches where BOTH participants have withdrawn are left pending — there's no
    winner to advance automatically, and that's rare enough to need an organiser's
    manual call instead of a guessed one.
    """
    withdrawn_ids = {
        row[0] for row in db.query(models.Entry.id).filter(
            models.Entry.tournament_id == tournament_id,
            models.Entry.is_withdrawn == True,
        ).all()
    }
    if not withdrawn_ids:
        return []

    resolved: List[models.LiveMatch] = []
    while True:
        # Both sides already resolved (non-NULL side*_entry1_id) is now a direct SQL filter --
        # a still-TBD slot has side*_entry1_id NULL, so it's excluded here already, unlike the
        # old is_bye/player*_id.startswith("TBD") checks this replaced.
        pending = db.query(models.LiveMatch).filter(
            models.LiveMatch.tournament_id == tournament_id,
            models.LiveMatch.tie_id.is_(None),
            models.LiveMatch.status != models.LiveMatchStatus.COMPLETED,
            models.LiveMatch.side1_entry1_id.isnot(None),
            models.LiveMatch.side2_entry1_id.isnot(None),
        ).all()

        progressed = False
        for match in pending:
            # Re-check freshly: an earlier match finalized in this same pass may have
            # mutated this object in place.
            if match.is_completed:
                continue

            p1, p2 = match.side1_entry1_id, match.side2_entry1_id
            p1_out, p2_out = p1 in withdrawn_ids, p2 in withdrawn_ids
            if p1_out == p2_out:
                continue  # neither withdrew, or both did (unresolvable automatically)

            winner_id = p2 if p1_out else p1
            finalize_match_result(match, winner_id, db, scores=None, is_walkover=True)
            resolved.append(match)
            progressed = True

        if not progressed:
            break

    return resolved


# =====================================================================
# WINNER PROPAGATION & GROUP STAGE TRANSITION
# =====================================================================
def _propagate_knockout_winner(completed_match: models.LiveMatch, db: Session):
    """Replaces downstream knockout placeholders with the winner of the completed match."""
    tournament_id = completed_match.tournament_id

    # Strip tournament_id prefix to get the base match key (e.g., 'KO_R1_M1') -- only needed
    # for the match's own id, which schedule generation still scopes; side*_source itself is
    # never tournament-scoped (Phase 2.0.3.2 dropped that -- it's a plain text column, not a
    # placeholder Entry's globally-unique id, so there's nothing to disambiguate).
    match_suffix = completed_match.id
    if match_suffix.startswith(f"{tournament_id}_"):
        match_suffix = match_suffix[len(tournament_id) + 1:]

    candidates: Set[str] = {f"TBD_{match_suffix}_Win"}

    # If match starts with KO_, also check without prefix (e.g., 'KO_R1_M1' -> 'R1_M1')
    if match_suffix.startswith("KO_"):
        candidates.add(f"TBD_{match_suffix[3:]}_Win")

    # Map Semifinals (Knockout Round 1) to TBD_SF1_Win / TBD_SF2_Win
    if completed_match.stage == models.LiveMatchStage.KNOCKOUT and completed_match.round_num == 1:
        ko_r1_matches = db.query(models.LiveMatch).filter(
            models.LiveMatch.tournament_id == tournament_id,
            models.LiveMatch.tie_id.is_(None),
            models.LiveMatch.stage == models.LiveMatchStage.KNOCKOUT,
            models.LiveMatch.round_num == 1
        ).order_by(models.LiveMatch.id.asc()).all()

        for m_idx, m in enumerate(ko_r1_matches, start=1):
            if m.id == completed_match.id:
                candidates.add(f"TBD_SF{m_idx}_Win")

    downstream_matches = db.query(models.LiveMatch).filter(
        models.LiveMatch.tournament_id == tournament_id,
        models.LiveMatch.tie_id.is_(None),
        models.LiveMatch.stage == models.LiveMatchStage.KNOCKOUT,
        (models.LiveMatch.side1_source.in_(candidates)) | (models.LiveMatch.side2_source.in_(candidates))
    ).all()

    for d_match in downstream_matches:
        if d_match.side1_source in candidates:
            d_match.side1_entry1_id = completed_match.winner_id
            d_match.side1_source = None
        if d_match.side2_source in candidates:
            d_match.side2_entry1_id = completed_match.winner_id
            d_match.side2_source = None
        _promote_if_both_resolved(d_match)

    db.flush()


def _check_and_transition_groups(tournament_id: str, db: Session):
    """Calculates pool standings and advances top 2 of each group (excluding withdrawals) to Knockout."""
    remaining_group_matches = db.query(models.LiveMatch).filter(
        models.LiveMatch.tournament_id == tournament_id,
        models.LiveMatch.tie_id.is_(None),
        models.LiveMatch.stage == models.LiveMatchStage.GROUP,
        models.LiveMatch.status != models.LiveMatchStatus.COMPLETED
    ).count()

    if remaining_group_matches == 0:
        players = db.query(models.Entry).filter(
            models.Entry.tournament_id == tournament_id,
            models.Entry.is_placeholder == False
        ).all()
        withdrawn_ids = {p.id for p in players if p.is_withdrawn}

        all_group_matches = db.query(models.LiveMatch).filter(
            models.LiveMatch.tournament_id == tournament_id,
            models.LiveMatch.tie_id.is_(None),
            models.LiveMatch.stage == models.LiveMatchStage.GROUP
        ).all()

        groups = set(m.group_id for m in all_group_matches if m.group_id)
        qualifiers = []

        for gid in sorted(groups):
            pool_matches = [m for m in all_group_matches if m.group_id == gid]
            pool_player_ids = {m.player1_id for m in pool_matches} | {m.player2_id for m in pool_matches}

            pool_players = [
                EnginePlayer(id=p.id, name=p.name, seed=p.seed or 99)
                for p in players if p.id in pool_player_ids
            ]

            engine_matches = [_to_engine_match(m) for m in pool_matches]

            standings = StandingsEngine.calculate_group_standings(pool_players, engine_matches, group_id=gid)
            # A withdrawn player's played matches still count toward everyone else's standings,
            # but they themselves can't advance even if their frozen record would qualify them.
            eligible_standings = [s for s in standings if s.player_id not in withdrawn_ids]
            for s in eligible_standings[:2]:
                qualifiers.append(s.player_id)

        for idx, qual_id in enumerate(qualifiers, start=1):
            # Both spellings: the group-stage generator uses "TBD_Seed_{i}" (underscore) while
            # the Swiss one uses "TBD_Seed{i}" (no underscore) -- a pre-existing, unrelated
            # inconsistency in the fixture engine's own placeholder naming (Phase 2.0.3 doesn't
            # touch that), so both are checked defensively same as the old code did.
            seed_placeholders = [f"TBD_Seed_{idx}", f"TBD_Seed{idx}"]

            ko_matches = db.query(models.LiveMatch).filter(
                models.LiveMatch.tournament_id == tournament_id,
                models.LiveMatch.tie_id.is_(None),
                models.LiveMatch.stage == models.LiveMatchStage.KNOCKOUT,
                (models.LiveMatch.side1_source.in_(seed_placeholders)) |
                (models.LiveMatch.side2_source.in_(seed_placeholders))
            ).all()

            for km in ko_matches:
                if km.side1_source in seed_placeholders:
                    km.side1_entry1_id = qual_id
                    km.side1_source = None
                if km.side2_source in seed_placeholders:
                    km.side2_entry1_id = qual_id
                    km.side2_source = None
                _promote_if_both_resolved(km)

        db.flush()


# =====================================================================
# SWISS ROUND AUTOMATION & TIEBREAKING
# =====================================================================
def _check_and_transition_swiss(tournament_id: str, current_round: int, db: Session):
    """
    Checks if all matches in the current Swiss round have completed.
    - If yes & more Swiss rounds remain: generates Round N+1 pairings and populates court slots.
    - If yes & final Swiss round: seeds top qualifiers into the Knockout stage.
    Withdrawn players are excluded from future pairing/qualification, but their already
    -completed matches still feed everyone else's Buchholz/Sonneborn-Berger tiebreaks.
    """
    remaining_in_round = db.query(models.LiveMatch).filter(
        models.LiveMatch.tournament_id == tournament_id,
        models.LiveMatch.tie_id.is_(None),
        models.LiveMatch.stage == models.LiveMatchStage.SWISS,
        models.LiveMatch.round_num == current_round,
        models.LiveMatch.status != models.LiveMatchStatus.COMPLETED
    ).count()

    if remaining_in_round > 0:
        return  # Other matches in this round are still ongoing

    real_players = db.query(models.Entry).filter(
        models.Entry.tournament_id == tournament_id,
        models.Entry.is_placeholder == False
    ).all()
    withdrawn_ids = {p.id for p in real_players if p.is_withdrawn}

    completed_swiss_matches = db.query(models.LiveMatch).filter(
        models.LiveMatch.tournament_id == tournament_id,
        models.LiveMatch.tie_id.is_(None),
        models.LiveMatch.stage == models.LiveMatchStage.SWISS,
        models.LiveMatch.status == models.LiveMatchStatus.COMPLETED
    ).all()

    engine_players = [
        EnginePlayer(id=p.id, name=p.name, seed=p.seed or 99)
        for p in real_players
    ]

    engine_matches = [_to_engine_match(m) for m in completed_swiss_matches]

    standings = StandingsEngine.calculate_swiss_standings(engine_players, engine_matches)

    max_round_row = db.query(models.LiveMatch.round_num).filter(
        models.LiveMatch.tournament_id == tournament_id,
        models.LiveMatch.tie_id.is_(None),
        models.LiveMatch.stage == models.LiveMatchStage.SWISS
    ).order_by(models.LiveMatch.round_num.desc()).first()

    if not max_round_row:
        return

    max_swiss_round = max_round_row[0]
    next_round = current_round + 1

    if next_round <= max_swiss_round:
        # -------------------------------------------------------------
        # CASE A: Generate Next Swiss Round Pairings (withdrawn players excluded)
        # -------------------------------------------------------------
        # The pairing engine needs each player's real score, opponent history and bye
        # history; without them every round would be paired as if it were round 1.
        standing_by_id = {s.player_id: s for s in standings}
        bye_recipients = {
            m.player1_id for m in completed_swiss_matches if m.is_bye and m.player1_id
        }
        for p in engine_players:
            st = standing_by_id[p.id]
            p.points = st.match_points
            p.games_won = st.games_won
            p.games_lost = st.games_lost
            p.points_won = st.points_won
            p.points_lost = st.points_lost
            p.opponents_played = set(st.opponents_played)
            p.received_bye = p.id in bye_recipients

        standing_order = {s.player_id: idx for idx, s in enumerate(standings)}
        pairing_players = [p for p in engine_players if p.id not in withdrawn_ids]
        pairing_players.sort(key=lambda p: standing_order.get(p.id, 999))

        engine = FixtureEngine()
        next_fixtures = engine.generate_swiss_round(
            players=pairing_players,
            round_num=next_round
        )
        bye_fixture = next((f for f in next_fixtures if f.is_bye), None)
        # Best-ranked pairings take the earliest court slots.
        played_fixtures = sorted(
            (f for f in next_fixtures if not f.is_bye),
            key=lambda f: min(standing_order.get(f.player1_id, 999), standing_order.get(f.player2_id, 999)),
        )

        round_slots = db.query(models.LiveMatch).filter(
            models.LiveMatch.tournament_id == tournament_id,
            models.LiveMatch.tie_id.is_(None),
            models.LiveMatch.stage == models.LiveMatchStage.SWISS,
            models.LiveMatch.round_num == next_round
        ).order_by(models.LiveMatch.scheduled_start.asc(), models.LiveMatch.id.asc()).all()
        play_slots = [m for m in round_slots if not m.is_bye]
        bye_slots = [m for m in round_slots if m.is_bye]
        if bye_fixture and not bye_slots and len(play_slots) > len(played_fixtures):
            # Schedules generated before bye slots existed pad every round to an even field.
            # The old code flipped a stored is_bye boolean here as a working marker before
            # finalizing a few lines below; that column doesn't exist anymore (is_bye is now a
            # derived property), so the spare slot is just tracked locally instead and
            # finalized directly when the bye assignment happens below.
            spare = play_slots.pop()
            bye_slots.append(spare)

        for slot, fixture in zip(play_slots, played_fixtures):
            slot.side1_entry1_id = fixture.player1_id
            slot.side2_entry1_id = fixture.player2_id
            slot.side1_source = None
            slot.side2_source = None
            _promote_if_both_resolved(slot)

        if bye_fixture and bye_slots:
            bye_slot = bye_slots.pop(0)
            bye_slot.side1_entry1_id = bye_fixture.player1_id
            bye_slot.side1_source = None
            bye_slot.side2_entry1_id = None
            bye_slot.side2_source = None
            bye_slot.status = models.LiveMatchStatus.COMPLETED
            bye_slot.result_type = models.MatchResultType.BYE
            bye_slot.winner_side = 1

        # A withdrawal shrinks the field, so some pre-built slots may have no fixture left
        # to hold; drop them so the round can actually finish.
        for unused in play_slots[len(played_fixtures):] + bye_slots:
            db.delete(unused)

        db.flush()

    else:
        # -------------------------------------------------------------
        # CASE B: Final Swiss Round Completed -> Populate Knockout (withdrawn players excluded)
        # -------------------------------------------------------------
        qualifying_standings = [s for s in standings if s.player_id not in withdrawn_ids]
        for rank_idx, standing in enumerate(qualifying_standings, start=1):
            seed_placeholders = [f"TBD_Seed{rank_idx}", f"TBD_Seed_{rank_idx}"]

            ko_matches = db.query(models.LiveMatch).filter(
                models.LiveMatch.tournament_id == tournament_id,
                models.LiveMatch.tie_id.is_(None),
                models.LiveMatch.stage == models.LiveMatchStage.KNOCKOUT,
                (models.LiveMatch.side1_source.in_(seed_placeholders)) |
                (models.LiveMatch.side2_source.in_(seed_placeholders))
            ).all()

            for km in ko_matches:
                if km.side1_source in seed_placeholders:
                    km.side1_entry1_id = standing.player_id
                    km.side1_source = None
                if km.side2_source in seed_placeholders:
                    km.side2_entry1_id = standing.player_id
                    km.side2_source = None
                _promote_if_both_resolved(km)

        db.flush()


def _current_individual_matches(tournament_id: str, db: Session) -> List[models.LiveMatch]:
    """Same Phase 2.0.3 transition policy as routes_tournaments.py's
    _current_individual_matches: prefer LegacyMatch (a tournament scheduled before the
    cutover) if it has rows, else LiveMatch. Duplicated locally rather than imported --
    importing from routes_tournaments.py here would be a backwards services->api dependency
    and risks a circular import (that module already imports finalize_athlete_career_stats
    from this one)."""
    legacy = db.query(models.LegacyMatch).filter(models.LegacyMatch.tournament_id == tournament_id).all()
    if legacy:
        return legacy
    return db.query(models.LiveMatch).filter(
        models.LiveMatch.tournament_id == tournament_id,
        models.LiveMatch.tie_id.is_(None),
    ).all()


def finalize_athlete_career_stats(tournament_id: str, db: Session) -> None:
    """
    Rolls this tournament's final results into each participant's career Athlete totals.
    Called once from end_tournament — safe to call only once since that route's own
    IN_PROGRESS guard prevents a tournament from being ended twice.
    """
    players = db.query(models.Entry).filter(
        models.Entry.tournament_id == tournament_id,
        models.Entry.is_placeholder == False,
    ).all()
    matches = _current_individual_matches(tournament_id, db)
    completed_matches = [m for m in matches if m.is_completed]

    engine_players = [EnginePlayer(id=p.id, name=p.name, seed=p.seed or 99) for p in players]
    engine_matches = [
        EngineMatch(
            id=m.id, round_num=m.round_num, stage=EngineMatchStage(m.stage.value),
            group_id=m.group_id, player1_id=m.player1_id, player2_id=m.player2_id,
            winner_id=m.winner_id, is_completed=m.is_completed, is_no_result=m.is_no_result,
        )
        for m in completed_matches
    ]

    # group_id=None + no stage filter in calculate_group_standings means this tallies
    # every completed match regardless of stage (group/Swiss/knockout) in one pass —
    # exactly the full-tournament per-player win/loss record we want.
    standings = StandingsEngine.calculate_group_standings(engine_players, engine_matches, group_id=None)
    standing_by_player_id = {s.player_id: s for s in standings}

    for player in players:
        if not player.athlete_id:
            continue
        athlete = db.query(models.Player).filter(models.Player.id == player.athlete_id).first()
        if not athlete:
            continue
        standing = standing_by_player_id.get(player.id)
        if standing:
            athlete.matches_played += standing.matches_played
            athlete.matches_won += standing.matches_won
            athlete.matches_lost += standing.matches_lost
        athlete.tournaments_played += 1
        # This is the one moment career totals/history change for this athlete -- drop their
        # cached profile response (routes_athletes.py) so the next read rebuilds it fresh.
        athlete_cache.invalidate(athlete.id)
