"""Phase 2.1's viewer fan-out. See docs/architecture.md S:6.4/S:6.1.

Deliberately mirrors `app/services/live_listener.py`'s subscribe/unsubscribe/per-tournament-
queue mechanics -- same shape, proven in production for the existing SSE route -- but carries
real delta payloads instead of a bare wake-up ping, and is wrapped in a class (not bare module
functions) so it matches `store.py`'s Protocol + swappable-implementation pattern: a
Redis-backed `Broadcaster` can replace `InMemoryBroadcaster` later (architecture.md S:6.1)
without any caller changing.

Building the delta/snapshot message itself (reading dirty matches off a `LiveStore`, bumping
`version`) is the 500ms flush loop's job, a later Phase 2.1 sub-step (`routes.py`) -- this
module only distributes an already-built message to subscribers.
"""
import asyncio
from typing import Dict, Protocol, Set

# Matches architecture.md S:6.4's "bounded, e.g. 50" -- a subscriber this far behind is
# treated as stuck/disconnected rather than given unbounded memory to fall further behind in.
_DEFAULT_MAX_QUEUE_SIZE = 50


class Broadcaster(Protocol):
    def subscribe(self, tournament_id: str) -> "asyncio.Queue[dict]": ...

    def unsubscribe(self, tournament_id: str, queue: "asyncio.Queue[dict]") -> None: ...

    def publish(self, tournament_id: str, message: dict) -> None:
        """Puts `message` on every subscriber queue for this tournament. A subscriber whose
        queue is already full is dropped (architecture.md S:6.4: "it reconnects and gets a
        fresh snapshot") rather than blocking or growing the queue unboundedly."""
        ...


class InMemoryBroadcaster:
    """The only implementation today. See this module's docstring for why no lock is needed
    (same reasoning as `live_listener.py`'s `_subscribers` dict and `store.py`'s `LiveStore`:
    plain dict/set mutation never yields control mid-operation)."""

    def __init__(self, max_queue_size: int = _DEFAULT_MAX_QUEUE_SIZE) -> None:
        self._subscribers: Dict[str, "Set[asyncio.Queue[dict]]"] = {}
        self._max_queue_size = max_queue_size

    def subscribe(self, tournament_id: str) -> "asyncio.Queue[dict]":
        queue: "asyncio.Queue[dict]" = asyncio.Queue(maxsize=self._max_queue_size)
        self._subscribers.setdefault(tournament_id, set()).add(queue)
        return queue

    def unsubscribe(self, tournament_id: str, queue: "asyncio.Queue[dict]") -> None:
        subs = self._subscribers.get(tournament_id)
        if not subs:
            return
        subs.discard(queue)
        if not subs:
            self._subscribers.pop(tournament_id, None)

    def publish(self, tournament_id: str, message: dict) -> None:
        subs = self._subscribers.get(tournament_id)
        if not subs:
            return
        # Collect, don't mutate `subs` while iterating it -- unsubscribe() below would
        # otherwise raise "set changed size during iteration."
        stuck = []
        for queue in subs:
            try:
                queue.put_nowait(message)
            except asyncio.QueueFull:
                stuck.append(queue)
        for queue in stuck:
            self.unsubscribe(tournament_id, queue)

    def subscriber_count(self, tournament_id: str) -> int:
        """Not used by any route yet -- added for recovery.py/tests to introspect fan-out
        state without reaching into `_subscribers` directly."""
        return len(self._subscribers.get(tournament_id, ()))
