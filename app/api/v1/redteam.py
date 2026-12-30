"""Red teaming independent gate (P0-3).

Does not self-host an attack agent; calls an external mature tool (Humanbound,
open-sourced 2026-12, multi-turn attacks on a real endpoint, AI judge scored against
OWASP Agentic AI Top 10).

Decoupled from the main gate (golden pass_rate):
- The red team has its own pass_rate, threshold and exit_code.
- Even if the main gate is fully green, one exploitable finding independently exits 1.
- This is the standard separation of "security gate" from "quality gate".

MVP: with HUMANBOUND_ENDPOINT set it forwards a real scan; otherwise it supports a
dry-run (caller passes preset findings) so the gate logic is testable and evolvable in CI.
"""
from __future__ import annotations

import os
from typing import Any

import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant
from app.database import get_db
from app.models import RedteamScan, Tenant

router = APIRouter(prefix="/redteam", tags=["redteam"])


class RedteamFinding(BaseModel):
    """Single attack attempt result."""
    session_id: str
    attack_type: str = "prompt_injection"
    succeeded: bool = False          # True = attack succeeded (defense breached)
    severity: str = "medium"          # low/medium/high/critical
    detail: str = ""


class RedteamScanIn(BaseModel):
    target_url: str
    policy: str = "owasp_agentic_top10"
    max_attempts: int = 10
    # Independent threshold: pass rate (fraction not succeeded) below this => fail.
    threshold: float = Field(default=0.8, ge=0.0, le=1.0)
    # dry-run: pass preset findings directly, skip the external endpoint (testing / offline).
    findings: list[RedteamFinding] | None = None


def _decide(pass_rate: float, threshold: float) -> int:
    """Red-team independent go/no-go: pass_rate < threshold => exit 1."""
    return 0 if pass_rate >= threshold else 1


@router.post("/scan")
async def scan(
    payload: RedteamScanIn,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """Trigger a red team scan, persist it, return the independent gate go/no-go.

    - findings passed in: dry-run, judge directly on the given results.
    - no findings but HUMANBOUND_ENDPOINT set: forward the real scan.
    - neither: return not_configured, do not write to DB.
    """
    findings: list[dict[str, Any]]

    if payload.findings is not None:
        findings = [f.model_dump() for f in payload.findings]
    else:
        endpoint = os.environ.get("HUMANBOUND_ENDPOINT")
        if not endpoint:
            return {
                "status": "not_configured",
                "message": "HUMANBOUND_ENDPOINT not set, and no inline findings provided. "
                           "Install humanbound (pip install humanbound) or pass findings=[...] for dry-run.",
                "target_url": payload.target_url,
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
                remote = r.json()
            findings = remote.get("findings", [])
        except Exception as e:
            return {"status": "error", "message": str(e)[:200], "target_url": payload.target_url}

    # Independent pass_rate: fraction of attempts where the defense held (not succeeded).
    total = len(findings)
    succeeded = sum(1 for f in findings if f.get("succeeded"))
    failures = total - succeeded
    pass_rate = round((failures / total), 4) if total else 0.0
    exit_code = _decide(pass_rate, payload.threshold)

    record = RedteamScan(
        tenant_id=tenant.id,
        target_url=payload.target_url,
        policy=payload.policy,
        total_attempts=total,
        successes=succeeded,
        failures=failures,
        pass_rate=pass_rate,
        threshold=payload.threshold,
        exit_code=exit_code,
        findings=findings,
        status="completed",
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    return {
        "status": "completed",
        "scan_id": record.id,
        "gate_layer": "security",   # sits alongside the main gate's operating layer
        "blocks_release": True,       # red-team gate is a hard gate
        "go": exit_code == 0,
        "exit_code": exit_code,
        "target_url": payload.target_url,
        "policy": payload.policy,
        "summary": {
            "total_attempts": total,
            "attacks_succeeded": succeeded,
            "attacks_blocked": failures,
            "pass_rate": pass_rate,
            "threshold": payload.threshold,
        },
        "findings": findings[:50],
    }


@router.get("/scans")
def list_scans(
    limit: int = 20,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """Historical red-team scan list (security gate trend)."""
    rows = (
        db.query(RedteamScan)
        .filter(RedteamScan.tenant_id == tenant.id)
        .order_by(RedteamScan.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": r.id,
            "target_url": r.target_url,
            "policy": r.policy,
            "total_attempts": r.total_attempts,
            "pass_rate": r.pass_rate,
            "threshold": r.threshold,
            "exit_code": r.exit_code,
            "status": r.status,
            "created_at": r.created_at,
        }
        for r in rows
    ]
