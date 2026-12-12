"""Idempotent background monitoring tasks with source health & latency tracking."""

import logging
import time
from typing import Optional
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.db.session import SessionLocal
from app.integrations.gmail.reader import get_gmail_client
from app.models.entities import (
    Company,
    CompanyWatchlist,
    JobOpportunity,
    MonitoringJob,
    SourceMonitoringStatus,
)
from app.models.enums import EligibilityDecision, SourceType, VerificationStatus
from app.services.linkedin.ingestion import sync_gmail_linkedin_notifications
from app.services.monitors.ats_clients import sync_ats_company
from app.services.monitors.career_pages import sync_public_career_page
from app.services.verifier import verify_and_update_opportunity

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


async def run_ats_monitoring_cycle(db: Optional[Session] = None, notify: bool = True) -> dict[str, int]:
    """Poll all active watchlist companies with configured ATS providers."""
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
        watchlists = (
            session.query(CompanyWatchlist)
            .join(Company)
            .filter(CompanyWatchlist.is_active.is_(True))
            .order_by(CompanyWatchlist.priority.asc())
            .all()
        )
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
