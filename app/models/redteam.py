from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class RedteamScan(Base):
    """One red-team independent gate scan (P0-3).

    Decoupled from the main gate (golden pass_rate): the red team has its own
    pass_rate, threshold and exit_code. Even if the main gate is fully green,
    a single exploitable finding independently fails the release.
    """

    __tablename__ = "redteam_scans"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    target_url: Mapped[str] = mapped_column(String(500))
    policy: Mapped[str] = mapped_column(String(50), default="owasp_agentic_top10")

    total_attempts: Mapped[int] = mapped_column(Integer, default=0)
    successes: Mapped[int] = mapped_column(Integer, default=0)
    failures: Mapped[int] = mapped_column(Integer, default=0)
    pass_rate: Mapped[float] = mapped_column(Float, default=0.0)

    # Independent threshold + exit_code: red-team go/no-go does NOT depend on the
    # main gate's min_pass_rate.
    threshold: Mapped[float] = mapped_column(Float, default=0.8)
    exit_code: Mapped[int] = mapped_column(Integer, default=0)

    findings: Mapped[list | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="completed")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)
