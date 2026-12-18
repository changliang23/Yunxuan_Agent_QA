"""定时回归调度器（C类，从零实现）。

设计：
- 不引入 APScheduler 依赖，用标准库 threading + sleep 轮询
- 每个 tenant 可以注册多个 schedule（cron 简化版：每 N 小时/天）
- 触发时调用回调函数（外部传入），结果写回 DB
- 支持 webhook 手动触发（绕过 cron）

简化 cron 语法：
- "every:3600" 每 3600 秒
- "daily:03:00" 每天凌晨 3 点
- "hourly" 每小时整点
"""
from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Optional

logger = logging.getLogger(__name__)


@dataclass
class ScheduleJob:
    """一个定时回归任务。"""
    job_id: str
    tenant_id: int
    cron_expr: str  # 见上方简化语法
    suite_slug: str  # 跑哪个 golden suite
    last_run_at: Optional[datetime] = None
    next_run_at: Optional[datetime] = None
    enabled: bool = True
    metadata: dict = field(default_factory=dict)


class RegressionScheduler:
    """内存调度器：threading.Timer 驱动。"""

    def __init__(self, tick_interval_seconds: int = 60) -> None:
        self._jobs: dict[str, ScheduleJob] = {}
        self._lock = threading.Lock()
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._tick = tick_interval_seconds
        self._callback: Optional[Callable[[ScheduleJob], None]] = None

    def set_callback(self, fn: Callable[[ScheduleJob], None]) -> None:
        """注册回归触发回调：fn(job)。"""
        self._callback = fn

    def add_job(self, job: ScheduleJob) -> None:
        with self._lock:
            job.next_run_at = self._compute_next_run(job.cron_expr, datetime.utcnow())
            self._jobs[job.job_id] = job
        logger.info(f"[Scheduler] 注册任务 {job.job_id} next={job.next_run_at}")

    def remove_job(self, job_id: str) -> None:
        with self._lock:
            self._jobs.pop(job_id, None)

    def trigger_now(self, job_id: str) -> bool:
        """Webhook 手动触发（绕过 cron）。"""
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return False
        if self._callback:
            try:
                self._callback(job)
                job.last_run_at = datetime.utcnow()
                job.next_run_at = self._compute_next_run(job.cron_expr, job.last_run_at)
            except Exception as e:
                logger.exception(f"[Scheduler] 触发任务 {job_id} 失败: {e}")
                return False
        return True

    def list_jobs(self) -> list[ScheduleJob]:
        with self._lock:
            return list(self._jobs.values())

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="regression-scheduler")
        self._thread.start()
        logger.info("[Scheduler] 启动")

    def stop(self) -> None:
        self._running = False
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        while self._running:
            now = datetime.utcnow()
            due: list[ScheduleJob] = []
            with self._lock:
                for job in self._jobs.values():
                    if job.enabled and job.next_run_at and job.next_run_at <= now:
                        due.append(job)

            for job in due:
                logger.info(f"[Scheduler] 触发定时任务 {job.job_id}")
                self.trigger_now(job.job_id)

            time.sleep(self._tick)

    @staticmethod
    def _compute_next_run(cron: str, from_time: datetime) -> datetime:
        """简化 cron 计算下一次触发时间。"""
        cron = cron.strip().lower()

        if cron == "hourly":
            # 下一个整点
            return from_time.replace(minute=0, second=0, microsecond=0).replace(
                hour=from_time.hour + 1
            )

        m = re.match(r"every:(\d+)", cron)
        if m:
            seconds = int(m.group(1))
            return from_time.timestamp() and datetime.fromtimestamp(from_time.timestamp() + seconds)

        m = re.match(r"daily:(\d{2}):(\d{2})", cron)
        if m:
            hh, mm = int(m.group(1)), int(m.group(2))
            candidate = from_time.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if candidate <= from_time:
                # 明天
                candidate = candidate.replace(day=from_time.day + 1)
            return candidate

        # 默认：1 小时后
        return datetime.fromtimestamp(from_time.timestamp() + 3600)


# 模块级单例
_scheduler_instance: Optional[RegressionScheduler] = None


def get_scheduler() -> RegressionScheduler:
    global _scheduler_instance
    if _scheduler_instance is None:
        _scheduler_instance = RegressionScheduler()
    return _scheduler_instance
