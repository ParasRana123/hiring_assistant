"""APScheduler configuration for Hiring Radar background polling."""

from datetime import datetime, timedelta, timezone
import logging
from typing import Optional
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.core.config import get_settings
from app.workers.tasks import (
    run_ats_monitoring_cycle,
    run_career_pages_cycle,
    run_global_discovery_cycle,
    run_gmail_monitoring_cycle,
    run_rss_monitoring_cycle,
    run_telegram_inbound_cycle,
    run_verification_cycle,
)

logger = logging.getLogger(__name__)

_scheduler: Optional[AsyncIOScheduler] = None


def start_scheduler() -> Optional[AsyncIOScheduler]:
    """Start APScheduler background jobs if enabled."""
    global _scheduler
    settings = get_settings()
    if not settings.enable_scheduler:
        logger.info("Background scheduler disabled via ENABLE_SCHEDULER=false.")
        return None

    if _scheduler is not None and _scheduler.running:
        return _scheduler

    scheduler = AsyncIOScheduler(timezone="UTC")
    first_run = datetime.now(timezone.utc) + timedelta(seconds=3)
    scheduler.add_job(
        run_gmail_monitoring_cycle,
        "interval",
        seconds=settings.gmail_poll_interval_seconds,
        next_run_time=first_run,
        id="gmail_linkedin_poll",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        run_ats_monitoring_cycle,
        "interval",
        seconds=settings.ats_poll_interval_seconds,
        next_run_time=first_run,
        id="ats_poll",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        run_career_pages_cycle,
        "interval",
        seconds=settings.career_page_poll_interval_seconds,
        id="career_page_poll",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        run_verification_cycle,
        "interval",
        seconds=settings.verification_interval_seconds,
        id="application_verifier",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        run_rss_monitoring_cycle,
        "interval",
        seconds=settings.rss_poll_interval_seconds,
        id="rss_poll",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        run_telegram_inbound_cycle,
        "interval",
        seconds=30,
        id="telegram_inbound_poll",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        run_global_discovery_cycle,
        "interval",
        seconds=settings.rss_poll_interval_seconds,
        next_run_time=first_run + timedelta(seconds=5),
        id="global_discovery_poll",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    _scheduler = scheduler
    logger.info("APScheduler started with 7 background monitoring jobs.")
    return scheduler


def stop_scheduler() -> None:
    """Gracefully shut down APScheduler."""
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("APScheduler stopped.")
    _scheduler = None
