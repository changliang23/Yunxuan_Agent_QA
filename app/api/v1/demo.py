"""Demo 模式：免注册、免 API key，一键看产品效果。

用预置的 18 个 ai_engineering 场景数据，跑一遍门禁出 go/no-go 报告。
这是获客入口——公众号/B站文章末尾挂这个链接。
"""
from fastapi import APIRouter, HTTPException

from app.database import SessionLocal
from app.models import GoldenCase, Tenant, Trace
from app.services.evaluator import evaluate_trace_with_judge

router = APIRouter(prefix="/demo", tags=["demo"])


@router.get("/scenarios")
def demo_scenarios():
    """列出 demo 场景。"""
    db = SessionLocal()
    try:
        tenant = db.query(Tenant).filter(Tenant.name == "Yunxuan_ai_engineering").first()
        if not tenant:
            raise HTTPException(404, "demo 数据未灌入，请先运行 python -m scripts.import_ai_engineering_scenarios")

        cases = (
            db.query(GoldenCase)
            .filter(GoldenCase.tenant_id == tenant.id, GoldenCase.is_active.is_(True))
            .all()
        )
        return {
            "tenant": tenant.name,
            "scenario_count": len(cases),
            "categories": list({c.category for c in cases}),
            "cases": [
                {"slug": c.slug, "category": c.category, "description": c.description}
                for c in cases
            ],
        }
    finally:
        db.close()


@router.post("/gate")
async def demo_gate():
    """demo 一键门禁：跑预置 18 场景，出 go/no-go。"""
    db = SessionLocal()
    try:
        tenant = db.query(Tenant).filter(Tenant.name == "Yunxuan_ai_engineering").first()
        if not tenant:
            raise HTTPException(404, "demo 数据未灌入")

        traces = (
            db.query(Trace)
            .filter(Trace.tenant_id == tenant.id)
            .order_by(Trace.id.desc())
            .limit(18)
            .all()
        )
        if not traces:
            raise HTTPException(404, "demo trace 数据为空")

        items = []
        failures = []
        for trace in traces:
            case = (
                db.query(GoldenCase)
                .filter(
                    GoldenCase.tenant_id == tenant.id,
                    GoldenCase.is_active.is_(True),
                    GoldenCase.user_query == trace.user_query,
                )
                .first()
            )
            if not case:
                continue
            result = await evaluate_trace_with_judge(trace, case)
            items.append({"trace": trace, "case": case, "result": result})
            if not result["passed"]:
                failures.append({
                    "slug": case.slug,
                    "category": case.category,
                    "reason": result["failure_reason"],
                })

        total = len(items)
        passed = sum(1 for i in items if i["result"]["passed"])
        failed = total - passed
        pass_rate = (passed / total) if total else 0.0

        go = pass_rate >= 0.8  # demo 用 80% 门槛，更宽松
        return {
            "go": go,
            "exit_code": 0 if go else 1,
            "summary": {
                "total": total,
                "passed": passed,
                "failed": failed,
                "pass_rate": pass_rate,
            },
            "failures": failures[:10],
            "message": "这是 demo 模式。注册后可以接入你自己的 Agent 数据。",
        }
    finally:
        db.close()
