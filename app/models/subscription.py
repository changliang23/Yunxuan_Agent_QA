"""订阅模型：租户的付费档位。"""
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


# 档位定义
PLANS = {
    "free": {
        "name": "免费版",
        "price_monthly": 0,
        "max_traces_per_month": 50,
        "max_golden_cases": 20,
        "features": ["基础门禁", "50 次/月 trace", "20 个 golden case"],
    },
    "starter": {
        "name": "起步版",
        "price_monthly": 99,
        "max_traces_per_month": 500,
        "max_golden_cases": 200,
        "features": ["基础门禁", "飞书/企微告警", "500 次/月", "运行时监控"],
    },
    "pro": {
        "name": "专业版",
        "price_monthly": 299,
        "max_traces_per_month": 5000,
        "max_golden_cases": 2000,
        "features": ["全部起步版功能", "Langfuse 导入", "定时回归", "行业模板", "合成生成"],
    },
}


class Subscription(Base):
    """租户订阅状态。"""

    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), unique=True)
    plan: Mapped[str] = mapped_column(String(20), default="free")  # free / starter / pro
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    wechat_prepay_id: Mapped[str | None] = mapped_column(String(100), nullable=True)  # 微信支付 prepay_id
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)
