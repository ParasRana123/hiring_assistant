"""Permitted public career page & RSS startup feed monitors with robots.txt compliance."""

from dataclasses import dataclass
import logging
from typing import List, Optional
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup
import httpx
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.models.entities import AtsJobSnapshot, Company
from app.models.enums import SourceType
from app.services.dedup import compute_content_hash
from app.services.ingestion_pipeline import RawCandidate, ingest_candidate

logger = logging.getLogger(__name__)

BOT_USER_AGENT = "HiringRadarBot"
JOB_LINK_HINT_WORDS = (
    "intern",
    "software",
    "engineer",
    "developer",
    "graduate",
    "fresher",
    "sde",
    "backend",
    "frontend",
    "full-stack",
    "fullstack",
    "data",
    "ml",
    "devops",
)


@dataclass
class CareerLinkCandidate:
    title: str
    url: str
    context_text: str


async def is_url_allowed_by_robots(url: str, timeout: float = 5.0) -> bool:
    """Check robots.txt before fetching a public company career page."""
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(robots_url, headers={"User-Agent": BOT_USER_AGENT})
            if resp.status_code >= 400:
                return True
            rp = RobotFileParser()
            rp.parse(resp.text.splitlines())
            return rp.can_fetch(BOT_USER_AGENT, url)
    except Exception:
        return True


def parse_career_page_links(html: str, base_url: str) -> List[CareerLinkCandidate]:
    """Extract job-related links from a public HTML career page."""
    soup = BeautifulSoup(html, "lxml")
    candidates: List[CareerLinkCandidate] = []
    seen: set[str] = set()
    for a_tag in soup.find_all("a", href=True):
        text = a_tag.get_text(" ", strip=True)
        href = urljoin(base_url, str(a_tag["href"]).strip())
        if not href.startswith(("http://", "https://")) or href in seen:
            continue
        combined_low = f"{text} {href}".lower()
        if any(word in combined_low for word in JOB_LINK_HINT_WORDS) and len(text) >= 4:
            seen.add(href)
            parent_text = a_tag.parent.get_text(" ", strip=True) if a_tag.parent else text
            candidates.append(
                CareerLinkCandidate(
                    title=text[:200],
                    url=href,
                    context_text=f"{text}. {parent_text}"[:1500],
                )
            )
    return candidates


async def sync_public_career_page(
    db: Session,
    company: Company,
    *,
    notify: bool = True,
) -> dict[str, int]:
    """Monitor a permitted public company career page incrementally."""
    if not company.career_page_url:
        return {"scanned": 0, "new_or_updated": 0}

    if not await is_url_allowed_by_robots(company.career_page_url):
        logger.info("Skipping %s career page per robots.txt policy.", company.name)
        return {"scanned": 0, "new_or_updated": 0}

    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
        resp = await client.get(
            company.career_page_url,
            headers={"User-Agent": f"{BOT_USER_AGENT}/1.0"},
        )
        resp.raise_for_status()

    links = parse_career_page_links(resp.text, company.career_page_url)
    source_name = f"career:{company.slug}"
    now = utcnow()
    existing_snaps = {
        s.external_job_id: s
        for s in db.query(AtsJobSnapshot).filter(AtsJobSnapshot.source_name == source_name).all()
    }

    new_or_updated = 0
    for item in links[:40]:
        ext_id = compute_content_hash(item.url)[:32]
        c_hash = compute_content_hash(f"{item.title}::{item.context_text}")
        snap = existing_snaps.get(ext_id)
        if snap and snap.content_hash == c_hash:
            snap.last_seen_at = now
            continue

        if snap is None:
            snap = AtsJobSnapshot(
                source_name=source_name,
                company_slug=company.slug,
                external_job_id=ext_id,
                title=item.title[:512],
                content_hash=c_hash,
                is_open=True,
                first_seen_at=now,
                last_seen_at=now,
            )
            db.add(snap)
        else:
            snap.content_hash = c_hash
            snap.last_seen_at = now
        db.commit()

        await ingest_candidate(
            db,
            RawCandidate(
                raw_text=item.context_text,
                title_hint=item.title,
                company_hint=company.name,
                source_type=SourceType.CAREER_PAGE.value,
                source_url=company.career_page_url,
                external_job_id=ext_id,
                application_url=item.url,
                source_is_structured_ats=True,
            ),
            notify=notify,
        )
        new_or_updated += 1

    db.commit()
    return {"scanned": len(links), "new_or_updated": new_or_updated}


def parse_rss_job_feed(xml_content: str) -> List[tuple[str, str, str]]:
    """Parse standard RSS/Atom job feed items into (title, link, description)."""
    root = ET.fromstring(xml_content)
    items: List[tuple[str, str, str]] = []
    # RSS 2.0
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        desc = (item.findtext("description") or "").strip()
        if title and link:
            items.append((title, link, BeautifulSoup(desc, "lxml").get_text(" ", strip=True)))
    # Atom
    if not items:
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall(".//atom:entry", ns):
            title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
            link_el = entry.find("atom:link", ns)
            link = (link_el.attrib.get("href") if link_el is not None else "") or ""
            summary = (entry.findtext("atom:summary", default="", namespaces=ns) or "").strip()
            if title and link:
                items.append((title, link, BeautifulSoup(summary, "lxml").get_text(" ", strip=True)))
    return items


async def sync_rss_job_feed(
    db: Session,
    feed_url: str,
    *,
    source_label: str = "startup_rss",
    notify: bool = True,
) -> dict[str, int]:
    """Fetch and ingest eligible opportunities from a permitted RSS/Atom job feed."""
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
        resp = await client.get(feed_url, headers={"User-Agent": f"{BOT_USER_AGENT}/1.0"})
        resp.raise_for_status()

    entries = parse_rss_job_feed(resp.text)
    ingested = 0
    for title, link, desc in entries[:50]:
        await ingest_candidate(
            db,
            RawCandidate(
                raw_text=f"{title}\n{desc}",
                title_hint=title,
                source_type=SourceType.RSS_FEED.value,
                source_url=feed_url,
                external_job_id=compute_content_hash(link)[:32],
                application_url=link,
                ingestion_channel=source_label,
                source_is_structured_ats=True,
            ),
            notify=notify,
        )
        ingested += 1
    return {"scanned": len(entries), "ingested": ingested}
