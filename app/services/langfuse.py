"""Langfuse connector（从主项目移植 + 扩展 trace 拉取）。

用途：
- 客户把 Langfuse public_key/secret_key 填到 tenant 配置里
- 后端定时或手动调 sync_from_langfuse()，把 Langfuse traces 同步进 QA 库
- 客户零代码改造，直接用现有 Langfuse 数据做 QA 评测

文档: https://langfuse.com/docs/api-reference
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_TIMEOUT = 15.0


class LangfuseClient:
    """Langfuse Public API 客户端（租户级凭证）。"""

    def __init__(self, host: str, public_key: str, secret_key: str) -> None:
        self.host = host.rstrip("/")
        self._client = httpx.Client(
            base_url=self.host,
            auth=(public_key, secret_key),
            timeout=_TIMEOUT,
        )

    def health(self) -> dict[str, Any]:
        try:
            resp = self._client.get("/api/public/health")
            resp.raise_for_status()
            return {"reachable": True, "detail": resp.json()}
        except Exception as e:
            return {"reachable": False, "detail": str(e)}

    def fetch_traces(
        self,
        *,
        days: int = 7,
        limit: int = 100,
        user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """拉最近 N 天的 traces。

        返回 Langfuse 原始 trace 对象列表。
        """
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=days)
        params: dict[str, Any] = {
            "fromTimestamp": start.isoformat(),
            "toTimestamp": end.isoformat(),
            "limit": limit,
        }
        if user_id:
            params["userId"] = user_id

        try:
            resp = self._client.get("/api/public/traces", params=params)
            resp.raise_for_status()
            data = resp.json()
            return data.get("data") or []
        except Exception as e:
            logger.warning(f"[Langfuse] fetch_traces 失败: {e}")
            return []

    def fetch_observations(self, *, trace_id: str) -> list[dict[str, Any]]:
        """拉某个 trace 的所有 observations（对应 QA 的 spans）。"""
        try:
            resp = self._client.get("/api/public/observations", params={"traceId": trace_id})
            resp.raise_for_status()
            data = resp.json()
            return data.get("data") or []
        except Exception as e:
            logger.warning(f"[Langfuse] fetch_observations 失败 trace={trace_id}: {e}")
            return []

    def close(self) -> None:
        self._client.close()


def map_langfuse_trace(lf_trace: dict[str, Any], lf_observations: list[dict[str, Any]]) -> dict[str, Any]:
    """把 Langfuse trace + observations 映射成 QA 的 Trace + spans 结构。

    返回 {trace_fields, spans} 字典，可直接喂给 SQLAlchemy 模型。
    """
    trace_fields = {
        "external_id": lf_trace.get("id", ""),
        "session_id": lf_trace.get("sessionId"),
        "user_query": lf_trace.get("input") or lf_trace.get("name") or "",
        "final_answer": lf_trace.get("output"),
        "status": "success" if lf_trace.get("status") == "SUCCESS" else "failure",
        "model": None,  # 从 observations 里找
        "total_tokens": lf_trace.get("totalTokens", 0),
        "total_cost_usd": lf_trace.get("totalCost", 0.0) or 0.0,
        "duration_ms": lf_trace.get("latency") or lf_trace.get("duration"),
    }

    spans = []
    for i, obs in enumerate(lf_observations):
        obs_type = obs.get("type", "")
        # Langfuse: OBSERVATION_TYPE=SPAN/GENERATION
        span_type = "llm" if obs_type == "GENERATION" else "tool"
        if obs_type == "SPAN":
            span_type = "thought"

        # 从 generation 里提取 model
        if span_type == "llm" and obs.get("model"):
            trace_fields["model"] = obs["model"]

        spans.append({
            "sequence": i,
            "span_type": span_type,
            "name": obs.get("name") or obs.get("model") or obs_type,
            "input": obs.get("input") or {},
            "output": obs.get("output"),
            "latency_ms": obs.get("latency"),
            "tokens": obs.get("totalTokens"),
            "error": obs.get("statusMessage") if obs.get("status") == "ERROR" else None,
        })

    return {"trace_fields": trace_fields, "spans": spans}
