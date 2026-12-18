"""运行时质量监控 API。"""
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
    """按天聚合的质量趋势：quality_score / error_rate / latency / cost。"""
    return aggregate_daily(db, tenant.id, days=days)


@router.get("/drift")
def quality_drift(
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """检测今天 vs 过去 7 天的质量漂移（|z| > 2 算漂移）。"""
    return detect_drift(db, tenant.id)


class DiagnoseIn(BaseModel):
    limit: int = Query(default=20, ge=1, le=100)


@router.post("/diagnose")
async def run_diagnostics(
    payload: DiagnoseIn,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """对最近 N 条 trace 跑幻觉/拒答诊断（LLM judge，较慢）。

    结果存到 trace.quality_diagnostics，后续聚合直接读，不用重复调 judge。
    """
    traces = (
        db.query(Trace)
        .filter(Trace.tenant_id == tenant.id, Trace.quality_diagnostics.is_(None))
        .order_by(Trace.id.desc())
        .limit(payload.limit)
        .all()
    )
    results = []
    for t in traces:
        diag = await diagnose_trace(t)
        t.quality_diagnostics = diag
        db.add(t)
        results.append({"trace_id": t.id, "hallucination": diag["hallucination"]["passed"], "refusal": diag["refusal"]["passed"]})
    db.commit()
    return {"diagnosed": len(results), "results": results}
