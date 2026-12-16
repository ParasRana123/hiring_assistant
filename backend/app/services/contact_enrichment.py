"""Verified public HR/recruiting contact enrichment (Public ATS + Apollo + LinkedIn Connections CSV)."""

import asyncio
import csv
import io
import logging
from typing import Dict, List, Optional
import httpx
from sqlalchemy.orm import Session

from app.integrations.apollo import ApolloClient, ApolloPlanLimitationError
from app.models.entities import Company, Recruiter
from app.services.contacts_exporter import extract_emails_from_text

logger = logging.getLogger(__name__)

BOT_HEADERS = {
    "User-Agent": "HiringRadarBot/1.0 (+https://github.com/ParasRana123/hiring_assistant)",
    "Accept": "application/json,text/html",
}


def _save_verified_contact(
    db: Session,
    company_id: int,
    contact_value: str,
    designation: str,
    source_url: Optional[str] = None,
) -> bool:
    """Persist a verified contact into Recruiter table if not already present."""
    clean = contact_value.strip()
    if not clean:
        return False
    exists = (
        db.query(Recruiter)
        .filter(Recruiter.company_id == company_id, Recruiter.name == clean)
        .first()
    )
    if exists is not None:
        return False
    db.add(
        Recruiter(
            company_id=company_id,
            name=clean[:255],
            designation=designation[:255],
            profile_url=source_url[:1024] if source_url else None,
        )
    )
    return True


async def _fetch_public_emails_for_company(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    co: Company,
) -> tuple[Company, List[str], Optional[str]]:
    """Fetch public ATS JSON (Lever/Ashby/Greenhouse) and extract verified recruiting emails."""
    prov = (co.ats_provider or "").lower()
    tok = (co.ats_board_token or "").strip()
    if not prov or not tok:
        return co, [], None

    async with sem:
        try:
            if prov == "lever":
                url = f"https://api.lever.co/v0/postings/{tok}?mode=json"
                r = await client.get(url, headers=BOT_HEADERS)
                if r.status_code != 200:
                    return co, [], None
                texts = []
                for j in (r.json() or [])[:30]:
                    texts.append(str(j.get("descriptionPlain") or j.get("description") or ""))
                return co, extract_emails_from_text("\n".join(texts)), f"https://jobs.lever.co/{tok}"

            if prov == "ashby":
                url = f"https://api.ashbyhq.com/posting-api/job-board/{tok}"
                r = await client.get(url, headers=BOT_HEADERS)
                if r.status_code != 200:
                    return co, [], None
                texts = []
                for j in ((r.json() or {}).get("jobs") or [])[:30]:
                    texts.append(str(j.get("descriptionPlain") or j.get("descriptionHtml") or ""))
                return co, extract_emails_from_text("\n".join(texts)), f"https://jobs.ashbyhq.com/{tok}"

            if prov == "greenhouse":
                url = f"https://boards-api.greenhouse.io/v1/boards/{tok}/jobs?content=true"
                r = await client.get(url, headers=BOT_HEADERS)
                if r.status_code != 200:
                    return co, [], None
                texts = []
                for j in ((r.json() or {}).get("jobs") or [])[:25]:
                    texts.append(str(j.get("content") or ""))
                return co, extract_emails_from_text("\n".join(texts)), f"https://boards.greenhouse.io/{tok}"
        except Exception:
            return co, [], None
    return co, [], None


async def enrich_company_contacts(
    db: Session,
    *,
    max_companies: int = 250,
    try_apollo: bool = True,
) -> Dict[str, object]:
    """
    Enrich HR/recruiting contacts across monitored companies:
    1. Tries Apollo People Search if API key is configured (reports plan limit cleanly if 403).
    2. Scans public Lever/Ashby/Greenhouse ATS postings concurrently for verified public HR emails.
    """
    apollo_status = "not_configured"
    apollo_found = 0

    companies = (
        db.query(Company)
        .filter(Company.ats_provider.in_(["lever", "ashby", "greenhouse"]))
        .order_by(Company.id.asc())
        .limit(max_companies)
        .all()
    )

    if try_apollo:
        apollo = ApolloClient()
        if apollo.is_configured:
            try:
                for co in companies[:10]:
                    people = await apollo.search_hr_people(organization_name=co.name, limit=3)
                    for person in people:
                        em = person.get("email")
                        name = person.get("name") or ""
                        title = person.get("title") or "HR / Recruiter"
                        if em:
                            if _save_verified_contact(db, co.id, em, f"{name} - {title}".strip(" -"), person.get("linkedin_url")):
                                apollo_found += 1
                apollo_status = "active"
            except ApolloPlanLimitationError as exc:
                apollo_status = f"blocked_by_free_plan: {exc}"
                logger.info("Apollo People Search blocked on Free plan: %s", exc)
            except Exception as exc:
                apollo_status = f"error: {exc}"

    sem = asyncio.Semaphore(20)
    public_emails_added = 0
    companies_with_new_emails = 0

    async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
        tasks = [_fetch_public_emails_for_company(client, sem, co) for co in companies]
        results = await asyncio.gather(*tasks)

    for co, emails, src_url in results:
        if not emails:
            continue
        added_here = False
        for em in emails[:4]:
            if _save_verified_contact(db, co.id, em, "Verified Public HR Email", src_url):
                public_emails_added += 1
                added_here = True
        if added_here:
            companies_with_new_emails += 1

    db.commit()
    return {
        "companies_scanned": len(companies),
        "apollo_status": apollo_status,
        "apollo_contacts_added": apollo_found,
        "public_emails_added": public_emails_added,
        "companies_newly_enriched": companies_with_new_emails,
    }


def import_linkedin_connections_csv(db: Session, csv_text: str) -> dict[str, int]:
    """
    Import a user-exported LinkedIn Connections.csv (obtained legally from LinkedIn Settings)
    and match HR/Recruiting connections to monitored companies.
    """
    lines = csv_text.splitlines()
    # LinkedIn Connections.csv often has a 3-line preamble before 'First Name,Last Name,...'
    header_idx = 0
    for idx, line in enumerate(lines[:10]):
        if "First Name" in line and "Company" in line:
            header_idx = idx
            break

    reader = csv.DictReader(io.StringIO("\n".join(lines[header_idx:])))
    matched = 0
    companies = {c.name.strip().lower(): c for c in db.query(Company).all()}

    hr_keywords = ("hr", "recruit", "talent", "people", "hiring", "campus", "university")
    for row in reader:
        comp_name = (row.get("Company") or "").strip()
        pos = (row.get("Position") or "").strip()
        email = (row.get("Email Address") or "").strip()
        url = (row.get("URL") or "").strip()
        first = (row.get("First Name") or "").strip()
        last = (row.get("Last Name") or "").strip()
        full_name = f"{first} {last}".strip()

        if not comp_name:
            continue
        if not email and not any(k in pos.lower() for k in hr_keywords):
            continue

        co = companies.get(comp_name.lower())
        if co is None:
            continue
        val = email if email else full_name
        if val and _save_verified_contact(db, co.id, val, pos or "LinkedIn Connection", url or None):
            matched += 1

    db.commit()
    return {"connections_matched": matched}
