"""badcase: add causal_mechanism / evidence / judge_verdict columns

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7 (qa_v03_manifest)
Create Date: 2026-12-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c3d4e5f6a7b8'
down_revision: Union[str, Sequence[str], None] = 'b2c3d4e5f6a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('bad_cases') as batch:
        batch.add_column(sa.Column('causal_mechanism', sa.Text(), nullable=True))
        batch.add_column(sa.Column('evidence', sa.JSON(), nullable=True))
        batch.add_column(sa.Column('judge_verdict', sa.String(length=20), nullable=False, server_default='pending'))


def downgrade() -> None:
    with op.batch_alter_table('bad_cases') as batch:
        batch.drop_column('judge_verdict')
        batch.drop_column('evidence')
        batch.drop_column('causal_mechanism')
