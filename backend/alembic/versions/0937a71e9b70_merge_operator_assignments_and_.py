"""merge operator_assignments and tournament_co_organisers into tournament_staff

Revision ID: 0937a71e9b70
Revises: 50c8ecc9479e
Create Date: 2026-12-06 23:07:49.805702

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0937a71e9b70'
down_revision: Union[str, Sequence[str], None] = '50c8ecc9479e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'tournament_staff',
        sa.Column('tournament_id', sa.String(), nullable=False),
        sa.Column('account_id', sa.String(), nullable=False),
        sa.Column('role', sa.Enum('CO_ORGANISER', 'OPERATOR', name='tournamentstaffrole', native_enum=False, create_constraint=True), nullable=False),
        sa.Column('pin_hash', sa.String(), nullable=True),
        sa.Column('is_revoked', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['account_id'], ['accounts.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['tournament_id'], ['tournaments.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('tournament_id', 'account_id'),
    )

    # Carry existing rows over before dropping the old tables -- real data at the time of
    # writing is tiny (5 operator_assignments rows, 0 co_organisers), but this must still work
    # correctly for any future environment with real rows in either table.
    op.execute("""
        INSERT INTO tournament_staff (tournament_id, account_id, role, pin_hash, is_revoked, created_at)
        SELECT tournament_id, operator_id, 'OPERATOR', pin_hash, is_revoked, created_at
        FROM operator_assignments
    """)
    op.execute("""
        INSERT INTO tournament_staff (tournament_id, account_id, role, pin_hash, is_revoked, created_at)
        SELECT tournament_id, organiser_id, 'CO_ORGANISER', NULL, false, added_at
        FROM tournament_co_organisers
    """)

    op.drop_table('operator_assignments')
    op.drop_table('tournament_co_organisers')


def downgrade() -> None:
    """Downgrade schema."""
    op.create_table(
        'operator_assignments',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('operator_id', sa.String(), nullable=False),
        sa.Column('tournament_id', sa.String(), nullable=False),
        sa.Column('pin_hash', sa.String(), nullable=False),
        sa.Column('is_revoked', sa.Boolean(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['operator_id'], ['accounts.id']),
        sa.ForeignKeyConstraint(['tournament_id'], ['tournaments.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_operator_assignment_unique', 'operator_assignments', ['operator_id', 'tournament_id'], unique=True)

    op.create_table(
        'tournament_co_organisers',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('tournament_id', sa.String(), nullable=False),
        sa.Column('organiser_id', sa.String(), nullable=False),
        sa.Column('added_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['organiser_id'], ['accounts.id']),
        sa.ForeignKeyConstraint(['tournament_id'], ['tournaments.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_tournament_co_organiser_unique', 'tournament_co_organisers', ['tournament_id', 'organiser_id'], unique=True)

    bind = op.get_bind()
    id_prefix_sql = "'OPA_' || substr(md5(random()::text), 1, 8)" if bind.dialect.name == "postgresql" else "'OPA_' || lower(hex(randomblob(4)))"
    op.execute(f"""
        INSERT INTO operator_assignments (id, operator_id, tournament_id, pin_hash, is_revoked, created_at)
        SELECT {id_prefix_sql}, account_id, tournament_id, pin_hash, is_revoked, created_at
        FROM tournament_staff WHERE role = 'OPERATOR'
    """)
    id_prefix_sql = "'COORG_' || substr(md5(random()::text), 1, 8)" if bind.dialect.name == "postgresql" else "'COORG_' || lower(hex(randomblob(4)))"
    op.execute(f"""
        INSERT INTO tournament_co_organisers (id, tournament_id, organiser_id, added_at)
        SELECT {id_prefix_sql}, tournament_id, account_id, created_at
        FROM tournament_staff WHERE role = 'CO_ORGANISER'
    """)

    op.drop_table('tournament_staff')
    if bind.dialect.name == "postgresql":
        op.execute("DROP TYPE IF EXISTS tournamentstaffrole")
