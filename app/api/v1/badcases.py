"""Bad case 回流：评测失败的 trace -> 人工 review -> 转正为 golden case。"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant
from app.database import get_db
from app.models import (
    BadCase, EvaluationResult, EvaluationRun, GoldenCase, Trace, Tenant,
)

router = APIRouter(prefix="/badcases", tags=["badcases"])


@router.post("/runs/{run_id}/backflow")
def backflow_run(
    run_id: int,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """把一次 run 里所有失败的 result 回流成 bad case（pending 状态）。

    已存在同 trace_id 的 bad case 不重复创建。
    """
    run = (
        db.query(EvaluationRun)
        .filter(EvaluationRun.id == run_id, EvaluationRun.tenant_id == tenant.id)
        .first()
    )
    if not run:
        raise HTTPException(404, "run 不存在")

    results = (
        db.query(EvaluationResult)
        .filter(EvaluationResult.run_id == run.id, EvaluationResult.passed.is_(False))
        .all()
    )

    created = []
    skipped = 0
    for r in results:
        # 已有同 trace 的 bad case（任何状态）就跳过，不重复建
        exists = (
            db.query(BadCase)
            .filter(BadCase.trace_id == r.trace_id)
            .first()
        )
        if exists:
            skipped += 1
            continue

        trace = db.query(Trace).get(r.trace_id)
        case = db.query(GoldenCase).get(r.golden_case_id) if r.golden_case_id else None

        bc = BadCase(
            tenant_id=tenant.id,
            trace_id=r.trace_id,
            user_query=trace.user_query if trace else "",
            expected={
                "expected_tools": case.expected_tools if case else [],
                "expected_final_answer_contains": case.expected_final_answer_contains if case else [],
                "expected_status": case.expected_status if case else "success",
                "golden_slug": case.slug if case else None,
            },
            actual={
                "actual_tools": [s.name for s in (trace.spans if trace else []) if s.span_type == "tool"],
                "final_answer": trace.final_answer if trace else None,
                "status": trace.status if trace else None,
                "model": trace.model if trace else None,
            },
            failure_reason=r.failure_reason or "",
            status="pending",
        )
        db.add(bc)
        db.flush()
        created.append(bc.id)

    db.commit()
    return {
        "run_id": run.id,
        "failed_results": len(results),
        "created": len(created),
        "skipped_duplicates": skipped,
        "badcase_ids": created,
    }


@router.get("")
def list_badcases(
    status: str = Query("pending", pattern="^(pending|accepted|rejected)$"),
    limit: int = Query(50, ge=1, le=200),
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    q = (
        db.query(BadCase)
        .filter(BadCase.tenant_id == tenant.id, BadCase.status == status)
        .order_by(BadCase.created_at.desc())
        .limit(limit)
    )
    return [
        {
            "id": b.id,
            "user_query": b.user_query,
            "expected": b.expected,
            "actual": b.actual,
            "failure_reason": b.failure_reason,
            "status": b.status,
            "created_at": b.created_at,
        }
        for b in q.all()
    ]


class AcceptIn(BaseModel):
    """接受 bad case：把它固化为一条新的 golden case。

    slug 不给就自动用 bc-{id}。
    可以覆写 expected（人工修正后）。
    """
    slug: str | None = None
    description: str | None = None
    expected_tools: list[str] | None = None
    expected_final_answer_contains: list[str] | None = None


@router.post("/{bc_id}/accept")
def accept_badcase(
    bc_id: int,
    payload: AcceptIn,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    bc = (
        db.query(BadCase)
        .filter(BadCase.id == bc_id, BadCase.tenant_id == tenant.id)
        .first()
    )
    if not bc:
        raise HTTPException(404, "bad case 不存在")
    if bc.status != "pending":
        raise HTTPException(400, f"bad case 已是 {bc.status}，不能重复 accept")

    slug = payload.slug or f"bc-{bc.id}"
    expected_tools = payload.expected_tools if payload.expected_tools is not None else bc.expected.get("expected_tools", [])
    expected_kw = payload.expected_final_answer_contains if payload.expected_final_answer_contains is not None else bc.expected.get("expected_final_answer_contains", [])

    # 幂等：同 tenant + 同 user_query 的 active golden case 已存在则复用，不重复创建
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
        return {
            "badcase_id": bc.id,
            "golden_case_id": existing.id,
            "slug": existing.slug,
            "reused_existing": True,
        }

    case = GoldenCase(
        tenant_id=tenant.id,
        slug=slug,
        description=payload.description or f"从 bad case #{bc.id} 转正: {bc.user_query[:80]}",
        user_query=bc.user_query,
        expected_tools=expected_tools,
        expected_final_answer_contains=expected_kw,
        expected_status=bc.expected.get("expected_status", "success"),
        category="from-badcase",
    )
    db.add(case)
    bc.status = "accepted"
    db.commit()
    return {"badcase_id": bc.id, "golden_case_id": case.id, "slug": case.slug}


@router.post("/{bc_id}/reject")
def reject_badcase(
    bc_id: int,
    reason: str = "",
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    bc = (
        db.query(BadCase)
        .filter(BadCase.id == bc_id, BadCase.tenant_id == tenant.id)
        .first()
    )
    if not bc:
        raise HTTPException(404, "bad case 不存在")
    bc.status = "rejected"
    if reason:
        bc.failure_reason = f"{bc.failure_reason}\n[reject reason] {reason}"
    db.commit()
    return {"badcase_id": bc.id, "status": "rejected"}
