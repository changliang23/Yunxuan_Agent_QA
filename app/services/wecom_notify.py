"""WeCom bot notification: push markdown to the WeCom group when the gate fails.

Configure the webhook URL in .env as WECOM_WEBHOOK_URL (obtained by adding a bot to the WeCom group).
If unset, this is silently skipped.
"""
from __future__ import annotations

import logging

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


def _build_gate_markdown(payload: dict) -> dict:
    """Convert the gate/run response into a WeCom markdown message."""
    go = payload.get("go", False)
    summary = payload.get("summary", {})
    reasons = payload.get("reasons", [])
    failures = payload.get("failures", [])
    run_id = payload.get("run_id", "?")

    pass_rate = summary.get("pass_rate", 0)
    total = summary.get("matched", 0)
    passed = summary.get("passed", 0)
    failed = summary.get("failed", 0)

    title = "🚀 Release gate GO" if go else "🚫 Release gate NO-GO"

    lines = [
        f"## {title}",
        "",
        f"**Pass rate:** {pass_rate:.0%} ({passed}/{total})",
        f"**Failed:** {failed}",
        f"**run_id:** {run_id}",
    ]

    if reasons:
        lines.extend(["", "**Reasons:**"])
        for r in reasons:
            lines.append(f"> {r}")

    if failures:
        lines.extend(["", "**Failure details:**"])
        shown = failures[:8]
        for f in shown:
            slug = f.get("slug", "?")
            reason = (f.get("reason") or "")[:100]
            lines.append(f"`{slug}` - {reason}")
        more = len(failures) - len(shown)
        if more > 0:
            lines.append(f"_{more} more_")

    return {
        "msgtype": "markdown",
        "markdown": {"content": "\n".join(lines)},
    }


async def notify_gate_result(payload: dict) -> bool:
    """Push the gate result to the WeCom group. Returns False if no webhook is configured."""
    url = getattr(settings, "wecom_webhook_url", "").strip()
    if not url:
        logger.debug("wecom_webhook_url not configured, skipping push")
        return False

    msg = _build_gate_markdown(payload)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=msg)
        if resp.status_code != 200:
            logger.warning("WeCom webhook returned %s: %s", resp.status_code, resp.text[:200])
            return False
        body = resp.json()
        if body.get("errcode") not in (0, None):
            logger.warning("WeCom returned error: %s", body)
            return False
        logger.info("WeCom gate message pushed successfully")
        return True
    except Exception as e:
        logger.warning("WeCom push failed: %s", e)
        return False
