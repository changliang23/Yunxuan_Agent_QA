"""Subscription API: plan lookup + WeChat Pay checkout (stub)."""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant
from app.database import get_db
from app.models import Tenant
from app.models.subscription import PLANS, Subscription

router = APIRouter(prefix="/subscription", tags=["subscription"])


@router.get("/plans")
def list_plans():
    """List all plans."""
    return PLANS


@router.get("")
def get_my_subscription(
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """Look up the current tenant's subscription status."""
    sub = db.query(Subscription).filter(Subscription.tenant_id == tenant.id).first()
    if not sub:
        # Default to the free plan
        return {"plan": "free", "is_active": True, **PLANS["free"]}
    plan = PLANS.get(sub.plan, PLANS["free"])
    return {
        "plan": sub.plan,
        "is_active": sub.is_active,
        "current_period_end": sub.current_period_end,
        **plan,
    }


class SubscribeIn(BaseModel):
    plan: str  # starter / pro


@router.post("/subscribe")
def subscribe(
    payload: SubscribeIn,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """Place a subscription order (stub: replace with unifiedorder when wiring up real WeChat Pay)."""
    if payload.plan not in ("starter", "pro"):
        raise HTTPException(400, "only starter or pro plans can be subscribed")

    sub = db.query(Subscription).filter(Subscription.tenant_id == tenant.id).first()
    if not sub:
        sub = Subscription(tenant_id=tenant.id)
        db.add(sub)

    sub.plan = payload.plan
    sub.is_active = True
    sub.current_period_end = datetime.now(timezone.utc) + timedelta(days=30)
    # Stub: in production this calls WeChat Pay unifiedorder to obtain prepay_id
    sub.wechat_prepay_id = f"stub_{payload.plan}_{int(datetime.now(timezone.utc).timestamp())}"
    db.commit()

    return {
        "status": "ok",
        "plan": payload.plan,
        "price": PLANS[payload.plan]["price_monthly"],
        "prepay_id": sub.wechat_prepay_id,
        "message": "(stub mode) when WeChat Pay is wired up, this returns the payment QR code link",
    }
