"""飞书机器人通知：门禁 fail 时自动推卡片到飞书群。

webhook URL 在 .env 配 FEISHU_WEBHOOK_URL（群里添加自定义机器人拿到）。
不配则静默跳过（本地开发不打扰）。
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


def _build_gate_card(payload: dict) -> dict:
    """把 gate/run 的返回值转成飞书 interactive card。"""
    go = payload.get("go", False)
    summary = payload.get("summary", {})
    reasons = payload.get("reasons", [])
    failures = payload.get("failures", [])
    run_id = payload.get("run_id", "?")

    pass_rate = summary.get("pass_rate", 0)
    total = summary.get("matched", 0)
    passed = summary.get("passed", 0)
    failed = summary.get("failed", 0)

    # 颜色：go 绿，no-go 红
    template = "green" if go else "red"
    title = "🚀 上线门禁 GO" if go else "🚫 上线门禁 NO-GO"

    elements: list[dict[str, Any]] = [
        {
            "tag": "div",
            "text": {
                "tag": "lark_md",
                "content": (
                    f"**通过率：** {pass_rate:.0%}（{passed}/{total}）\n"
                    f"**失败：** {failed} 条\n"
                    f"**run_id：** {run_id}"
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
                "content": "**判定原因：**\n" + "\n".join(f"• {r}" for r in reasons),
            },
        })

    if failures:
        elements.append({"tag": "hr"})
        # 最多展示 8 条失败，避免卡片过长
        shown = failures[:8]
        lines = []
        for f in shown:
            slug = f.get("slug", "?")
            reason = (f.get("reason") or "")[:120]
            lines.append(f"• `{slug}` — {reason}")
        more = len(failures) - len(shown)
        if more > 0:
            lines.append(f"…还有 {more} 条，去 QA 平台看完整报告")
        elements.append({
            "tag": "div",
            "text": {"tag": "lark_md", "content": "**失败明细：**\n" + "\n".join(lines)},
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
    """门禁结果推飞书群。webhook 没配则返回 False 不报错。"""
    if not settings.feishu_enabled:
        return False
    url = settings.feishu_webhook_url.strip()
    if not url:
        logger.debug("feishu_webhook_url 未配置，跳过推送")
        return False

    card = _build_gate_card(payload)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=card)
        if resp.status_code != 200:
            logger.warning("飞书 webhook 返回 %s: %s", resp.status_code, resp.text[:200])
            return False
        body = resp.json()
        if body.get("code") not in (0, None):
            logger.warning("飞书返回错误: %s", body)
            return False
        logger.info("飞书门禁卡片推送成功")
        return True
    except Exception as e:
        logger.warning("飞书推送失败: %s", e)
        return False
