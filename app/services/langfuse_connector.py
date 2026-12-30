"""Langfuse connector: pull the most recent N traces from Langfuse with zero migration cost.

Most AI teams already use Langfuse. This connector lets them ingest data directly
from Langfuse into our gate system without changing their reporting code.

Langfuse API: GET /api/public/traces?limit=N&page=0
Auth: Basic Auth (public_key:secret_key)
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
    """Pull the most recent N traces from Langfuse.

    Returns a normalized format: [{external_id, user_query, final_answer, status, model, spans}]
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
        # Langfuse trace -> our format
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

    logger.info("pulled %d traces from Langfuse", len(traces))
    return traces
