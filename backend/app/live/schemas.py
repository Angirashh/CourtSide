"""Request/response payloads for `app/live/routes.py`. Kept inside this package (not
`app/schemas/`) since `app/live/` is a deliberately self-contained unit, per
docs/architecture.md S:6.4's own file list -- unlike every other route file, this one's
routes live outside `app/api/`, so its schemas stay out of `app/schemas/` too."""
from typing import List, Optional

from pydantic import BaseModel, Field


class StartLiveMatchPayload(BaseModel):
    court_id: Optional[str] = Field(
        None, description="Overrides the match's already-scheduled court, if given."
    )


class ScoreUpdatePayload(BaseModel):
    """`PUT /live/matches/{id}/score` -- architecture.md S:6.2. The operator always sends
    full current state for the game in progress, never a delta; the server keeps the highest
    `seq` per match and ignores anything not strictly newer."""
    seq: int = Field(..., ge=1)
    game_no: int = Field(..., ge=1)
    s1: int = Field(..., ge=0)
    s2: int = Field(..., ge=0)


class ScoreUpdateResponse(BaseModel):
    accepted: bool
    seq: Optional[int] = None
    reason: Optional[str] = None
    current_seq: Optional[int] = None
    state: Optional[dict] = None


class LiveMatchStateResponse(BaseModel):
    id: str
    status: str
    court: Optional[str] = None
    side1: str
    side2: str
    game_no: int
    s1: int
    s2: int
    games: List[dict]
    seq: int
