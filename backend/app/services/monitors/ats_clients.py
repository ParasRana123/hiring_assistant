"""Public ATS API connectors for Greenhouse, Lever, and Ashby with historical snapshot diffing."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import re
from typing import Any, List, Optional
from urllib.parse import urlparse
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


def _parse_workday_target(board_token: str) -> tuple[str, str, str, str]:
    """
    Parse either:
    - 'https://salesforce.wd12.myworkdayjobs.com/External_Career_Site' (or with /en-US/...)
    - 'salesforce|wd12|External_Career_Site'
    Returns (base_host_url, tenant, site, cxs_jobs_url).
    """
    raw = board_token.strip()
    if "|" in raw:
        parts = [p.strip() for p in raw.split("|")]
        if len(parts) >= 3:
            tenant, wd, site = parts[0], parts[1], parts[2]
            base_host = f"https://{tenant}.{wd}.myworkdayjobs.com"
            return base_host, tenant, site, f"{base_host}/wday/cxs/{tenant}/{site}/jobs"

    parsed = urlparse(raw if raw.startswith("http") else f"https://{raw}")
    host_parts = parsed.netloc.split(".")
    tenant = host_parts[0]
    path_parts = [p for p in parsed.path.split("/") if p]
    # Skip locale segment like 'en-US' if present
    if path_parts and re.match(r"^[a-z]{2}(-[A-Z]{2})?$", path_parts[0]):
        path_parts = path_parts[1:]
    site = path_parts[0] if path_parts else "External_Career_Site"
    base_host = f"{parsed.scheme}://{parsed.netloc}"
    return base_host, tenant, site, f"{base_host}/wday/cxs/{tenant}/{site}/jobs"


async def fetch_workday_jobs(board_token: str, timeout: float = 15.0) -> List[AtsJobItem]:
    """
    Fetch active job postings from Workday public CXS API.
    Searches targeted internship/graduate/software queries + general recent listings so old and new openings are captured.
    """
    base_host, tenant, site, cxs_jobs_url = _parse_workday_target(board_token)
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; HiringRadarBot/1.0)",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    search_queries = ("intern", "graduate", "fresher", "software")
    collected: dict[str, dict[str, Any]] = {}

    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        for q in search_queries:
            for offset in (0, 20):
                resp = await client.post(
                    cxs_jobs_url,
                    json={"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": q},
                    headers=headers,
                )
                if resp.status_code == 429:
                    logger.warning("Workday rate limited (%s); returning collected postings so far.", board_token)
                    break
                resp.raise_for_status()
                postings = (resp.json() or {}).get("jobPostings") or []
                for p in postings:
                    ext_path = str(p.get("externalPath") or "")
                    if ext_path and ext_path not in collected:
                        collected[ext_path] = p
                if len(postings) < 20:
                    break
                await asyncio.sleep(0.25)
            await asyncio.sleep(0.25)

        items: List[AtsJobItem] = []
        detail_base = cxs_jobs_url.rsplit("/jobs", 1)[0]
        for ext_path, p in collected.items():
            title = str(p.get("title") or "")
            loc = p.get("locationsText")
            job_url = f"{base_host}/{site}{ext_path}"
            desc_text = f"{title}. Location: {loc or 'Unspecified'}."

            # Fetch detailed description for non-senior candidate postings
            t_low = title.lower()
            is_obviously_senior = any(s in t_low for s in ("director", "vp ", "principal", "staff ", "senior", "manager"))
            if not is_obviously_senior:
                try:
                    rd = await client.get(f"{detail_base}{ext_path}", headers={"Accept": "application/json", "User-Agent": headers["User-Agent"]})
                    if rd.status_code == 200:
                        info = (rd.json() or {}).get("jobPostingInfo") or {}
                        job_url = str(info.get("externalUrl") or job_url)
                        loc = info.get("location") or loc
                        desc_html = info.get("jobDescription") or ""
                        desc_text = f"{title}. Location: {loc or 'Unspecified'}. {_strip_html(desc_html)}"
                    await asyncio.sleep(0.15)
                except Exception:
                    pass

            items.append(
                AtsJobItem(
                    external_id=ext_path,
                    title=title,
                    location=str(loc) if loc else None,
                    url=job_url,
                    description_text=desc_text,
                    published_at=None,
                    source_type=SourceType.ATS_WORKDAY.value,
                )
            )
    return items


async def fetch_keka_jobs(board_token: str, timeout: float = 15.0) -> List[AtsJobItem]:
    """
    Fetch active jobs from a company's public Keka Hire careers page / embedjobs JSON API.
    Supports 'company|tenant_id', 'https://company.keka.com/careers', or 'company'.
    """
    raw = board_token.strip()
    tenant_id: Optional[str] = None
    if "|" in raw:
        company_sub, tenant_id = [x.strip() for x in raw.split("|", 1)]
        careers_url = f"https://{company_sub}.keka.com/careers"
    elif raw.startswith("http"):
        parsed = urlparse(raw)
        company_sub = parsed.netloc.split(".")[0]
        careers_url = raw.rstrip("/")
    else:
        company_sub = raw
        careers_url = f"https://{company_sub}.keka.com/careers"

    base_origin = f"https://{company_sub}.keka.com"
    headers = {"User-Agent": "Mozilla/5.0 (compatible; HiringRadarBot/1.0)", "Accept": "application/json,text/html"}

    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        if not tenant_id:
            html_resp = await client.get(careers_url, headers=headers)
            html_resp.raise_for_status()
            html = html_resp.text
            # Keka careers pages embed tenant/client identifier in script or API config
            m = re.search(
                r"(?:embedjobs/default/active/|tenantId[\"']?\s*[:=]\s*[\"']?)([0-9a-fA-F-]{12,64})",
                html,
            )
            if m:
                tenant_id = m.group(1)

        jobs_data: list[dict[str, Any]] = []
        if tenant_id:
            api_url = f"{base_origin}/careers/api/embedjobs/default/active/{tenant_id}"
            api_resp = await client.get(api_url, headers={"Accept": "application/json", "User-Agent": headers["User-Agent"]})
            if api_resp.status_code == 200 and isinstance(api_resp.json(), list):
                jobs_data = api_resp.json()

        items: List[AtsJobItem] = []
        for job in jobs_data:
            jid = str(job.get("id") or "")
            title = str(job.get("title") or "")
            locs = job.get("jobLocations") or []
            loc_str = ", ".join(
                str(l.get("city") or l.get("name") or "") for l in locs if isinstance(l, dict)
            ).strip(", ") or None
            pub_at = None
            if job.get("publishedOn"):
                try:
                    pub_at = datetime.fromisoformat(str(job["publishedOn"]).replace("Z", "+00:00"))
                except Exception:
                    pub_at = None
            exp_val = job.get("experience") or job.get("minExperience")
            exp_phrase = f"Experience: {exp_val}." if exp_val is not None else ""
            desc = _strip_html(str(job.get("description") or ""))
            apply_url = f"{base_origin}/careers/jobdetails/{jid}" if jid else careers_url
            items.append(
                AtsJobItem(
                    external_id=jid or title,
                    title=title,
                    location=loc_str,
                    url=apply_url,
                    description_text=f"{title}. Location: {loc_str or 'India'}. {exp_phrase} {desc}",
                    published_at=pub_at,
                    source_type=SourceType.ATS_KEKA.value,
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
    elif provider == "workday":
        jobs = await fetch_workday_jobs(token)
    elif provider == "keka":
        jobs = await fetch_keka_jobs(token)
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
            persist_reject=not company.is_discovered_outside_watchlist,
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
