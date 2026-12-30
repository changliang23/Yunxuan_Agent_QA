"""Audit log (ported from the main project, simplified to key QA platform operations).

Records:
- golden case create/update/delete
- bad case accept/reject
- API key create/revoke
- gate trigger results

Writes daily JSONL files; sensitive fields are auto-redacted.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


SENSITIVE_KEYS = {
    "password", "passwd", "token", "api_key", "apikey",
    "secret", "private_key", "authorization",
}


def _sanitize(data: dict[str, Any]) -> dict[str, Any]:
    result = {}
    for key, value in data.items():
        if key.lower() in SENSITIVE_KEYS:
            result[key] = "***REDACTED***"
        elif isinstance(value, dict):
            result[key] = _sanitize(value)
        else:
            result[key] = value
    return result


class AuditLogger:
    def __init__(self, log_dir: str = "./data/audit_logs", *, enabled: bool = True) -> None:
        self.log_dir = Path(log_dir)
        self.enabled = enabled
        if enabled:
            self.log_dir.mkdir(parents=True, exist_ok=True)

    def log(
        self,
        event_type: str,
        *,
        tenant_id: int | None = None,
        severity: str = "info",
        description: str = "",
        details: dict[str, Any] | None = None,
    ) -> None:
        if not self.enabled:
            return
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": event_type,
            "severity": severity,
            "tenant_id": tenant_id,
            "description": description,
            "details": _sanitize(details or {}),
        }
        try:
            day_file = self.log_dir / f"audit_{datetime.now(timezone.utc).strftime('%Y%m%d')}.log"
            with open(day_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception as e:
            logger.warning(f"failed to write audit log: {e}")


# Module-level singleton
_audit_instance: AuditLogger | None = None


def get_audit_logger() -> AuditLogger:
    global _audit_instance
    if _audit_instance is None:
        _audit_instance = AuditLogger()
    return _audit_instance
