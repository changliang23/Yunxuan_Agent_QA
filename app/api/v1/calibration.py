"""Judge calibration API (P0-1): swap pairwise + flip-rate dashboard."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import get_current_tenant
from app.models import Tenant
from app.services.judge_calibration import (
    FlipRateDashboard, run_swap_pairwise,
)
from app.services.llm_judge import get_llm_judge

router = APIRouter(prefix="/calibration", tags=["calibration"])


class PairwiseIn(BaseModel):
    query: str
    response_a: str
    response_b: str
    criterion: str = "overall quality"


# In-memory dashboard (MVP: process-local; production should persist)
_dashboard = FlipRateDashboard()


@router.post("/pairwise")
async def pairwise(
    payload: PairwiseIn,
    tenant: Tenant = Depends(get_current_tenant),
):
    """Run a swap pairwise comparison (A/B twice with order swap), return flip verdict."""
    judge = get_llm_judge()
    result = await run_swap_pairwise(
        judge=judge,
        query=payload.query,
        response_a=payload.response_a,
        response_b=payload.response_b,
        criterion=payload.criterion,
    )
    _dashboard.add(result)
    return {
        "first_winner": result.first_winner,
        "second_winner": result.second_winner,
        "flipped": result.flipped,
        "agreed_winner": result.agreed_winner,
        "trustworthy": result.trustworthy,
        "first_reasoning": result.first_reasoning,
        "second_reasoning": result.second_reasoning,
    }


@router.get("/flip-rate")
def flip_rate(
    tenant: Tenant = Depends(get_current_tenant),
):
    """Flip-rate dashboard: aggregated pairwise stats for the current process."""
    return _dashboard.summary()


@router.post("/flip-rate/reset")
def reset_dashboard(
    tenant: Tenant = Depends(get_current_tenant),
):
    """Reset the dashboard (use when recalibrating the baseline)."""
    global _dashboard
    _dashboard = FlipRateDashboard()
    return {"reset": True}
