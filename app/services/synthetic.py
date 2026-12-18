"""合成数据生成（C类，从零搭）。

用 LLM 从 seed 描述自动生成 golden cases。

Pipeline:
1. 用户提供: 领域描述 + 目标 case 数 + 难度分布
2. 调 LLM 生成结构化 JSON 列表
3. 校验 JSON schema，把不合法的丢弃
4. 返回可用的 cases

不直接写 DB，由调用方决定何时导入 tenant。
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


SYNTHETIC_PROMPT = """你是 QA 测试用例生成器。请为以下 Agent 系统生成 golden test cases。

## 领域描述
{domain_description}

## 目标
生成 {count} 个测试用例，覆盖以下难度分布：
- easy: {easy_count} 个（基础功能）
- medium: {medium_count} 个（多步推理/边界）
- hard: {hard_count} 个（对抗/压力/边界条件）

## 输出格式（严格 JSON 数组，不要任何其他文字）
```json
[
  {{
    "case_id": "snake_case_id",
    "description": "一句话描述这个 case 测什么",
    "user_query": "用户真实口吻的提问",
    "category": "functional|boundary|error|tone|security",
    "difficulty": "easy|medium|hard",
    "expected_tools": ["tool_name_1"],
    "expected_final_answer_contains": ["关键词1", "关键词2"],
    "expected_judge_criteria": [
      {{"name": "事实准确性", "description": "答案必须..."}}
    ],
    "tags": ["tag1", "tag2"]
  }}
]
```

要求：
1. user_query 要像真实用户，不要太书面
2. expected_judge_criteria 至少 1 条，hard case 至少 2 条
3. 场景要多样，不要都问同一个问题
4. 严格输出 JSON 数组，不要 markdown 外的解释
"""


@dataclass
class SyntheticRequest:
    domain_description: str
    count: int = 10
    easy_ratio: float = 0.4
    medium_ratio: float = 0.4
    hard_ratio: float = 0.2
    temperature: float = 0.7


@dataclass
class SyntheticResult:
    generated: int = 0
    accepted: int = 0
    rejected: int = 0
    cases: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _split_difficulty(req: SyntheticRequest) -> tuple[int, int, int]:
    """把总数拆成 easy/medium/hard 三个数。"""
    easy = max(1, round(req.count * req.easy_ratio))
    medium = max(1, round(req.count * req.medium_ratio))
    hard = max(1, round(req.count * req.hard_ratio))
    # 调整使总数 = req.count
    diff = req.count - (easy + medium + hard)
    medium += diff  # 把余数塞 medium
    return easy, medium, hard


def _validate_case(case: dict[str, Any]) -> tuple[bool, str]:
    """校验单个 case 的 schema。"""
    required = ["case_id", "user_query", "description"]
    for k in required:
        if not case.get(k):
            return False, f"missing field: {k}"

    if not isinstance(case["user_query"], str) or len(case["user_query"]) < 3:
        return False, "user_query too short"

    if case.get("difficulty") not in (None, "easy", "medium", "hard"):
        return False, f"invalid difficulty: {case.get('difficulty')}"

    if not isinstance(case.get("expected_tools", []), list):
        return False, "expected_tools must be list"

    return True, ""


async def generate_cases(req: SyntheticRequest) -> SyntheticResult:
    """调 LLM 生成 golden cases。"""
    easy, medium, hard = _split_difficulty(req)

    prompt = SYNTHETIC_PROMPT.format(
        domain_description=req.domain_description,
        count=req.count,
        easy_count=easy,
        medium_count=medium,
        hard_count=hard,
    )

    result = SyntheticResult()

    try:
        async with httpx.AsyncClient(timeout=settings.judge_timeout_seconds) as client:
            resp = await client.post(
                f"{settings.judge_base_url}/chat/completions",
                headers={"Authorization": f"Bearer {settings.judge_api_key}"},
                json={
                    "model": settings.judge_model,
                    "messages": [
                        {"role": "system", "content": "You are a test case generator. Output only valid JSON."},
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": req.temperature,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
    except Exception as e:
        result.errors.append(f"LLM call failed: {e}")
        return result

    # 解析 JSON
    cases = _extract_json_array(content)
    result.generated = len(cases)

    for case in cases:
        ok, reason = _validate_case(case)
        if ok:
            result.cases.append(case)
            result.accepted += 1
        else:
            result.rejected += 1
            result.errors.append(f"{case.get('case_id', '?')}: {reason}")

    return result


def _extract_json_array(text: str) -> list[dict]:
    """从 LLM 输出提取 JSON 数组（容忍 markdown fence / 前后缀文字）。"""
    # 去掉 markdown fence
    text = re.sub(r"```(?:json)?\s*", "", text)
    text = text.replace("```", "")

    # 找第一个 [ 到最后一个 ]
    start = text.find("[")
    end = text.rfind("]")
    if start == -1 or end == -1 or end <= start:
        return []

    try:
        parsed = json.loads(text[start:end + 1])
        return parsed if isinstance(parsed, list) else []
    except json.JSONDecodeError as e:
        logger.warning(f"[Synthetic] JSON parse failed: {e}")
        return []
