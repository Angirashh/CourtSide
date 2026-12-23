from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field, ConfigDict
from app.db.models import UserRole


class GameScore(BaseModel):
    """Represents the rally score for an individual set/game."""
    p1: int = Field(..., ge=0, examples=[21])
    p2: int = Field(..., ge=0, examples=[18])


class MatchBase(BaseModel):
    # str, not MatchStage: a LiveMatch row (Phase 2.0.3, folded-in team-tie games) can be
    # FRIENDLY, a 6th value MatchStage doesn't have -- see app/db/models.py's LiveMatchStage.
    # Only used by MatchResponse (a response shape), so this doesn't loosen any request-side
    # input validation.
    stage: str
    round_num: int = Field(..., ge=1, examples=[1])
    group_id: Optional[str] = Field(None, examples=["Group_A"])
    player1_id: Optional[str] = None
    player2_id: Optional[str] = None


class MatchScoreSubmission(BaseModel):
    """Payload for court operators to submit match results."""
    winner_id: str
    scores: List[GameScore] = Field(
        ...,
        min_length=1,
        max_length=9,
        description="Set scores (up to tournament's configured best_of)",
        examples=[[{"p1": 21, "p2": 19}, {"p1": 21, "p2": 15}]]
    )


class MatchScheduleUpdate(BaseModel):
    """Payload used by the CP-SAT scheduler to attach times and courts."""
    court_id: str
    scheduled_start_time: datetime
    scheduled_end_time: datetime


class MatchResponse(MatchBase):
    id: str
    tournament_id: str
    winner_id: Optional[str] = None
    court_id: Optional[str] = None
    scheduled_start_time: Optional[datetime] = None
    scheduled_end_time: Optional[datetime] = None
    # str, not MatchStatus: a LiveMatch row (Phase 2.0.3) can be PENDING, a 4th value
    # MatchStatus doesn't have -- see app/db/models.py's LiveMatchStatus.
    status: str
    actual_start_time: Optional[datetime] = None
    actual_end_time: Optional[datetime] = None
    is_completed: bool
    is_bye: bool
    is_walkover: bool = False
    is_no_result: bool = False
    scores: Optional[List[dict]] = None
    operator_role: Optional[UserRole] = None

    model_config = ConfigDict(from_attributes=True)