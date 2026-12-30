import math
import uuid
import random
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Union
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.orm import Session, joinedload

from app.api.dependencies import CurrentUser, ensure_tournament_access, get_db, require_operator_or_organiser, require_organiser
from app.core.config import settings
from app.db import models
from app.schemas.tournament import (
    TournamentCreate,
    TournamentResponse,
    TournamentDetailResponse,
    TournamentDetailsUpdate,
    ScheduleGenerationRequest,
    ScheduleGenerationResponse,
    ScheduleRunAccepted,
    ScheduleRunStatusResponse,
    CourtBookingWindow,
    TeamTieGameResponse,
)
from app.schemas.match import MatchResponse
from app.services.live_updates import notify_tournament_changed
from app.services.match_progression import finalize_athlete_career_stats
from app.services.read_models import rebuild_tournament_read_models
from app.services.backup_trigger import trigger_backup_now
from app.services.match_archive import archive_tournament_matches
from app.services.match_lookup import current_individual_matches
from app.services.team_competition import complete_team_tie, current_tie_games, finalize_team_athlete_career_stats, game_response_dict
from app.services.schedule_job.apply import has_recorded_result
from app.services.schedule_job.backend import dispatch_schedule_job
from app.services.schedule_job.compute import _round_datetime_up_to_grid, _round_datetime_down_to_grid
from app.services.schedule_job.inputs import CourtInput, EntryInput, ScheduleJobInput, TeamInput
from app.services.schedule_job.outputs import ScheduleJobResult

router = APIRouter(prefix="/tournaments", tags=["Tournaments"])


def _derive_schedule_summary(matches: List[Union[models.LegacyMatch, models.LiveMatch]], courts: List[models.Court]) -> Optional[dict]:
    """
    Reconstructs a cost/savings summary from persisted match times, for tournaments
    scheduled before schedule_summary existed (or if it's ever missing/stale).
    Mirrors the CP-SAT route's own math: booked window = first-match-start to
    last-match-end per court, billed in 30-minute increments at the average court rate.
    """
    if not courts:
        return None

    scheduled = [m for m in matches if m.court_id and m.scheduled_start_time and m.scheduled_end_time]
    if not scheduled:
        return None

    by_court: Dict[str, List[models.LegacyMatch]] = {}
    for m in scheduled:
        by_court.setdefault(m.court_id, []).append(m)

    avg_court_rate = sum(c.hourly_rate for c in courts) / len(courts)

    court_bookings = {}
    overall_start = None
    overall_end = None
    total_billable_hours = 0.0

    for court_id, court_matches in by_court.items():
        # Matches pack back-to-back at whatever cadence the format needs, so the first start
        # and last end rarely land on a clean slot boundary — round the booking window OUT
        # (never in) to the slots an organiser would actually reserve.
        first_match_start = min(m.scheduled_start_time for m in court_matches)
        last_match_end = max(m.scheduled_end_time for m in court_matches)
        booked_from = _round_datetime_down_to_grid(first_match_start)
        booked_until = _round_datetime_up_to_grid(last_match_end)
        duration_minutes = int((booked_until - booked_from).total_seconds() / 60)
        billed_hours = duration_minutes / 60.0
        court_cost = billed_hours * avg_court_rate
        total_billable_hours += billed_hours

        # Keyed by court ID, not name — a court can be renamed at any time, and this key must
        # keep resolving on the frontend regardless (see CourtBookingsSection / ScheduleSummaryTab).
        court_bookings[court_id] = {
            "booked_from": booked_from.isoformat(),
            "booked_until": booked_until.isoformat(),
            "duration_minutes": duration_minutes,
            "billed_hours": billed_hours,
            "court_cost": court_cost,
        }

        overall_start = first_match_start if overall_start is None else min(overall_start, first_match_start)
        overall_end = last_match_end if overall_end is None else max(overall_end, last_match_end)

    makespan_minutes = int((overall_end - overall_start).total_seconds() / 60)
    total_estimated_cost = total_billable_hours * avg_court_rate
    flat_hours_per_court = math.ceil(makespan_minutes / 30) * 0.5
    flat_booking_cost = flat_hours_per_court * len(courts) * avg_court_rate
    savings = max(flat_booking_cost - total_estimated_cost, 0.0)

    return {
        "generated_at": datetime.utcnow().isoformat(),
        "makespan_minutes": makespan_minutes,
        "total_billable_hours": total_billable_hours,
        "total_estimated_cost": total_estimated_cost,
        "flat_booking_cost": flat_booking_cost,
        "savings": savings,
        "court_bookings": court_bookings,
    }


# =====================================================================
# TOURNAMENT CRUD
# =====================================================================
@router.post("", response_model=TournamentDetailResponse, status_code=status.HTTP_201_CREATED)
def create_tournament(
    payload: TournamentCreate,
    current_user: CurrentUser = Depends(require_organiser),
    db: Session = Depends(get_db),
):
    """Creates a tournament along with its physical court assets."""
    tournament = models.Tournament(
        id=f"TOURN_{uuid.uuid4().hex[:8]}",
        name=payload.name,
        tournament_type=payload.tournament_type,
        format=payload.format,
        event_formats={key: value.value for key, value in (payload.event_formats or {}).items()} or None,
        team_config=payload.team_config.model_dump(mode="json") if payload.team_config else None,
        category=payload.category,
        match_duration_minutes=payload.match_duration_minutes,
        rest_time_minutes=payload.rest_time_minutes,
        shuttle_cost=payload.shuttle_cost,
        shuttle_matches_per_unit=payload.shuttle_matches_per_unit,
        venue=payload.venue,
        venue_link=payload.venue_link,
        tournament_date=payload.tournament_date,
        registration_status=payload.registration_status,
        max_players=payload.max_players,
        status=models.TournamentStatus.DRAFT,
        organiser_id=current_user.id,
    )
    if payload.scoring:
        # Left unset otherwise so the column's own default applies -- an explicit `None`
        # here would insert NULL and violate the NOT NULL constraint.
        tournament.scoring = payload.scoring.model_dump(mode="json")
    db.add(tournament)
    db.flush()

    # Create associated courts
    for idx, court_in in enumerate(payload.courts, start=1):
        court = models.Court(
            id=f"CRT_{uuid.uuid4().hex[:8]}",
            tournament_id=tournament.id,
            name=court_in.name or f"Court {idx}",
            hourly_rate=court_in.hourly_rate,
        )
        db.add(court)

    db.commit()
    db.refresh(tournament)
    return tournament


@router.get("", response_model=List[TournamentResponse])
def list_tournaments(
    current_user: CurrentUser = Depends(require_organiser),
    db: Session = Depends(get_db),
):
    """Lists tournaments the current organiser owns, co-organises, or (legacy) are unowned."""
    co_organised_ids = db.query(models.TournamentStaff.tournament_id).filter(
        models.TournamentStaff.account_id == current_user.id,
        models.TournamentStaff.role == models.TournamentStaffRole.CO_ORGANISER,
    )
    return db.query(models.Tournament).filter(
        (models.Tournament.organiser_id == current_user.id)
        | (models.Tournament.organiser_id.is_(None))
        | (models.Tournament.id.in_(co_organised_ids))
    ).order_by(models.Tournament.created_at.desc()).all()


@router.get("/{tournament_id}", response_model=TournamentDetailResponse)
def get_tournament(
    tournament_id: str,
    current_user: CurrentUser = Depends(require_operator_or_organiser),
    db: Session = Depends(get_db),
):
    """Fetches comprehensive details of a tournament (courts, players, scheduled matches)."""
    tournament = db.query(models.Tournament).filter(models.Tournament.id == tournament_id).first()
    if not tournament:
        raise HTTPException(status_code=404, detail="Tournament not found")
    ensure_tournament_access(tournament, current_user, db)

    # Tournaments scheduled before cost tracking was added have no stored schedule_summary.
    # Derive one from the persisted match times so the cost/savings figures still show up.
    # Also self-heals a summary stored before court_bookings was keyed by court ID (it used to
    # be keyed by name, which went stale the moment a court was renamed).
    # Always goes through current_individual_matches -- never short-circuit on the raw
    # `tournament.matches` (LegacyMatch) relationship, which would bypass its LiveMatch-first
    # preference entirely whenever LegacyMatch happens to be non-empty (see that function's
    # own docstring for the 2026-12-11 bug this caused: a started/scored match never showing
    # as such here).
    current_matches = current_individual_matches(tournament.id, db)

    # Phase 2.0.3 transition: each tie's real games may be in the legacy `tie.games`
    # relationship or in `LiveMatch` (via tie_id) -- current_tie_games resolves whichever one
    # actually holds them, same policy as everywhere else in this rework.
    tie_games_by_id = {tie.id: current_tie_games(tie, db) for tie in tournament.team_ties}

    stored_bookings = (tournament.schedule_summary or {}).get("court_bookings") or {}
    court_ids = {c.id for c in tournament.courts}
    is_stale = stored_bookings and not (set(stored_bookings) & court_ids)
    if tournament.schedule_summary is None or is_stale:
        scheduled_rows = current_matches or [g for games in tie_games_by_id.values() for g in games]
        derived = _derive_schedule_summary(scheduled_rows, tournament.courts)
        if derived:
            tournament.schedule_summary = derived

    if current_user.role == models.UserRole.OPERATOR:
        response = TournamentDetailResponse.model_validate(tournament).model_dump()
        response["matches"] = [MatchResponse.model_validate(m).model_dump() for m in current_matches]
        for tie_row, tie in zip(tournament.team_ties, response["team_ties"]):
            games = tie_games_by_id[tie_row.id]
            tie["games"] = [game_response_dict(game, tie_row) for game in games]
            tie_started = any(game.actual_start_time for game in games)
            if not tie_started:
                for game in tie["games"]:
                    game["team1_player_ids"] = None
                    game["team2_player_ids"] = None
        return response
    response = TournamentDetailResponse.model_validate(tournament)
    response.matches = [MatchResponse.model_validate(m) for m in current_matches]
    for tie_row, tie in zip(tournament.team_ties, response.team_ties):
        tie.games = [TeamTieGameResponse(**game_response_dict(game, tie_row)) for game in tie_games_by_id[tie_row.id]]
    return response


@router.patch("/{tournament_id}", response_model=TournamentResponse)
def update_tournament_details(
    tournament_id: str,
    payload: TournamentDetailsUpdate,
    current_user: CurrentUser = Depends(require_organiser),
    db: Session = Depends(get_db),
):
    """
    Edits venue/date/registration settings — pure logistics, so allowed at any status, including
    after a schedule is generated or the event has started. Note: this doesn't touch already-
    persisted match times, which were fixed to whatever start time was given when the schedule
    was generated.
    """
    tournament = db.query(models.Tournament).filter(models.Tournament.id == tournament_id).first()
    if not tournament:
        raise HTTPException(status_code=404, detail="Tournament not found")
    ensure_tournament_access(tournament, current_user, db)

    if payload.venue is not None:
        tournament.venue = payload.venue
    if payload.venue_link is not None:
        # An empty string clears a previously-set link rather than being stored as-is.
        tournament.venue_link = payload.venue_link or None
    if payload.tournament_date is not None:
        tournament.tournament_date = payload.tournament_date
    if payload.registration_status is not None:
        tournament.registration_status = payload.registration_status
    if payload.max_players is not None:
        tournament.max_players = payload.max_players

    db.commit()
    db.refresh(tournament)
    return tournament


# =====================================================================
# SCHEDULE GENERATION (asynchronous — docs/deployment_aws.md WI-2)
# =====================================================================
# The fixture-building + CP-SAT court-scheduling computation itself lives in
# app/services/schedule_job/ (compute_schedule) — a DB-free, FastAPI-free pure function, so the
# same computation can later run inside a Lambda with no DB access (WI-3). Persistence of a
# finished result lives in app/services/schedule_job/apply.py. This route's own job is just:
# validate, build a ScheduleJobInput, record a ScheduleRun row, dispatch it, and return
# immediately — the frontend polls GET .../schedule-runs/{run_id} for the outcome.
STUCK_RUN_TIMEOUT = timedelta(minutes=15)


def _build_team_schedule_input(
    tournament: models.Tournament,
    payload: ScheduleGenerationRequest,
    courts: List[models.Court],
    db: Session,
) -> ScheduleJobInput:
    teams = db.query(models.TournamentTeam).filter(
        models.TournamentTeam.tournament_id == tournament.id,
    ).order_by(models.TournamentTeam.seed.asc().nullslast()).all()
    config = tournament.team_config or {}
    order = config.get("match_order", [])
    if not order:
        raise HTTPException(status_code=400, detail="Configure the game order for each team tie first.")
    for team in teams:
        active_players = [p for p in team.players if not p.is_placeholder and not p.is_withdrawn]
        if not team.captain_player_id or team.captain_player_id not in {p.id for p in active_players}:
            raise HTTPException(status_code=400, detail=f"Assign an active captain to {team.name}.")
        required_singles = (config.get("singles_matches", 0) + config.get("max_singles_per_player", 0) - 1) // max(config.get("max_singles_per_player", 0), 1)
        required_doubles = (config.get("doubles_matches", 0) * 2 + config.get("max_doubles_per_player", 0) - 1) // max(config.get("max_doubles_per_player", 0), 1)
        required_mixed_doubles = (config.get("mixed_doubles_matches", 0) * 2 + config.get("max_mixed_doubles_per_player", 0) - 1) // max(config.get("max_mixed_doubles_per_player", 0), 1)
        required = max(required_singles, required_doubles, required_mixed_doubles)
        if len(active_players) < required:
            raise HTTPException(status_code=400, detail=f"{team.name} needs at least {required} active players for its tie settings.")

    return ScheduleJobInput(
        tournament_id=tournament.id,
        tournament_type=models.TournamentType.TEAM.value,
        format=tournament.format.value,
        start_time=payload.start_time,
        match_duration_minutes=tournament.match_duration_minutes,
        rest_time_minutes=tournament.rest_time_minutes,
        max_time_seconds=settings.SOLVER_MAX_SECONDS,
        courts=[
            CourtInput(id=c.id, hourly_rate=c.hourly_rate, available_from_minutes=c.available_from_minutes)
            for c in courts
        ],
        teams=[TeamInput(id=t.id, name=t.name, seed=t.seed) for t in teams],
        num_groups=payload.num_groups or 2,
        num_swiss_rounds=payload.num_swiss_rounds,
        match_order=order,
        completion_mode=config.get("completion_mode", "MAJORITY"),
    )


@router.post("/{tournament_id}/generate-schedule", response_model=ScheduleRunAccepted, status_code=202)
def generate_tournament_schedule(
    tournament_id: str,
    payload: ScheduleGenerationRequest,
    background_tasks: BackgroundTasks,
    current_user: CurrentUser = Depends(require_organiser),
    db: Session = Depends(get_db)
):
    """
    Validates the request, builds a ScheduleJobInput from the current roster/courts, and
    queues it as a ScheduleRun — the actual computation (fixture engine + CP-SAT solver) and
    persistence happen out-of-request (app/services/schedule_job/backend.py,
    SCHEDULER_BACKEND="local" today, "lambda" from WI-3). Poll
    GET .../schedule-runs/{run_id} for the outcome.
    """
    tournament = db.query(models.Tournament).filter(models.Tournament.id == tournament_id).first()
    if not tournament:
        raise HTTPException(status_code=404, detail="Tournament not found")
    ensure_tournament_access(tournament, current_user, db)

    # `event_formats` is also populated for a single chosen event (e.g. {"singles": ...}) --
    # only genuinely combined singles+doubles events are unimplemented here.
    if tournament.event_formats and len(tournament.event_formats) > 1:
        raise HTTPException(
            status_code=400,
            detail="Combined singles and doubles event fixture generation is not available yet.",
        )

    # Regeneration wipes every match below, so it's only safe before real play has begun.
    # DRAFT = first-ever generation; SCHEDULING = a schedule already exists but nothing's
    # started, so re-running it (after a withdrawal / roster change) just rebuilds from scratch.
    if tournament.status not in (models.TournamentStatus.DRAFT, models.TournamentStatus.SCHEDULING):
        raise HTTPException(
            status_code=400,
            detail="Cannot regenerate the schedule after the tournament has started or finished."
        )

    # Belt-and-braces: even in SCHEDULING, refuse if a real operator-submitted score has
    # somehow already been recorded — regenerating would silently erase it. Byes and
    # withdrawal walkovers are auto-resolved bookkeeping, not played results, so they're
    # fine to wipe — in fact a withdrawal walkover is exactly what regeneration is for.
    # Shared with handle_schedule_result's own re-check once the computation finishes, so the
    # rule can never drift between the two check points.
    if has_recorded_result(db, tournament_id):
        raise HTTPException(
            status_code=400,
            detail="Cannot regenerate — at least one match already has a recorded result, which would be lost."
        )

    real_players = db.query(models.Entry).filter(
        models.Entry.tournament_id == tournament_id,
        models.Entry.is_placeholder == False,
        models.Entry.is_withdrawn == False
    ).order_by(models.Entry.seed.asc().nullslast()).all()

    if len(real_players) < 2:
        raise HTTPException(status_code=400, detail="At least 2 players are required to schedule a tournament.")

    courts = db.query(models.Court).filter(models.Court.tournament_id == tournament_id).all()
    if not courts:
        raise HTTPException(status_code=400, detail="At least 1 court must be configured for this tournament.")

    if tournament.tournament_type == models.TournamentType.TEAM:
        job_input = _build_team_schedule_input(tournament, payload, courts, db)
    else:
        job_input = ScheduleJobInput(
            tournament_id=tournament_id,
            tournament_type=models.TournamentType.INDIVIDUAL.value,
            format=tournament.format.value,
            start_time=payload.start_time,
            match_duration_minutes=tournament.match_duration_minutes,
            rest_time_minutes=tournament.rest_time_minutes,
            max_time_seconds=settings.SOLVER_MAX_SECONDS,
            courts=[
                CourtInput(id=c.id, hourly_rate=c.hourly_rate, available_from_minutes=c.available_from_minutes)
                for c in courts
            ],
            entries=[EntryInput(id=p.id, name=p.name, seed=p.seed, team=p.team) for p in real_players],
            num_groups=payload.num_groups,
            num_swiss_rounds=payload.num_swiss_rounds,
            matches_per_player=payload.matches_per_player,
        )

    # Supersede any run still in flight for this tournament — a new request makes any older,
    # not-yet-applied one stale. Updates status rather than deleting: ScheduleRun is kept as a
    # permanent history, same as every other append-only table in this app.
    db.query(models.ScheduleRun).filter(
        models.ScheduleRun.tournament_id == tournament_id,
        models.ScheduleRun.status.in_(["QUEUED", "RUNNING"]),
    ).update({"status": "SUPERSEDED"}, synchronize_session=False)

    run = models.ScheduleRun(
        tournament_id=tournament_id,
        requested_by=current_user.id,
        status="QUEUED",
        params=job_input.model_dump(mode="json"),
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    dispatch_schedule_job(db, background_tasks, run, job_input)

    return ScheduleRunAccepted(run_id=run.id, status=run.status)


@router.get("/{tournament_id}/schedule-runs/{run_id}", response_model=ScheduleRunStatusResponse)
def get_schedule_run(
    tournament_id: str,
    run_id: str,
    current_user: CurrentUser = Depends(require_organiser),
    db: Session = Depends(get_db)
):
    """Polled by the frontend after generate-schedule returns a run id. A run stuck in
    QUEUED/RUNNING past STUCK_RUN_TIMEOUT is treated as failed — checked lazily here rather
    than by any background monitor, since nothing else ever reads a run this soon after it's
    abandoned."""
    tournament = db.query(models.Tournament).filter(models.Tournament.id == tournament_id).first()
    if not tournament:
        raise HTTPException(status_code=404, detail="Tournament not found")
    ensure_tournament_access(tournament, current_user, db)

    run = db.query(models.ScheduleRun).filter(
        models.ScheduleRun.id == run_id,
        models.ScheduleRun.tournament_id == tournament_id,
    ).first()
    if not run:
        raise HTTPException(status_code=404, detail="Schedule run not found")

    if run.status in ("QUEUED", "RUNNING") and datetime.now(timezone.utc) - run.created_at > STUCK_RUN_TIMEOUT:
        run.status = "FAILED"
        run.error = "Timed out waiting for the scheduler."
        run.finished_at = datetime.now(timezone.utc)
        db.commit()

    summary = None
    if run.status == "APPLIED" and run.result:
        result = ScheduleJobResult.model_validate(run.result)
        court_bookings = {
            court_id: CourtBookingWindow(**booking.model_dump())
            for court_id, booking in result.court_bookings.items()
        }
        summary = ScheduleGenerationResponse(
            tournament_id=tournament_id, status=result.status,
            makespan_minutes=result.makespan_minutes,
            total_billable_hours=result.total_billable_hours,
            total_estimated_cost=result.total_estimated_cost,
            flat_booking_cost=result.flat_booking_cost,
            savings=result.savings,
            court_bookings=court_bookings,
            scheduled_matches_count=result.scheduled_matches_count,
        )

    return ScheduleRunStatusResponse(run_id=run.id, status=run.status, error=run.error, summary=summary)

@router.delete("/{tournament_id}", status_code=status.HTTP_200_OK)
def delete_tournament(
    tournament_id: str,
    current_user: CurrentUser = Depends(require_organiser),
    db: Session = Depends(get_db)
):
    """Permanently deletes a tournament with its players, courts, matches and operator invites."""
    tournament = db.query(models.Tournament).filter(models.Tournament.id == tournament_id).first()
    if not tournament:
        raise HTTPException(status_code=404, detail="Tournament not found")
    ensure_tournament_access(tournament, current_user, db)

    operator_ids = {
        s.account_id for s in tournament.staff if s.role == models.TournamentStaffRole.OPERATOR
    }

    db.delete(tournament)
    db.flush()

    # Operator accounts exist only to score one tournament's matches; drop the ones left with no invites.
    for operator_id in operator_ids:
        still_assigned = db.query(models.TournamentStaff).filter(
            models.TournamentStaff.account_id == operator_id,
            models.TournamentStaff.role == models.TournamentStaffRole.OPERATOR,
        ).first()
        if not still_assigned:
            db.query(models.Account).filter(
                models.Account.id == operator_id, models.Account.role == models.UserRole.OPERATOR
            ).delete(synchronize_session=False)

    db.commit()
    return {"message": "Tournament deleted.", "tournament_id": tournament_id}


@router.post("/{tournament_id}/start", response_model=TournamentResponse)
def start_tournament(
    tournament_id: str,
    current_user: CurrentUser = Depends(require_organiser),
    db: Session = Depends(get_db)
):
    """Marks a scheduled tournament as live. Requires a schedule to already be generated."""
    tournament = db.query(models.Tournament).filter(models.Tournament.id == tournament_id).first()
    if not tournament:
        raise HTTPException(status_code=404, detail="Tournament not found")
    ensure_tournament_access(tournament, current_user, db)

    if tournament.status != models.TournamentStatus.SCHEDULING:
        raise HTTPException(
            status_code=400,
            detail="Generate a schedule before starting the tournament."
        )

    tournament.status = models.TournamentStatus.IN_PROGRESS
    notify_tournament_changed(db, tournament_id)
    db.commit()
    db.refresh(tournament)
    return tournament


@router.post("/{tournament_id}/end", response_model=TournamentResponse)
def end_tournament(
    tournament_id: str,
    background_tasks: BackgroundTasks,
    current_user: CurrentUser = Depends(require_organiser),
    db: Session = Depends(get_db)
):
    """Marks a live tournament as completed."""
    tournament = db.query(models.Tournament).filter(models.Tournament.id == tournament_id).first()
    if not tournament:
        raise HTTPException(status_code=404, detail="Tournament not found")
    ensure_tournament_access(tournament, current_user, db)

    if tournament.status != models.TournamentStatus.IN_PROGRESS:
        raise HTTPException(
            status_code=400,
            detail="Only a live tournament can be ended."
        )

    # Byes and walkovers are already marked is_completed at creation/resolution time, so this
    # only blocks on matches — including the final — that genuinely haven't been played yet.
    # Phase 2.0.3 transition: checked against whichever table holds this tournament's real
    # individual-match data (LegacyMatch pre-cutover, LiveMatch post-cutover) -- a direct
    # LegacyMatch-only query here would always pass for a LiveMatch-backed tournament,
    # silently letting it end with real matches still unplayed.
    incomplete_match = next(
        (m for m in current_individual_matches(tournament_id, db) if not m.is_completed), None
    )
    incomplete_team_tie = db.query(models.TeamTie).filter(
        models.TeamTie.tournament_id == tournament_id,
        models.TeamTie.is_completed == False,
    ).first()
    if incomplete_match or incomplete_team_tie:
        raise HTTPException(
            status_code=400,
            detail="Cannot end the tournament — some matches or team ties haven't been completed yet."
        )

    tournament.status = models.TournamentStatus.COMPLETED
    if tournament.tournament_type == models.TournamentType.INDIVIDUAL:
        finalize_athlete_career_stats(tournament_id, db)
    else:
        # Phase 3.1: real gap found while scoping Phase 3 -- team tournaments never updated
        # career stats at all before this (confirmed: nothing in team_competition.py/
        # routes_team_ties.py ever touched models.Player).
        finalize_team_athlete_career_stats(tournament_id, db)
    # Phase 3.1: builds the new Layer B read-model rows (player_tournament_results/
    # player_match_history/tournament_summary/player_profile) for this tournament. Runs for
    # both tournament types; read by routes_athletes.py since Phase 3.3.
    rebuild_tournament_read_models(tournament_id, db)
    # Phase 2.0.3.6.2: moves this tournament's LiveMatch rows into the Match archive table —
    # must run after everything above that still reads LiveMatch for this tournament (career
    # stats, read models), since it deletes those rows once copied.
    archive_tournament_matches(tournament_id, db)
    notify_tournament_changed(db, tournament_id)
    db.commit()
    db.refresh(tournament)
    # Pre-close dump (docs/deployment_aws.md WI-5) -- a flag write, not the dump itself, so
    # this never blocks the response even if the backup side is slow or unavailable.
    background_tasks.add_task(trigger_backup_now)
    return tournament


@router.post("/{tournament_id}/finalize-seeding", status_code=status.HTTP_200_OK)
def finalize_tournament_seeding(
    tournament_id: str,
    current_user: CurrentUser = Depends(require_organiser),
    db: Session = Depends(get_db),
):
    """
    Automatically assigns seeds to all registered players.
    - Ranked players are ordered by their global ranking points.
    - Unranked (new) players are randomized and appended to the bottom.
    """
    tournament = db.query(models.Tournament).filter(models.Tournament.id == tournament_id).first()
    if not tournament:
        raise HTTPException(status_code=404, detail="Tournament not found")
    ensure_tournament_access(tournament, current_user, db)

    # Allowed through SCHEDULING too — this only rewrites Player.seed, it doesn't touch matches,
    # so it's safe to re-run after adding/withdrawing players, right before regenerating the
    # schedule to pick up the new seed order.
    if tournament.status not in (models.TournamentStatus.DRAFT, models.TournamentStatus.SCHEDULING):
        raise HTTPException(status_code=400, detail="Cannot alter seeding after the tournament has started or finished.")

    # Fetch all real players (no placeholders, no withdrawals) with their athlete data attached
    players = db.query(models.Entry).options(joinedload(models.Entry.athlete)).filter(
        models.Entry.tournament_id == tournament_id,
        models.Entry.is_placeholder == False,
        models.Entry.is_withdrawn == False
    ).all()

    if not players:
        raise HTTPException(status_code=400, detail="No players found in this tournament.")

    ranked_players = []
    unranked_players = []

    # Separate ranked from unranked
    for p in players:
        # Check athlete's global points, default to 0 if none
        points = p.athlete.ranking_points if p.athlete else 0.0
        
        if points > 0:
            # We also include matches_won as a tiebreaker
            tiebreaker = p.athlete.matches_won if p.athlete else 0
            ranked_players.append((points, tiebreaker, p))
        else:
            unranked_players.append(p)

    # Sort ranked players: Primary=points (DESC), Secondary=matches_won (DESC)
    ranked_players.sort(key=lambda x: (x[0], x[1]), reverse=True)

    # Shuffle unranked players randomly
    random.seed() # Use system time for randomness
    random.shuffle(unranked_players)

    # Apply seeds consecutively
    current_seed = 1
    
    # 1. Assign top seeds to ranked players
    for pts, tb, p in ranked_players:
        p.seed = current_seed
        current_seed += 1

    # 2. Assign remaining seeds to randomized unranked players
    for p in unranked_players:
        p.seed = current_seed
        current_seed += 1

    db.commit()

    return {
        "message": "Seeding finalized successfully.",
        "total_players": len(players),
        "ranked_players_seeded": len(ranked_players),
        "unranked_players_randomized": len(unranked_players)
    }
