import asyncio
import logging
import shutil
import time

import sentry_sdk

logger = logging.getLogger(__name__)

DISK_WARN_THRESHOLD_PERCENT = 80
CHECK_INTERVAL_SECONDS = 600
# Re-alert at most once an hour while still over threshold, so a slow fill doesn't flood
# Sentry/logs with the same warning every ten minutes (docs/deployment_aws.md WI-8).
REALERT_INTERVAL_SECONDS = 3600


def disk_usage_percent(path: str = "/") -> float:
    usage = shutil.disk_usage(path)
    return usage.used / usage.total * 100


def _check_once(last_alert_at: float) -> float:
    """One poll of the disk-usage background task. Pure apart from logging/Sentry/the clock,
    so it's testable without a real asyncio loop. Returns the (possibly updated) last-alert
    timestamp for the caller to pass back in next time."""
    try:
        percent = disk_usage_percent()
    except OSError:
        logger.warning("disk_monitor: could not read disk usage", exc_info=True)
        return last_alert_at

    if percent < DISK_WARN_THRESHOLD_PERCENT:
        return last_alert_at

    now = time.monotonic()
    if now - last_alert_at < REALERT_INTERVAL_SECONDS:
        return last_alert_at

    logger.warning(
        "disk_monitor: / is %.1f%% full (threshold %d%%)", percent, DISK_WARN_THRESHOLD_PERCENT
    )
    # A documented no-op if Sentry isn't initialized (SENTRY_DSN unset) -- same as every other
    # sentry_sdk call in this app (see app/main.py).
    sentry_sdk.capture_message(
        f"Disk usage on / is {percent:.1f}% (threshold {DISK_WARN_THRESHOLD_PERCENT}%)",
        level="warning",
    )
    return now


async def run_disk_monitor() -> None:
    """Background task (docs/deployment_aws.md WI-8), started alongside the other three in
    app/main.py's lifespan. The Lightsail host has one disk shared by Postgres data, backups
    in flight and Docker's own storage, so / filling up is the single signal that matters."""
    # -inf, not 0.0: time.monotonic()'s epoch is platform-defined and can legitimately be a
    # small number early in a process's life (caught on a real, freshly-booted GitHub Actions
    # runner, where it was well under REALERT_INTERVAL_SECONDS -- a 0.0 sentinel made the very
    # first check collide with the cooldown and silently skip the alert).
    last_alert_at = float("-inf")
    while True:
        last_alert_at = _check_once(last_alert_at)
        await asyncio.sleep(CHECK_INTERVAL_SECONDS)
