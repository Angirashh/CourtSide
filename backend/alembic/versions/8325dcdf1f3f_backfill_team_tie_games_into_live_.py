"""backfill team_tie_games into live_matches and matches_v2

Revision ID: 8325dcdf1f3f
Revises: 315d5d189d8a
Create Date: 2026-12-07 21:52:10.026812

"""
from datetime import timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8325dcdf1f3f'
down_revision: Union[str, Sequence[str], None] = '315d5d189d8a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Phase 2.0.2b (see PLAN.md): folds `team_tie_games` into the same `live_matches`/`matches_v2`
# tables 2.0.2a populated from `matches`, linked via `tie_id`. Same non-destructive-COPY
# approach -- `team_ties`/`team_tie_games` are untouched here; dropping them is 2.0.4's job,
# once 2.0.3's cutover means nothing reads the old schema anymore. The real DB has zero rows
# in either table today, so this is entirely forward-looking: correct for the next
# TEAM_FRIENDLY tournament, verified here with synthetic seeded data rather than real rows.


def _as_utc(dt):
    return dt.replace(tzinfo=timezone.utc) if dt is not None else None


def _scores_to_games(scores):
    if not scores:
        return []
    games = []
    for idx, s in enumerate(scores, start=1):
        s1, s2 = s.get("p1", 0), s.get("p2", 0)
        winner = 1 if s1 > s2 else (2 if s2 > s1 else None)
        games.append({"g": idx, "s1": s1, "s2": s2, "winner": winner})
    return games


def _status_and_result_type(is_completed, is_skipped, status, scheduled_start_time, court_id):
    # No BYE/WALKOVER equivalent exists for a team game today -- those concepts live at the
    # tie level (a bye tie never generates games at all). A skipped game (the tie was already
    # decided by earlier games) is the closest fit to NO_RESULT: it has no real outcome of its
    # own but isn't a data gap either.
    if is_skipped:
        return "COMPLETED", "NO_RESULT"
    if is_completed:
        return "COMPLETED", "NORMAL"
    if status == "IN_PROGRESS":
        return "IN_PROGRESS", None
    if scheduled_start_time is not None or court_id is not None:
        return "SCHEDULED", None
    return "PENDING", None


def _winner_side(winner_team_id, team1_id, team2_id):
    if winner_team_id is None:
        return None
    if winner_team_id == team1_id:
        return 1
    if winner_team_id == team2_id:
        return 2
    return None


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()

    entries = sa.table("entries", sa.column("id", sa.String), sa.column("name", sa.String))
    entry_names = {row.id: row.name for row in bind.execute(sa.select(entries.c.id, entries.c.name))}

    teams = sa.table("tournament_teams", sa.column("id", sa.String), sa.column("name", sa.String))
    team_names = {row.id: row.name for row in bind.execute(sa.select(teams.c.id, teams.c.name))}

    tournaments = sa.table("tournaments", sa.column("id", sa.String), sa.column("status", sa.String))
    tournament_status = {row.id: row.status for row in bind.execute(sa.select(tournaments.c.id, tournaments.c.status))}

    courts = sa.table("courts", sa.column("id", sa.String), sa.column("name", sa.String))
    court_names = {row.id: row.name for row in bind.execute(sa.select(courts.c.id, courts.c.name))}

    team_ties = sa.table(
        "team_ties",
        sa.column("id", sa.String),
        sa.column("tournament_id", sa.String),
        sa.column("round_num", sa.Integer),
        sa.column("group_id", sa.String),
        sa.column("team1_id", sa.String),
        sa.column("team2_id", sa.String),
    )
    ties_by_id = {row.id: row for row in bind.execute(sa.select(team_ties))}

    games = sa.table(
        "team_tie_games",
        sa.column("id", sa.String),
        sa.column("tie_id", sa.String),
        sa.column("order_num", sa.Integer),
        sa.column("match_type", sa.String),
        sa.column("team1_player_ids", sa.JSON()),
        sa.column("team2_player_ids", sa.JSON()),
        sa.column("winner_team_id", sa.String),
        sa.column("scores", sa.JSON()),
        sa.column("court_id", sa.String),
        sa.column("scheduled_start_time", sa.DateTime),
        sa.column("scheduled_end_time", sa.DateTime),
        sa.column("actual_start_time", sa.DateTime),
        sa.column("actual_end_time", sa.DateTime),
        sa.column("status", sa.String),
        sa.column("is_completed", sa.Boolean),
        sa.column("is_skipped", sa.Boolean),
        sa.column("operator_id", sa.String),
    )

    def _names(player_ids, fallback_team_id):
        if player_ids:
            resolved = [entry_names.get(pid, "TBD") for pid in player_ids]
            return " / ".join(resolved)
        return team_names.get(fallback_team_id, "TBD")

    live_rows = []
    archive_rows = []
    for g in bind.execute(sa.select(games)):
        tie = ties_by_id.get(g.tie_id)
        if tie is None:
            # Orphaned game row (tie deleted without cascading, shouldn't happen given the FK
            # is ON DELETE CASCADE, but skip defensively rather than crash a one-time backfill).
            continue

        team1_player_ids = g.team1_player_ids or []
        team2_player_ids = g.team2_player_ids or []
        status, result_type = _status_and_result_type(
            g.is_completed, g.is_skipped, g.status, g.scheduled_start_time, g.court_id
        )

        row = {
            "id": g.id,
            "tournament_id": tie.tournament_id,
            "tie_id": g.tie_id,
            "order_in_tie": g.order_num,
            "match_type": g.match_type,
            "stage": "FRIENDLY",
            "round_num": tie.round_num,
            "group_id": tie.group_id,
            "bracket_pos": None,
            "side1_entry1_id": team1_player_ids[0] if len(team1_player_ids) > 0 else None,
            "side1_entry2_id": team1_player_ids[1] if len(team1_player_ids) > 1 else None,
            "side2_entry1_id": team2_player_ids[0] if len(team2_player_ids) > 0 else None,
            "side2_entry2_id": team2_player_ids[1] if len(team2_player_ids) > 1 else None,
            "side1_source": None,
            "side2_source": None,
            "status": status,
            "result_type": result_type,
            "winner_side": _winner_side(g.winner_team_id, tie.team1_id, tie.team2_id),
            "games": _scores_to_games(g.scores),
            "last_seq": 0,
            "court_id": g.court_id,
            "scheduled_start": _as_utc(g.scheduled_start_time),
            "scheduled_end": _as_utc(g.scheduled_end_time),
            "actual_start": _as_utc(g.actual_start_time),
            "actual_end": _as_utc(g.actual_end_time),
            "operator_id": g.operator_id,
        }

        if tournament_status.get(tie.tournament_id) == "COMPLETED":
            archive_rows.append({
                **row,
                "side1_names": _names(team1_player_ids, tie.team1_id),
                "side2_names": _names(team2_player_ids, tie.team2_id),
                "court_name": court_names.get(g.court_id),
            })
        else:
            live_rows.append(row)

    def _table(name, keys):
        return sa.table(name, *(sa.column(k, sa.JSON()) if k == "games" else sa.column(k) for k in keys))

    if live_rows:
        bind.execute(sa.insert(_table("live_matches", live_rows[0].keys())), live_rows)
    if archive_rows:
        bind.execute(sa.insert(_table("matches_v2", archive_rows[0].keys())), archive_rows)


def downgrade() -> None:
    """Downgrade schema."""
    # Only remove what this step added -- rows whose tie_id is set, since 2.0.2a's rows (NULL
    # tie_id) belong to the prior migration and shouldn't be touched by this one's downgrade.
    op.execute("DELETE FROM live_matches WHERE tie_id IS NOT NULL")
    op.execute("DELETE FROM matches_v2 WHERE tie_id IS NOT NULL")
