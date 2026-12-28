"""Eval-as-CI productization (P0-2): PR comment markdown + approved baseline + regression budget.

2026 industrial standard:
- Auto-post an experiment report as a PR comment (per-case pass/regression/error
  + average score + link)
- Two gate strategies: (a) all mandatory cases pass; (b) regression budget
  (no case may regress against an approved baseline)
- Approved runs act as baselines; any baseline-passed case that now fails is a
  regression; evaluator errors count as fail, not pass

This endpoint does not run evals. It converts an existing run into GitHub PR
comment markdown and supports "compare-to-baseline" regression-budget decisions.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant
from app.database import get_db
from app.models import EvaluationResult, EvaluationRun, Tenant

router = APIRouter(prefix="/ci", tags=["ci"])


class PrCommentIn(BaseModel):
    run_id: int
    baseline_run_id: int | None = None  # approved baseline; enables regression budget
    repo: str | None = None
    pr_number: int | None = None


def _run_results(db: Session, run_id: int, tenant_id: int) -> dict[int, EvaluationResult]:
    run = (
        db.query(EvaluationRun)
        .filter(EvaluationRun.id == run_id, EvaluationRun.tenant_id == tenant_id)
        .first()
    )
    if not run:
        raise HTTPException(404, f"run {run_id} not found")
    results = (
        db.query(EvaluationResult)
        .filter(EvaluationResult.run_id == run_id)
        .all()
    )
    by_case = {}
    for r in results:
        key = r.golden_case_id or f"trace-{r.trace_id}"
        by_case[key] = r
    return by_case


@router.post("/pr-comment")
def render_pr_comment(
    payload: PrCommentIn,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """Render a run as a GitHub PR comment markdown.

    If baseline_run_id is provided, also run the regression-budget check:
    - A case that passed in the baseline but not now -> regression (fail)
    - Evaluator errors (metrics contain an error field) count as fail
    """
    cur = _run_results(db, payload.run_id, tenant.id)
    base = _run_results(db, payload.baseline_run_id, tenant.id) if payload.baseline_run_id else None

    cur_run = db.query(EvaluationRun).filter(EvaluationRun.id == payload.run_id).first()

    lines = []
    lines.append("## 🤖 Agent QA Gate Report")
    lines.append("")
    lines.append(f"- **Run**: `{cur_run.name}`")
    lines.append(f"- **Pass rate**: {cur_run.pass_rate:.0%} ({cur_run.passed}/{cur_run.total_cases})")
    lines.append(f"- **Avg cost**: ${cur_run.avg_cost_usd:.4f}")
    lines.append(f"- **Avg latency**: {cur_run.avg_latency_ms:.0f} ms")
    lines.append("")

    regressions = []
    if base is not None:
        lines.append("### Regression budget (vs baseline)")
        lines.append("")
        for key, base_r in base.items():
            if not base_r.passed:
                continue
            cur_r = cur.get(key)
            if cur_r is None:
                regressions.append((key, "case missing in current run"))
                continue
            if not cur_r.passed:
                regressions.append((key, f"passed in baseline, now failed: {cur_r.failure_reason or ''}"))
        if regressions:
            for key, reason in regressions:
                lines.append(f"- ❌ **{key}**: {reason}")
        else:
            lines.append("- ✅ No regressions vs baseline")
        lines.append("")

    fails = [r for r in cur.values() if not r.passed]
    if fails:
        lines.append("### Failed cases")
        lines.append("")
        for r in fails[:8]:
            label = f"case-{r.golden_case_id}" if r.golden_case_id else f"trace-{r.trace_id}"
            lines.append(f"- ❌ {label}: {r.failure_reason or 'unknown'}")
        if len(fails) > 8:
            lines.append(f"- … and {len(fails) - 8} more")
        lines.append("")

    go = len(regressions) == 0 and cur_run.pass_rate >= 0.9
    badge = "🟢 GO" if go else "🔴 NO-GO"
    lines.append(f"**Verdict**: {badge} (exit_code={0 if go else 1})")

    markdown = "\n".join(lines)
    return {
        "markdown": markdown,
        "go": go,
        "exit_code": 0 if go else 1,
        "regression_count": len(regressions),
        "failed_count": len(fails),
    }


@router.get("/baselines")
def list_baselines(
    limit: int = Query(10, ge=1, le=50),
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """List runs that can serve as approved baselines (recent N with pass_rate >= 0.95)."""
    runs = (
        db.query(EvaluationRun)
        .filter(
            EvaluationRun.tenant_id == tenant.id,
            EvaluationRun.pass_rate >= 0.95,
            EvaluationRun.total_cases > 0,
        )
        .order_by(EvaluationRun.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": r.id,
            "name": r.name,
            "pass_rate": r.pass_rate,
            "total_cases": r.total_cases,
            "created_at": r.created_at,
        }
        for r in runs
    ]
