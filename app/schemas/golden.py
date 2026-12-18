from datetime import datetime

from pydantic import BaseModel, Field


class GoldenCaseIn(BaseModel):
    slug: str
    description: str
    user_query: str
    session_id: str | None = None
    expected_tools: list[str] = Field(default_factory=list)
    expected_final_answer_contains: list[str] = Field(default_factory=list)
    expected_status: str = "success"
    expected_judge_criteria: list[dict] = Field(default_factory=list)
    category: str = "general"
    tags: list[str] = Field(default_factory=list)


class GoldenCaseOut(GoldenCaseIn):
    id: int
    is_active: bool
    created_at: datetime

    class Config:
        from_attributes = True
