"""add_stocktakes

Revision ID: b9c0d1e2f3a4
Revises: a8b9c0d1e2f3
Create Date: 2026-12-25 12:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b9c0d1e2f3a4'
down_revision: Union[str, None] = 'a8b9c0d1e2f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'stocktakes',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(100), nullable=False),
        sa.Column('status', sa.Enum('open', 'completed', name='stocktakestatus'), nullable=False),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('completed_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_stocktakes_status', 'stocktakes', ['status'])
    op.create_table(
        'stocktake_items',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('stocktake_id', sa.Integer(), nullable=False),
        sa.Column('spool_id', sa.Integer(), nullable=True),
        sa.Column('spool_code', sa.String(64), nullable=False),
        sa.Column('product_name', sa.String(300), nullable=True),
        sa.Column('material', sa.String(64), nullable=True),
        sa.Column('storage_location', sa.String(128), nullable=True),
        sa.Column('expected_g', sa.Float(), nullable=False),
        sa.Column('counted_g', sa.Float(), nullable=True),
        sa.Column('result', sa.Enum('pending', 'counted', 'missing', name='stocktakeresult'), nullable=False),
        sa.Column('counted_at', sa.DateTime(), nullable=True),
        sa.Column('found_extra', sa.Boolean(), nullable=False),
        sa.Column('price_per_kg', sa.Float(), nullable=True),
        sa.Column('currency', sa.String(8), nullable=True),
        sa.ForeignKeyConstraint(['stocktake_id'], ['stocktakes.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['spool_id'], ['spools.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('stocktake_id', 'spool_id', name='uq_stocktake_spool'),
    )
    op.create_index('ix_stocktake_items_stocktake_id', 'stocktake_items', ['stocktake_id'])
    op.create_index('ix_stocktake_items_spool_id', 'stocktake_items', ['spool_id'])
    op.create_index('ix_stocktake_items_result', 'stocktake_items', ['result'])


def downgrade() -> None:
    op.drop_table('stocktake_items')
    op.drop_table('stocktakes')
