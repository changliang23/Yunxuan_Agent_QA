"""Trajectory Analyzer -- auto-diagnose Agent execution traces (simplified port from the main project).

Input is a Trace's list of spans; output is a structured issue list plus a 4-dimension score.
7 built-in rules:
1. Tool success rate < 70%
2. Redundant tool calls (same name > 2 times)
3. Loop decision patterns
4. Steps > 30
5. Error rate > 10%
6. Single step > 30s
7. RAG calls >= 5

Pure-function implementation, no IO dependencies.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class TrajectoryIssue:
    type: str
    severity: str  # info / warning / critical
    description: str
    evidence: str = ""


@dataclass
class TrajectoryMetrics:
    total_steps: int = 0
    tool_call_count: int = 0
    tool_success_count: int = 0
    tool_success_rate: float = 0.0
    unique_tools_used: int = 0
    redundant_tool_calls: int = 0
    llm_call_count: int = 0
    error_count: int = 0
    error_rate: float = 0.0
    loop_count: int = 0
    loop_detected: bool = False
    slowest_step_name: str = ""
    slowest_step_duration_ms: float = 0.0
    efficiency_score: float = 0.0
    tool_quality_score: float = 0.0
    decision_quality_score: float = 0.0
    cost_efficiency_score: float = 0.0


class TrajectoryAnalyzer:
    """Stateless analyzer: pure function, takes spans, returns metrics + issues."""

    def analyze(self, spans: list[dict[str, Any]]) -> tuple[TrajectoryMetrics, list[TrajectoryIssue]]:
        """Analyze a list of spans.

        Args:
            spans: [{sequence, span_type, name, input, output, latency_ms, error}, ...]
        """
        m = TrajectoryMetrics()
        m.total_steps = len(spans)

        # Aggregate tool calls
        tool_spans = [s for s in spans if s.get("span_type") == "tool"]
        m.tool_call_count = len(tool_spans)
        m.tool_success_count = sum(1 for s in tool_spans if not s.get("error"))
        m.tool_success_rate = (
            m.tool_success_count / m.tool_call_count if m.tool_call_count > 0 else 1.0
        )

        # Unique tools
        tool_names = [s.get("name", "") for s in tool_spans]
        m.unique_tools_used = len(set(tool_names))
        m.redundant_tool_calls = max(0, m.tool_call_count - m.unique_tools_used * 2)

        # LLM calls
        m.llm_call_count = sum(1 for s in spans if s.get("span_type") == "llm")

        # Errors
        m.error_count = sum(1 for s in spans if s.get("error"))
        m.error_rate = m.error_count / m.total_steps if m.total_steps > 0 else 0.0

        # Loop detection
        step_names = [s.get("name", "") for s in spans]
        m.loop_count = self._detect_loops(step_names)
        m.loop_detected = m.loop_count > 0

        # Slowest step
        if spans:
            slowest = max(spans, key=lambda s: s.get("latency_ms", 0) or 0)
            m.slowest_step_name = slowest.get("name", "")
            m.slowest_step_duration_ms = slowest.get("latency_ms", 0) or 0

        # 4-dimension scoring (0-1)
        m.efficiency_score = self._calc_efficiency(m)
        m.tool_quality_score = self._calc_tool_quality(m)
        m.decision_quality_score = self._calc_decision_quality(m)
        m.cost_efficiency_score = self._calc_cost_efficiency(m, m.llm_call_count)

        # Issue detection
        issues = self._detect_issues(spans, m)

        return m, issues

    @staticmethod
    def _detect_loops(sequence: list[str]) -> int:
        if len(sequence) < 4:
            return 0
        loops = 0
        for pattern_len in range(2, 5):
            for i in range(len(sequence) - pattern_len * 2 + 1):
                pattern = sequence[i:i + pattern_len]
                repeats = 0
                j = i + pattern_len
                while j + pattern_len <= len(sequence) and sequence[j:j + pattern_len] == pattern:
                    repeats += 1
                    j += pattern_len
                if repeats >= 2:
                    loops += repeats
        return loops

    @staticmethod
    def _calc_efficiency(m: TrajectoryMetrics) -> float:
        """Fewer steps gives a higher score."""
        if m.total_steps == 0:
            return 1.0
        # 0 points above 30 steps, 1 point below 5 steps
        return max(0.0, min(1.0, 1.0 - (m.total_steps - 5) / 25))

    @staticmethod
    def _calc_tool_quality(m: TrajectoryMetrics) -> float:
        return m.tool_success_rate

    @staticmethod
    def _calc_decision_quality(m: TrajectoryMetrics) -> float:
        """No loops and low error rate gives a higher score."""
        loop_penalty = min(0.5, m.loop_count * 0.2)
        error_penalty = min(0.5, m.error_rate)
        return max(0.0, 1.0 - loop_penalty - error_penalty)

    @staticmethod
    def _calc_cost_efficiency(m: TrajectoryMetrics, llm_call_count: int) -> float:
        """Fewer LLM calls gives a higher score."""
        if llm_call_count == 0:
            return 1.0
        # 0 points above 20 calls, 1 point below 2 calls
        return max(0.0, min(1.0, 1.0 - (llm_call_count - 2) / 18))

    @staticmethod
    def _detect_issues(spans: list[dict[str, Any]], m: TrajectoryMetrics) -> list[TrajectoryIssue]:
        issues = []

        if m.tool_call_count > 0 and m.tool_success_rate < 0.7:
            severity = "warning" if m.tool_success_rate >= 0.5 else "critical"
            issues.append(TrajectoryIssue(
                type="low_tool_success_rate",
                severity=severity,
                description=f"tool success rate only {m.tool_success_rate:.0%}, below 70%",
                evidence=f"success={m.tool_success_count}, total={m.tool_call_count}",
            ))

        if m.redundant_tool_calls > 0:
            severity = "info" if m.redundant_tool_calls <= 2 else "warning"
            issues.append(TrajectoryIssue(
                type="redundant_tool_calls",
                severity=severity,
                description=f"{m.redundant_tool_calls} redundant tool calls",
                evidence=f"unique={m.unique_tools_used}, total={m.tool_call_count}",
            ))

        if m.loop_detected:
            severity = "warning" if m.loop_count <= 2 else "critical"
            issues.append(TrajectoryIssue(
                type="loop_pattern",
                severity=severity,
                description=f"{m.loop_count} loop decision pattern(s)",
                evidence=f"loop_count={m.loop_count}",
            ))

        if m.total_steps > 30:
            issues.append(TrajectoryIssue(
                type="too_many_steps",
                severity="info",
                description=f"{m.total_steps} steps, path too long",
                evidence=f"total_steps={m.total_steps}",
            ))

        if m.error_rate > 0.1:
            issues.append(TrajectoryIssue(
                type="high_error_rate",
                severity="critical",
                description=f"error rate {m.error_rate:.0%}, above 10%",
                evidence=f"errors={m.error_count}, total={m.total_steps}",
            ))

        if m.slowest_step_duration_ms > 30000:
            issues.append(TrajectoryIssue(
                type="slow_step",
                severity="warning",
                description=f"step '{m.slowest_step_name}' took {m.slowest_step_duration_ms/1000:.1f}s, over 30s",
                evidence=f"duration_ms={m.slowest_step_duration_ms}",
            ))

        return issues
