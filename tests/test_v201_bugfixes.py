"""V0.3.1 hidden bug fix regression tests (English overseas port).

Covers:
- P0-1 hallucination_rate → hallucination_pass_rate field rename
- P1-1 schedules auth isolation
- P1-2 diagnose force parameter
- P2-2 synthetic ratio normalization
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import APIKey, Tenant, Trace


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


def _mk_key(tenant_name: str = "test"):
    """Create tenant + API key, return (TestClient, headers, tenant_id)."""
    db = SessionLocal()
    t = Tenant(name=tenant_name)
    db.add(t)
    db.flush()
    k = APIKey(tenant_id=t.id)
    db.add(k)
    db.commit()
    tid = t.id
    key = k.key
    db.close()
    return TestClient(app), {"Authorization": f"Bearer {key}"}, tid


# ---------- P0-1: field rename ----------

def test_daily_returns_pass_rate_not_bad_rate():
    """daily aggregation must return hallucination_pass_rate, not hallucination_rate."""
    from app.services.monitoring import aggregate_daily

    c, h, tid = _mk_key()
    db = SessionLocal()
    tr = Trace(
        tenant_id=tid,
        external_id="v031-t1",
        user_query="q",
        final_answer="a",
        status="success",
        model="m",
        total_tokens=10,
        total_cost_usd=0.001,
        duration_ms=100,
        quality_score=0.9,
        quality_diagnostics={
            "hallucination": {"score": 0.0, "passed": True, "from_llm": True},
            "refusal": {"score": 1.0, "passed": True, "from_llm": True},
        },
    )
    db.add(tr)
    db.commit()
    db.close()

    db = SessionLocal()
    result = aggregate_daily(db, tid, days=7)
    db.close()

    assert len(result) == 1
    row = result[0]
    assert "hallucination_rate" not in row, "old field hallucination_rate still present"
    assert "hallucination_pass_rate" in row, "new field hallucination_pass_rate missing"
    assert row["hallucination_pass_rate"] == 1.0
    assert row["refusal_accuracy"] == 1.0


# ---------- P1-1: schedules auth isolation ----------

def test_schedules_requires_auth():
    """No API key → /schedules must not return 200."""
    c = TestClient(app)
    r = c.get("/api/v1/schedules")
    assert r.status_code != 200, "no API key yet /schedules returned 200"
    assert r.status_code in (401, 403, 422)


def test_schedules_tenant_isolation():
    """Tenant A's job is invisible and undeletable by Tenant B."""
    c_a, h_a, tid_a = _mk_key("alice")
    c_b, h_b, tid_b = _mk_key("bob")

    r = c_a.post("/api/v1/schedules", json={
        "job_id": "alice-nightly",
        "cron_expr": "daily:03:00",
        "suite_slug": "suite-a",
    }, headers=h_a)
    assert r.status_code == 200

    r = c_a.get("/api/v1/schedules", headers=h_a)
    assert len(r.json()["jobs"]) == 1

    r = c_b.get("/api/v1/schedules", headers=h_b)
    assert len(r.json()["jobs"]) == 0

    r = c_b.delete("/api/v1/schedules/alice-nightly", headers=h_b)
    assert r.status_code == 404

    r = c_a.delete("/api/v1/schedules/alice-nightly", headers=h_a)
    assert r.status_code == 200


# ---------- P1-2: diagnose force ----------

def test_diagnose_force_skips_filter(monkeypatch):
    """force=True should re-diagnose already-diagnosed traces; force=False should skip."""
    from app.api.v1 import monitoring as monitoring_api

    c, h, tid = _mk_key()

    db = SessionLocal()
    tr = Trace(
        tenant_id=tid,
        external_id="v031-diag",
        user_query="q",
        final_answer="a",
        status="success",
        model="m",
        total_tokens=10,
        total_cost_usd=0.001,
        duration_ms=100,
        quality_diagnostics={"hallucination": {"passed": True}, "refusal": {"passed": True}},
    )
    db.add(tr)
    db.commit()
    db.close()

    async def fake_diagnose(trace):
        return {
            "hallucination": {"score": 0.1, "passed": False, "from_llm": True, "reasoning": "fake"},
            "refusal": {"score": 0.9, "passed": True, "from_llm": True, "reasoning": "fake"},
            "tool_error_rate": 0.0,
        }

    monkeypatch.setattr(monitoring_api, "diagnose_trace", fake_diagnose)

    r = c.post("/api/v1/monitoring/diagnose", json={"limit": 5}, headers=h)
    assert r.status_code == 200
    assert r.json()["diagnosed"] == 0

    r = c.post("/api/v1/monitoring/diagnose", json={"limit": 5, "force": True}, headers=h)
    assert r.status_code == 200
    assert r.json()["diagnosed"] == 1
    result = r.json()["results"][0]
    assert "hallucination_passed" in result
    assert "hallucination_score" in result
    assert "refusal_passed" in result
    assert "refusal_score" in result
    assert "hallucination" not in result
    assert "refusal" not in result


# ---------- P2-2: synthetic ratio normalization ----------

def test_synthetic_ratio_normalized(monkeypatch):
    """Ratios not summing to 1 are auto-normalized, no error."""
    from app.services import synthetic as synthetic_service

    c, h, tid = _mk_key()

    async def fake_generate(req):
        class Result:
            generated = 2
            accepted = 2
            rejected = 0
            cases = [
                {"case_id": "syn-1", "description": "d", "user_query": "u", "expected_tools": []},
                {"case_id": "syn-2", "description": "d", "user_query": "u", "expected_tools": []},
            ]
            errors = []
        return Result()

    # Patch the name where the API module looks it up (it was imported via
    # `from app.services.synthetic import generate_cases`), not the service
    # module attribute itself.
    from app.api.v1 import synthetic as synthetic_api
    monkeypatch.setattr(synthetic_api, "generate_cases", fake_generate)

    r = c.post("/api/v1/synthetic/generate", json={
        "domain_description": "weather assistant",
        "count": 2,
        "easy_ratio": 0.4,
        "medium_ratio": 0.4,
        "hard_ratio": 0.4,
    }, headers=h)
    assert r.status_code == 200
    assert r.json()["generated"] == 2
