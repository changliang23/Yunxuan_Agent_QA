"""App prompt registry (P1-4).

A run manifest freezes "exam questions + examiner"; this model freezes the
"test subject" — the app's own prompt template versions.
An experiment = prompt version x dataset version x model config x evaluator.
"""
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class PromptVersion(Base):
    """Prompt template version owned by the app under test."""
    __tablename__ = "prompt_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)

    name: Mapped[str] = mapped_column(String(100), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    # dev / staging / prod label; app resolves by label, editing dev does not touch prod
    environment: Mapped[str] = mapped_column(String(20), default="dev", index=True)
    template: Mapped[str] = mapped_column(Text)
    model_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    model_params: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)
