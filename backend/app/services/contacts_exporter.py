"""Extract verified public HR / recruiting contacts per company and export to CSV."""

import csv
import io
import re
from typing import Dict, List, Optional
from sqlalchemy.orm import Session

from app.models.entities import Company, JobOpportunity, LinkedInPost, Recruiter

EMAIL_REGEX = re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b")

BOILERPLATE_EMAIL_PREFIXES = (
    "noreply",
    "no-reply",
    "donotreply",
    "do-not-reply",
    "privacy",
    "security",
    "legal",
    "compliance",
    "eeocompliance",
    "accommodation",
    "accommodations",
    "reasonableaccommodation",
    "reasonable-accommodation",
    "accessibility",
    "candidateaccommodation",
    "dmca",
    "abuse",
    "postmaster",
    "mailer-daemon",
    "verifyjoboffer",
    "agency-partnerships",
    "info@",
)

IGNORED_EMAIL_DOMAINS = (
    "example.com",
    "domain.com",
    "email.com",
    "sentry.io",
    "wixpress.com",
    "linkedin.com",
    "greenhouse.io",
    "lever.co",
    "ashbyhq.com",
)

HR_PRIORITY_PREFIXES = (
    "hr",
    "talent",
    "recruit",
    "careers",
    "career",
    "jobs",
    "job",
    "hiring",
    "resumes",
    "resume",
    "people",
    "campus",
    "university",
    "intern",
)


def is_valid_hr_candidate_email(email: str) -> bool:
    """Return True if email looks like a real public HR/recruiting or team contact (not legal/privacy boilerplate)."""
    em = email.strip().lower()
    if "@" not in em or len(em) > 120:
        return False
    local, domain = em.split("@", 1)
    if any(domain == d or domain.endswith(f".{d}") for d in IGNORED_EMAIL_DOMAINS):
        return False
    if any(em.endswith(ext) for ext in (".png", ".jpg", ".jpeg", ".svg", ".gif", ".webp")):
        return False
    if any(local.startswith(pref) or pref in local for pref in BOILERPLATE_EMAIL_PREFIXES):
        return False
    return True


def _email_sort_key(email: str) -> tuple[int, str]:
    local = email.split("@", 1)[0].lower()
    is_hr = 0 if any(p in local for p in HR_PRIORITY_PREFIXES) else 1
    return (is_hr, email.lower())


def extract_emails_from_text(text: Optional[str]) -> List[str]:
    if not text:
        return []
    found: set[str] = set()
    for m in EMAIL_REGEX.findall(text):
        em = m.strip().lower()
        if is_valid_hr_candidate_email(em):
            found.add(em)
    return sorted(found, key=_email_sort_key)


def build_company_hr_contacts(db: Session) -> List[Dict[str, str]]:
    """
    Collect verified public HR/recruiting contacts for all companies in the database.
    Never invents or guesses email addresses.
    """
    companies = db.query(Company).order_by(Company.name.asc()).all()
    emails_by_company: Dict[int, set[str]] = {}
    emails_by_name: Dict[str, set[str]] = {}

    for opp in db.query(JobOpportunity).filter(JobOpportunity.description.is_not(None)).all():
        extracted = extract_emails_from_text(opp.description)
        if not extracted:
            continue
        if opp.company_id is not None:
            emails_by_company.setdefault(opp.company_id, set()).update(extracted)
        if opp.company_name:
            emails_by_name.setdefault(opp.company_name.strip().lower(), set()).update(extracted)

    for post in db.query(LinkedInPost).all():
        extracted = extract_emails_from_text(post.post_content)
        if extracted and post.opportunity and post.opportunity.company_id:
            emails_by_company.setdefault(post.opportunity.company_id, set()).update(extracted)

    recruiters_by_company: Dict[int, List[str]] = {}
    for rec in db.query(Recruiter).all():
        if rec.company_id is None:
            continue
        if "@" in rec.name:
            emails_by_company.setdefault(rec.company_id, set()).add(rec.name.strip().lower())
            continue
        label = rec.name
        if rec.designation:
            label = f"{label} ({rec.designation})"
        if rec.profile_url:
            label = f"{label} - {rec.profile_url}"
        recruiters_by_company.setdefault(rec.company_id, []).append(label)

    rows: List[Dict[str, str]] = []
    for co in companies:
        emails = set(emails_by_company.get(co.id, set()))
        emails.update(emails_by_name.get(co.name.strip().lower(), set()))
        sorted_emails = sorted(emails, key=_email_sort_key)
        rec_labels = recruiters_by_company.get(co.id, [])

        contacts_parts: List[str] = []
        if sorted_emails:
            contacts_parts.extend(sorted_emails)
        if rec_labels:
            contacts_parts.extend(rec_labels)

        ats_or_career = co.career_page_url or ""
        if not ats_or_career and co.ats_provider and co.ats_board_token:
            if co.ats_provider == "greenhouse":
                ats_or_career = f"https://boards.greenhouse.io/{co.ats_board_token}"
            elif co.ats_provider == "lever":
                ats_or_career = f"https://jobs.lever.co/{co.ats_board_token}"
            elif co.ats_provider == "ashby":
                ats_or_career = f"https://jobs.ashbyhq.com/{co.ats_board_token}"
            elif co.ats_provider in {"workday", "keka"}:
                ats_or_career = co.ats_board_token

        rows.append(
            {
                "company_name": co.name,
                "hr_contact_details": "; ".join(contacts_parts),
                "contact_status": "Verified Public Contact" if contacts_parts else "Not Publicly Listed",
                "careers_or_ats_url": ats_or_career,
            }
        )

    # Sort companies with verified HR contacts first, then alphabetically
    rows.sort(key=lambda r: (0 if r["hr_contact_details"] else 1, r["company_name"].lower()))
    return rows


def render_contacts_csv(rows: List[Dict[str, str]]) -> str:
    """Serialize company HR contact rows to CSV string."""
    buf = io.StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=["company_name", "hr_contact_details", "contact_status", "careers_or_ats_url"],
    )
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()
