"""Cross-source deduplication engine with multi-source attribution."""

from difflib import SequenceMatcher
import hashlib
import re
from typing import Optional
from sqlalchemy.orm import Session

from app.models.entities import JobOpportunity, JobSource
from app.services.linkedin.extractor import canonicalize_url


def slugify_company(name: Optional[str]) -> str:
    if not name:
        return "unknown-company"
    cleaned = re.sub(r"\b(inc|ltd|llc|pvt|private|limited|corp|technologies|tech)\b\.?", "", name, flags=re.IGNORECASE)
    slug = re.sub(r"[^a-z0-9]+", "-", cleaned.lower()).strip("-")
    return slug or "unknown-company"


def normalize_title(title: Optional[str]) -> str:
    if not title:
        return "untitled-role"
    low = title.lower()
    # Canonicalize common synonyms so LinkedIn & ATS titles align
    low = re.sub(r"\bsde\b", "software development engineer", low)
    low = re.sub(r"\bswe\b", "software engineer", low)
    low = re.sub(r"[^a-z0-9\s]+", " ", low)
    return re.sub(r"\s+", " ", low).strip() or "untitled-role"


def compute_dedup_fingerprint(
    company_name: Optional[str],
    title: Optional[str],
    application_url: Optional[str] = None,
    linkedin_post_url: Optional[str] = None,
) -> str:
    """Compute a stable fingerprint for deduplication."""
    comp_slug = slugify_company(company_name)
    norm_title = normalize_title(title)
    if comp_slug != "unknown-company" and norm_title != "untitled-role":
        seed = f"{comp_slug}::{norm_title}"
    elif application_url:
        seed = f"app::{canonicalize_url(application_url)}"
    elif linkedin_post_url:
        seed = f"li::{canonicalize_url(linkedin_post_url)}"
    else:
        seed = f"{comp_slug}::{norm_title}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def compute_content_hash(text: str) -> str:
    normalized = re.sub(r"\s+", " ", (text or "").strip().lower())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def find_existing_opportunity(
    db: Session,
    *,
    company_name: Optional[str],
    title: Optional[str],
    application_url: Optional[str] = None,
    linkedin_post_url: Optional[str] = None,
    external_job_id: Optional[str] = None,
    source_type: Optional[str] = None,
    raw_text: str = "",
) -> Optional[JobOpportunity]:
    """Locate an existing canonical JobOpportunity across LinkedIn, ATS, and career sources."""
    # 1. Match by external job ID within the same source type
    if external_job_id and source_type:
        src = (
            db.query(JobSource)
            .filter(JobSource.external_job_id == external_job_id, JobSource.source_type == source_type)
            .first()
        )
        if src:
            return src.opportunity

    # 2. Match by canonical LinkedIn post URL
    if linkedin_post_url:
        canon_li = canonicalize_url(linkedin_post_url)
        opp = db.query(JobOpportunity).filter(JobOpportunity.original_linkedin_post_url == canon_li).first()
        if opp:
            return opp

    # 3. Match by canonical application URL
    if application_url:
        canon_app = canonicalize_url(application_url)
        opp = db.query(JobOpportunity).filter(JobOpportunity.application_url == canon_app).first()
        if opp:
            return opp

    # 4. Exact fingerprint match
    fp = compute_dedup_fingerprint(company_name, title, application_url, linkedin_post_url)
    opp = db.query(JobOpportunity).filter(JobOpportunity.dedup_fingerprint == fp).first()
    if opp:
        return opp

    # 5. Fuzzy title similarity within the same company (fast short-string check)
    comp_slug = slugify_company(company_name)
    norm_title = normalize_title(title)
    is_structured_ats = source_type in {
        "ATS_GREENHOUSE",
        "ATS_LEVER",
        "ATS_ASHBY",
        "ATS_WORKDAY",
        "ATS_KEKA",
    }
    if comp_slug != "unknown-company":
        candidates = (
            db.query(JobOpportunity)
            .filter(JobOpportunity.company_name.ilike(f"%{company_name.strip()}%"))
            .order_by(JobOpportunity.first_detected_at.desc())
            .limit(25)
            .all()
        )
        for cand in candidates:
            title_ratio = SequenceMatcher(None, norm_title, cand.normalized_title).ratio()
            if title_ratio >= 0.86:
                return cand
            if not is_structured_ats and raw_text and cand.description and norm_title == "untitled role":
                desc_ratio = SequenceMatcher(None, raw_text[:300].lower(), cand.description[:300].lower()).ratio()
                if desc_ratio >= 0.88:
                    return cand

    return None
