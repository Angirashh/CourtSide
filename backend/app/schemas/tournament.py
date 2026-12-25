from datetime import date, datetime
from typing import Optional, List, Dict, Literal
from pydantic import BaseModel, Field, ConfigDict, model_validator
from app.db.models import RegistrationStatus, TournamentFormat, TournamentStatus, TournamentCategory, TournamentType
from app.schemas.player import PlayerResponse
from app.schemas.match import MatchResponse


# =====================================================================
# COURT SCHEMAS
# =====================================================================
class CourtBase(BaseModel):
    name: str = Field(..., examples=["Court 1"])
    hourly_rate: float = Field(default=0.0, ge=0.0, examples=[40.0])
    available_from_minutes: int = Field(
        default=0,
        ge=0,
        le=1440,
        examples=[30],
        description="Minutes after the tournament's chosen kickoff time before this court is "
                    "actually free to use — e.g. 30 if this court isn't booked until half an "
                    "hour after the others. 0 means available from the very start, like every "
                    "court by default."
    )


class CourtCreate(CourtBase):
    pass


class CourtUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100, examples=["Court 1"])
    hourly_rate: Optional[float] = Field(None, ge=0.0, examples=[300.0])
    available_from_minutes: Optional[int] = Field(None, ge=0, le=1440, examples=[30])


class CourtResponse(CourtBase):
    id: str
    tournament_id: str

    model_config = ConfigDict(from_attributes=True)


class CourtRescheduleRequest(BaseModel):
    new_start_time: datetime = Field(
        ...,
        examples=["2026-10-12T13:30:00"],
        description="When this court's next upcoming match should now start. Every not-yet-started "
                    "match already scheduled on the court shifts by the same amount, preserving the "
                    "gaps between them; the court's booking window and cost are recomputed to match."
    )


# =====================================================================
# TOURNAMENT SCHEMAS
# =====================================================================
class ScoringConfig(BaseModel):
    """Per-tournament game rules for Phase 2.1's live-scoring engine. Independently
    organiser-overridable per field -- never derived from `category`; the defaults below are
    just what pre-fills when an organiser doesn't touch it."""
    points_to_win: int = Field(21, ge=1, le=99)
    win_by: int = Field(2, ge=1, le=10)
    cap: int = Field(30, ge=1, le=99)
    best_of: int = Field(3, ge=1, le=9)

    @model_validator(mode="after")
    def validate_rules(self):
        if self.cap < self.points_to_win:
            raise ValueError("cap cannot be lower than points_to_win.")
        if self.best_of % 2 == 0:
            raise ValueError("best_of must be an odd number, so a match always has a decisive winner.")
        return self


class TournamentBase(BaseModel):
    name: str = Field(..., min_length=2, max_length=150, examples=["All England Open 2026"])
    tournament_type: TournamentType = TournamentType.INDIVIDUAL
    format: TournamentFormat
    event_formats: Optional[Dict[str, TournamentFormat]] = None
    team_config: Optional["TeamTieConfig"] = None
    scoring: Optional[ScoringConfig] = None
    category: Optional[TournamentCategory] = None
    match_duration_minutes: int = Field(default=15, ge=10, le=120)
    rest_time_minutes: int = Field(default=10, ge=0, le=120)
    shuttle_cost: float = Field(default=220.0, ge=0, examples=[220.0])
    shuttle_matches_per_unit: int = Field(default=3, ge=1, examples=[3])
    venue: Optional[str] = Field(default=None, max_length=200, examples=["Koramangala Indoor Stadium"])
    venue_link: Optional[str] = Field(default=None, max_length=500, examples=["https://maps.google.com/?q=..."])
    tournament_date: Optional[date] = Field(default=None, examples=["2026-10-12"])
    registration_status: RegistrationStatus = Field(
        default=RegistrationStatus.NOT_OPEN,
        description="NOT_OPEN, OPEN, or CLOSED. NOT_OPEN by default on creation.",
    )
    max_players: Optional[int] = Field(
        default=None, ge=1, description="Optional roster cap shown as a public progress bar. Uncapped if unset."
    )


class TeamTieConfig(BaseModel):
    singles_matches: int = Field(0, ge=0, le=30)
    doubles_matches: int = Field(0, ge=0, le=30)
    mixed_doubles_matches: int = Field(0, ge=0, le=30)
    max_singles_per_player: int = Field(0, ge=0, le=30)
    max_doubles_per_player: int = Field(0, ge=0, le=30)
    max_mixed_doubles_per_player: int = Field(0, ge=0, le=30)
    match_order: List[Literal["SINGLES", "DOUBLES", "MIXED_DOUBLES"]]
    completion_mode: Literal["MAJORITY", "PLAY_ALL"] = "MAJORITY"

    @model_validator(mode="after")
    def validate_slots(self):
        if self.singles_matches + self.doubles_matches + self.mixed_doubles_matches == 0:
            raise ValueError("Add at least one singles, doubles, or mixed doubles match.")
        if self.match_order.count("SINGLES") != self.singles_matches:
            raise ValueError("Match order must contain the configured number of singles matches.")
        if self.match_order.count("DOUBLES") != self.doubles_matches:
            raise ValueError("Match order must contain the configured number of doubles matches.")
        if self.match_order.count("MIXED_DOUBLES") != self.mixed_doubles_matches:
            raise ValueError("Match order must contain the configured number of mixed doubles matches.")
        if self.max_singles_per_player > self.singles_matches:
            raise ValueError("A player's singles limit cannot exceed the singles matches in a tie.")
        if self.max_doubles_per_player > self.doubles_matches:
            raise ValueError("A player's doubles limit cannot exceed the doubles matches in a tie.")
        if self.max_mixed_doubles_per_player > self.mixed_doubles_matches:
            raise ValueError("A player's mixed doubles limit cannot exceed the mixed doubles matches in a tie.")
        if self.singles_matches and self.max_singles_per_player == 0:
            raise ValueError("Set a per-player singles limit.")
        if self.doubles_matches and self.max_doubles_per_player == 0:
            raise ValueError("Set a per-player doubles limit.")
        if self.mixed_doubles_matches and self.max_mixed_doubles_per_player == 0:
            raise ValueError("Set a per-player mixed doubles limit.")
        return self


TournamentBase.model_rebuild()


class TournamentCreate(TournamentBase):
    category: TournamentCategory
    venue: str = Field(..., min_length=2, max_length=200, examples=["Koramangala Indoor Stadium"])
    tournament_date: date = Field(..., examples=["2026-10-12"])
    courts: Optional[List[CourtCreate]] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_competition_setup(self):
        if self.tournament_type == TournamentType.TEAM:
            if self.format in (TournamentFormat.TEAM_FRIENDLY, TournamentFormat.ROUND_ROBIN):
                raise ValueError("Team tournaments require a team competition format.")
            if self.team_config is None:
                raise ValueError("Configure the singles and doubles matches for each team tie.")
            if self.event_formats:
                raise ValueError("Team tournaments use one competition format for teams.")
        elif self.format in (TournamentFormat.TEAM_FRIENDLY, TournamentFormat.ROUND_ROBIN):
            if self.event_formats:
                raise ValueError(f"{self.format.value} keeps its existing setup.")
            if self.team_config is not None:
                raise ValueError(f"{self.format.value} keeps its existing setup.")
        else:
            if self.team_config is not None:
                raise ValueError("Team tie settings are only available for team tournaments.")
            if self.event_formats:
                if set(self.event_formats) - {"singles", "doubles"}:
                    raise ValueError("Event formats can only be set for singles and doubles.")
                if {TournamentFormat.TEAM_FRIENDLY, TournamentFormat.ROUND_ROBIN} & set(self.event_formats.values()):
                    raise ValueError("Team Friendly and Round Robin cannot be selected as an individual event format.")
        return self


class TournamentDetailsUpdate(BaseModel):
    """
    Organiser-side edit of pure logistics info — deliberately narrower than TournamentUpdate:
    no status/format/scheduling-parameter fields here, so this endpoint can't be used to sidestep
    the dedicated lifecycle/schedule-generation routes. Safe to call at any tournament status.
    """
    venue: Optional[str] = Field(None, min_length=2, max_length=200, examples=["Koramangala Indoor Stadium"])
    venue_link: Optional[str] = Field(None, max_length=500, examples=["https://maps.google.com/?q=..."])
    tournament_date: Optional[date] = Field(None, examples=["2026-10-12"])
    registration_status: Optional[RegistrationStatus] = Field(
        None, description="Set to NOT_OPEN, OPEN, or CLOSED. Auto-flips to CLOSED when the roster cap is reached."
    )
    max_players: Optional[int] = Field(None, ge=1, description="Optional roster cap. Uncapped if never set.")


class TournamentUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=150)
    status: Optional[TournamentStatus] = None
    category: Optional[TournamentCategory] = None
    match_duration_minutes: Optional[int] = Field(None, ge=10, le=120)
    rest_time_minutes: Optional[int] = Field(None, ge=0, le=120)
    shuttle_cost: Optional[float] = Field(None, ge=0)
    shuttle_matches_per_unit: Optional[int] = Field(None, ge=1)
    venue: Optional[str] = Field(None, min_length=2, max_length=200)
    venue_link: Optional[str] = Field(None, max_length=500)
    tournament_date: Optional[date] = None
    scoring: Optional[ScoringConfig] = None


class TournamentResponse(TournamentBase):
    id: str
    status: TournamentStatus
    scoring: ScoringConfig
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# =====================================================================
# SCHEDULING ENGINE PAYLOADS
# =====================================================================
class ScheduleGenerationRequest(BaseModel):
    start_time: datetime = Field(
        ...,
        examples=["2026-10-12T09:00:00"],
        description="Target tournament kickoff datetime"
    )
    num_groups: Optional[int] = Field(
        default=2,
        ge=1,
        description="Required if format is GROUP_KNOCKOUT"
    )
    num_swiss_rounds: Optional[int] = Field(
        default=None,
        ge=1,
        description="SWISS_KNOCKOUT only. Defaults to ceil(log2(players)); at most players - 1."
    )
    matches_per_player: Optional[int] = Field(
        default=None,
        ge=1,
        description="Required if format is TEAM_FRIENDLY or ROUND_ROBIN. Every player plays "
                     "exactly this many distinct opponents — for TEAM_FRIENDLY these must be "
                     "cross-team (so both teams must be the same size); for ROUND_ROBIN they're "
                     "drawn at random from the whole roster."
    )


class CourtBookingWindow(BaseModel):
    booked_from: datetime
    booked_until: datetime
    duration_minutes: int
    billed_hours: float
    court_cost: float


class CourtRescheduleResponse(BaseModel):
    court_id: str
    delta_minutes: int
    shifted_matches_count: int
    booking: Optional[CourtBookingWindow] = None


class ScheduleSummary(BaseModel):
    """Persisted snapshot of the last CP-SAT run, surfaced on tournament detail."""
    generated_at: datetime
    makespan_minutes: int
    total_billable_hours: float
    total_estimated_cost: float
    flat_booking_cost: float
    savings: float
    court_bookings: Dict[str, CourtBookingWindow]


class TournamentDetailResponse(TournamentResponse):
    courts: List[CourtResponse] = []
    players: List[PlayerResponse] = []
    matches: List[MatchResponse] = []
    schedule_summary: Optional[ScheduleSummary] = None
    teams: List["TournamentTeamResponse"] = []
    team_ties: List["TeamTieResponse"] = []


class TournamentTeamResponse(BaseModel):
    id: str
    tournament_id: str
    name: str
    seed: Optional[int] = None
    captain_player_id: Optional[str] = None
    player_ids: List[str] = []

    model_config = ConfigDict(from_attributes=True)


class TournamentTeamCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)


class TournamentTeamUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=80)
    captain_player_id: Optional[str] = None
    seed: Optional[int] = Field(None, ge=1)


class TeamTieGameResponse(BaseModel):
    id: str
    order_num: int
    match_type: Literal["SINGLES", "DOUBLES", "MIXED_DOUBLES"]
    team1_player_ids: Optional[List[str]] = None
    team2_player_ids: Optional[List[str]] = None
    winner_team_id: Optional[str] = None
    scores: Optional[List[dict]] = None
    court_id: Optional[str] = None
    scheduled_start_time: Optional[datetime] = None
    scheduled_end_time: Optional[datetime] = None
    actual_start_time: Optional[datetime] = None
    actual_end_time: Optional[datetime] = None
    status: str
    is_completed: bool
    is_skipped: bool

    model_config = ConfigDict(from_attributes=True)


class TeamTieResponse(BaseModel):
    id: str
    tournament_id: str
    stage: str
    round_num: int
    group_id: Optional[str] = None
    team1_id: Optional[str] = None
    team2_id: Optional[str] = None
    winner_team_id: Optional[str] = None
    is_draw: bool
    is_completed: bool
    lineups_locked: bool
    my_team_id: Optional[str] = None
    games: List[TeamTieGameResponse] = []

    model_config = ConfigDict(from_attributes=True)


TournamentDetailResponse.model_rebuild()


class ScheduleGenerationResponse(BaseModel):
    tournament_id: str
    status: str
    makespan_minutes: int
    total_billable_hours: float
    total_estimated_cost: float
    flat_booking_cost: float
    savings: float
    court_bookings: Dict[str, CourtBookingWindow]
    scheduled_matches_count: int


# =====================================================================
# ASYNC SCHEDULE RUNS (docs/deployment_aws.md WI-2)
# =====================================================================
class ScheduleRunAccepted(BaseModel):
    """Returned immediately by `POST /tournaments/{id}/generate-schedule` -- the computation
    itself runs in the background; poll `GET .../schedule-runs/{run_id}` for the outcome."""
    run_id: str
    status: str


class ScheduleRunStatusResponse(BaseModel):
    run_id: str
    status: str
    error: Optional[str] = None
    # Only set once status == "APPLIED" -- the same shape generate-schedule used to return
    # synchronously, kept stable so the frontend's existing summary UI needs no changes.
    summary: Optional[ScheduleGenerationResponse] = None
