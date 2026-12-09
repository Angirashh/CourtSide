import asyncio
from contextlib import asynccontextmanager, suppress
import sentry_sdk
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings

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
from app.core.exceptions import TournamentAppException, tournament_exception_handler
from app.services.live_listener import run_listener
from app.api import routes_auth, routes_player_auth, routes_tournaments, routes_players, routes_matches, routes_athletes, routes_public, routes_courts, routes_teams, routes_team_ties
from app.live import routes as routes_live


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Schema is managed entirely by Alembic now (`alembic upgrade head`) -- startup no longer
    # creates or patches tables itself. Run migrations as a deploy/local-setup step before
    # starting the app (see backend/alembic/).
    listener_task = asyncio.create_task(run_listener())
    yield
    # Shutdown: stop the live-update listener cleanly rather than leaving it dangling.
    listener_task.cancel()
    with suppress(asyncio.CancelledError):
        await listener_task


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
def health_check():
    return {"status": "healthy"}
