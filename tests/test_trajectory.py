"""Trajectory Analyzer unit tests."""
from __future__ import annotations

from app.services.trajectory import TrajectoryAnalyzer


def _make_spans(
    *,
    tool_success_rate: float = 1.0,
    tool_calls: int = 4,
    unique_tools: int = 2,
    error_rate: float = 0.0,
    loop: bool = False,
    slow_step_ms: float = 0.0,
    total_steps: int = 8,
) -> list[dict]:
    spans = []
    for i in range(total_steps):
        span_type = "tool" if i < tool_calls else "llm"
        name = f"tool_{i % unique_tools}" if span_type == "tool" else "llm"
        spans.append({
            "sequence": i,
            "span_type": span_type,
            "name": name,
            "latency_ms": slow_step_ms if i == 0 else 100,
            "error": (i / total_steps) < error_rate,
        })
    # Control success rate: mark the first N tool spans as errors
    if tool_success_rate < 1.0:
        fail_count = int(tool_calls * (1 - tool_success_rate))
        for i in range(min(fail_count, tool_calls)):
            spans[i]["error"] = True
    if loop:
        # Build an [A, B, A, B, A, B] loop
        for i, s in enumerate(spans):
            s["name"] = "A" if i % 2 == 0 else "B"
    return spans


def test_empty_trajectory():
    metrics, issues = TrajectoryAnalyzer().analyze([])
    assert metrics.total_steps == 0
    assert metrics.efficiency_score == 1.0
    assert issues == []


def test_tool_success_rate_calculation():
    spans = _make_spans(tool_success_rate=0.5, tool_calls=4)
    metrics, _ = TrajectoryAnalyzer().analyze(spans)
    assert metrics.tool_call_count == 4
    assert metrics.tool_success_count == 2
    assert abs(metrics.tool_success_rate - 0.5) < 0.01


def test_low_tool_success_rate_issue():
    spans = _make_spans(tool_success_rate=0.5)
    _, issues = TrajectoryAnalyzer().analyze(spans)
    types = [i.type for i in issues]
    assert "low_tool_success_rate" in types


def test_redundant_tool_calls_issue():
    # 4 calls all using the same tool
    spans = _make_spans(tool_calls=4, unique_tools=1, total_steps=4)
    metrics, issues = TrajectoryAnalyzer().analyze(spans)
    assert metrics.redundant_tool_calls > 0
    types = [i.type for i in issues]
    assert "redundant_tool_calls" in types


def test_loop_detection():
    spans = _make_spans(loop=True, total_steps=6, tool_calls=0)
    metrics, issues = TrajectoryAnalyzer().analyze(spans)
    assert metrics.loop_count > 0
    assert metrics.loop_detected is True
    types = [i.type for i in issues]
    assert "loop_pattern" in types


def test_no_loop_when_varied():
    spans = [
        {"sequence": i, "span_type": "llm", "name": f"step_{i}"}
        for i in range(6)
    ]
    metrics, _ = TrajectoryAnalyzer().analyze(spans)
    assert metrics.loop_count == 0


def test_too_many_steps_issue():
    spans = _make_spans(total_steps=35, tool_calls=0)
    _, issues = TrajectoryAnalyzer().analyze(spans)
    types = [i.type for i in issues]
    assert "too_many_steps" in types


def test_high_error_rate_issue():
    spans = _make_spans(error_rate=0.2, total_steps=10)
    _, issues = TrajectoryAnalyzer().analyze(spans)
    types = [i.type for i in issues]
    assert "high_error_rate" in types


def test_slow_step_issue():
    spans = _make_spans(slow_step_ms=45000)
    _, issues = TrajectoryAnalyzer().analyze(spans)
    types = [i.type for i in issues]
    assert "slow_step" in types


def test_four_dim_scores_valid():
    spans = _make_spans()
    metrics, _ = TrajectoryAnalyzer().analyze(spans)
    for score in (
        metrics.efficiency_score,
        metrics.tool_quality_score,
        metrics.decision_quality_score,
        metrics.cost_efficiency_score,
    ):
        assert 0.0 <= score <= 1.0


def test_efficiency_penalizes_many_steps():
    few = TrajectoryAnalyzer().analyze(_make_spans(total_steps=5, tool_calls=0))[0]
    many = TrajectoryAnalyzer().analyze(_make_spans(total_steps=25, tool_calls=0))[0]
    assert few.efficiency_score > many.efficiency_score
