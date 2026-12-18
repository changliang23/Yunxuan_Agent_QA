"""多模型对比可视化 —— 同一组 golden case 在不同模型上跑的横向对比。

输入：每个模型跑完之后，收集一组 per-case 结果（pass/fail/latency/cost）。
输出：横向对比表 + Fisher 精确显著性检验 + 推荐模型。

纯函数实现，无 IO 依赖。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ModelResult:
    """单个模型在一组 golden case 上的汇总结果。"""
    model_name: str
    total_cases: int = 0
    passed_cases: int = 0
    avg_latency_ms: float = 0.0
    avg_cost_usd: float = 0.0
    per_case: list[bool] = field(default_factory=list)  # 每个 case 是否通过


@dataclass
class ModelComparison:
    """两个模型的对比结果。"""
    model_a: str
    model_b: str
    a_pass_rate: float
    b_pass_rate: float
    pass_rate_diff: float  # a - b
    fisher_p_value: float  # 双侧 Fisher 精确检验
    significant: bool  # p < 0.05
    winner: str  # "a" / "b" / "tie"


# ============================================================
#  Fisher 精确检验（2x2 列联表，双侧）
# ============================================================

def _fisher_exact_2x2(a: int, b: int, c: int, d: int) -> float:
    """双侧 Fisher 精确检验。

    列联表：
        pass  fail
    A   a     b
    B   c     d
    """
    n = a + b + c + d
    if n == 0:
        return 1.0

    def log_hypergeometric(k: int, row1: int, col1: int, total: int) -> float:
        """log P(X=k) = log C(col1, k) + log C(n-col1, row1-k) - log C(n, row1)"""
        # 使用 Stirling 或直接 math.comb 的 log
        from math import lgamma
        return (
            lgamma(col1 + 1) - lgamma(k + 1) - lgamma(col1 - k + 1)
            + lgamma(total - col1 + 1) - lgamma(row1 - k + 1) - lgamma(total - col1 - row1 + k + 1)
            - (lgamma(total + 1) - lgamma(row1 + 1) - lgamma(total - row1 + 1))
        )

    row1 = a + b  # 模型 A 总数
    col1 = a + c  # pass 总数
    observed_logp = log_hypergeometric(a, row1, col1, n)

    # 枚举所有可能的 k 值，累加概率 <= observed 的
    lo = max(0, row1 - (n - col1))
    hi = min(row1, col1)
    p_value = 0.0
    for k in range(lo, hi + 1):
        logp = log_hypergeometric(k, row1, col1, n)
        if logp <= observed_logp + 1e-9:  # 浮点容差
            p_value += math.exp(logp)
    return min(1.0, p_value)


def compare_two_models(a: ModelResult, b: ModelResult, alpha: float = 0.05) -> ModelComparison:
    """对比两个模型。"""
    a_rate = a.passed_cases / a.total_cases if a.total_cases else 0.0
    b_rate = b.passed_cases / b.total_cases if b.total_cases else 0.0

    # 用 per_case 重构 2x2 列联表（同一批 case 才准确）
    # 简化：用汇总数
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
    """综合打分排序（pass_rate 为主，cost/latency 扣分）。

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
    """所有模型两两对比。"""
    comparisons = []
    for i, a in enumerate(results):
        for b in results[i + 1:]:
            comparisons.append(compare_two_models(a, b))
    return comparisons
