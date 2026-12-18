"""LLM-Judge 单元测试：mock httpx，不真调 ollama。"""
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
    ('好的，结果如下：\n{"score": 0.3, "passed": false, "reasoning": "差"}\n以上。',
     {"score": 0.3, "passed": False, "reasoning": "差"}),
    ('没有 JSON', None),
    ('', None),
])
def test_parse_json(text, expected):
    assert _parse_json(text) == expected


# ---------- judge_enabled=false ----------

@pytest.mark.asyncio
async def test_judge_disabled(monkeypatch):
    monkeypatch.setattr("app.services.llm_judge.settings.judge_enabled", False)
    judge = LLMJudge()
    result = await judge.judge(criterion="准确性", target_description="答案是北京 10℃")
    assert result["passed"] is False
    assert result["from_llm"] is False
    assert "judge_enabled=false" in result["reasoning"]


# ---------- judge 正常返回 ----------

@pytest.mark.asyncio
async def test_judge_success(monkeypatch):
    monkeypatch.setattr("app.services.llm_judge.settings.judge_enabled", True)
    monkeypatch.setattr("app.services.llm_judge.settings.judge_model", "test-model")

    fake_resp = {
        "choices": [{"message": {"content": '{"score": 0.9, "passed": true, "reasoning": "准确"}'}}]
    }

    # post 是 async 方法，返回值要是同步 response 对象
    class FakeResponse:
        def raise_for_status(self): pass
        def json(self): return fake_resp

    with patch.object(LLMJudge, "_get_client") as mock_get_client:
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=FakeResponse())
        mock_get_client.return_value = mock_client

        judge = LLMJudge()
        result = await judge.judge(criterion="准确性", target_description="北京 10℃")

    assert result["score"] == 0.9
    assert result["passed"] is True
    assert result["from_llm"] is True
    assert "准确" in result["reasoning"]


# ---------- judge 失败 fail-closed ----------

@pytest.mark.asyncio
async def test_judge_fail_closed(monkeypatch):
    monkeypatch.setattr("app.services.llm_judge.settings.judge_enabled", True)

    with patch.object(LLMJudge, "_get_client") as mock_get_client:
        mock_client = AsyncMock()
        mock_client.post.side_effect = Exception("ollama down")
        mock_get_client.return_value = mock_client

        judge = LLMJudge()
        result = await judge.judge(criterion="准确性", target_description="test")

    assert result["passed"] is False
    assert result["score"] == 0.0
    assert result["from_llm"] is False
    assert "fail-closed" in result["reasoning"]


# ---------- evaluate_trace_with_judge 集成 ----------

def _make_trace_and_case(with_criteria: bool):
    trace = Trace(
        tenant_id=1,
        external_id="ext-1",
        user_query="北京明天天气",
        final_answer="明天北京 12-15℃，晴",
        status="success",
        total_tokens=100,
        total_cost_usd=0.001,
        duration_ms=500,
    )
    trace.spans = [
        TraceSpan(sequence=0, span_type="tool", name="search", input={"q": "北京天气"}, output={"temp": "12-15"}),
    ]

    case = GoldenCase(
        tenant_id=1,
        slug="beijing-weather",
        description="北京天气查询",
        user_query="北京明天天气",
        expected_tools=["search"],
        expected_final_answer_contains=["北京", "℃"],
        expected_status="success",
        expected_judge_criteria=[
            {"name": "事实正确性", "description": "温度数字必须合理"}
        ] if with_criteria else [],
    )
    return trace, case


@pytest.mark.asyncio
async def test_evaluate_without_judge_criteria():
    """没配 judge criteria 时，跟原 evaluate_trace 行为一致。"""
    trace, case = _make_trace_and_case(with_criteria=False)
    result = await evaluate_trace_with_judge(trace, case)
    assert result["metrics"]["judge_enabled"] is False
    assert result["passed"] is True  # 硬规则全过


@pytest.mark.asyncio
async def test_evaluate_with_judge_pass(monkeypatch):
    monkeypatch.setattr("app.services.llm_judge.settings.judge_enabled", True)

    with patch("app.services.evaluator.get_llm_judge") as mock_get:
        mock_judge = AsyncMock()
        mock_judge.judge_batch.return_value = [
            {"name": "事实正确性", "score": 0.9, "passed": True, "reasoning": "温度合理", "from_llm": True}
        ]
        mock_get.return_value = mock_judge

        trace, case = _make_trace_and_case(with_criteria=True)
        result = await evaluate_trace_with_judge(trace, case)

    assert result["metrics"]["judge_enabled"] is True
    assert result["metrics"]["judge_passed"] is True
    assert result["metrics"]["judge_avg_score"] == 0.9
    assert result["passed"] is True  # 硬规则 + judge 都过


@pytest.mark.asyncio
async def test_evaluate_with_judge_fail(monkeypatch):
    monkeypatch.setattr("app.services.llm_judge.settings.judge_enabled", True)

    with patch("app.services.evaluator.get_llm_judge") as mock_get:
        mock_judge = AsyncMock()
        mock_judge.judge_batch.return_value = [
            {"name": "事实正确性", "score": 0.2, "passed": False, "reasoning": "温度错误", "from_llm": True}
        ]
        mock_get.return_value = mock_judge

        trace, case = _make_trace_and_case(with_criteria=True)
        result = await evaluate_trace_with_judge(trace, case)

    assert result["metrics"]["judge_passed"] is False
    assert result["passed"] is False  # judge 不通过整体 fail
    assert "温度错误" in result["failure_reason"]


@pytest.mark.asyncio
async def test_evaluate_judge_llm_failure_does_not_block(monkeypatch):
    """judge 调用失败（from_llm=False）不应该因为 judge 故障而判 fail。"""
    monkeypatch.setattr("app.services.llm_judge.settings.judge_enabled", True)

    with patch("app.services.evaluator.get_llm_judge") as mock_get:
        mock_judge = AsyncMock()
        mock_judge.judge_batch.return_value = [
            {"name": "事实正确性", "score": 0.0, "passed": False, "reasoning": "ollama down", "from_llm": False}
        ]
        mock_get.return_value = mock_judge

        trace, case = _make_trace_and_case(with_criteria=True)
        result = await evaluate_trace_with_judge(trace, case)

    assert result["metrics"]["judge_any_llm_failed"] is True
    assert result["passed"] is True  # 硬规则过，judge 故障不阻塞
