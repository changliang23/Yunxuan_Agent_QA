"""企业微信机器人通知：门禁 fail 时推 markdown 到企微群。

webhook URL 在 .env 配 WECOM_WEBHOOK_URL（企微群里添加机器人拿到）。
不配则静默跳过。
"""
from __future__ import annotations

import logging

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


def _build_gate_markdown(payload: dict) -> dict:
    """把 gate/run 返回值转成企微 markdown 消息。"""
    go = payload.get("go", False)
    summary = payload.get("summary", {})
    reasons = payload.get("reasons", [])
    failures = payload.get("failures", [])
    run_id = payload.get("run_id", "?")

    pass_rate = summary.get("pass_rate", 0)
    total = summary.get("matched", 0)
    passed = summary.get("passed", 0)
    failed = summary.get("failed", 0)

    title = "🚀 上线门禁 GO" if go else "🚫 上线门禁 NO-GO"

    lines = [
        f"## {title}",
        "",
        f"**通过率：** {pass_rate:.0%}（{passed}/{total}）",
        f"**失败：** {failed} 条",
        f"**run_id：** {run_id}",
    ]

    if reasons:
        lines.extend(["", "**判定原因：**"])
        for r in reasons:
            lines.append(f"> {r}")

    if failures:
        lines.extend(["", "**失败明细：**"])
        shown = failures[:8]
        for f in shown:
            slug = f.get("slug", "?")
            reason = (f.get("reason") or "")[:100]
            lines.append(f"`{slug}` — {reason}")
        more = len(failures) - len(shown)
        if more > 0:
            lines.append(f"_还有 {more} 条_")

    return {
        "msgtype": "markdown",
        "markdown": {"content": "\n".join(lines)},
    }


async def notify_gate_result(payload: dict) -> bool:
    """门禁结果推企微群。webhook 没配则返回 False。"""
    url = getattr(settings, "wecom_webhook_url", "").strip()
    if not url:
        logger.debug("wecom_webhook_url 未配置，跳过推送")
        return False

    msg = _build_gate_markdown(payload)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=msg)
        if resp.status_code != 200:
            logger.warning("企微 webhook 返回 %s: %s", resp.status_code, resp.text[:200])
            return False
        body = resp.json()
        if body.get("errcode") not in (0, None):
            logger.warning("企微返回错误: %s", body)
            return False
        logger.info("企微门禁消息推送成功")
        return True
    except Exception as e:
        logger.warning("企微推送失败: %s", e)
        return False
