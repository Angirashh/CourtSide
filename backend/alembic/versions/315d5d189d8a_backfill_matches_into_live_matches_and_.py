"""backfill matches into live_matches and matches_v2

Revision ID: 315d5d189d8a
Revises: b50bc6b38f38
Create Date: 2026-12-07 21:34:38.543614

"""
from datetime import timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '315d5d189d8a'
down_revision: Union[str, Sequence[str], None] = 'b50bc6b38f38'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Phase 2.0.2a (see PLAN.md): one-time COPY of today's `matches` rows into `live_matches`
# (non-COMPLETED tournaments) or `matches_v2` (COMPLETED ones). Deliberately non-destructive --
# the old `matches`/`entries` tables are left completely untouched here, including placeholder
# Entry rows, because the app still reads/writes them exclusively until Phase 2.0.3 cuts the
# service/route layer over to the new tables. Deleting placeholder entries now (as Phase 1's
# original item 7 bullet implied) would SET NULL today's live `matches.player1_id`/`player2_id`
# out from under the still-running app -- caught this while mapping the fields below, so that
# cleanup moved to 2.0.4, once nothing reads the old schema anymore.


def _as_utc(dt):
    # Every existing timestamp in this codebase is naive-but-UTC (`datetime.utcnow()`
    # throughout) -- attach tzinfo rather than convert, since no conversion is needed.
    return dt.replace(tzinfo=timezone.utc) if dt is not None else None


def _scores_to_games(scores):
    # Match.scores: [{"p1":21,"p2":18}, ...] -> live_matches.games: [{"g":1,"s1":..,"s2":..,"winner":..}, ...]
    if not scores:
        return []
    games = []
    for idx, s in enumerate(scores, start=1):
        s1, s2 = s.get("p1", 0), s.get("p2", 0)
        winner = 1 if s1 > s2 else (2 if s2 > s1 else None)
        games.append({"g": idx, "s1": s1, "s2": s2, "winner": winner})
    return games


def _resolve_side(entry_id, placeholder_names):
    """Returns (side_entry_id, side_source). A placeholder Entry's `name` holds the original
    descriptive placeholder string (e.g. "TBD_R1_1A") -- see routes_tournaments.py's
    "Extract and persist all TBD placeholder players" step, which created these rows exactly
    so the FK on Match.player1_id/player2_id could be satisfied. An unresolved slot's
    side*_entry*_id stays NULL; a resolved one's side*_source stays NULL."""
    if entry_id is None:
        return None, None
    placeholder_name = placeholder_names.get(entry_id)
    if placeholder_name is not None:
        return None, placeholder_name
    return entry_id, None


def _status_and_result_type(is_completed, is_bye, is_walkover, is_no_result, status, scheduled_start_time, court_id):
    if is_completed:
        if is_bye:
            return "COMPLETED", "BYE"
        if is_walkover:
            return "COMPLETED", "WALKOVER"
        if is_no_result:
            return "COMPLETED", "NO_RESULT"
        return "COMPLETED", "NORMAL"
    if status == "IN_PROGRESS":
        return "IN_PROGRESS", None
    # Today's MatchStatus defaults every non-completed match to SCHEDULED regardless of
    # whether a court/time was actually assigned (schedule generation always sets it, but an
    # unresolved future-round slot the solver couldn't place wouldn't have one) -- re-derive
    # PENDING vs SCHEDULED from the real signal instead of carrying that default over verbatim.
    if scheduled_start_time is not None or court_id is not None:
        return "SCHEDULED", None
    return "PENDING", None


def _winner_side(winner_id, player1_id, player2_id):
    if winner_id is None:
        return None
    if winner_id == player1_id:
        return 1
    if winner_id == player2_id:
        return 2
    return None


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()

    entries = sa.table(
        "entries", sa.column("id", sa.String), sa.column("name", sa.String), sa.column("is_placeholder", sa.Boolean)
    )
    entry_names = {}
    placeholder_names = {}
    for row in bind.execute(sa.select(entries.c.id, entries.c.name, entries.c.is_placeholder)):
        entry_names[row.id] = row.name
        if row.is_placeholder:
            placeholder_names[row.id] = row.name

    tournaments = sa.table("tournaments", sa.column("id", sa.String), sa.column("status", sa.String))
    tournament_status = {row.id: row.status for row in bind.execute(sa.select(tournaments.c.id, tournaments.c.status))}

    courts = sa.table("courts", sa.column("id", sa.String), sa.column("name", sa.String))
    court_names = {row.id: row.name for row in bind.execute(sa.select(courts.c.id, courts.c.name))}

    matches = sa.table(
        "matches",
        sa.column("id", sa.String),
        sa.column("tournament_id", sa.String),
        sa.column("stage", sa.String),
        sa.column("round_num", sa.Integer),
        sa.column("group_id", sa.String),
        sa.column("player1_id", sa.String),
        sa.column("player2_id", sa.String),
        sa.column("winner_id", sa.String),
        sa.column("court_id", sa.String),
        sa.column("scheduled_start_time", sa.DateTime),
        sa.column("scheduled_end_time", sa.DateTime),
        sa.column("status", sa.String),
        sa.column("actual_start_time", sa.DateTime),
        sa.column("actual_end_time", sa.DateTime),
        sa.column("is_completed", sa.Boolean),
        sa.column("is_bye", sa.Boolean),
        sa.column("is_walkover", sa.Boolean),
        sa.column("is_no_result", sa.Boolean),
        sa.column("scores", sa.JSON),
        sa.column("operator_id", sa.String),
    )

    live_rows = []
    archive_rows = []
    for m in bind.execute(sa.select(matches)):
        side1_entry1_id, side1_source = _resolve_side(m.player1_id, placeholder_names)
        side2_entry1_id, side2_source = _resolve_side(m.player2_id, placeholder_names)
        status, result_type = _status_and_result_type(
            m.is_completed, m.is_bye, m.is_walkover, m.is_no_result, m.status, m.scheduled_start_time, m.court_id
        )

        row = {
            "id": m.id,
            "tournament_id": m.tournament_id,
            "tie_id": None,
            "order_in_tie": None,
            "match_type": "SINGLES",
            "stage": m.stage,
            "round_num": m.round_num,
            "group_id": m.group_id,
            "bracket_pos": None,
            "side1_entry1_id": side1_entry1_id,
            "side1_entry2_id": None,
            "side2_entry1_id": side2_entry1_id,
            "side2_entry2_id": None,
            "side1_source": side1_source,
            "side2_source": side2_source,
            "status": status,
            "result_type": result_type,
            "winner_side": _winner_side(m.winner_id, m.player1_id, m.player2_id),
            "games": _scores_to_games(m.scores),
            "last_seq": 0,
            "court_id": m.court_id,
            "scheduled_start": _as_utc(m.scheduled_start_time),
            "scheduled_end": _as_utc(m.scheduled_end_time),
            "actual_start": _as_utc(m.actual_start_time),
            "actual_end": _as_utc(m.actual_end_time),
            "operator_id": m.operator_id,
        }

        if tournament_status.get(m.tournament_id) == "COMPLETED":
            archive_rows.append({
                **row,
                "side1_names": entry_names.get(m.player1_id) or side1_source or "TBD",
                "side2_names": entry_names.get(m.player2_id) or side2_source or "TBD",
                "court_name": court_names.get(m.court_id),
            })
        else:
            # `updated_at` is left out deliberately -- the real table's `server_default=now()`
            # applies it, rather than embedding a SQL function call inside a bulk-insert
            # parameter dict (unreliable across drivers' executemany fast paths).
            live_rows.append(row)

    # `games` must be typed as JSON, not a bare `sa.column()`, or the driver gets a raw Python
    # dict/list it can't adapt on its own -- everything else is fine untyped for this insert.
    def _table(name, keys):
        return sa.table(name, *(sa.column(k, sa.JSON()) if k == "games" else sa.column(k) for k in keys))

    if live_rows:
        bind.execute(sa.insert(_table("live_matches", live_rows[0].keys())), live_rows)
    if archive_rows:
        bind.execute(sa.insert(_table("matches_v2", archive_rows[0].keys())), archive_rows)


def downgrade() -> None:
    """Downgrade schema."""
    # Non-destructive forward migration (the old `matches` table is untouched) -- reversing it
    # is just clearing what this step copied. Safe to truncate outright: nothing else writes to
    # these two tables yet (Phase 2.0.3 hasn't cut the app over to them).
    op.execute("DELETE FROM live_matches")
    op.execute("DELETE FROM matches_v2")
