"""rename tables: players to entries, athletes to players, users to accounts

Revision ID: 02e518061361
Revises: 1a6c6e96d107
Create Date: 2026-12-06 22:05:02.098611

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '02e518061361'
down_revision: Union[str, Sequence[str], None] = '1a6c6e96d107'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Order matters: players -> entries first, to free up the "players" name before
    # athletes claims it.
    op.rename_table('players', 'entries')
    op.rename_table('athletes', 'players')
    op.rename_table('users', 'accounts')

    # Constraint/index names aren't renamed by RENAME TABLE itself in Postgres, and SQLite has
    # neither named constraints to rename nor ALTER INDEX ... RENAME -- every statement below is
    # Postgres-only. Every environment reaches this revision from the same prior state (either
    # the baseline revision's own create_table, or the real legacy DB this chain was applied
    # to), so this isn't guarded with existence checks the way 1a6c6e96d107 had to be.
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE entries RENAME CONSTRAINT players_pkey TO entries_pkey")
        op.execute("ALTER TABLE entries RENAME CONSTRAINT players_athlete_id_fkey TO entries_athlete_id_fkey")
        op.execute("ALTER TABLE entries RENAME CONSTRAINT players_team_id_fkey TO entries_team_id_fkey")
        op.execute("ALTER TABLE entries RENAME CONSTRAINT players_tournament_id_fkey TO entries_tournament_id_fkey")
        op.execute("ALTER INDEX ix_players_team_id RENAME TO ix_entries_team_id")

        op.execute("ALTER TABLE players RENAME CONSTRAINT athletes_pkey TO players_pkey")
        op.execute("ALTER INDEX ix_athletes_email RENAME TO ix_players_email")
        op.execute("ALTER INDEX ix_athletes_phone RENAME TO ix_players_phone")
        op.execute("ALTER INDEX ix_athletes_ranking_points RENAME TO ix_players_ranking_points")

        op.execute("ALTER TABLE accounts RENAME CONSTRAINT users_pkey TO accounts_pkey")
        op.execute("ALTER TABLE accounts RENAME CONSTRAINT users_athlete_id_fkey TO accounts_athlete_id_fkey")
        op.execute("ALTER INDEX ix_users_athlete_id RENAME TO ix_accounts_athlete_id")
        op.execute("ALTER INDEX ix_users_email_role RENAME TO ix_accounts_email_role")
        op.execute("ALTER INDEX ix_users_phone_role RENAME TO ix_accounts_phone_role")
        op.execute("ALTER INDEX ix_users_email RENAME TO ix_accounts_email")
        op.execute("ALTER INDEX ix_users_phone RENAME TO ix_accounts_phone")


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE accounts RENAME CONSTRAINT accounts_pkey TO users_pkey")
        op.execute("ALTER TABLE accounts RENAME CONSTRAINT accounts_athlete_id_fkey TO users_athlete_id_fkey")
        op.execute("ALTER INDEX ix_accounts_athlete_id RENAME TO ix_users_athlete_id")
        op.execute("ALTER INDEX ix_accounts_email_role RENAME TO ix_users_email_role")
        op.execute("ALTER INDEX ix_accounts_phone_role RENAME TO ix_users_phone_role")
        op.execute("ALTER INDEX ix_accounts_email RENAME TO ix_users_email")
        op.execute("ALTER INDEX ix_accounts_phone RENAME TO ix_users_phone")

        op.execute("ALTER TABLE players RENAME CONSTRAINT players_pkey TO athletes_pkey")
        op.execute("ALTER INDEX ix_players_email RENAME TO ix_athletes_email")
        op.execute("ALTER INDEX ix_players_phone RENAME TO ix_athletes_phone")
        op.execute("ALTER INDEX ix_players_ranking_points RENAME TO ix_athletes_ranking_points")

        op.execute("ALTER TABLE entries RENAME CONSTRAINT entries_pkey TO players_pkey")
        op.execute("ALTER TABLE entries RENAME CONSTRAINT entries_athlete_id_fkey TO players_athlete_id_fkey")
        op.execute("ALTER TABLE entries RENAME CONSTRAINT entries_team_id_fkey TO players_team_id_fkey")
        op.execute("ALTER TABLE entries RENAME CONSTRAINT entries_tournament_id_fkey TO players_tournament_id_fkey")
        op.execute("ALTER INDEX ix_entries_team_id RENAME TO ix_players_team_id")

    # Reverse order of upgrade's renames.
    op.rename_table('accounts', 'users')
    op.rename_table('players', 'athletes')
    op.rename_table('entries', 'players')
