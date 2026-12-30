import asyncio
import logging
from contextlib import asynccontextmanager, suppress
import sentry_sdk
from fastapi import Depends, FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings

logger = logging.getLogger(__name__)

# Blank DSN (the default) leaves Sentry fully disabled -- every call becomes a no-op, so this
# is safe to run unconditionally in local dev and tests too.
if settings.SENTRY_DSN:
    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        environment=settings.SENTRY_ENVIRONMENT,
        # Captures a sample of request traces (latency breakdowns, slow DB spans) alongside
        # errors -- 10% keeps overhead/cost low while still surfacing systemic slowness.
        traces_sample_rate=0.1,
    )
from app.api.dependencies import get_db
from app.core.exceptions import TournamentAppException, tournament_exception_handler
from app.db.session import SessionLocal
from app.services.disk_monitor import run_disk_monitor
from app.services.live_listener import run_listener
from app.api import routes_auth, routes_player_auth, routes_tournaments, routes_players, routes_matches, routes_athletes, routes_public, routes_courts, routes_teams, routes_team_ties, routes_internal
from app.live import registry as live_registry
from app.live import routes as routes_live
from app.live.recovery import rebuild_state_on_startup


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Schema is managed entirely by Alembic now (`alembic upgrade head`) -- startup no longer
    # creates or patches tables itself. Run migrations as a deploy/local-setup step before
    # starting the app (see backend/alembic/).
    listener_task = asyncio.create_task(run_listener())

    # Phase 2.1's live-scoring engine: rebuild in-memory state for whatever's already
    # IN_PROGRESS (architecture.md S:6.4) before anything else starts reading
    # live_registry.store. A one-time synchronous DB read, not a recurring task, so it gets
    # its own short-lived session rather than a request-scoped one.
    db = SessionLocal()
    try:
        recovered = rebuild_state_on_startup(live_registry.store, db)
    finally:
        db.close()
    logger.info("Live-scoring recovery: rebuilt state for %d match(es).", recovered)

    flush_loop_task = asyncio.create_task(routes_live.run_delta_flush_loop())
    point_buffer_task = asyncio.create_task(live_registry.point_buffer.run_periodic_flush())
    disk_monitor_task = asyncio.create_task(run_disk_monitor())

    yield

    # Shutdown: stop every background task cleanly rather than leaving it dangling, same
    # cancel-and-await pattern for all four.
    tasks = (listener_task, flush_loop_task, point_buffer_task, disk_monitor_task)
    for task in tasks:
        task.cancel()
    for task in tasks:
        with suppress(asyncio.CancelledError):
            await task
    # One last flush so nothing buffered since the periodic task's last tick is lost
    # (architecture.md S:6.4: "Graceful shutdown: flush point buffer").
    try:
        live_registry.point_buffer.flush()
    except Exception:
        logger.exception("Final point-buffer flush on shutdown failed.")


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan
)

# 1. Register CORS Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 2. Register Custom Exception Handlers
app.add_exception_handler(TournamentAppException, tournament_exception_handler)

# 3. Mount Routers under /api/v1
app.include_router(routes_auth.router, prefix=settings.API_V1_STR)
app.include_router(routes_player_auth.router, prefix=settings.API_V1_STR)
app.include_router(routes_tournaments.router, prefix=settings.API_V1_STR)
app.include_router(routes_players.router, prefix=settings.API_V1_STR)
app.include_router(routes_teams.router, prefix=settings.API_V1_STR)
app.include_router(routes_team_ties.router, prefix=settings.API_V1_STR)
app.include_router(routes_courts.router, prefix=settings.API_V1_STR)
app.include_router(routes_matches.router, prefix=settings.API_V1_STR)
app.include_router(routes_athletes.router, prefix=settings.API_V1_STR)
app.include_router(routes_public.router, prefix=settings.API_V1_STR)
app.include_router(routes_live.router, prefix=settings.API_V1_STR)
app.include_router(routes_internal.router, prefix=settings.API_V1_STR)


# 4. Root & Health Check Endpoints
@app.get("/", tags=["Health"])
def root():
    return {
        "app": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "status": "online",
        "documentation": "/docs"
    }


@app.get("/health", tags=["Health"])
def health_check(response: Response, db: Session = Depends(get_db)):
    # docs/deployment_aws.md WI-8 -- a box that's up but can't reach Postgres must fail this
    # check, not report healthy: deploy-api.yml's post-deploy poll (and anything else watching
    # this endpoint) relies on a non-2xx meaning "something is actually wrong".
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        response.status_code = 503
        return {"status": "unhealthy", "database": "error"}
    return {"status": "healthy", "database": "ok"}
