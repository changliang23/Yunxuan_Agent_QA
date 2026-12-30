"""LLM-Judge unit tests: mocks httpx, does not call ollama for real."""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest

from app.models import GoldenCase, Trace, TraceSpan
from app.services.evaluator import evaluate_trace, evaluate_trace_with_judge
from app.services.llm_judge import LLMJudge, _parse_json


# ---------- _parse_json ----------

@pytest.mark.parametrize("text,expected", [
    ('{"score": 0.8, "passed": true, "reasoning": "ok"}', {"score": 0.8, "passed": True, "reasoning": "ok"}),
    ('```json\n{"score": 0.5, "passed": false}\n```', {"score": 0.5, "passed": False}),
    ('Sure, here is the result:\n{"score": 0.3, "passed": false, "reasoning": "poor"}\nThat is all.',
     {"score": 0.3, "passed": False, "reasoning": "poor"}),
    ('no JSON here', None),
    ('', None),
])
def test_parse_json(text, expected):
    assert _parse_json(text) == expected


# ---------- judge_enabled=false ----------

@pytest.mark.asyncio
async def test_judge_disabled(monkeypatch):
    monkeypatch.setattr("app.services.llm_judge.settings.judge_enabled", False)
    judge = LLMJudge()
    result = await judge.judge(criterion="accuracy", target_description="answer is Beijing 10°C")
    assert result["passed"] is False
    assert result["from_llm"] is False
    assert "judge_enabled=false" in result["reasoning"]


# ---------- judge normal return ----------

@pytest.mark.asyncio
async def test_judge_success(monkeypatch):
    monkeypatch.setattr("app.services.llm_judge.settings.judge_enabled", True)
    monkeypatch.setattr("app.services.llm_judge.settings.judge_model", "test-model")

    fake_resp = {
        "choices": [{"message": {"content": '{"score": 0.9, "passed": true, "reasoning": "accurate"}'}}]
    }

    # post is an async method; its return value must be a sync response object
    class FakeResponse:
        def raise_for_status(self): pass
        def json(self): return fake_resp

    with patch.object(LLMJudge, "_get_client") as mock_get_client:
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=FakeResponse())
        mock_get_client.return_value = mock_client

        judge = LLMJudge()
        result = await judge.judge(criterion="accuracy", target_description="Beijing 10°C")

    assert result["score"] == 0.9
    assert result["passed"] is True
    assert result["from_llm"] is True
    assert "accurate" in result["reasoning"]


# ---------- judge failure fail-closed ----------

@pytest.mark.asyncio
async def test_judge_fail_closed(monkeypatch):
    monkeypatch.setattr("app.services.llm_judge.settings.judge_enabled", True)

    with patch.object(LLMJudge, "_get_client") as mock_get_client:
        mock_client = AsyncMock()
        mock_client.post.side_effect = Exception("ollama down")
        mock_get_client.return_value = mock_client

        judge = LLMJudge()
        result = await judge.judge(criterion="accuracy", target_description="test")

    assert result["passed"] is False
    assert result["score"] == 0.0
    assert result["from_llm"] is False
    assert "fail-closed" in result["reasoning"]


# ---------- evaluate_trace_with_judge integration ----------

def _make_trace_and_case(with_criteria: bool):
    trace = Trace(
        tenant_id=1,
        external_id="ext-1",
        user_query="Beijing weather tomorrow",
        final_answer="Beijing 12-15°C tomorrow, sunny",
        status="success",
        total_tokens=100,
        total_cost_usd=0.001,
        duration_ms=500,
    )
    trace.spans = [
        TraceSpan(sequence=0, span_type="tool", name="search", input={"q": "Beijing weather"}, output={"temp": "12-15"}),
    ]

    case = GoldenCase(
        tenant_id=1,
        slug="beijing-weather",
        description="Beijing weather lookup",
        user_query="Beijing weather tomorrow",
        expected_tools=["search"],
        expected_final_answer_contains=["Beijing", "°C"],
        expected_status="success",
        expected_judge_criteria=[
            {"name": "factual correctness", "description": "the temperature number must be reasonable"}
        ] if with_criteria else [],
    )
    return trace, case


@pytest.mark.asyncio
async def test_evaluate_without_judge_criteria():
    """Without judge criteria configured, behavior matches the original evaluate_trace."""
    trace, case = _make_trace_and_case(with_criteria=False)
    result = await evaluate_trace_with_judge(trace, case)
    assert result["metrics"]["judge_enabled"] is False
    assert result["passed"] is True  # All hard rules pass


@pytest.mark.asyncio
async def test_evaluate_with_judge_pass(monkeypatch):
    monkeypatch.setattr("app.services.llm_judge.settings.judge_enabled", True)

    with patch("app.services.evaluator.get_llm_judge") as mock_get:
        mock_judge = AsyncMock()
        mock_judge.judge_batch.return_value = [
            {"name": "factual correctness", "score": 0.9, "passed": True, "reasoning": "temperature reasonable", "from_llm": True}
        ]
        mock_get.return_value = mock_judge

        trace, case = _make_trace_and_case(with_criteria=True)
        result = await evaluate_trace_with_judge(trace, case)

    assert result["metrics"]["judge_enabled"] is True
    assert result["metrics"]["judge_passed"] is True
    assert result["metrics"]["judge_avg_score"] == 0.9
    assert result["passed"] is True  # Hard rules + judge both pass


@pytest.mark.asyncio
async def test_evaluate_with_judge_fail(monkeypatch):
    monkeypatch.setattr("app.services.llm_judge.settings.judge_enabled", True)

    with patch("app.services.evaluator.get_llm_judge") as mock_get:
        mock_judge = AsyncMock()
        mock_judge.judge_batch.return_value = [
            {"name": "factual correctness", "score": 0.2, "passed": False, "reasoning": "wrong temperature", "from_llm": True}
        ]
        mock_get.return_value = mock_judge

        trace, case = _make_trace_and_case(with_criteria=True)
        result = await evaluate_trace_with_judge(trace, case)

    assert result["metrics"]["judge_passed"] is False
    assert result["passed"] is False  # Overall fail when the judge does not pass
    assert "wrong temperature" in result["failure_reason"]


@pytest.mark.asyncio
async def test_evaluate_judge_llm_failure_does_not_block(monkeypatch):
    """A judge call failure (from_llm=False) should not cause a fail due to judge infrastructure issues."""
    monkeypatch.setattr("app.services.llm_judge.settings.judge_enabled", True)

    with patch("app.services.evaluator.get_llm_judge") as mock_get:
        mock_judge = AsyncMock()
        mock_judge.judge_batch.return_value = [
            {"name": "factual correctness", "score": 0.0, "passed": False, "reasoning": "ollama down", "from_llm": False}
        ]
        mock_get.return_value = mock_judge

        trace, case = _make_trace_and_case(with_criteria=True)
        result = await evaluate_trace_with_judge(trace, case)

    assert result["metrics"]["judge_any_llm_failed"] is True
    assert result["passed"] is True  # Hard rules pass; judge infra failure does not block
