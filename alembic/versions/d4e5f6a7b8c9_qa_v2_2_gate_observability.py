"""v2.2: gate observability + risk-weighted golden + redteam gate + badcase clustering

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-30
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd4e5f6a7b8c9'
down_revision: Union[str, Sequence[str], None] = 'c3d4e5f6a7b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # P1-2: risk-weighted golden -- pass_rate becomes weighted avg, P0 intent x10.
    with op.batch_alter_table('golden_cases') as batch:
        batch.add_column(sa.Column('weight', sa.Float(), nullable=False, server_default='1.0'))
        batch.add_column(sa.Column('severity', sa.String(length=20), nullable=False, server_default='medium'))

    # P0-3: red-team independent gate persistence
    op.create_table(
        'redteam_scans',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('tenant_id', sa.Integer(), sa.ForeignKey('tenants.id'), index=True, nullable=False),
        sa.Column('target_url', sa.String(length=500), nullable=False),
        sa.Column('policy', sa.String(length=50), nullable=False, server_default='owasp_agentic_top10'),
        sa.Column('total_attempts', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('successes', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('failures', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('pass_rate', sa.Float(), nullable=False, server_default='0.0'),
        sa.Column('threshold', sa.Float(), nullable=False, server_default='0.8'),
        sa.Column('exit_code', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('findings', sa.JSON(), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='completed'),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )

    # P1-1: badcase auto-clustering buckets
    op.create_table(
        'badcase_clusters',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('tenant_id', sa.Integer(), sa.ForeignKey('tenants.id'), index=True, nullable=False),
        sa.Column('cluster_key', sa.String(length=100), nullable=False, index=True),
        sa.Column('label', sa.String(length=200), nullable=False, server_default=''),
        sa.Column('causal_mechanism', sa.Text(), nullable=True),
        sa.Column('size', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('badcase_ids', sa.JSON(), nullable=False, server_default=list),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table('badcase_clusters')
    op.drop_table('redteam_scans')
    with op.batch_alter_table('golden_cases') as batch:
        batch.drop_column('severity')
        batch.drop_column('weight')
