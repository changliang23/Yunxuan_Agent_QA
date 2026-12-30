"""Langfuse connector API: import traces from Langfuse."""
import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant
from app.database import get_db
from app.models import Trace, TraceSpan, Tenant
from app.services.langfuse_connector import fetch_traces_from_langfuse
from app.services.monitoring import compute_quality_score

router = APIRouter(prefix="/langfuse", tags=["langfuse"])


class LangfuseImportIn(BaseModel):
    public_key: str = Field(description="Langfuse public key")
    secret_key: str = Field(description="Langfuse secret key")
    host: str | None = Field(default=None, description="Langfuse host; defaults to the configured value")
    limit: int = Field(default=50, ge=1, le=100)


@router.post("/import")
async def import_from_langfuse(
    payload: LangfuseImportIn,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """Pull the most recent N traces from Langfuse and import them into this system."""
    try:
        traces = await fetch_traces_from_langfuse(
            public_key=payload.public_key,
            secret_key=payload.secret_key,
            host=payload.host,
            limit=payload.limit,
        )
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Langfuse API call failed: {e}")

    imported = 0
    skipped = 0
    for t in traces:
        # Idempotent: skip when the same external_id already exists
        existing = (
            db.query(Trace)
            .filter(Trace.tenant_id == tenant.id, Trace.external_id == t["external_id"])
            .first()
        )
        if existing:
            skipped += 1
            continue

        trace = Trace(
            tenant_id=tenant.id,
            external_id=t["external_id"],
            user_query=t["user_query"],
            final_answer=t["final_answer"],
            status=t["status"],
            model=t["model"],
            total_tokens=t["total_tokens"],
            total_cost_usd=t["total_cost_usd"],
            duration_ms=t["duration_ms"],
        )
        db.add(trace)
        db.flush()

        for span in t["spans"]:
            db.add(TraceSpan(
                trace_id=trace.id,
                sequence=span["sequence"],
                span_type=span["span_type"],
                name=span["name"],
                input=span["input"],
                output=span["output"],
                latency_ms=span["latency_ms"],
                tokens=span["tokens"],
                error=span["error"],
            ))

        db.flush()
        trace.quality_score = compute_quality_score(trace)
        imported += 1

    db.commit()
    return {
        "imported": imported,
        "skipped": skipped,
        "total_fetched": len(traces),
    }
