"""OpenTelemetry OTLP/HTTP receiver (Category C, simplified JSON edition).

Accepts OTLP/HTTP JSON encoding (Content-Type: application/json) and converts the
user's resourceSpans into the QA platform's Trace + spans structure.

Reference format: https://github.com/open-telemetry/opentelemetry-proto/blob/main/opentelemetry/proto/collector/trace/v1/trace_service.proto

No protobuf dependency; only the JSON encoding channel is supported (the otel exporter can switch to it).
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def _extract_service_name(resource: dict[str, Any]) -> str:
    """Extract service.name from resource.attributes."""
    for attr in resource.get("attributes", []) or []:
        if attr.get("key") == "service.name":
            val = attr.get("value", {})
            return val.get("stringValue") or val.get("intValue") or "unknown"
    return "unknown"


def _extract_user_query(span: dict[str, Any]) -> str:
    """Extract the user's raw query from span.attributes (convention: query / input / user_query keys)."""
    for attr in span.get("attributes", []) or []:
        key = attr.get("key", "")
        if key in ("query", "input", "user_query", "gen_ai.prompt.0.content"):
            val = attr.get("value", {})
            text = val.get("stringValue") or val.get("intValue") or ""
            if text:
                return str(text)[:500]
    return ""


def _span_to_qa_span(span: dict[str, Any], sequence: int) -> dict[str, Any]:
    """Convert a single OTLP span into a QA span structure."""
    start_ns = int(span.get("startTimeUnixNano") or 0)
    end_ns = int(span.get("endTimeUnixNano") or 0)
    latency_ms = (end_ns - start_ns) / 1_000_000 if start_ns and end_ns else 0.0

    status = span.get("status", {}) or {}
    error = None
    if status.get("code") == 2:  # STATUS_CODE_ERROR
        error = status.get("message") or span.get("kind") or "error"

    span_kind = span.get("kind", "SPAN_KIND_UNSPECIFIED")
    # Simplified mapping: CLIENT / INTERNAL -> tool, SERVER -> thought, llm when gen_ai.system is present
    span_type = "tool"
    if span_kind == "SPAN_KIND_SERVER":
        span_type = "thought"
    for attr in span.get("attributes", []) or []:
        if attr.get("key") in ("gen_ai.system", "gen_ai.request.model"):
            span_type = "llm"
            break

    return {
        "sequence": sequence,
        "span_type": span_type,
        "name": span.get("name", ""),
        "input": {},
        "output": None,
        "latency_ms": latency_ms,
        "tokens": None,
        "error": error,
    }


def parse_otlp_json(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """OTLP JSON payload -> list of QA Traces.

    Returns [{trace_fields, spans}, ...]; the structure matches langfuse.map_langfuse_trace.
    """
    traces = []
    resource_spans = payload.get("resourceSpans") or []

    for rs in resource_spans:
        resource = rs.get("resource") or {}
        service_name = _extract_service_name(resource)

        for scope_spans in rs.get("scopeSpans") or []:
            spans = scope_spans.get("spans") or []
            if not spans:
                continue

            # Group by traceId (in theory, spans in the same resourceSpans may belong to multiple traces)
            by_trace: dict[str, list[dict]] = {}
            for span in spans:
                tid = span.get("traceId", "unknown")
                by_trace.setdefault(tid, []).append(span)

            for trace_id, span_list in by_trace.items():
                # Sort by startTime
                span_list.sort(key=lambda s: int(s.get("startTimeUnixNano") or 0))

                qa_spans = [_span_to_qa_span(s, i) for i, s in enumerate(span_list)]

                # Trace-level fields
                first = span_list[0]
                last = span_list[-1]
                start_ns = int(first.get("startTimeUnixNano") or 0)
                end_ns = int(last.get("endTimeUnixNano") or 0)
                duration_ms = (end_ns - start_ns) / 1_000_000

                user_query = _extract_user_query(first) or first.get("name", "")

                # Status: any span error -> failure
                has_error = any(s.get("status", {}).get("code") == 2 for s in span_list)

                # Extract model from any llm span
                model = None
                for s in span_list:
                    for attr in s.get("attributes", []) or []:
                        if attr.get("key") == "gen_ai.request.model":
                            model = attr.get("value", {}).get("stringValue")
                            break
                    if model:
                        break

                traces.append({
                    "trace_fields": {
                        "external_id": trace_id,
                        "session_id": None,
                        "user_query": user_query,
                        "final_answer": None,
                        "status": "failure" if has_error else "success",
                        "model": model,
                        "total_tokens": 0,
                        "total_cost_usd": 0.0,
                        "duration_ms": duration_ms,
                        "source": "otlp",
                        "service_name": service_name,
                    },
                    "spans": qa_spans,
                })

    logger.info(f"[OTLP] parsed {len(traces)} traces")
    return traces
