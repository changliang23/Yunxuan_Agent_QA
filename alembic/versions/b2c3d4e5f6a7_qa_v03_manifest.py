"""v0.3.0: golden_cases.version + evaluation_runs.manifest snapshot

Revision ID: b2c3d4e5f6a7
Revises: 02038950f712
Create Date: 2026-12-27
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b2c3d4e5f6a7'
down_revision: Union[str, Sequence[str], None] = '02038950f712'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('golden_cases') as batch:
        batch.add_column(sa.Column('version', sa.Integer(), nullable=False, server_default='1'))
    with op.batch_alter_table('evaluation_runs') as batch:
        batch.add_column(sa.Column('manifest', sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('evaluation_runs') as batch:
        batch.drop_column('manifest')
    with op.batch_alter_table('golden_cases') as batch:
        batch.drop_column('version')
