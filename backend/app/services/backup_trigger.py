import logging
from pathlib import Path

from app.core.config import settings

logger = logging.getLogger(__name__)


def trigger_backup_now() -> None:
    """Asks the `backup` compose service (docs/deployment_aws.md WI-5) to dump the DB to S3
    immediately, by touching a flag file on a volume shared with it -- it polls for this rather
    than being invoked directly, since the API container has no Docker socket access. A no-op
    wherever BACKUP_TRIGGER_PATH isn't set (local dev/tests), and never raises -- ending a
    tournament must succeed even if the backup side of this is unavailable."""
    if not settings.BACKUP_TRIGGER_PATH:
        return
    try:
        Path(settings.BACKUP_TRIGGER_PATH).touch()
    except OSError:
        logger.warning("Could not write backup trigger file %s", settings.BACKUP_TRIGGER_PATH, exc_info=True)
