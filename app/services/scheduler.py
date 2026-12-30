"""Scheduled regression scheduler (Category C, built from scratch).

Design:
- No APScheduler dependency; uses stdlib threading + sleep polling
- Each tenant can register multiple schedules (simplified cron: every N hours/days)
- On trigger, calls a callback (passed in externally) and writes results back to the DB
- Supports manual webhook trigger (bypasses cron)

Simplified cron syntax:
- "every:3600" every 3600 seconds
- "daily:03:00" every day at 03:00
- "hourly" every hour on the hour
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
    """One scheduled regression job."""
    job_id: str
    tenant_id: int
    cron_expr: str  # See simplified syntax above
    suite_slug: str  # Which golden suite to run
    last_run_at: Optional[datetime] = None
    next_run_at: Optional[datetime] = None
    enabled: bool = True
    metadata: dict = field(default_factory=dict)


class RegressionScheduler:
    """In-memory scheduler driven by a threading thread."""

    def __init__(self, tick_interval_seconds: int = 60) -> None:
        self._jobs: dict[str, ScheduleJob] = {}
        self._lock = threading.Lock()
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._tick = tick_interval_seconds
        self._callback: Optional[Callable[[ScheduleJob], None]] = None

    def set_callback(self, fn: Callable[[ScheduleJob], None]) -> None:
        """Register the regression-trigger callback: fn(job)."""
        self._callback = fn

    def add_job(self, job: ScheduleJob) -> None:
        with self._lock:
            job.next_run_at = self._compute_next_run(job.cron_expr, datetime.utcnow())
            self._jobs[job.job_id] = job
        logger.info(f"[Scheduler] registered job {job.job_id} next={job.next_run_at}")

    def remove_job(self, job_id: str) -> None:
        with self._lock:
            self._jobs.pop(job_id, None)

    def trigger_now(self, job_id: str) -> bool:
        """Manual webhook trigger (bypasses cron)."""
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
                logger.exception(f"[Scheduler] failed to trigger job {job_id}: {e}")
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
        logger.info("[Scheduler] started")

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
                logger.info(f"[Scheduler] triggering scheduled job {job.job_id}")
                self.trigger_now(job.job_id)

            time.sleep(self._tick)

    @staticmethod
    def _compute_next_run(cron: str, from_time: datetime) -> datetime:
        """Compute the next trigger time for the simplified cron syntax."""
        cron = cron.strip().lower()

        if cron == "hourly":
            # Next hour on the hour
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
                # Tomorrow
                candidate = candidate.replace(day=from_time.day + 1)
            return candidate

        # Default: 1 hour later
        return datetime.fromtimestamp(from_time.timestamp() + 3600)


# Module-level singleton
_scheduler_instance: Optional[RegressionScheduler] = None


def get_scheduler() -> RegressionScheduler:
    global _scheduler_instance
    if _scheduler_instance is None:
        _scheduler_instance = RegressionScheduler()
    return _scheduler_instance
