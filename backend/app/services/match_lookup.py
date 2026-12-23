"""Shared Phase 2.0.3 transition helper: which table holds a tournament's real individual-
match data right now. Pulled out to its own module once three call sites
(match_progression.py, routes_tournaments.py, routes_public.py) needed the exact same logic --
a plain services module so both the api and services layers can import it with no circularity.
"""
from typing import List, Union

from sqlalchemy.orm import Session

from app.db import models


def current_individual_matches(
    tournament_id: str, db: Session,
) -> List[Union["models.LegacyMatch", "models.LiveMatch", "models.Match"]]:
    """Individual (non-team) matches for a tournament, from whichever table currently holds
    its real data: `LiveMatch` (active) first, then `Match` (archived at close, Phase
    2.0.3.6.2), then `LegacyMatch` (final fallback for anything never migrated off it at all).

    Prefers `LiveMatch` first (flipped 2026-12-11, see PLAN.md) because every match-mutating
    action (`start_match`/`start_live_match`, scoring, the point-tapper, etc.) was retargeted
    onto `LiveMatch` exclusively back in Phase 2.0.3.3, regardless of which table a tournament's
    schedule was originally generated into. A tournament whose matches still live in
    `LegacyMatch` only gets there because nothing has mutated them since -- most commonly
    because the one-time Phase 2.0.2 backfill routed a `COMPLETED` tournament's rows into the
    archive table (`matches_v2`) instead of `LiveMatch`, leaving `LiveMatch` genuinely empty for
    it (completed tournaments are never mutated again, so this is permanent and safe, not a
    race). A tournament whose backfill *did* land in `LiveMatch` (anything not completed at
    backfill time) must prefer it, or any start/score action since would be invisible to every
    reader here -- the exact bug this flip fixes (a `LiveMatch` row showing `IN_PROGRESS` while
    every GET still read the untouched `LegacyMatch` row stuck on `SCHEDULED`).

    `Match` comes second (added 2026-12-12, Phase 2.0.3.6.2/.3): once `end_tournament` starts
    archiving a tournament's matches there and deleting the `LiveMatch` rows, `LiveMatch` goes
    empty for it going forward and this is what picks up the real data instead. `LegacyMatch`
    stays as the last resort for a tournament whose schedule predates the live engine entirely
    and was never regenerated -- its own rows are frozen in place until Phase 2.0.4 drops the
    table outright."""
    live = db.query(models.LiveMatch).filter(
        models.LiveMatch.tournament_id == tournament_id,
        models.LiveMatch.tie_id.is_(None),
    ).all()
    if live:
        return live
    archived = db.query(models.Match).filter(
        models.Match.tournament_id == tournament_id,
        models.Match.tie_id.is_(None),
    ).all()
    if archived:
        return archived
    return db.query(models.LegacyMatch).filter(models.LegacyMatch.tournament_id == tournament_id).all()
