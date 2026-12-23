"""Phase 2.1's singleton live-engine instances. See docs/architecture.md S:6.1.

A single process-wide `InMemoryLiveStore`/`InMemoryBroadcaster`/`PointBuffer`, constructed
once at import time -- mirrors `live_listener.py`'s own module-level singleton pattern
(`_subscribers`), the only existing precedent in this codebase for long-lived shared mutable
state outside the database. `app.state` was considered and rejected: grepped and confirmed
it's used nowhere in this codebase today, so this matches the existing convention rather than
introducing a new one. `routes.py` imports these directly; `main.py`'s lifespan (2.1.7) will
start `point_buffer.run_periodic_flush()` as a background task and call
`recovery.rebuild_state_on_startup(store, db)` against these same instances on startup.
"""
from app.live.broadcaster import InMemoryBroadcaster
from app.live.point_buffer import PointBuffer
from app.live.store import InMemoryLiveStore

store = InMemoryLiveStore()
broadcaster = InMemoryBroadcaster()
point_buffer = PointBuffer()
