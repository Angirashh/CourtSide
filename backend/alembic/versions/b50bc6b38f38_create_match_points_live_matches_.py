"""create match_points, live_matches, matches_v2 tables (additive, phase 2 prerequisite)

Revision ID: b50bc6b38f38
Revises: 68b0273e9a60
Create Date: 2026-12-07 21:24:19.308658

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b50bc6b38f38'
down_revision: Union[str, Sequence[str], None] = '68b0273e9a60'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Phase 2 schema prerequisite (resurrects Phase 1's deferred matches<->live_matches split, see
# PLAN.md). Purely additive: these tables exist alongside today's `matches`/`team_tie_games`
# until Phase 2.0.3 rewires the app to read/write them and 2.0.4 drops the old ones. No ORM
# models yet for the same reason -- `app/db/models.py`'s `Match` class already owns the table
# name `matches`, so the new archive table is staged here as `matches_v2` and renamed once the
# old table is gone.
#
# `live_matches`'s own columns (architecture.md S:3.8) plus the archive-only name/time columns
# from S:3.11 -- shared so `matches_v2` doesn't drift from `live_matches`'s shape.
_LIVE_MATCH_COLUMNS = [
    sa.Column('id', sa.String(), primary_key=True),
    sa.Column('tournament_id', sa.String(), sa.ForeignKey('tournaments.id', ondelete='CASCADE'), nullable=False),
    sa.Column('tie_id', sa.String(), sa.ForeignKey('team_ties.id', ondelete='CASCADE'), nullable=True),
    sa.Column('order_in_tie', sa.Integer(), nullable=True),
    sa.Column('match_type', sa.String(), nullable=False, server_default='SINGLES'),
    sa.Column('stage', sa.String(), nullable=False),
    sa.Column('round_num', sa.Integer(), nullable=False),
    sa.Column('group_id', sa.String(), nullable=True),
    sa.Column('bracket_pos', sa.Integer(), nullable=True),
    sa.Column('side1_entry1_id', sa.String(), sa.ForeignKey('entries.id', ondelete='SET NULL'), nullable=True),
    sa.Column('side1_entry2_id', sa.String(), sa.ForeignKey('entries.id', ondelete='SET NULL'), nullable=True),
    sa.Column('side2_entry1_id', sa.String(), sa.ForeignKey('entries.id', ondelete='SET NULL'), nullable=True),
    sa.Column('side2_entry2_id', sa.String(), sa.ForeignKey('entries.id', ondelete='SET NULL'), nullable=True),
    sa.Column('side1_source', sa.String(), nullable=True),
    sa.Column('side2_source', sa.String(), nullable=True),
    sa.Column('status', sa.String(), nullable=False, server_default='PENDING'),
    sa.Column('result_type', sa.String(), nullable=True),
    sa.Column('winner_side', sa.SmallInteger(), nullable=True),
    sa.Column('games', sa.JSON(), nullable=False, server_default='[]'),
    sa.Column('last_seq', sa.Integer(), nullable=False, server_default='0'),
    sa.Column('court_id', sa.String(), sa.ForeignKey('courts.id', ondelete='SET NULL'), nullable=True),
    sa.Column('scheduled_start', sa.DateTime(timezone=True), nullable=True),
    sa.Column('scheduled_end', sa.DateTime(timezone=True), nullable=True),
    sa.Column('actual_start', sa.DateTime(timezone=True), nullable=True),
    sa.Column('actual_end', sa.DateTime(timezone=True), nullable=True),
    sa.Column('operator_id', sa.String(), sa.ForeignKey('accounts.id', ondelete='SET NULL'), nullable=True),
]

_MATCH_TYPE_CHECK = "match_type in ('SINGLES','DOUBLES')"
_STAGE_CHECK = "stage in ('GROUP','SWISS','KNOCKOUT','CROSSOVER','ROUND_ROBIN','FRIENDLY')"
_STATUS_CHECK = "status in ('PENDING','SCHEDULED','IN_PROGRESS','COMPLETED')"
_RESULT_TYPE_CHECK = "result_type in ('NORMAL','BYE','WALKOVER','NO_RESULT')"
_WINNER_SIDE_CHECK = "winner_side in (1,2)"


def _live_match_columns():
    # sa.Column instances are single-use (bound to one Table at a time), so each table needs
    # its own fresh copies rather than sharing `_LIVE_MATCH_COLUMNS` directly.
    return [c.copy() for c in _LIVE_MATCH_COLUMNS]


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'match_points',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        # No FK on match_id (deliberate, architecture.md S:3.10): this row must survive its
        # match moving from live_matches to matches at tournament close.
        sa.Column('match_id', sa.String(), nullable=False),
        sa.Column('seq', sa.Integer(), nullable=False),
        sa.Column('game_no', sa.SmallInteger(), nullable=False),
        sa.Column('s1', sa.SmallInteger(), nullable=False),
        sa.Column('s2', sa.SmallInteger(), nullable=False),
        sa.Column('recorded_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('operator_id', sa.String(), sa.ForeignKey('accounts.id', ondelete='SET NULL'), nullable=True),
        sa.UniqueConstraint('match_id', 'seq', name='uq_match_points_match_seq'),
    )

    op.create_table(
        'live_matches',
        *_live_match_columns(),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(_MATCH_TYPE_CHECK, name='ck_live_matches_match_type'),
        sa.CheckConstraint(_STAGE_CHECK, name='ck_live_matches_stage'),
        sa.CheckConstraint(_STATUS_CHECK, name='ck_live_matches_status'),
        sa.CheckConstraint(_RESULT_TYPE_CHECK, name='ck_live_matches_result_type'),
        sa.CheckConstraint(_WINNER_SIDE_CHECK, name='ck_live_matches_winner_side'),
    )
    op.create_index('ix_live_matches_tournament', 'live_matches', ['tournament_id', 'status'])
    op.create_index('ix_live_matches_court', 'live_matches', ['court_id', 'scheduled_start'])

    op.create_table(
        'matches_v2',
        *_live_match_columns(),
        sa.Column('side1_names', sa.String(), nullable=False, server_default=''),
        sa.Column('side2_names', sa.String(), nullable=False, server_default=''),
        sa.Column('court_name', sa.String(), nullable=True),
        sa.Column('archived_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(_MATCH_TYPE_CHECK, name='ck_matches_v2_match_type'),
        sa.CheckConstraint(_STAGE_CHECK, name='ck_matches_v2_stage'),
        sa.CheckConstraint(_STATUS_CHECK, name='ck_matches_v2_status'),
        sa.CheckConstraint(_RESULT_TYPE_CHECK, name='ck_matches_v2_result_type'),
        sa.CheckConstraint(_WINNER_SIDE_CHECK, name='ck_matches_v2_winner_side'),
    )
    op.create_index('ix_matches_v2_tournament', 'matches_v2', ['tournament_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('matches_v2')
    op.drop_table('live_matches')
    op.drop_table('match_points')
