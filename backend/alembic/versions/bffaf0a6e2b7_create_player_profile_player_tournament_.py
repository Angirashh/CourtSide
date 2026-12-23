"""create player_profile player_tournament_results player_match_history tournament_summary tables

Revision ID: bffaf0a6e2b7
Revises: 25673a9d5a19
Create Date: 2026-12-10 23:17:40.096304

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'bffaf0a6e2b7'
down_revision: Union[str, Sequence[str], None] = '25673a9d5a19'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Phase 3.0 (architecture.md S:4): the four "Layer B" denormalized read tables. Purely
# additive -- nothing reads or writes them yet (that's Phase 3.1's rebuild_tournament_read_
# models, not built here), so this migration is just four new, empty, rebuildable tables.
#
# Rating/ranking fields (architecture.md's `rating`, `global_rank`, `ranking_points_earned`,
# every table's `rating_before`/`rating_after`) are deliberately excluded -- backlogged
# pending the Elo-vs-Glicko-2 decision, see PLAN.md/models.py's own notes on this sub-step.


def _formats_type(bind):
    # Real `text[]` on Postgres; JSON on SQLite, which has no native array type -- same split
    # as app/db/models.py's StringList TypeDecorator (not referenced directly here, so this
    # migration keeps working standalone even if that class later changes).
    return postgresql.ARRAY(sa.String()) if bind.dialect.name == "postgresql" else sa.JSON()


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    formats_type = _formats_type(bind)

    op.create_table(
        'player_profile',
        sa.Column('player_id', sa.String(), sa.ForeignKey('players.id', ondelete='CASCADE'), primary_key=True),
        # Copied profile fields (SCD Type 1, synced on edit)
        sa.Column('display_name', sa.String(), nullable=False),
        sa.Column('club_or_city', sa.String(), nullable=True),
        sa.Column('gender', sa.String(), nullable=True),
        sa.Column('dominant_hand', sa.String(), nullable=True),
        sa.Column('preferred_formats', formats_type, nullable=False, server_default='{}' if bind.dialect.name == 'postgresql' else '[]'),
        sa.Column('bio', sa.String(), nullable=True),
        # Derived career aggregates
        sa.Column('tournaments_played', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('matches_played', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('wins', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('losses', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('win_pct', sa.Float(), nullable=False, server_default='0'),
        sa.Column('games_won', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('games_lost', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('points_won', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('points_lost', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('titles', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('podiums', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('best_placement', sa.Integer(), nullable=True),
        sa.Column('current_streak', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('recent_form', sa.String(), nullable=False, server_default=''),
        sa.Column('last_played_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_tournament', sa.JSON(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_player_profile_last_played', 'player_profile', ['last_played_at'])

    op.create_table(
        'player_tournament_results',
        sa.Column('player_id', sa.String(), sa.ForeignKey('players.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('tournament_id', sa.String(), primary_key=True),
        sa.Column('tournament_name', sa.String(), nullable=False),
        sa.Column('tournament_date', sa.DateTime(timezone=True), nullable=False),
        sa.Column('category', sa.String(), nullable=True),
        sa.Column('format', sa.String(), nullable=True),
        sa.Column('venue', sa.String(), nullable=True),
        sa.Column('entry_id', sa.String(), nullable=False),
        sa.Column('seed', sa.Integer(), nullable=True),
        sa.Column('field_size', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('final_placement', sa.Integer(), nullable=True),
        sa.Column('placement_label', sa.String(), nullable=True),
        sa.Column('matches_played', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('wins', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('losses', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('games_won', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('games_lost', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('points_won', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('points_lost', sa.Integer(), nullable=False, server_default='0'),
    )
    op.create_index('ix_ptr_player_date', 'player_tournament_results', ['player_id', 'tournament_date'])

    op.create_table(
        'player_match_history',
        sa.Column('player_id', sa.String(), sa.ForeignKey('players.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('match_id', sa.String(), primary_key=True),
        sa.Column('tournament_id', sa.String(), nullable=False),
        sa.Column('tournament_name', sa.String(), nullable=False),
        sa.Column('played_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('stage', sa.String(), nullable=False),
        sa.Column('round_label', sa.String(), nullable=True),
        sa.Column('court_name', sa.String(), nullable=True),
        sa.Column('match_type', sa.String(), nullable=False),
        sa.Column('partner_player_id', sa.String(), nullable=True),
        sa.Column('partner_name', sa.String(), nullable=True),
        sa.Column('opponent_player_id', sa.String(), nullable=True),
        sa.Column('opponent_name', sa.String(), nullable=False),
        sa.Column('opponent2_player_id', sa.String(), nullable=True),
        sa.Column('result', sa.String(), nullable=False),
        sa.Column('result_type', sa.String(), nullable=False),
        sa.Column('score_summary', sa.String(), nullable=True),
        sa.Column('games', sa.JSON(), nullable=False, server_default='[]'),
        sa.Column('games_won', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('games_lost', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('points_won', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('points_lost', sa.Integer(), nullable=False, server_default='0'),
        sa.CheckConstraint("match_type in ('SINGLES','DOUBLES')", name='ck_pmh_match_type'),
        sa.CheckConstraint("result in ('W','L','NR')", name='ck_pmh_result'),
        sa.CheckConstraint("result_type in ('NORMAL','WALKOVER','NO_RESULT')", name='ck_pmh_result_type'),
    )
    op.create_index('ix_pmh_player_time', 'player_match_history', ['player_id', 'played_at'])
    op.create_index('ix_pmh_h2h', 'player_match_history', ['player_id', 'opponent_player_id', 'played_at'])

    op.create_table(
        'tournament_summary',
        sa.Column('tournament_id', sa.String(), primary_key=True),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('starts_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('venue', sa.String(), nullable=True),
        sa.Column('category', sa.String(), nullable=True),
        sa.Column('format', sa.String(), nullable=True),
        sa.Column('tournament_type', sa.String(), nullable=True),
        sa.Column('organiser_name', sa.String(), nullable=True),
        sa.Column('field_size', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('matches_played', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('champion', sa.JSON(), nullable=True),
        sa.Column('podium', sa.JSON(), nullable=True),
        sa.Column('standings', sa.JSON(), nullable=True),
        sa.Column('bracket', sa.JSON(), nullable=True),
        sa.Column('stats', sa.JSON(), nullable=True),
        sa.Column('closed_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False, server_default='1'),
    )
    op.create_index('ix_tsum_starts', 'tournament_summary', ['starts_at'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_tsum_starts', table_name='tournament_summary')
    op.drop_table('tournament_summary')
    op.drop_index('ix_pmh_h2h', table_name='player_match_history')
    op.drop_index('ix_pmh_player_time', table_name='player_match_history')
    op.drop_table('player_match_history')
    op.drop_index('ix_ptr_player_date', table_name='player_tournament_results')
    op.drop_table('player_tournament_results')
    op.drop_index('ix_player_profile_last_played', table_name='player_profile')
    op.drop_table('player_profile')
