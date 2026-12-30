import enum
import uuid
from datetime import date, datetime, time
from typing import Optional
from zoneinfo import ZoneInfo
from sqlalchemy import (
    Column,
    String,
    Integer,
    BigInteger,
    SmallInteger,
    Float,
    Boolean,
    DateTime,
    ForeignKey,
    Enum,
    JSON,
    Index,
    UniqueConstraint,
    CheckConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import declarative_base, relationship
from sqlalchemy.types import TypeDecorator

Base = declarative_base()

# Every tournament today is run in India; the frontend has no per-tournament timezone
# setting (or time-of-day picker) yet, so this is the fixed zone `starts_at` is anchored to.
_TOURNAMENT_TZ = ZoneInfo("Asia/Kolkata")


class StringList(TypeDecorator):
    """A list of strings -- a real `text[]` column on Postgres, JSON on SQLite (no native
    array type there), so local/test SQLite stays usable without a separate code path."""
    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(ARRAY(String))
        return dialect.type_descriptor(JSON())


# =====================================================================
# ENUMS
# =====================================================================
class TournamentFormat(enum.Enum):
    GROUP_KNOCKOUT = "GROUP_KNOCKOUT"
    SWISS_KNOCKOUT = "SWISS_KNOCKOUT"
    KNOCKOUT = "KNOCKOUT"
    TEAM_FRIENDLY = "TEAM_FRIENDLY"
    ROUND_ROBIN = "ROUND_ROBIN"


class TournamentType(str, enum.Enum):
    INDIVIDUAL = "INDIVIDUAL"
    TEAM = "TEAM"


class TournamentCategory(enum.Enum):
    CORPORATE = "CORPORATE"
    COLLEGE = "COLLEGE"
    JUNIOR = "JUNIOR"
    FRIENDLY = "FRIENDLY"


class TournamentStatus(enum.Enum):
    DRAFT = "DRAFT"              # Registering players, configuring courts
    SCHEDULING = "SCHEDULING"    # CP-SAT solver running
    IN_PROGRESS = "IN_PROGRESS"  # Matches active
    COMPLETED = "COMPLETED"      # Champion crowned, points awarded


class MatchStage(enum.Enum):
    GROUP = "GROUP"
    SWISS = "SWISS"
    KNOCKOUT = "KNOCKOUT"
    CROSSOVER = "CROSSOVER"
    ROUND_ROBIN = "ROUND_ROBIN"


class MatchStatus(enum.Enum):
    SCHEDULED = "SCHEDULED"      # Has a court/time slot, not yet underway
    IN_PROGRESS = "IN_PROGRESS"  # An operator has started it on court
    COMPLETED = "COMPLETED"      # Score submitted (or resolved as a bye)


class LiveMatchStage(enum.Enum):
    """`LiveMatch`/`Match` (Phase 2.0.3) stage tag -- a separate enum from `MatchStage`
    rather than extending it, so the already-applied CHECK constraint on `matches`/
    `team_ties` (5 values, from Phase 1's enum-conversion migration) never drifts from what
    `Enum(MatchStage, ...)` would generate for `LegacyMatch`/`TeamTie` if this enum grew a
    6th member. The 2.0.1 migration already created `live_matches`/`matches_v2`'s CHECK with
    this exact 6-value list."""
    GROUP = "GROUP"
    SWISS = "SWISS"
    KNOCKOUT = "KNOCKOUT"
    CROSSOVER = "CROSSOVER"
    ROUND_ROBIN = "ROUND_ROBIN"
    # Tag for a row folded in from a team tie's game -- the tie's own bracket/group position
    # lives on TeamTie.stage via tie_id, so this is a constant, not a real stage, for games
    # that have no bracket progression of their own.
    FRIENDLY = "FRIENDLY"


class LiveMatchStatus(enum.Enum):
    """Separate enum from `MatchStatus` for the same reason as `LiveMatchStage` -- adds
    PENDING, which `LegacyMatch`/`LegacyTeamTieGame` never set."""
    PENDING = "PENDING"           # No court/time slot yet and not resolved
    SCHEDULED = "SCHEDULED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"


class MatchResultType(enum.Enum):
    """Why a COMPLETED LiveMatch/Match has no normal score, if it doesn't -- replaces
    LegacyMatch's separate is_bye/is_walkover/is_no_result booleans (Phase 2.0.3)."""
    NORMAL = "NORMAL"
    BYE = "BYE"
    WALKOVER = "WALKOVER"
    NO_RESULT = "NO_RESULT"


class MatchType(enum.Enum):
    SINGLES = "SINGLES"
    DOUBLES = "DOUBLES"
    # Team ties only -- an individual-tournament LiveMatch row is never MIXED_DOUBLES.
    MIXED_DOUBLES = "MIXED_DOUBLES"


class RegistrationStatus(str, enum.Enum):
    NOT_OPEN = "NOT_OPEN"  # Organiser hasn't opened registration yet
    OPEN = "OPEN"          # Players can self-register right now
    CLOSED = "CLOSED"      # Organiser closed it manually, or the roster cap was reached


class UserRole(enum.Enum):
    ORGANISER = "ORGANISER"
    OPERATOR = "OPERATOR"
    PLAYER = "PLAYER"


class TournamentStaffRole(enum.Enum):
    CO_ORGANISER = "CO_ORGANISER"
    OPERATOR = "OPERATOR"


# =====================================================================
# AUTH: USERS & OPERATOR ASSIGNMENTS
# =====================================================================
class Account(Base):
    """
    Login identity for organisers, court operators, and players (was `User`/`users`).
    Organisers authenticate with just their own PIN. Operators are invited
    per-tournament and authenticate with a tournament-scoped invite PIN
    (see TournamentStaff).
    """
    __tablename__ = "accounts"
    __table_args__ = (
        # Unique per ROLE rather than globally -- lets the same person hold an ORGANISER
        # account and a separate PLAYER account on the same email/phone (e.g. an organiser who
        # also wants to play), while still preventing two accounts of the *same* role from
        # colliding on contact info.
        Index("ix_accounts_email_role", "email", "role", unique=True),
        Index("ix_accounts_phone_role", "phone", "role", unique=True),
    )

    id = Column(String, primary_key=True, default=lambda: f"USR_{uuid.uuid4().hex[:8]}")
    name = Column(String, nullable=False)
    # PLAYER accounts only — collected separately at signup; `name` is kept in sync as
    # "{first_name} {last_name}" so ORGANISER/OPERATOR code that only ever reads `name` still works.
    first_name = Column(String, nullable=True)
    last_name = Column(String, nullable=True)
    email = Column(String, index=True, nullable=True)
    phone = Column(String, index=True, nullable=True)
    role = Column(Enum(UserRole, native_enum=False, create_constraint=True), nullable=False)

    # Only set for ORGANISER accounts; operators log in via TournamentStaff.pin_hash instead.
    # PLAYER accounts authenticate via Google sign-in and never set this.
    pin_hash = Column(String, nullable=True)

    # Gate on self-service ORGANISER signup: new signups default to False and can't log in
    # until a superadmin approves them. Defaults True at the column level so it never locks
    # out operators (invited directly, never self-signed-up) or organiser rows that existed
    # before this flag was introduced. PLAYER accounts are always auto-approved.
    is_approved = Column(Boolean, default=True, nullable=False)
    # Grants access to the pending-organiser approval queue. Not exposed via any signup path —
    # only ever set directly in the database.
    is_superadmin = Column(Boolean, default=False, nullable=False)

    # PLAYER accounts only. Links to the global player registry (the `Player` model, `players`
    # table -- was `Athlete`/`athletes`) — set at login, either by claiming a pre-existing
    # Player row (an organiser already added them via manual add/CSV before they ever signed
    # in) or by creating a fresh one. NULL for ORGANISER/OPERATOR rows. Column name kept as
    # `athlete_id` for now -- renaming it to `player_id` is a separate, later cleanup.
    athlete_id = Column(String, ForeignKey("players.id", ondelete="SET NULL"), nullable=True, index=True)

    created_at = Column(DateTime, default=datetime.utcnow)

    organised_tournaments = relationship("Tournament", back_populates="organiser")


class TournamentStaff(Base):
    """
    Grants an Account access to one tournament, as either role:
    - OPERATOR: tournament-scoped PIN (`pin_hash`), can log in and score matches.
    - CO_ORGANISER: full standing as the tournament's owner -- fixtures/roster/schedule/operator
      management, no PIN (co-organisers already have their own login).
    Was two separate tables (`OperatorAssignment`/`operator_assignments` and
    `TournamentCoOrganiser`/`tournament_co_organisers`) with the same (tournament, account)
    shape; merged since an account only ever needs one role per tournament -- the composite
    primary key enforces that directly rather than needing an application-level check.
    """
    __tablename__ = "tournament_staff"

    tournament_id = Column(String, ForeignKey("tournaments.id", ondelete="CASCADE"), primary_key=True)
    account_id = Column(String, ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    role = Column(Enum(TournamentStaffRole, native_enum=False, create_constraint=True), nullable=False)
    pin_hash = Column(String, nullable=True)  # OPERATOR only
    is_revoked = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    tournament = relationship("Tournament", back_populates="staff")
    account = relationship("Account")


# =====================================================================
# GLOBAL PLAYER MODEL (PERSISTENT ACROSS ALL TOURNAMENTS) -- was `Athlete`/`athletes`
# =====================================================================
class Player(Base):
    """
    Global player registry (was `Athlete`). Stores lifetime statistics, contact info
    for Google Forms / registration deduplication, and overall ranking points.
    """
    __tablename__ = "players"

    id = Column(String, primary_key=True, default=lambda: f"ATH_{uuid.uuid4().hex[:8]}")
    name = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=True)
    phone = Column(String, unique=True, index=True, nullable=True)
    club_or_city = Column(String, nullable=True)
    gender = Column(String, nullable=True)
    dominant_hand = Column(String, nullable=True)
    preferred_formats = Column(StringList, nullable=False, default=list)
    bio = Column(String, nullable=True)

    # Global Career Statistics
    ranking_points = Column(Float, default=0.0, index=True)
    tournaments_played = Column(Integer, default=0)
    matches_played = Column(Integer, default=0)
    matches_won = Column(Integer, default=0)
    matches_lost = Column(Integer, default=0)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    tournament_entries = relationship("Entry", back_populates="athlete")


# =====================================================================
# TOURNAMENT & COURT MODELS
# =====================================================================
class Tournament(Base):
    __tablename__ = "tournaments"

    id = Column(String, primary_key=True, default=lambda: f"TOURN_{uuid.uuid4().hex[:8]}")
    name = Column(String, nullable=False)
    # TEAM_FRIENDLY remains the legacy two-side individual event.
    tournament_type = Column(Enum(TournamentType, native_enum=False, create_constraint=True), default=TournamentType.INDIVIDUAL, nullable=False)
    format = Column(Enum(TournamentFormat, native_enum=False, create_constraint=True), nullable=False)
    event_formats = Column(JSON, nullable=True)
    team_config = Column(JSON, nullable=True)
    status = Column(Enum(TournamentStatus, native_enum=False, create_constraint=True), default=TournamentStatus.DRAFT)
    category = Column(Enum(TournamentCategory, native_enum=False, create_constraint=True), nullable=True)

    venue = Column(String, nullable=True)
    venue_link = Column(String, nullable=True)
    starts_at = Column(DateTime(timezone=True), nullable=True)

    @property
    def tournament_date(self) -> Optional[date]:
        """Date-only view of `starts_at`, anchored to Asia/Kolkata. The frontend has no
        time-of-day picker yet -- it only ever sends/reads a bare calendar date -- so this
        keeps that contract unchanged while the column itself matches architecture.md's
        `starts_at timestamptz` target."""
        if self.starts_at is None:
            return None
        return self.starts_at.astimezone(_TOURNAMENT_TZ).date()

    @tournament_date.setter
    def tournament_date(self, value: Optional[date]) -> None:
        self.starts_at = datetime.combine(value, time.min, tzinfo=_TOURNAMENT_TZ) if value else None

    match_duration_minutes = Column(Integer, default=15)
    rest_time_minutes = Column(Integer, default=10)

    # Public self-registration gate, independent of `status` -- an organiser can keep a
    # DRAFT/SCHEDULING tournament out of public view while still setting it up, then flip
    # this to OPEN when ready, and it auto-flips to CLOSED the moment the roster cap is hit
    # (see `_auto_close_registration_if_full` in routes_players.py). Plain string column
    # (not a native Postgres enum) so adding future statuses never needs an `ALTER TYPE`.
    # Defaults to OPEN so every existing tournament (created before this flag existed, when
    # registration was implicitly always open at DRAFT/SCHEDULING) keeps behaving as before.
    registration_status = Column(String, default=RegistrationStatus.OPEN.value, nullable=False)
    # Optional roster cap shown as a public "X / Y players registered" progress bar.
    # NULL means uncapped.
    max_players = Column(Integer, nullable=True)

    # Shuttle economics: a shuttle wears out after a fixed number of matches,
    # so cost scales with how many matches actually get played, not with time.
    shuttle_cost = Column(Float, default=220.0)
    shuttle_matches_per_unit = Column(Integer, default=3)

    # Snapshot of the most recent CP-SAT run: makespan, per-court booking windows,
    # and the cost-vs-flat-booking comparison. Rebuilt each time the schedule is (re)generated.
    schedule_summary = Column(JSON, nullable=True)

    # Per-tournament game rules for Phase 2.1's live-scoring engine (architecture.md §6.2's
    # `games/{n}/complete` validates against this). Deliberately NOT derived from `category`
    # -- every field is independently organiser-overridable per tournament, this is just what
    # pre-fills. Default is standard badminton: race to 21, win by 2, capped at 30, decided
    # over 3 games.
    scoring = Column(JSON, nullable=False, default=lambda: {
        "points_to_win": 21, "win_by": 2, "cap": 30, "best_of": 3,
    })

    # Owning organiser. Nullable to tolerate rows created before auth existed;
    # ownership checks treat NULL as unowned/legacy rather than forbidden.
    organiser_id = Column(String, ForeignKey("accounts.id"), nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    organiser = relationship("Account", back_populates="organised_tournaments")
    players = relationship("Entry", back_populates="tournament", cascade="all, delete-orphan")
    teams = relationship("TournamentTeam", back_populates="tournament", cascade="all, delete-orphan")
    team_ties = relationship("TeamTie", back_populates="tournament", cascade="all, delete-orphan")
    courts = relationship("Court", back_populates="tournament", cascade="all, delete-orphan")
    # Points at the legacy `matches` table -- every route/service still reads/writes this
    # exclusively until Phase 2.0.3's later sub-steps cut each caller over to `LiveMatch`/
    # `Match` (queried directly by tournament_id, not through a relationship -- see those
    # classes below). Repoint or remove once nothing uses it (Phase 2.0.3.6).
    matches = relationship("LegacyMatch", back_populates="tournament", cascade="all, delete-orphan")
    staff = relationship("TournamentStaff", back_populates="tournament", cascade="all, delete-orphan")


class Court(Base):
    __tablename__ = "courts"

    id = Column(String, primary_key=True, default=lambda: f"CRT_{uuid.uuid4().hex[:8]}")
    tournament_id = Column(String, ForeignKey("tournaments.id"), nullable=False)
    name = Column(String, nullable=False)
    hourly_rate = Column(Float, default=0.0)

    # Minutes after the tournament's chosen kickoff time that this specific court actually opens
    # up — e.g. 3 courts are free from 1:00pm but a 4th isn't booked until 1:30pm, so that one
    # gets 30. Fed into the CP-SAT solver at schedule-generation time as a hard floor on when a
    # match may start on this court; 0 (the default) means "available from the tournament start,
    # same as every other court," which is every court's behavior before this field existed.
    available_from_minutes = Column(Integer, default=0, nullable=False)

    # Relationships
    tournament = relationship("Tournament", back_populates="courts")
    matches = relationship("LegacyMatch", back_populates="court")


class TournamentTeam(Base):
    __tablename__ = "tournament_teams"

    id = Column(String, primary_key=True, default=lambda: f"TEAM_{uuid.uuid4().hex[:8]}")
    tournament_id = Column(String, ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String, nullable=False)
    seed = Column(Integer, nullable=True)
    captain_player_id = Column(String, nullable=True)

    tournament = relationship("Tournament", back_populates="teams")
    players = relationship("Entry", back_populates="tournament_team")

    @property
    def player_ids(self):
        return [player.id for player in self.players]


class TeamTie(Base):
    """A format-level fixture between two tournament teams."""
    __tablename__ = "team_ties"

    id = Column(String, primary_key=True, default=lambda: f"TIE_{uuid.uuid4().hex[:8]}")
    tournament_id = Column(String, ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=False, index=True)
    stage = Column(Enum(MatchStage, native_enum=False, create_constraint=True), nullable=False)
    round_num = Column(Integer, nullable=False)
    group_id = Column(String, nullable=True)
    # Strings intentionally allow unresolved knockout placeholders (TBD_*).
    team1_id = Column(String, nullable=True, index=True)
    team2_id = Column(String, nullable=True, index=True)
    winner_team_id = Column(String, ForeignKey("tournament_teams.id", ondelete="SET NULL"), nullable=True)
    is_draw = Column(Boolean, default=False, nullable=False)
    is_completed = Column(Boolean, default=False, nullable=False)
    lineups_locked = Column(Boolean, default=False, nullable=False)

    tournament = relationship("Tournament", back_populates="team_ties")
    games = relationship("LegacyTeamTieGame", back_populates="tie", cascade="all, delete-orphan", order_by="LegacyTeamTieGame.order_num")


class LegacyTeamTieGame(Base):
    """One scheduled singles/doubles game inside a team tie. Renamed from `TeamTieGame`
    (table unchanged: `team_tie_games`) as part of the Phase 2.0.3 cutover -- the new
    `LiveMatch`/`Match` models (below) fold this table's role in via `tie_id`, but every
    route/service still reads and writes this table exclusively until later 2.0.3 sub-steps
    migrate each caller off it one at a time. Delete this class once nothing references it
    (Phase 2.0.3.6) -- do not add new functionality here."""
    __tablename__ = "team_tie_games"

    id = Column(String, primary_key=True, default=lambda: f"TG_{uuid.uuid4().hex[:8]}")
    tie_id = Column(String, ForeignKey("team_ties.id", ondelete="CASCADE"), nullable=False, index=True)
    order_num = Column(Integer, nullable=False)
    match_type = Column(String, nullable=False)  # SINGLES or DOUBLES
    team1_player_ids = Column(JSON, nullable=True)
    team2_player_ids = Column(JSON, nullable=True)
    winner_team_id = Column(String, ForeignKey("tournament_teams.id", ondelete="SET NULL"), nullable=True)
    scores = Column(JSON, nullable=True)
    court_id = Column(String, ForeignKey("courts.id", ondelete="SET NULL"), nullable=True)
    scheduled_start_time = Column(DateTime, nullable=True)
    scheduled_end_time = Column(DateTime, nullable=True)
    actual_start_time = Column(DateTime, nullable=True)
    actual_end_time = Column(DateTime, nullable=True)
    status = Column(Enum(MatchStatus, native_enum=False, create_constraint=True), default=MatchStatus.SCHEDULED, nullable=False)
    is_completed = Column(Boolean, default=False, nullable=False)
    is_skipped = Column(Boolean, default=False, nullable=False)
    operator_id = Column(String, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)

    tie = relationship("TeamTie", back_populates="games")
    court = relationship("Court")
    operator = relationship("Account")


# =====================================================================
# TOURNAMENT ENTRY (ROSTER / SLOT MODEL) -- was `Player`/`players`
# =====================================================================
class Entry(Base):
    """
    Tournament-specific roster slot (was `Player`). Column/attribute names below (`athlete_id`,
    `.athlete`) are kept as-is for now even though they point at the renamed `Player` model
    (was `Athlete`) -- renaming those is a separate, later cleanup.
    - If a real player registered, `athlete_id` points to `players.id`.
    - If a TBD placeholder for elimination rounds, `athlete_id` is NULL.
    """
    __tablename__ = "entries"

    id = Column(String, primary_key=True, default=lambda: f"P_{uuid.uuid4().hex[:8]}")
    tournament_id = Column(String, ForeignKey("tournaments.id"), nullable=False)
    athlete_id = Column(String, ForeignKey("players.id", ondelete="SET NULL"), nullable=True)

    name = Column(String, nullable=False)  # Display name or "TBD_Seed_1"
    seed = Column(Integer, nullable=True)
    is_placeholder = Column(Boolean, default=False)

    # TEAM_FRIENDLY format only: which side of the 2-team split this player is on ("A"/"B").
    # How many matches each player plays is a single tournament-wide number set at schedule
    # generation time (ScheduleGenerationRequest.matches_per_player), not stored per player.
    team = Column(String, nullable=True)
    # TEAM_FRIENDLY format only: at most one captain per team, enforced at the API layer.
    is_captain = Column(Boolean, nullable=False, default=False)
    team_id = Column(String, ForeignKey("tournament_teams.id", ondelete="SET NULL"), nullable=True, index=True)

    # Tournament-specific awards
    ranking_points_earned = Column(Float, default=0.0)
    final_placement = Column(Integer, nullable=True)  # 1 = Champion, 2 = Runner-up, etc.

    # Withdrawal (injury / emergency / no-show before their match is played)
    is_withdrawn = Column(Boolean, default=False)
    withdrawn_at = Column(DateTime, nullable=True)
    withdrawal_reason = Column(String, nullable=True)

    # Relationships
    tournament = relationship("Tournament", back_populates="players")
    athlete = relationship("Player", back_populates="tournament_entries")
    tournament_team = relationship("TournamentTeam", back_populates="players")


# =====================================================================
# LEGACY MATCH MODEL -- being replaced by LiveMatch/Match (see below), Phase 2.0.3
# =====================================================================
class LegacyMatch(Base):
    """Renamed from `Match` (table unchanged: `matches`) as part of the Phase 2.0.3 cutover.
    Every route/service still reads and writes this table exclusively until later 2.0.3
    sub-steps migrate each caller onto `LiveMatch`/`Match` below one at a time. Delete this
    class once nothing references it (Phase 2.0.3.6) -- do not add new functionality here."""
    __tablename__ = "matches"

    id = Column(String, primary_key=True, default=lambda: f"M_{uuid.uuid4().hex[:8]}")
    tournament_id = Column(String, ForeignKey("tournaments.id"), nullable=False)

    stage = Column(Enum(MatchStage, native_enum=False, create_constraint=True), nullable=False)
    round_num = Column(Integer, nullable=False)
    group_id = Column(String, nullable=True)

    # References the tournament-specific roster slot (entries.id, was players.id)
    player1_id = Column(String, ForeignKey("entries.id", ondelete="SET NULL"), nullable=True)
    player2_id = Column(String, ForeignKey("entries.id", ondelete="SET NULL"), nullable=True)
    winner_id = Column(String, ForeignKey("entries.id", ondelete="SET NULL"), nullable=True)

    # Scheduling
    court_id = Column(String, ForeignKey("courts.id", ondelete="SET NULL"), nullable=True)
    scheduled_start_time = Column(DateTime, nullable=True)
    scheduled_end_time = Column(DateTime, nullable=True)

    # Match state
    status = Column(Enum(MatchStatus, native_enum=False, create_constraint=True), default=MatchStatus.SCHEDULED, nullable=False)
    actual_start_time = Column(DateTime, nullable=True)  # Set when an operator starts the match on court
    actual_end_time = Column(DateTime, nullable=True)    # Set when the score is submitted
    is_completed = Column(Boolean, default=False)
    is_bye = Column(Boolean, default=False)
    is_walkover = Column(Boolean, default=False)  # Auto-resolved because one participant withdrew
    # Both participants no-showed -- resolved with no winner so it stops blocking tournament
    # completion, but excluded from standings/career stats entirely (not counted as played).
    # Only settable on ROUND_ROBIN/CROSSOVER matches, which have no bracket progression to break.
    is_no_result = Column(Boolean, default=False)
    scores = Column(JSON, nullable=True)  # e.g., [{"p1": 21, "p2": 18}, {"p1": 21, "p2": 15}]

    # Whoever tapped "Start match" on court — lets the organiser see which operator
    # is currently busy (and where) vs. idle. Left set after completion as an audit trail.
    operator_id = Column(String, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)

    # Relationships
    tournament = relationship("Tournament", back_populates="matches")
    court = relationship("Court", back_populates="matches")
    operator = relationship("Account", foreign_keys=[operator_id])

    @property
    def operator_role(self):
        return self.operator.role if self.operator else None

    player1 = relationship("Entry", foreign_keys=[player1_id])
    player2 = relationship("Entry", foreign_keys=[player2_id])
    winner = relationship("Entry", foreign_keys=[winner_id])


class MatchPoint(Base):
    """Append-only point log for live scoring (Phase 2.1), batched every ~5s/on game end --
    see architecture.md S:3.10. `match_id` deliberately has no FK: a point row must survive
    its match moving from `live_matches` to the archive table at tournament close."""
    __tablename__ = "match_points"
    __table_args__ = (UniqueConstraint("match_id", "seq", name="uq_match_points_match_seq"),)

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    match_id = Column(String, nullable=False)
    seq = Column(Integer, nullable=False)
    game_no = Column(SmallInteger, nullable=False)
    s1 = Column(SmallInteger, nullable=False)
    s2 = Column(SmallInteger, nullable=False)
    recorded_at = Column(DateTime(timezone=True), nullable=False)
    operator_id = Column(String, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)

    operator = relationship("Account")


# =====================================================================
# LIVE MATCH / MATCH (ARCHIVE) -- Phase 2.0.3, architecture.md S:3.8/3.11
# =====================================================================
# Shared by both classes below: everything a match needs while a tournament is running.
# `Match` (the archive) adds only denormalized names/court/archived_at on top. Written out in
# full on both classes rather than factored into a mixin -- four FKs to the same `entries`
# table need per-class `foreign_keys=` disambiguation on their relationships, which gets
# fragile through declarative mixins; plain duplication is simpler to get right here, same
# spirit as the migration's own `_LIVE_MATCH_COLUMNS` list (alembic/versions/b50bc6b38f38_...).
#
# Property shims (`is_completed`/`is_bye`/`is_walkover`/`is_no_result`/`scores`/`player1_id`/
# `player2_id`/`winner_id`) keep today's API response shapes (MatchResponse, routes_matches.py)
# working unchanged while callers migrate onto the real columns one sub-step at a time -- see
# PLAN.md's Phase 2.0.3 breakdown. They're read-only; new code writes `status`/`result_type`/
# `side*_entry1_id`/`winner_side`/`games` directly instead of through them.
class LiveMatch(Base):
    """A match (individual format) or one game of a team tie, for a tournament that hasn't
    closed yet. Replaces LegacyMatch's role for new tournaments and LegacyTeamTieGame's role
    for team ties (folded in via `tie_id`) -- see architecture.md S:3.8."""
    __tablename__ = "live_matches"
    __table_args__ = (
        Index("ix_live_matches_tournament", "tournament_id", "status"),
        Index("ix_live_matches_court", "court_id", "scheduled_start"),
    )

    id = Column(String, primary_key=True, default=lambda: f"M_{uuid.uuid4().hex[:8]}")
    tournament_id = Column(String, ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=False)
    tie_id = Column(String, ForeignKey("team_ties.id", ondelete="CASCADE"), nullable=True)
    order_in_tie = Column(Integer, nullable=True)
    match_type = Column(Enum(MatchType, native_enum=False, create_constraint=True), default=MatchType.SINGLES, nullable=False)

    stage = Column(Enum(LiveMatchStage, native_enum=False, create_constraint=True), nullable=False)
    round_num = Column(Integer, nullable=False)
    group_id = Column(String, nullable=True)
    bracket_pos = Column(Integer, nullable=True)

    side1_entry1_id = Column(String, ForeignKey("entries.id", ondelete="SET NULL"), nullable=True)
    side1_entry2_id = Column(String, ForeignKey("entries.id", ondelete="SET NULL"), nullable=True)
    side2_entry1_id = Column(String, ForeignKey("entries.id", ondelete="SET NULL"), nullable=True)
    side2_entry2_id = Column(String, ForeignKey("entries.id", ondelete="SET NULL"), nullable=True)
    # Descriptive placeholder for an unresolved slot (e.g. "TBD_R1_M1_Win", "TBD_Seed_3") --
    # reuses today's exact TBD-string convention, just moved off a fake placeholder Entry row
    # and onto a plain text column with no FK. NULL once side*_entry1_id is resolved.
    side1_source = Column(String, nullable=True)
    side2_source = Column(String, nullable=True)

    status = Column(Enum(LiveMatchStatus, native_enum=False, create_constraint=True), default=LiveMatchStatus.PENDING, nullable=False)
    result_type = Column(Enum(MatchResultType, native_enum=False, create_constraint=True), nullable=True)
    winner_side = Column(SmallInteger, nullable=True)  # 1 or 2 -- which side won, not an entry id
    games = Column(JSON, nullable=False, default=list)  # [{"g":1,"s1":21,"s2":18,"winner":1}, ...]
    last_seq = Column(Integer, nullable=False, default=0)  # highest durable point-log seq (Phase 2.1)

    court_id = Column(String, ForeignKey("courts.id", ondelete="SET NULL"), nullable=True)
    scheduled_start = Column(DateTime(timezone=True), nullable=True)
    scheduled_end = Column(DateTime(timezone=True), nullable=True)
    actual_start = Column(DateTime(timezone=True), nullable=True)
    actual_end = Column(DateTime(timezone=True), nullable=True)
    operator_id = Column(String, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)

    tournament = relationship("Tournament")
    tie = relationship("TeamTie")
    court = relationship("Court")
    operator = relationship("Account")
    side1_entry1 = relationship("Entry", foreign_keys=[side1_entry1_id])
    side1_entry2 = relationship("Entry", foreign_keys=[side1_entry2_id])
    side2_entry1 = relationship("Entry", foreign_keys=[side2_entry1_id])
    side2_entry2 = relationship("Entry", foreign_keys=[side2_entry2_id])

    @property
    def is_completed(self) -> bool:
        return self.status == LiveMatchStatus.COMPLETED

    @property
    def is_bye(self) -> bool:
        return self.result_type == MatchResultType.BYE

    @property
    def is_walkover(self) -> bool:
        return self.result_type == MatchResultType.WALKOVER

    @property
    def is_no_result(self) -> bool:
        return self.result_type == MatchResultType.NO_RESULT

    @property
    def scores(self):
        if not self.games:
            return None
        return [{"p1": g["s1"], "p2": g["s2"]} for g in self.games]

    @property
    def player1_id(self):
        return self.side1_entry1_id or self.side1_source

    @property
    def player2_id(self):
        return self.side2_entry1_id or self.side2_source

    @property
    def winner_id(self):
        if self.winner_side == 1:
            return self.side1_entry1_id
        if self.winner_side == 2:
            return self.side2_entry1_id
        return None

    # Old column-name aliases (MatchResponse/TeamTieGameResponse still use the "_time" suffix,
    # and TeamTieGame's order_num -- routes_team_ties.py reads both names pervasively)
    @property
    def scheduled_start_time(self):
        return self.scheduled_start

    @property
    def scheduled_end_time(self):
        return self.scheduled_end

    @property
    def actual_start_time(self):
        return self.actual_start

    @property
    def order_num(self):
        return self.order_in_tie

    @property
    def is_skipped(self):
        # TeamTieGame's name for the same NO_RESULT signal is_no_result already shims for
        # individual matches -- a team game skipped because the tie was already clinched is
        # the identical underlying state, just asked about through the team-game vocabulary.
        return self.is_no_result

    @property
    def actual_end_time(self):
        return self.actual_end


class Match(Base):
    """Archive of a `LiveMatch` row, copied over when its tournament closes (Phase 3's close
    pipeline) -- same shape plus denormalized names so the archive reads standalone, no joins
    needed. Table name is `matches_v2` only until Phase 2.0.4 drops the legacy `matches` table
    and renames this one; the class is named `Match` from the start so nothing downstream needs
    a second rename later. See architecture.md S:3.11."""
    __tablename__ = "matches_v2"
    __table_args__ = (Index("ix_matches_v2_tournament", "tournament_id"),)

    id = Column(String, primary_key=True, default=lambda: f"M_{uuid.uuid4().hex[:8]}")
    tournament_id = Column(String, ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=False)
    tie_id = Column(String, ForeignKey("team_ties.id", ondelete="CASCADE"), nullable=True)
    order_in_tie = Column(Integer, nullable=True)
    match_type = Column(Enum(MatchType, native_enum=False, create_constraint=True), default=MatchType.SINGLES, nullable=False)

    stage = Column(Enum(LiveMatchStage, native_enum=False, create_constraint=True), nullable=False)
    round_num = Column(Integer, nullable=False)
    group_id = Column(String, nullable=True)
    bracket_pos = Column(Integer, nullable=True)

    side1_entry1_id = Column(String, ForeignKey("entries.id", ondelete="SET NULL"), nullable=True)
    side1_entry2_id = Column(String, ForeignKey("entries.id", ondelete="SET NULL"), nullable=True)
    side2_entry1_id = Column(String, ForeignKey("entries.id", ondelete="SET NULL"), nullable=True)
    side2_entry2_id = Column(String, ForeignKey("entries.id", ondelete="SET NULL"), nullable=True)
    side1_source = Column(String, nullable=True)
    side2_source = Column(String, nullable=True)

    status = Column(Enum(LiveMatchStatus, native_enum=False, create_constraint=True), default=LiveMatchStatus.PENDING, nullable=False)
    result_type = Column(Enum(MatchResultType, native_enum=False, create_constraint=True), nullable=True)
    winner_side = Column(SmallInteger, nullable=True)
    games = Column(JSON, nullable=False, default=list)
    last_seq = Column(Integer, nullable=False, default=0)

    court_id = Column(String, ForeignKey("courts.id", ondelete="SET NULL"), nullable=True)
    scheduled_start = Column(DateTime(timezone=True), nullable=True)
    scheduled_end = Column(DateTime(timezone=True), nullable=True)
    actual_start = Column(DateTime(timezone=True), nullable=True)
    actual_end = Column(DateTime(timezone=True), nullable=True)
    operator_id = Column(String, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)

    # Archive-only: readable standalone, without joining back to entries/courts that may
    # themselves get cleaned up long after the tournament closes.
    side1_names = Column(String, nullable=False, default="")
    side2_names = Column(String, nullable=False, default="")
    court_name = Column(String, nullable=True)
    archived_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)

    tournament = relationship("Tournament")
    tie = relationship("TeamTie")
    court = relationship("Court")
    operator = relationship("Account")
    side1_entry1 = relationship("Entry", foreign_keys=[side1_entry1_id])
    side1_entry2 = relationship("Entry", foreign_keys=[side1_entry2_id])
    side2_entry1 = relationship("Entry", foreign_keys=[side2_entry1_id])
    side2_entry2 = relationship("Entry", foreign_keys=[side2_entry2_id])

    @property
    def is_completed(self) -> bool:
        return self.status == LiveMatchStatus.COMPLETED

    @property
    def is_bye(self) -> bool:
        return self.result_type == MatchResultType.BYE

    @property
    def is_walkover(self) -> bool:
        return self.result_type == MatchResultType.WALKOVER

    @property
    def is_no_result(self) -> bool:
        return self.result_type == MatchResultType.NO_RESULT

    @property
    def scores(self):
        if not self.games:
            return None
        return [{"p1": g["s1"], "p2": g["s2"]} for g in self.games]

    @property
    def player1_id(self):
        return self.side1_entry1_id or self.side1_source

    @property
    def player2_id(self):
        return self.side2_entry1_id or self.side2_source

    @property
    def winner_id(self):
        if self.winner_side == 1:
            return self.side1_entry1_id
        if self.winner_side == 2:
            return self.side2_entry1_id
        return None

    @property
    def scheduled_start_time(self):
        return self.scheduled_start

    @property
    def scheduled_end_time(self):
        return self.scheduled_end

    @property
    def actual_start_time(self):
        return self.actual_start

    @property
    def actual_end_time(self):
        return self.actual_end

    @property
    def order_num(self):
        return self.order_in_tie

    @property
    def is_skipped(self):
        return self.is_no_result


# =====================================================================
# LAYER B -- READ MODELS (Phase 3.0, architecture.md S:4)
# =====================================================================
# Denormalized, rebuildable-only read tables: written exclusively by
# rebuild_tournament_read_models()/refresh_player_profile() (Phase 3.1, not yet built) --
# never edited directly from any other code path, safe to delete and rebuild at any time. No
# ORM relationships on these classes on purpose: the entire point of this layer is "no joins
# on the read path" (every value a screen needs is already inline on the row), so nothing
# here should tempt a caller into joining back to the normalized core.
#
# Rating/ranking fields are deliberately excluded from this pass (architecture.md's `rating`,
# `global_rank`, `ranking_points_earned`, and every table's `rating_before`/`rating_after`) --
# backlogged pending the Elo-vs-Glicko-2 decision (architecture.md S:11 item 1) rather than
# shipped as a column that's always the same placeholder value. Adding them later is an
# isolated follow-up migration, not a rework of what's here.
#
# `player_profile`'s copied identity fields mirror what `Player` (players.id) actually has
# today -- a single `name` field, no first/last split, no `avatar_url` column -- rather than
# architecture.md's fuller aspirational list; nothing here invents a field with no source data.
_MATCH_HISTORY_RESULT_CHECK = "result in ('W','L','NR')"
_MATCH_HISTORY_RESULT_TYPE_CHECK = "result_type in ('NORMAL','WALKOVER','NO_RESULT')"
_MATCH_HISTORY_MATCH_TYPE_CHECK = "match_type in ('SINGLES','DOUBLES','MIXED_DOUBLES')"


class PlayerProfile(Base):
    """One row per player (SCD Type 4 "current" table) -- architecture.md S:4.1."""
    __tablename__ = "player_profile"
    __table_args__ = (
        Index("ix_player_profile_last_played", "last_played_at"),
    )

    player_id = Column(String, ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)

    # Copied profile fields (SCD Type 1, synced on edit)
    display_name = Column(String, nullable=False)
    club_or_city = Column(String, nullable=True)
    gender = Column(String, nullable=True)
    dominant_hand = Column(String, nullable=True)
    preferred_formats = Column(StringList, nullable=False, default=list)
    bio = Column(String, nullable=True)

    # Derived career aggregates
    tournaments_played = Column(Integer, nullable=False, default=0)
    matches_played = Column(Integer, nullable=False, default=0)
    wins = Column(Integer, nullable=False, default=0)
    losses = Column(Integer, nullable=False, default=0)
    win_pct = Column(Float, nullable=False, default=0.0)
    games_won = Column(Integer, nullable=False, default=0)
    games_lost = Column(Integer, nullable=False, default=0)
    points_won = Column(Integer, nullable=False, default=0)
    points_lost = Column(Integer, nullable=False, default=0)
    titles = Column(Integer, nullable=False, default=0)
    podiums = Column(Integer, nullable=False, default=0)
    best_placement = Column(Integer, nullable=True)
    current_streak = Column(Integer, nullable=False, default=0)
    recent_form = Column(String, nullable=False, default="")
    last_played_at = Column(DateTime(timezone=True), nullable=True)
    last_tournament = Column(JSON, nullable=True)  # {"id","name","date","placement","label"}
    updated_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class PlayerTournamentResult(Base):
    """One row per player per tournament (SCD Type 4 history) -- architecture.md S:4.2."""
    __tablename__ = "player_tournament_results"
    __table_args__ = (
        Index("ix_ptr_player_date", "player_id", "tournament_date"),
    )

    player_id = Column(String, ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)
    tournament_id = Column(String, primary_key=True)

    tournament_name = Column(String, nullable=False)
    tournament_date = Column(DateTime(timezone=True), nullable=False)
    category = Column(String, nullable=True)
    format = Column(String, nullable=True)
    venue = Column(String, nullable=True)

    entry_id = Column(String, nullable=False)
    seed = Column(Integer, nullable=True)
    field_size = Column(Integer, nullable=False, default=0)
    final_placement = Column(Integer, nullable=True)
    placement_label = Column(String, nullable=True)  # 'Champion','Runner-up','Semi-finalist',...

    matches_played = Column(Integer, nullable=False, default=0)
    wins = Column(Integer, nullable=False, default=0)
    losses = Column(Integer, nullable=False, default=0)
    games_won = Column(Integer, nullable=False, default=0)
    games_lost = Column(Integer, nullable=False, default=0)
    points_won = Column(Integer, nullable=False, default=0)
    points_lost = Column(Integer, nullable=False, default=0)


class PlayerMatchHistory(Base):
    """One row per player per match played -- architecture.md S:4.3. NO_RESULT matches are
    inserted (result='NR') and excluded from stats; BYE matches are never inserted at all."""
    __tablename__ = "player_match_history"
    __table_args__ = (
        Index("ix_pmh_player_time", "player_id", "played_at"),
        Index("ix_pmh_h2h", "player_id", "opponent_player_id", "played_at"),
        CheckConstraint(_MATCH_HISTORY_RESULT_CHECK, name="ck_pmh_result"),
        CheckConstraint(_MATCH_HISTORY_RESULT_TYPE_CHECK, name="ck_pmh_result_type"),
        CheckConstraint(_MATCH_HISTORY_MATCH_TYPE_CHECK, name="ck_pmh_match_type"),
    )

    player_id = Column(String, ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)
    match_id = Column(String, primary_key=True)
    tournament_id = Column(String, nullable=False)
    tournament_name = Column(String, nullable=False)

    played_at = Column(DateTime(timezone=True), nullable=False)
    stage = Column(String, nullable=False)
    round_label = Column(String, nullable=True)  # 'Final','Semi-final','Group A · R2'
    court_name = Column(String, nullable=True)
    match_type = Column(String, nullable=False)

    partner_player_id = Column(String, nullable=True)
    partner_name = Column(String, nullable=True)
    opponent_player_id = Column(String, nullable=True)
    opponent_name = Column(String, nullable=False)  # "Ravi S" or "Ravi S / Neha P"
    opponent2_player_id = Column(String, nullable=True)

    result = Column(String, nullable=False)
    result_type = Column(String, nullable=False)
    score_summary = Column(String, nullable=True)  # from THIS player's side: '21-18, 19-21'
    games = Column(JSON, nullable=False, default=list)  # [{"g":1,"me":21,"opp":18}, ...]
    games_won = Column(Integer, nullable=False, default=0)
    games_lost = Column(Integer, nullable=False, default=0)
    points_won = Column(Integer, nullable=False, default=0)
    points_lost = Column(Integer, nullable=False, default=0)


class TournamentSummary(Base):
    """One row per closed tournament -- architecture.md S:4.4."""
    __tablename__ = "tournament_summary"
    __table_args__ = (
        Index("ix_tsum_starts", "starts_at"),
    )

    tournament_id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    starts_at = Column(DateTime(timezone=True), nullable=True)
    venue = Column(String, nullable=True)
    category = Column(String, nullable=True)
    format = Column(String, nullable=True)
    tournament_type = Column(String, nullable=True)
    organiser_name = Column(String, nullable=True)

    field_size = Column(Integer, nullable=False, default=0)
    matches_played = Column(Integer, nullable=False, default=0)
    champion = Column(JSON, nullable=True)  # {"player_id"|"team_id","name"}
    podium = Column(JSON, nullable=True)  # [{"place":1,...},{"place":2,...},{"place":3,...}]
    standings = Column(JSON, nullable=True)  # final tables per group/overall, names inline
    bracket = Column(JSON, nullable=True)  # every match: round, pos, side names, scores, winner
    stats = Column(JSON, nullable=True)  # {"longest_match":...,"biggest_upset":...,...}

    closed_at = Column(DateTime(timezone=True), nullable=False)
    version = Column(Integer, nullable=False, default=1)  # bumped on every rebuild (cache-busting)


class ScheduleRun(Base):
    """One attempt to generate a tournament's schedule -- docs/deployment_aws.md WI-2. Makes
    `generate_tournament_schedule` asynchronous: the route builds a `ScheduleJobInput`, inserts
    a QUEUED row here, dispatches the computation (today: a local background task; later, an
    AWS Lambda per WI-3 -- `lambda_request_id` exists now so that doesn't need its own
    migration), and returns immediately. The computation posts its result back into this same
    row (`app/services/schedule_job/apply.py`), which auto-applies it if the tournament is
    still in a state that allows it.
    """
    __tablename__ = "schedule_runs"
    __table_args__ = (
        CheckConstraint(
            "status in ('QUEUED','RUNNING','DONE','FAILED','APPLIED','SUPERSEDED')",
            name="ck_schedule_runs_status",
        ),
        Index("ix_schedule_runs_tournament", "tournament_id", "created_at"),
    )

    id = Column(String, primary_key=True, default=lambda: f"SR_{uuid.uuid4().hex[:8]}")
    tournament_id = Column(String, ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=False)
    # SET NULL, not CASCADE: deleting the account that requested a run shouldn't delete the
    # run's own history -- same pattern as other `requested_by`-shaped FKs to accounts.id.
    requested_by = Column(String, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)
    status = Column(String, nullable=False, default="QUEUED")
    params = Column(JSON, nullable=False)  # the full ScheduleJobInput, so a retry/replay never needs the DB
    result = Column(JSON, nullable=True)  # the full ScheduleJobResult, once the computation finishes
    error = Column(String, nullable=True)
    lambda_request_id = Column(String, nullable=True)  # unused until WI-3 ships the Lambda backend
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    finished_at = Column(DateTime(timezone=True), nullable=True)
