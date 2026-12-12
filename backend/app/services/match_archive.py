"""architecture.md S:7 step 4 -- the "close pipeline" step that moves a tournament's matches
from `live_matches` (active) to `matches_v2`/`Match` (archived), once it closes.

This has never run as part of the live app before (Phase 2.0.3.6 scoping, 2026-12-12) --
`matches_v2` was only ever populated once, by the one-time Phase 2.0.2 backfill script. This
module is the real, ongoing version of that step: called from `end_tournament`, after
everything else that still needs to read `LiveMatch` for this tournament (career-stat
finalization, Layer B's `rebuild_tournament_read_models`) has already run.
"""
from sqlalchemy.orm import Session

from app.db import models


def _side_names(entries_by_id, entry1_id, entry2_id, source) -> str:
    names = [entries_by_id[e].name for e in (entry1_id, entry2_id) if e and e in entries_by_id]
    if names:
        return " / ".join(names)
    return source or "TBD"


def archive_tournament_matches(tournament_id: str, db: Session) -> None:
    """Copies every `LiveMatch` row for this tournament (individual matches and team-tie
    games alike -- both live in this one table, distinguished only by `tie_id`) into `Match`,
    denormalizing side names/court name so the archive reads standalone, then deletes the
    `LiveMatch` rows -- `live_matches` holds only still-active tournaments' matches by design.

    Each archived row keeps its own id rather than getting a fresh one, so `MatchPoint.match_id`
    (deliberately FK-less, specifically so a point row survives this exact move) still resolves
    to the same logical match afterward. No-ops if there's nothing to archive (e.g. a
    tournament whose matches were already on `LegacyMatch` throughout, never touched by the
    live engine)."""
    live_rows = db.query(models.LiveMatch).filter(models.LiveMatch.tournament_id == tournament_id).all()
    if not live_rows:
        return

    entries_by_id = {
        e.id: e for e in db.query(models.Entry).filter(models.Entry.tournament_id == tournament_id).all()
    }
    courts_by_id = {
        c.id: c.name for c in db.query(models.Court).filter(models.Court.tournament_id == tournament_id).all()
    }

    for m in live_rows:
        db.add(models.Match(
            id=m.id, tournament_id=m.tournament_id, tie_id=m.tie_id, order_in_tie=m.order_in_tie,
            match_type=m.match_type, stage=m.stage, round_num=m.round_num, group_id=m.group_id,
            bracket_pos=m.bracket_pos,
            side1_entry1_id=m.side1_entry1_id, side1_entry2_id=m.side1_entry2_id,
            side2_entry1_id=m.side2_entry1_id, side2_entry2_id=m.side2_entry2_id,
            side1_source=m.side1_source, side2_source=m.side2_source,
            status=m.status, result_type=m.result_type, winner_side=m.winner_side,
            games=m.games, last_seq=m.last_seq,
            court_id=m.court_id, scheduled_start=m.scheduled_start, scheduled_end=m.scheduled_end,
            actual_start=m.actual_start, actual_end=m.actual_end, operator_id=m.operator_id,
            side1_names=_side_names(entries_by_id, m.side1_entry1_id, m.side1_entry2_id, m.side1_source),
            side2_names=_side_names(entries_by_id, m.side2_entry1_id, m.side2_entry2_id, m.side2_source),
            court_name=courts_by_id.get(m.court_id),
        ))

    # Flush the inserts before deleting -- both tables share the same primary key values, so a
    # delete-then-insert ordering would (harmlessly but needlessly) make the id briefly absent
    # from both tables; insert-then-delete never does.
    db.flush()
    for m in live_rows:
        db.delete(m)
