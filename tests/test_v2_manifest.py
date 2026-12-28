"""V2 regression guardrails: run manifest snapshot + backflow causal extraction (English port).

- manifest: each eval run freezes golden version set / judge prompt hash / judge model
- backflow: extracts causal triplet from metrics["judge_details"] list
  (fixes old bug where code read non-existent metrics["judge"])
"""
import hashlib

import pytest
from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import (
    APIKey, BadCase, EvaluationResult, EvaluationRun, GoldenCase, Tenant, Trace, TraceSpan,
)
from app.services.llm_judge import JUDGE_SYSTEM_PROMPT


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture
def client_with_key():
    db = SessionLocal()
    tenant = Tenant(name="test-v2")
    db.add(tenant)
    db.flush()
    key = APIKey(tenant_id=tenant.id)
    db.add(key)
    db.commit()
    k = key.key
    tid = tenant.id
    db.close()
    return TestClient(app), {"Authorization": f"Bearer {k}"}, tid


def _mk_golden(db, tid, slug, query, tools):
    c = GoldenCase(
        tenant_id=tid, slug=slug, description=slug, user_query=query,
        expected_tools=tools, expected_final_answer_contains=[],
        expected_status="success", category="general",
    )
    db.add(c)
    db.flush()
    return c


def test_run_manifest_frozen(client_with_key):
    """After a batch eval, run detail must return the three-piece snapshot."""
    c, h, tid = client_with_key
    db = SessionLocal()
    case = _mk_golden(db, tid, "m-case", "beijing weather", ["weather"])

    # trace: expected tool weather, but actually called search (hard-rule fail)
    trace = Trace(tenant_id=tid, external_id="m-t1", user_query="beijing weather",
                  final_answer="", status="success", model="gpt-4o-mini",
                  total_tokens=100, total_cost_usd=0.0, duration_ms=80)
    db.add(trace)
    db.flush()
    db.add(TraceSpan(trace_id=trace.id, sequence=1, span_type="tool", name="search", input={}, output={}))
    db.commit()
    trace_id = trace.id
    db.close()

    r = c.post("/api/v1/evaluations/batch",
               json={"trace_ids": [trace_id]}, headers=h)
    assert r.status_code == 200, r.text
    run_id = r.json()["run_id"]

    detail = c.get(f"/api/v1/evaluations/runs/{run_id}", headers=h).json()
    manifest = detail["manifest"]
    assert manifest["judge_prompt_hash"] == hashlib.sha256(
        JUDGE_SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:12]
    assert manifest["judge_model"]
    assert any(g["slug"] == "m-case" and g["version"] == 1 for g in manifest["golden_cases"])


def test_backflow_extracts_causal_from_judge_details(client_with_key):
    """Old bug: backflow read metrics["judge"] (doesn't exist) → all three fields empty.
    After fix: takes first fail/unknown item from metrics["judge_details"] list.
    """
    c, h, tid = client_with_key
    db = SessionLocal()
    case = _mk_golden(db, tid, "b-case", "weather", ["weather"])
    trace = Trace(tenant_id=tid, external_id="b-t1", user_query="weather",
                  final_answer="wrong", status="success", model="gpt-4o-mini",
                  total_tokens=50, total_cost_usd=0.0, duration_ms=50)
    db.add(trace)
    db.flush()

    # manually build a run + failed result with causal triplet in judge_details
    run = EvaluationRun(tenant_id=tid, name="backflow-test", total_cases=1,
                        passed=0, failed=1, pass_rate=0.0, avg_cost_usd=0.0,
                        avg_latency_ms=50.0)
    db.add(run)
    db.flush()
    db.add(EvaluationResult(
        run_id=run.id, golden_case_id=case.id, trace_id=trace.id,
        passed=False,
        metrics={
            "judge_enabled": True,
            "judge_passed": False,
            "judge_details": [
                {"name": "factual accuracy", "passed": False, "score": 0.2,
                 "reasoning": "temperature wrong", "from_llm": True,
                 "causal_mechanism": "missing weather tool call",
                 "evidence": {"expected": "weather", "actual": "search"},
                 "judge_verdict": "fail"},
            ],
        },
        failure_reason="judge: [factual accuracy] temperature wrong",
    ))
    db.commit()
    run_id = run.id
    trace_id = trace.id
    db.close()

    r = c.post(f"/api/v1/badcases/runs/{run_id}/backflow", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 1

    db = SessionLocal()
    bc = db.query(BadCase).filter(BadCase.trace_id == trace_id).first()
    assert bc is not None
    assert bc.causal_mechanism == "missing weather tool call"
    assert bc.evidence == {"expected": "weather", "actual": "search"}
    assert bc.judge_verdict == "fail"
    db.close()
