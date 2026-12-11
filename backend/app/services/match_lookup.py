"""Shared Phase 2.0.3 transition helper: which table holds a tournament's real individual-
match data right now. Pulled out to its own module once three call sites
(match_progression.py, routes_tournaments.py, routes_public.py) needed the exact same logic --
a plain services module so both the api and services layers can import it with no circularity.
"""
from typing import List, Union

from sqlalchemy.orm import Session

from app.db import models


def current_individual_matches(tournament_id: str, db: Session) -> List[Union["models.LegacyMatch", "models.LiveMatch"]]:
    """Individual (non-team) matches for a tournament, from whichever table currently holds
    its real data: `LiveMatch` if it holds any rows, else `LegacyMatch`.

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
    every GET still read the untouched `LegacyMatch` row stuck on `SCHEDULED`)."""
    live = db.query(models.LiveMatch).filter(
        models.LiveMatch.tournament_id == tournament_id,
        models.LiveMatch.tie_id.is_(None),
    ).all()
    if live:
        return live
    return db.query(models.LegacyMatch).filter(models.LegacyMatch.tournament_id == tournament_id).all()
