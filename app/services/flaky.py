"""Flaky case detection & quarantine (ported from the main project).

Verdict taxonomy (mutually exclusive, priority from high to low):
- STABLE: pass_rate >= 0.95 and flips <= 1
- FLAKY: pass_rate in [0.5, 0.95) and flips >= 2 (classic flake, environment/timing issue)
- FLAKY_WHEN_LOADED: pass_rate >= 0.8 but duration max/min > 3x (load-sensitive)
- CONSISTENTLY_FAILING: pass_rate < 0.2 (real bug, do not quarantine)
- INSUFFICIENT_DATA: < 5 runs, not enough data
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class FlakyVerdict(str, Enum):
    STABLE = "stable"
    FLAKY = "flaky"
    FLAKY_WHEN_LOADED = "flaky_when_loaded"
    CONSISTENTLY_FAILING = "consistently_failing"
    INSUFFICIENT_DATA = "insufficient_data"


class ExecutionSample(BaseModel):
    run_id: str | int
    passed: bool
    duration_ms: float = 0.0
    created_at: datetime | None = None


class FlakyDetectionInput(BaseModel):
    case_id: str
    history: list[ExecutionSample] = Field(default_factory=list)


class FlakyVerdictResult(BaseModel):
    case_id: str
    verdict: FlakyVerdict
    total_runs: int
    passed_count: int
    pass_rate: float
    state_flip_count: int
    consecutive_passes: int = 0
    consecutive_failures: int = 0
    duration_ratio_max_min: float = 1.0
    should_quarantine: bool = False
    reason: str = ""


# 2026 industry-standard thresholds
MIN_RUNS_FOR_CLASSIFICATION = 5
STABLE_PASS_RATE = 0.95
STABLE_MAX_FLIPS = 1
FLAKY_MIN_PASS_RATE = 0.5
FLAKY_MIN_FLIPS = 2
FLAKY_WHEN_LOADED_PASS_RATE = 0.8
FLAKY_WHEN_LOADED_DURATION_RATIO = 3.0
CONSISTENT_FAILING_PASS_RATE = 0.2


class FlakyDetector:
    """Stateless detector: pure function, takes history, returns a verdict."""

    def detect(self, inp: FlakyDetectionInput | dict[str, Any]) -> FlakyVerdictResult:
        if isinstance(inp, dict):
            inp = FlakyDetectionInput(**inp)

        history = inp.history
        total = len(history)

        if total < MIN_RUNS_FOR_CLASSIFICATION:
            return FlakyVerdictResult(
                case_id=inp.case_id,
                verdict=FlakyVerdict.INSUFFICIENT_DATA,
                total_runs=total,
                passed_count=sum(1 for h in history if h.passed),
                pass_rate=0.0,
                state_flip_count=0,
                reason=f"only {total} runs (< {MIN_RUNS_FOR_CLASSIFICATION}), need more signal",
            )

        passed_count = sum(1 for h in history if h.passed)
        pass_rate = passed_count / total

        ordered = self._sort_history(history)
        flips = sum(
            1 for i in range(1, len(ordered))
            if ordered[i].passed != ordered[i - 1].passed
        )

        consec_passes, consec_failures = self._trailing_streak(ordered)
        duration_ratio = self._duration_ratio(ordered)

        verdict, reason = self._classify(
            pass_rate=pass_rate,
            flips=flips,
            duration_ratio=duration_ratio,
        )

        should_quarantine = self.quarantine_recommendation(verdict)

        return FlakyVerdictResult(
            case_id=inp.case_id,
            verdict=verdict,
            total_runs=total,
            passed_count=passed_count,
            pass_rate=round(pass_rate, 4),
            state_flip_count=flips,
            consecutive_passes=consec_passes,
            consecutive_failures=consec_failures,
            duration_ratio_max_min=round(duration_ratio, 2),
            should_quarantine=should_quarantine,
            reason=reason,
        )

    @staticmethod
    def _sort_history(history: list[ExecutionSample]) -> list[ExecutionSample]:
        def key(s: ExecutionSample) -> datetime:
            return s.created_at or datetime(1970, 1, 1, tzinfo=timezone.utc)
        return sorted(history, key=key)

    @staticmethod
    def _trailing_streak(ordered: list[ExecutionSample]) -> tuple[int, int]:
        if not ordered:
            return 0, 0
        last_passed = ordered[-1].passed
        streak = 0
        for h in reversed(ordered):
            if h.passed == last_passed:
                streak += 1
            else:
                break
        if last_passed:
            return streak, 0
        return 0, streak

    @staticmethod
    def _duration_ratio(ordered: list[ExecutionSample]) -> float:
        durs = [h.duration_ms for h in ordered if h.duration_ms and h.duration_ms > 0]
        if len(durs) < 2:
            return 1.0
        lo, hi = min(durs), max(durs)
        if lo <= 0:
            return 1.0
        return hi / lo

    @staticmethod
    def _classify(*, pass_rate: float, flips: int, duration_ratio: float) -> tuple[FlakyVerdict, str]:
        if pass_rate < CONSISTENT_FAILING_PASS_RATE:
            return (
                FlakyVerdict.CONSISTENTLY_FAILING,
                f"pass_rate={pass_rate:.2f} < {CONSISTENT_FAILING_PASS_RATE} — real product failure",
            )

        if pass_rate >= FLAKY_WHEN_LOADED_PASS_RATE and duration_ratio > FLAKY_WHEN_LOADED_DURATION_RATIO:
            return (
                FlakyVerdict.FLAKY_WHEN_LOADED,
                f"pass_rate={pass_rate:.2f} but duration max/min={duration_ratio:.1f}x > {FLAKY_WHEN_LOADED_DURATION_RATIO}x — timing flake under load",
            )

        if pass_rate >= FLAKY_MIN_PASS_RATE and flips >= FLAKY_MIN_FLIPS:
            return (
                FlakyVerdict.FLAKY,
                f"pass_rate={pass_rate:.2f} with {flips} state flips — classic flaky",
            )

        if pass_rate >= STABLE_PASS_RATE and flips <= STABLE_MAX_FLIPS:
            return (
                FlakyVerdict.STABLE,
                f"pass_rate={pass_rate:.2f} with {flips} flips — healthy",
            )

        if pass_rate < FLAKY_MIN_PASS_RATE:
            return (
                FlakyVerdict.CONSISTENTLY_FAILING,
                f"pass_rate={pass_rate:.2f} < {FLAKY_MIN_PASS_RATE} — fails more often than passes",
            )

        return (
            FlakyVerdict.FLAKY,
            f"pass_rate={pass_rate:.2f} with {flips} flips — borderline but flipping",
        )

    @staticmethod
    def quarantine_recommendation(verdict: FlakyVerdict) -> bool:
        return verdict in (FlakyVerdict.FLAKY, FlakyVerdict.FLAKY_WHEN_LOADED)


def detect_flaky_across_cases(
    executions_by_case: dict[str, list[dict[str, Any]]],
    detector: FlakyDetector | None = None,
) -> list[FlakyVerdictResult]:
    """Batch run: {case_id: [sample, ...]} -> [verdict, ...]."""
    det = detector or FlakyDetector()
    results = []
    for case_id, samples in executions_by_case.items():
        try:
            inp = FlakyDetectionInput(
                case_id=case_id,
                history=[ExecutionSample(**s) for s in samples],
            )
            results.append(det.detect(inp))
        except Exception as e:
            logger.warning(f"[flaky] detect failed for case={case_id}: {e}")
    return results


class FlakyQuarantine:
    """Quarantine list: in-memory storage, cleared on restart. Can be replaced with a DB table later."""

    def __init__(self) -> None:
        self._store: dict[str, str] = {}

    def add(self, case_id: str, reason: str = "") -> None:
        self._store[case_id] = reason or "quarantined"
        logger.info(f"[flaky] quarantine add case={case_id}")

    def remove(self, case_id: str) -> bool:
        existed = self._store.pop(case_id, None) is not None
        if existed:
            logger.info(f"[flaky] quarantine remove case={case_id}")
        return existed

    def is_quarantined(self, case_id: str) -> bool:
        return case_id in self._store

    def list_all(self) -> list[dict[str, str]]:
        return [{"case_id": cid, "reason": reason} for cid, reason in sorted(self._store.items())]

    def __len__(self) -> int:
        return len(self._store)

    def __contains__(self, case_id: str) -> bool:
        return self.is_quarantined(case_id)


_quarantine_singleton: FlakyQuarantine | None = None


def get_flaky_quarantine() -> FlakyQuarantine:
    global _quarantine_singleton
    if _quarantine_singleton is None:
        _quarantine_singleton = FlakyQuarantine()
    return _quarantine_singleton


def get_detector() -> FlakyDetector:
    return FlakyDetector()
