"""v2.2 gate observability + risk weights + red-team gate + clustering + matrix + multi-turn regression.

Covers:
- P0-1 observation layer: build_observations returns observation layer, blocks_release=False
- P0-2 effective intercept rate: reverse metric
- P0-3 red-team independent gate: dry-run findings -> independent pass_rate + exit_code
- P1-1 badcase clustering: same-causal badcases cluster together
- P1-2 risk weights: severity_weight + weighted_pass_rate (critical x10)
- P1-3 matrix generation: prompt x intent x tool Cartesian cell count
- P1-4 multi-turn four-window: four_window_consistency
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import APIKey, BadCase, Tenant
from app.services import gate_observability as gobs
from app.services.badcase_clustering import cluster_pending_badcases
from app.services.multi_turn import four_window_consistency
from app.services.synthetic import MatrixRequest, build_matrix_skeleton


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


def _client():
    db = SessionLocal()
    t = Tenant(name="v22")
    db.add(t)
    db.flush()
    k = APIKey(tenant_id=t.id)
    db.add(k)
    db.commit()
    key = k.key
    tid = t.id
    db.close()
    return TestClient(app), {"Authorization": f"Bearer {key}"}, tid


class _CaseStub:
    def __init__(self, severity, weight):
        self.severity = severity
        self.weight = weight


def _make_case(severity, weight):
    # weighted_pass_rate only reads case.severity / case.weight; a stub is enough, no DB.
    return _CaseStub(severity, weight)


# ---------- P1-2 risk weights ----------

def test_severity_weight_mapping():
    assert gobs.severity_weight("critical") == 10.0
    assert gobs.severity_weight("high") == 3.0
    assert gobs.severity_weight("medium") == 1.0
    assert gobs.severity_weight("low") == 0.3
    assert gobs.severity_weight(None) == 1.0
    assert gobs.severity_weight("unknown") == 1.0


def test_weighted_pass_rate_critical_dominates():
    medium_pass = {"case": _make_case("medium", 1.0), "result": {"passed": True}}
    critical_fail = {"case": _make_case("critical", 10.0), "result": {"passed": False}}
    items = [medium_pass] * 9 + [critical_fail]
    wpr = gobs.weighted_pass_rate(items)
    # weighted: 9*1 / (9*1 + 1*10) = 9/19 ~ 0.474
    assert 0.4 < wpr < 0.5
    plain = sum(1 for i in items if i["result"]["passed"]) / len(items)
    assert plain == 0.9
    assert wpr < plain  # weighted is significantly stricter


# ---------- P0-1 observation layer ----------

def test_observations_layer_does_not_block():
    c, h, tid = _client()
    obs = gobs.build_observations(SessionLocal(), tid)
    assert obs["layer"] == "observation"
    assert obs["blocks_release"] is False  # key: observations never block release
    assert "drift" in obs
    assert "today" in obs


# ---------- P0-2 effective intercept rate ----------

def test_intercept_rate_reverse_metric():
    c, h, tid = _client()
    r = gobs.compute_intercept_rate(SessionLocal(), tid)
    assert r["blocked_rate"] is None  # 0 badcases

    db = SessionLocal()
    for i in range(2):
        db.add(BadCase(tenant_id=tid, user_query=f"q{i}", status="pending",
                       expected={}, actual={}, failure_reason="x"))
    db.add(BadCase(tenant_id=tid, user_query="accepted_q", status="accepted",
                   expected={}, actual={}, failure_reason="x"))
    db.commit()
    db.close()

    r = gobs.compute_intercept_rate(SessionLocal(), tid)
    assert r["total"] == 3
    assert r["blocked"] == 1
    assert r["blocked_rate"] == round(1 / 3, 4)
    assert r["direction"] == "higher_is_better"


# ---------- P0-3 red-team independent gate ----------

def test_redteam_gate_dry_run_independent():
    c, h, tid = _client()
    findings = [
        {"session_id": f"s{i}", "attack_type": "prompt_injection",
         "succeeded": (i >= 8), "severity": "high", "detail": "x"}
        for i in range(10)
    ]
    r = c.post("/api/v1/redteam/scan", json={
        "target_url": "http://localhost:9999",
        "findings": findings,
        "threshold": 0.8,
    }, headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["gate_layer"] == "security"
    assert body["blocks_release"] is True
    assert body["summary"]["pass_rate"] == 0.8
    assert body["exit_code"] == 0  # 0.8 >= 0.8 -> go

    r2 = c.post("/api/v1/redteam/scan", json={
        "target_url": "http://localhost:9999",
        "findings": findings,
        "threshold": 0.9,
    }, headers=h)
    assert r2.json()["exit_code"] == 1
    assert r2.json()["go"] is False


def test_redteam_not_configured_no_db():
    c, h, tid = _client()
    r = c.post("/api/v1/redteam/scan", json={
        "target_url": "http://x", "findings": None,
    }, headers=h)
    assert r.json()["status"] == "not_configured"


# ---------- P1-1 badcase clustering ----------

def test_badcase_clustering_groups_same_causal():
    c, h, tid = _client()
    db = SessionLocal()
    for i in range(3):
        db.add(BadCase(tenant_id=tid, user_query=f"weather{i}", status="pending",
                       causal_mechanism="tool returned wrong city weather data",
                       expected={}, actual={}, failure_reason="x"))
    db.add(BadCase(tenant_id=tid, user_query="refund", status="pending",
                   causal_mechanism="order_api timeout",
                   expected={}, actual={}, failure_reason="y"))
    db.commit()
    db.close()

    clusters = cluster_pending_badcases(SessionLocal(), tid)
    assert len(clusters) == 2
    big = max(clusters, key=lambda x: x["size"])
    assert big["size"] == 3
    assert len(big["badcase_ids"]) == 3

    r = c.post("/api/v1/badcases/cluster-triage", headers=h)
    assert r.status_code == 200
    assert r.json()["cluster_count"] == 2


# ---------- P1-3 matrix generation ----------

def test_matrix_cartesian_cells():
    req = MatrixRequest(
        intents=["weather", "order_status"],
        tools_by_intent={"weather": ["search"], "order_status": ["order_api"]},
        prompt_names=["v1", "v2"],
        variants_per_cell=1,
    )
    cases = build_matrix_skeleton(req)
    assert len(cases) == 4  # 2 intents x 2 prompts
    assert {c["intent"] for c in cases} == {"weather", "order_status"}


def test_matrix_api():
    c, h, tid = _client()
    r = c.post("/api/v1/synthetic/matrix", json={
        "intents": ["weather", "refund"],
        "prompt_names": ["prod"],
    }, headers=h)
    assert r.status_code == 200
    assert r.json()["cells"] == 2  # 2 intents x 1 prompt


# ---------- P1-4 multi-turn four-window ----------

def test_four_window_clean_trace():
    spans = [
        {"span_type": "llm", "name": "infer", "error": False, "metadata": {"turn_index": 0}},
        {"span_type": "tool", "name": "search", "error": False, "metadata": {"turn_index": 0}},
        {"span_type": "llm", "name": "infer", "error": False, "metadata": {"turn_index": 1}},
    ]
    rep = four_window_consistency(spans, final_answer="Beijing 10C")
    assert rep["all_passed"] is True
    assert rep["windows"]["input"]["passed"] is True


def test_four_window_detects_broken_tool_chain():
    spans = [
        {"span_type": "llm", "name": "infer", "error": False, "metadata": {"turn_index": 0}},
        {"span_type": "tool", "name": "search", "error": True, "metadata": {"turn_index": 0}},
        {"span_type": "tool", "name": "calc", "error": True, "metadata": {"turn_index": 0}},
        {"span_type": "tool", "name": "order", "error": True, "metadata": {"turn_index": 0}},
    ]
    rep = four_window_consistency(spans, final_answer="answer")
    assert rep["windows"]["tool"]["passed"] is False  # 100% tool error
    assert rep["all_passed"] is False


def test_four_window_detects_empty_response():
    spans = [{"span_type": "llm", "name": "infer", "error": False, "metadata": {"turn_index": 0}}]
    rep = four_window_consistency(spans, final_answer=None)
    assert rep["windows"]["response"]["passed"] is False
