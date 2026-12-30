"""LLM cost estimation (price-table portion ported from the main project's cost_guard.py).

Purpose:
- When a trace is reported without cost_usd, estimate it from the model price table
- The gate endpoint uses avg_cost_usd for threshold checks
- Reports show the real cost of each trace

The price table is a 2026 public pricing snapshot; unknown models fall back conservatively to gpt-4o-mini.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ModelPrice:
    """Per-model unit price (per million tokens, in USD)."""
    input_per_million: float
    output_per_million: float
    display_name: str = ""

    def estimate(self, prompt_tokens: int, completion_tokens: int) -> float:
        return (
            prompt_tokens / 1_000_000 * self.input_per_million
            + completion_tokens / 1_000_000 * self.output_per_million
        )


# Model price table (2026 public pricing snapshot)
PRICE_TABLE: dict[str, ModelPrice] = {
    # Budget tier (small models)
    "gpt-4o-mini": ModelPrice(0.15, 0.60, "GPT-4o mini"),
    "doubao-1.5-lite-32k": ModelPrice(0.04, 0.12, "Doubao 1.5 Lite"),
    "doubao-seed-1.6-flash": ModelPrice(0.04, 0.12, "Doubao Seed Flash"),
    "claude-haiku-4-5": ModelPrice(0.80, 4.00, "Claude Haiku 4.5"),
    # Mid tier
    "gpt-4o": ModelPrice(2.50, 10.00, "GPT-4o"),
    "doubao-1.5-pro-32k": ModelPrice(0.70, 1.80, "Doubao 1.5 Pro"),
    "doubao-seed-1.6": ModelPrice(0.70, 1.80, "Doubao Seed 1.6"),
    "claude-sonnet-5": ModelPrice(3.00, 15.00, "Claude Sonnet 5"),
    # Premium tier (large models)
    "claude-opus-5": ModelPrice(15.00, 75.00, "Claude Opus 5"),
    "gpt-4.1": ModelPrice(8.00, 32.00, "GPT-4.1"),
}


def get_price(model_name: str) -> Optional[ModelPrice]:
    """Look up a model's unit price. Bidirectional substring match, longest match wins."""
    if not model_name:
        return None
    if model_name in PRICE_TABLE:
        return PRICE_TABLE[model_name]
    lowered = model_name.lower()
    best: Optional[ModelPrice] = None
    best_len = 0
    for known, price in PRICE_TABLE.items():
        k = known.lower()
        if k in lowered or lowered in k:
            if len(k) > best_len:
                best = price
                best_len = len(k)
    return best


def estimate_cost(model_name: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Estimate the cost (in USD) of one LLM call. Unknown models fall back to gpt-4o-mini."""
    price = get_price(model_name)
    if price is None:
        price = PRICE_TABLE["gpt-4o-mini"]
    return price.estimate(prompt_tokens, completion_tokens)
