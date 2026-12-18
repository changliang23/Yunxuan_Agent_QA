from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import APIKey, Tenant


def get_current_tenant(
    authorization: str = Header(...),
    db: Session = Depends(get_db),
) -> Tenant:
    """从 Authorization: Bearer <key> 解析 API Key，返回 tenant。"""
    if not authorization.startswith("Bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "需要 Bearer token")
    key = authorization.removeprefix("Bearer ").strip()
    api_key = db.query(APIKey).filter(APIKey.key == key, APIKey.revoked_at.is_(None)).first()
    if not api_key:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "API Key 无效或已吊销")
    return api_key.tenant
