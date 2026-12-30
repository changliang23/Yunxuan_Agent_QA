"""End-to-end tests: trace ingest -> golden case -> evaluation -> batch/gate/compare."""
import pytest
from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import APIKey, Tenant


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture
def client_with_key():
    db = SessionLocal()
    tenant = Tenant(name="test")
    db.add(tenant)
    db.flush()
    key = APIKey(tenant_id=tenant.id)
    db.add(key)
    db.commit()
    k = key.key
    db.close()
    return TestClient(app), {"Authorization": f"Bearer {k}"}


def _mk_golden(c, h, slug, query, tools=None, contains=None):
    r = c.post("/api/v1/golden", json={
        "slug": slug,
        "description": slug,
        "user_query": query,
        "expected_tools": tools or [],
        "expected_final_answer_contains": contains or [],
    }, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _mk_trace(c, h, ext_id, query, tools=None, answer="", status="success", model=None, cost=0.0, dur=100):
    spans = [{"sequence": i + 1, "span_type": "tool", "name": t, "input": {}} for i, t in enumerate(tools or [])]
    r = c.post("/api/v1/traces", json={
        "external_id": ext_id,
        "user_query": query,
        "final_answer": answer,
        "status": status,
        "model": model,
        "total_cost_usd": cost,
        "duration_ms": dur,
        "spans": spans,
    }, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_health():
    c = TestClient(app)
    r = c.get("/api/v1/health")
    assert r.status_code == 200


def test_trace_ingest_and_list(client_with_key):
    c, h = client_with_key
    r = c.post("/api/v1/traces", json={
        "external_id": "t-1",
        "user_query": "test",
        "status": "success",
        "spans": [{"sequence": 1, "span_type": "tool", "name": "search", "input": {}}],
    }, headers=h)
    assert r.status_code == 201
    trace_id = r.json()["id"]

    r = c.get("/api/v1/traces", headers=h)
    assert len(r.json()) == 1

    # Idempotent
    c.post("/api/v1/traces", json={
        "external_id": "t-1", "user_query": "test", "status": "success",
    }, headers=h)
    assert len(c.get("/api/v1/traces", headers=h).json()) == 1


def test_evaluation_pass(client_with_key):
    c, h = client_with_key
    _mk_golden(c, h, "weather", "Beijing weather", tools=["weather"], contains=["Beijing"])
    tid = _mk_trace(c, h, "t-eval", "Beijing weather", tools=["weather"], answer="Beijing overcast today")

    r = c.post("/api/v1/evaluations/trace", json={"trace_id": tid}, headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["passed"] is True
    assert body["metrics"]["tool_selection_accuracy"] == 1.0


def test_evaluation_fail_missing_tool(client_with_key):
    c, h = client_with_key
    _mk_golden(c, h, "weather", "Beijing weather", tools=["weather", "calculator"])
    tid = _mk_trace(c, h, "t-fail", "Beijing weather", tools=["weather"])

    r = c.post("/api/v1/evaluations/trace", json={"trace_id": tid}, headers=h)
    body = r.json()
    assert body["passed"] is False
    assert "calculator" in body["failure_reason"]


def test_batch_evaluate(client_with_key):
    c, h = client_with_key
    _mk_golden(c, h, "w1", "Beijing weather", tools=["weather"])
    _mk_golden(c, h, "w2", "Shanghai weather", tools=["weather"])
    t1 = _mk_trace(c, h, "b-1", "Beijing weather", tools=["weather"])
    t2 = _mk_trace(c, h, "b-2", "Shanghai weather", tools=["weather", "calculator"])  # Extra tool not in expected; still passes (not required to match exactly)
    t3 = _mk_trace(c, h, "b-3", "unregistered question", tools=[])

    r = c.post("/api/v1/evaluations/batch", json={"trace_ids": [t1, t2, t3]}, headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 2
    assert body["passed"] == 2
    assert body["unmatched_trace_ids"] == [t3]
    assert body["exit_code"] == 0


def test_gate_fail_below_threshold(client_with_key):
    c, h = client_with_key
    _mk_golden(c, h, "w1", "Beijing weather", tools=["weather", "calculator"])
    t1 = _mk_trace(c, h, "g-1", "Beijing weather", tools=["weather"])  # Missing calculator -> fail
    t2 = _mk_trace(c, h, "g-2", "Shanghai weather", tools=["weather"])  # No matching golden

    r = c.post("/api/v1/evaluations/gate", json={
        "trace_ids": [t1, t2],
        "min_pass_rate": 1.0,
    }, headers=h)
    body = r.json()
    assert body["passed"] is False
    assert body["exit_code"] == 1
    assert body["pass_rate"] == 0.0
    assert len(body["failures"]) >= 1


def test_gate_pass(client_with_key):
    c, h = client_with_key
    _mk_golden(c, h, "w1", "Beijing weather", tools=["weather"])
    _mk_golden(c, h, "w2", "Shanghai weather", tools=["weather"])
    t1 = _mk_trace(c, h, "ok-1", "Beijing weather", tools=["weather"])
    t2 = _mk_trace(c, h, "ok-2", "Shanghai weather", tools=["weather"])

    r = c.post("/api/v1/evaluations/gate", json={
        "trace_ids": [t1, t2],
        "min_pass_rate": 1.0,
    }, headers=h)
    body = r.json()
    assert body["passed"] is True
    assert body["exit_code"] == 0
    assert body["pass_rate"] == 1.0


def test_runs_list_and_detail(client_with_key):
    c, h = client_with_key
    _mk_golden(c, h, "w1", "Beijing weather", tools=["weather"])
    t1 = _mk_trace(c, h, "r-1", "Beijing weather", tools=["weather"])
    c.post("/api/v1/evaluations/gate", json={"trace_ids": [t1]}, headers=h)

    runs = c.get("/api/v1/evaluations/runs", headers=h).json()
    assert len(runs) == 1
    run_id = runs[0]["id"]

    detail = c.get(f"/api/v1/evaluations/runs/{run_id}", headers=h).json()
    assert detail["total"] == 1
    assert len(detail["results"]) == 1


def test_compare_models(client_with_key):
    c, h = client_with_key
    _mk_golden(c, h, "w1", "Beijing weather", tools=["weather"])
    # Two models run the same question
    t1 = _mk_trace(c, h, "m-a-1", "Beijing weather", tools=["weather"], model="qwen-plus", cost=0.001, dur=300)
    t2 = _mk_trace(c, h, "m-b-1", "Beijing weather", tools=["weather", "calculator"], model="gpt-4o", cost=0.01, dur=800)

    # Run one batch to evaluate both
    c.post("/api/v1/evaluations/batch", json={"trace_ids": [t1, t2]}, headers=h)

    r = c.get("/api/v1/evaluations/compare", headers=h)
    assert r.status_code == 200
    models = {m["model"]: m for m in r.json()["models"]}
    assert "qwen-plus" in models
    assert "gpt-4o" in models
    assert models["qwen-plus"]["pass_rate"] == 1.0
    # gpt-4o calls an extra calculator; our evaluator only requires expected_tools to be present, not to match exactly -> also passes
    assert models["gpt-4o"]["pass_rate"] == 1.0
