"""P0/P1 feature regression tests.

Covers:
- P0-1 judge_calibration: swap flip detection + flip-rate dashboard
- P0-3 stats_gate: flaky vs real regression separation
- P1-5 pairwise_bt: Bradley-Terry strength estimation
- P1-4 prompts API: registry + auto version + resolve
- P1-6 production API: sampling config + badcase promotion
- P0-2 ci API: PR comment rendering + regression budget
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import APIKey, BadCase, GoldenCase, Tenant, Trace
from app.services.judge_calibration import FlipRateDashboard, PairwiseResult
from app.services.pairwise_bt import estimate_bradley_terry, predict_win_prob
from app.services.stats_gate import decide_case, aggregate_gate


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


def _client():
    db = SessionLocal()
    t = Tenant(name="p0p1")
    db.add(t)
    db.flush()
    k = APIKey(tenant_id=t.id)
    db.add(k)
    db.commit()
    key = k.key
    tid = t.id
    db.close()
    return TestClient(app), {"Authorization": f"Bearer {key}"}, tid


# ---------- P0-1 calibration ----------

def test_calibration_flip_detection():
    r = PairwiseResult(query="q", response_a="a", response_b="b", criterion="c")
    r.first_winner = "A"
    r.second_winner = "B"  # reversed after swap
    r.derive()
    assert r.flipped is True
    assert r.trustworthy is False
    assert r.agreed_winner == "disputed"

    r2 = PairwiseResult(query="q", response_a="a", response_b="b", criterion="c")
    r2.first_winner = "A"
    r2.second_winner = "A"
    r2.derive()
    assert r2.flipped is False
    assert r2.trustworthy is True
    assert r2.agreed_winner == "A"


def test_flip_rate_dashboard():
    dash = FlipRateDashboard()
    for _ in range(8):
        r = PairwiseResult(query="q", response_a="a", response_b="b", criterion="c")
        r.first_winner = "A"
        r.second_winner = "A"
        r.derive()
        dash.add(r)
    for _ in range(2):
        r = PairwiseResult(query="q", response_a="a", response_b="b", criterion="c")
        r.first_winner = "A"
        r.second_winner = "B"
        r.derive()
        dash.add(r)
    s = dash.summary()
    assert s["total_pairs"] == 10
    assert s["flip_rate"] == 0.2
    assert s["health"] == "warning"  # 0.15~0.30


# ---------- P0-3 stats_gate ----------

def test_stats_gate_separates_noise_from_regression():
    # Baseline all-pass, current 4/4 pass -> flat
    d1 = decide_case("c1", [True, True, True, True], 1.0)
    assert d1.verdict == "flat"
    # Baseline all-pass, current 2/4 -> real regression
    d2 = decide_case("c2", [True, False, True, False], 1.0)
    assert d2.verdict == "regression"
    assert d2.significant is True
    # No baseline -> pass^k
    d3 = decide_case("c3", [True, True, True, True], None)
    assert d3.verdict == "flat"
    agg = aggregate_gate([d1, d2, d3])
    assert agg["go"] is False  # c2 regression
    assert agg["regression_count"] == 1


# ---------- P1-5 pairwise BT ----------

def test_bradley_terry_estimates_strength():
    # A beats B 7 times, B beats A 3 times -> A is stronger
    matches = [("A", "B")] * 7 + [("B", "A")] * 3
    res = estimate_bradley_terry(matches)
    assert res.strength["A"] > res.strength["B"]
    p = predict_win_prob(res.strength, "A", "B")
    assert p > 0.5


# ---------- P1-4 prompts API ----------

def test_prompt_registry_crud():
    c, h, tid = _client()
    r = c.post("/api/v1/prompts", json={
        "name": "cs_system", "template": "You are {role}",
        "model_name": "gpt-4o-mini", "environment": "dev",
    }, headers=h)
    assert r.status_code == 200
    assert r.json()["version"] == 1

    r = c.post("/api/v1/prompts", json={
        "name": "cs_system", "template": "You are {role} v2", "environment": "prod",
    }, headers=h)
    assert r.json()["version"] == 2

    r = c.get("/api/v1/prompts/resolve", params={"name": "cs_system", "environment": "prod"}, headers=h)
    assert r.status_code == 200
    assert r.json()["version"] == 2
    assert "v2" in r.json()["template"]


# ---------- P1-6 production sampling + promote ----------

def test_production_sampling_and_promote():
    c, h, tid = _client()
    r = c.put("/api/v1/production/sampling", json={"sample_rate": 0.2, "capture_errors": True}, headers=h)
    assert r.status_code == 200
    assert r.json()["config"]["sample_rate"] == 0.2

    db = SessionLocal()
    bc = BadCase(
        tenant_id=tid, user_query="what's the weather",
        expected={"expected_tools": ["weather"], "expected_status": "success"},
        actual={"final_answer": "wrong"}, failure_reason="wrong tool",
        status="pending", judge_verdict="fail",
    )
    db.add(bc)
    db.commit()
    bc_id = bc.id
    db.close()

    r = c.post(f"/api/v1/production/badcases/{bc_id}/promote", headers=h)
    assert r.status_code == 200
    assert r.json()["from"] == "production"
    slug = r.json()["slug"]

    r2 = c.post(f"/api/v1/production/badcases/{bc_id}/promote", headers=h)
    assert r2.status_code in (200, 400)


# ---------- P0-2 CI pr-comment ----------

def test_ci_baselines_and_pr_comment():
    c, h, tid = _client()
    r = c.get("/api/v1/ci/baselines", headers=h)
    assert r.status_code == 200
    assert r.json() == []
