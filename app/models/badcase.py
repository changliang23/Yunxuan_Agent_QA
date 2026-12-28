from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class BadCase(Base):
    """Failed-case backlog. Evaluation failures flow here for human review, then graduate to golden."""

    __tablename__ = "bad_cases"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    trace_id: Mapped[int | None] = mapped_column(ForeignKey("traces.id"), nullable=True)

    # Evidence
    user_query: Mapped[str] = mapped_column(Text)
    expected: Mapped[dict] = mapped_column(JSON)
    actual: Mapped[dict] = mapped_column(JSON)
    failure_reason: Mapped[str] = mapped_column(Text)

    # Causal analysis (Trace2Skill A- analyst mode): judge must produce a causal mechanism,
    # otherwise verdict=unknown (not pass), to prevent "silence = pass" from polluting the golden set.
    causal_mechanism: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # pending / pass / fail / unknown
    judge_verdict: Mapped[str] = mapped_column(String(20), default="pending", index=True)

    # Status: pending / accepted / rejected
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)
