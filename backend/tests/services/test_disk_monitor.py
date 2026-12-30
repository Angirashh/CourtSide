import math

from app.services import disk_monitor

# The "never alerted yet" sentinel run_disk_monitor actually starts with -- NOT 0.0, which
# collided with the cooldown check on a real, freshly-booted GitHub Actions runner where
# time.monotonic() legitimately returned a small number (see disk_monitor.py's comment).
NEVER_ALERTED = float("-inf")


def test_disk_usage_percent_returns_plausible_value_for_real_path():
    percent = disk_monitor.disk_usage_percent("/")
    assert 0.0 <= percent <= 100.0


def test_check_once_warns_and_reports_to_sentry_when_over_threshold(monkeypatch):
    monkeypatch.setattr(disk_monitor, "disk_usage_percent", lambda path="/": 95.0)
    calls = []
    monkeypatch.setattr(disk_monitor.sentry_sdk, "capture_message", lambda *a, **kw: calls.append((a, kw)))

    last_alert_at = disk_monitor._check_once(NEVER_ALERTED)

    assert math.isfinite(last_alert_at)
    assert len(calls) == 1
    assert calls[0][1]["level"] == "warning"


def test_check_once_does_not_realert_within_cooldown(monkeypatch):
    monkeypatch.setattr(disk_monitor, "disk_usage_percent", lambda path="/": 95.0)
    calls = []
    monkeypatch.setattr(disk_monitor.sentry_sdk, "capture_message", lambda *a, **kw: calls.append((a, kw)))

    first = disk_monitor._check_once(NEVER_ALERTED)
    second = disk_monitor._check_once(first)

    assert second == first
    assert len(calls) == 1


def test_check_once_noop_under_threshold(monkeypatch):
    monkeypatch.setattr(disk_monitor, "disk_usage_percent", lambda path="/": 10.0)
    calls = []
    monkeypatch.setattr(disk_monitor.sentry_sdk, "capture_message", lambda *a, **kw: calls.append((a, kw)))

    result = disk_monitor._check_once(NEVER_ALERTED)

    assert result == NEVER_ALERTED
    assert calls == []


def test_check_once_handles_oserror_gracefully(monkeypatch):
    def _raise(path="/"):
        raise OSError("no such path")

    monkeypatch.setattr(disk_monitor, "disk_usage_percent", _raise)

    result = disk_monitor._check_once(5.0)

    assert result == 5.0
