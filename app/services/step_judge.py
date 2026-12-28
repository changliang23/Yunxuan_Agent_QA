"""Trajectory step-level LLM judge (P1-8).

Existing TrajectoryAnalyzer uses 7 rule-based diagnostics (tool success <70%,
redundancy, loops, ...). This layer upgrades to "review process quality":
run LLM step-judge over the whole trajectory, aligned with TRAJECT-Bench:
was the right tool chosen / were args sensible / was the order correct.

MVP: pack the whole trajectory into one text, single LLM call produces
per-step verdicts.
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


STEP_JUDGE_PROMPT = """You are reviewing an agent's step-by-step trajectory against the expected behavior.

[User query]
{query}

[Expected]
- tools expected: {expected_tools}

[Actual trajectory]
{trajectory_text}

For EACH step, judge:
1. tool_selection_correct: was the right tool chosen?
2. tool_args_correct: were the arguments sensible?
3. order_correct: was this step in the right order / dependency satisfied?

Output strict JSON: {{
  "steps": [
    {{"step": 1, "name": "...", "tool_selection_correct": true/false,
      "tool_args_correct": true/false, "order_correct": true/false, "issue": "..."}}
  ],
  "overall_goal_completion": true/false,
  "summary": "<=100 words"
}}
"""


def _trajectory_to_text(spans: list[dict]) -> str:
    """Convert a spans list into readable text."""
    lines = []
    for i, s in enumerate(spans, 1):
        name = s.get("name", "?")
        stype = s.get("span_type", "?")
        inp = s.get("input", {})
        out = s.get("output", {})
        err = " [ERROR]" if s.get("error") else ""
        lines.append(f"{i}. [{stype}] {name}{err}")
        if inp:
            lines.append(f"   input: {str(inp)[:200]}")
        if out:
            lines.append(f"   output: {str(out)[:200]}")
    return "\n".join(lines)


async def judge_trajectory(
    judge,
    query: str,
    expected_tools: list[str],
    spans: list[dict],
) -> dict[str, Any]:
    """Run step-level judge over a whole trajectory."""
    trajectory_text = _trajectory_to_text(spans)
    prompt = STEP_JUDGE_PROMPT.format(
        query=query,
        expected_tools=", ".join(expected_tools) or "(none)",
        trajectory_text=trajectory_text or "(no spans)",
    )
    result = await judge.judge(
        criterion="Review trajectory steps for tool selection, args, and order correctness.",
        target_description=prompt,
    )
    return {
        "from_llm": result.get("from_llm", False),
        "summary": result.get("reasoning", ""),
        "score": result.get("score", 0.0),
        "passed": result.get("passed", False),
    }
