"""baseline：现有 DB 已通过 create_all 建好全部表，此迁移仅作版本基线。

以后 schema 变更用 `alembic revision --autogenerate -m "xxx"` 生成增量。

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
    # 基线：不做任何 DDL（表已由 Base.metadata.create_all 建好）
    pass


def downgrade() -> None:
    pass
