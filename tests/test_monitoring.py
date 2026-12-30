"""Runtime quality monitoring tests."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.database import SessionLocal
from app.models import Tenant, Trace, TraceSpan
from app.services.monitoring import aggregate_daily, compute_quality_score, detect_drift


def _make_trace(tenant_id, status="success", duration_ms=5000, has_error_span=False, days_ago=0, idx=0):
    db = SessionLocal()
    t = Trace(
        tenant_id=tenant_id,
        external_id=f"mon-test-{idx}-{days_ago}-{status}-{has_error_span}",
        user_query="test",
        final_answer="ok",
        status=status,
        model="test-model",
        total_tokens=100,
        total_cost_usd=0.001,
        duration_ms=duration_ms,
    )
    if days_ago:
        t.created_at = datetime.now(timezone.utc) - timedelta(days=days_ago)
    db.add(t)
    db.flush()
    db.add(TraceSpan(
        trace_id=t.id, sequence=0, span_type="tool", name="search",
        input={}, output={}, latency_ms=100, tokens=10,
        error="timeout" if has_error_span else None,
    ))
    db.flush()
    t.quality_score = compute_quality_score(t)
    db.commit()
    trace_id = t.id
    db.close()
    return trace_id


def _tenant_id():
    db = SessionLocal()
    t = db.query(Tenant).first()
    tid = t.id if t else None
    db.close()
    return tid


def test_quality_score_success():
    tid = _tenant_id()
    idx = 0
    _make_trace(tid, status="success", duration_ms=5000, idx=idx)
    db = SessionLocal()
    t = db.query(Trace).filter(Trace.external_id == f"mon-test-{idx}-0-success-False").first()
    assert t.quality_score == 1.0
    db.close()


def test_quality_score_failure_status():
    tid = _tenant_id()
    idx = 1
    _make_trace(tid, status="failure", idx=idx)
    db = SessionLocal()
    t = db.query(Trace).filter(Trace.external_id == f"mon-test-{idx}-0-failure-False").first()
    assert t.quality_score == 0.5
    db.close()


def test_quality_score_with_tool_error():
    tid = _tenant_id()
    idx = 2
    _make_trace(tid, has_error_span=True, idx=idx)
    db = SessionLocal()
    t = db.query(Trace).filter(Trace.external_id == f"mon-test-{idx}-0-success-True").first()
    # 1.0 - 0.3 (tool error, capped) = 0.7
    # 1.0 - 0.3 (tool error, capped) = 0.7
    assert t.quality_score == 0.7
    db.close()


def test_quality_score_slow_trace():
    tid = _tenant_id()
    idx = 3
    _make_trace(tid, duration_ms=45000, idx=idx)
    db = SessionLocal()
    t = db.query(Trace).filter(Trace.external_id == f"mon-test-{idx}-0-success-False").first()
    assert t.quality_score == 0.9
    db.close()


def test_quality_score_very_slow():
    tid = _tenant_id()
    idx = 4
    _make_trace(tid, duration_ms=90000, idx=idx)
    db = SessionLocal()
    t = db.query(Trace).filter(Trace.external_id == f"mon-test-{idx}-0-success-False").first()
    assert t.quality_score == 0.7
    db.close()


def test_aggregate_daily():
    tid = _tenant_id()
    db = SessionLocal()
    result = aggregate_daily(db, tid, days=7)
    assert isinstance(result, list)
    if result:
        assert "avg_quality" in result[0]
        assert "error_rate" in result[0]
    db.close()


def test_drift_returns_dict():
    tid = _tenant_id()
    db = SessionLocal()
    result = detect_drift(db, tid)
    assert isinstance(result, dict)
    assert "drift" in result
    db.close()

