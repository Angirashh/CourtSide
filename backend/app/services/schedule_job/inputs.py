from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel


class CourtInput(BaseModel):
    id: str
    hourly_rate: float
    available_from_minutes: int = 0


class EntryInput(BaseModel):
    id: str
    name: str
    seed: Optional[int] = None
    # TEAM_FRIENDLY only — "A"/"B", mirrors `Entry.team`.
    team: Optional[str] = None


class TeamInput(BaseModel):
    id: str
    name: str
    seed: Optional[int] = None


class ScheduleJobInput(BaseModel):
    """Everything `compute_schedule` needs to build template fixtures and run the court
    solver, with no DB/ORM objects — plain data only, so the same input can be built from a
    live DB session today or from a JSON payload inside a Lambda invocation later
    (docs/deployment_aws.md WI-2/WI-3)."""

    tournament_id: str
    tournament_type: str  # models.TournamentType value: "INDIVIDUAL" | "TEAM"
    format: str  # models.TournamentFormat value
    start_time: datetime
    match_duration_minutes: int
    rest_time_minutes: int
    # None keeps CourtScheduler's own default (10.0) — see cp_sat_solver.py.
    max_time_seconds: Optional[float] = None
    courts: List[CourtInput]

    # INDIVIDUAL only (includes TEAM_FRIENDLY, which is an INDIVIDUAL-type tournament whose
    # entries are split into two labelled teams via `EntryInput.team`, not a TEAM-type
    # tournament of `TournamentTeam` rows — see routes_tournaments.py's dispatch).
    entries: List[EntryInput] = []
    num_groups: Optional[int] = None
    num_swiss_rounds: Optional[int] = None
    matches_per_player: Optional[int] = None

    # TEAM only (TournamentType.TEAM — ties between `TournamentTeam` rows)
    teams: List[TeamInput] = []
    match_order: List[str] = []  # team_config["match_order"], MatchType values as strings
    completion_mode: str = "MAJORITY"  # "MAJORITY" | "PLAY_ALL"
