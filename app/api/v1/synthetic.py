"""合成数据生成 API。"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant
from app.database import get_db
from app.models import GoldenCase, Tenant
from app.services.audit import get_audit_logger
from app.services.synthetic import SyntheticRequest, generate_cases

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/synthetic", tags=["synthetic"])


class GenerateRequest(BaseModel):
    domain_description: str
    count: int = 10
    easy_ratio: float = 0.4
    medium_ratio: float = 0.4
    hard_ratio: float = 0.2
    import_to_golden: bool = False  # 生成后是否直接入库


@router.post("/generate")
async def api_generate(
    req: GenerateRequest,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    if not (1 <= req.count <= 50):
        raise HTTPException(400, "count must be 1-50")

    synth_req = SyntheticRequest(
        domain_description=req.domain_description,
        count=req.count,
        easy_ratio=req.easy_ratio,
        medium_ratio=req.medium_ratio,
        hard_ratio=req.hard_ratio,
    )
    result = await generate_cases(synth_req)

    imported = []
    if req.import_to_golden and result.cases:
        for c in result.cases:
            slug = c["case_id"]
            # 同 tenant 去重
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
                category=c.get("category", "synthetic"),
                tags=c.get("tags", []) + ["synthetic"],
            )
            db.add(gc)
            imported.append(slug)
        db.commit()
        get_audit_logger().log(
            "synthetic_imported",
            tenant_id=tenant.id,
            description=f"合成生成并入库 {len(imported)} 条",
            details={"count": len(imported), "domain": req.domain_description[:100]},
        )

    return {
        "generated": result.generated,
        "accepted": result.accepted,
        "rejected": result.rejected,
        "cases": result.cases,
        "errors": result.errors[:10],
        "imported": imported,
    }
