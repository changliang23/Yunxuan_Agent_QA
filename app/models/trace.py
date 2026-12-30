from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Trace(Base):
    """A complete Agent execution trace (one user request)."""

    __tablename__ = "traces"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    external_id: Mapped[str] = mapped_column(String(100), index=True)  # Trace id on the customer side
    session_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    user_query: Mapped[str] = mapped_column(Text)
    final_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="success")  # success / failure / error
    model: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)  # Model used to run this trace, for multi-model comparison
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)
    total_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)  # 0-1, auto-computed on insert
    quality_diagnostics: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # Hallucination / refusal diagnostics
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)

    spans: Mapped[list["TraceSpan"]] = relationship(back_populates="trace", cascade="all, delete-orphan", order_by="TraceSpan.sequence")


class TraceSpan(Base):
    """A single step within a trace (LLM call / tool call / thought)."""

    __tablename__ = "trace_spans"

    id: Mapped[int] = mapped_column(primary_key=True)
    trace_id: Mapped[int] = mapped_column(ForeignKey("traces.id"), index=True)
    sequence: Mapped[int] = mapped_column(Integer)  # Step order
    span_type: Mapped[str] = mapped_column(String(30))  # llm / tool / thought / action
    name: Mapped[str] = mapped_column(String(100))  # Tool name or model name
    input: Mapped[dict] = mapped_column(JSON)
    output: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    trace: Mapped[Trace] = relationship(back_populates="spans")
