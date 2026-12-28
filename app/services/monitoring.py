"""运行时质量监控：trace 入库自动打分 + 按天聚合 + 漂移检测。

这是"NOC 经验迁移"的核心——上线前门禁是质检，这里是线上别漂移。

quality_score 算法（0-1，越高越好）：
- 基础分 1.0
- status != success → -0.5
- 每个 tool span 有 error → -0.1（最多扣 0.3）
- duration_ms > 30s → -0.1
- duration_ms > 60s → -0.2（叠加上面 -0.1 共 -0.3）
- 低于 0 截断到 0

漂移检测：对比今天均值 vs 过去 7 天同时期均值 ± 2σ。
超出范围就返回 drift=True，由调用方决定是否推飞书。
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
    """根据 trace 的 status / spans / 耗时自动算一个 0-1 质量分。"""
    score = 1.0

    # 1. 状态
    if trace.status != "success":
        score -= 0.5

    # 2. tool 错误率
    tool_spans = [s for s in trace.spans if s.span_type == "tool"]
    error_spans = [s for s in tool_spans if s.error]
    if tool_spans:
        err_ratio = len(error_spans) / len(tool_spans)
        score -= min(err_ratio * 0.5, 0.3)  # 最多扣 0.3

    # 3. 耗时
    if trace.duration_ms:
        if trace.duration_ms > 60000:
            score -= 0.3
        elif trace.duration_ms > 30000:
            score -= 0.1

    return round(max(0.0, min(1.0, score)), 2)


def aggregate_daily(db: Session, tenant_id: int, days: int = 14) -> list[dict]:
    """Daily aggregation: quality_score / error_rate / latency / cost / hallucination pass rate / refusal accuracy.

    Naming note (v0.3.1):
    - hallucination_pass_rate = fraction that passed hallucination check (passed=True = no hallucination = healthy).
      The old field name hallucination_rate was semantically inverted (passed=True was read as "has hallucination").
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
            # error_rate: status != success 的比例
            func.avg(
                case((Trace.status != "success", 1.0), else_=0.0)
            ).label("error_rate"),
        )
        .filter(Trace.tenant_id == tenant_id, Trace.created_at >= since)
        .group_by(func.date(Trace.created_at))
        .order_by(func.date(Trace.created_at))
        .all()
    )

    # 幻觉/拒答率从 quality_diagnostics JSON 聚合（慢，单独查）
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


def detect_drift(db: Session, tenant_id: int) -> dict:
    """检测今天 vs 过去 7 天的质量漂移。

    返回:
    {
        "drift": bool,
        "metric": "quality_score" | "error_rate" | null,
        "today_value": float,
        "baseline_mean": float,
        "baseline_std": float,
        "z_score": float,
        "direction": "worse" | "better" | null,
    }
    """
    now = datetime.now(timezone.utc)
    today = now.date()
    week_ago = now - timedelta(days=7)

    # 今天的数据
    today_rows = (
        db.query(Trace.quality_score, Trace.status)
        .filter(
            Trace.tenant_id == tenant_id,
            func.date(Trace.created_at) == today,
            Trace.quality_score.is_not(None),
        )
        .all()
    )
    if len(today_rows) < 3:
        return {"drift": False, "reason": "today sample < 3"}

    today_quality = mean(r[0] for r in today_rows)

    # 过去 7 天（不含今天）的基线
    baseline_rows = (
        db.query(Trace.quality_score)
        .filter(
            Trace.tenant_id == tenant_id,
            Trace.created_at >= week_ago,
            func.date(Trace.created_at) < today,
            Trace.quality_score.is_not(None),
        )
        .all()
    )
    if len(baseline_rows) < 7:
        return {"drift": False, "reason": "baseline sample < 7"}

    baseline_values = [r[0] for r in baseline_rows]
    baseline_mean = mean(baseline_values)
    baseline_std = pstdev(baseline_values) if len(baseline_values) > 1 else 0.0

    if baseline_std < 0.01:
        return {"drift": False, "reason": "baseline std too small"}

    z = (today_quality - baseline_mean) / baseline_std
    drift = abs(z) > 2.0
    direction = "worse" if z < -2.0 else ("better" if z > 2.0 else None)

    return {
        "drift": drift,
        "metric": "quality_score",
        "today_value": round(today_quality, 3),
        "baseline_mean": round(baseline_mean, 3),
        "baseline_std": round(baseline_std, 3),
        "z_score": round(z, 2),
        "direction": direction,
        "today_count": len(today_rows),
        "baseline_count": len(baseline_rows),
    }
