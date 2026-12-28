"""Scheduled regression + webhook trigger API.

Auth model (v0.3.1):
- create / list / delete: require API key auth, jobs isolated per tenant.
- webhook: stays open (external CI / monitoring has no API key, only X-QA-Token).
  Production deployments MUST set webhook_token in job.metadata, otherwise it's wide open.
"""
from __future__ import annotations

from pydantic import BaseModel

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.deps import get_current_tenant
from app.models import Tenant
from app.services.audit import get_audit_logger
from app.services.scheduler import ScheduleJob, get_scheduler

router = APIRouter(prefix="/schedules", tags=["schedules"])


class ScheduleCreateRequest(BaseModel):
    job_id: str
    cron_expr: str  # hourly / every:3600 / daily:03:00
    suite_slug: str
    metadata: dict = {}
    # Note: tenant_id is NOT read from body; forced to authenticated tenant.id (v0.3.1 security fix)


@router.post("")
def create_schedule(
    req: ScheduleCreateRequest,
    tenant: Tenant = Depends(get_current_tenant),
):
    scheduler = get_scheduler()
    job = ScheduleJob(
        job_id=req.job_id,
        tenant_id=tenant.id,
        cron_expr=req.cron_expr,
        suite_slug=req.suite_slug,
        metadata=req.metadata,
    )
    scheduler.add_job(job)
    get_audit_logger().log(
        "schedule_created",
        tenant_id=tenant.id,
        description=f"Created schedule {req.job_id}",
        details={"job_id": req.job_id, "cron": req.cron_expr, "suite": req.suite_slug},
    )
    return {
        "job_id": job.job_id,
        "cron_expr": job.cron_expr,
        "next_run_at": job.next_run_at.isoformat() if job.next_run_at else None,
    }


@router.get("")
def list_schedules(
    tenant: Tenant = Depends(get_current_tenant),
):
    """Return only the current tenant's jobs."""
    jobs = [j for j in get_scheduler().list_jobs() if j.tenant_id == tenant.id]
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
def delete_schedule(
    job_id: str,
    tenant: Tenant = Depends(get_current_tenant),
):
    """Delete per-tenant isolation: job not found or not owned by tenant returns 404."""
    scheduler = get_scheduler()
    job = next((j for j in scheduler.list_jobs() if j.job_id == job_id), None)
    if job is None or job.tenant_id != tenant.id:
        raise HTTPException(status_code=404, detail=f"job {job_id} not found")
    scheduler.remove_job(job_id)
    get_audit_logger().log(
        "schedule_deleted",
        tenant_id=tenant.id,
        description=f"Deleted schedule {job_id}",
    )
    return {"deleted": job_id}


@router.post("/webhook/{job_id}")
async def webhook_trigger(job_id: str, request: Request):
    """Webhook manual trigger (external CI / monitoring may call).

    Does NOT require API key (CI integration), but recommend setting webhook_token in job.metadata:
    once configured, callers must send X-QA-Token header, otherwise 401.
    """
    scheduler = get_scheduler()
    job = next((j for j in scheduler.list_jobs() if j.job_id == job_id), None)
    if job is None:
        raise HTTPException(status_code=404, detail=f"job {job_id} not found")

    expected_token = job.metadata.get("webhook_token")
    if expected_token:
        token = request.headers.get("X-QA-Token", "")
        if token != expected_token:
            raise HTTPException(status_code=401, detail="invalid webhook token")

    ok = scheduler.trigger_now(job_id)
    get_audit_logger().log(
        "webhook_trigger",
        tenant_id=job.tenant_id,
        description=f"webhook trigger {job_id}",
        details={"job_id": job_id, "success": ok},
    )
    return {"triggered": job_id, "success": ok}
