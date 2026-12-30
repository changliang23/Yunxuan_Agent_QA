from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant
from app.database import get_db
from app.models import Trace, TraceSpan, Tenant
from app.schemas.trace import TraceIn, TraceOut
from app.services.monitoring import compute_quality_score

router = APIRouter(prefix="/traces", tags=["traces"])


@router.post("", response_model=TraceOut, status_code=status.HTTP_201_CREATED)
def ingest_trace(
    payload: TraceIn,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """Receive one complete trace reported by an external Agent."""
    # Idempotent: repeated reports of the same external_id return the existing record
    existing = (
        db.query(Trace)
        .filter(Trace.tenant_id == tenant.id, Trace.external_id == payload.external_id)
        .first()
    )
    if existing:
        return existing

    trace = Trace(
        tenant_id=tenant.id,
        external_id=payload.external_id,
        session_id=payload.session_id,
        user_query=payload.user_query,
        final_answer=payload.final_answer,
        status=payload.status,
        model=payload.model,
        total_tokens=payload.total_tokens,
        total_cost_usd=payload.total_cost_usd,
        duration_ms=payload.duration_ms,
    )
    db.add(trace)
    db.flush()

    for span in payload.spans:
        db.add(TraceSpan(
            trace_id=trace.id,
            sequence=span.sequence,
            span_type=span.span_type,
            name=span.name,
            input=span.input,
            output=span.output,
            latency_ms=span.latency_ms,
            tokens=span.tokens,
            error=span.error,
        ))

    # Auto-compute quality score (requires spans to already be in the session)
    db.flush()
    trace.quality_score = compute_quality_score(trace)

    db.commit()
    db.refresh(trace)
    return trace


@router.get("", response_model=list[TraceOut])
def list_traces(
    limit: int = 20,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """List the most recent traces for the current tenant."""
    return (
        db.query(Trace)
        .filter(Trace.tenant_id == tenant.id)
        .order_by(Trace.created_at.desc())
        .limit(limit)
        .all()
    )
