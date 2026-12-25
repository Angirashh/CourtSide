class ScheduleComputationError(Exception):
    """Raised by `compute.py` for any schedule-input problem detectable from the data alone
    (bad group/round counts, infeasible quotas, unsupported format, ...). Deliberately a plain
    exception, not `fastapi.HTTPException` — this package must stay importable with no DB or
    FastAPI dependency, since the AWS plan (docs/deployment_aws.md WI-3) runs it inside a Lambda
    that has neither. The route layer catches this and raises the equivalent HTTPException.
    """

    def __init__(self, detail: str, status_code: int = 400):
        self.detail = detail
        self.status_code = status_code
        super().__init__(detail)
