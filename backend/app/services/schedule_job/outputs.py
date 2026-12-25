from datetime import datetime
from typing import Dict, List, Optional
from pydantic import BaseModel


class CourtBookingResult(BaseModel):
    booked_from: datetime
    booked_until: datetime
    duration_minutes: int
    billed_hours: float
    court_cost: float


class MatchResult(BaseModel):
    """Everything needed to build one `models.LiveMatch` row, keyed the same way the model's
    own columns are (so persistence in the route is a direct field-by-field copy)."""

    id: str
    match_type: str  # models.MatchType value
    stage: str  # models.LiveMatchStage value
    round_num: int
    group_id: Optional[str] = None
    side1_entry1_id: Optional[str] = None
    side2_entry1_id: Optional[str] = None
    side1_source: Optional[str] = None
    side2_source: Optional[str] = None
    status: str  # models.LiveMatchStatus value
    result_type: Optional[str] = None  # models.MatchResultType value
    winner_side: Optional[int] = None
    court_ref: Optional[str] = None  # the DB Court.id this match landed on, if scheduled
    scheduled_start: Optional[datetime] = None
    scheduled_end: Optional[datetime] = None
    # TEAM path only
    tie_id: Optional[str] = None
    order_in_tie: Optional[int] = None


class TeamTieResult(BaseModel):
    """Everything needed to build one `models.TeamTie` row plus its ordered `games`."""

    id: str
    stage: str  # models.MatchStage value
    round_num: int
    group_id: Optional[str] = None
    team1_id: Optional[str] = None
    team2_id: Optional[str] = None
    winner_team_id: Optional[str] = None
    is_completed: bool = False
    games: List[MatchResult] = []


class ScheduleJobResult(BaseModel):
    status: str  # CP-SAT StatusName: OPTIMAL/FEASIBLE/INFEASIBLE/... or NO_ACTIVE_MATCHES
    makespan_minutes: int
    total_billable_hours: float
    total_estimated_cost: float
    flat_booking_cost: float
    savings: float
    court_bookings: Dict[str, CourtBookingResult] = {}  # keyed by DB Court.id
    matches: List[MatchResult] = []  # populated for tournament_type == INDIVIDUAL
    ties: List[TeamTieResult] = []  # populated for tournament_type == TEAM
    scheduled_matches_count: int = 0
