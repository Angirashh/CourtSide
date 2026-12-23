"""sync schema with models: drop orphan columns, add missing indexes and fks

Revision ID: 1a6c6e96d107
Revises: bfc3216e3834
Create Date: 2026-12-06 21:17:24.050577

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = '1a6c6e96d107'
down_revision: Union[str, Sequence[str], None] = 'bfc3216e3834'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# This migration reconciles a specific legacy-deployed DB (real Supabase) where create_all()
# had added columns/tables over time but never dropped the three orphan columns below nor
# retrofitted the indexes/FKs that models.py has always declared onto tables that pre-existed
# them. A DB built fresh from this migration chain (local SQLite, CI, a future deploy) gets all
# of that correctly from the baseline revision already, so every operation here is guarded by an
# existence check -- on a fresh DB every branch below is a no-op. That also matters for SQLite,
# which can't apply most of these as plain ALTER TABLE statements without a full table rebuild
# (batch mode); guarding means it never has to.
def _column_names(inspector, table):
    return {c["name"] for c in inspector.get_columns(table)}


def _index_names(inspector, table):
    return {i["name"] for i in inspector.get_indexes(table)}


def _has_fk(inspector, table, column, referred_table):
    # Checked by column + referred table, not by constraint name: SQLite doesn't preserve
    # names for inline foreign keys, so a name-based check would never match there and would
    # keep trying (and failing) to recreate an FK that already exists.
    for fk in inspector.get_foreign_keys(table):
        if column in fk.get("constrained_columns", []) and fk.get("referred_table") == referred_table:
            return True
    return False


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    inspector = inspect(bind)

    if "registration_open" in _column_names(inspector, "tournaments"):
        op.drop_column('tournaments', 'registration_open')
    if "ix_users_google_sub" in _index_names(inspector, "users"):
        op.drop_index('ix_users_google_sub', table_name='users')
    if "google_sub" in _column_names(inspector, "users"):
        op.drop_column('users', 'google_sub')
    if "available_until_minutes" in _column_names(inspector, "courts"):
        op.drop_column('courts', 'available_until_minutes')

    if "ix_players_team_id" not in _index_names(inspector, "players"):
        op.create_index('ix_players_team_id', 'players', ['team_id'])
    if "ix_users_email" not in _index_names(inspector, "users"):
        op.create_index('ix_users_email', 'users', ['email'])
    if "ix_users_phone" not in _index_names(inspector, "users"):
        op.create_index('ix_users_phone', 'users', ['phone'])
    if not _has_fk(inspector, "players", "team_id", "tournament_teams"):
        op.create_foreign_key('players_team_id_fkey', 'players', 'tournament_teams', ['team_id'], ['id'], ondelete='SET NULL')
    if not _has_fk(inspector, "users", "athlete_id", "athletes"):
        op.create_foreign_key('users_athlete_id_fkey', 'users', 'athletes', ['athlete_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    """Downgrade schema."""
    # Deliberately does NOT drop ix_players_team_id / ix_users_email / ix_users_phone /
    # players_team_id_fkey / users_athlete_id_fkey. Those are permanent parts of the schema
    # models.py has always declared -- this revision only backfills them onto a legacy DB that
    # was missing them, it doesn't "own" them, and the baseline revision's own downgrade already
    # drops them. Removing them here too would either double-drop (erroring on a fresh DB that
    # downgrades past both revisions) or leave a DB that's downgraded-past-baseline but still
    # missing schema baseline expects while still at bfc3216e3834.
    bind = op.get_bind()
    inspector = inspect(bind)

    if "available_until_minutes" not in _column_names(inspector, "courts"):
        op.add_column('courts', sa.Column('available_until_minutes', sa.Integer(), nullable=True))
    if "google_sub" not in _column_names(inspector, "users"):
        op.add_column('users', sa.Column('google_sub', sa.String(), nullable=True))
    if "ix_users_google_sub" not in _index_names(inspector, "users"):
        op.create_index('ix_users_google_sub', 'users', ['google_sub'], unique=True)
    if "registration_open" not in _column_names(inspector, "tournaments"):
        op.add_column('tournaments', sa.Column('registration_open', sa.Boolean(), nullable=False, server_default=sa.true()))
