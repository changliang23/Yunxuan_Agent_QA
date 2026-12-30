"""Gate observability layer + risk weights (P0-1 / P0-2 / P1-2).

Two-layer gate design (from the LSEG assessment model 2.0 -> 3.0 ideas):
- Operating metrics (operating): directly decide go/no-go, e.g. pass_rate, cost, latency.
- Observation metrics (observation): report-only, e.g. quality drift, hallucination rate,
  refusal accuracy, effective intercept rate. When drift triggers, they land in the
  `observations` block for human decision-making, NOT in `reasons` -- this avoids treating
  "prod noise" as a release blocker (Goodhart trap: probe samples can masquerade as golden).

Risk weights (P1-2): pass_rate becomes a weighted average; P0 intent (severity=critical) x10.
One failed critical case outweighs ten passing medium cases.
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.models import BadCase
from app.services import monitoring

logger = logging.getLogger(__name__)


# severity -> weight mapping (P0 intent x10)
_SEVERITY_WEIGHTS: dict[str, float] = {
    "critical": 10.0,
    "high": 3.0,
    "medium": 1.0,
    "low": 0.3,
}


def severity_weight(severity: str | None) -> float:
    """Derive weight from severity; unknown values fall back to medium (1.0)."""
    if not severity:
        return 1.0
    return _SEVERITY_WEIGHTS.get(severity.lower(), 1.0)


def effective_weight(case) -> float:
    """case.weight explicitly overrides; if empty/0, derive from severity."""
    if case is None:
        return 1.0
    w = getattr(case, "weight", None)
    if w is not None and w > 0:
        return float(w)
    return severity_weight(getattr(case, "severity", None))


def weighted_pass_rate(items: list[dict[str, Any]]) -> float:
    """items: [{case, result:{passed}}]. Weighted pass rate = sum(weight*passed)/sum(weight).

    Degrades to plain pass_rate when all cases are medium; a critical failure pulls it down sharply.
    """
    total_w = 0.0
    passed_w = 0.0
    for i in items:
        w = effective_weight(i.get("case"))
        total_w += w
        if i.get("result", {}).get("passed"):
            passed_w += w
    if total_w <= 0:
        return 0.0
    return round(passed_w / total_w, 4)


def build_observations(db: Session, tenant_id: int) -> dict[str, Any]:
    """Assemble the observation-layer metrics (report-only, never block).

    Contains:
    - drift: whether quality/cost triggered +-3 sigma drift
    - today: latest day quality score, error rate, hallucination rate, refusal accuracy
    - baseline_window: 14-day window sample count (judges whether observation is trustworthy)
    """
    try:
        daily = monitoring.aggregate_daily(db, tenant_id, days=14)
    except Exception as e:
        logger.warning(f"[observations] aggregate_daily failed: {e}")
        daily = []

    try:
        drift = monitoring.detect_drift(db, tenant_id)
    except Exception as e:
        logger.warning(f"[observations] detect_drift failed: {e}")
        drift = {"drift": False, "triggered_metric": None}

    today = daily[-1] if daily else {}
    baseline_n = sum(d.get("count", 0) for d in daily[:-1]) if len(daily) > 1 else 0

    return {
        "layer": "observation",  # distinct from the operating layer
        "blocks_release": False,  # key: observation metrics never block release
        "drift": {
            "triggered": bool(drift.get("drift")),
            "metric": drift.get("triggered_metric"),
            "quality_score": (drift.get("quality") or {}).get("score"),
            "cost_usd": (drift.get("cost") or {}).get("score"),
        },
        "today": {
            "day": today.get("day"),
            "count": today.get("count", 0),
            "avg_quality": today.get("avg_quality"),
            "error_rate": today.get("error_rate"),
            "hallucination_pass_rate": today.get("hallucination_pass_rate"),
            "refusal_accuracy": today.get("refusal_accuracy"),
        },
        "baseline": {"days": len(daily), "baseline_samples": baseline_n},
    }


def compute_intercept_rate(db: Session, tenant_id: int) -> dict[str, Any]:
    """Effective intercept rate (P0-2 reverse metric).

    Definition: badcases caught by the eval net pre-release / all online badcase signals.
    - Numerator: badcases graduated (accepted) from eval-net failures.
    - Denominator: all tenant badcases (including failures that leaked to prod traffic).

    High intercept rate = dense eval net; low = many issues only discovered in prod.
    A reverse metric: never blocks release, but exposes eval coverage blind spots.
    """
    total_bad = db.query(BadCase).filter(BadCase.tenant_id == tenant_id).count()
    if total_bad == 0:
        return {"blocked_rate": None, "blocked": 0, "total": 0, "note": "no badcase samples"}

    accepted = (
        db.query(BadCase)
        .filter(BadCase.tenant_id == tenant_id, BadCase.status == "accepted")
        .count()
    )
    rate = round(accepted / total_bad, 4)
    return {
        "blocked_rate": rate,
        "blocked": accepted,
        "total": total_bad,
        "direction": "higher_is_better",
        "note": "accepted=caught by eval net; total=all badcase signals",
    }
