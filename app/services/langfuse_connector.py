"""Langfuse connector：从 Langfuse 拉最近 N 条 trace，零迁移成本导入。

大多数 AI 团队已经在用 Langfuse。这个 connector 让他们不用改代码上报，
直接从 Langfuse 读数据到我们的门禁系统。

Langfuse API: GET /api/public/traces?limit=N&page=0
认证: Basic Auth (public_key:secret_key)
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


async def fetch_traces_from_langfuse(
    public_key: str,
    secret_key: str,
    host: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """从 Langfuse 拉最近 N 条 trace。

    返回标准化格式: [{external_id, user_query, final_answer, status, model, spans}]
    """
    host = (host or settings.langfuse_host).rstrip("/")
    url = f"{host}/api/public/traces"

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(
            url,
            params={"limit": limit, "page": 0},
            auth=(public_key, secret_key),
        )
        resp.raise_for_status()
        data = resp.json()

    traces = []
    for t in data.get("data", []):
        # Langfuse trace -> 我们的格式
        spans = []
        for obs in t.get("observations", []):
            span_type = "tool" if obs.get("type") == "SPAN" else "llm"
            spans.append({
                "sequence": len(spans),
                "span_type": span_type,
                "name": obs.get("name", "unknown"),
                "input": obs.get("input", {}),
                "output": obs.get("output", {}),
                "latency_ms": obs.get("latency"),
                "tokens": obs.get("tokens"),
                "error": obs.get("statusMessage"),
            })

        traces.append({
            "external_id": t.get("id"),
            "user_query": t.get("input", {}).get("query", t.get("name", "")),
            "final_answer": t.get("output", {}).get("response", ""),
            "status": "success" if t.get("status") == "DEFAULT" else "failure",
            "model": t.get("model"),
            "total_tokens": t.get("totalTokens", 0),
            "total_cost_usd": t.get("totalCost", 0),
            "duration_ms": t.get("latency"),
            "spans": spans,
        })

    logger.info("从 Langfuse 拉了 %d 条 trace", len(traces))
    return traces
