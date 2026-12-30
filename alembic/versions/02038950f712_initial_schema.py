"""Baseline: the DB already has all tables created via create_all; this migration is only a version baseline.

Future schema changes: use `alembic revision --autogenerate -m "xxx"` to generate increments.

Revision ID: 02038950f712
Revises:
Create Date: 2026-12-17 17:39:31.433177
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '02038950f712'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Baseline: no DDL (tables already created by Base.metadata.create_all)
    pass


def downgrade() -> None:
    pass
