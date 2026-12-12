"""Unit and integration tests for Phase 4 Deduplication, Verification & Notifications."""

import httpx
import pytest
import respx

from app.core.security import encrypt_secret
from app.integrations.gmail.oauth import get_or_create_default_user
from app.models.entities import JobOpportunity, JobSource, NotificationHistory
from app.models.enums import (
    EligibilityDecision,
    NotificationStatus,
    SourceType,
    VerificationStatus,
)
from app.services.ingestion_pipeline import RawCandidate, ingest_candidate
from app.services.verifier import verify_and_update_opportunity


@pytest.mark.asyncio
async def test_cross_source_deduplication_merges_sources_without_duplicate_alert(db_session):
    # First seen on LinkedIn
    opp1, created1 = await ingest_candidate(
        db_session,
        RawCandidate(
            raw_text="Atlassian is hiring SDE Interns for 2027 batch in Bengaluru. Apply at https://jobs.lever.co/atlassian/sde-intern",
            company_hint="Atlassian",
            title_hint="SDE Intern",
            source_type=SourceType.LINKEDIN_MANUAL.value,
            post_url="https://www.linkedin.com/posts/atlassian_sde-intern-activity-1001",
            application_url="https://jobs.lever.co/atlassian/sde-intern",
        ),
        notify=False,
    )
    assert created1 is True

    # Same job later discovered via Lever ATS
    opp2, created2 = await ingest_candidate(
        db_session,
        RawCandidate(
            raw_text="Software Development Engineer Intern - 2027 graduates - Bengaluru.",
            company_hint="Atlassian",
            title_hint="Software Development Engineer Intern",
            source_type=SourceType.ATS_LEVER.value,
            external_job_id="lever-atlassian-999",
            application_url="https://jobs.lever.co/atlassian/sde-intern?utm_source=lever",
            source_is_structured_ats=True,
        ),
        notify=False,
    )
    assert created2 is False
    assert opp2.id == opp1.id
    assert db_session.query(JobOpportunity).count() == 1
    assert db_session.query(JobSource).filter(JobSource.opportunity_id == opp1.id).count() == 2


@pytest.mark.asyncio
@respx.mock
async def test_telegram_only_alerts_accept_and_retries_with_backoff(db_session):
    user = get_or_create_default_user(db_session)
    user.telegram_bot_token_enc = encrypt_secret("12345:FAKE_BOT_TOKEN")
    user.telegram_chat_id = "999888777"
    user.telegram_enabled = True
    db_session.commit()

    # Mock Telegram failing once (500) then succeeding (200)
    route = respx.post("https://api.telegram.org/bot12345:FAKE_BOT_TOKEN/sendMessage").mock(
        side_effect=[
            httpx.Response(500, json={"ok": False, "description": "Temporary error"}),
            httpx.Response(200, json={"ok": True, "result": {"message_id": 42}}),
        ]
    )

    # 1. REJECT must NEVER trigger Telegram
    opp_reject, _ = await ingest_candidate(
        db_session,
        RawCandidate(
            raw_text="We are hiring Senior Backend Engineers with 5+ years of experience at Uber.",
            company_hint="Uber",
            source_type=SourceType.LINKEDIN_MANUAL.value,
        ),
        notify=True,
        retry_delays=(0.01, 0.01),
    )
    assert opp_reject.eligibility_decision == EligibilityDecision.REJECT.value
    assert route.call_count == 0

    # 2. NEEDS_REVIEW must NEVER trigger Telegram
    opp_review, _ = await ingest_candidate(
        db_session,
        RawCandidate(
            raw_text="Our engineering team is expanding at Razorpay. Interested developers can DM me.",
            company_hint="Razorpay",
            source_type=SourceType.LINKEDIN_MANUAL.value,
        ),
        notify=True,
        retry_delays=(0.01, 0.01),
    )
    assert opp_review.eligibility_decision == EligibilityDecision.NEEDS_REVIEW.value
    assert route.call_count == 0

    # 3. ACCEPT triggers Telegram, retries on 500, succeeds on attempt 2
    opp_accept, _ = await ingest_candidate(
        db_session,
        RawCandidate(
            raw_text="We are hiring Software Development Engineer Interns at Amazon Bengaluru for 2027 batch. Apply at https://amazon.jobs/intern123",
            company_hint="Amazon",
            source_type=SourceType.LINKEDIN_GMAIL.value,
            post_url="https://www.linkedin.com/posts/amazon_sde-intern-activity-42",
        ),
        notify=True,
        retry_delays=(0.01, 0.01),
    )
    assert opp_accept.eligibility_decision == EligibilityDecision.ACCEPT.value
    assert opp_accept.notification_sent_at is not None
    assert route.call_count == 2

    hist = db_session.query(NotificationHistory).filter(NotificationHistory.opportunity_id == opp_accept.id).one()
    assert hist.status == NotificationStatus.SENT.value
    assert hist.attempts == 2
    assert "NEW ELIGIBLE INTERNSHIP!" in (hist.payload_preview or "")
    assert "https://amazon.jobs/intern123" in (hist.payload_preview or "")
    assert "https://www.linkedin.com/posts/amazon_sde-intern-activity-42" in (hist.payload_preview or "")


@pytest.mark.asyncio
@respx.mock
async def test_application_verifier_detects_active_and_closed(db_session):
    respx.get("https://careers.example.com/active").mock(
        return_value=httpx.Response(200, text="<html><body>Apply for Software Engineer Intern</body></html>")
    )
    respx.get("https://careers.example.com/closed").mock(
        return_value=httpx.Response(200, text="<html><body>Sorry, this job is no longer available.</body></html>")
    )

    opp1, _ = await ingest_candidate(
        db_session,
        RawCandidate(
            raw_text="Hiring Software Engineer Intern at Stripe. Apply at https://careers.example.com/active",
            company_hint="Stripe",
            source_type=SourceType.LINKEDIN_MANUAL.value,
            application_url="https://careers.example.com/active",
        ),
        notify=False,
    )
    verified1 = await verify_and_update_opportunity(db_session, opp1)
    assert verified1.verification_status == VerificationStatus.VERIFIED_ACTIVE.value
    assert verified1.verification_http_status == 200
    assert verified1.is_active is True

    opp2, _ = await ingest_candidate(
        db_session,
        RawCandidate(
            raw_text="Hiring Backend Developer Intern at Notion. Apply at https://careers.example.com/closed",
            company_hint="Notion",
            source_type=SourceType.LINKEDIN_MANUAL.value,
            application_url="https://careers.example.com/closed",
        ),
        notify=False,
    )
    verified2 = await verify_and_update_opportunity(db_session, opp2)
    assert verified2.verification_status == VerificationStatus.CLOSED_OR_EXPIRED.value
    assert verified2.is_active is False
    # Verification status never mutates eligibility_decision
    assert verified2.eligibility_decision == EligibilityDecision.ACCEPT.value
