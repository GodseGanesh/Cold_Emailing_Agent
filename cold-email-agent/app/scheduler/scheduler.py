"""APScheduler (3.x) background scheduler. Runs the pipeline every N minutes."""
from __future__ import annotations

import logging

from apscheduler.schedulers.background import BackgroundScheduler

from app.core.config import get_settings
from app.services.pipeline.runner import run_once

log = logging.getLogger(__name__)
_scheduler: BackgroundScheduler | None = None


def pipeline_job() -> None:
    try:
        result = run_once()
        log.info("Scheduler tick result: %s", result)
    except Exception:
        log.exception("Scheduler tick crashed")


def start_scheduler() -> BackgroundScheduler | None:
    global _scheduler
    s = get_settings()
    if not s.scheduler_enabled:
        log.info("Scheduler disabled (SCHEDULER_ENABLED=false)")
        return None
    _scheduler = BackgroundScheduler(timezone=s.timezone)
    _scheduler.add_job(
        pipeline_job, "interval", minutes=s.scheduler_interval_minutes,
        id="draft_next_contact", max_instances=1, coalesce=True, replace_existing=True,
    )
    _scheduler.start()
    log.info("Scheduler started: every %s min (mode=%s)", s.scheduler_interval_minutes, s.send_mode.value)
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        log.info("Scheduler stopped")
    _scheduler = None


def scheduler_running() -> bool:
    return bool(_scheduler and _scheduler.running)
