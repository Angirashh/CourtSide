"""add scoring config to tournaments

Revision ID: 25673a9d5a19
Revises: b18f7015dbc8
Create Date: 2026-12-08 21:25:05.853698

"""
import json
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '25673a9d5a19'
down_revision: Union[str, Sequence[str], None] = 'b18f7015dbc8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Phase 2.1 prerequisite (architecture.md S:3.3/S:6.2): per-tournament game rules the live-
# scoring engine's game-complete endpoint will validate against. Standard badminton -- every
# existing tournament backfills to this, and it's organiser-overridable per tournament from
# here on, never derived from `category`.
_DEFAULT_SCORING = {"points_to_win": 21, "win_by": 2, "cap": 30, "best_of": 3}


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "tournaments",
        sa.Column(
            "scoring", sa.JSON(), nullable=False,
            server_default=sa.text(f"'{json.dumps(_DEFAULT_SCORING)}'"),
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("tournaments", "scoring")
