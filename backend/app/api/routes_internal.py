"""Internal, server-to-server endpoints -- no JWT dependency (mirrors routes_public.py's
no-auth-dependency shape), authenticated instead by an HMAC signature over the raw body. Built
now for WI-3's Lambda scheduler backend (docs/deployment_aws.md WI-2 item 5), even though only
WI-2's 'local' backend exists yet -- so the Lambda handler just needs to POST to an
already-built, already-tested endpoint.
"""
import hashlib
import hmac

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.dependencies import get_db
from app.core.config import settings
from app.db import models
from app.services.schedule_job.apply import handle_schedule_result
from app.services.schedule_job.outputs import ScheduleJobResult

router = APIRouter(prefix="/internal", tags=["Internal"])

SIGNATURE_HEADER = "X-Schedule-Signature"


def _verify_signature(raw_body: bytes, signature: str) -> bool:
    expected = hmac.new(settings.SCHEDULER_CALLBACK_SECRET.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


@router.post("/schedule-runs/{run_id}/result")
async def post_schedule_run_result(run_id: str, request: Request, db: Session = Depends(get_db)):
    """Called by the Lambda scheduler backend (WI-3) once compute_schedule finishes there.
    Needs the raw body -- not a parsed Pydantic model -- to verify the HMAC signature before
    trusting any of it, which is why this route is `async def` (one of the few exceptions to
    this app's usual sync-def convention, see CLAUDE.md's "only two routes are async" gotcha;
    update that note once this ships for real)."""
    raw_body = await request.body()
    signature = request.headers.get(SIGNATURE_HEADER, "")
    if not signature or not _verify_signature(raw_body, signature):
        raise HTTPException(status_code=401, detail="Invalid or missing signature.")

    result = ScheduleJobResult.model_validate_json(raw_body)

    run = db.query(models.ScheduleRun).filter(models.ScheduleRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Schedule run not found.")

    handle_schedule_result(db, run, result)
    db.commit()
    return {"run_id": run.id, "status": run.status}
