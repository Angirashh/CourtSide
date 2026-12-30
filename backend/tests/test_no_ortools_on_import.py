import subprocess
import sys


def test_importing_app_main_does_not_load_ortools():
    """`import app.main` must never pull in ortools -- it's imported lazily inside
    CourtScheduler/TeamFriendlyGenerator/FlexibleRoundRobinGenerator so the always-on AWS API
    box never needs the ortools wheel at all (docs/deployment_aws.md WI-1/WI-4). Run in a
    subprocess, not an in-process `sys.modules` check: other tests in this same pytest run
    (e.g. test_court_scheduler_availability.py) already import ortools directly, which would
    make an in-process check pass regardless of whether app.main itself is lazy.
    """
    completed = subprocess.run(
        [sys.executable, "-c", "import sys; import app.main; sys.exit(1 if 'ortools' in sys.modules else 0)"],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, (
        f"app.main pulled in ortools at import time "
        f"(stdout={completed.stdout!r}, stderr={completed.stderr!r})"
    )
