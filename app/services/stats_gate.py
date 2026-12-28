"""Statistical gate (P0-3): separate flaky/noise from real regression.

Problem: a single eval run treats flaky cases as real regressions, causing CI
red-alert fatigue. 2026 industrial practice: run each case N times on a PR
(4x) and nightly (10x); use a paired test to decide whether a drop is real.

Method:
- Run each case N times (default 4)
- pass^k: case counts as passing only if >=k of N runs pass
- Baseline comparison: if baseline pass_rate=1.0 and current < k/N, it is a
  real regression
- Paired binomial test: is current pass_rate significantly below baseline?
  (not significant -> noise, let it pass)

Reuses flaky.py primitives; this module is the gate decision layer on top.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from statistics import mean
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class CaseMultiRun:
    """Multi-run results for one case."""
    slug: str
    results: list[bool] = field(default_factory=list)

    @property
    def pass_rate(self) -> float:
        return mean([1.0 if r else 0.0 for r in self.results]) if self.results else 0.0

    @property
    def runs(self) -> int:
        return len(self.results)


@dataclass
class StatsGateDecision:
    """Per-case gate decision."""
    slug: str
    current_pass_rate: float
    baseline_pass_rate: float | None
    runs: int
    verdict: str = "flat"   # "regression" / "noise" / "improved" / "flat"
    significant: bool = False
    detail: str = ""


def _binomial_test_significant(current: float, baseline: float, n: int, alpha: float = 0.05) -> bool:
    """Paired binomial test: is current pass_rate significantly below baseline?

    MVP: normal approximation when n is large. When n is small, use the strict
    rule: baseline=1.0 and current<1.0 -> flag as significant regression
    (nightly baseline all-green, any new failure matters).
    """
    if baseline >= 0.999:
        return current < 0.999
    if n < 2:
        return False
    p0 = baseline
    se = math.sqrt(p0 * (1 - p0) / n) if n > 0 else 0
    if se < 1e-9:
        return False
    z = (current - p0) / se
    return z < -1.96  # one-sided alpha=0.05


def decide_case(
    slug: str,
    current_results: list[bool],
    baseline_pass_rate: float | None,
    k: int | None = None,
) -> StatsGateDecision:
    """Statistical gate decision for one case.

    Args:
        slug: case identifier
        current_results: pass/fail list across N runs this time
        baseline_pass_rate: baseline pass_rate (None = no baseline, use pass^k)
        k: minimum passes required (None = ceil(0.75*N))
    """
    cr = CaseMultiRun(slug=slug, results=current_results)
    n = cr.runs
    if k is None:
        k = max(1, int(-(-n * 0.75 // 1)))  # ceil(0.75*n)
    current_rate = cr.pass_rate

    d = StatsGateDecision(
        slug=slug,
        current_pass_rate=round(current_rate, 3),
        baseline_pass_rate=baseline_pass_rate,
        runs=n,
    )

    passed_count = sum(1 for r in current_results if r)
    passed_k = passed_count >= k

    if baseline_pass_rate is None:
        d.verdict = "flat" if passed_k else "regression"
        d.significant = not passed_k
        d.detail = f"no baseline, pass^k: {passed_count}/{n} (need >={k})"
        return d

    if current_rate > baseline_pass_rate + 0.05:
        d.verdict = "improved"
        d.significant = False
        d.detail = f"improved {baseline_pass_rate:.0%}->{current_rate:.0%}"
        return d

    if current_rate < baseline_pass_rate - 0.05:
        sig = _binomial_test_significant(current_rate, baseline_pass_rate, n)
        d.significant = sig
        d.verdict = "regression" if sig else "noise"
        d.detail = (
            f"dropped {baseline_pass_rate:.0%}->{current_rate:.0%}, "
            f"{'significant' if sig else 'not significant (noise)'}, n={n}"
        )
        return d

    d.verdict = "flat"
    d.detail = f"flat {baseline_pass_rate:.0%}~{current_rate:.0%}"
    return d


def aggregate_gate(decisions: list[StatsGateDecision]) -> dict[str, Any]:
    """Aggregate per-case decisions into a go/no-go gate."""
    regressions = [d for d in decisions if d.verdict == "regression"]
    noises = [d for d in decisions if d.verdict == "noise"]
    go = len(regressions) == 0
    return {
        "go": go,
        "exit_code": 0 if go else 1,
        "total_cases": len(decisions),
        "regressions": [{"slug": d.slug, "detail": d.detail} for d in regressions],
        "noise_ignored": [{"slug": d.slug, "detail": d.detail} for d in noises],
        "regression_count": len(regressions),
        "noise_count": len(noises),
    }
