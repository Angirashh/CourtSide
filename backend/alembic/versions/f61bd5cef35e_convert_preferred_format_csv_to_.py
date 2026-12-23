"""convert preferred_format csv to preferred_formats array

Revision ID: f61bd5cef35e
Revises: 0937a71e9b70
Create Date: 2026-12-07 20:54:52.800944

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'f61bd5cef35e'
down_revision: Union[str, Sequence[str], None] = '0937a71e9b70'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _formats_type(bind):
    # Real `text[]` on Postgres; JSON on SQLite, which has no native array type -- same
    # split as app/db/models.py's StringList TypeDecorator.
    return postgresql.ARRAY(sa.String()) if bind.dialect.name == "postgresql" else sa.JSON()


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    formats_type = _formats_type(bind)
    op.add_column('players', sa.Column('preferred_formats', formats_type, nullable=True))

    players = sa.table(
        'players',
        sa.column('id', sa.String),
        sa.column('preferred_format', sa.String),
        sa.column('preferred_formats', formats_type),
    )
    for row_id, raw in bind.execute(sa.select(players.c.id, players.c.preferred_format)):
        bind.execute(
            players.update().where(players.c.id == row_id).values(
                preferred_formats=raw.split(",") if raw else []
            )
        )

    op.alter_column('players', 'preferred_formats', nullable=False)
    op.drop_column('players', 'preferred_format')


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    formats_type = _formats_type(bind)
    op.add_column('players', sa.Column('preferred_format', sa.String(), nullable=True))

    players = sa.table(
        'players',
        sa.column('id', sa.String),
        sa.column('preferred_formats', formats_type),
        sa.column('preferred_format', sa.String),
    )
    for row_id, values in bind.execute(sa.select(players.c.id, players.c.preferred_formats)):
        bind.execute(
            players.update().where(players.c.id == row_id).values(
                preferred_format=",".join(values) if values else None
            )
        )

    op.drop_column('players', 'preferred_formats')
