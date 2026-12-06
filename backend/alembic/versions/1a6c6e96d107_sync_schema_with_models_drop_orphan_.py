"""sync schema with models: drop orphan columns, add missing indexes and fks

Revision ID: 1a6c6e96d107
Revises: bfc3216e3834
Create Date: 2026-12-06 21:17:24.050577

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '1a6c6e96d107'
down_revision: Union[str, Sequence[str], None] = 'bfc3216e3834'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Orphan columns: dropped from models.py in earlier work, never dropped from the live DB
    # since create_all() only adds tables/columns, never removes them.
    op.drop_column('tournaments', 'registration_open')
    op.drop_index('ix_users_google_sub', table_name='users')
    op.drop_column('users', 'google_sub')
    op.drop_column('courts', 'available_until_minutes')

    # Indexes/FKs declared in models.py that create_all() never retrofitted onto these
    # already-existing tables (it only creates brand-new tables, never alters existing ones).
    op.create_index('ix_players_team_id', 'players', ['team_id'])
    op.create_index('ix_users_email', 'users', ['email'])
    op.create_index('ix_users_phone', 'users', ['phone'])
    op.create_foreign_key('players_team_id_fkey', 'players', 'tournament_teams', ['team_id'], ['id'], ondelete='SET NULL')
    op.create_foreign_key('users_athlete_id_fkey', 'users', 'athletes', ['athlete_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('users_athlete_id_fkey', 'users', type_='foreignkey')
    op.drop_constraint('players_team_id_fkey', 'players', type_='foreignkey')
    op.drop_index('ix_users_phone', table_name='users')
    op.drop_index('ix_users_email', table_name='users')
    op.drop_index('ix_players_team_id', table_name='players')

    op.add_column('courts', sa.Column('available_until_minutes', sa.Integer(), nullable=True))
    op.add_column('users', sa.Column('google_sub', sa.String(), nullable=True))
    op.create_index('ix_users_google_sub', 'users', ['google_sub'], unique=True)
    op.add_column('tournaments', sa.Column('registration_open', sa.Boolean(), nullable=False, server_default=sa.true()))
