"""Phase 2.1's startup state rebuild. See docs/architecture.md S:6.4.

Runs once at app startup (`main.py`'s lifespan, 2.1.7): for every tournament still
`IN_PROGRESS`, loads its `LiveMatch` rows and the latest `match_points` row per match, and
populates a `LiveStore` with the resulting `LiveMatchState` -- so a server restart mid-
tournament doesn't lose the live view. An operator's own outbox (resending its latest payload
on reconnect, architecture.md S:6.3) fills any gap narrower than this.

Only `LiveMatch` is read here, never the legacy `Match`/`TeamTieGame` tables -- a tournament
still on those was never going through this engine's durable actions in the first place
(`routes.py`, 2.1.5), so there is nothing of this engine's to recover for it. Team-tie games
need no special-casing either: they're `LiveMatch` rows too (via `tie_id`), so the same query
and state-building logic covers both individual matches and team games uniformly, same as
everywhere else in this rework.
"""
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session, joinedload

from app.db import models
from app.live.state import LiveMatchState
from app.live.store import LiveStore


def rebuild_state_on_startup(store: LiveStore, db: Session) -> int:
    """Populates `store` from the database. Returns how many matches were recovered (for
    startup logging -- left to the caller, 2.1.7, same as every other policy-free module in
    this package)."""
    tournament_ids = [
        row[0] for row in db.query(models.Tournament.id).filter(
            models.Tournament.status == models.TournamentStatus.IN_PROGRESS
        ).all()
    ]
    if not tournament_ids:
        return 0

    live_matches = (
        db.query(models.LiveMatch)
        .options(
            joinedload(models.LiveMatch.court),
            joinedload(models.LiveMatch.side1_entry1),
            joinedload(models.LiveMatch.side1_entry2),
            joinedload(models.LiveMatch.side2_entry1),
            joinedload(models.LiveMatch.side2_entry2),
        )
        .filter(models.LiveMatch.tournament_id.in_(tournament_ids))
        .all()
    )
    if not live_matches:
        return 0

    latest_points = _latest_point_per_match(db, [m.id for m in live_matches])
    for live_match in live_matches:
        store.upsert_match(build_match_state(live_match, latest_points.get(live_match.id)))
    return len(live_matches)


def get_or_recover_match(match_id: str, store: LiveStore, db: Session) -> Optional[LiveMatchState]:
    """One match's current state, preferring the in-memory store (the freshest source --
    may be ahead of the database if a point was just tapped) and falling back to rebuilding
    it from the database -- the same policy as `rebuild_state_on_startup`, scoped to one
    match. Also warms the store with the rebuilt state, so a later call (or the flush loop)
    doesn't redo this DB work. Used by `routes.py`'s operator endpoints (2.1.5) so a match
    works correctly even if it was never swept up by the startup recovery (e.g. a tournament
    that only just started, between one lifespan and the next)."""
    state = store.get_match(match_id)
    if state is not None:
        return state

    live_match = (
        db.query(models.LiveMatch)
        .options(
            joinedload(models.LiveMatch.court),
            joinedload(models.LiveMatch.side1_entry1),
            joinedload(models.LiveMatch.side1_entry2),
            joinedload(models.LiveMatch.side2_entry1),
            joinedload(models.LiveMatch.side2_entry2),
        )
        .filter(models.LiveMatch.id == match_id)
        .first()
    )
    if live_match is None:
        return None

    latest_points = _latest_point_per_match(db, [match_id])
    state = build_match_state(live_match, latest_points.get(match_id))
    store.upsert_match(state)
    return state


def _latest_point_per_match(db: Session, match_ids: List[str]) -> Dict[str, models.MatchPoint]:
    """architecture.md S:6.4's recovery query: one row per `match_id`, the one with the
    highest `seq`. Postgres-only (`DISTINCT ON`) -- consistent with this codebase's existing
    acceptance of jsonb/`DISTINCT ON`/partial indexes as Postgres-only features (see
    `conftest.py`'s `_pg_engine` docstring). Uses the new `select().ext(distinct_on(...))`
    form rather than the legacy `Query.distinct(column)`, which this SQLAlchemy version
    deprecates in favour of it.

    No-ops on SQLite (local dev) -- same `bind.dialect.name != "postgresql"` guard as
    `live_updates.notify_tournament_changed`, since `DISTINCT ON` isn't valid SQLite syntax
    *at all* (a parse-time error, regardless of whether `match_points` has any matching rows
    to filter down to -- the `if not match_ids` guard above doesn't help here, since a real
    `IN_PROGRESS` tournament's `LiveMatch` rows make `match_ids` non-empty regardless of
    whether any point was ever actually scored). Degrades to "no point history recoverable,"
    the same philosophy as that other no-op: every match just recovers at its 1/0/0/seq=0
    defaults instead of resuming mid-game."""
    if not match_ids or db.bind.dialect.name != "postgresql":
        return {}
    stmt = (
        select(models.MatchPoint)
        .ext(distinct_on(models.MatchPoint.match_id))
        .where(models.MatchPoint.match_id.in_(match_ids))
        .order_by(models.MatchPoint.match_id, models.MatchPoint.seq.desc())
    )
    rows = db.execute(stmt).scalars().all()
    return {row.match_id: row for row in rows}


def _side_label(entry1: Optional[models.Entry], entry2: Optional[models.Entry], source: Optional[str]) -> str:
    """Display name for one side: a single player, a doubles pair joined with " / ", or the
    side's TBD placeholder string if not yet resolved. No existing convention for this exists
    elsewhere in the codebase (the live viewer is new) -- " / " for a doubles pair is this
    module's own choice, since nothing upstream of this has ever needed to format one."""
    names = [entry.name for entry in (entry1, entry2) if entry is not None]
    if names:
        return " / ".join(names)
    return source or "TBD"


def build_match_state(live_match: models.LiveMatch, latest_point: Optional[models.MatchPoint]) -> LiveMatchState:
    if latest_point is not None:
        game_no, s1, s2, seq = latest_point.game_no, latest_point.s1, latest_point.s2, latest_point.seq
    else:
        # No point has ever been recorded for this match -- either it hasn't started, or it
        # started but nothing's been tapped yet. Either way, the live score is 0-0 of game 1.
        game_no, s1, s2, seq = 1, 0, 0, 0
    return LiveMatchState(
        id=live_match.id,
        tournament_id=live_match.tournament_id,
        status=live_match.status.value,
        court_id=live_match.court_id,
        court_name=live_match.court.name if live_match.court else None,
        side1_name=_side_label(live_match.side1_entry1, live_match.side1_entry2, live_match.side1_source),
        side2_name=_side_label(live_match.side2_entry1, live_match.side2_entry2, live_match.side2_source),
        game_no=game_no, s1=s1, s2=s2,
        games=list(live_match.games or []),
        seq=seq,
    )
