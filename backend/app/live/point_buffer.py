"""Phase 2.1's durable point log. See docs/architecture.md S:6.1/S:6.4.

Point-by-point scores are ephemeral (memory only, via `app/live/store.py`) -- this module is
what makes them durable anyway, just batched rather than one INSERT per tap. `match_points` is
the crash-recovery source of truth alongside `LiveMatch.last_seq`: after a restart,
`recovery.py` (2.1.4) rebuilds in-memory state from the latest point per match, with an
operator's own outbox resending anything newer than that if a gap remains. A few seconds of
buffering lag is fine for that purpose; it does not need to be flushed before every broadcast.

No `Protocol`/swappable-backend split here (unlike `store.py`/`broadcaster.py`) --
architecture.md doesn't call for a Redis alternative to this one, since it isn't per-process
viewer-facing state, just a batched insert into Postgres.
"""
import asyncio
import logging
from datetime import datetime, timezone
from typing import Callable, List, Optional

from sqlalchemy.orm import Session

from app.db import models
from app.db.session import SessionLocal

logger = logging.getLogger(__name__)


class PointBuffer:
    def __init__(
        self,
        session_factory: Optional[Callable[[], Session]] = None,
        flush_interval_seconds: float = 5.0,
    ) -> None:
        self._session_factory = session_factory or SessionLocal
        self._flush_interval_seconds = flush_interval_seconds
        self._pending: List[dict] = []

    def enqueue(
        self, match_id: str, seq: int, game_no: int, s1: int, s2: int,
        operator_id: Optional[str] = None, recorded_at: Optional[datetime] = None,
    ) -> None:
        """Buffers one point-log row -- called once per accepted `PUT /score` (the seq-based
        accept/reject check is routes.py's job, not this module's; by the time this is
        called, the caller has already decided the point is real and new)."""
        self._pending.append({
            "match_id": match_id, "seq": seq, "game_no": game_no, "s1": s1, "s2": s2,
            "recorded_at": recorded_at or datetime.now(timezone.utc),
            "operator_id": operator_id,
        })

    def pending_count(self) -> int:
        return len(self._pending)

    def flush(self, db: Optional[Session] = None) -> int:
        """Inserts every buffered row in one batch and clears the buffer. Returns the number
        of rows flushed.

        `db`, if given, is used directly and never closed here -- the caller owns its
        lifecycle (this is how tests join the buffer's writes into their own transaction, the
        same "pass the session in" shape every other service in this codebase already uses).
        Production callers (the periodic loop, shutdown) omit it, so a fresh session is
        created and closed internally via `session_factory` instead, since neither has a
        request-scoped session of its own to reuse.

        On failure, the rows are put back for the next flush to retry -- a transient DB
        hiccup shouldn't silently lose point-log rows, since this table is the crash-recovery
        source of truth."""
        if not self._pending:
            return 0
        rows, self._pending = self._pending, []
        owns_session = db is None
        session = db or self._session_factory()
        try:
            session.add_all(models.MatchPoint(**row) for row in rows)
            session.commit()
            return len(rows)
        except Exception:
            self._pending = rows + self._pending
            raise
        finally:
            if owns_session:
                session.close()

    async def run_periodic_flush(self) -> None:
        """Long-lived background task (started from main.py's lifespan, 2.1.7) -- flushes
        every `flush_interval_seconds`. Mirrors `live_listener.run_listener()`'s shape: a
        failed flush is logged and retried next cycle rather than killing the loop."""
        while True:
            await asyncio.sleep(self._flush_interval_seconds)
            try:
                self.flush()
            except Exception:
                logger.exception("Point buffer flush failed, will retry next cycle.")
