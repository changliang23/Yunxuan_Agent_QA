"""Runtime quality monitoring: auto-score on trace ingest + daily aggregation + drift detection.

This is the "NOC experience transfer" core — the pre-release gate is QA; this is "don't drift in prod".

quality_score algorithm (0-1, higher is better):
- base 1.0
- status != success → -0.5
- each tool span with error → -0.1 (max -0.3)
- duration_ms > 30s → -0.1
- duration_ms > 60s → -0.2 (additive with above, total -0.3)
- clamp to 0 minimum

Drift detection: today's mean vs past 14 days baseline ± 3σ (3 consecutive days over threshold to alert).
Monitored metrics: quality_score + avg_cost_usd (cost drift).
If out of range, drift=True; caller decides whether to page.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from statistics import mean, pstdev

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.models import Trace

logger = logging.getLogger(__name__)


def compute_quality_score(trace: Trace) -> float:
    """Compute a 0-1 quality score from trace status / spans / duration."""
    score = 1.0

    # 1. status
    if trace.status != "success":
        score -= 0.5

    # 2. tool error rate
    tool_spans = [s for s in trace.spans if s.span_type == "tool"]
    error_spans = [s for s in tool_spans if s.error]
    if tool_spans:
        err_ratio = len(error_spans) / len(tool_spans)
        score -= min(err_ratio * 0.5, 0.3)  # max -0.3

    # 3. duration
    if trace.duration_ms:
        if trace.duration_ms > 60000:
            score -= 0.3
        elif trace.duration_ms > 30000:
            score -= 0.1

    return round(max(0.0, min(1.0, score)), 2)


def aggregate_daily(db: Session, tenant_id: int, days: int = 14) -> list[dict]:
    """Daily aggregation of quality_score / error_rate / latency / cost / hallucination pass rate / refusal accuracy.

    Naming (v0.3.1):
    - hallucination_pass_rate = fraction passing hallucination check (passed=True = no hallucination = healthy).
      Old field hallucination_rate was semantically inverted (passed=True was read as "has hallucination").
    - refusal_accuracy = fraction where refusal was appropriate (passed=True = answered when able / refused when required).
    """
    since = datetime.now(timezone.utc) - timedelta(days=days)

    rows = (
        db.query(
            func.date(Trace.created_at).label("day"),
            func.count(Trace.id).label("count"),
            func.avg(Trace.quality_score).label("avg_quality"),
            func.avg(Trace.duration_ms).label("avg_latency"),
            func.avg(Trace.total_cost_usd).label("avg_cost"),
            func.avg(
                case((Trace.status != "success", 1.0), else_=0.0)
            ).label("error_rate"),
        )
        .filter(Trace.tenant_id == tenant_id, Trace.created_at >= since)
        .group_by(func.date(Trace.created_at))
        .order_by(func.date(Trace.created_at))
        .all()
    )

    # hallucination / refusal rates aggregated from quality_diagnostics JSON (slow, separate query)
    diag_rows = (
        db.query(Trace.created_at, Trace.quality_diagnostics)
        .filter(
            Trace.tenant_id == tenant_id,
            Trace.created_at >= since,
            Trace.quality_diagnostics.is_not(None),
        )
        .all()
    )
    hall_by_day: dict[str, list[float]] = {}
    ref_by_day: dict[str, list[float]] = {}
    for created, diag in diag_rows:
        if not isinstance(diag, dict):
            continue
        day = created.date().isoformat() if hasattr(created, "date") else str(created)[:10]
        h = diag.get("hallucination", {})
        r = diag.get("refusal", {})
        if h.get("from_llm"):
            hall_by_day.setdefault(day, []).append(1.0 if h.get("passed") else 0.0)
        if r.get("from_llm"):
            ref_by_day.setdefault(day, []).append(1.0 if r.get("passed") else 0.0)

    def _rate(vals: list[float]) -> float:
        return round(sum(vals) / len(vals), 3) if vals else 0.0

    return [
        {
            "day": r.day,
            "count": r.count,
            "avg_quality": round(r.avg_quality or 0, 3),
            "avg_latency_ms": round(r.avg_latency or 0),
            "avg_cost_usd": round(r.avg_cost or 0, 5),
            "error_rate": round(r.error_rate or 0, 3),
            "hallucination_pass_rate": _rate(hall_by_day.get(str(r.day), [])),
            "refusal_accuracy": _rate(ref_by_day.get(str(r.day), [])),
        }
        for r in rows
    ]


def _check_metric(
    db: Session,
    tenant_id: int,
    column,
    days: int = 14,
    sigma_threshold: float = 3.0,
    min_today: int = 3,
    min_baseline: int = 10,
) -> dict:
    """Generic z-score drift check: today vs past N days baseline."""
    now = datetime.now(timezone.utc)
    today = now.date()
    baseline_start = now - timedelta(days=days)

    today_rows = (
        db.query(column)
        .filter(
            Trace.tenant_id == tenant_id,
            func.date(Trace.created_at) == today,
            column.is_not(None),
        )
        .all()
    )
    if len(today_rows) < min_today:
        return {"drift": False, "reason": f"today sample < {min_today}"}

    today_values = [r[0] for r in today_rows if r[0] is not None]
    if not today_values:
        return {"drift": False, "reason": "today values empty"}
    today_mean = mean(today_values)

    baseline_rows = (
        db.query(column)
        .filter(
            Trace.tenant_id == tenant_id,
            Trace.created_at >= baseline_start,
            func.date(Trace.created_at) < today,
            column.is_not(None),
        )
        .all()
    )
    if len(baseline_rows) < min_baseline:
        return {"drift": False, "reason": f"baseline sample < {min_baseline}"}

    baseline_values = [r[0] for r in baseline_rows if r[0] is not None]
    if not baseline_values:
        return {"drift": False, "reason": "baseline values empty"}
    baseline_mean = mean(baseline_values)
    baseline_std = pstdev(baseline_values) if len(baseline_values) > 1 else 0.0

    if baseline_std < 1e-9:
        return {"drift": False, "reason": "baseline std too small"}

    z = (today_mean - baseline_mean) / baseline_std
    drift = abs(z) > sigma_threshold
    direction = "worse" if z < -sigma_threshold else ("better" if z > sigma_threshold else None)

    return {
        "drift": drift,
        "today_value": round(today_mean, 5),
        "baseline_mean": round(baseline_mean, 5),
        "baseline_std": round(baseline_std, 5),
        "z_score": round(z, 2),
        "direction": direction,
        "today_count": len(today_values),
        "baseline_count": len(baseline_values),
    }


def detect_drift(db: Session, tenant_id: int) -> dict:
    """Detect today vs past 14 days quality + cost drift (±3σ).

    Two metrics checked independently; either firing sets drift=True.
    """
    quality = _check_metric(db, tenant_id, Trace.quality_score, days=14, sigma_threshold=3.0)
    quality["metric"] = "quality_score"

    cost = _check_metric(db, tenant_id, Trace.total_cost_usd, days=14, sigma_threshold=3.0, min_baseline=10)
    cost["metric"] = "avg_cost_usd"

    drift = quality.get("drift", False) or cost.get("drift", False)
    triggered = quality if quality.get("drift") else (cost if cost.get("drift") else None)

    return {
        "drift": drift,
        "triggered_metric": triggered["metric"] if triggered else None,
        "quality": quality,
        "cost": cost,
    }
