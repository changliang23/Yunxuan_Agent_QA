"""Slack incoming webhook: gate fail pushes a colored card to channel.

Configure SLACK_WEBHOOK_URL in .env (channel → add app → incoming webhook).
No webhook configured = silent skip (local dev stays quiet).
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


def _build_gate_card(payload: dict) -> dict:
    """Convert gate/run result into Slack Block Kit attachment."""
    go = payload.get("go", False)
    summary = payload.get("summary", {})
    reasons = payload.get("reasons", [])
    failures = payload.get("failures", [])
    run_id = payload.get("run_id", "?")

    pass_rate = summary.get("pass_rate", 0)
    total = summary.get("matched", 0)
    passed = summary.get("passed", 0)
    failed = summary.get("failed", 0)

    color = "#36a64f" if go else "#ff0000"
    title = "🚀 Gate: GO" if go else "🚫 Gate: NO-GO"

    blocks: list[dict[str, Any]] = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*Pass rate:* {pass_rate:.0%} ({passed}/{total})\n"
                    f"*Failed:* {failed}\n"
                    f"*run_id:* `{run_id}`"
                ),
            },
        }
    ]

    if reasons:
        blocks.append({"type": "divider"})
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "*Decision reasons:*\n" + "\n".join(f"• {r}" for r in reasons),
            },
        })

    if failures:
        blocks.append({"type": "divider"})
        shown = failures[:8]
        lines = []
        for f in shown:
            slug = f.get("slug", "?")
            reason = (f.get("reason") or "")[:120]
            lines.append(f"• `{slug}` — {reason}")
        more = len(failures) - len(shown)
        if more > 0:
            lines.append(f"…and {more} more — see the QA platform for the full report")
        blocks.append({
            "type": "section",
            "text": {"type": "mrkdwn", "text": "*Failures:*\n" + "\n".join(lines)},
        })

    return {
        "attachments": [
            {
                "color": color,
                "blocks": blocks,
            }
        ]
    }


async def notify_gate_result(payload: dict) -> bool:
    """Push gate result to Slack. Returns False if webhook not configured."""
    url = settings.slack_webhook_url.strip()
    if not url:
        logger.debug("slack_webhook_url not configured, skipping")
        return False

    card = _build_gate_card(payload)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=card)
        if resp.status_code != 200:
            logger.warning("Slack webhook returned %s: %s", resp.status_code, resp.text[:200])
            return False
        body = resp.json()
        # Slack incoming webhook returns {"ok": true} on success
        if body.get("ok") is False:
            logger.warning("Slack returned error: %s", body)
            return False
        logger.info("Slack gate card pushed")
        return True
    except Exception as e:
        logger.warning("Slack push failed: %s", e)
        return False
