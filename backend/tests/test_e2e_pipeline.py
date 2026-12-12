"""Phase 7 End-to-End Acceptance & Worker Resilience Tests."""

from datetime import datetime, timezone
import httpx
import pytest
import respx

from app.core.security import encrypt_secret
from app.integrations.gmail.oauth import get_or_create_default_user
from app.integrations.gmail.reader import RawGmailMessage
from app.models.entities import (
    Company,
    CompanyWatchlist,
    JobOpportunity,
    NotificationHistory,
    SourceMonitoringStatus,
)
from app.models.enums import EligibilityDecision, OpportunityCategory
from app.services.linkedin.ingestion import process_gmail_message
from app.workers.tasks import run_ats_monitoring_cycle


@pytest.mark.asyncio
@respx.mock
async def test_full_end_to_end_acceptance_pipeline(db_session):
    """Verify all non-negotiable acceptance criteria in one integrated workflow."""
    user = get_or_create_default_user(db_session)
    user.telegram_bot_token_enc = encrypt_secret("777:E2E_TOKEN")
    user.telegram_chat_id = "555111"
    user.telegram_enabled = True
    db_session.commit()

    tg_route = respx.post("https://api.telegram.org/bot777:E2E_TOKEN/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})
    )

    # 1. LinkedIn internship email (experience unspecified) -> ACCEPT + 1 Telegram alert
    opp_intern = await process_gmail_message(
        db_session,
        RawGmailMessage(
            message_id="e2e-email-1",
            sender="notifications-noreply@linkedin.com",
            subject="Hiring Software Engineer Intern at Figma",
            received_at=datetime.now(timezone.utc),
            plain_text=(
                "Posted by Maya Lin, Recruiter at Figma.\n"
                "We are hiring Software Engineer Interns in Bengaluru!\n"
                "Post: https://www.linkedin.com/posts/maya_figma-intern-activity-111\n"
                "Apply: https://boards.greenhouse.io/figma/jobs/501"
            ),
            html_body="",
        ),
        notify=True,
        retry_delays=(0.01,),
    )
    assert opp_intern is not None
    assert opp_intern.eligibility_decision == EligibilityDecision.ACCEPT.value
    assert opp_intern.category == OpportunityCategory.INTERNSHIP.value
    assert tg_route.call_count == 1

    # 2. LinkedIn 2+ YOE email -> REJECT + 0 additional alerts
    opp_reject = await process_gmail_message(
        db_session,
        RawGmailMessage(
            message_id="e2e-email-2",
            sender="jobalerts-noreply@linkedin.com",
            subject="Software Engineer (2+ years) at Uber",
            received_at=datetime.now(timezone.utc),
            plain_text="We are hiring Software Engineers with 2+ years of experience in backend systems.",
            html_body="",
        ),
        notify=True,
        retry_delays=(0.01,),
    )
    assert opp_reject is not None
    assert opp_reject.eligibility_decision == EligibilityDecision.REJECT.value
    assert tg_route.call_count == 1

    # 3. Ambiguous full-time LinkedIn post -> NEEDS_REVIEW + 0 additional alerts
    opp_ambig = await process_gmail_message(
        db_session,
        RawGmailMessage(
            message_id="e2e-email-3",
            sender="notifications-noreply@linkedin.com",
            subject="Graduate Software Engineer at Adobe",
            received_at=datetime.now(timezone.utc),
            plain_text="We are hiring a Graduate Software Engineer in Noida. Apply using the link: https://adobe.wd5.myworkdayjobs.com/en-US/external_experienced/job/123",
            html_body="",
        ),
        notify=True,
        retry_delays=(0.01,),
    )
    assert opp_ambig is not None
    assert opp_ambig.eligibility_decision == EligibilityDecision.NEEDS_REVIEW.value
    assert tg_route.call_count == 1

    # 4. Same Figma internship also appears on Greenhouse ATS -> deduplicated, NO duplicate alert!
    co = Company(name="Figma", slug="figma", ats_provider="greenhouse", ats_board_token="figma")
    db_session.add(co)
    db_session.flush()
    db_session.add(CompanyWatchlist(company_id=co.id, priority=1, is_active=True))
    db_session.commit()

    respx.get("https://boards-api.greenhouse.io/v1/boards/figma/jobs?content=true").mock(
        return_value=httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": 501,
                        "title": "Software Engineer Intern",
                        "location": {"name": "Bengaluru"},
                        "absolute_url": "https://boards.greenhouse.io/figma/jobs/501",
                        "content": "<p>Software Engineer Intern at Figma.</p>",
                        "updated_at": "2026-12-12T11:00:00Z",
                    },
                    {
                        "id": 502,
                        "title": "Associate Software Engineer",
                        "location": {"name": "Remote"},
                        "absolute_url": "https://boards.greenhouse.io/figma/jobs/502",
                        "content": "<p>Fresher Associate Software Engineer (0-1 years experience). 2027 batch eligible.</p>",
                        "updated_at": "2026-12-12T11:05:00Z",
                    },
                ]
            },
        )
    )
    ats_res = await run_ats_monitoring_cycle(db_session, notify=True)
    assert ats_res["scanned"] == 2
    assert ats_res["errors"] == 0
    # Only job 502 (new fresher role) should trigger a 2nd Telegram alert; job 501 is deduplicated!
    assert tg_route.call_count == 2
    assert db_session.query(NotificationHistory).count() == 2
    assert db_session.query(JobOpportunity).filter(JobOpportunity.eligibility_decision == "ACCEPT").count() == 2


@pytest.mark.asyncio
@respx.mock
async def test_source_failure_and_recovery_resilience(db_session):
    co = Company(name="Databricks", slug="databricks", ats_provider="greenhouse", ats_board_token="databricks")
    db_session.add(co)
    db_session.flush()
    db_session.add(CompanyWatchlist(company_id=co.id, priority=1, is_active=True))
    db_session.commit()

    # Cycle 1: ATS returns 503 Service Unavailable
    respx.get("https://boards-api.greenhouse.io/v1/boards/databricks/jobs?content=true").mock(
        return_value=httpx.Response(503, text="Service Unavailable")
    )
    r1 = await run_ats_monitoring_cycle(db_session, notify=False)
    assert r1["errors"] == 1
    status = db_session.query(SourceMonitoringStatus).filter(
        SourceMonitoringStatus.source_name == "greenhouse:databricks"
    ).one()
    assert status.consecutive_failures == 1
    assert status.total_failures == 1
    assert status.last_error is not None

    # Cycle 2: ATS recovers -> consecutive_failures resets to 0
    respx.get("https://boards-api.greenhouse.io/v1/boards/databricks/jobs?content=true").mock(
        return_value=httpx.Response(200, json={"jobs": []})
    )
    r2 = await run_ats_monitoring_cycle(db_session, notify=False)
    assert r2["errors"] == 0
    db_session.refresh(status)
    assert status.consecutive_failures == 0
    assert status.total_failures == 1
    assert status.last_error is None
