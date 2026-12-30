"""Demo mode: no signup, no API key, one-click product preview.

Runs the gate over 18 preloaded ai_engineering scenarios and produces a
go/no-go report. This is the acquisition entry point -- link to it at the end
of blog posts / videos.
"""
from fastapi import APIRouter, HTTPException

from app.database import SessionLocal
from app.models import GoldenCase, Tenant, Trace
from app.services.evaluator import evaluate_trace_with_judge

router = APIRouter(prefix="/demo", tags=["demo"])


@router.get("/scenarios")
def demo_scenarios():
    """List demo scenarios."""
    db = SessionLocal()
    try:
        tenant = db.query(Tenant).filter(Tenant.name == "Yunxuan_ai_engineering").first()
        if not tenant:
            raise HTTPException(404, "demo data not loaded; run python -m scripts.import_ai_engineering_scenarios first")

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
    """Demo one-click gate: runs the 18 preloaded scenarios and returns go/no-go."""
    db = SessionLocal()
    try:
        tenant = db.query(Tenant).filter(Tenant.name == "Yunxuan_ai_engineering").first()
        if not tenant:
            raise HTTPException(404, "demo data not loaded")

        traces = (
            db.query(Trace)
            .filter(Trace.tenant_id == tenant.id)
            .order_by(Trace.id.desc())
            .limit(18)
            .all()
        )
        if not traces:
            raise HTTPException(404, "demo traces are empty")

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

        go = pass_rate >= 0.8  # Demo uses a more lenient 80% threshold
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
            "message": "This is demo mode. Sign up to ingest your own Agent data.",
        }
    finally:
        db.close()
