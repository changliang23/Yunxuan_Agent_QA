"""OTLP/HTTP receiver endpoint (native OpenTelemetry ingestion)."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Request

from app.services.audit import get_audit_logger
from app.services.otlp import parse_otlp_json

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/otlp/v1", tags=["otlp"])


@router.post("/traces")
async def receive_traces(request: Request):
    """Receive traces in OTLP/HTTP JSON format.

    Example OTEL exporter configuration:
    ```yaml
    exporters:
      otlphttp:
        endpoint: http://qa-api/otlp/v1
        headers:
          X-QA-Tenant: my-tenant
    ```
    """
    try:
        payload: dict[str, Any] = await request.json()
    except Exception as e:
        return {"error": f"invalid json: {e}", "accepted": 0}

    traces = parse_otlp_json(payload)

    tenant_id = request.headers.get("X-QA-Tenant")
    get_audit_logger().log(
        "otlp_received",
        tenant_id=tenant_id,
        description=f"OTLP received {len(traces)} traces",
        details={"count": len(traces)},
    )

    return {
        "accepted": len(traces),
        "parced_traces": [
            {
                "trace_id": t["trace_fields"]["external_id"],
                "spans": len(t["spans"]),
                "status": t["trace_fields"]["status"],
            }
            for t in traces
        ],
    }
