"""LLM-as-a-Judge 裁判模块（QA 项目移植版）。

与主项目 app/evaluation/llm_judge.py 同源，但：
- 去掉 langchain 依赖，直接 httpx 调 OpenAI 兼容 /chat/completions
- 去掉 LLMRouter 依赖，用 settings.judge_* 配置
- 保留 fail-closed、JSON 容错提取、单例模式

仅用于语义/主观质量评估，确定性评估（状态/工具/关键词）走 evaluator.py 的硬规则。
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


JUDGE_SYSTEM_PROMPT = """你是一个严格的 AI 质量评估裁判。你的任务是根据给定的评判标准，
对评估对象进行公正、客观的评分和判断。

输出要求：
- 必须输出合法 JSON，不要有任何额外文本
- JSON 结构：{"score": 0.0~1.0, "passed": true/false, "reasoning": "简短评分理由"}
- score 为 0 到 1 之间的浮点数
- passed 表示是否通过该评估项
- reasoning 用中文，不超过 100 字，说明评分依据
"""


def _parse_json(text: str) -> dict[str, Any] | None:
    """从 LLM 输出中容错地提取 JSON。"""
    if not text:
        return None
    text = text.strip()
    # 剥 markdown fence
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                return None
    return None


class LLMJudge:
    """LLM 裁判。

    调用 OpenAI 兼容接口对语义/主观维度评分。
    fail-closed：LLM 故障判 0 分未通过，避免把故障伪装成合格。
    """

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=settings.effective_judge_base_url,
                headers={
                    "Authorization": f"Bearer {settings.effective_judge_api_key}",
                    "Content-Type": "application/json",
                },
                timeout=settings.judge_timeout_seconds,
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def judge(
        self,
        criterion: str,
        target_description: str,
        context: str = "",
    ) -> dict[str, Any]:
        """执行单次 LLM 裁判。

        Returns:
            {"score": float, "passed": bool, "reasoning": str, "from_llm": bool}
        """
        if not settings.judge_enabled:
            return {
                "score": 0.0,
                "passed": False,
                "reasoning": "judge_enabled=false，跳过",
                "from_llm": False,
            }

        prompt = f"""
【评判标准】
{criterion}

【被评估对象】
{target_description}

【额外上下文】
{context or "无"}

请根据评判标准，对被评估对象进行评分。输出严格的 JSON 格式。
""".strip()

        try:
            client = self._get_client()
            resp = await client.post(
                "/chat/completions",
                json={
                    "model": settings.effective_judge_model,
                    "messages": [
                        {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": settings.judge_temperature,
                    "max_tokens": settings.judge_max_tokens,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            content = (
                data.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
            )

            parsed = _parse_json(content)
            if parsed is None:
                raise ValueError(f"Judge JSON 解析失败: {content[:200]}")

            score = float(parsed.get("score", 0.5))
            score = max(0.0, min(1.0, score))
            passed = bool(parsed.get("passed", score >= 0.6))
            reasoning = str(parsed.get("reasoning", ""))[:200]

            logger.info(
                f"LLM Judge: criterion={criterion[:30]}..., "
                f"score={score:.3f}, passed={passed}"
            )

            return {
                "score": score,
                "passed": passed,
                "reasoning": reasoning,
                "from_llm": True,
            }
        except Exception as e:
            logger.warning(f"LLM Judge 调用失败，fail-closed: {e}")
            return {
                "score": 0.0,
                "passed": False,
                "reasoning": f"LLM 调用失败，fail-closed: {str(e)[:80]}",
                "from_llm": False,
            }

    async def judge_batch(
        self,
        criteria: list[dict[str, str]],
        target_description: str,
        context: str = "",
    ) -> list[dict[str, Any]]:
        """批量执行多个评判标准。

        Args:
            criteria: [{"name": "...", "description": "..."}]
        """
        results = []
        for crit in criteria:
            r = await self.judge(
                criterion=crit["description"],
                target_description=target_description,
                context=context,
            )
            r["name"] = crit["name"]
            results.append(r)
        return results


# 单例
_judge_instance: LLMJudge | None = None


def get_llm_judge() -> LLMJudge:
    """获取 LLM 裁判单例。"""
    global _judge_instance
    if _judge_instance is None:
        _judge_instance = LLMJudge()
    return _judge_instance
