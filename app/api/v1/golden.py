from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant
from app.database import get_db
from app.models import GoldenCase, Tenant
from app.schemas.golden import GoldenCaseIn, GoldenCaseOut

router = APIRouter(prefix="/golden", tags=["golden"])


@router.get("", response_model=list[GoldenCaseOut])
def list_cases(
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    return (
        db.query(GoldenCase)
        .filter(GoldenCase.tenant_id == tenant.id, GoldenCase.is_active.is_(True))
        .all()
    )


@router.post("", response_model=GoldenCaseOut, status_code=status.HTTP_201_CREATED)
def create_case(
    payload: GoldenCaseIn,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    case = GoldenCase(tenant_id=tenant.id, **payload.model_dump())
    db.add(case)
    db.commit()
    db.refresh(case)
    return case


@router.delete("/{case_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_case(
    case_id: int,
    tenant: Tenant = Depends(get_current_tenant),
    db: Session = Depends(get_db),
):
    case = (
        db.query(GoldenCase)
        .filter(GoldenCase.id == case_id, GoldenCase.tenant_id == tenant.id)
        .first()
    )
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "case not found")
    case.is_active = False
    db.commit()
