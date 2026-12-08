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
    its real data during the Phase 2.0.3 transition: `LegacyMatch` if generated before the
    cutover (and not regenerated since), else `LiveMatch`. Prefers `LegacyMatch` when both are
    non-empty rather than guessing from recency, since Phase 2.0.2's one-time backfill left a
    stale `LiveMatch` copy alongside every pre-cutover tournament's still-current `LegacyMatch`
    rows -- regenerating (which clears whichever table held the prior data) is what actually
    flips a tournament over. Callers that already have `tournament.matches` loaded can check
    that first and skip calling this at all; this always does a fresh query."""
    legacy = db.query(models.LegacyMatch).filter(models.LegacyMatch.tournament_id == tournament_id).all()
    if legacy:
        return legacy
    return db.query(models.LiveMatch).filter(
        models.LiveMatch.tournament_id == tournament_id,
        models.LiveMatch.tie_id.is_(None),
    ).all()
