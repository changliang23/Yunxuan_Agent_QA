"""Subscription model: tenant paid tiers."""
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


# Plan tiers (overseas / English edition)
PLANS = {
    "free": {
        "name": "Free",
        "price_monthly": 0,
        "max_traces_per_month": 50,
        "max_golden_cases": 20,
        "features": ["Basic gate", "50 traces / month", "20 golden cases"],
    },
    "starter": {
        "name": "Starter",
        "price_monthly": 19,
        "max_traces_per_month": 500,
        "max_golden_cases": 200,
        "features": ["Basic gate", "Slack alerts", "500 traces / month", "Runtime monitoring"],
    },
    "pro": {
        "name": "Pro",
        "price_monthly": 59,
        "max_traces_per_month": 5000,
        "max_golden_cases": 2000,
        "features": [
            "Everything in Starter",
            "Langfuse import",
            "Scheduled regression",
            "Industry templates",
            "Synthetic case generation",
        ],
    },
}


class Subscription(Base):
    """Tenant subscription status."""

    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), unique=True)
    plan: Mapped[str] = mapped_column(String(20), default="free")  # free / starter / pro
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    wechat_prepay_id: Mapped[str | None] = mapped_column(String(100), nullable=True)  # WeChat Pay prepay_id
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)
