"""Global discovery engine for companies outside the user's watchlist."""

from datetime import datetime, timezone
import logging
import re
from typing import List, Optional
from urllib.parse import urlparse
from bs4 import BeautifulSoup
import httpx
from sqlalchemy.orm import Session

from app.models.entities import Company, CompanyWatchlist
from app.models.enums import SourceType
from app.services.dedup import compute_content_hash, slugify_company
from app.services.ingestion_pipeline import RawCandidate, ingest_candidate

logger = logging.getLogger(__name__)

BOT_HEADERS = {
    "User-Agent": "HiringRadarBot/1.0 (+https://github.com/ParasRana123/hiring_assistant)",
    "Accept": "application/json",
}

ATS_URL_PATTERNS = [
    ("greenhouse", re.compile(r"https?://(?:boards|job-boards)\.greenhouse\.io/([a-zA-Z0-9_-]+)", re.IGNORECASE)),
    ("lever", re.compile(r"https?://jobs\.lever\.co/([a-zA-Z0-9_.-]+)", re.IGNORECASE)),
    ("ashby", re.compile(r"https?://jobs\.ashbyhq\.com/([a-zA-Z0-9_.-]+)", re.IGNORECASE)),
    ("workday", re.compile(r"(https?://[a-zA-Z0-9_-]+\.wd\d+\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?[a-zA-Z0-9_-]+)", re.IGNORECASE)),
    ("keka", re.compile(r"(https?://[a-zA-Z0-9_-]+\.keka\.com/careers)", re.IGNORECASE)),
]


def extract_ats_from_url(url: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """Detect Greenhouse, Lever, or Ashby board tokens from any discovered application URL."""
    if not url:
        return None, None
    for provider, pattern in ATS_URL_PATTERNS:
        m = pattern.search(url)
        if m:
            token = m.group(1).strip("/")
            if token and token.lower() not in {"embed", "jobs", "apply"}:
                return provider, token
    return None, None


def register_discovered_company_ats(
    db: Session,
    company_name: str,
    application_url: Optional[str],
    auto_watch_discovered: bool = True,
) -> Optional[Company]:
    """
    When a new company is discovered from global boards/LinkedIn with a Greenhouse/Lever/Ashby link,
    store its ATS board token automatically so its official openings are monitored going forward.
    """
    provider, token = extract_ats_from_url(application_url)
    if not provider or not token:
        return None

    slug = slugify_company(company_name or token)
    co = db.query(Company).filter(Company.slug == slug).first()
    if co is None:
        co = Company(
            name=(company_name or token)[:255],
            slug=slug,
            ats_provider=provider,
            ats_board_token=token,
            is_discovered_outside_watchlist=True,
        )
        db.add(co)
        db.flush()
    else:
        if not co.ats_provider:
            co.ats_provider = provider
            co.ats_board_token = token

    if auto_watch_discovered:
        exists_wl = db.query(CompanyWatchlist).filter(CompanyWatchlist.company_id == co.id).first()
        if exists_wl is None:
            db.add(
                CompanyWatchlist(
                    company_id=co.id,
                    priority=7,
                    industry_group="Auto-Discovered",
                    is_active=True,
                    notes=f"Auto-discovered {provider} board from global feed",
                )
            )
    db.commit()
    db.refresh(co)
    return co


async def probe_company_ats_board(company_name: str, timeout: float = 6.0) -> tuple[Optional[str], Optional[str]]:
    """
    Probe public Greenhouse, Lever, and Ashby endpoints to auto-detect which ATS a company uses.
    """
    slug = slugify_company(company_name)
    candidates = [slug, slug.replace("-", "")]
    async with httpx.AsyncClient(timeout=timeout) as client:
        for cand in dict.fromkeys(candidates):
            if not cand or cand == "unknown-company":
                continue
            try:
                r = await client.get(f"https://boards-api.greenhouse.io/v1/boards/{cand}/jobs", headers=BOT_HEADERS)
                if r.status_code == 200 and isinstance(r.json().get("jobs"), list):
                    return "greenhouse", cand
            except Exception:
                pass
            try:
                r = await client.get(f"https://api.lever.co/v0/postings/{cand}?mode=json", headers=BOT_HEADERS)
                if r.status_code == 200 and isinstance(r.json(), list):
                    return "lever", cand
            except Exception:
                pass
            try:
                r = await client.get(f"https://api.ashbyhq.com/posting-api/job-board/{cand}", headers=BOT_HEADERS)
                if r.status_code == 200 and isinstance(r.json().get("jobs"), list):
                    return "ashby", cand
            except Exception:
                pass
            try:
                keka_url = f"https://{cand}.keka.com/careers"
                r = await client.get(keka_url, headers={"User-Agent": "Mozilla/5.0"})
                if r.status_code == 200 and "invalid tenant" not in r.text.lower():
                    return "keka", keka_url
            except Exception:
                pass
    return None, None


def _strip_html(html: str) -> str:
    if not html:
        return ""
    return BeautifulSoup(html, "lxml").get_text(" ", strip=True)


async def fetch_remotive_global_jobs(limit: int = 40) -> List[RawCandidate]:
    """Fetch public software engineering & intern/junior listings across global companies via Remotive API."""
    endpoints = [
        "https://remotive.com/api/remote-jobs?category=software-dev",
        "https://remotive.com/api/remote-jobs?search=intern",
        "https://remotive.com/api/remote-jobs?search=junior",
    ]
    jobs: list[dict] = []
    seen_ids: set[str] = set()
    async with httpx.AsyncClient(timeout=15.0) as client:
        for url in endpoints:
            resp = await client.get(url, headers=BOT_HEADERS)
            resp.raise_for_status()
            for j in (resp.json() or {}).get("jobs") or []:
                jid = str(j.get("id"))
                if jid not in seen_ids:
                    seen_ids.add(jid)
                    jobs.append(j)

    out: List[RawCandidate] = []
    for j in jobs[:limit]:
        pub_at = None
        if j.get("publication_date"):
            try:
                pub_at = datetime.fromisoformat(str(j["publication_date"]).replace("Z", "+00:00"))
            except Exception:
                pub_at = None
        title = str(j.get("title") or "")
        company = str(j.get("company_name") or "")
        loc = str(j.get("candidate_required_location") or "Remote")
        desc = _strip_html(j.get("description") or "")
        app_url = str(j.get("url") or "")
        out.append(
            RawCandidate(
                raw_text=f"{title} at {company}. Location: {loc}. {desc[:4000]}",
                title_hint=title,
                company_hint=company,
                source_type=SourceType.OTHER.value,
                source_url=app_url,
                external_job_id=f"remotive:{j.get('id')}",
                application_url=app_url,
                published_at=pub_at,
                ingestion_channel="global_remotive",
                source_is_structured_ats=True,
            )
        )
    return out


async def fetch_arbeitnow_global_jobs(limit: int = 40) -> List[RawCandidate]:
    """Fetch public tech job postings across global companies via Arbeitnow API."""
    url = "https://www.arbeitnow.com/api/job-board-api"
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(url, headers=BOT_HEADERS)
        resp.raise_for_status()
        jobs = (resp.json() or {}).get("data") or []

    out: List[RawCandidate] = []
    for j in jobs[:limit]:
        title = str(j.get("title") or "")
        company = str(j.get("company_name") or "")
        loc = str(j.get("location") or "")
        desc = _strip_html(j.get("description") or "")
        app_url = str(j.get("url") or "")
        pub_at = None
        if isinstance(j.get("created_at"), (int, float)):
            pub_at = datetime.fromtimestamp(float(j["created_at"]), tz=timezone.utc)
        out.append(
            RawCandidate(
                raw_text=f"{title} at {company}. Location: {loc}. {desc[:4000]}",
                title_hint=title,
                company_hint=company,
                source_type=SourceType.OTHER.value,
                source_url=app_url,
                external_job_id=f"arbeitnow:{j.get('slug') or compute_content_hash(app_url)[:16]}",
                application_url=app_url,
                published_at=pub_at,
                ingestion_channel="global_arbeitnow",
                source_is_structured_ats=True,
            )
        )
    return out


async def fetch_hn_startup_hiring(limit: int = 30) -> List[RawCandidate]:
    """Fetch recent Y Combinator / Hacker News 'Who is Hiring' internship & new-grad posts."""
    url = "https://hn.algolia.com/api/v1/search_by_date"
    params = {"query": "intern OR fresher OR new grad software", "tags": "comment", "hitsPerPage": limit}
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(url, params=params, headers=BOT_HEADERS)
        resp.raise_for_status()
        hits = (resp.json() or {}).get("hits") or []

    out: List[RawCandidate] = []
    for h in hits:
        text = _strip_html(h.get("comment_text") or "")
        if len(text) < 40:
            continue
        oid = str(h.get("objectID") or "")
        hn_url = f"https://news.ycombinator.com/item?id={oid}"
        pub_at = None
        if h.get("created_at"):
            try:
                pub_at = datetime.fromisoformat(str(h["created_at"]).replace("Z", "+00:00"))
            except Exception:
                pub_at = None
        out.append(
            RawCandidate(
                raw_text=text[:5000],
                source_type=SourceType.OTHER.value,
                source_url=hn_url,
                external_job_id=f"hn:{oid}",
                published_at=pub_at,
                ingestion_channel="global_yc_hn",
                source_is_structured_ats=False,
            )
        )
    return out


SIMPLIFY_COMMUNITY_JSON_FEEDS = [
    (
        "simplify_internships_2026",
        "https://raw.githubusercontent.com/SimplifyJobs/Summer2026-Internships/dev/.github/scripts/listings.json",
        "INTERNSHIP",
    ),
    (
        "simplify_newgrad_2026",
        "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json",
        "FRESHER_FULLTIME",
    ),
]


async def fetch_simplify_community_jobs(limit_per_feed: int = 120) -> tuple[List[RawCandidate], List[tuple[str, str]]]:
    """
    Fetch active Software/AI/ML/Data Internships & New-Grad listings from public SimplifyJobs feeds,
    prioritizing India & Remote listings, while also returning all (company_name, url) pairs
    so their Lever/Greenhouse/Ashby/Workday boards can be auto-registered.
    """
    candidates: List[RawCandidate] = []
    discovered_links: List[tuple[str, str]] = []

    async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
        for feed_name, url, _default_cat in SIMPLIFY_COMMUNITY_JSON_FEEDS:
            try:
                resp = await client.get(url, headers=BOT_HEADERS)
                resp.raise_for_status()
                rows = resp.json()
            except Exception as exc:
                logger.warning("Failed to fetch community feed %s: %s", feed_name, exc)
                continue

            if not isinstance(rows, list):
                continue

            active_rows = [
                r
                for r in rows
                if isinstance(r, dict) and r.get("active") is True and r.get("is_visible") is not False
            ]

            # Collect ATS links across ALL active rows for automatic company discovery
            for r in active_rows:
                comp = str(r.get("company_name") or "").strip()
                job_url = str(r.get("url") or "").strip()
                if comp and job_url:
                    discovered_links.append((comp, job_url))

            # Prioritize India & Remote & newest listings for direct ingestion
            def _sort_key(item: dict) -> tuple[int, float]:
                locs = " ".join(str(x) for x in (item.get("locations") or []))
                is_india = 1 if any(k in locs.lower() for k in ("india", "bengaluru", "bangalore", "hyderabad", "noida", "gurugram", "pune", "mumbai", "chennai")) else 0
                ts = float(item.get("date_posted") or 0)
                return (is_india, ts)

            active_rows.sort(key=_sort_key, reverse=True)
            for r in active_rows[:limit_per_feed]:
                title = str(r.get("title") or "")
                company = str(r.get("company_name") or "")
                locs = ", ".join(str(x) for x in (r.get("locations") or [])) or "Unspecified"
                terms = ", ".join(str(x) for x in (r.get("terms") or []))
                cat = str(r.get("category") or "")
                job_url = str(r.get("url") or "")
                pub_at = None
                if isinstance(r.get("date_posted"), (int, float)) and r["date_posted"] > 0:
                    pub_at = datetime.fromtimestamp(float(r["date_posted"]), tz=timezone.utc)
                is_new_grad = "newgrad" in feed_name
                exp_hint = "0-1 years / New Grad." if is_new_grad else ""
                candidates.append(
                    RawCandidate(
                        raw_text=f"{title} at {company}. Category: {cat}. Location: {locs}. Terms: {terms}. {exp_hint}",
                        title_hint=title,
                        company_hint=company,
                        source_type=SourceType.OTHER.value,
                        source_url=job_url,
                        external_job_id=f"{feed_name}:{r.get('id') or compute_content_hash(job_url)[:16]}",
                        application_url=job_url,
                        published_at=pub_at,
                        ingestion_channel=feed_name,
                        source_is_structured_ats=True,
                    )
                )

    return candidates, discovered_links


async def sync_global_discovery(db: Session, *, notify: bool = True, max_ats_boards_to_sync: int = 25) -> dict[str, int]:
    """
    Poll global public job & community ATS feeds (outside the user's watchlist),
    auto-register newly discovered company ATS boards (Lever, Greenhouse, Ashby, Workday, Keka),
    and poll newly discovered Lever/Greenhouse/Ashby boards right away.
    """
    from app.services.monitors.ats_clients import sync_ats_company

    candidates: List[RawCandidate] = []
    source_errors = 0

    for fetcher in (fetch_remotive_global_jobs, fetch_arbeitnow_global_jobs, fetch_hn_startup_hiring):
        try:
            candidates.extend(await fetcher())
        except Exception as exc:
            source_errors += 1
            logger.warning("Global discovery source %s failed: %s", fetcher.__name__, exc)

    discovered_links: List[tuple[str, str]] = []
    try:
        simplify_cands, simplify_links = await fetch_simplify_community_jobs()
        candidates.extend(simplify_cands)
        discovered_links.extend(simplify_links)
    except Exception as exc:
        source_errors += 1
        logger.warning("Simplify community feed failed: %s", exc)

    new_count = 0
    discovered_ats = 0
    for cand in candidates:
        opp, created = await ingest_candidate(db, cand, notify=notify, persist_reject=False)
        if created and opp is not None:
            new_count += 1
        if opp is not None and opp.application_url:
            co = register_discovered_company_ats(db, opp.company_name, opp.application_url)
            if co is not None:
                discovered_ats += 1

    # Register unique ATS boards discovered across all 5,000+ community listings
    seen_slugs: set[str] = set()
    newly_registered_companies: List[Company] = []
    for comp_name, url in discovered_links:
        prov, tok = extract_ats_from_url(url)
        if not prov or not tok or prov not in {"lever", "greenhouse", "ashby"}:
            continue
        key = f"{prov}:{tok.lower()}"
        if key in seen_slugs:
            continue
        seen_slugs.add(key)
        existed = db.query(Company).filter(Company.ats_provider == prov, Company.ats_board_token == tok).first()
        co = register_discovered_company_ats(db, comp_name, url, auto_watch_discovered=True)
        if co is not None:
            discovered_ats += 1
            if existed is None:
                newly_registered_companies.append(co)

    # Immediately sync a batch of newly discovered Lever/Greenhouse/Ashby boards so their jobs appear right away
    for co in newly_registered_companies[:max_ats_boards_to_sync]:
        try:
            res = await sync_ats_company(db, co, notify=notify)
            new_count += res["new_or_updated"]
        except Exception as exc:
            logger.debug("Initial sync failed for auto-discovered %s: %s", co.name, exc)

    return {
        "scanned": len(candidates),
        "new_opportunities": new_count,
        "discovered_ats_boards": discovered_ats,
        "source_errors": source_errors,
    }
