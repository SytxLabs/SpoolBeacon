"""add_printers_scale_and_tare

Revision ID: d5e6f7a8b9c0
Revises: 4c0bf9e2ed81
Create Date: 2026-12-06 12:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd5e6f7a8b9c0'
down_revision: Union[str, None] = '4c0bf9e2ed81'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('manufacturers', sa.Column('empty_spool_weight_g', sa.Float(), nullable=True))
    op.add_column('filament_products', sa.Column('empty_spool_weight_g', sa.Float(), nullable=True))
    op.add_column('spools', sa.Column('empty_weight_g', sa.Float(), nullable=True))

    op.add_column('print_jobs', sa.Column('external_id', sa.String(128), nullable=True))
    op.create_index('ix_print_jobs_external_id', 'print_jobs', ['external_id'], unique=True)

    op.create_table(
        'printers',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('name', sa.String(100), nullable=False, unique=True),
        sa.Column('model', sa.String(100), nullable=True),
        sa.Column('auto_deduct', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
    )

    op.create_table(
        'printer_slots',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('printer_id', sa.Integer(), sa.ForeignKey('printers.id', ondelete='CASCADE'), nullable=False),
        sa.Column('slot_key', sa.String(32), nullable=False),
        sa.Column('label', sa.String(100), nullable=True),
        sa.Column('spool_id', sa.Integer(), sa.ForeignKey('spools.id', ondelete='SET NULL'), nullable=True),
        sa.UniqueConstraint('printer_id', 'slot_key', name='uq_printer_slot_key'),
    )
    op.create_index('ix_printer_slots_printer_id', 'printer_slots', ['printer_id'])
    op.create_index('ix_printer_slots_spool_id', 'printer_slots', ['spool_id'])

    op.create_table(
        'scale_readings',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('gross_g', sa.Float(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('consumed_at', sa.DateTime(), nullable=True),
    )
    op.create_index('ix_scale_readings_created_at', 'scale_readings', ['created_at'])


def downgrade() -> None:
    op.drop_index('ix_scale_readings_created_at', table_name='scale_readings')
    op.drop_table('scale_readings')
    op.drop_index('ix_printer_slots_spool_id', table_name='printer_slots')
    op.drop_index('ix_printer_slots_printer_id', table_name='printer_slots')
    op.drop_table('printer_slots')
    op.drop_table('printers')
    op.drop_index('ix_print_jobs_external_id', table_name='print_jobs')
    op.drop_column('print_jobs', 'external_id')
    op.drop_column('spools', 'empty_weight_g')
    op.drop_column('filament_products', 'empty_spool_weight_g')
    op.drop_column('manufacturers', 'empty_spool_weight_g')
