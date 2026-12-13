"""Unified opportunity ingestion pipeline: Extract -> Classify -> Deduplicate -> Persist -> Notify."""

from dataclasses import dataclass, field
from datetime import datetime
import logging
from typing import List, Optional, Sequence
from sqlalchemy.orm import Session

from app.core.redis_client import RedisCoordinator
from app.db.base import utcnow
from app.models.entities import (
    ApplicationUrl,
    Company,
    EligibilityClassification,
    ExperienceRequirement,
    GraduationBatchEligibility,
    JobOpportunity,
    JobSource,
    LinkedInPost,
    Recruiter,
)
from app.models.enums import EligibilityDecision, OpportunityCategory, SourceType
from app.services.ai.eligibility import evaluate_eligibility
from app.services.ai.extractor import extract_opportunity
from app.services.ai.ollama_client import OllamaClient
from app.services.dedup import (
    compute_content_hash,
    compute_dedup_fingerprint,
    find_existing_opportunity,
    normalize_title,
    slugify_company,
)
from app.services.linkedin.extractor import canonicalize_url
from app.services.notifications.dispatcher import dispatch_instant_notifications

logger = logging.getLogger(__name__)


@dataclass
class RawCandidate:
    raw_text: str
    source_type: str
    title_hint: Optional[str] = None
    company_hint: Optional[str] = None
    subject_hint: Optional[str] = None
    source_url: Optional[str] = None
    external_job_id: Optional[str] = None
    post_url: Optional[str] = None
    application_url: Optional[str] = None
    recruiter_name: Optional[str] = None
    recruiter_designation: Optional[str] = None
    extra_links: List[str] = field(default_factory=list)
    published_at: Optional[datetime] = None
    email_message_id: Optional[str] = None
    ingestion_channel: Optional[str] = None
    source_is_structured_ats: bool = False


def _get_or_create_company(db: Session, company_name: Optional[str]) -> Optional[Company]:
    if not company_name or not company_name.strip():
        return None
    slug = slugify_company(company_name)
    company = db.query(Company).filter(Company.slug == slug).first()
    if company is None:
        company = Company(
            name=company_name.strip()[:255],
            slug=slug,
            is_discovered_outside_watchlist=True,
        )
        db.add(company)
        db.flush()
    return company


def _get_or_create_recruiter(
    db: Session,
    name: Optional[str],
    designation: Optional[str],
    company_id: Optional[int],
) -> Optional[Recruiter]:
    if not name or not name.strip():
        return None
    rec = (
        db.query(Recruiter)
        .filter(Recruiter.name == name.strip(), Recruiter.company_id == company_id)
        .first()
    )
    if rec is None:
        rec = Recruiter(
            name=name.strip()[:255],
            designation=designation.strip()[:255] if designation else None,
            company_id=company_id,
        )
        db.add(rec)
        db.flush()
    return rec


async def ingest_candidate(
    db: Session,
    candidate: RawCandidate,
    *,
    ollama_client: Optional[OllamaClient] = None,
    notify: bool = True,
    retry_delays: Sequence[float] = (1.0, 2.0, 4.0),
    redis_coordinator: Optional[RedisCoordinator] = None,
    persist_reject: bool = True,
) -> tuple[Optional[JobOpportunity], bool]:
    """
    Process a raw job/LinkedIn candidate end-to-end.
    Returns (JobOpportunity | None, is_newly_created).
    """
    payload, llm_json, llm_model = await extract_opportunity(
        candidate.raw_text,
        title_hint=candidate.title_hint,
        company_hint=candidate.company_hint,
        subject_hint=candidate.subject_hint,
        post_url_hint=candidate.post_url,
        application_url_hint=candidate.application_url,
        recruiter_name_hint=candidate.recruiter_name,
        recruiter_designation_hint=candidate.recruiter_designation,
        extra_links=candidate.extra_links,
        ollama_client=ollama_client,
        source_is_structured_ats=candidate.source_is_structured_ats,
    )

    evaluation = evaluate_eligibility(
        payload,
        raw_text=candidate.raw_text,
        source_type=candidate.source_type,
        llm_model=llm_model,
        raw_llm_output=llm_json,
    )

    if not persist_reject and evaluation.decision == EligibilityDecision.REJECT:
        logger.debug(
            "Discarded REJECT listing from %s: %s (%s)",
            payload.company_name or candidate.company_hint,
            payload.job_title or candidate.title_hint,
            evaluation.reason,
            extra={"decision": "REJECT", "source": candidate.source_type},
        )
        return None, False

    company_name = payload.company_name or candidate.company_hint or "Unknown Company"
    job_title = payload.job_title or candidate.title_hint or "Software Role (Unspecified)"
    canon_app_url = canonicalize_url(payload.application_url) if payload.application_url else None
    canon_li_url = canonicalize_url(payload.original_linkedin_post_url) if payload.original_linkedin_post_url else None
    content_hash = compute_content_hash(candidate.raw_text)

    existing = find_existing_opportunity(
        db,
        company_name=company_name,
        title=job_title,
        application_url=canon_app_url,
        linkedin_post_url=canon_li_url,
        external_job_id=candidate.external_job_id,
        source_type=candidate.source_type,
        raw_text=candidate.raw_text,
    )

    now = utcnow()
    if existing is not None:
        existing.last_seen_at = now
        if canon_app_url and not existing.application_url:
            existing.application_url = canon_app_url
        if canon_li_url and not existing.original_linkedin_post_url:
            existing.original_linkedin_post_url = canon_li_url

        has_source = (
            db.query(JobSource)
            .filter(
                JobSource.opportunity_id == existing.id,
                JobSource.source_type == candidate.source_type,
                JobSource.external_job_id == candidate.external_job_id,
            )
            .first()
        )
        if has_source:
            has_source.last_seen_at = now
        else:
            db.add(
                JobSource(
                    opportunity_id=existing.id,
                    source_type=candidate.source_type,
                    external_job_id=candidate.external_job_id,
                    source_url=canon_li_url or canon_app_url or candidate.source_url,
                    raw_content_hash=content_hash,
                    first_seen_at=now,
                    last_seen_at=now,
                )
            )
        db.commit()
        db.refresh(existing)
        return existing, False

    company = _get_or_create_company(db, company_name if company_name != "Unknown Company" else None)
    fp = compute_dedup_fingerprint(company_name, job_title, canon_app_url, canon_li_url)

    # Guarantee fingerprint uniqueness even for sparse unspecified titles
    if db.query(JobOpportunity).filter(JobOpportunity.dedup_fingerprint == fp).first():
        fp = compute_content_hash(f"{fp}::{content_hash}::{now.timestamp()}")

    opp = JobOpportunity(
        company_id=company.id if company else None,
        company_name=company_name[:255],
        title=job_title[:512],
        normalized_title=normalize_title(job_title)[:512],
        category=evaluation.category.value,
        eligibility_decision=evaluation.decision.value,
        eligibility_reason=evaluation.reason,
        relevance_score=evaluation.relevance_score,
        experience_min_years=payload.experience_min_years,
        experience_max_years=payload.experience_max_years,
        experience_text=payload.experience_text,
        graduation_batches=payload.eligible_graduation_batches,
        required_skills=payload.required_skills,
        location=payload.location,
        work_mode=payload.work_mode.value,
        description=candidate.raw_text[:12000],
        primary_source=candidate.source_type,
        application_url=canon_app_url,
        original_linkedin_post_url=canon_li_url,
        dedup_fingerprint=fp,
        published_at=candidate.published_at,
        first_detected_at=now,
        last_seen_at=now,
    )
    db.add(opp)
    db.flush()

    db.add(
        JobSource(
            opportunity_id=opp.id,
            source_type=candidate.source_type,
            external_job_id=candidate.external_job_id,
            source_url=canon_li_url or canon_app_url or candidate.source_url,
            raw_content_hash=content_hash,
            first_seen_at=now,
            last_seen_at=now,
        )
    )

    db.add(
        EligibilityClassification(
            opportunity_id=opp.id,
            decision=evaluation.decision.value,
            category=evaluation.category.value,
            relevance_score=evaluation.relevance_score,
            reason=evaluation.reason,
            rule_triggers=evaluation.rule_triggers,
            llm_model=evaluation.llm_model,
            raw_llm_output=evaluation.raw_llm_output,
        )
    )

    db.add(
        ExperienceRequirement(
            opportunity_id=opp.id,
            min_years=payload.experience_min_years,
            max_years=payload.experience_max_years,
            is_fresher_explicit=payload.is_fresher_or_grad_explicit,
            is_internship=(evaluation.category == OpportunityCategory.INTERNSHIP),
            raw_phrase=payload.experience_text,
        )
    )

    for yr in payload.eligible_graduation_batches:
        db.add(GraduationBatchEligibility(opportunity_id=opp.id, graduation_year=yr))

    if canon_app_url:
        db.add(ApplicationUrl(opportunity_id=opp.id, url=canon_app_url, url_type="application", is_primary=True))
    if canon_li_url:
        db.add(ApplicationUrl(opportunity_id=opp.id, url=canon_li_url, url_type="linkedin_post", is_primary=False))

    if candidate.source_type in {
        SourceType.LINKEDIN_GMAIL.value,
        SourceType.LINKEDIN_MANUAL.value,
        SourceType.LINKEDIN_IMPORT.value,
    }:
        recruiter = _get_or_create_recruiter(
            db,
            payload.recruiter_name,
            payload.recruiter_designation,
            company.id if company else None,
        )
        db.add(
            LinkedInPost(
                opportunity_id=opp.id,
                recruiter_id=recruiter.id if recruiter else None,
                post_url=canon_li_url,
                application_url=canon_app_url,
                post_content=candidate.raw_text[:12000],
                ingestion_channel=candidate.ingestion_channel or candidate.source_type,
                email_message_id=candidate.email_message_id,
                detected_at=now,
            )
        )

    db.commit()
    db.refresh(opp)

    if notify and opp.eligibility_decision == EligibilityDecision.ACCEPT.value:
        await dispatch_instant_notifications(
            db,
            opp,
            retry_delays=retry_delays,
            redis_coordinator=redis_coordinator,
        )
        db.refresh(opp)

    return opp, True
