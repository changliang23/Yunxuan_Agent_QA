"""Industry template API: list, preview, and one-click import into a tenant's golden_cases."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant
from app.database import get_db
from app.models import GoldenCase, Tenant
from app.services.audit import get_audit_logger
from app.services.templates import (
    get_industry_cases,
    get_multiturn_suite,
    list_industries,
    list_multiturn_suites,
)

router = APIRouter(prefix="/templates", tags=["templates"])


@router.get("/industries")
def api_list_industries():
    return {"industries": list_industries()}


@router.get("/industries/{industry_id}/cases")
def api_get_industry_cases(industry_id: str):
    try:
        return {"industry_id": industry_id, "cases": get_industry_cases(industry_id)}
    except KeyError:
        raise HTTPException(404, f"industry {industry_id} not found")


@router.get("/multiturn")
def api_list_multiturn():
    return {"suites": list_multiturn_suites()}


@router.get("/multiturn/{suite_id}")
def api_get_multiturn(suite_id: str):
    try:
        return get_multiturn_suite(suite_id)
    except KeyError:
        raise HTTPException(404, f"suite {suite_id} not found")


class ImportRequest(BaseModel):
    industry_id: str
    prefix: str | None = None  # Slug prefix to avoid collisions, e.g. "weather"


@router.post("/import")
def api_import_industry(
    req: ImportRequest,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """One-click import of an industry's template cases into the current tenant's golden_cases."""
    try:
        cases = get_industry_cases(req.industry_id)
    except KeyError:
        raise HTTPException(404, f"industry {req.industry_id} not found")

    imported = []
    skipped = []
    for c in cases:
        slug = c["case_id"] if not req.prefix else f"{req.prefix}_{c['case_id']}"
        # Idempotent: skip when the same tenant + slug already exists
        existing = (
            db.query(GoldenCase)
            .filter(
                GoldenCase.tenant_id == tenant.id,
                GoldenCase.slug == slug,
                GoldenCase.is_active.is_(True),
            )
            .first()
        )
        if existing:
            skipped.append(slug)
            continue

        gc = GoldenCase(
            tenant_id=tenant.id,
            slug=slug,
            description=c.get("description", ""),
            user_query=c.get("user_query", ""),
            expected_tools=c.get("expected_tools", []),
            expected_final_answer_contains=c.get("expected_final_answer_contains", []),
            expected_status=c.get("expected_status", "success"),
            expected_judge_criteria=c.get("expected_judge_criteria", []),
            category=c.get("category", "template"),
            tags=c.get("tags", []) + ["template", req.industry_id],
        )
        db.add(gc)
        imported.append(slug)

    db.commit()
    get_audit_logger().log(
        "template_imported",
        tenant_id=tenant.id,
        description=f"Imported industry template {req.industry_id}: {len(imported)} cases",
        details={"industry": req.industry_id, "imported": imported, "skipped": skipped},
    )
    return {"imported": imported, "skipped": skipped, "count": len(imported)}
