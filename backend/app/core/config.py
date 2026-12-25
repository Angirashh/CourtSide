from typing import List
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PROJECT_NAME: str = "Tournament Management Engine"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"
    DEBUG: bool = True

    # Database
    DATABASE_URL: str = Field(
        default="sqlite:///./tournament_app.db",
        description="SQLAlchemy database connection URI (Supabase PostgreSQL / SQLite)"
    )
    # Postgres-only (app/db/session.py's sqlite branch ignores these). Defaults match the
    # pre-WI-4 hardcoded values so Render's live pool behavior doesn't change silently --
    # Lightsail's own deploy/.env.example overrides both to 5, sized for its 1GB box's
    # postgres.conf (max_connections=30) alongside the LISTEN connection (docs/deployment_aws.md
    # WI-4).
    DB_POOL_SIZE: int = Field(default=10, description="SQLAlchemy engine pool_size.")
    DB_MAX_OVERFLOW: int = Field(default=20, description="SQLAlchemy engine max_overflow.")

    # Live-update listener (app/services/live_listener.py). Must be a SESSION-mode Postgres
    # connection (e.g. Supabase's Supavisor pooler on port 5432, not the transaction-mode
    # pooler on 6543 that DATABASE_URL uses) -- LISTEN needs one dedicated connection held open,
    # which transaction pooling can't guarantee. Left blank, the listener simply never starts
    # (safe default for local SQLite dev and tests) and spectators fall back to polling only.
    LISTEN_DATABASE_URL: str = Field(
        default="", description="Session-mode Postgres URL used to LISTEN for live score updates."
    )

    # Asynchronous schedule generation (docs/deployment_aws.md WI-2/WI-3).
    SCHEDULER_BACKEND: str = Field(
        default="local",
        description="How a ScheduleRun's computation is dispatched: 'local' runs it in a "
                     "background task in this same process; 'lambda' (WI-3) invokes an AWS "
                     "Lambda and waits for its signed callback instead."
    )
    SCHEDULER_CALLBACK_SECRET: str = Field(
        default="dev-insecure-schedule-callback-secret-change-me",
        description="HMAC-SHA256 key for the internal schedule-run result callback. MUST be "
                     "overridden via env/.env in production."
    )
    SOLVER_MAX_SECONDS: float = Field(
        default=10.0,
        description="CP-SAT solver time limit for schedule generation. Higher in Lambda (WI-3), "
                     "which has no request timeout to respect."
    )
    SCHEDULER_LAMBDA_NAME: str = Field(
        default="courtside-scheduler",
        description="AWS Lambda function name invoked when SCHEDULER_BACKEND='lambda' (WI-3)."
    )
    SCHEDULER_CALLBACK_URL: str = Field(
        default="",
        description="Base URL the Lambda scheduler backend POSTs its result to, e.g. "
                     "'https://api.<domain>/api/v1/internal/schedule-runs/{run_id}/result' -- "
                     "{run_id} is filled in per run. MUST be set in production when "
                     "SCHEDULER_BACKEND='lambda'; the Lambda has no other way to reach back."
    )
    AWS_REGION: str = Field(
        default="ap-south-1",
        description="Region of the Lambda scheduler backend (WI-3)."
    )

    # S3 backups (docs/deployment_aws.md WI-5) -- the `backup` compose service dumps the DB
    # here hourly; the API only ever asks it to dump sooner, never touches S3 directly.
    BACKUP_S3_BUCKET: str = Field(
        default="", description="S3 bucket the `backup` compose service dumps to. Not used by the API itself."
    )
    BACKUP_TRIGGER_PATH: str = Field(
        default="",
        description="Flag file path, on a volume shared with the `backup` service, touched to "
                     "request an immediate dump (see app/services/backup_trigger.py). Left "
                     "blank, triggering is simply disabled -- safe default for local dev/tests."
    )

    # Auth
    JWT_SECRET_KEY: str = Field(
        default="dev-insecure-secret-change-me",
        description="Signing key for access tokens. MUST be overridden via env/.env in production."
    )
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 60 * 12  # 12 hours, spans a typical tournament day

    # Player sign-in. Google is the live path; MSG91 OTP is wired but dormant, kept for when
    # phone-based sign-in is reintroduced at scale.
    GOOGLE_CLIENT_ID: str = Field(
        default="", description="OAuth 2.0 Web Client ID from Google Cloud Console, used to verify player sign-in tokens."
    )
    MSG91_AUTH_KEY: str = Field(default="", description="Auth key from the MSG91 dashboard.")
    MSG91_OTP_TEMPLATE_ID: str = Field(default="", description="OTP SMS template ID configured in MSG91.")

    # Error tracking. Left blank, Sentry simply never initializes (see app/main.py) -- safe
    # default for local dev, so nobody needs a Sentry account just to run the app.
    SENTRY_DSN: str = Field(default="", description="Sentry project DSN. Blank disables error tracking entirely.")
    SENTRY_ENVIRONMENT: str = Field(default="development", description="Tag shown on every Sentry event, e.g. 'production'.")

    # CORS configuration
    CORS_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:5173",
        "*"
    ]

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore"  # Prevents crashes if extra variables exist in .env
    )


settings = Settings()