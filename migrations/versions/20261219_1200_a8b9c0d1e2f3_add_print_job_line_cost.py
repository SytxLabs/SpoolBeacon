"""add_print_job_line_cost

Revision ID: a8b9c0d1e2f3
Revises: f7a8b9c0d1e2
Create Date: 2026-12-19 12:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a8b9c0d1e2f3'
down_revision: Union[str, None] = 'f7a8b9c0d1e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('print_job_lines', sa.Column('cost', sa.Float(), nullable=True))
    op.add_column('print_job_lines', sa.Column('currency', sa.String(8), nullable=True))


def downgrade() -> None:
    op.drop_column('print_job_lines', 'currency')
    op.drop_column('print_job_lines', 'cost')
