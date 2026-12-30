from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class BadCaseCluster(Base):
    """Auto-clustered badcase triage bucket (P1-1).

    Lightweight clustering on the causal_mechanism text (falls back to keyword
    hashing when embeddings are unavailable). Same-root-cause badcases land in one
    bucket so triage handles a cluster at a time instead of one-by-one.
    """

    __tablename__ = "badcase_clusters"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    # Cluster key: normalized hash of causal_mechanism or an embedding bucket id.
    cluster_key: Mapped[str] = mapped_column(String(100), index=True)
    label: Mapped[str] = mapped_column(String(200), default="")
    causal_mechanism: Mapped[str | None] = mapped_column(Text, nullable=True)
    size: Mapped[int] = mapped_column(Integer, default=1)
    badcase_ids: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)
