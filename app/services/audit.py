"""审计日志（从主项目移植，简化为 QA 平台关键操作）。

记录：
- golden case 创建/修改/删除
- bad case accept/reject
- API key 创建/吊销
- gate 触发结果

按天写 JSONL 文件，敏感字段自动脱敏。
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
            logger.warning(f"写入审计日志失败: {e}")


# 模块级单例
_audit_instance: AuditLogger | None = None


def get_audit_logger() -> AuditLogger:
    global _audit_instance
    if _audit_instance is None:
        _audit_instance = AuditLogger()
    return _audit_instance
