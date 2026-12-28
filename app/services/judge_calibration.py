"""Judge calibration toolkit (P0-1, 2026 industry trend).

Problem: 2026 research shows LLM judges flip 11-14% of pairwise decisions when
re-run on the same pair (up to 65% on single worst cases), dominated by length
bias. A sizeable chunk of real-world judge disagreement is noise, not signal.

Three pieces:
1. Swap pairwise: run A-then-B, then B-then-A on the same pair. If the two
   verdicts disagree -> mark flipped, verdict untrustworthy.
2. Explicit tie option: judge prompt allows "tie" instead of forcing a pick.
3. Flip-rate dashboard: accumulate every pairwise run, aggregate flip rate
   grouped by judge model / criterion.

Design: does not replace LLMJudge. Wraps it for pairwise comparison only;
existing pointwise scoring is untouched.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


# Pairwise judge prompt with explicit tie option, position-neutral.
PAIRWISE_JUDGE_PROMPT = """You are a strict AI quality judge comparing two responses to the same query.

[Query]
{query}

[Response A]
{a}

[Response B]
{b}

[Criterion]
{criterion}

Decide which response is better on the criterion. You MUST allow ties:
- If A is clearly better -> "A"
- If B is clearly better -> "B"
- If they are roughly equal (within noise) -> "tie"

Output strict JSON: {
  "winner": "A" | "B" | "tie",
  "confidence": 0.0~1.0,
  "reasoning": "<=80 words"
}
"""


@dataclass
class PairwiseResult:
    """Full result of one pairwise run (including the swap control)."""
    query: str
    response_a: str
    response_b: str
    criterion: str
    # First run: A shown first
    first_winner: str = ""   # "A" / "B" / "tie"
    first_confidence: float = 0.0
    first_reasoning: str = ""
    # Second run: B shown first (swap)
    second_winner: str = ""
    second_confidence: float = 0.0
    second_reasoning: str = ""
    # Derived
    flipped: bool = False
    agreed_winner: str = ""   # both agree, or "disputed"
    trustworthy: bool = True

    def derive(self) -> None:
        """Derive flip / agreement from the two raw verdicts."""
        self.flipped = self.first_winner != self.second_winner
        if not self.flipped:
            self.agreed_winner = self.first_winner
        else:
            self.agreed_winner = "disputed"
        self.trustworthy = not self.flipped


@dataclass
class FlipRateDashboard:
    """Aggregated flip-rate dashboard."""
    total_pairs: int = 0
    flipped_pairs: int = 0
    tie_pairs: int = 0
    a_wins: int = 0
    b_wins: int = 0
    disputed: int = 0
    per_criterion: dict[str, dict[str, int]] = field(default_factory=dict)

    @property
    def flip_rate(self) -> float:
        return round(self.flipped_pairs / self.total_pairs, 3) if self.total_pairs else 0.0

    def add(self, r: PairwiseResult) -> None:
        self.total_pairs += 1
        if r.flipped:
            self.flipped_pairs += 1
            self.disputed += 1
        elif r.agreed_winner == "tie":
            self.tie_pairs += 1
        elif r.agreed_winner == "A":
            self.a_wins += 1
        elif r.agreed_winner == "B":
            self.b_wins += 1
        slot = self.per_criterion.setdefault(r.criterion[:40], {"total": 0, "flipped": 0})
        slot["total"] += 1
        if r.flipped:
            slot["flipped"] += 1

    def summary(self) -> dict[str, Any]:
        return {
            "total_pairs": self.total_pairs,
            "flip_rate": self.flip_rate,
            "flipped_pairs": self.flipped_pairs,
            "tie_pairs": self.tie_pairs,
            "a_wins": self.a_wins,
            "b_wins": self.b_wins,
            "disputed": self.disputed,
            "per_criterion": self.per_criterion,
            "health": "ok" if self.flip_rate < 0.15 else ("warning" if self.flip_rate < 0.30 else "bad"),
        }


async def _run_one_pair(
    judge,
    query: str,
    a: str,
    b: str,
    criterion: str,
    label_a: str = "A",
    label_b: str = "B",
) -> dict[str, Any]:
    """Run a single pairwise comparison (internal). label_a/label_b control order."""
    prompt = PAIRWISE_JUDGE_PROMPT.format(query=query, a=a, b=b, criterion=criterion)
    result = await judge.judge(
        criterion="Output JSON with winner (A|B|tie), confidence, reasoning.",
        target_description=prompt,
    )
    text = result.get("reasoning", "") + " " + str(result)
    winner = "tie"
    m = re.search(r'"winner"\s*:\s*"([ABtie]+)"', text)
    if m:
        winner = m.group(1)
    elif label_a in text and label_b not in text:
        winner = label_a
    elif label_b in text and label_a not in text:
        winner = label_b
    return {
        "winner": winner,
        "confidence": result.get("score", 0.5),
        "reasoning": result.get("reasoning", ""),
    }


async def run_swap_pairwise(
    judge,
    query: str,
    response_a: str,
    response_b: str,
    criterion: str,
) -> PairwiseResult:
    """Run a full swap pairwise comparison (two runs, order swapped)."""
    r = PairwiseResult(
        query=query, response_a=response_a, response_b=response_b, criterion=criterion,
    )
    first = await _run_one_pair(judge, query, response_a, response_b, criterion, "A", "B")
    r.first_winner = first["winner"]
    r.first_confidence = first["confidence"]
    r.first_reasoning = first["reasoning"]
    # Second run: B shown first. Swap positions means labels must be flipped back.
    second = await _run_one_pair(judge, query, response_b, response_a, criterion, "B", "A")
    swapped_winner = {"A": "B", "B": "A", "tie": "tie"}.get(second["winner"], second["winner"])
    r.second_winner = swapped_winner
    r.second_confidence = second["confidence"]
    r.second_reasoning = second["reasoning"]
    r.derive()
    return r
