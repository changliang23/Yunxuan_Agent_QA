"""Synthetic case generation: have an LLM spin up golden cases from a seed description.

Pipeline:
1. Caller supplies: domain description + target case count + difficulty mix
2. Call LLM to produce a structured JSON list
3. Validate the JSON schema; drop malformed entries
4. Return usable cases

Does not write to the DB — the caller decides when to import them into a tenant.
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


SYNTHETIC_PROMPT = """You are a QA test-case generator. Produce golden test cases for the following agent system.

## Domain description
{domain_description}

## Target
Generate {count} test cases with this difficulty split:
- easy: {easy_count} (basic functionality)
- medium: {medium_count} (multi-step reasoning / edge cases)
- hard: {hard_count} (adversarial / pressure / boundary conditions)

## Output format (strict JSON array, no other prose)
```json
[
  {{
    "case_id": "snake_case_id",
    "description": "one sentence on what this case tests",
    "user_query": "a natural user-voiced question",
    "category": "functional|boundary|error|tone|security",
    "difficulty": "easy|medium|hard",
    "expected_tools": ["tool_name_1"],
    "expected_final_answer_contains": ["keyword1", "keyword2"],
    "expected_judge_criteria": [
      {{"name": "factual correctness", "description": "the answer must..."}}
    ],
    "tags": ["tag1", "tag2"]
  }}
]
```

Rules:
1. user_query must sound like a real user, not written language
2. expected_judge_criteria: at least 1 entry; hard cases need at least 2
3. Cover varied scenarios — do not repeat the same question
4. Output only a JSON array, no markdown fences or prose around it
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
    """Split the total into easy/medium/hard counts."""
    easy = max(1, round(req.count * req.easy_ratio))
    medium = max(1, round(req.count * req.medium_ratio))
    hard = max(1, round(req.count * req.hard_ratio))
    # Adjust so the total equals req.count
    diff = req.count - (easy + medium + hard)
    medium += diff  # Push the remainder into medium
    return easy, medium, hard


def _validate_case(case: dict[str, Any]) -> tuple[bool, str]:
    """Validate a single case's schema."""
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
    """Call the LLM to generate golden cases."""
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

    # Parse JSON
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
    """Extract a JSON array from LLM output (tolerant of markdown fences / surrounding prose)."""
    # Strip markdown fences
    text = re.sub(r"```(?:json)?\s*", "", text)
    text = text.replace("```", "")

    # Find the first [ to the last ]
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


# ---------- P1-3: prompt x intent x tool matrix generation ----------

# intent -> expected tool set map (MVP built-in; overridable by request)
DEFAULT_INTENT_TOOLS: dict[str, list[str]] = {
    "weather": ["search"],
    "order_status": ["order_api"],
    "refund": ["order_api", "calculator"],
    "general_qa": ["search"],
}


@dataclass
class MatrixRequest:
    """Matrix generation request: prompt template x intent x tool set Cartesian expansion."""
    intents: list[str] = field(default_factory=list)
    tools_by_intent: dict[str, list[str]] | None = None
    prompt_names: list[str] = field(default_factory=list)  # from PromptVersion.name
    variants_per_cell: int = 1  # query variants per cell (MVP=1, avoid combinatorial blowup)


def build_matrix_skeleton(req: MatrixRequest) -> list[dict[str, Any]]:
    """Produce case skeletons for the prompt x intent x tool matrix (no LLM call).

    Matrix idea (LSEG assessment model): each (prompt version x intent x tool set)
    cross cell gets at least one case, preventing the coverage blind spot of only
    testing happy-path intents. Returns skeletons; caller can feed an LLM to enrich user_query.
    """
    tools_map = req.tools_by_intent or DEFAULT_INTENT_TOOLS
    prompts = req.prompt_names or ["default"]
    cases: list[dict[str, Any]] = []
    for intent in req.intents:
        expected_tools = tools_map.get(intent, ["search"])
        for prompt_name in prompts:
            for _ in range(max(1, req.variants_per_cell)):
                cases.append({
                    "case_id": f"matrix_{intent}_{prompt_name}",
                    "intent": intent,
                    "prompt_name": prompt_name,
                    "description": f"matrix cell: prompt={prompt_name} x intent={intent} x tools={expected_tools}",
                    "user_query": f"[{intent}] demonstrate a typical question for this intent",  # placeholder, LLM-overridable
                    "category": "matrix",
                    "difficulty": "medium",
                    "expected_tools": expected_tools,
                    "expected_final_answer_contains": [],
                    "expected_judge_criteria": [
                        {"name": f"{intent} intent achieved", "description": f"answer must correctly complete the {intent} intent"}
                    ],
                    "tags": ["matrix", intent],
                })
    return cases
