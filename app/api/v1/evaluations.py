from datetime import datetime, timezone
import hashlib

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import case, func, Integer
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant
from app.config import settings
from app.database import get_db
from app.models import EvaluationResult, EvaluationRun, GoldenCase, Trace, Tenant
from app.services.cost import estimate_cost
from app.services.evaluator import evaluate_trace, evaluate_trace_with_judge
from app.services.feishu_notify import notify_gate_result as notify_feishu
from app.services.llm_judge import JUDGE_SYSTEM_PROMPT
from app.services.slack_notify import notify_gate_result as notify_slack
from app.services.trajectory import TrajectoryAnalyzer
from app.services.wecom_notify import notify_gate_result as notify_wecom

router = APIRouter(prefix="/evaluations", tags=["evaluations"])


# ---------- 单条评测（保持兼容） ----------

class EvaluateTraceIn(BaseModel):
    trace_id: int
    golden_case_id: int | None = None


def _find_case_for_trace(db: Session, tenant_id: int, trace: Trace, case_id: int | None):
    if case_id:
        return (
            db.query(GoldenCase)
            .filter(GoldenCase.id == case_id, GoldenCase.tenant_id == tenant_id)
            .first()
        )
    return (
        db.query(GoldenCase)
        .filter(
            GoldenCase.tenant_id == tenant_id,
            GoldenCase.is_active.is_(True),
            GoldenCase.user_query == trace.user_query,
        )
        .first()
    )


def _estimate_trace_cost(trace: Trace) -> float:
    """trace 没填 cost_usd 时，用模型价格表估算（按 70% input / 30% output 拆分）。"""
    if trace.total_cost_usd and trace.total_cost_usd > 0:
        return trace.total_cost_usd
    if not trace.model or not trace.total_tokens:
        return 0.0
    prompt_tokens = int(trace.total_tokens * 0.7)
    completion_tokens = trace.total_tokens - prompt_tokens
    return estimate_cost(trace.model, prompt_tokens, completion_tokens)


def _build_manifest(items: list[dict]) -> dict:
    """Freeze the three-piece snapshot for this run: golden case versions,
    judge prompt sha256, judge model. Historical runs stay reproducible after edits.
    """
    golden = []
    judge_used = False
    for i in items:
        case = i.get("case")
        if case is None:
            continue
        golden.append({"id": case.id, "slug": case.slug, "version": case.version})
        if case.expected_judge_criteria:
            judge_used = True
    prompt_hash = hashlib.sha256(JUDGE_SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:12]
    return {
        "golden_cases": golden,
        "judge_prompt_hash": prompt_hash,
        "judge_model": settings.effective_judge_model,
        "judge_enabled": judge_used,
    }


def _persist_run(db: Session, tenant_id: int, name: str, items: list[dict]) -> EvaluationRun:
    """items: [{trace, case, result}]"""
    total = len(items)
    passed = sum(1 for i in items if i["result"]["passed"])
    costs = [_estimate_trace_cost(i["trace"]) for i in items]
    lats = [i["trace"].duration_ms or 0 for i in items]
    run = EvaluationRun(
        tenant_id=tenant_id,
        name=name,
        total_cases=total,
        passed=passed,
        failed=total - passed,
        pass_rate=(passed / total) if total else 0.0,
        avg_cost_usd=(sum(costs) / total) if total else 0.0,
        avg_latency_ms=(sum(lats) / total) if total else 0.0,
        manifest=_build_manifest(items),
    )
    db.add(run)
    db.flush()
    for i in items:
        db.add(EvaluationResult(
            run_id=run.id,
            golden_case_id=i["case"].id if i["case"] else None,
            trace_id=i["trace"].id,
            passed=i["result"]["passed"],
            metrics=i["result"]["metrics"],
            failure_reason=i["result"]["failure_reason"],
        ))
    db.commit()
    db.refresh(run)
    return run


@router.post("/trace")
async def evaluate_one(
    payload: EvaluateTraceIn,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    trace = (
        db.query(Trace)
        .filter(Trace.id == payload.trace_id, Trace.tenant_id == tenant.id)
        .first()
    )
    if not trace:
        raise HTTPException(404, "trace 不存在")

    case = _find_case_for_trace(db, tenant.id, trace, payload.golden_case_id)
    if not case:
        raise HTTPException(404, "找不到匹配的 golden case")

    result = await evaluate_trace_with_judge(trace, case)
    run = _persist_run(db, tenant.id, f"single: {case.slug}", [{"trace": trace, "case": case, "result": result}])
    return {
        "run_id": run.id,
        "passed": result["passed"],
        "metrics": result["metrics"],
        "failure_reason": result["failure_reason"],
    }


# ---------- 批量评测 ----------

class BatchEvaluateIn(BaseModel):
    trace_ids: list[int] = Field(description="要评测的 trace id 列表")
    name: str = ""
    fail_on_unmatched: bool = Field(default=False, description="有 trace 找不到匹配 golden case 时整体算 fail")


@router.post("/batch")
async def evaluate_batch(
    payload: BatchEvaluateIn,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """批量评测：每条 trace 自动按 user_query 匹配活跃的 golden case。"""
    traces = (
        db.query(Trace)
        .filter(Trace.tenant_id == tenant.id, Trace.id.in_(payload.trace_ids))
        .all()
    )
    found_ids = {t.id for t in traces}
    missing = [i for i in payload.trace_ids if i not in found_ids]
    if missing:
        raise HTTPException(404, f"trace 不存在: {missing}")

    items = []
    unmatched = []
    for trace in traces:
        case = _find_case_for_trace(db, tenant.id, trace, None)
        if not case:
            unmatched.append(trace.id)
            continue
        result = await evaluate_trace_with_judge(trace, case)
        items.append({"trace": trace, "case": case, "result": result})

    name = payload.name or f"batch@{datetime.now(timezone.utc).isoformat(timespec='seconds')}"
    run = _persist_run(db, tenant.id, name, items) if items else EvaluationRun(
        tenant_id=tenant.id, name=name, total_cases=0, passed=0, failed=0,
        pass_rate=0.0, avg_cost_usd=0.0, avg_latency_ms=0.0,
    )
    if not items:
        db.add(run); db.commit(); db.refresh(run)

    return {
        "run_id": run.id,
        "total": run.total_cases,
        "passed": run.passed,
        "failed": run.failed,
        "pass_rate": run.pass_rate,
        "unmatched_trace_ids": unmatched,
        "exit_code": 0 if (run.failed == 0 and (not unmatched or not payload.fail_on_unmatched)) else 1,
    }


# ---------- CI/CD 门禁 ----------

class GateIn(BaseModel):
    trace_ids: list[int]
    min_pass_rate: float = Field(default=1.0, ge=0.0, le=1.0, description="最低通过率，低于则 fail")
    max_avg_cost_usd: float | None = Field(default=None, description="单条平均成本上限")
    max_avg_latency_ms: float | None = None
    name: str = ""


@router.post("/gate")
async def gate(
    payload: GateIn,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """CI/CD gate: run a batch of explicit trace_ids, return pass/fail with exit_code for GitHub Actions."""
    traces = (
        db.query(Trace)
        .filter(Trace.tenant_id == tenant.id, Trace.id.in_(payload.trace_ids))
        .all()
    )
    if not traces:
        raise HTTPException(404, "没有找到任何 trace")

    items = []
    failed_cases = []
    for trace in traces:
        case = _find_case_for_trace(db, tenant.id, trace, None)
        if not case:
            failed_cases.append({"trace_id": trace.id, "user_query": trace.user_query, "reason": "no matching golden case"})
            continue
        result = await evaluate_trace_with_judge(trace, case)
        items.append({"trace": trace, "case": case, "result": result})
        if not result["passed"]:
            failed_cases.append({
                "trace_id": trace.id,
                "case": case.slug,
                "user_query": trace.user_query,
                "reason": result["failure_reason"],
            })

    name = payload.name or f"gate@{datetime.now(timezone.utc).isoformat(timespec='seconds')}"
    run = _persist_run(db, tenant.id, name, items)

    reasons = []
    if run.pass_rate < payload.min_pass_rate:
        reasons.append(f"pass_rate {run.pass_rate:.2%} < {payload.min_pass_rate:.0%}")
    if payload.max_avg_cost_usd is not None and run.avg_cost_usd > payload.max_avg_cost_usd:
        reasons.append(f"avg_cost ${run.avg_cost_usd:.4f} > ${payload.max_avg_cost_usd:.4f}")
    if payload.max_avg_latency_ms is not None and run.avg_latency_ms > payload.max_avg_latency_ms:
        reasons.append(f"avg_latency {run.avg_latency_ms:.0f}ms > {payload.max_avg_latency_ms:.0f}ms")

    passed = not reasons
    return {
        "run_id": run.id,
        "passed": passed,
        "exit_code": 0 if passed else 1,
        "pass_rate": run.pass_rate,
        "total": run.total_cases,
        "passed_count": run.passed,
        "failed_count": run.failed,
        "avg_cost_usd": run.avg_cost_usd,
        "avg_latency_ms": run.avg_latency_ms,
        "reasons": reasons,
        "failures": failed_cases,
    }


# ---------- 一键上线门禁（产品门面） ----------

class GateRunIn(BaseModel):
    """One-call gate: auto-pull the most recent N traces and run go/no-go."""
    limit: int = Field(default=50, ge=1, le=200, description="How many recent traces to pull")
    min_pass_rate: float = Field(default=1.0, ge=0.0, le=1.0)
    max_avg_cost_usd: float | None = None
    max_avg_latency_ms: float | None = None
    name: str = ""


@router.post("/gate/run")
async def gate_run(
    payload: GateRunIn,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """One-call release gate: pull recent traces, match each against golden cases, return a go/no-go report.

    This is the product's front door — after changing a prompt or before shipping,
    one call tells you whether to release.

    On `go=false`, automatically pushes a colored card to configured webhooks
    (Slack / Feishu / WeCom). Webhook failures are logged but do not block the response.
    """
    traces = (
        db.query(Trace)
        .filter(Trace.tenant_id == tenant.id)
        .order_by(Trace.id.desc())
        .limit(payload.limit)
        .all()
    )
    if not traces:
        raise HTTPException(404, "No traces yet. Ingest your agent data via Langfuse / OTLP / POST /traces first.")

    items = []
    failures = []
    unmatched = []
    for trace in traces:
        case = _find_case_for_trace(db, tenant.id, trace, None)
        if not case:
            unmatched.append({"trace_id": trace.id, "user_query": trace.user_query})
            continue
        result = await evaluate_trace_with_judge(trace, case)
        items.append({"trace": trace, "case": case, "result": result})
        # 轨迹根因诊断：不管 pass/fail 都跑，给 fail 的附上归因
        spans_dicts = [
            {"span_type": s.span_type, "name": s.name, "input": s.input,
             "output": s.output, "latency_ms": s.latency_ms, "error": s.error}
            for s in trace.spans
        ]
        _, issues = TrajectoryAnalyzer().analyze(spans_dicts)
        root_causes = [f"[{i.severity}] {i.description}" for i in issues if i.severity in ("warning", "critical")]
        if not result["passed"]:
            failures.append({
                "slug": case.slug,
                "user_query": trace.user_query,
                "model": trace.model,
                "latency_ms": trace.duration_ms,
                "reason": result["failure_reason"],
                "root_causes": root_causes[:3],
            })

    name = payload.name or f"Release gate@{datetime.now(timezone.utc).isoformat(timespec='seconds')}"
    run = _persist_run(db, tenant.id, name, items) if items else EvaluationRun(
        tenant_id=tenant.id, name=name, total_cases=0, passed=0, failed=0,
        pass_rate=0.0, avg_cost_usd=0.0, avg_latency_ms=0.0,
    )
    if not items:
        db.add(run); db.commit(); db.refresh(run)

    # 判定 go/no-go
    reasons = []
    if run.pass_rate < payload.min_pass_rate:
        reasons.append(f"通过率 {run.pass_rate:.0%} 低于要求 {payload.min_pass_rate:.0%}")
    if payload.max_avg_cost_usd is not None and run.avg_cost_usd > payload.max_avg_cost_usd:
        reasons.append(f"平均成本 ${run.avg_cost_usd:.4f} 超上限")
    if payload.max_avg_latency_ms is not None and run.avg_latency_ms > payload.max_avg_latency_ms:
        reasons.append(f"平均延迟 {run.avg_latency_ms:.0f}ms 超上限")
    if not items:
        reasons.append("没有可评测的 trace（golden case 没匹配上）")

    go = not reasons
    payload = {
        "go": go,
        "exit_code": 0 if go else 1,
        "run_id": run.id,
        "summary": {
            "total_traces": len(traces),
            "matched": run.total_cases,
            "unmatched": len(unmatched),
            "passed": run.passed,
            "failed": run.failed,
            "pass_rate": run.pass_rate,
            "avg_cost_usd": run.avg_cost_usd,
            "avg_latency_ms": run.avg_latency_ms,
        },
        "reasons": reasons,
        "failures": failures,
        "unmatched": unmatched[:20],
    }

    # 门禁 fail 自动推飞书/企微/Slack（go 不打扰）。推送失败不影响门禁返回。
    if not go:
        await notify_feishu(payload)
        await notify_wecom(payload)
        await notify_slack(payload)

    return payload


# ---------- Run 历史列表 / 详情 ----------

@router.get("/runs")
def list_runs(
    limit: int = Query(20, ge=1, le=100),
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    runs = (
        db.query(EvaluationRun)
        .filter(EvaluationRun.tenant_id == tenant.id)
        .order_by(EvaluationRun.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": r.id,
            "name": r.name,
            "total": r.total_cases,
            "passed": r.passed,
            "failed": r.failed,
            "pass_rate": r.pass_rate,
            "avg_cost_usd": r.avg_cost_usd,
            "avg_latency_ms": r.avg_latency_ms,
            "created_at": r.created_at,
        }
        for r in runs
    ]


@router.get("/runs/{run_id}")
def get_run(
    run_id: int,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    run = (
        db.query(EvaluationRun)
        .filter(EvaluationRun.id == run_id, EvaluationRun.tenant_id == tenant.id)
        .first()
    )
    if not run:
        raise HTTPException(404, "run 不存在")
    results = (
        db.query(EvaluationResult)
        .filter(EvaluationResult.run_id == run.id)
        .all()
    )
    return {
        "id": run.id,
        "name": run.name,
        "total": run.total_cases,
        "passed": run.passed,
        "failed": run.failed,
        "pass_rate": run.pass_rate,
        "avg_cost_usd": run.avg_cost_usd,
        "avg_latency_ms": run.avg_latency_ms,
        "manifest": run.manifest or {},
        "created_at": run.created_at,
        "results": [
            {
                "trace_id": r.trace_id,
                "golden_case_id": r.golden_case_id,
                "passed": r.passed,
                "metrics": r.metrics,
                "failure_reason": r.failure_reason,
            }
            for r in results
        ],
    }


# ---------- 多模型对比 ----------

@router.get("/compare")
def compare_models(
    run_id: int | None = Query(default=None, description="指定一次 run 内的多模型对比；不传则跨 run 按 trace.model 聚合"),
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """按 trace.model 分组对比通过率/成本/延迟。"""
    q = (
        db.query(
            Trace.model,
            func.count(Trace.id).label("total"),
            func.avg(Trace.total_cost_usd).label("avg_cost"),
            func.avg(Trace.duration_ms).label("avg_latency"),
        )
        .filter(Trace.tenant_id == tenant.id, Trace.model.is_not(None))
        .group_by(Trace.model)
    )
    if run_id:
        q = q.join(EvaluationResult, EvaluationResult.trace_id == Trace.id).filter(EvaluationResult.run_id == run_id)

    rows = q.all()

    # 通过率：在 EvaluationResult 里按 model 统计
    pass_q = (
        db.query(
            Trace.model,
            func.count(EvaluationResult.id),
            func.sum(case((EvaluationResult.passed.is_(True), 1), else_=0)),
        )
        .join(EvaluationResult, EvaluationResult.trace_id == Trace.id)
        .filter(Trace.tenant_id == tenant.id, Trace.model.is_not(None))
        .group_by(Trace.model)
    )
    if run_id:
        pass_q = pass_q.filter(EvaluationResult.run_id == run_id)
    pass_map = {m: (total or 0, passed or 0) for m, total, passed in pass_q.all()}

    out = []
    for model, total, avg_cost, avg_latency in rows:
        r_total, r_passed = pass_map.get(model, (0, 0))
        out.append({
            "model": model,
            "trace_count": total,
            "evaluated": r_total,
            "passed": r_passed,
            "pass_rate": (r_passed / r_total) if r_total else None,
            "avg_cost_usd": float(avg_cost or 0),
            "avg_latency_ms": float(avg_latency or 0),
        })
    out.sort(key=lambda x: (-(x["pass_rate"] or 0), x["avg_cost_usd"]))
    return {"models": out}
