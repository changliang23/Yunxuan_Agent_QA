from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class GoldenCase(Base):
    """黄金测试用例。期望输入 -> 期望行为/输出。"""

    __tablename__ = "golden_cases"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    slug: Mapped[str] = mapped_column(String(100), index=True)
    description: Mapped[str] = mapped_column(Text)

    # 输入
    user_query: Mapped[str] = mapped_column(Text)
    session_id: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # 期望（断言）
    expected_tools: Mapped[list] = mapped_column(JSON, default=list)  # ["search", "calculator"]
    expected_final_answer_contains: Mapped[list] = mapped_column(JSON, default=list)  # ["北京", "10℃"]
    expected_status: Mapped[str] = mapped_column(String(20), default="success")
    # LLM-as-Judge 标准：[{"name": "事实正确性", "description": "答案温度数字必须准确"}]
    # 为空则跳过 judge 评估
    expected_judge_criteria: Mapped[list] = mapped_column(JSON, default=list)

    # 元数据
    category: Mapped[str] = mapped_column(String(50), default="general")
    tags: Mapped[list] = mapped_column(JSON, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Version: bumped on edit; EvaluationRun manifest references it so historical
    # runs can reconstruct which golden version was asserted against.
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)
