"""yunxuan-qa: the official Python client for the Yunxuan Agent QA platform.

Report your agent execution traces to the QA platform in three lines:

    from yunxuan_qa import QAClient

    qa = QAClient(api_key="sk-...", base_url="http://localhost:8765")
    qa.trace(
        user_query="How is the weather in Beijing?",
        final_answer="Beijing sunny tomorrow, 25C",
        spans=[
            {"span_type": "tool", "name": "weather", "input": {"city": "Beijing"}},
        ],
    )

Zero dependencies: only the standard library urllib; does not pull httpx/requests
into your project.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any


class QAClient:
    """Client for the QA platform.

    Args:
        api_key: the platform-issued API key (Bearer token).
        base_url: platform URL; defaults to http://localhost:8765.
        timeout: per-request timeout in seconds; defaults to 10.
    """

    def __init__(
        self,
        api_key: str,
        base_url: str = "http://localhost:8765",
        timeout: float = 10.0,
    ):
        if not api_key:
            raise ValueError("api_key must not be empty")
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def trace(
        self,
        user_query: str,
        final_answer: str = "",
        spans: list[dict[str, Any]] | None = None,
        external_id: str | None = None,
        session_id: str | None = None,
        status: str = "success",
        model: str | None = None,
        total_tokens: int = 0,
        total_cost_usd: float = 0.0,
        duration_ms: int | None = None,
    ) -> dict:
        """Report a complete trace.

        Args:
            user_query: the user's original input.
            final_answer: the agent's final output.
            spans: list of execution steps, each {span_type, name, input, output, latency_ms, tokens, error}.
                   span_type in {llm, tool, thought, action}.
            external_id: your own trace id for idempotent dedup; auto-generated if omitted.
            session_id: multi-turn session id.
            status: success / failure / error.
            model: name of the model that ran this trace (used for multi-model comparison).
            total_tokens: total token count.
            total_cost_usd: total cost in USD.
            duration_ms: total wall-clock time in ms.

        Returns:
            The trace dict returned by the platform.
        """
        if not external_id:
            external_id = f"auto-{int(time.time() * 1000)}"

        # Auto-fill sequence on spans (in the order provided)
        norm_spans = []
        for i, s in enumerate(spans or []):
            ns = dict(s)
            ns.setdefault("sequence", i)
            ns.setdefault("span_type", "tool")
            ns.setdefault("name", "unnamed")
            ns.setdefault("input", {})
            norm_spans.append(ns)

        body = {
            "external_id": external_id,
            "user_query": user_query,
            "final_answer": final_answer,
            "status": status,
            "model": model,
            "total_tokens": total_tokens,
            "total_cost_usd": total_cost_usd,
            "duration_ms": duration_ms,
            "spans": norm_spans,
        }
        if session_id:
            body["session_id"] = session_id

        return self._post("/api/v1/traces", body)

    def gate(
        self,
        limit: int = 50,
        min_pass_rate: float = 1.0,
        name: str = "",
    ) -> dict:
        """Trigger a one-shot release gate and return the go/no-go report."""
        body = {"limit": limit, "min_pass_rate": min_pass_rate}
        if name:
            body["name"] = name
        return self._post("/api/v1/evaluations/gate/run", body)

    def _post(self, path: str, body: dict) -> dict:
        url = f"{self.base_url}{path}"
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST")
        req.add_header("Authorization", f"Bearer {self.api_key}")
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"QA platform returned {e.code}: {msg}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"cannot reach QA platform {url}: {e.reason}") from e


__all__ = ["QAClient"]
