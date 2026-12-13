"""Idempotent background monitoring tasks with source health & latency tracking."""

import logging
import time
from typing import Optional
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.base import utcnow
from app.db.session import SessionLocal
from app.integrations.gmail.reader import get_gmail_client
from app.integrations.telegram import TelegramBotClient
from app.models.entities import (
    Company,
    CompanyWatchlist,
    JobOpportunity,
    MonitoringJob,
    SourceMonitoringStatus,
)
from app.models.enums import EligibilityDecision, SourceType, VerificationStatus
from app.services.ingestion_pipeline import RawCandidate, ingest_candidate
from app.services.linkedin.extractor import extract_and_classify_urls
from app.services.linkedin.ingestion import sync_gmail_linkedin_notifications
from app.services.monitors.ats_clients import sync_ats_company
from app.services.monitors.career_pages import sync_public_career_page, sync_rss_job_feed
from app.services.monitors.global_discovery import sync_global_discovery
from app.services.notifications.dispatcher import _resolve_telegram_config
from app.services.verifier import verify_and_update_opportunity

_LAST_TELEGRAM_UPDATE_OFFSET: Optional[int] = None

logger = logging.getLogger(__name__)


def _record_source_status(
    db: Session,
    *,
    source_name: str,
    source_type: str,
    poll_interval_seconds: int,
    success: bool,
    latency_ms: int,
    found_new_opportunity: bool = False,
    error_msg: Optional[str] = None,
) -> SourceMonitoringStatus:
    now = utcnow()
    row = db.query(SourceMonitoringStatus).filter(SourceMonitoringStatus.source_name == source_name).first()
    if row is None:
        row = SourceMonitoringStatus(
            source_name=source_name,
            source_type=source_type,
            poll_interval_seconds=poll_interval_seconds,
            consecutive_failures=0,
            total_failures=0,
        )
        db.add(row)

    row.last_latency_ms = latency_ms
    if success:
        row.last_successful_poll_at = now
        row.consecutive_failures = 0
        row.last_error = None
        if found_new_opportunity:
            row.last_detected_opportunity_at = now
    else:
        row.consecutive_failures = (row.consecutive_failures or 0) + 1
        row.total_failures = (row.total_failures or 0) + 1
        row.last_error = (error_msg or "Unknown error")[:1000]
    db.commit()
    db.refresh(row)
    return row


async def run_ats_monitoring_cycle(
    db: Optional[Session] = None,
    notify: bool = True,
    batch_limit: int = 80,
) -> dict[str, int]:
    """
    Poll active watchlist companies with configured ATS providers.
    Polls all high-priority companies (priority <= 5) plus the stalest auto-discovered boards
    up to batch_limit per cycle so 800+ boards rotate cleanly without locking the DB.
    """
    owns_session = db is None
    session = db or SessionLocal()
    start = time.monotonic()
    job_log = MonitoringJob(source_name="ats_monitors", status="running")
    session.add(job_log)
    session.commit()

    total_scanned = 0
    total_new = 0
    errors: list[str] = []

    try:
        core_watchlists = (
            session.query(CompanyWatchlist)
            .join(Company)
            .filter(
                CompanyWatchlist.is_active.is_(True),
                Company.ats_provider.is_not(None),
                CompanyWatchlist.priority <= 5,
            )
            .order_by(CompanyWatchlist.last_checked_at.asc().nullsfirst())
            .all()
        )
        discovered_watchlists = (
            session.query(CompanyWatchlist)
            .join(Company)
            .filter(
                CompanyWatchlist.is_active.is_(True),
                Company.ats_provider.is_not(None),
                CompanyWatchlist.priority > 5,
            )
            .order_by(CompanyWatchlist.last_checked_at.asc().nullsfirst())
            .limit(batch_limit)
            .all()
        )
        watchlists = core_watchlists + discovered_watchlists
        for wl in watchlists:
            company = wl.company
            if not company or not company.ats_provider or not company.ats_board_token:
                continue
            src_name = f"{company.ats_provider}:{company.ats_board_token}"
            c_start = time.monotonic()
            try:
                res = await sync_ats_company(session, company, notify=notify)
                c_latency = int((time.monotonic() - c_start) * 1000)
                total_scanned += res["scanned"]
                total_new += res["new_or_updated"]
                _record_source_status(
                    session,
                    source_name=src_name,
                    source_type=f"ATS_{company.ats_provider.upper()}",
                    poll_interval_seconds=300,
                    success=True,
                    latency_ms=c_latency,
                    found_new_opportunity=res["new_or_updated"] > 0,
                )
            except Exception as exc:
                session.rollback()
                c_latency = int((time.monotonic() - c_start) * 1000)
                errors.append(f"{company.name}: {exc}")
                _record_source_status(
                    session,
                    source_name=src_name,
                    source_type=f"ATS_{company.ats_provider.upper()}",
                    poll_interval_seconds=300,
                    success=False,
                    latency_ms=c_latency,
                    error_msg=str(exc),
                )

        latency = int((time.monotonic() - start) * 1000)
        job_log.status = "success" if not errors else "partial_failure"
        job_log.items_scanned = total_scanned
        job_log.items_new = total_new
        job_log.latency_ms = latency
        job_log.error_message = "; ".join(errors)[:1000] if errors else None
        job_log.finished_at = utcnow()
        session.commit()
        return {"scanned": total_scanned, "new_or_updated": total_new, "errors": len(errors)}
    except Exception as exc:
        session.rollback()
        job_log.status = "failed"
        job_log.error_message = str(exc)[:1000]
        job_log.finished_at = utcnow()
        session.commit()
        logger.exception("ATS monitoring cycle failed: %s", exc)
        return {"scanned": total_scanned, "new_or_updated": total_new, "errors": len(errors) + 1}
    finally:
        if owns_session:
            session.close()


async def run_career_pages_cycle(db: Optional[Session] = None, notify: bool = True) -> dict[str, int]:
    """Poll active watchlist companies configured with public career pages."""
    owns_session = db is None
    session = db or SessionLocal()
    start = time.monotonic()
    total_scanned = 0
    total_new = 0
    errors = 0
    try:
        watchlists = (
            session.query(CompanyWatchlist)
            .join(Company)
            .filter(CompanyWatchlist.is_active.is_(True))
            .all()
        )
        for wl in watchlists:
            company = wl.company
            if not company or not company.career_page_url or company.ats_provider:
                continue
            c_start = time.monotonic()
            try:
                res = await sync_public_career_page(session, company, notify=notify)
                total_scanned += res["scanned"]
                total_new += res["new_or_updated"]
                _record_source_status(
                    session,
                    source_name=f"career:{company.slug}",
                    source_type=SourceType.CAREER_PAGE.value,
                    poll_interval_seconds=900,
                    success=True,
                    latency_ms=int((time.monotonic() - c_start) * 1000),
                    found_new_opportunity=res["new_or_updated"] > 0,
                )
            except Exception as exc:
                session.rollback()
                errors += 1
                _record_source_status(
                    session,
                    source_name=f"career:{company.slug}",
                    source_type=SourceType.CAREER_PAGE.value,
                    poll_interval_seconds=900,
                    success=False,
                    latency_ms=int((time.monotonic() - c_start) * 1000),
                    error_msg=str(exc),
                )
        return {"scanned": total_scanned, "new_or_updated": total_new, "errors": errors}
    finally:
        if owns_session:
            session.close()


async def run_gmail_monitoring_cycle(db: Optional[Session] = None, notify: bool = True) -> dict[str, int]:
    """Poll Gmail for LinkedIn notification emails if OAuth is connected."""
    owns_session = db is None
    session = db or SessionLocal()
    start = time.monotonic()
    try:
        client = get_gmail_client(session)
        if client is None:
            return {"emails_scanned": 0, "opportunities_processed": 0}
        res = await sync_gmail_linkedin_notifications(session, gmail_client=client, notify=notify)
        _record_source_status(
            session,
            source_name="gmail:linkedin_notifications",
            source_type=SourceType.LINKEDIN_GMAIL.value,
            poll_interval_seconds=120,
            success=True,
            latency_ms=int((time.monotonic() - start) * 1000),
            found_new_opportunity=res["opportunities_processed"] > 0,
        )
        return res
    except Exception as exc:
        session.rollback()
        _record_source_status(
            session,
            source_name="gmail:linkedin_notifications",
            source_type=SourceType.LINKEDIN_GMAIL.value,
            poll_interval_seconds=120,
            success=False,
            latency_ms=int((time.monotonic() - start) * 1000),
            error_msg=str(exc),
        )
        logger.warning("Gmail polling failed: %s", exc)
        return {"emails_scanned": 0, "opportunities_processed": 0}
    finally:
        if owns_session:
            session.close()


async def run_verification_cycle(db: Optional[Session] = None, limit: int = 20) -> int:
    """Re-verify application URLs for recent ACCEPT opportunities."""
    owns_session = db is None
    session = db or SessionLocal()
    try:
        opps = (
            session.query(JobOpportunity)
            .filter(
                JobOpportunity.eligibility_decision == EligibilityDecision.ACCEPT.value,
                JobOpportunity.is_active.is_(True),
                JobOpportunity.application_url.is_not(None),
            )
            .order_by(JobOpportunity.last_verified_at.asc().nullsfirst())
            .limit(limit)
            .all()
        )
        checked = 0
        for opp in opps:
            await verify_and_update_opportunity(session, opp)
            checked += 1
        return checked
    finally:
        if owns_session:
            session.close()


async def run_rss_monitoring_cycle(db: Optional[Session] = None, notify: bool = True) -> dict[str, int]:
    """Poll configured Google Alerts / startup RSS feeds."""
    settings = get_settings()
    feeds = settings.rss_feed_url_list
    if not feeds:
        return {"feeds": 0, "ingested": 0}
    owns_session = db is None
    session = db or SessionLocal()
    total_ingested = 0
    try:
        for feed_url in feeds:
            start = time.monotonic()
            try:
                res = await sync_rss_job_feed(session, feed_url, notify=notify)
                total_ingested += res["ingested"]
                _record_source_status(
                    session,
                    source_name=f"rss:{feed_url[:80]}",
                    source_type=SourceType.RSS_FEED.value,
                    poll_interval_seconds=settings.rss_poll_interval_seconds,
                    success=True,
                    latency_ms=int((time.monotonic() - start) * 1000),
                    found_new_opportunity=res["ingested"] > 0,
                )
            except Exception as exc:
                session.rollback()
                _record_source_status(
                    session,
                    source_name=f"rss:{feed_url[:80]}",
                    source_type=SourceType.RSS_FEED.value,
                    poll_interval_seconds=settings.rss_poll_interval_seconds,
                    success=False,
                    latency_ms=int((time.monotonic() - start) * 1000),
                    error_msg=str(exc),
                )
        return {"feeds": len(feeds), "ingested": total_ingested}
    finally:
        if owns_session:
            session.close()


async def run_telegram_inbound_cycle(db: Optional[Session] = None) -> int:
    """
    Poll inbound messages sent to the Hiring Radar Telegram bot (e.g. shared from LinkedIn app),
    classify them, and reply with the eligibility decision.
    """
    global _LAST_TELEGRAM_UPDATE_OFFSET
    settings = get_settings()
    if not settings.telegram_poll_inbound:
        return 0

    owns_session = db is None
    session = db or SessionLocal()
    try:
        enabled, token, chat_id = _resolve_telegram_config(session)
        if not enabled:
            return 0
        client = TelegramBotClient(token, chat_id)
        updates = await client.get_updates(offset=_LAST_TELEGRAM_UPDATE_OFFSET)
        processed = 0
        for upd in updates:
            upd_id = upd.get("update_id")
            if isinstance(upd_id, int):
                _LAST_TELEGRAM_UPDATE_OFFSET = upd_id + 1
            msg = upd.get("message") or {}
            msg_chat_id = str((msg.get("chat") or {}).get("id") or "")
            text = (msg.get("text") or msg.get("caption") or "").strip()
            if not text or (chat_id and msg_chat_id != str(chat_id)):
                continue
            if text.startswith("/"):
                continue

            urls = extract_and_classify_urls(text)
            opp, _ = await ingest_candidate(
                session,
                RawCandidate(
                    raw_text=text,
                    source_type=SourceType.LINKEDIN_MANUAL.value,
                    post_url=urls.linkedin_post_urls[0] if urls.linkedin_post_urls else None,
                    application_url=urls.application_urls[0] if urls.application_urls else None,
                    ingestion_channel="telegram_forward",
                ),
                notify=False,
            )
            await client.send_message(
                f"Checked LinkedIn post -> {opp.eligibility_decision} ({opp.category})\n"
                f"Company: {opp.company_name} | Role: {opp.title}\n"
                f"Reason: {opp.eligibility_reason}"
            )
            processed += 1
        return processed
    except Exception as exc:
        logger.debug("Telegram inbound poll skipped: %s", exc)
        return 0
    finally:
        if owns_session:
            session.close()


async def run_global_discovery_cycle(db: Optional[Session] = None, notify: bool = True) -> dict[str, int]:
    """Poll global public job sources outside the manual watchlist and auto-discover ATS boards."""
    owns_session = db is None
    session = db or SessionLocal()
    start = time.monotonic()
    try:
        res = await sync_global_discovery(session, notify=notify)
        _record_source_status(
            session,
            source_name="global:public_discovery",
            source_type=SourceType.OTHER.value,
            poll_interval_seconds=600,
            success=res["source_errors"] < 3,
            latency_ms=int((time.monotonic() - start) * 1000),
            found_new_opportunity=res["new_opportunities"] > 0,
        )
        return res
    except Exception as exc:
        session.rollback()
        _record_source_status(
            session,
            source_name="global:public_discovery",
            source_type=SourceType.OTHER.value,
            poll_interval_seconds=600,
            success=False,
            latency_ms=int((time.monotonic() - start) * 1000),
            error_msg=str(exc),
        )
        return {"scanned": 0, "new_opportunities": 0, "discovered_ats_boards": 0, "source_errors": 1}
    finally:
        if owns_session:
            session.close()
