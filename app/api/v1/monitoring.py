"""Runtime quality monitoring API."""
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant
from app.database import get_db
from app.models import Trace, Tenant
from app.services.monitoring import aggregate_daily, detect_drift
from app.services.quality_diagnostics import diagnose_trace

router = APIRouter(prefix="/monitoring", tags=["monitoring"])


@router.get("/daily")
def daily_quality(
    days: int = Query(14, ge=1, le=90),
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """Daily-aggregated quality trends: quality_score / error_rate / latency / cost."""
    return aggregate_daily(db, tenant.id, days=days)


@router.get("/drift")
def quality_drift(
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """Detect quality drift today vs past 14 days (|z| > 3)."""
    return detect_drift(db, tenant.id)


class DiagnoseIn(BaseModel):
    limit: int = Query(default=20, ge=1, le=100)
    force: bool = Query(default=False, description="Re-diagnose already-diagnosed traces (use after judge prompt upgrade or correction)")


@router.post("/diagnose")
async def run_diagnostics(
    payload: DiagnoseIn,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """Run hallucination/refusal diagnosis on the most recent N traces (LLM judge, slow).

    Results are stored on trace.quality_diagnostics so aggregation reads them without re-calling the judge.
    Set force=True to skip the "only un-diagnosed" filter (useful after judge prompt upgrade or correction).
    """
    q = db.query(Trace).filter(Trace.tenant_id == tenant.id)
    if not payload.force:
        q = q.filter(Trace.quality_diagnostics.is_(None))
    traces = q.order_by(Trace.id.desc()).limit(payload.limit).all()

    results = []
    for t in traces:
        diag = await diagnose_trace(t)
        t.quality_diagnostics = diag
        db.add(t)
        # Field names aligned with semantics: passed=True = passed check (no hallucination / appropriate refusal)
        results.append({
            "trace_id": t.id,
            "hallucination_passed": diag["hallucination"]["passed"],
            "hallucination_score": diag["hallucination"]["score"],
            "refusal_passed": diag["refusal"]["passed"],
            "refusal_score": diag["refusal"]["score"],
        })
    db.commit()
    return {"diagnosed": len(results), "results": results}
