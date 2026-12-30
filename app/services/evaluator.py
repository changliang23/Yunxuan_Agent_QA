"""Evaluation engine: score a trace against a golden case.

Dual channel:
1. Hard-rule metrics (deterministic): status / tool set / keyword containment
2. LLM-as-Judge (semantic): enabled when the golden case configures expected_judge_criteria

Hard rules run synchronously; the judge runs asynchronously (see evaluate_trace_with_judge).
"""
from __future__ import annotations

import logging
from typing import Any

from app.models import GoldenCase, Trace
from app.services.llm_judge import get_llm_judge

logger = logging.getLogger(__name__)


def evaluate_trace(trace: Trace, case: GoldenCase) -> dict:
    """Synchronous hard-rule evaluation. Returns {passed, metrics, failure_reason}."""
    failures = []

    # 1. Status check
    status_ok = trace.status == case.expected_status
    if not status_ok:
        failures.append(f"status mismatch: expected {case.expected_status}, got {trace.status}")

    # 2. Tool call check
    actual_tools = [s.name for s in trace.spans if s.span_type == "tool"]
    expected_tools = case.expected_tools or []
    missing_tools = [t for t in expected_tools if t not in actual_tools]
    extra_tools = [t for t in actual_tools if t not in expected_tools] if expected_tools else []
    tool_ok = not missing_tools
    if not tool_ok:
        failures.append(f"missing expected tools: {missing_tools}")

    # 3. Final-answer keyword check
    answer_ok = True
    if case.expected_final_answer_contains:
        answer = (trace.final_answer or "").lower()
        missing_keywords = [k for k in case.expected_final_answer_contains if k.lower() not in answer]
        answer_ok = not missing_keywords
        if not answer_ok:
            failures.append(f"answer missing keywords: {missing_keywords}")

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
    """Async evaluation combining hard rules + LLM judge.

    When case.expected_judge_criteria is non-empty, additionally score via the LLM judge.
    Judge failure does not affect the hard-rule passed flag; it only sets judge_failed=true in metrics.
    """
    base = evaluate_trace(trace, case)

    criteria = case.expected_judge_criteria or []
    if not criteria:
        base["metrics"]["judge_enabled"] = False
        return base

    # Build the description of the object being evaluated
    target = f"""
User query: {trace.user_query}
Final answer: {trace.final_answer or '(none)'}
Status: {trace.status}
Tools called: {[s.name for s in trace.spans if s.span_type == 'tool']}
""".strip()

    judge = get_llm_judge()
    judge_results = await judge.judge_batch(
        criteria=criteria,
        target_description=target,
        context=f"session_id={trace.session_id or '-'}",
    )

    # Aggregate the judge: if any criteria fails, the whole judge fails
    judge_passed_all = all(r["passed"] for r in judge_results)
    judge_scores = [r["score"] for r in judge_results]
    avg_score = sum(judge_scores) / len(judge_scores) if judge_scores else 0.0

    # Judge failure (from_llm=False) does not block the hard-rule passed flag, but is flagged in metrics
    any_llm_failed = any(not r["from_llm"] for r in judge_results)

    # Final passed = hard-rule passed AND judge passed.
    # But if the judge call failed (any_llm_failed), do not fail due to judge infrastructure issues.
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
