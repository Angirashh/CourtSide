"""convert tournaments tournament_date to starts_at timestamptz

Revision ID: 68b0273e9a60
Revises: f61bd5cef35e
Create Date: 2026-12-07 21:12:47.693468

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '68b0273e9a60'
down_revision: Union[str, Sequence[str], None] = 'f61bd5cef35e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Every tournament today is run in India, and the frontend has no per-tournament timezone
# setting -- matches app/db/models.py's `_TOURNAMENT_TZ`. Existing `tournament_date` values
# are interpreted as midnight in this zone, not UTC, so the calendar date round-trips
# unchanged through `Tournament.tournament_date`'s Asia/Kolkata-anchored property.
_TZ = "Asia/Kolkata"


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    op.add_column('tournaments', sa.Column('starts_at', sa.DateTime(timezone=True), nullable=True))
    if bind.dialect.name == "postgresql":
        # `tournament_date::timestamp` is a tz-naive midnight; `AT TIME ZONE 'Asia/Kolkata'`
        # on a tz-naive value interprets it AS that zone and converts to UTC for storage --
        # the opposite direction from applying it to an already-tz-aware timestamptz.
        op.execute(f"""
            UPDATE tournaments SET starts_at = (tournament_date::timestamp) AT TIME ZONE '{_TZ}'
            WHERE tournament_date IS NOT NULL
        """)
    # SQLite has no tz-aware storage and no real data in any environment that uses it
    # (local/test only) -- nothing to backfill there.
    op.drop_column('tournaments', 'tournament_date')


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    op.add_column('tournaments', sa.Column('tournament_date', sa.Date(), nullable=True))
    if bind.dialect.name == "postgresql":
        op.execute(f"""
            UPDATE tournaments SET tournament_date = (starts_at AT TIME ZONE '{_TZ}')::date
            WHERE starts_at IS NOT NULL
        """)
    op.drop_column('tournaments', 'starts_at')
