"""Production feedback loop (P1-6): sampling config + one-click badcase-to-golden promotion.

2026 standard closed loop: fixed-rate sampling + 100% error/negative-feedback
trace capture -> async scoring -> low-score queue for human review ->
confirmed production failures promote directly into golden regression cases.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant
from app.database import get_db
from app.models import BadCase, GoldenCase, Tenant

router = APIRouter(prefix="/production", tags=["production"])


class SamplingConfig(BaseModel):
    """Production sampling config (MVP: in-process, per-tenant; can persist later)."""
    sample_rate: float = 0.1
    capture_errors: bool = True
    capture_negative_feedback: bool = True


# In-memory config (MVP)
_configs: dict[int, SamplingConfig] = {}


@router.get("/sampling")
def get_sampling(tenant: Tenant = Depends(get_current_tenant)):
    return _configs.get(tenant.id, SamplingConfig())


@router.put("/sampling")
def put_sampling(
    cfg: SamplingConfig,
    tenant: Tenant = Depends(get_current_tenant),
):
    _configs[tenant.id] = cfg
    return {"updated": True, "config": cfg.model_dump()}


@router.post("/badcases/{bc_id}/promote")
def promote_badcase(
    bc_id: int,
    slug: str | None = None,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """Promote a confirmed badcase into a golden regression case (last mile of the loop).

    Reuses the idempotent accept logic, tagged category="from-production" to
    indicate the failure pattern came from production traffic backflow.
    """
    bc = (
        db.query(BadCase)
        .filter(BadCase.id == bc_id, BadCase.tenant_id == tenant.id)
        .first()
    )
    if not bc:
        raise HTTPException(404, "bad case not found")

    existing = (
        db.query(GoldenCase)
        .filter(
            GoldenCase.tenant_id == tenant.id,
            GoldenCase.user_query == bc.user_query,
            GoldenCase.is_active.is_(True),
        )
        .first()
    )
    if existing:
        bc.status = "accepted"
        db.commit()
        return {"golden_case_id": existing.id, "slug": existing.slug, "reused": True, "from": "production"}

    final_slug = slug or f"prod-{bc.id}"
    case = GoldenCase(
        tenant_id=tenant.id,
        slug=final_slug,
        description=f"[production] {bc.user_query[:80]}",
        user_query=bc.user_query,
        expected_tools=(bc.expected or {}).get("expected_tools", []),
        expected_final_answer_contains=(bc.expected or {}).get("expected_final_answer_contains", []),
        expected_status=(bc.expected or {}).get("expected_status", "success"),
        category="from-production",
    )
    db.add(case)
    bc.status = "accepted"
    db.commit()
    return {"golden_case_id": case.id, "slug": case.slug, "from": "production"}
