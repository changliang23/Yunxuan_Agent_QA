from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import APIKey, Tenant


def get_current_tenant(
    authorization: str = Header(...),
    db: Session = Depends(get_db),
) -> Tenant:
    """Parse the API key from Authorization: Bearer <key> and return the tenant."""
    if not authorization.startswith("Bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bearer token required")
    key = authorization.removeprefix("Bearer ").strip()
    api_key = db.query(APIKey).filter(APIKey.key == key, APIKey.revoked_at.is_(None)).first()
    if not api_key:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or revoked API key")
    return api_key.tenant
