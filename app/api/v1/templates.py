"""行业模板 API：列出、预览、一键导入到 tenant golden_cases。"""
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
    prefix: str | None = None  # slug 前缀，避免冲突，如 "weather"


@router.post("/import")
def api_import_industry(
    req: ImportRequest,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """把某个行业的模板 case 一键导入当前 tenant 的 golden_cases。"""
    try:
        cases = get_industry_cases(req.industry_id)
    except KeyError:
        raise HTTPException(404, f"industry {req.industry_id} not found")

    imported = []
    skipped = []
    for c in cases:
        slug = c["case_id"] if not req.prefix else f"{req.prefix}_{c['case_id']}"
        # 幂等：同 tenant + 同 slug 已存在则跳过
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
        description=f"导入行业模板 {req.industry_id}: {len(imported)} 条",
        details={"industry": req.industry_id, "imported": imported, "skipped": skipped},
    )
    return {"imported": imported, "skipped": skipped, "count": len(imported)}
