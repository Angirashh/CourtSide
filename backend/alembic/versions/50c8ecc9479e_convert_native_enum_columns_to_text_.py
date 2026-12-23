"""convert native enum columns to text with CHECK constraints

Revision ID: 50c8ecc9479e
Revises: 02e518061361
Create Date: 2026-12-06 22:58:26.451201

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '50c8ecc9479e'
down_revision: Union[str, Sequence[str], None] = '02e518061361'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # SQLite's Enum columns are always plain VARCHAR regardless of native_enum (SQLite has no
    # CREATE TYPE at all), so there's nothing to convert there; it also can't ADD a CHECK
    # constraint without a full table rebuild (batch mode). Validation on SQLite stays at the
    # Python/ORM layer only, same as every other SQLite-only gap in this chain so far.
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    # Each native enum column becomes VARCHAR (sized to the longest current value) + an explicit
    # CHECK, matching the architecture-doc convention ("Enums = text + CHECK constraint. No
    # native Postgres enum types") -- this is what models.py's Enum(..., native_enum=False,
    # create_constraint=True) now declares for every one of these columns.
    op.execute("ALTER TABLE accounts ALTER COLUMN role TYPE VARCHAR(9) USING role::text")
    op.execute("ALTER TABLE accounts ADD CONSTRAINT userrole CHECK (role IN ('ORGANISER','OPERATOR','PLAYER'))")

    op.execute("ALTER TABLE tournaments ALTER COLUMN format TYPE VARCHAR(14) USING format::text")
    op.execute("ALTER TABLE tournaments ADD CONSTRAINT tournamentformat CHECK (format IN ('GROUP_KNOCKOUT','SWISS_KNOCKOUT','KNOCKOUT','TEAM_FRIENDLY','ROUND_ROBIN'))")

    op.execute("ALTER TABLE tournaments ALTER COLUMN status TYPE VARCHAR(11) USING status::text")
    op.execute("ALTER TABLE tournaments ADD CONSTRAINT tournamentstatus CHECK (status IN ('DRAFT','SCHEDULING','IN_PROGRESS','COMPLETED'))")

    op.execute("ALTER TABLE tournaments ALTER COLUMN category TYPE VARCHAR(9) USING category::text")
    op.execute("ALTER TABLE tournaments ADD CONSTRAINT tournamentcategory CHECK (category IN ('CORPORATE','COLLEGE','JUNIOR','FRIENDLY'))")

    op.execute("ALTER TABLE matches ALTER COLUMN stage TYPE VARCHAR(11) USING stage::text")
    op.execute("ALTER TABLE matches ADD CONSTRAINT matchstage CHECK (stage IN ('GROUP','SWISS','KNOCKOUT','CROSSOVER','ROUND_ROBIN'))")

    op.execute("ALTER TABLE matches ALTER COLUMN status TYPE VARCHAR(11) USING status::text")
    op.execute("ALTER TABLE matches ADD CONSTRAINT matchstatus CHECK (status IN ('SCHEDULED','IN_PROGRESS','COMPLETED'))")

    # These three were already plain text (native_enum=False from the start) but never got a
    # CHECK constraint (this SQLAlchemy version's create_constraint defaults to False) -- adding
    # it now is the same policy, just without a type conversion. team_ties.stage is also widened
    # from varchar(9): that column has been too short to hold 'ROUND_ROBIN' (11 chars) since the
    # day ROUND_ROBIN was added as a MatchStage value, a latent truncation bug noticed while
    # verifying this migration, fixed here as it's the same column this step is already touching.
    op.execute("ALTER TABLE team_ties ALTER COLUMN stage TYPE VARCHAR(11) USING stage::text")
    op.execute("ALTER TABLE team_ties ADD CONSTRAINT matchstage CHECK (stage IN ('GROUP','SWISS','KNOCKOUT','CROSSOVER','ROUND_ROBIN'))")

    op.execute("ALTER TABLE team_tie_games ADD CONSTRAINT matchstatus CHECK (status IN ('SCHEDULED','IN_PROGRESS','COMPLETED'))")

    op.execute("ALTER TABLE tournaments ADD CONSTRAINT tournamenttype CHECK (tournament_type IN ('INDIVIDUAL','TEAM'))")

    # Safe only now that every column using them has been converted off the native type.
    for enum_name in ("userrole", "tournamentformat", "tournamentstatus", "tournamentcategory", "matchstage", "matchstatus"):
        op.execute(f"DROP TYPE {enum_name}")


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute("CREATE TYPE userrole AS ENUM ('ORGANISER','OPERATOR','PLAYER')")
    op.execute("CREATE TYPE tournamentformat AS ENUM ('GROUP_KNOCKOUT','SWISS_KNOCKOUT','KNOCKOUT','TEAM_FRIENDLY','ROUND_ROBIN')")
    op.execute("CREATE TYPE tournamentstatus AS ENUM ('DRAFT','SCHEDULING','IN_PROGRESS','COMPLETED')")
    op.execute("CREATE TYPE tournamentcategory AS ENUM ('CORPORATE','COLLEGE','JUNIOR','FRIENDLY')")
    op.execute("CREATE TYPE matchstage AS ENUM ('GROUP','SWISS','KNOCKOUT','CROSSOVER','ROUND_ROBIN')")
    op.execute("CREATE TYPE matchstatus AS ENUM ('SCHEDULED','IN_PROGRESS','COMPLETED')")

    op.execute("ALTER TABLE tournaments DROP CONSTRAINT tournamenttype")

    op.execute("ALTER TABLE team_tie_games DROP CONSTRAINT matchstatus")

    op.execute("ALTER TABLE team_ties DROP CONSTRAINT matchstage")
    op.execute("ALTER TABLE team_ties ALTER COLUMN stage TYPE VARCHAR(9) USING stage::text")

    op.execute("ALTER TABLE matches DROP CONSTRAINT matchstatus")
    op.execute("ALTER TABLE matches ALTER COLUMN status TYPE matchstatus USING status::matchstatus")

    op.execute("ALTER TABLE matches DROP CONSTRAINT matchstage")
    op.execute("ALTER TABLE matches ALTER COLUMN stage TYPE matchstage USING stage::matchstage")

    op.execute("ALTER TABLE tournaments DROP CONSTRAINT tournamentcategory")
    op.execute("ALTER TABLE tournaments ALTER COLUMN category TYPE tournamentcategory USING category::tournamentcategory")

    op.execute("ALTER TABLE tournaments DROP CONSTRAINT tournamentstatus")
    op.execute("ALTER TABLE tournaments ALTER COLUMN status TYPE tournamentstatus USING status::tournamentstatus")

    op.execute("ALTER TABLE tournaments DROP CONSTRAINT tournamentformat")
    op.execute("ALTER TABLE tournaments ALTER COLUMN format TYPE tournamentformat USING format::tournamentformat")

    op.execute("ALTER TABLE accounts DROP CONSTRAINT userrole")
    op.execute("ALTER TABLE accounts ALTER COLUMN role TYPE userrole USING role::userrole")
