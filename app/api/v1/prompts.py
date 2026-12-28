"""App prompt registry API (P1-4)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant
from app.database import get_db
from app.models import Tenant
from app.models.prompt_registry import PromptVersion

router = APIRouter(prefix="/prompts", tags=["prompts"])


class PromptIn(BaseModel):
    name: str
    template: str
    model_name: str | None = None
    model_params: dict | None = None
    environment: str = "dev"  # dev / staging / prod


@router.post("")
def create_prompt(
    payload: PromptIn,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """Create a new prompt version (version auto-increments per name)."""
    last = (
        db.query(PromptVersion)
        .filter(PromptVersion.tenant_id == tenant.id, PromptVersion.name == payload.name)
        .order_by(PromptVersion.version.desc())
        .first()
    )
    new_version = (last.version + 1) if last else 1
    pv = PromptVersion(
        tenant_id=tenant.id,
        name=payload.name,
        version=new_version,
        environment=payload.environment,
        template=payload.template,
        model_name=payload.model_name,
        model_params=payload.model_params,
    )
    db.add(pv)
    db.commit()
    return {"id": pv.id, "name": pv.name, "version": pv.version, "environment": pv.environment}


@router.get("")
def list_prompts(
    name: str | None = None,
    environment: str | None = None,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    q = db.query(PromptVersion).filter(PromptVersion.tenant_id == tenant.id)
    if name:
        q = q.filter(PromptVersion.name == name)
    if environment:
        q = q.filter(PromptVersion.environment == environment)
    return [
        {
            "id": p.id, "name": p.name, "version": p.version,
            "environment": p.environment, "model_name": p.model_name,
            "is_active": p.is_active, "created_at": p.created_at,
        }
        for p in q.order_by(PromptVersion.name, PromptVersion.version.desc()).all()
    ]


@router.get("/resolve")
def resolve_prompt(
    name: str = Query(...),
    environment: str = Query("prod"),
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    """Resolve the active prompt version for name+environment (app runtime call)."""
    pv = (
        db.query(PromptVersion)
        .filter(
            PromptVersion.tenant_id == tenant.id,
            PromptVersion.name == name,
            PromptVersion.environment == environment,
            PromptVersion.is_active.is_(True),
        )
        .order_by(PromptVersion.version.desc())
        .first()
    )
    if not pv:
        raise HTTPException(404, f"no active prompt '{name}' in {environment}")
    return {
        "name": pv.name, "version": pv.version, "environment": pv.environment,
        "template": pv.template, "model_name": pv.model_name, "model_params": pv.model_params,
    }
