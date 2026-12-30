"""Scheduler + webhook unit tests."""
from __future__ import annotations

from datetime import datetime, timedelta

from app.services.scheduler import RegressionScheduler, ScheduleJob


def test_add_and_list_job():
    s = RegressionScheduler(tick_interval_seconds=1)
    job = ScheduleJob(job_id="nightly", tenant_id=1, cron_expr="daily:03:00", suite_slug="regression")
    s.add_job(job)
    jobs = s.list_jobs()
    assert len(jobs) == 1
    assert jobs[0].job_id == "nightly"
    assert jobs[0].next_run_at is not None


def test_remove_job():
    s = RegressionScheduler()
    s.add_job(ScheduleJob(job_id="j1", tenant_id=1, cron_expr="hourly", suite_slug="s1"))
    s.remove_job("j1")
    assert s.list_jobs() == []


def test_trigger_now_calls_callback():
    s = RegressionScheduler()
    called = []

    def cb(job):
        called.append(job.job_id)

    s.set_callback(cb)
    s.add_job(ScheduleJob(job_id="manual", tenant_id=1, cron_expr="every:3600", suite_slug="demo"))
    ok = s.trigger_now("manual")
    assert ok is True
    assert called == ["manual"]


def test_trigger_missing_job():
    s = RegressionScheduler()
    assert s.trigger_now("nonexistent") is False


def test_callback_exception_does_not_crash():
    s = RegressionScheduler()

    def bad_cb(job):
        raise RuntimeError("boom")

    s.set_callback(bad_cb)
    s.add_job(ScheduleJob(job_id="broken", tenant_id=1, cron_expr="hourly", suite_slug="s"))
    ok = s.trigger_now("broken")
    assert ok is False  # Exception is swallowed, returns False


def test_compute_next_run_hourly():
    s = RegressionScheduler()
    now = datetime(2026, 12, 17, 10, 30)
    nxt = s._compute_next_run("hourly", now)
    assert nxt == datetime(2026, 12, 17, 11, 0)


def test_compute_next_run_every():
    s = RegressionScheduler()
    now = datetime(2026, 12, 17, 10, 0)
    nxt = s._compute_next_run("every:1800", now)
    assert nxt == now + timedelta(minutes=30)


def test_compute_next_run_daily_future():
    s = RegressionScheduler()
    now = datetime(2026, 12, 17, 10, 0)
    nxt = s._compute_next_run("daily:23:00", now)
    assert nxt == datetime(2026, 12, 17, 23, 0)


def test_compute_next_run_daily_past_rolls_to_tomorrow():
    s = RegressionScheduler()
    now = datetime(2026, 12, 17, 10, 0)
    nxt = s._compute_next_run("daily:03:00", now)
    # 03:00 today has already passed; it should roll to 03:00 tomorrow
    assert nxt == datetime(2026, 12, 18, 3, 0)


def test_due_job_gets_triggered_by_loop():
    s = RegressionScheduler(tick_interval_seconds=1)
    called = []
    s.set_callback(lambda job: called.append(job.job_id))

    # First add (which auto-computes next_run_at), then manually backdate it to the past
    s.add_job(ScheduleJob(job_id="due", tenant_id=1, cron_expr="every:60", suite_slug="s"))
    job = [j for j in s.list_jobs() if j.job_id == "due"][0]
    job.next_run_at = datetime.utcnow() - timedelta(seconds=5)

    s.start()
    import time as _t
    _t.sleep(2.5)  # Wait at least one tick (1s)
    s.stop()

    assert "due" in called
