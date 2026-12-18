from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Trace(Base):
    """一次完整的 Agent 执行轨迹（一个用户请求）。"""

    __tablename__ = "traces"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    external_id: Mapped[str] = mapped_column(String(100), index=True)  # 客户侧的 trace id
    session_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    user_query: Mapped[str] = mapped_column(Text)
    final_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="success")  # success / failure / error
    model: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)  # 跑这条 trace 用的模型，用于多模型对比
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)
    total_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)  # 0-1，入库时自动算
    quality_diagnostics: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # 幻觉/拒答诊断结果
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)

    spans: Mapped[list["TraceSpan"]] = relationship(back_populates="trace", cascade="all, delete-orphan", order_by="TraceSpan.sequence")


class TraceSpan(Base):
    """轨迹中的一个步骤（LLM 调用 / 工具调用 / 思考）。"""

    __tablename__ = "trace_spans"

    id: Mapped[int] = mapped_column(primary_key=True)
    trace_id: Mapped[int] = mapped_column(ForeignKey("traces.id"), index=True)
    sequence: Mapped[int] = mapped_column(Integer)  # 步骤顺序
    span_type: Mapped[str] = mapped_column(String(30))  # llm / tool / thought / action
    name: Mapped[str] = mapped_column(String(100))  # 工具名或模型名
    input: Mapped[dict] = mapped_column(JSON)
    output: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    trace: Mapped[Trace] = relationship(back_populates="spans")
