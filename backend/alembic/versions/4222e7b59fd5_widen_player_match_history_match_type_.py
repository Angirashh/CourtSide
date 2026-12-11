"""widen player_match_history match_type check to include mixed_doubles

Revision ID: 4222e7b59fd5
Revises: bffaf0a6e2b7
Create Date: 2026-12-10 23:46:18.635832

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4222e7b59fd5'
down_revision: Union[str, Sequence[str], None] = 'bffaf0a6e2b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Phase 3.0's own CHECK constraint only anticipated SINGLES/DOUBLES (the two individual-match
# values) -- missed that player_match_history also covers TEAM tournament participants, whose
# games can be MIXED_DOUBLES (models.MatchType's third value, added back in b18f7015dbc8 for
# the same reason on live_matches/matches_v2). Caught before Phase 3.1 needed to insert any
# such row. Postgres-only, like every other CHECK-constraint change in this project -- the
# test suite's schema comes from Base.metadata.create_all() (tests/conftest.py), which already
# reads the widened constant in models.py with no migration needed; this keeps a real deployed
# Postgres DB's already-applied constraint in sync with models.py.
_OLD_CHECK = "match_type in ('SINGLES','DOUBLES')"
_NEW_CHECK = "match_type in ('SINGLES','DOUBLES','MIXED_DOUBLES')"


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.drop_constraint("ck_pmh_match_type", "player_match_history", type_="check")
    op.create_check_constraint("ck_pmh_match_type", "player_match_history", _NEW_CHECK)


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.drop_constraint("ck_pmh_match_type", "player_match_history", type_="check")
    op.create_check_constraint("ck_pmh_match_type", "player_match_history", _OLD_CHECK)
