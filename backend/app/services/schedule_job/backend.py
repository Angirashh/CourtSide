"""Dispatches a ScheduleRun's computation (docs/deployment_aws.md WI-2/WI-3). 'local' runs
compute_schedule in a FastAPI background task, in this same process. 'lambda' invokes an AWS
Lambda (fire-and-forget) and waits for its signed callback to app/api/routes_internal.py to
actually resolve the run -- handle_schedule_result is never called directly for that path.
"""
import json
import logging

import boto3
from fastapi import BackgroundTasks
from sqlalchemy.orm import Session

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


def dispatch_schedule_job(
    db: Session, background_tasks: BackgroundTasks, run: models.ScheduleRun, job_input: ScheduleJobInput
) -> None:
    if settings.SCHEDULER_BACKEND == "local":
        background_tasks.add_task(_run_local, run.id, job_input)
    elif settings.SCHEDULER_BACKEND == "lambda":
        _invoke_lambda(db, run, job_input)
    else:
        raise ValueError(f"Unknown SCHEDULER_BACKEND: {settings.SCHEDULER_BACKEND!r}")


def _invoke_lambda(db: Session, run: models.ScheduleRun, job_input: ScheduleJobInput) -> None:
    """Fire-and-forget async invoke -- the Lambda's own handler.py computes the schedule and
    POSTs the signed result to routes_internal.py on its own; nothing here waits for that.
    Still runs inside the request (unlike _run_local's background task), since the invoke call
    itself returns immediately. Stores the invoke's request id on the run for traceability --
    ScheduleRun.lambda_request_id exists for exactly this, reserved since WI-2."""
    client = boto3.client("lambda", region_name=settings.AWS_REGION)
    event = {
        "run_id": run.id,
        "callback_url": settings.SCHEDULER_CALLBACK_URL.format(run_id=run.id),
        "job_input": job_input.model_dump(mode="json"),
    }
    response = client.invoke(
        FunctionName=settings.SCHEDULER_LAMBDA_NAME,
        InvocationType="Event",
        Payload=json.dumps(event).encode(),
    )
    run.lambda_request_id = response.get("ResponseMetadata", {}).get("RequestId")
    db.commit()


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
