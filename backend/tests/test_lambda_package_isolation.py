import subprocess
import sys
import textwrap


def test_schedule_job_compute_imports_and_runs_without_db_api_or_config():
    """docs/deployment_aws.md WI-3: the Lambda image never installs FastAPI/SQLAlchemy/pandas,
    so app.services.schedule_job.compute (and everything it imports -- fixture_engine,
    scheduling_engine) must never reach app.db/app.api/app.core.config. Proven here by
    blocking those three at the import-system level (not just checking what
    requirements-lambda.txt happens to list) and then actually running compute_schedule, in a
    subprocess so the block doesn't leak into other tests.
    """
    script = textwrap.dedent(
        """
        import sys

        BLOCKED = ("app.db", "app.api", "app.core.config")

        class _BlockForbiddenImports:
            def find_spec(self, name, path, target=None):
                if name in BLOCKED or any(name.startswith(b + ".") for b in BLOCKED):
                    raise ImportError(f"blocked for the Lambda-isolation test: {name}")
                return None

        sys.meta_path.insert(0, _BlockForbiddenImports())

        from app.services.schedule_job.compute import compute_schedule
        from app.services.schedule_job.inputs import CourtInput, EntryInput, ScheduleJobInput

        job_input = ScheduleJobInput(
            tournament_id="T1", tournament_type="INDIVIDUAL", format="KNOCKOUT",
            start_time="2026-01-01T09:00:00", match_duration_minutes=20, rest_time_minutes=5,
            courts=[CourtInput(id="C1", hourly_rate=0)],
            entries=[EntryInput(id="P1", name="A"), EntryInput(id="P2", name="B")],
        )
        result = compute_schedule(job_input)
        assert result.status in ("OPTIMAL", "FEASIBLE"), result.status
        for blocked in BLOCKED:
            assert blocked not in sys.modules, f"{blocked} got imported anyway"
        print("OK")
        """
    )
    completed = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert completed.returncode == 0 and "OK" in completed.stdout, (
        f"stdout={completed.stdout!r} stderr={completed.stderr!r}"
    )
