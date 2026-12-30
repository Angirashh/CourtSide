import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from app.api.dependencies import get_db
from app.db.models import Base
from app.main import app
from app.services.fixture_engine.datatypes import Player
from app.services import athlete_cache
from app.api import routes_public
from app.services.schedule_job import backend as schedule_job_backend
from app.live import registry as live_registry
from app.live.broadcaster import InMemoryBroadcaster
from app.live.point_buffer import PointBuffer
from app.live.store import InMemoryLiveStore

# Deliberately not app.core.config.settings.DATABASE_URL -- that's the app's own (potentially
# real Supabase, via .env) connection string, and tests must never run against it. Point this at
# a disposable local/CI Postgres instead; defaults to a local DB on the standard port assuming
# peer auth (no password needed), matching a plain `createdb courtside_test` setup.
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://localhost:5432/courtside_test")


@pytest.fixture(autouse=True)
def _clear_inprocess_caches():
    """Both routes_public._cache (blind TTL) and athlete_cache (exact-invalidation) are
    module-level singletons shared across the whole pytest process, not per-test-DB -- without
    this, a cache entry written by one test's in-memory SQLite DB can leak into a later test
    that reuses the same cache key (tournament_id / athlete_id) against a different DB."""
    routes_public._cache._store.clear()
    athlete_cache._cache.clear()
    # Same reasoning, for app/live/registry.py's singletons (Phase 2.1): fresh instances
    # rather than reaching into their private internals to clear them, since replacing the
    # module attribute is what every caller (routes.py accesses `registry.store` etc. via
    # the module, never a locally-bound import) picks up on its next call.
    live_registry.store = InMemoryLiveStore()
    live_registry.broadcaster = InMemoryBroadcaster()
    live_registry.point_buffer = PointBuffer()
    yield
    routes_public._cache._store.clear()
    athlete_cache._cache.clear()


@pytest.fixture
def generate_players():
    def _generate(count: int) -> list[Player]:
        return [
            Player(id=f"P{i}", name=f"Player {i}", seed=i)
            for i in range(1, count + 1)
        ]
    return _generate


@pytest.fixture(scope="session")
def _pg_engine():
    """One real Postgres connection pool for the whole test run (see architecture.md -- the
    design relies on jsonb/DISTINCT ON/partial indexes SQLite doesn't have, and Postgres
    enforces FK constraints SQLite silently lets slide). Schema is (re)created once per
    session; per-test isolation comes from db_session's SAVEPOINT rollback below, not from
    rebuilding the schema for every one of ~140 tests.

    Drops the whole `public` schema and recreates it rather than `Base.metadata.drop_all()`:
    this rework renames/restructures tables across several phases, and drop_all only knows
    how to drop tables that are still in the *current* models.py -- a table from a previous
    schema iteration (e.g. an old `players` table from before a rename) is invisible to it,
    gets left behind with live FKs, and blocks dropping whatever it still points at. A schema
    reset has no such blind spot."""
    engine = create_engine(TEST_DATABASE_URL)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    Base.metadata.create_all(bind=engine)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(_pg_engine):
    """One test = one outer transaction that's always rolled back at the end, with a SAVEPOINT
    that restarts after every commit the app code makes inside it -- the standard SQLAlchemy
    recipe for isolating tests against a real, shared database ("Joining a Session into an
    External Transaction"). Lets every test call db.commit() exactly like the real app does
    while keeping its writes invisible to every other test."""
    connection = _pg_engine.connect()
    outer_transaction = connection.begin()
    TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=connection)
    session = TestSessionLocal()

    nested = connection.begin_nested()

    @event.listens_for(session, "after_transaction_end")
    def _restart_savepoint(sess, transaction):
        nonlocal nested
        if not nested.is_active:
            nested = connection.begin_nested()

    try:
        yield session
    finally:
        session.close()
        outer_transaction.rollback()
        connection.close()


@pytest.fixture
def client(db_session):
    """A TestClient wired to the real FastAPI app, with app.api.dependencies.get_db overridden
    to hand out the test's own in-memory db_session instead of a real Postgres/SQLite file."""

    def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db

    # schedule_job's "local" backend runs in a FastAPI BackgroundTasks callback, which FastAPI
    # doesn't route through Depends() at all -- so there's no get_db-style override for it.
    # Point it at this test's own db_session directly (see backend.py's own comment on
    # session_factory) so a schedule-generation test's background computation sees the
    # test's uncommitted fixture rows instead of a second, disconnected real-DB connection.
    # The wrapper swallows .close() -- _run_local calls it expecting to own a private session
    # (true in production), but here it's the one shared db_session the whole test runs on;
    # really closing it would expunge every ORM object the test still holds a reference to.
    class _NonClosingSession:
        def __init__(self, session):
            self._session = session

        def close(self):
            pass

        def __getattr__(self, name):
            return getattr(self._session, name)

    original_session_factory = schedule_job_backend.session_factory
    schedule_job_backend.session_factory = lambda: _NonClosingSession(db_session)

    yield TestClient(app)

    app.dependency_overrides.clear()
    schedule_job_backend.session_factory = original_session_factory