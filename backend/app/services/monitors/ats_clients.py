"""Public ATS API connectors for Greenhouse, Lever, and Ashby with historical snapshot diffing."""

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
from typing import Any, List, Optional
from bs4 import BeautifulSoup
import httpx
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.models.entities import AtsJobSnapshot, Company, CompanyWatchlist
from app.models.enums import SourceType
from app.services.dedup import compute_content_hash
from app.services.ingestion_pipeline import RawCandidate, ingest_candidate

logger = logging.getLogger(__name__)

BOT_HEADERS = {
    "User-Agent": "HiringRadarBot/1.0 (+https://github.com/ParasRana123/hiring_assistant)",
    "Accept": "application/json,text/html;q=0.9",
}


@dataclass
class AtsJobItem:
    external_id: str
    title: str
    location: Optional[str]
    url: str
    description_text: str
    published_at: Optional[datetime]
    source_type: str


def _strip_html(html: str) -> str:
    if not html:
        return ""
    soup = BeautifulSoup(html, "lxml")
    return soup.get_text(separator=" ", strip=True)


async def fetch_greenhouse_jobs(board_token: str, timeout: float = 15.0) -> List[AtsJobItem]:
    """Fetch public job postings from Greenhouse Job Board API."""
    url = f"https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true"
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.get(url, headers=BOT_HEADERS)
        resp.raise_for_status()
        data = resp.json()

    items: List[AtsJobItem] = []
    for job in data.get("jobs") or []:
        pub_at = None
        if job.get("updated_at"):
            try:
                pub_at = datetime.fromisoformat(str(job["updated_at"]).replace("Z", "+00:00"))
            except Exception:
                pub_at = None
        loc = (job.get("location") or {}).get("name")
        desc = _strip_html(job.get("content") or "")
        items.append(
            AtsJobItem(
                external_id=str(job["id"]),
                title=str(job.get("title") or ""),
                location=loc,
                url=str(job.get("absolute_url") or ""),
                description_text=f"{job.get('title', '')}. Location: {loc or 'Unspecified'}. {desc}",
                published_at=pub_at,
                source_type=SourceType.ATS_GREENHOUSE.value,
            )
        )
    return items


async def fetch_lever_jobs(company_slug: str, timeout: float = 15.0) -> List[AtsJobItem]:
    """Fetch public job postings from Lever Postings API."""
    url = f"https://api.lever.co/v0/postings/{company_slug}?mode=json"
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.get(url, headers=BOT_HEADERS)
        resp.raise_for_status()
        data = resp.json()

    items: List[AtsJobItem] = []
    for job in data or []:
        pub_at = None
        if job.get("createdAt"):
            try:
                pub_at = datetime.fromtimestamp(float(job["createdAt"]) / 1000.0, tz=timezone.utc)
            except Exception:
                pub_at = None
        cats = job.get("categories") or {}
        loc = cats.get("location")
        commitment = cats.get("commitment") or ""
        desc_parts = [
            str(job.get("text") or ""),
            f"Commitment: {commitment}" if commitment else "",
            f"Location: {loc}" if loc else "",
            _strip_html(job.get("description") or ""),
            str(job.get("descriptionPlain") or ""),
        ]
        items.append(
            AtsJobItem(
                external_id=str(job["id"]),
                title=str(job.get("text") or ""),
                location=loc,
                url=str(job.get("hostedUrl") or job.get("applyUrl") or ""),
                description_text="\n".join(p for p in desc_parts if p),
                published_at=pub_at,
                source_type=SourceType.ATS_LEVER.value,
            )
        )
    return items


async def fetch_ashby_jobs(job_board_name: str, timeout: float = 15.0) -> List[AtsJobItem]:
    """Fetch public job postings from Ashby Public Job Board API."""
    url = f"https://api.ashbyhq.com/posting-api/job-board/{job_board_name}"
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.get(url, headers=BOT_HEADERS)
        resp.raise_for_status()
        data = resp.json()

    items: List[AtsJobItem] = []
    for job in data.get("jobs") or []:
        pub_at = None
        if job.get("publishedAt"):
            try:
                pub_at = datetime.fromisoformat(str(job["publishedAt"]).replace("Z", "+00:00"))
            except Exception:
                pub_at = None
        loc = job.get("location")
        desc = _strip_html(job.get("descriptionHtml") or job.get("descriptionPlain") or "")
        items.append(
            AtsJobItem(
                external_id=str(job.get("id") or job.get("jobUrl")),
                title=str(job.get("title") or ""),
                location=loc,
                url=str(job.get("jobUrl") or job.get("applyUrl") or ""),
                description_text=f"{job.get('title', '')}. Location: {loc or 'Unspecified'}. {desc}",
                published_at=pub_at,
                source_type=SourceType.ATS_ASHBY.value,
            )
        )
    return items


async def sync_ats_company(
    db: Session,
    company: Company,
    *,
    notify: bool = True,
) -> dict[str, int]:
    """
    Poll a single company's ATS board incrementally using AtsJobSnapshot diffing:
    - Detects newly opened jobs
    - Detects changed job descriptions
    - Marks removed/closed listings inactive
    """
    provider = (company.ats_provider or "").lower().strip()
    token = (company.ats_board_token or "").strip()
    if not provider or not token:
        return {"scanned": 0, "new_or_updated": 0, "closed": 0}

    if provider == "greenhouse":
        jobs = await fetch_greenhouse_jobs(token)
    elif provider == "lever":
        jobs = await fetch_lever_jobs(token)
    elif provider == "ashby":
        jobs = await fetch_ashby_jobs(token)
    else:
        return {"scanned": 0, "new_or_updated": 0, "closed": 0}

    source_name = f"{provider}:{token}"
    now = utcnow()
    existing_snaps = {
        s.external_job_id: s
        for s in db.query(AtsJobSnapshot).filter(AtsJobSnapshot.source_name == source_name).all()
    }

    seen_ids: set[str] = set()
    new_or_updated = 0

    for item in jobs:
        if item.external_id in seen_ids:
            continue
        seen_ids.add(item.external_id)
        c_hash = compute_content_hash(f"{item.title}::{item.description_text}")
        snap = existing_snaps.get(item.external_id)

        if snap is not None and snap.content_hash == c_hash and snap.is_open:
            # Incremental skip: unchanged listing
            snap.last_seen_at = now
            continue

        if snap is None:
            snap = AtsJobSnapshot(
                source_name=source_name,
                company_slug=company.slug,
                external_job_id=item.external_id,
                title=item.title[:512],
                content_hash=c_hash,
                is_open=True,
                first_seen_at=now,
                last_seen_at=now,
            )
            db.add(snap)
            existing_snaps[item.external_id] = snap
        else:
            snap.title = item.title[:512]
            snap.content_hash = c_hash
            snap.is_open = True
            snap.closed_at = None
            snap.last_seen_at = now

        db.commit()

        await ingest_candidate(
            db,
            RawCandidate(
                raw_text=item.description_text,
                title_hint=item.title,
                company_hint=company.name,
                source_type=item.source_type,
                source_url=item.url,
                external_job_id=item.external_id,
                application_url=item.url,
                published_at=item.published_at,
                source_is_structured_ats=True,
            ),
            notify=notify,
        )
        new_or_updated += 1

    # Detect closed/removed jobs
    closed_count = 0
    for ext_id, snap in existing_snaps.items():
        if ext_id not in seen_ids and snap.is_open:
            snap.is_open = False
            snap.closed_at = now
            closed_count += 1

    watchlist = db.query(CompanyWatchlist).filter(CompanyWatchlist.company_id == company.id).first()
    if watchlist:
        watchlist.last_checked_at = now
    db.commit()
    return {"scanned": len(jobs), "new_or_updated": new_or_updated, "closed": closed_count}
