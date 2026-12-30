"""Bad case backflow: evaluation-failed traces → human review → graduate to golden case."""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant
from app.database import get_db
from app.models import (
    BadCase, EvaluationResult, EvaluationRun, GoldenCase, Trace, Tenant,
)
from app.services.badcase_clustering import cluster_pending_badcases

router = APIRouter(prefix="/badcases", tags=["badcases"])


@router.post("/runs/{run_id}/backflow")
def backflow_run(
    run_id: int,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """Flow all failed results from a run into bad cases (pending state).

    Skips if a bad case already exists for the same trace_id.
    """
    run = (
        db.query(EvaluationRun)
        .filter(EvaluationRun.id == run_id, EvaluationRun.tenant_id == tenant.id)
        .first()
    )
    if not run:
        raise HTTPException(404, "run not found")

    results = (
        db.query(EvaluationResult)
        .filter(EvaluationResult.run_id == run.id, EvaluationResult.passed.is_(False))
        .all()
    )

    created = []
    skipped = 0
    for r in results:
        # skip if a bad case already exists for this trace (any status)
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

        # Extract judge causal analysis from EvaluationResult.metrics (Trace2Skill A- mode).
        # evaluator writes per-criterion judge results into metrics["judge_details"] list,
        # each item with causal_mechanism / evidence / judge_verdict. Take the first fail/unknown
        # item as the causal source for this trace; if all pass or judge disabled, verdict stays pending.
        metrics = r.metrics if isinstance(r.metrics, dict) else {}
        judge_details = metrics.get("judge_details") or []
        causal = ""
        evidence = {}
        verdict = "pending"
        for d in judge_details:
            if not isinstance(d, dict):
                continue
            dv = d.get("judge_verdict")
            if dv in ("fail", "unknown"):
                causal = d.get("causal_mechanism", "") or ""
                evidence = d.get("evidence", {}) or {}
                verdict = dv
                break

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
            causal_mechanism=causal or None,
            evidence=evidence or None,
            judge_verdict=verdict,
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
            "causal_mechanism": b.causal_mechanism,
            "evidence": b.evidence,
            "judge_verdict": b.judge_verdict,
            "status": b.status,
            "created_at": b.created_at,
        }
        for b in q.all()
    ]


class AcceptIn(BaseModel):
    """Accept a bad case: freeze it as a new golden case.

    slug defaults to bc-{id} if not given.
    expected can be overridden (after human correction).
    """
    slug: str | None = None
    description: str | None = None
    expected_tools: list[str] | None = None
    expected_final_answer_contains: list[str] | None = None


@router.post("/cluster-triage")
def cluster_triage(
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """Auto-cluster pending badcases (P1-1), return clusters sorted by size desc.

    Same-root-cause badcases land in one bucket; triage handles a cluster at a time.
    """
    clusters = cluster_pending_badcases(db, tenant.id)
    return {
        "total_pending": sum(c["size"] for c in clusters),
        "cluster_count": len(clusters),
        "clusters": clusters,
    }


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
        raise HTTPException(404, "bad case not found")
    if bc.status != "pending":
        raise HTTPException(400, f"bad case is already {bc.status}, cannot accept twice")

    slug = payload.slug or f"bc-{bc.id}"
    expected_tools = payload.expected_tools if payload.expected_tools is not None else bc.expected.get("expected_tools", [])
    expected_kw = payload.expected_final_answer_contains if payload.expected_final_answer_contains is not None else bc.expected.get("expected_final_answer_contains", [])

    # idempotent: reuse existing active golden case for same tenant + user_query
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
        description=payload.description or f"Graduated from bad case #{bc.id}: {bc.user_query[:80]}",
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
        raise HTTPException(404, "bad case not found")
    bc.status = "rejected"
    if reason:
        bc.failure_reason = f"{bc.failure_reason}\n[reject reason] {reason}"
    db.commit()
    return {"badcase_id": bc.id, "status": "rejected"}
