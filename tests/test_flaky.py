"""Flaky detection & reliability metric unit tests."""
from __future__ import annotations

from datetime import datetime, timezone

from app.services.flaky import (
    ExecutionSample,
    FlakyDetector,
    FlakyVerdict,
    detect_flaky_across_cases,
    get_flaky_quarantine,
)
from app.services.reliability import (
    evaluate_reliability,
    is_flaky,
    pass_at_1,
    pass_power_k,
    reliability_score,
)


# ---------- reliability_metrics ----------

def test_pass_at_1():
    assert pass_at_1([True, True, False]) == 2 / 3
    assert pass_at_1([]) == 0.0
    assert pass_at_1([True, True, True]) == 1.0


def test_pass_power_k():
    assert pass_power_k([True, True, True]) == 1.0
    assert pass_power_k([True, False, True]) == 0.0
    assert pass_power_k([]) == 0.0


def test_reliability_score():
    # All pass: pass^k / pass@1 = 1.0 / 1.0 = 1.0
    assert reliability_score([True, True, True]) == 1.0
    # 2/3 pass but not all-pass: 0 / 0.67 = 0.0
    assert reliability_score([True, False, True]) == 0.0
    # All fail: pass@1=0 -> 0.0
    assert reliability_score([False, False]) == 0.0


def test_is_flaky():
    # pass@1=0.67 but not all-pass -> flaky
    assert is_flaky([True, False, True]) is True
    # pass@1=1.0 (all pass) -> not flaky
    assert is_flaky([True, True, True]) is False
    # pass@1=0.33 (below min) -> not flaky (it would not pass anyway)
    assert is_flaky([True, False, False]) is False


def test_evaluate_reliability():
    histories = {
        "case_a": [True, True, True, True, True],   # all pass, stable
        "case_b": [True, False, True, False, True],  # flaky
        "case_c": [False, False, False, False, False],  # all fail
    }
    report = evaluate_reliability(histories)
    assert report.case_count == 3
    assert report.k_runs == 5
    assert report.flaky_count == 1  # Only case_b
    assert report.stable_count == 1  # Only case_a


# ---------- FlakyDetector ----------

def _sample(passed: bool, duration_ms: float = 100.0, idx: int = 0) -> ExecutionSample:
    return ExecutionSample(
        run_id=idx,
        passed=passed,
        duration_ms=duration_ms,
        created_at=datetime(2026, 12, 1, 12, 0, idx, tzinfo=timezone.utc),
    )


def test_insufficient_data():
    det = FlakyDetector()
    result = det.detect({"case_id": "x", "history": [_sample(True, idx=i) for i in range(3)]})
    assert result.verdict == FlakyVerdict.INSUFFICIENT_DATA
    assert result.should_quarantine is False


def test_stable():
    det = FlakyDetector()
    # 5 runs all pass; durations are stable
    history = [_sample(True, duration_ms=100 + i, idx=i) for i in range(5)]
    result = det.detect({"case_id": "stable", "history": history})
    assert result.verdict == FlakyVerdict.STABLE
    assert result.should_quarantine is False


def test_classic_flaky():
    det = FlakyDetector()
    # 5 runs: pass-fail-pass-fail-pass; 3/5 pass rate, 4 flips
    history = [
        _sample(True, idx=0),
        _sample(False, idx=1),
        _sample(True, idx=2),
        _sample(False, idx=3),
        _sample(True, idx=4),
    ]
    result = det.detect({"case_id": "flaky", "history": history})
    assert result.verdict == FlakyVerdict.FLAKY
    assert result.should_quarantine is True


def test_flaky_when_loaded():
    det = FlakyDetector()
    # 5 runs all pass, but durations jitter 10x (100ms vs 1000ms)
    history = [
        _sample(True, duration_ms=100, idx=0),
        _sample(True, duration_ms=105, idx=1),
        _sample(True, duration_ms=1000, idx=2),  # Slower under load
        _sample(True, duration_ms=100, idx=3),
        _sample(True, duration_ms=110, idx=4),
    ]
    result = det.detect({"case_id": "loaded", "history": history})
    assert result.verdict == FlakyVerdict.FLAKY_WHEN_LOADED
    assert result.should_quarantine is True


def test_consistently_failing():
    det = FlakyDetector()
    # 5 runs all fail -> real bug, not quarantined
    history = [_sample(False, idx=i) for i in range(5)]
    result = det.detect({"case_id": "bug", "history": history})
    assert result.verdict == FlakyVerdict.CONSISTENTLY_FAILING
    assert result.should_quarantine is False


def test_batch_detect():
    results = detect_flaky_across_cases({
        "stable_case": [{"run_id": i, "passed": True, "duration_ms": 100} for i in range(5)],
        "bug_case": [{"run_id": i, "passed": False, "duration_ms": 100} for i in range(5)],
    })
    assert len(results) == 2
    verdicts = {r.case_id: r.verdict for r in results}
    assert verdicts["stable_case"] == FlakyVerdict.STABLE
    assert verdicts["bug_case"] == FlakyVerdict.CONSISTENTLY_FAILING


def test_quarantine_store():
    q = get_flaky_quarantine()
    q.add("case_xyz", "classic flaky")
    assert "case_xyz" in q
    assert q.is_quarantined("case_xyz") is True
    listed = q.list_all()
    assert any(r["case_id"] == "case_xyz" for r in listed)
    q.remove("case_xyz")
    assert "case_xyz" not in q
