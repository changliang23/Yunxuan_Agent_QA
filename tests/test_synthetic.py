"""Synthetic data generation tests (does not actually call the LLM; mocks httpx)."""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.synthetic import (
    SyntheticRequest,
    _extract_json_array,
    _split_difficulty,
    _validate_case,
    generate_cases,
)


def test_split_difficulty_balanced():
    req = SyntheticRequest(domain_description="", count=10, easy_ratio=0.4, medium_ratio=0.4, hard_ratio=0.2)
    easy, medium, hard = _split_difficulty(req)
    assert easy + medium + hard == 10
    assert easy >= 1
    assert medium >= 1
    assert hard >= 1


def test_split_difficulty_small_count():
    req = SyntheticRequest(domain_description="", count=3, easy_ratio=0.33, medium_ratio=0.33, hard_ratio=0.34)
    easy, medium, hard = _split_difficulty(req)
    assert easy + medium + hard == 3


def test_extract_json_array_clean():
    arr = [{"case_id": "a"}, {"case_id": "b"}]
    text = json.dumps(arr)
    assert _extract_json_array(text) == arr


def test_extract_json_array_with_fence():
    text = """Here are your cases:
```json
[{"case_id": "x", "user_query": "hi"}]
```
Hope this helps!
"""
    result = _extract_json_array(text)
    assert len(result) == 1
    assert result[0]["case_id"] == "x"


def test_extract_json_array_garbage():
    assert _extract_json_array("no json here") == []
    assert _extract_json_array("{not valid") == []


def test_validate_case_ok():
    case = {
        "case_id": "test_case",
        "user_query": "How is the weather in Beijing?",
        "description": "Basic lookup",
        "difficulty": "easy",
        "expected_tools": ["weather"],
    }
    ok, reason = _validate_case(case)
    assert ok is True
    assert reason == ""


def test_validate_case_missing_fields():
    ok, reason = _validate_case({"case_id": "x"})
    assert ok is False
    assert "user_query" in reason


def test_validate_case_bad_difficulty():
    case = {
        "case_id": "x",
        "user_query": "query",
        "description": "d",
        "difficulty": "insane",
    }
    ok, reason = _validate_case(case)
    assert ok is False


def test_generate_cases_with_mock():
    """End-to-end mock of the LLM."""
    import asyncio

    fake_cases = [
        {"case_id": "case_1", "user_query": "Beijing weather", "description": "weather test", "difficulty": "easy"},
        {"case_id": "case_2", "user_query": "Shanghai outfit", "description": "outfit test", "difficulty": "medium"},
        {"case_id": "broken", "user_query": "", "description": "missing query"},  # Rejected
    ]

    fake_resp = MagicMock()
    fake_resp.raise_for_status = lambda: None
    fake_resp.json.return_value = {
        "choices": [{"message": {"content": json.dumps(fake_cases)}}]
    }

    with patch("app.services.synthetic.httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=fake_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client_cls.return_value = mock_client

        result = asyncio.run(generate_cases(SyntheticRequest(domain_description="weather assistant", count=3)))

    assert result.generated == 3
    assert result.accepted == 2
    assert result.rejected == 1
    assert len(result.cases) == 2


def test_generate_cases_llm_failure():
    """When the LLM call fails, return an empty result without raising."""
    with patch("app.services.synthetic.httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(side_effect=RuntimeError("connection refused"))
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client_cls.return_value = mock_client

        import asyncio
        result = asyncio.run(generate_cases(SyntheticRequest(domain_description="x", count=5)))

    assert result.generated == 0
    assert result.accepted == 0
    assert len(result.errors) > 0
