"""Application URL and job-liveness verification service."""

from datetime import datetime, timezone
import re
from typing import Optional
import httpx
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.models.entities import ApplicationUrl, JobOpportunity
from app.models.enums import VerificationStatus

CLOSED_LISTING_PHRASES = (
    "no longer accepting applications",
    "this job is no longer available",
    "position has been filled",
    "job has been closed",
    "posting has expired",
    "applications are closed",
    "sorry, we couldn't find that job",
    "the job you are looking for is no longer open",
)


async def verify_application_url(
    url: Optional[str],
    deadline: Optional[datetime] = None,
    timeout_seconds: float = 10.0,
) -> tuple[VerificationStatus, Optional[int], str]:
    """
    Check whether an application link is reachable and active.
    Never claims verified if verification failed or URL is missing.
    """
    if deadline is not None:
        dl = deadline if deadline.tzinfo else deadline.replace(tzinfo=timezone.utc)
        if dl < datetime.now(timezone.utc):
            return VerificationStatus.CLOSED_OR_EXPIRED, None, "Application deadline has passed."

    if not url:
        return VerificationStatus.UNVERIFIED, None, "No application URL provided."

    headers = {
        "User-Agent": "HiringRadarBot/1.0 (+https://github.com/ParasRana123/hiring_assistant)",
        "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
    }
    try:
        async with httpx.AsyncClient(timeout=timeout_seconds, follow_redirects=True) as client:
            resp = await client.get(url, headers=headers)
            status_code = resp.status_code
            if status_code in (404, 410):
                return VerificationStatus.CLOSED_OR_EXPIRED, status_code, f"Listing returned HTTP {status_code}."
            if status_code >= 400:
                return VerificationStatus.UNREACHABLE, status_code, f"Endpoint returned HTTP {status_code}."

            body_low = (resp.text or "")[:15000].lower()
            for phrase in CLOSED_LISTING_PHRASES:
                if phrase in body_low:
                    return (
                        VerificationStatus.CLOSED_OR_EXPIRED,
                        status_code,
                        f"Page indicates listing is closed ('{phrase}').",
                    )

            return VerificationStatus.VERIFIED_ACTIVE, status_code, f"Reachable (HTTP {status_code})."
    except Exception as exc:
        return VerificationStatus.UNREACHABLE, None, f"Verification request failed: {exc}"


async def verify_and_update_opportunity(db: Session, opportunity: JobOpportunity) -> JobOpportunity:
    """Run verification on an opportunity's application URL and persist status separately from eligibility."""
    status, http_code, note = await verify_application_url(
        opportunity.application_url,
        deadline=opportunity.application_deadline,
    )
    now = utcnow()
    opportunity.verification_status = status.value
    opportunity.verification_http_status = http_code
    opportunity.verification_note = note
    opportunity.last_verified_at = now
    if status == VerificationStatus.CLOSED_OR_EXPIRED:
        opportunity.is_active = False

    for app_url_row in db.query(ApplicationUrl).filter(ApplicationUrl.opportunity_id == opportunity.id).all():
        if app_url_row.url == opportunity.application_url:
            app_url_row.is_active = status == VerificationStatus.VERIFIED_ACTIVE
            app_url_row.last_checked_at = now

    db.commit()
    db.refresh(opportunity)
    return opportunity
