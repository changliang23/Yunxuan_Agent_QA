"""评测引擎：对照 golden case 评估一条 trace。

双通道：
1. 硬规则指标（确定性）：status / tool 集合 / 关键词包含
2. LLM-as-Judge（语义）：当 golden case 配置了 expected_judge_criteria 时启用

硬规则同步执行；judge 异步执行（见 evaluate_trace_with_judge）。
"""
from __future__ import annotations

import logging
from typing import Any

from app.models import GoldenCase, Trace
from app.services.llm_judge import get_llm_judge

logger = logging.getLogger(__name__)


def evaluate_trace(trace: Trace, case: GoldenCase) -> dict:
    """同步硬规则评测。返回 {passed, metrics, failure_reason}。"""
    failures = []

    # 1. 状态检查
    status_ok = trace.status == case.expected_status
    if not status_ok:
        failures.append(f"状态不符：期望 {case.expected_status}，实际 {trace.status}")

    # 2. 工具调用检查
    actual_tools = [s.name for s in trace.spans if s.span_type == "tool"]
    expected_tools = case.expected_tools or []
    missing_tools = [t for t in expected_tools if t not in actual_tools]
    extra_tools = [t for t in actual_tools if t not in expected_tools] if expected_tools else []
    tool_ok = not missing_tools
    if not tool_ok:
        failures.append(f"缺少期望工具: {missing_tools}")

    # 3. 最终答案关键词检查
    answer_ok = True
    if case.expected_final_answer_contains:
        answer = (trace.final_answer or "").lower()
        missing_keywords = [k for k in case.expected_final_answer_contains if k.lower() not in answer]
        answer_ok = not missing_keywords
        if not answer_ok:
            failures.append(f"答案缺少关键词: {missing_keywords}")

    passed = status_ok and tool_ok and answer_ok

    return {
        "passed": passed,
        "metrics": {
            "status_match": status_ok,
            "tool_selection_accuracy": 1.0 if tool_ok else 0.0,
            "final_answer_match": answer_ok,
            "missing_tools": missing_tools,
            "extra_tools": extra_tools,
            "total_tokens": trace.total_tokens,
            "cost_usd": trace.total_cost_usd,
            "duration_ms": trace.duration_ms,
        },
        "failure_reason": "; ".join(failures) if failures else None,
    }


async def evaluate_trace_with_judge(trace: Trace, case: GoldenCase) -> dict:
    """硬规则 + LLM judge 异步评测。

    当 case.expected_judge_criteria 非空时，额外调 LLM judge 评分。
    judge 失败不影响硬规则 passed，只在 metrics 里标注 judge_failed=true。
    """
    base = evaluate_trace(trace, case)

    criteria = case.expected_judge_criteria or []
    if not criteria:
        base["metrics"]["judge_enabled"] = False
        return base

    # 构造被评估对象描述
    target = f"""
用户问题：{trace.user_query}
最终答案：{trace.final_answer or '(无)'}
状态：{trace.status}
调用工具：{[s.name for s in trace.spans if s.span_type == 'tool']}
""".strip()

    judge = get_llm_judge()
    judge_results = await judge.judge_batch(
        criteria=criteria,
        target_description=target,
        context=f"session_id={trace.session_id or '-'}",
    )

    # 汇总 judge：任一 criteria 不通过则整体 judge 不通过
    judge_passed_all = all(r["passed"] for r in judge_results)
    judge_scores = [r["score"] for r in judge_results]
    avg_score = sum(judge_scores) / len(judge_scores) if judge_scores else 0.0

    # judge 失败（from_llm=False）不阻塞硬规则 passed，但在 metrics 标注
    any_llm_failed = any(not r["from_llm"] for r in judge_results)

    # 最终 passed = 硬规则 passed AND judge passed
    # 但如果 judge 调用失败（any_llm_failed），不因为 judge 故障而判 fail
    final_passed = base["passed"] and (judge_passed_all or any_llm_failed)

    base["passed"] = final_passed
    base["metrics"].update({
        "judge_enabled": True,
        "judge_passed": judge_passed_all,
        "judge_avg_score": avg_score,
        "judge_any_llm_failed": any_llm_failed,
        "judge_details": judge_results,
    })

    if not judge_passed_all and not any_llm_failed:
        judge_failures = [
            f"[{r['name']}] {r['reasoning']}"
            for r in judge_results if not r["passed"]
        ]
        existing = base.get("failure_reason") or ""
        base["failure_reason"] = (existing + "; " if existing else "") + "judge: " + "; ".join(judge_failures)

    return base
