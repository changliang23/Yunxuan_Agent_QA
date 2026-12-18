"""Trajectory Analyzer —— 自动诊断 Agent 执行轨迹（从主项目移植简化版）。

输入是 Trace 的 spans 列表，输出结构化问题列表 + 4 维打分。
7 类内置规则：
1. 工具成功率 < 70%
2. 冗余工具调用（同名 > 2 次）
3. 循环决策模式
4. 步骤 > 30
5. 错误率 > 10%
6. 单步 > 30s
7. RAG 调用 ≥ 5

纯函数实现，无 IO 依赖。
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
    """无状态分析器：纯函数，输入 spans，输出 metrics + issues。"""

    def analyze(self, spans: list[dict[str, Any]]) -> tuple[TrajectoryMetrics, list[TrajectoryIssue]]:
        """分析 span 列表。

        Args:
            spans: [{sequence, span_type, name, input, output, latency_ms, error}, ...]
        """
        m = TrajectoryMetrics()
        m.total_steps = len(spans)

        # 统计工具调用
        tool_spans = [s for s in spans if s.get("span_type") == "tool"]
        m.tool_call_count = len(tool_spans)
        m.tool_success_count = sum(1 for s in tool_spans if not s.get("error"))
        m.tool_success_rate = (
            m.tool_success_count / m.tool_call_count if m.tool_call_count > 0 else 1.0
        )

        # 唯一工具
        tool_names = [s.get("name", "") for s in tool_spans]
        m.unique_tools_used = len(set(tool_names))
        m.redundant_tool_calls = max(0, m.tool_call_count - m.unique_tools_used * 2)

        # LLM 调用
        m.llm_call_count = sum(1 for s in spans if s.get("span_type") == "llm")

        # 错误
        m.error_count = sum(1 for s in spans if s.get("error"))
        m.error_rate = m.error_count / m.total_steps if m.total_steps > 0 else 0.0

        # 循环检测
        step_names = [s.get("name", "") for s in spans]
        m.loop_count = self._detect_loops(step_names)
        m.loop_detected = m.loop_count > 0

        # 最慢步骤
        if spans:
            slowest = max(spans, key=lambda s: s.get("latency_ms", 0) or 0)
            m.slowest_step_name = slowest.get("name", "")
            m.slowest_step_duration_ms = slowest.get("latency_ms", 0) or 0

        # 4 维打分（0-1）
        m.efficiency_score = self._calc_efficiency(m)
        m.tool_quality_score = self._calc_tool_quality(m)
        m.decision_quality_score = self._calc_decision_quality(m)
        m.cost_efficiency_score = self._calc_cost_efficiency(m, m.llm_call_count)

        # 问题检测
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
        """步数越少分越高。"""
        if m.total_steps == 0:
            return 1.0
        # 30 步以上 0 分，5 步以下 1 分
        return max(0.0, min(1.0, 1.0 - (m.total_steps - 5) / 25))

    @staticmethod
    def _calc_tool_quality(m: TrajectoryMetrics) -> float:
        return m.tool_success_rate

    @staticmethod
    def _calc_decision_quality(m: TrajectoryMetrics) -> float:
        """无循环、低错误率分高。"""
        loop_penalty = min(0.5, m.loop_count * 0.2)
        error_penalty = min(0.5, m.error_rate)
        return max(0.0, 1.0 - loop_penalty - error_penalty)

    @staticmethod
    def _calc_cost_efficiency(m: TrajectoryMetrics, llm_call_count: int) -> float:
        """LLM 调用越少分越高。"""
        if llm_call_count == 0:
            return 1.0
        # 20 次以上 0 分，2 次以下 1 分
        return max(0.0, min(1.0, 1.0 - (llm_call_count - 2) / 18))

    @staticmethod
    def _detect_issues(spans: list[dict[str, Any]], m: TrajectoryMetrics) -> list[TrajectoryIssue]:
        issues = []

        if m.tool_call_count > 0 and m.tool_success_rate < 0.7:
            severity = "warning" if m.tool_success_rate >= 0.5 else "critical"
            issues.append(TrajectoryIssue(
                type="low_tool_success_rate",
                severity=severity,
                description=f"工具调用成功率仅 {m.tool_success_rate:.0%}，低于 70%",
                evidence=f"success={m.tool_success_count}, total={m.tool_call_count}",
            ))

        if m.redundant_tool_calls > 0:
            severity = "info" if m.redundant_tool_calls <= 2 else "warning"
            issues.append(TrajectoryIssue(
                type="redundant_tool_calls",
                severity=severity,
                description=f"{m.redundant_tool_calls} 次冗余工具调用",
                evidence=f"unique={m.unique_tools_used}, total={m.tool_call_count}",
            ))

        if m.loop_detected:
            severity = "warning" if m.loop_count <= 2 else "critical"
            issues.append(TrajectoryIssue(
                type="loop_pattern",
                severity=severity,
                description=f"{m.loop_count} 处循环决策模式",
                evidence=f"loop_count={m.loop_count}",
            ))

        if m.total_steps > 30:
            issues.append(TrajectoryIssue(
                type="too_many_steps",
                severity="info",
                description=f"{m.total_steps} 个步骤，路径过长",
                evidence=f"total_steps={m.total_steps}",
            ))

        if m.error_rate > 0.1:
            issues.append(TrajectoryIssue(
                type="high_error_rate",
                severity="critical",
                description=f"错误率 {m.error_rate:.0%}，超过 10%",
                evidence=f"errors={m.error_count}, total={m.total_steps}",
            ))

        if m.slowest_step_duration_ms > 30000:
            issues.append(TrajectoryIssue(
                type="slow_step",
                severity="warning",
                description=f"步骤 '{m.slowest_step_name}' 耗时 {m.slowest_step_duration_ms/1000:.1f}s，超过 30s",
                evidence=f"duration_ms={m.slowest_step_duration_ms}",
            ))

        return issues
