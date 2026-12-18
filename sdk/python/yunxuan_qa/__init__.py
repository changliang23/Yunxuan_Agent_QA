"""yunxuan-qa：Yunxuan Agent QA 官方 Python 接入包。

三行代码把你的 Agent 执行轨迹上报到 QA 平台：

    from yunxuan_qa import QAClient

    qa = QAClient(api_key="sk-...", base_url="http://localhost:8765")
    qa.trace(
        user_query="北京天气怎么样",
        final_answer="北京明天晴，25℃",
        spans=[
            {"span_type": "tool", "name": "weather", "input": {"city": "北京"}},
        ],
    )

零依赖，只用标准库 urllib，不引入 httpx/requests 到你的项目。
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any


class QAClient:
    """QA 平台客户端。

    Args:
        api_key: 平台发的 API key（Bearer token）。
        base_url: 平台地址，默认 http://localhost:8765。
        timeout: 单次上报超时秒数，默认 10。
    """

    def __init__(
        self,
        api_key: str,
        base_url: str = "http://localhost:8765",
        timeout: float = 10.0,
    ):
        if not api_key:
            raise ValueError("api_key 不能为空")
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
        """上报一条完整 trace。

        Args:
            user_query: 用户原始输入。
            final_answer: Agent 最终输出。
            spans: 执行步骤列表，每个 {span_type, name, input, output, latency_ms, tokens, error}。
                   span_type ∈ {llm, tool, thought, action}。
            external_id: 你自己的 trace id，幂等去重；不传则自动生成。
            session_id: 多轮会话 id。
            status: success / failure / error。
            model: 跑这条 trace 的模型名（多模型对比用）。
            total_tokens: 总 token 数。
            total_cost_usd: 总成本美元。
            duration_ms: 总耗时毫秒。

        Returns:
            平台返回的 trace dict。
        """
        if not external_id:
            external_id = f"auto-{int(time.time() * 1000)}"

        # 自动给 spans 补 sequence（按传入顺序）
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
        """触发一键上线门禁，返回 go/no-go 报告。"""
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
            raise RuntimeError(f"QA 平台返回 {e.code}: {msg}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"连不上 QA 平台 {url}: {e.reason}") from e


__all__ = ["QAClient"]
