"""创建一个测试 tenant 和 API key。

用法：
    python -m scripts.seed "我的公司"
"""
import sys
from app.database import SessionLocal, Base, engine
from app.models import Tenant, APIKey

Base.metadata.create_all(bind=engine)

name = sys.argv[1] if len(sys.argv) > 1 else "demo"
db = SessionLocal()
try:
    tenant = Tenant(name=name)
    db.add(tenant)
    db.flush()
    key = APIKey(tenant_id=tenant.id, label="default")
    db.add(key)
    db.commit()
    print(f"tenant_id: {tenant.id}")
    print(f"api_key:   {key.key}")
finally:
    db.close()
