"""Persists a finished ScheduleJobResult, and drives a ScheduleRun row through its lifecycle
(docs/deployment_aws.md WI-2). Everything here runs after compute_schedule has already
returned -- no CP-SAT/fixture-engine logic lives here, just DB writes and ScheduleRun
bookkeeping. Unlike the rest of schedule_job/, this module is DB-dependent on purpose: it's
the one piece that can't run inside a DB-free Lambda (WI-3's Lambda posts its result back to
routes_internal.py, which calls handle_schedule_result from inside a normal request instead).
"""
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.db import models
from app.schemas.tournament import CourtBookingWindow, ScheduleGenerationResponse
from app.services.live_updates import notify_tournament_changed
from app.services.team_progression import finalize_team_tie
from app.services.schedule_job.inputs import ScheduleJobInput
from app.services.schedule_job.outputs import ScheduleJobResult


def has_recorded_result(db: Session, tournament_id: str) -> bool:
    """True if any match in this tournament already has a real (non-bye/walkover) result --
    applying a new schedule would silently erase it. Checks both the legacy tables and
    LiveMatch, matching the Phase 2.0.3 transition split used everywhere else this is checked
    (a tournament scheduled before the cutover has its real data in the legacy tables; one
    scheduled after it has real data in LiveMatch instead -- never a mix for the same
    tournament, but this can't assume which state any given tournament is in)."""
    has_legacy = db.query(models.LegacyMatch).filter(
        models.LegacyMatch.tournament_id == tournament_id,
        models.LegacyMatch.is_completed == True,
        models.LegacyMatch.is_bye == False,
        models.LegacyMatch.is_walkover == False,
    ).first()
    has_legacy_team = db.query(models.LegacyTeamTieGame).join(models.TeamTie).filter(
        models.TeamTie.tournament_id == tournament_id,
        models.LegacyTeamTieGame.is_completed == True,
        models.LegacyTeamTieGame.is_skipped == False,
    ).first()
    has_live = db.query(models.LiveMatch).filter(
        models.LiveMatch.tournament_id == tournament_id,
        models.LiveMatch.status == models.LiveMatchStatus.COMPLETED,
        models.LiveMatch.result_type == models.MatchResultType.NORMAL,
    ).first()
    return bool(has_legacy or has_legacy_team or has_live)


def _apply_individual_result(db: Session, tournament: models.Tournament, result: ScheduleJobResult) -> None:
    db.query(models.LegacyMatch).filter(models.LegacyMatch.tournament_id == tournament.id).delete()
    db.query(models.LiveMatch).filter(models.LiveMatch.tournament_id == tournament.id).delete()
    db.query(models.Entry).filter(
        models.Entry.tournament_id == tournament.id,
        models.Entry.is_placeholder == True
    ).delete()
    db.flush()

    for m in result.matches:
        db.add(models.LiveMatch(
            id=m.id,
            tournament_id=tournament.id,
            match_type=models.MatchType(m.match_type),
            stage=models.LiveMatchStage(m.stage),
            round_num=m.round_num,
            group_id=m.group_id,
            side1_entry1_id=m.side1_entry1_id,
            side2_entry1_id=m.side2_entry1_id,
            side1_source=m.side1_source,
            side2_source=m.side2_source,
            status=models.LiveMatchStatus(m.status),
            result_type=models.MatchResultType(m.result_type) if m.result_type else None,
            winner_side=m.winner_side,
            court_id=m.court_ref,
            scheduled_start=m.scheduled_start,
            scheduled_end=m.scheduled_end,
        ))


def _apply_team_result(db: Session, tournament: models.Tournament, result: ScheduleJobResult) -> None:
    db.query(models.LegacyTeamTieGame).filter(
        models.LegacyTeamTieGame.tie_id.in_(
            db.query(models.TeamTie.id).filter(models.TeamTie.tournament_id == tournament.id)
        )
    ).delete(synchronize_session=False)
    db.query(models.TeamTie).filter(models.TeamTie.tournament_id == tournament.id).delete(synchronize_session=False)
    db.query(models.LegacyMatch).filter(models.LegacyMatch.tournament_id == tournament.id).delete(synchronize_session=False)
    db.query(models.LiveMatch).filter(models.LiveMatch.tournament_id == tournament.id).delete(synchronize_session=False)
    db.flush()

    tie_rows = {}
    for tie_result in result.ties:
        tie = models.TeamTie(
            id=tie_result.id, tournament_id=tournament.id,
            stage=models.MatchStage(tie_result.stage), round_num=tie_result.round_num,
            group_id=tie_result.group_id,
            team1_id=tie_result.team1_id, team2_id=tie_result.team2_id,
            winner_team_id=tie_result.winner_team_id,
            is_completed=tie_result.is_completed,
        )
        db.add(tie)
        tie_rows[tie_result.id] = tie
        for game in tie_result.games:
            db.add(models.LiveMatch(
                id=game.id,
                tournament_id=tournament.id,
                tie_id=game.tie_id,
                order_in_tie=game.order_in_tie,
                match_type=models.MatchType(game.match_type),
                stage=models.LiveMatchStage(game.stage),
                round_num=game.round_num,
                group_id=game.group_id,
                status=models.LiveMatchStatus(game.status),
                court_id=game.court_ref,
                scheduled_start=game.scheduled_start,
                scheduled_end=game.scheduled_end,
            ))

    for tie in tie_rows.values():
        if tie.is_completed and tie.stage == models.MatchStage.KNOCKOUT:
            finalize_team_tie(tie, db)


def apply_schedule_result(
    db: Session,
    tournament: models.Tournament,
    job_input: ScheduleJobInput,
    result: ScheduleJobResult,
) -> ScheduleGenerationResponse:
    """Persists a successful ScheduleJobResult -- deletes any prior generated schedule, writes
    the new LiveMatch/TeamTie rows, and updates the tournament's own status/summary. Caller
    (`handle_schedule_result`) owns the ScheduleRun row itself and the commit."""
    if job_input.tournament_type == models.TournamentType.TEAM.value:
        _apply_team_result(db, tournament, result)
    else:
        _apply_individual_result(db, tournament, result)

    # Keyed by court ID, not name -- a court can be renamed at any time after this, and that
    # key must keep resolving on the frontend regardless (see CourtBookingsSection).
    response_bookings = {
        court_id: CourtBookingWindow(**booking.model_dump())
        for court_id, booking in result.court_bookings.items()
    }
    tournament.schedule_summary = {
        "generated_at": datetime.utcnow().isoformat(),
        "makespan_minutes": result.makespan_minutes,
        "total_billable_hours": result.total_billable_hours,
        "total_estimated_cost": result.total_estimated_cost,
        "flat_booking_cost": result.flat_booking_cost,
        "savings": result.savings,
        "court_bookings": {name: window.model_dump(mode="json") for name, window in response_bookings.items()},
    }
    # Schedule is ready but play hasn't started yet -- the organiser starts it explicitly.
    tournament.status = models.TournamentStatus.SCHEDULING
    notify_tournament_changed(db, tournament.id)

    return ScheduleGenerationResponse(
        tournament_id=tournament.id, status=result.status,
        makespan_minutes=result.makespan_minutes,
        total_billable_hours=result.total_billable_hours,
        total_estimated_cost=result.total_estimated_cost,
        flat_booking_cost=result.flat_booking_cost,
        savings=result.savings,
        court_bookings=response_bookings,
        scheduled_matches_count=result.scheduled_matches_count,
    )


def handle_schedule_result(db: Session, run: models.ScheduleRun, result: ScheduleJobResult) -> None:
    """Called once compute_schedule has finished for `run` -- today only from the local
    background task (`schedule_job/backend.py`), later also from the Lambda callback route
    (WI-3). Stores the raw result, then either applies it (-> APPLIED) or marks the run
    FAILED with a reason. Never raises for an *expected* failure (infeasible solve, stale
    tournament state) -- those are normal outcomes recorded on the run, not route-level
    errors, since nothing is left to catch an exception out here. A genuinely unexpected
    exception from `apply_schedule_result` is left to propagate: the caller (which owns the
    DB session/commit) is responsible for rolling back and marking the run FAILED itself.
    """
    if run.status not in ("QUEUED", "RUNNING"):
        # Already handled: a duplicate callback, or this run was superseded by a newer
        # request before the computation finished. Idempotent no-op either way.
        return

    run.result = result.model_dump(mode="json")

    if result.status not in ("OPTIMAL", "FEASIBLE"):
        run.status = "FAILED"
        # result.error is set only for status == "ERROR" (the Lambda backend's handler.py
        # caught a genuine exception, WI-3) -- a real message beats the canned one below.
        run.error = result.error or f"Scheduler could not find a feasible schedule: {result.status}"
        run.finished_at = datetime.now(timezone.utc)
        return

    tournament = db.query(models.Tournament).filter(models.Tournament.id == run.tournament_id).first()
    if not tournament:
        run.status = "FAILED"
        run.error = "Tournament no longer exists."
        run.finished_at = datetime.now(timezone.utc)
        return
    if tournament.status not in (models.TournamentStatus.DRAFT, models.TournamentStatus.SCHEDULING):
        run.status = "FAILED"
        run.error = "Tournament is no longer in a state that accepts a generated schedule."
        run.finished_at = datetime.now(timezone.utc)
        return
    if has_recorded_result(db, tournament.id):
        run.status = "FAILED"
        run.error = "A match already has a recorded result, which would be lost."
        run.finished_at = datetime.now(timezone.utc)
        return

    job_input = ScheduleJobInput.model_validate(run.params)
    apply_schedule_result(db, tournament, job_input, result)
    run.status = "APPLIED"
    run.finished_at = datetime.now(timezone.utc)
