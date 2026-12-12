"""LinkedIn ingestion orchestration for Gmail notifications, manual URLs, and data imports."""

import logging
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


async def process_gmail_message(
    db: Session,
    msg: RawGmailMessage,
    *,
    ollama_client: Optional[OllamaClient] = None,
    notify: bool = True,
    retry_delays: Sequence[float] = (1.0, 2.0, 4.0),
) -> Optional[JobOpportunity]:
    """Classify and ingest a single Gmail message if not already processed."""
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

    candidate = RawCandidate(
        raw_text=f"{msg.subject}\n\n{msg.plain_text}",
        source_type=SourceType.LINKEDIN_GMAIL.value,
        subject_hint=msg.subject,
        post_url=urls.linkedin_post_urls[0] if urls.linkedin_post_urls else None,
        application_url=urls.application_urls[0] if urls.application_urls else None,
        extra_links=msg.links,
        published_at=msg.received_at,
        email_message_id=msg.message_id,
        ingestion_channel=classification.email_category,
    )
    opp, _ = await ingest_candidate(
        db,
        candidate,
        ollama_client=ollama_client,
        notify=notify,
        retry_delays=retry_delays,
    )
    return opp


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
