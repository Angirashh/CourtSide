"""Dispatches a ScheduleRun's computation (docs/deployment_aws.md WI-2/WI-3). Today only the
'local' backend exists -- runs compute_schedule in a FastAPI background task, in this same
process. 'lambda' (WI-3) will invoke an AWS Lambda and wait for its signed callback to
app/api/routes_internal.py instead of calling handle_schedule_result directly.
"""
import logging

from fastapi import BackgroundTasks

from app.core.config import settings
from app.db import models
from app.db.session import SessionLocal
from app.services.schedule_job.apply import handle_schedule_result
from app.services.schedule_job.compute import compute_schedule
from app.services.schedule_job.errors import ScheduleComputationError
from app.services.schedule_job.inputs import ScheduleJobInput

logger = logging.getLogger(__name__)

# Module-level and monkeypatchable on purpose -- app/api/dependencies.get_db has a FastAPI
# `Depends()` seam tests can override per-request, but BackgroundTasks run outside FastAPI's
# dependency injection entirely, so there's no `Depends()` to override here. tests/conftest.py
# points this at the test's own transactional db_session for the duration of each test (so
# the background task sees that test's uncommitted fixture rows instead of a disconnected
# second connection that sees none of them); production never touches this and gets a fresh
# SessionLocal() per run, same as before.
session_factory = SessionLocal


def dispatch_schedule_job(background_tasks: BackgroundTasks, run_id: str, job_input: ScheduleJobInput) -> None:
    if settings.SCHEDULER_BACKEND == "local":
        background_tasks.add_task(_run_local, run_id, job_input)
    elif settings.SCHEDULER_BACKEND == "lambda":
        raise NotImplementedError("The 'lambda' scheduler backend ships in WI-3.")
    else:
        raise ValueError(f"Unknown SCHEDULER_BACKEND: {settings.SCHEDULER_BACKEND!r}")


def _run_local(run_id: str, job_input: ScheduleJobInput) -> None:
    """Runs on FastAPI's background-task thread pool. Opens its own session (via
    `session_factory`) rather than reusing the request's -- that one is closed well before
    this executes."""
    db = session_factory()
    try:
        run = db.query(models.ScheduleRun).filter(models.ScheduleRun.id == run_id).first()
        if not run or run.status != "QUEUED":
            return
        run.status = "RUNNING"
        db.commit()

        try:
            result = compute_schedule(job_input)
        except ScheduleComputationError as e:
            run.status = "FAILED"
            run.error = e.detail
            db.commit()
            return
        except Exception:
            logger.exception("Unexpected error computing schedule for run %s", run_id)
            run.status = "FAILED"
            run.error = "Unexpected error computing the schedule."
            db.commit()
            return

        try:
            handle_schedule_result(db, run, result)
            db.commit()
        except Exception:
            # apply_schedule_result may have partially written rows before failing --
            # roll them back, then re-fetch (rollback expires the ORM objects) to record
            # the failure on a clean session instead of compounding the error.
            logger.exception("Unexpected error applying schedule result for run %s", run_id)
            db.rollback()
            run = db.query(models.ScheduleRun).filter(models.ScheduleRun.id == run_id).first()
            if run:
                run.status = "FAILED"
                run.error = "Unexpected error applying the computed schedule."
                db.commit()
    finally:
        db.close()
