"""定时回归 + Webhook 触发 API。"""
from __future__ import annotations

from pydantic import BaseModel

from fastapi import APIRouter, HTTPException, Request

from app.services.audit import get_audit_logger
from app.services.scheduler import ScheduleJob, get_scheduler

router = APIRouter(prefix="/schedules", tags=["schedules"])


class ScheduleCreateRequest(BaseModel):
    job_id: str
    cron_expr: str  # hourly / every:3600 / daily:03:00
    suite_slug: str
    tenant_id: int = 1
    metadata: dict = {}


@router.post("")
def create_schedule(req: ScheduleCreateRequest):
    scheduler = get_scheduler()
    job = ScheduleJob(
        job_id=req.job_id,
        tenant_id=req.tenant_id,
        cron_expr=req.cron_expr,
        suite_slug=req.suite_slug,
        metadata=req.metadata,
    )
    scheduler.add_job(job)
    get_audit_logger().log(
        "schedule_created",
        tenant_id=req.tenant_id,
        description=f"创建定时任务 {req.job_id}",
        details={"job_id": req.job_id, "cron": req.cron_expr, "suite": req.suite_slug},
    )
    return {
        "job_id": job.job_id,
        "cron_expr": job.cron_expr,
        "next_run_at": job.next_run_at.isoformat() if job.next_run_at else None,
    }


@router.get("")
def list_schedules():
    jobs = get_scheduler().list_jobs()
    return {
        "jobs": [
            {
                "job_id": j.job_id,
                "cron_expr": j.cron_expr,
                "suite_slug": j.suite_slug,
                "last_run_at": j.last_run_at.isoformat() if j.last_run_at else None,
                "next_run_at": j.next_run_at.isoformat() if j.next_run_at else None,
                "enabled": j.enabled,
            }
            for j in jobs
        ]
    }


@router.delete("/{job_id}")
def delete_schedule(job_id: str):
    get_scheduler().remove_job(job_id)
    get_audit_logger().log("schedule_deleted", description=f"删除定时任务 {job_id}")
    return {"deleted": job_id}


@router.post("/webhook/{job_id}")
async def webhook_trigger(job_id: str, request: Request):
    """Webhook 手动触发（外部 CI / 监控可调用）。

    可选 Header: X-QA-Token —— 简单鉴权（和 job.metadata.webhook_token 对比）。
    """
    scheduler = get_scheduler()
    jobs = [j for j in scheduler.list_jobs() if j.job_id == job_id]
    if not jobs:
        raise HTTPException(status_code=404, detail=f"job {job_id} not found")

    job = jobs[0]
    expected_token = job.metadata.get("webhook_token")
    if expected_token:
        token = request.headers.get("X-QA-Token", "")
        if token != expected_token:
            raise HTTPException(status_code=401, detail="invalid webhook token")

    ok = scheduler.trigger_now(job_id)
    get_audit_logger().log(
        "webhook_trigger",
        tenant_id=job.tenant_id,
        description=f"webhook 触发 {job_id}",
        details={"job_id": job_id, "success": ok},
    )
    return {"triggered": job_id, "success": ok}
