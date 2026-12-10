"""add_secondary_rfid_uid

Revision ID: f7a8b9c0d1e2
Revises: e6f7a8b9c0d1
Create Date: 2026-12-10 12:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f7a8b9c0d1e2'
down_revision: Union[str, None] = 'e6f7a8b9c0d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('spools', sa.Column('secondary_rfid_uid', sa.String(64), nullable=True))
    op.create_index('ix_spools_secondary_rfid_uid', 'spools', ['secondary_rfid_uid'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_spools_secondary_rfid_uid', table_name='spools')
    op.drop_column('spools', 'secondary_rfid_uid')
