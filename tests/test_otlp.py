"""OTLP receiver unit tests."""
from __future__ import annotations

from app.services.otlp import parse_otlp_json


def _make_payload(spans: list[dict]) -> dict:
    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "weather-bot"}}
                    ]
                },
                "scopeSpans": [
                    {"scope": {"name": "my-agent"}, "spans": spans}
                ],
            }
        ]
    }


def _make_span(
    name: str,
    *,
    trace_id: str = "abc123",
    start_ns: int = 1_000_000_000,
    end_ns: int = 1_500_000_000,
    status_code: int = 1,
    kind: str = "SPAN_KIND_INTERNAL",
    attributes: list | None = None,
) -> dict:
    return {
        "traceId": trace_id,
        "spanId": "span-" + name,
        "name": name,
        "startTimeUnixNano": str(start_ns),
        "endTimeUnixNano": str(end_ns),
        "status": {"code": status_code},
        "kind": kind,
        "attributes": attributes or [],
    }


def test_empty_payload():
    assert parse_otlp_json({}) == []
    assert parse_otlp_json({"resourceSpans": []}) == []


def test_single_trace_basic():
    payload = _make_payload([
        _make_span("query", attributes=[{"key": "query", "value": {"stringValue": "Beijing weather"}}]),
        _make_span("search", start_ns=1_500_000_000, end_ns=2_000_000_000),
    ])
    traces = parse_otlp_json(payload)
    assert len(traces) == 1
    t = traces[0]
    assert t["trace_fields"]["external_id"] == "abc123"
    assert t["trace_fields"]["user_query"] == "Beijing weather"
    assert t["trace_fields"]["status"] == "success"
    assert t["trace_fields"]["service_name"] == "weather-bot"
    assert len(t["spans"]) == 2
    # 500ms
    assert abs(t["trace_fields"]["duration_ms"] - 1000.0) < 1.0


def test_error_span_marks_trace_failure():
    payload = _make_payload([
        _make_span("ok"),
        _make_span("fail", status_code=2),
    ])
    traces = parse_otlp_json(payload)
    assert traces[0]["trace_fields"]["status"] == "failure"
    assert traces[0]["spans"][1]["error"] is not None


def test_multiple_traces_in_same_payload():
    payload = _make_payload([
        _make_span("one", trace_id="trace-A"),
        _make_span("two", trace_id="trace-B"),
    ])
    traces = parse_otlp_json(payload)
    assert len(traces) == 2
    ids = {t["trace_fields"]["external_id"] for t in traces}
    assert ids == {"trace-A", "trace-B"}


def test_llm_span_detected_from_attributes():
    payload = _make_payload([
        _make_span(
            "llm-call",
            attributes=[
                {"key": "gen_ai.request.model", "value": {"stringValue": "gpt-4o"}}
            ],
        ),
    ])
    traces = parse_otlp_json(payload)
    assert traces[0]["trace_fields"]["model"] == "gpt-4o"
    assert traces[0]["spans"][0]["span_type"] == "llm"


def test_span_sorted_by_start_time():
    payload = _make_payload([
        _make_span("late", start_ns=3_000_000_000, end_ns=4_000_000_000),
        _make_span("early", start_ns=1_000_000_000, end_ns=2_000_000_000),
    ])
    traces = parse_otlp_json(payload)
    assert traces[0]["spans"][0]["name"] == "early"
    assert traces[0]["spans"][1]["name"] == "late"
