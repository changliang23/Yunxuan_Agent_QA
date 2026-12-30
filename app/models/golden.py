from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class GoldenCase(Base):
    """A golden test case: expected input -> expected behavior/output."""

    __tablename__ = "golden_cases"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    slug: Mapped[str] = mapped_column(String(100), index=True)
    description: Mapped[str] = mapped_column(Text)

    # Input
    user_query: Mapped[str] = mapped_column(Text)
    session_id: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Expectations (assertions)
    expected_tools: Mapped[list] = mapped_column(JSON, default=list)  # ["search", "calculator"]
    expected_final_answer_contains: Mapped[list] = mapped_column(JSON, default=list)  # ["Beijing", "10°C"]
    expected_status: Mapped[str] = mapped_column(String(20), default="success")
    # LLM-as-Judge criteria: [{"name": "factual correctness", "description": "the temperature number in the answer must be accurate"}]
    # Empty means the judge evaluation is skipped.
    expected_judge_criteria: Mapped[list] = mapped_column(JSON, default=list)

    # Metadata
    category: Mapped[str] = mapped_column(String(50), default="general")
    tags: Mapped[list] = mapped_column(JSON, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Version: bumped on edit; EvaluationRun manifest references it so historical
    # runs can reconstruct which golden version was asserted against.
    version: Mapped[int] = mapped_column(Integer, default=1)

    # v2.2 risk weights: pass_rate becomes a weighted average, P0 intent x10.
    # severity: critical(10) / high(3) / medium(1) / low(0.3). weight overrides severity if set.
    severity: Mapped[str] = mapped_column(String(20), default="medium")
    weight: Mapped[float] = mapped_column(Float, default=1.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)
