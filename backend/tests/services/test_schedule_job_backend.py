"""docs/deployment_aws.md WI-3: the 'lambda' SchedulerBackend dispatch path. The Lambda's own
handler.py (backend/scheduler_lambda/) isn't exercised here -- that needs a container, see
deploy/aws/README.md section 7 for the local Docker+RIE verification. This only covers the API
side: does dispatch_schedule_job actually call boto3 with the right event and record the
invoke's request id, without a real AWS account.
"""
from unittest.mock import MagicMock, patch

import pytest
from fastapi import BackgroundTasks

from app.core.config import settings
from app.db import models
from app.services.schedule_job.backend import dispatch_schedule_job
from app.services.schedule_job.inputs import CourtInput, ScheduleJobInput


def _job_input(tournament_id):
    return ScheduleJobInput(
        tournament_id=tournament_id,
        tournament_type="INDIVIDUAL",
        format="GROUP_KNOCKOUT",
        start_time="2026-01-01T09:00:00",
        match_duration_minutes=20,
        rest_time_minutes=5,
        courts=[CourtInput(id="CRT_1", hourly_rate=0)],
    )


def _run(db_session, tournament_id):
    run = models.ScheduleRun(tournament_id=tournament_id, status="QUEUED", params={})
    db_session.add(run)
    db_session.commit()
    return run


@pytest.fixture
def tournament(db_session):
    tournament = models.Tournament(name="Test", format=models.TournamentFormat.GROUP_KNOCKOUT, status=models.TournamentStatus.DRAFT)
    db_session.add(tournament)
    db_session.commit()
    return tournament


def test_lambda_backend_invokes_with_correct_event_and_stores_request_id(db_session, tournament, monkeypatch):
    monkeypatch.setattr(settings, "SCHEDULER_BACKEND", "lambda")
    monkeypatch.setattr(settings, "SCHEDULER_LAMBDA_NAME", "courtside-scheduler")
    monkeypatch.setattr(settings, "SCHEDULER_CALLBACK_URL", "https://api.example.com/api/v1/internal/schedule-runs/{run_id}/result")
    monkeypatch.setattr(settings, "AWS_REGION", "ap-south-1")

    run = _run(db_session, tournament.id)
    job_input = _job_input(tournament.id)

    mock_client = MagicMock()
    mock_client.invoke.return_value = {"ResponseMetadata": {"RequestId": "req-123"}}

    with patch("app.services.schedule_job.backend.boto3.client", return_value=mock_client) as mock_boto_client:
        dispatch_schedule_job(db_session, BackgroundTasks(), run, job_input)

    mock_boto_client.assert_called_once_with("lambda", region_name="ap-south-1")
    mock_client.invoke.assert_called_once()
    call_kwargs = mock_client.invoke.call_args.kwargs
    assert call_kwargs["FunctionName"] == "courtside-scheduler"
    assert call_kwargs["InvocationType"] == "Event"

    import json
    event = json.loads(call_kwargs["Payload"])
    assert event["run_id"] == run.id
    assert event["callback_url"] == f"https://api.example.com/api/v1/internal/schedule-runs/{run.id}/result"
    assert event["job_input"]["tournament_id"] == tournament.id

    db_session.refresh(run)
    assert run.lambda_request_id == "req-123"


def test_unknown_backend_raises(db_session, tournament, monkeypatch):
    monkeypatch.setattr(settings, "SCHEDULER_BACKEND", "carrier-pigeon")
    run = _run(db_session, tournament.id)
    with pytest.raises(ValueError, match="Unknown SCHEDULER_BACKEND"):
        dispatch_schedule_job(db_session, BackgroundTasks(), run, _job_input(tournament.id))
