"""订阅 API：档位查询 + 微信支付下单（stub）。"""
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
    """列出所有档位。"""
    return PLANS


@router.get("")
def get_my_subscription(
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """查询当前租户的订阅状态。"""
    sub = db.query(Subscription).filter(Subscription.tenant_id == tenant.id).first()
    if not sub:
        # 默认免费版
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
    """下单订阅（stub：真实接微信支付时替换为 unifiedorder）。"""
    if payload.plan not in ("starter", "pro"):
        raise HTTPException(400, "只能订阅 starter 或 pro")

    sub = db.query(Subscription).filter(Subscription.tenant_id == tenant.id).first()
    if not sub:
        sub = Subscription(tenant_id=tenant.id)
        db.add(sub)

    sub.plan = payload.plan
    sub.is_active = True
    sub.current_period_end = datetime.now(timezone.utc) + timedelta(days=30)
    # stub：真实场景这里调微信支付 unifiedorder 拿 prepay_id
    sub.wechat_prepay_id = f"stub_{payload.plan}_{int(datetime.now(timezone.utc).timestamp())}"
    db.commit()

    return {
        "status": "ok",
        "plan": payload.plan,
        "price": PLANS[payload.plan]["price_monthly"],
        "prepay_id": sub.wechat_prepay_id,
        "message": "（stub 模式）真实接入微信支付时，这里返回支付二维码链接",
    }
