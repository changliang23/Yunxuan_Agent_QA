"""LLM-as-a-Judge module.

Ports from the main project but:
- no langchain dependency; calls OpenAI-compatible /chat/completions directly via httpx
- no LLMRouter; uses settings.judge_* config
- keeps fail-closed, JSON fault-tolerant extraction, singleton pattern

Used only for semantic / subjective quality scoring. Deterministic evaluation
(status / tool selection / keywords) goes through evaluator.py hard rules.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


JUDGE_SYSTEM_PROMPT = """You are a strict AI quality evaluation judge. Your task is to score the
target against the given criterion, fairly and objectively.

Output requirements:
- Must output valid JSON only, no extra text
- JSON shape: {
    "score": 0.0~1.0,
    "passed": true/false,
    "reasoning": "brief justification (<=100 words)",
    "causal_mechanism": "if not passed, one sentence identifying the root cause (which tool / step / judgment was wrong); if passed or undeterminable, empty string",
    "evidence": {"key_observation": "key evidence supporting the verdict", "expected": "expected", "actual": "actual"}
  }
- score is a float between 0 and 1
- passed indicates whether the target passes the criterion
- causal_mechanism must be an actionable causal description (e.g. "missing test.run tool call"),
  not a vague "answer is not good enough" or "mediocre quality". If no concrete cause can be found,
  return empty string (the system will mark verdict=unknown, not pass).
"""


def _parse_json(text: str) -> dict[str, Any] | None:
    """Extract JSON fault-tolerantly from LLM output."""
    if not text:
        return None
    text = text.strip()
    # strip markdown fence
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
    """LLM judge.

    Calls OpenAI-compatible endpoint to score semantic / subjective dimensions.
    fail-closed: on LLM failure, score=0 and not passed, so failures aren't masked as passes.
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
        """Run a single LLM judge pass.

        Returns:
            {"score": float, "passed": bool, "reasoning": str,
             "causal_mechanism": str, "evidence": dict, "judge_verdict": str, "from_llm": bool}
        """
        if not settings.judge_enabled:
            return {
                "score": 0.0,
                "passed": False,
                "reasoning": "judge_enabled=false, skipped",
                "causal_mechanism": "",
                "evidence": {},
                "judge_verdict": "unknown",
                "from_llm": False,
            }

        prompt = f"""
[Criterion]
{criterion}

[Target under evaluation]
{target_description}

[Additional context]
{context or "none"}

Score the target against the criterion. Output strict JSON.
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
                raise ValueError(f"Judge JSON parse failed: {content[:200]}")

            score = float(parsed.get("score", 0.5))
            score = max(0.0, min(1.0, score))
            passed = bool(parsed.get("passed", score >= 0.6))
            reasoning = str(parsed.get("reasoning", ""))[:200]
            causal_mechanism = str(parsed.get("causal_mechanism", "")).strip()
            evidence = parsed.get("evidence") if isinstance(parsed.get("evidence"), dict) else {}

            # Trace2Skill A- mode: fail but no causal mechanism = unknown (not pass).
            # Prevents judge silence (mid score but can't explain why) from polluting the golden set.
            if not passed:
                if len(causal_mechanism) < 10 or causal_mechanism.lower() in ("none", "n/a", "undeterminable"):
                    verdict = "unknown"
                else:
                    verdict = "fail"
            else:
                verdict = "pass"

            logger.info(
                f"LLM Judge: criterion={criterion[:30]}..., "
                f"score={score:.3f}, passed={passed}, verdict={verdict}"
            )

            return {
                "score": score,
                "passed": passed,
                "reasoning": reasoning,
                "causal_mechanism": causal_mechanism,
                "evidence": evidence,
                "judge_verdict": verdict,
                "from_llm": True,
            }
        except Exception as e:
            logger.warning(f"LLM Judge call failed, fail-closed: {e}")
            return {
                "score": 0.0,
                "passed": False,
                "reasoning": f"LLM call failed, fail-closed: {str(e)[:80]}",
                "causal_mechanism": "",
                "evidence": {},
                "judge_verdict": "unknown",
                "from_llm": False,
            }

    async def judge_batch(
        self,
        criteria: list[dict[str, str]],
        target_description: str,
        context: str = "",
    ) -> list[dict[str, Any]]:
        """Run multiple criteria against the same target.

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


# singleton
_judge_instance: LLMJudge | None = None


def get_llm_judge() -> LLMJudge:
    """Get the LLM judge singleton."""
    global _judge_instance
    if _judge_instance is None:
        _judge_instance = LLMJudge()
    return _judge_instance
