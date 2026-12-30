"""Feishu bot notification: auto-push a card to the Feishu group when the gate fails.

Configure the webhook URL in .env as FEISHU_WEBHOOK_URL (obtained by adding a custom bot to the group).
If unset, this is silently skipped (no noise during local development).
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


def _build_gate_card(payload: dict) -> dict:
    """Convert the gate/run response into a Feishu interactive card."""
    go = payload.get("go", False)
    summary = payload.get("summary", {})
    reasons = payload.get("reasons", [])
    failures = payload.get("failures", [])
    run_id = payload.get("run_id", "?")

    pass_rate = summary.get("pass_rate", 0)
    total = summary.get("matched", 0)
    passed = summary.get("passed", 0)
    failed = summary.get("failed", 0)

    # Color: green for go, red for no-go
    template = "green" if go else "red"
    title = "🚀 Release gate GO" if go else "🚫 Release gate NO-GO"

    elements: list[dict[str, Any]] = [
        {
            "tag": "div",
            "text": {
                "tag": "lark_md",
                "content": (
                    f"**Pass rate:** {pass_rate:.0%} ({passed}/{total})\n"
                    f"**Failed:** {failed}\n"
                    f"**run_id:** {run_id}"
                ),
            },
        },
    ]

    if reasons:
        elements.append({"tag": "hr"})
        elements.append({
            "tag": "div",
            "text": {
                "tag": "lark_md",
                "content": "**Reasons:**\n" + "\n".join(f"• {r}" for r in reasons),
            },
        })

    if failures:
        elements.append({"tag": "hr"})
        # Show at most 8 failures to keep the card short
        shown = failures[:8]
        lines = []
        for f in shown:
            slug = f.get("slug", "?")
            reason = (f.get("reason") or "")[:120]
            lines.append(f"• `{slug}` - {reason}")
        more = len(failures) - len(shown)
        if more > 0:
            lines.append(f"...{more} more; see the QA platform for the full report")
        elements.append({
            "tag": "div",
            "text": {"tag": "lark_md", "content": "**Failure details:**\n" + "\n".join(lines)},
        })

    return {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True},
            "header": {
                "title": {"tag": "plain_text", "content": title},
                "template": template,
            },
            "elements": elements,
        },
    }


async def notify_gate_result(payload: dict) -> bool:
    """Push the gate result to the Feishu group. Returns False (without raising) if no webhook is configured."""
    if not settings.feishu_enabled:
        return False
    url = settings.feishu_webhook_url.strip()
    if not url:
        logger.debug("feishu_webhook_url not configured, skipping push")
        return False

    card = _build_gate_card(payload)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=card)
        if resp.status_code != 200:
            logger.warning("Feishu webhook returned %s: %s", resp.status_code, resp.text[:200])
            return False
        body = resp.json()
        if body.get("code") not in (0, None):
            logger.warning("Feishu returned error: %s", body)
            return False
        logger.info("Feishu gate card pushed successfully")
        return True
    except Exception as e:
        logger.warning("Feishu push failed: %s", e)
        return False
