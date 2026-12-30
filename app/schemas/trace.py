from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class SpanIn(BaseModel):
    sequence: int
    span_type: str = Field(pattern="^(llm|tool|thought|action)$")
    name: str
    input: dict[str, Any]
    output: dict[str, Any] | None = None
    latency_ms: int | None = None
    tokens: int | None = None
    error: str | None = None


class TraceIn(BaseModel):
    external_id: str = Field(description="Trace id on the customer side; used for deduplication")
    session_id: str | None = None
    user_query: str
    final_answer: str | None = None
    status: str = Field(default="success", pattern="^(success|failure|error)$")
    model: str | None = None
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    duration_ms: int | None = None
    spans: list[SpanIn] = Field(default_factory=list)


class TraceOut(BaseModel):
    id: int
    external_id: str
    user_query: str
    status: str
    quality_score: float | None = None
    created_at: datetime

    class Config:
        from_attributes = True
