"""widen live_matches match_type check to include mixed_doubles

Revision ID: b18f7015dbc8
Revises: 8325dcdf1f3f
Create Date: 2026-12-08 18:55:27.478849

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b18f7015dbc8'
down_revision: Union[str, Sequence[str], None] = '8325dcdf1f3f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Phase 2.0.3.5 (see PLAN.md): folding team_tie_games into LiveMatch surfaced a 3rd match_type
# team ties actually use (MIXED_DOUBLES) that 2.0.1's original CHECK never anticipated (it only
# knew about SINGLES/DOUBLES, the two individual-match values). Postgres-only, like every other
# CHECK-constraint change in this project -- the test suite's Postgres schema is generated
# fresh from current models.py via Base.metadata.create_all() (see tests/conftest.py), not
# through Alembic, so it already picks up the widened models.MatchType enum with no migration
# needed; this migration exists purely to keep the real Supabase DB's already-applied
# constraint in sync with models.py.
_OLD_CHECK = "match_type in ('SINGLES','DOUBLES')"
_NEW_CHECK = "match_type in ('SINGLES','DOUBLES','MIXED_DOUBLES')"


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.drop_constraint("ck_live_matches_match_type", "live_matches", type_="check")
    op.create_check_constraint("ck_live_matches_match_type", "live_matches", _NEW_CHECK)
    op.drop_constraint("ck_matches_v2_match_type", "matches_v2", type_="check")
    op.create_check_constraint("ck_matches_v2_match_type", "matches_v2", _NEW_CHECK)


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.drop_constraint("ck_live_matches_match_type", "live_matches", type_="check")
    op.create_check_constraint("ck_live_matches_match_type", "live_matches", _OLD_CHECK)
    op.drop_constraint("ck_matches_v2_match_type", "matches_v2", type_="check")
    op.create_check_constraint("ck_matches_v2_match_type", "matches_v2", _OLD_CHECK)
