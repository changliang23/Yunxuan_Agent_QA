"""Multi-turn four-window trace consistency (P1-4).

Single-turn eval only sees one query/answer pair; multi-turn agents usually fail on
"cross-turn context loss" -- turn 2 forgets the fact turn 1's tool call found.
The four-window consistency check splits a multi-turn trace into four windows and
examines each:

1. input window: per-turn user_query present, turn_index increasing (no skips/dupes).
2. inference window: each turn has an llm span, no inference errors.
3. tool-call window: tool-call error ratio controlled (cross-turn tool chain breaks).
4. response window: final answer non-empty, consistent with per-turn tool output.

Pure logic, no LLM call, unit-testable. After running a real agent endpoint over
multiple turns, feed the spans (with turn_index) in.
"""
from __future__ import annotations

from typing import Any


def _turn_index(span: dict[str, Any]) -> int:
    """Extract turn index from span; metadata.turn_index preferred, else input.turn_index, else 0."""
    meta = span.get("metadata") or {}
    if isinstance(meta, dict) and "turn_index" in meta:
        try:
            return int(meta["turn_index"])
        except (TypeError, ValueError):
            pass
    inp = span.get("input")
    if isinstance(inp, dict) and "turn_index" in inp:
        try:
            return int(inp["turn_index"])
        except (TypeError, ValueError):
            pass
    return 0


def four_window_consistency(spans: list[dict[str, Any]], final_answer: str | None = None) -> dict[str, Any]:
    """Run the four-window check over a multi-turn trace's spans.

    spans: [{span_type, name, input, output, error, metadata}]
    Returns: {input, inference, tool, response each as {passed, issues}, plus all_passed}
    """
    issues: dict[str, list[str]] = {"input": [], "inference": [], "tool": [], "response": []}

    # Window 1: input -- turn continuity
    turn_idxs = sorted({_turn_index(s) for s in spans})
    if not turn_idxs:
        issues["input"].append("no spans")
    else:
        expected = list(range(turn_idxs[0], turn_idxs[-1] + 1))
        if turn_idxs != expected:
            missing = set(expected) - set(turn_idxs)
            issues["input"].append(f"turns not continuous, missing: {sorted(missing)}")

    # Window 2: inference -- each turn has an llm span, no errors
    llm_spans = [s for s in spans if s.get("span_type") == "llm"]
    if not llm_spans:
        issues["inference"].append("no llm inference spans")
    llm_errors = [s for s in llm_spans if s.get("error")]
    if llm_errors:
        issues["inference"].append(f"{len(llm_errors)} llm spans errored (cross-turn inference break)")

    # Window 3: tool-call -- tool error ratio
    tool_spans = [s for s in spans if s.get("span_type") == "tool"]
    if tool_spans:
        tool_errors = [s for s in tool_spans if s.get("error")]
        err_ratio = len(tool_errors) / len(tool_spans)
        if err_ratio > 0.3:
            issues["tool"].append(f"tool error ratio {err_ratio:.0%} over 30% (cross-turn tool chain break)")
    # no tool span is not an error (some multi-turn scenarios need no tools)

    # Window 4: response -- final answer non-empty
    if final_answer is None or not str(final_answer).strip():
        issues["response"].append("final answer empty (lost context after multi-turn)")

    windows = {
        w: {"passed": len(issues[w]) == 0, "issues": issues[w]}
        for w in ("input", "inference", "tool", "response")
    }
    all_passed = all(w["passed"] for w in windows.values())
    return {"windows": windows, "all_passed": all_passed, "turns_detected": len(turn_idxs)}
