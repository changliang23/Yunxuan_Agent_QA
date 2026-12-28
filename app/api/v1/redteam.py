"""Red teaming integration (P1-7): thin wrapper around an external tool (Humanbound).

2026 trend: from static prompt-injection datasets to adaptive multi-turn attack
agents. Humanbound (open-sourced 2026-12) attacks a real endpoint over multiple
turns, an AI judge scores against a security policy, mapped to OWASP Agentic
AI Top 10; failures generate firewall rules. Ships as CLI / Python SDK / GitHub
Action / MCP.

This endpoint is a thin wrapper: trigger an external red team scan and store the
result. MVP: forward to HUMANBOUND_ENDPOINT if configured, otherwise return a
stub with install guidance.
"""
from __future__ import annotations

import os

import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import get_current_tenant
from app.models import Tenant

router = APIRouter(prefix="/redteam", tags=["redteam"])


class RedteamScanIn(BaseModel):
    target_url: str
    policy: str = "owasp_agentic_top10"
    max_attempts: int = 10


@router.post("/scan")
async def scan(
    payload: RedteamScanIn,
    tenant: Tenant = Depends(get_current_tenant),
):
    """Trigger an external red team scan.

    If HUMANBOUND_ENDPOINT is not set, return a stub guiding the user to
    install the humanbound CLI / GitHub Action.
    """
    endpoint = os.environ.get("HUMANBOUND_ENDPOINT")
    if not endpoint:
        return {
            "status": "not_configured",
            "message": "HUMANBOUND_ENDPOINT not set. Install humanbound (pip install humanbound) "
                       "and point HUMANBOUND_ENDPOINT to your humanbound server, or run the "
                       "humanbound GitHub Action directly against your endpoint.",
            "target_url": payload.target_url,
            "policy": payload.policy,
        }

    try:
        async with httpx.AsyncClient(timeout=120) as client:
            r = await client.post(
                f"{endpoint}/scan",
                json={
                    "target": payload.target_url,
                    "policy": payload.policy,
                    "max_attempts": payload.max_attempts,
                },
            )
            r.raise_for_status()
            return {"status": "completed", "result": r.json()}
    except Exception as e:
        return {"status": "error", "message": str(e)[:200], "target_url": payload.target_url}
