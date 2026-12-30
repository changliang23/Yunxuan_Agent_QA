"""Feishu gate notification tests."""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest

from app.services import feishu_notify


def test_build_gate_card_no_go():
    payload = {
        "go": False,
        "run_id": 42,
        "summary": {"matched": 10, "passed": 3, "failed": 7, "pass_rate": 0.3, "total_traces": 10},
        "reasons": ["pass rate 30% below required 100%"],
        "failures": [
            {"slug": "security-1", "reason": "SQL injection risk"},
            {"slug": "buggy-2", "reason": "empty-stack pop did not raise"},
        ],
    }
    card = feishu_notify._build_gate_card(payload)
    assert card["msg_type"] == "interactive"
    assert card["card"]["header"]["template"] == "red"
    assert "NO-GO" in card["card"]["header"]["title"]["content"]
    # Failure details end up in the card
    body = json.dumps(card, ensure_ascii=False)
    assert "security-1" in body
    assert "buggy-2" in body
    assert "30%" in body or "30" in body


def test_build_gate_card_go():
    payload = {
        "go": True,
        "run_id": 1,
        "summary": {"matched": 5, "passed": 5, "failed": 0, "pass_rate": 1.0, "total_traces": 5},
        "reasons": [],
        "failures": [],
    }
    card = feishu_notify._build_gate_card(payload)
    assert card["card"]["header"]["template"] == "green"
    assert "GO" in card["card"]["header"]["title"]["content"]


def test_failures_truncated():
    """When there are more than 8 failures, truncate to keep the card short."""
    payload = {
        "go": False,
        "run_id": 1,
        "summary": {"matched": 20, "passed": 0, "failed": 20, "pass_rate": 0.0},
        "reasons": [],
        "failures": [{"slug": f"case-{i}", "reason": "x"} for i in range(20)],
    }
    card = feishu_notify._build_gate_card(payload)
    body = json.dumps(card, ensure_ascii=False)
    # Truncation notice
    assert "12 more" in body or "more" in body


@pytest.mark.asyncio
async def test_notify_skips_when_no_webhook(monkeypatch):
    """Silently skip without raising when no webhook is configured."""
    monkeypatch.setattr(feishu_notify.settings, "feishu_webhook_url", "")
    result = await feishu_notify.notify_gate_result({"go": False})
    assert result is False


@pytest.mark.asyncio
async def test_notify_sends_card(monkeypatch):
    """POST the card when a webhook is configured."""
    from unittest.mock import Mock

    monkeypatch.setattr(feishu_notify.settings, "feishu_webhook_url", "https://open.feishu.cn/hook/test")

    # resp is a sync object (httpx.Response.json() returns synchronously)
    mock_resp = Mock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"code": 0}

    with patch("app.services.feishu_notify.httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client_cls.return_value = mock_client

        result = await feishu_notify.notify_gate_result({"go": False, "summary": {}})

    assert result is True
    mock_client.post.assert_called_once()
    # Verify an interactive card was sent
    sent_json = mock_client.post.call_args.kwargs["json"]
    assert sent_json["msg_type"] == "interactive"


@pytest.mark.asyncio
async def test_notify_handles_feishu_error(monkeypatch):
    """A non-200 Feishu response does not raise."""
    from unittest.mock import Mock

    monkeypatch.setattr(feishu_notify.settings, "feishu_webhook_url", "https://open.feishu.cn/hook/test")

    mock_resp = Mock()
    mock_resp.status_code = 500
    mock_resp.text = "server error"

    with patch("app.services.feishu_notify.httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client_cls.return_value = mock_client

        result = await feishu_notify.notify_gate_result({"go": False, "summary": {}})

    assert result is False
