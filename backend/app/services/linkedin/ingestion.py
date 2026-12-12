"""LinkedIn ingestion orchestration for Gmail notifications, manual URLs, and data imports."""

import logging
import re
from typing import List, Optional, Sequence
from sqlalchemy.orm import Session

from app.integrations.gmail.reader import GmailClient, RawGmailMessage, get_gmail_client
from app.models.entities import EmailNotification, JobOpportunity
from app.models.enums import SourceType
from app.schemas import LinkedInImportItem, LinkedInManualIngestRequest
from app.services.ai.ollama_client import OllamaClient
from app.services.ingestion_pipeline import RawCandidate, ingest_candidate
from app.services.linkedin.email_classifier import classify_linkedin_email
from app.services.linkedin.extractor import extract_and_classify_urls

logger = logging.getLogger(__name__)


def split_linkedin_email_items(subject: str, plain_text: str) -> List[str]:
    """
    Split multi-job LinkedIn Job Alert or Digest emails into individual text chunks
    so an ineligible role in the same email does not contaminate an eligible internship/fresher role.
    """
    sections = [s.strip() for s in re.split(r"\n\s*[-=]{3,}\s*\n|\n{3,}", plain_text or "") if s.strip()]
    hiring_sections = [
        sec
        for sec in sections
        if "linkedin.com/" in sec.lower()
        or re.search(r"\b(?:intern|engineer|developer|hiring|apply|sde|graduate)\b", sec, re.IGNORECASE)
    ]
    if len(hiring_sections) > 1:
        return [f"{subject}\n\n{sec}" for sec in hiring_sections[:15]]
    return [f"{subject}\n\n{plain_text}"]


async def process_gmail_message(
    db: Session,
    msg: RawGmailMessage,
    *,
    ollama_client: Optional[OllamaClient] = None,
    notify: bool = True,
    retry_delays: Sequence[float] = (1.0, 2.0, 4.0),
) -> Optional[JobOpportunity]:
    """Classify and ingest a single Gmail message (including multi-item digests) if not already processed."""
    existing_email = (
        db.query(EmailNotification).filter(EmailNotification.gmail_message_id == msg.message_id).first()
    )
    if existing_email is not None:
        return None

    classification = classify_linkedin_email(msg.sender, msg.subject, msg.plain_text)
    urls = extract_and_classify_urls(msg.plain_text, extra_links=msg.links)

    email_row = EmailNotification(
        gmail_message_id=msg.message_id,
        sender=msg.sender[:512],
        subject=msg.subject[:1024],
        received_at=msg.received_at,
        is_linkedin_hiring_related=classification.is_linkedin_hiring_related,
        email_category=classification.email_category,
        extracted_linkedin_urls=urls.linkedin_post_urls,
        extracted_application_urls=urls.application_urls,
    )
    db.add(email_row)
    db.commit()

    if not classification.is_linkedin_hiring_related:
        return None

    chunks = split_linkedin_email_items(msg.subject, msg.plain_text)
    first_opp: Optional[JobOpportunity] = None
    for idx, chunk in enumerate(chunks):
        chunk_urls = extract_and_classify_urls(chunk, extra_links=msg.links if len(chunks) == 1 else None)
        post_url = chunk_urls.linkedin_post_urls[0] if chunk_urls.linkedin_post_urls else (
            urls.linkedin_post_urls[0] if len(chunks) == 1 and urls.linkedin_post_urls else None
        )
        app_url = chunk_urls.application_urls[0] if chunk_urls.application_urls else (
            urls.application_urls[0] if len(chunks) == 1 and urls.application_urls else None
        )
        candidate = RawCandidate(
            raw_text=chunk,
            source_type=SourceType.LINKEDIN_GMAIL.value,
            subject_hint=msg.subject,
            post_url=post_url,
            application_url=app_url,
            extra_links=msg.links if len(chunks) == 1 else [],
            published_at=msg.received_at,
            email_message_id=f"{msg.message_id}#{idx}" if len(chunks) > 1 else msg.message_id,
            ingestion_channel=classification.email_category,
        )
        opp, _ = await ingest_candidate(
            db,
            candidate,
            ollama_client=ollama_client,
            notify=notify,
            retry_delays=retry_delays,
        )
        if first_opp is None:
            first_opp = opp
    return first_opp


async def sync_gmail_linkedin_notifications(
    db: Session,
    *,
    gmail_client: Optional[GmailClient] = None,
    max_results: int = 25,
    notify: bool = True,
) -> dict[str, int]:
    """Fetch recent LinkedIn emails via Gmail API and process each one idempotently."""
    client = gmail_client or get_gmail_client(db)
    if client is None:
        raise RuntimeError("Gmail OAuth is not connected. Authorize Gmail first in Settings.")

    messages = client.fetch_linkedin_messages(max_results=max_results)
    processed = 0
    ingested_opps = 0
    for msg in messages:
        processed += 1
        opp = await process_gmail_message(db, msg, notify=notify)
        if opp is not None:
            ingested_opps += 1
    return {"emails_scanned": processed, "opportunities_processed": ingested_opps}


async def ingest_manual_linkedin_post(
    db: Session,
    req: LinkedInManualIngestRequest,
    *,
    ollama_client: Optional[OllamaClient] = None,
    notify: bool = True,
) -> tuple[JobOpportunity, bool]:
    """Ingest a manually submitted LinkedIn post URL and text."""
    candidate = RawCandidate(
        raw_text=req.post_content,
        source_type=SourceType.LINKEDIN_MANUAL.value,
        company_hint=req.company_name,
        post_url=req.post_url,
        application_url=req.application_url,
        recruiter_name=req.recruiter_name,
        recruiter_designation=req.recruiter_designation,
        published_at=req.published_at,
        ingestion_channel="manual_submission",
    )
    return await ingest_candidate(db, candidate, ollama_client=ollama_client, notify=notify)


async def ingest_linkedin_import_batch(
    db: Session,
    items: List[LinkedInImportItem],
    *,
    ollama_client: Optional[OllamaClient] = None,
    notify: bool = True,
) -> List[JobOpportunity]:
    """Ingest imported LinkedIn notification/message export records."""
    results: List[JobOpportunity] = []
    for item in items:
        candidate = RawCandidate(
            raw_text=item.post_content,
            source_type=SourceType.LINKEDIN_IMPORT.value,
            company_hint=item.company_name,
            post_url=item.post_url,
            application_url=item.application_url,
            recruiter_name=item.recruiter_name,
            recruiter_designation=item.recruiter_designation,
            ingestion_channel=item.source_label or "linkedin_export",
        )
        opp, _ = await ingest_candidate(db, candidate, ollama_client=ollama_client, notify=notify)
        results.append(opp)
    return results
