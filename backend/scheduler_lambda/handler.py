"""AWS Lambda entry point for the scheduler backend (docs/deployment_aws.md WI-3). Runs
`compute_schedule` -- the same pure, DB-free function the main API's "local" SchedulerBackend
runs in-process -- then POSTs the signed result back to the API's internal callback route
(app/api/routes_internal.py). Never raises back to the Lambda runtime for a scheduling
failure: that's a normal outcome (ScheduleJobResult with status="ERROR"), not a Lambda error.
A failure to deliver the callback itself (network, 5xx) *does* raise, so AWS's own async-invoke
retry (MaximumRetryAttempts=1, see deploy/aws/README.md) gets a chance to try the whole
invocation again.
"""
import hashlib
import hmac
import os
import time

import httpx
import sentry_sdk

from app.services.schedule_job.compute import compute_schedule
from app.services.schedule_job.errors import ScheduleComputationError
from app.services.schedule_job.inputs import ScheduleJobInput
from app.services.schedule_job.outputs import ScheduleJobResult

# Optional (docs/deployment_aws.md WI-8) -- blank/unset SENTRY_DSN leaves every sentry_sdk call
# below a documented no-op, same default-off behaviour as the main API server (app/main.py).
if os.environ.get("SENTRY_DSN"):
    sentry_sdk.init(
        dsn=os.environ["SENTRY_DSN"],
        environment=os.environ.get("SENTRY_ENVIRONMENT", "production"),
    )

# Every field ScheduleJobResult requires with no default, zeroed out for the "nothing was
# computed" error case.
_EMPTY_RESULT_FIELDS = dict(
    makespan_minutes=0, total_billable_hours=0.0, total_estimated_cost=0.0,
    flat_booking_cost=0.0, savings=0.0,
)


def _post_result(callback_url: str, result: ScheduleJobResult) -> None:
    body = result.model_dump_json().encode()
    secret = os.environ["SCHEDULER_CALLBACK_SECRET"]
    signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    headers = {"Content-Type": "application/json", "X-Schedule-Signature": signature}

    last_error = None
    for attempt in range(3):
        try:
            response = httpx.post(callback_url, content=body, headers=headers, timeout=30.0)
            response.raise_for_status()
            return
        except Exception as e:  # noqa: BLE001 -- any network/HTTP failure is retried the same way
            last_error = e
            if attempt < 2:
                time.sleep(2**attempt)
    raise RuntimeError(f"Failed to deliver schedule result to {callback_url}: {last_error}")


def handler(event, context):
    run_id = event["run_id"]
    callback_url = event["callback_url"]

    try:
        job_input = ScheduleJobInput.model_validate(event["job_input"])
        result = compute_schedule(job_input)
    except ScheduleComputationError as e:
        result = ScheduleJobResult(status="ERROR", error=e.detail, **_EMPTY_RESULT_FIELDS)
    except Exception as e:  # noqa: BLE001 -- any computation failure becomes a reported ERROR, not a dead invocation
        # Unlike ScheduleComputationError above, this branch means something actually broke
        # (not a normal "couldn't schedule this" outcome) -- worth a Sentry report (WI-8), on
        # top of the ERROR result already reported back to the caller.
        sentry_sdk.capture_exception(e)
        result = ScheduleJobResult(status="ERROR", error=str(e), **_EMPTY_RESULT_FIELDS)

    _post_result(callback_url, result)
    return {"run_id": run_id, "status": result.status}
