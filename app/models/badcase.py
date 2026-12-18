from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class BadCase(Base):
    """失败 case 库。评测失败的 trace 自动回流到这里，人工 review 后转正为 golden。"""

    __tablename__ = "bad_cases"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    trace_id: Mapped[int | None] = mapped_column(ForeignKey("traces.id"), nullable=True)

    # 证据
    user_query: Mapped[str] = mapped_column(Text)
    expected: Mapped[dict] = mapped_column(JSON)
    actual: Mapped[dict] = mapped_column(JSON)
    failure_reason: Mapped[str] = mapped_column(Text)

    # 状态：pending / accepted / rejected
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)
