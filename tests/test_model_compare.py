"""Multi-model comparison unit tests."""
from __future__ import annotations

from app.services.model_compare import (
    ModelResult,
    _fisher_exact_2x2,
    build_comparison_matrix,
    compare_two_models,
    rank_models,
)


def test_fisher_no_difference():
    # 50 pass / 50 fail is identical across the two models
    p = _fisher_exact_2x2(50, 50, 50, 50)
    assert p > 0.05  # Not significant


def test_fisher_obvious_difference():
    # 90 vs 60 pass: the difference is significant
    p = _fisher_exact_2x2(90, 10, 60, 40)
    assert p < 0.05


def test_fisher_small_sample():
    # Small sample
    p = _fisher_exact_2x2(5, 5, 5, 5)
    assert 0.0 < p <= 1.0


def test_compare_two_models_tie():
    a = ModelResult(model_name="gpt-4o", total_cases=100, passed_cases=80)
    b = ModelResult(model_name="claude", total_cases=100, passed_cases=79)
    cmp = compare_two_models(a, b)
    assert cmp.model_a == "gpt-4o"
    assert cmp.model_b == "claude"
    assert abs(cmp.a_pass_rate - 0.8) < 0.01


def test_compare_two_models_winner_a():
    a = ModelResult(model_name="A", total_cases=100, passed_cases=95)
    b = ModelResult(model_name="B", total_cases=100, passed_cases=70)
    cmp = compare_two_models(a, b)
    assert cmp.winner == "a"
    assert cmp.significant is True


def test_rank_models_order():
    results = [
        ModelResult(model_name="slow-cheap", total_cases=100, passed_cases=80,
                    avg_latency_ms=5000, avg_cost_usd=0.001),
        ModelResult(model_name="fast-expensive", total_cases=100, passed_cases=90,
                    avg_latency_ms=200, avg_cost_usd=0.05),
        ModelResult(model_name="balanced", total_cases=100, passed_cases=85,
                    avg_latency_ms=800, avg_cost_usd=0.01),
    ]
    ranked = rank_models(results)
    assert ranked[0]["rank"] == 1
    # The top-ranked entry should have the highest composite score
    scores = [r["score"] for r in ranked]
    assert scores == sorted(scores, reverse=True)


def test_rank_empty():
    assert rank_models([]) == []


def test_build_comparison_matrix():
    results = [
        ModelResult(model_name="A", total_cases=100, passed_cases=90),
        ModelResult(model_name="B", total_cases=100, passed_cases=80),
        ModelResult(model_name="C", total_cases=100, passed_cases=70),
    ]
    comparisons = build_comparison_matrix(results)
    assert len(comparisons) == 3  # C(3,2)
    pairs = {(c.model_a, c.model_b) for c in comparisons}
    assert ("A", "B") in pairs
    assert ("A", "C") in pairs
    assert ("B", "C") in pairs
