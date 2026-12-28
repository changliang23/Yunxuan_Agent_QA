"""Synthetic data generation API."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, model_validator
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
    import_to_golden: bool = False

    @model_validator(mode="after")
    def _normalize_ratios(self):
        """Auto-normalize if ratios don't sum to 1 (avoids 0.4/0.4/0.4 silently generating 120% of cases)."""
        total = self.easy_ratio + self.medium_ratio + self.hard_ratio
        if total <= 0:
            raise HTTPException(400, "easy_ratio + medium_ratio + hard_ratio must be > 0")
        if abs(total - 1.0) > 0.01:
            self.easy_ratio = round(self.easy_ratio / total, 3)
            self.medium_ratio = round(self.medium_ratio / total, 3)
            self.hard_ratio = round(self.hard_ratio / total, 3)
        return self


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
