"""Multi-model comparison visualization -- horizontal comparison of the same golden-case batch across models.

Input: after each model runs, collect per-case results (pass/fail/latency/cost).
Output: a horizontal comparison table + Fisher exact significance test + recommended model.

Pure-function implementation, no IO dependencies.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ModelResult:
    """Aggregated result of a single model over a batch of golden cases."""
    model_name: str
    total_cases: int = 0
    passed_cases: int = 0
    avg_latency_ms: float = 0.0
    avg_cost_usd: float = 0.0
    per_case: list[bool] = field(default_factory=list)  # Whether each case passed


@dataclass
class ModelComparison:
    """Comparison result between two models."""
    model_a: str
    model_b: str
    a_pass_rate: float
    b_pass_rate: float
    pass_rate_diff: float  # a - b
    fisher_p_value: float  # Two-sided Fisher exact test
    significant: bool  # p < 0.05
    winner: str  # "a" / "b" / "tie"


# ============================================================
#  Fisher exact test (2x2 contingency table, two-sided)
# ============================================================

def _fisher_exact_2x2(a: int, b: int, c: int, d: int) -> float:
    """Two-sided Fisher exact test.

    Contingency table:
        pass  fail
    A   a     b
    B   c     d
    """
    n = a + b + c + d
    if n == 0:
        return 1.0

    def log_hypergeometric(k: int, row1: int, col1: int, total: int) -> float:
        """log P(X=k) = log C(col1, k) + log C(n-col1, row1-k) - log C(n, row1)"""
        # Use Stirling's approximation or the log of math.comb directly
        from math import lgamma
        return (
            lgamma(col1 + 1) - lgamma(k + 1) - lgamma(col1 - k + 1)
            + lgamma(total - col1 + 1) - lgamma(row1 - k + 1) - lgamma(total - col1 - row1 + k + 1)
            - (lgamma(total + 1) - lgamma(row1 + 1) - lgamma(total - row1 + 1))
        )

    row1 = a + b  # Total for model A
    col1 = a + c  # Total pass count
    observed_logp = log_hypergeometric(a, row1, col1, n)

    # Enumerate all possible k values; accumulate probabilities <= observed
    lo = max(0, row1 - (n - col1))
    hi = min(row1, col1)
    p_value = 0.0
    for k in range(lo, hi + 1):
        logp = log_hypergeometric(k, row1, col1, n)
        if logp <= observed_logp + 1e-9:  # Floating-point tolerance
            p_value += math.exp(logp)
    return min(1.0, p_value)


def compare_two_models(a: ModelResult, b: ModelResult, alpha: float = 0.05) -> ModelComparison:
    """Compare two models."""
    a_rate = a.passed_cases / a.total_cases if a.total_cases else 0.0
    b_rate = b.passed_cases / b.total_cases if b.total_cases else 0.0

    # Rebuild the 2x2 contingency table from per_case (accurate only for the same batch of cases)
    # Simplified: use the aggregate counts
    table_a_pass = a.passed_cases
    table_a_fail = a.total_cases - a.passed_cases
    table_b_pass = b.passed_cases
    table_b_fail = b.total_cases - b.passed_cases

    p = _fisher_exact_2x2(table_a_pass, table_a_fail, table_b_pass, table_b_fail)

    diff = a_rate - b_rate
    if p >= alpha:
        winner = "tie"
    elif a_rate > b_rate:
        winner = "a"
    else:
        winner = "b"

    return ModelComparison(
        model_a=a.model_name,
        model_b=b.model_name,
        a_pass_rate=a_rate,
        b_pass_rate=b_rate,
        pass_rate_diff=diff,
        fisher_p_value=p,
        significant=p < alpha,
        winner=winner,
    )


def rank_models(
    results: list[ModelResult],
    *,
    cost_weight: float = 0.2,
    latency_weight: float = 0.1,
) -> list[dict[str, Any]]:
    """Composite scoring and ranking (pass_rate dominates; cost/latency are penalty factors).

    score = pass_rate * (1 - cost_weight - latency_weight)
            - cost_weight * normalized_cost
            - latency_weight * normalized_latency
    """
    if not results:
        return []

    max_cost = max((r.avg_cost_usd for r in results), default=1.0) or 1.0
    max_latency = max((r.avg_latency_ms for r in results), default=1.0) or 1.0

    ranked = []
    for r in results:
        pass_rate = r.passed_cases / r.total_cases if r.total_cases else 0.0
        norm_cost = r.avg_cost_usd / max_cost
        norm_latency = r.avg_latency_ms / max_latency
        score = (
            pass_rate * (1 - cost_weight - latency_weight)
            - cost_weight * norm_cost
            - latency_weight * norm_latency
        )
        ranked.append({
            "model_name": r.model_name,
            "pass_rate": round(pass_rate, 4),
            "avg_latency_ms": round(r.avg_latency_ms, 2),
            "avg_cost_usd": round(r.avg_cost_usd, 6),
            "score": round(score, 4),
        })

    ranked.sort(key=lambda x: x["score"], reverse=True)
    for i, item in enumerate(ranked):
        item["rank"] = i + 1
    return ranked


def build_comparison_matrix(results: list[ModelResult]) -> list[ModelComparison]:
    """Compare every pair of models."""
    comparisons = []
    for i, a in enumerate(results):
        for b in results[i + 1:]:
            comparisons.append(compare_two_models(a, b))
    return comparisons
