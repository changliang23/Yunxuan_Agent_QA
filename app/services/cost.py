"""LLM 成本估算（从主项目 cost_guard.py 移植价格表部分）。

用途：
- trace 上报时如果没带 cost_usd，用模型价格表估算
- gate 端点用 avg_cost_usd 做阈值判定
- 报表展示每条 trace 的真实成本

价格表是 2026 公开定价快照，未知模型按 gpt-4o-mini 保守兜底。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ModelPrice:
    """单模型单价（每百万 tokens，单位：美元）。"""
    input_per_million: float
    output_per_million: float
    display_name: str = ""

    def estimate(self, prompt_tokens: int, completion_tokens: int) -> float:
        return (
            prompt_tokens / 1_000_000 * self.input_per_million
            + completion_tokens / 1_000_000 * self.output_per_million
        )


# 模型价格表（2026 公开定价快照）
PRICE_TABLE: dict[str, ModelPrice] = {
    # 便宜档（小模型）
    "gpt-4o-mini": ModelPrice(0.15, 0.60, "GPT-4o mini"),
    "doubao-1.5-lite-32k": ModelPrice(0.04, 0.12, "Doubao 1.5 Lite"),
    "doubao-seed-1.6-flash": ModelPrice(0.04, 0.12, "Doubao Seed Flash"),
    "claude-haiku-4-5": ModelPrice(0.80, 4.00, "Claude Haiku 4.5"),
    # 中等档
    "gpt-4o": ModelPrice(2.50, 10.00, "GPT-4o"),
    "doubao-1.5-pro-32k": ModelPrice(0.70, 1.80, "Doubao 1.5 Pro"),
    "doubao-seed-1.6": ModelPrice(0.70, 1.80, "Doubao Seed 1.6"),
    "claude-sonnet-5": ModelPrice(3.00, 15.00, "Claude Sonnet 5"),
    # 高档（大模型）
    "claude-opus-5": ModelPrice(15.00, 75.00, "Claude Opus 5"),
    "gpt-4.1": ModelPrice(8.00, 32.00, "GPT-4.1"),
}


def get_price(model_name: str) -> Optional[ModelPrice]:
    """查模型单价。双向子串匹配，选最长匹配。"""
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
    """估算一次 LLM 调用成本（美元）。未知模型按 gpt-4o-mini 兜底。"""
    price = get_price(model_name)
    if price is None:
        price = PRICE_TABLE["gpt-4o-mini"]
    return price.estimate(prompt_tokens, completion_tokens)
