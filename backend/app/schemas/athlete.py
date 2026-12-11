from datetime import datetime
from typing import Optional, List, Literal
from pydantic import BaseModel, ConfigDict, Field, EmailStr, field_validator

from app.core.phone import normalize_indian_phone
from app.db.models import MatchStage, TournamentCategory, TournamentFormat, TournamentStatus

Gender = Literal["MALE", "FEMALE", "PREFER_NOT_TO_SAY"]
DominantHand = Literal["LEFT", "RIGHT"]
PreferredFormat = Literal["SINGLES", "DOUBLES", "MIXED_DOUBLES"]


class AthleteBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100, examples=["Viktor Axelsen"])
    email: Optional[EmailStr] = Field(None, examples=["viktor@badminton.org"])
    phone: Optional[str] = Field(None, examples=["9876543210"])
    club_or_city: Optional[str] = Field(None, max_length=100, examples=["Odense"])

    @field_validator("phone")
    @classmethod
    def _normalize_phone(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        return normalize_indian_phone(v)


class AthleteCreate(AthleteBase):
    pass


class AthleteUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    club_or_city: Optional[str] = None

    @field_validator("phone")
    @classmethod
    def _normalize_phone(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        return normalize_indian_phone(v)


class AthleteResponse(AthleteBase):
    id: str
    gender: Optional[Gender] = None
    dominant_hand: Optional[DominantHand] = None
    preferred_formats: List[PreferredFormat] = []
    bio: Optional[str] = None
    ranking_points: float
    tournaments_played: int
    matches_played: int
    matches_won: int
    matches_lost: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AthleteProfileUpdate(BaseModel):
    """Self-service profile fields a signed-in player can edit on their own `Athlete` row
    via `PATCH /athletes/me`. Deliberately excludes name/email/phone/club_or_city -- those
    already go through the pre-existing (if unauthenticated) `PATCH /athletes/{athlete_id}`."""
    gender: Optional[Gender] = None
    dominant_hand: Optional[DominantHand] = None
    preferred_formats: Optional[List[PreferredFormat]] = None
    bio: Optional[str] = Field(None, max_length=300)


class AthleteSearchResult(BaseModel):
    """
    A deliberately small slice of AthleteResponse for the organiser roster's "find an existing
    player" search — just enough to disambiguate between same-named people in a dropdown, not
    the full profile.
    """
    id: str
    name: str
    phone: Optional[str] = None
    email: Optional[str] = None
    club_or_city: Optional[str] = None
    tournaments_played: int
    matches_won: int

    model_config = ConfigDict(from_attributes=True)


class AthleteLeaderboardEntry(BaseModel):
    rank: int
    id: str
    name: str
    club_or_city: Optional[str] = None
    ranking_points: float
    tournaments_played: int
    matches_won: int
    matches_lost: int
    win_rate_percentage: float

    model_config = ConfigDict(from_attributes=True)


class AthleteTournamentHistory(BaseModel):
    tournament_id: str
    tournament_name: str
    tournament_date: datetime
    category: Optional[TournamentCategory] = None
    format: TournamentFormat
    tournament_status: TournamentStatus
    seed: Optional[int] = None
    final_placement: Optional[int] = None
    points_earned: float
    matches_played: int = 0
    matches_won: int = 0
    win_rate_percentage: float = 0.0

    model_config = ConfigDict(from_attributes=True)


class AthleteFormResult(BaseModel):
    """One played match, from the athlete's point of view -- `games` is [[mine, theirs], ...]."""
    match_id: str
    won: bool
    opponent_name: str
    opponent_athlete_id: Optional[str] = None
    tournament_id: str
    tournament_name: str
    stage: MatchStage
    games: List[List[int]] = []


class AthleteRival(BaseModel):
    opponent_name: str
    opponent_athlete_id: Optional[str] = None
    played: int
    won: int
    lost: int


class AthleteInsights(BaseModel):
    """Match-level stats derived on read (see app/services/athlete_insights.py). Byes,
    walkovers and no-results are excluded from every figure here."""
    titles: int = 0
    runner_ups: int = 0
    podiums: int = 0
    best_finish: Optional[int] = None
    current_streak_kind: Optional[Literal["W", "L"]] = None
    current_streak_length: int = 0
    longest_win_streak: int = 0
    recent_form: List[AthleteFormResult] = []  # newest first
    games_won: int = 0
    games_lost: int = 0
    game_win_rate_percentage: float = 0.0
    points_won: int = 0
    points_lost: int = 0
    avg_point_margin_per_game: float = 0.0
    straight_game_wins: int = 0
    comeback_wins: int = 0  # lost the first game, won the match
    deciding_games_played: int = 0
    deciding_games_won: int = 0
    close_games_played: int = 0  # games decided by 2 points or fewer
    close_games_won: int = 0
    knockout_matches_played: int = 0
    knockout_matches_won: int = 0
    opponents_faced: int = 0
    biggest_win: Optional[AthleteFormResult] = None
    rivals: List[AthleteRival] = []


class AthleteCategoryStats(BaseModel):
    category: Optional[TournamentCategory] = None  # None = tournaments with no category set
    tournaments_played: int
    matches_played: int
    matches_won: int
    matches_lost: int
    win_rate_percentage: float
    insights: AthleteInsights = AthleteInsights()


class AthleteDetailResponse(AthleteResponse):
    win_rate_percentage: float
    history: List[AthleteTournamentHistory] = []
    stats_by_category: List[AthleteCategoryStats] = []
    insights: AthleteInsights = AthleteInsights()