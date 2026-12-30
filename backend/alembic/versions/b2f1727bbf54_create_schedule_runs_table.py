"""create schedule_runs table

Revision ID: b2f1727bbf54
Revises: 4222e7b59fd5
Create Date: 2026-12-25 13:16:28.454008

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b2f1727bbf54'
down_revision: Union[str, Sequence[str], None] = '4222e7b59fd5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# docs/deployment_aws.md WI-2: makes schedule generation asynchronous. One row per attempt to
# generate a tournament's schedule -- `params` holds the full ScheduleJobInput (so a run can be
# replayed with no DB access), `result` the full ScheduleJobResult once the computation
# finishes. `lambda_request_id` is unused until WI-3's Lambda backend ships; added now so that
# doesn't need its own migration later.


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'schedule_runs',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('tournament_id', sa.String(), sa.ForeignKey('tournaments.id', ondelete='CASCADE'), nullable=False),
        sa.Column('requested_by', sa.String(), sa.ForeignKey('accounts.id', ondelete='SET NULL'), nullable=True),
        sa.Column('status', sa.String(), nullable=False, server_default='QUEUED'),
        sa.Column('params', sa.JSON(), nullable=False),
        sa.Column('result', sa.JSON(), nullable=True),
        sa.Column('error', sa.String(), nullable=True),
        sa.Column('lambda_request_id', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status in ('QUEUED','RUNNING','DONE','FAILED','APPLIED','SUPERSEDED')",
            name='ck_schedule_runs_status',
        ),
    )
    op.create_index('ix_schedule_runs_tournament', 'schedule_runs', ['tournament_id', 'created_at'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_schedule_runs_tournament', table_name='schedule_runs')
    op.drop_table('schedule_runs')
