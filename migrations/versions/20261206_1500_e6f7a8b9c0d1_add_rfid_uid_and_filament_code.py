"""add_rfid_uid_and_filament_code

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
Create Date: 2026-12-06 15:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e6f7a8b9c0d1'
down_revision: Union[str, None] = 'd5e6f7a8b9c0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('spools', sa.Column('rfid_uid', sa.String(64), nullable=True))
    op.create_index('ix_spools_rfid_uid', 'spools', ['rfid_uid'], unique=True)
    op.add_column('filament_products', sa.Column('filament_code', sa.String(32), nullable=True))
    op.create_index('ix_filament_products_filament_code', 'filament_products', ['filament_code'])


def downgrade() -> None:
    op.drop_index('ix_filament_products_filament_code', table_name='filament_products')
    op.drop_column('filament_products', 'filament_code')
    op.drop_index('ix_spools_rfid_uid', table_name='spools')
    op.drop_column('spools', 'rfid_uid')
