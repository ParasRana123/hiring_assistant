"""Unit and integration tests for Phase 2 LinkedIn Intelligence & Gmail OAuth."""

import base64
from datetime import datetime, timedelta, timezone
import pytest
from google.oauth2.credentials import Credentials

from app.integrations.gmail.oauth import disconnect_gmail, load_gmail_credentials, save_gmail_credentials
from app.integrations.gmail.reader import RawGmailMessage, parse_gmail_api_message
from app.models.entities import JobOpportunity, LinkedInPost, OAuthToken
from app.models.enums import EligibilityDecision, OpportunityCategory
from app.services.linkedin.email_classifier import classify_linkedin_email
from app.services.linkedin.extractor import extract_and_classify_urls
from app.services.linkedin.ingestion import process_gmail_message


def test_linkedin_email_classification():
    res_alert = classify_linkedin_email(
        sender="jobalerts-noreply@linkedin.com",
        subject="New Software Engineer Intern jobs in Bengaluru",
        body_text="We are hiring SDE Interns for Summer 2027. Apply now.",
    )
    assert res_alert.is_linkedin_hiring_related is True
    assert res_alert.email_category == "linkedin_job_alert"

    res_inmail = classify_linkedin_email(
        sender="messages-noreply@linkedin.com",
        subject="Priya Nair sent you a message on LinkedIn",
        body_text="Hi, we are hiring fresh graduates for our Graduate Software Engineer program.",
    )
    assert res_inmail.is_linkedin_hiring_related is True
    assert res_inmail.email_category == "linkedin_recruiter_inmail"

    res_noise = classify_linkedin_email(
        sender="notifications-noreply@linkedin.com",
        subject="Say happy birthday to Rahul!",
        body_text="Congratulate Rahul on his birthday.",
    )
    assert res_noise.is_linkedin_hiring_related is False
    assert res_noise.email_category == "non_hiring"


def test_url_separation_and_redirect_unwrapping():
    text = (
        "Check out this post: https://www.linkedin.com/posts/priya-nair_hiring-sde-intern-activity-12345?utm_source=share "
        "and apply at https://www.linkedin.com/redir/redirect?url=https%3A%2F%2Fboards.greenhouse.io%2Facme%2Fjobs%2F999%3Futm_medium%3Dsocial "
        "Unsubscribe: https://www.linkedin.com/comm/psettings/email"
    )
    urls = extract_and_classify_urls(text)
    assert urls.linkedin_post_urls == ["https://www.linkedin.com/posts/priya-nair_hiring-sde-intern-activity-12345"]
    assert urls.application_urls == ["https://boards.greenhouse.io/acme/jobs/999"]


def test_parse_gmail_api_message_extracts_html_and_links():
    html = (
        "<html><body><p>We are hiring SDE Interns at Razorpay!</p>"
        '<a href="https://www.linkedin.com/posts/hr-razorpay_sde-intern-activity-777">View Post</a>'
        '<a href="https://jobs.lever.co/razorpay/sde-intern-2027">Apply Here</a>'
        "</body></html>"
    )
    b64 = base64.urlsafe_b64encode(html.encode("utf-8")).decode("utf-8")
    raw = {
        "id": "msg-abc-1",
        "payload": {
            "headers": [
                {"name": "From", "value": "LinkedIn <notifications-noreply@linkedin.com>"},
                {"name": "Subject", "value": "Rahul shared a post: Hiring SDE Interns"},
                {"name": "Date", "value": "Sat, 12 Dec 2026 10:00:00 +0000"},
            ],
            "mimeType": "text/html",
            "body": {"data": b64},
        },
    }
    parsed = parse_gmail_api_message(raw)
    assert parsed.message_id == "msg-abc-1"
    assert "Razorpay" in parsed.plain_text
    assert len(parsed.links) == 2


@pytest.mark.asyncio
async def test_process_gmail_message_internship_and_idempotency(db_session):
    msg = RawGmailMessage(
        message_id="gmail-msg-001",
        sender="notifications-noreply@linkedin.com",
        subject="Ananya Sharma posted: Hiring SDE Interns at Flipkart",
        received_at=datetime.now(timezone.utc),
        plain_text=(
            "Posted by Ananya Sharma, University Recruiter at Flipkart.\n"
            "We are hiring SDE Interns for our Bengaluru engineering team. 2027 graduates can apply.\n"
            "Post: https://www.linkedin.com/posts/ananya_flipkart-sde-intern-activity-888\n"
            "Apply: https://jobs.lever.co/flipkart/sde-intern-2027"
        ),
        html_body="",
        links=[
            "https://www.linkedin.com/posts/ananya_flipkart-sde-intern-activity-888",
            "https://jobs.lever.co/flipkart/sde-intern-2027",
        ],
    )
    opp = await process_gmail_message(db_session, msg, notify=False)
    assert opp is not None
    assert opp.eligibility_decision == EligibilityDecision.ACCEPT.value
    assert opp.category == OpportunityCategory.INTERNSHIP.value
    assert opp.original_linkedin_post_url == "https://www.linkedin.com/posts/ananya_flipkart-sde-intern-activity-888"
    assert opp.application_url == "https://jobs.lever.co/flipkart/sde-intern-2027"
    assert "2027" in opp.graduation_batches

    # Re-processing the same Gmail message ID must be a no-op
    opp_repeat = await process_gmail_message(db_session, msg, notify=False)
    assert opp_repeat is None
    assert db_session.query(JobOpportunity).count() == 1
    assert db_session.query(LinkedInPost).count() == 1


def test_gmail_oauth_token_encrypted_at_rest(db_session):
    creds = Credentials(
        token="secret-access-token-123",
        refresh_token="secret-refresh-token-456",
        token_uri="https://oauth2.googleapis.com/token",
        client_id="client-id",
        client_secret="client-secret",
        scopes=["https://www.googleapis.com/auth/gmail.readonly"],
    )
    creds.expiry = (datetime.now(timezone.utc) + timedelta(hours=1)).replace(tzinfo=None)
    row = save_gmail_credentials(db_session, creds, account_email="paras@example.com")

    # Stored ciphertext must never contain raw access or refresh tokens
    assert "secret-access-token-123" not in row.encrypted_token_payload
    assert "secret-refresh-token-456" not in row.encrypted_token_payload

    loaded = load_gmail_credentials(db_session, auto_refresh=False)
    assert loaded is not None
    assert loaded.token == "secret-access-token-123"
    assert loaded.refresh_token == "secret-refresh-token-456"

    assert disconnect_gmail(db_session) is True
    assert db_session.query(OAuthToken).count() == 0


def test_manual_and_import_linkedin_endpoints(client):
    resp = client.post(
        "/api/v1/linkedin/ingest/url",
        json={
            "post_url": "https://www.linkedin.com/posts/founder_hiring-fresher-sde-activity-555",
            "application_url": "https://boards.greenhouse.io/zepto/jobs/101",
            "company_name": "Zepto",
            "recruiter_name": "Rohan Verma",
            "recruiter_designation": "Engineering Manager",
            "post_content": "We are hiring fresh graduates (0-1 years) for Associate Software Engineer in Bengaluru. Python and FastAPI.",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["company_name"] == "Zepto"
    assert body["eligibility_decision"] == "ACCEPT"
    assert body["category"] == "FRESHER_FULLTIME"

    feed = client.get("/api/v1/linkedin/posts")
    assert feed.status_code == 200
    posts = feed.json()
    assert len(posts) == 1
    assert posts[0]["recruiter_name"] == "Rohan Verma"
    assert posts[0]["post_url"] == "https://www.linkedin.com/posts/founder_hiring-fresher-sde-activity-555"


@pytest.mark.asyncio
async def test_multi_item_linkedin_digest_and_google_alert_splitting(db_session):
    digest_msg = RawGmailMessage(
        message_id="gmail-digest-001",
        sender="jobalerts-noreply@linkedin.com",
        subject="Your LinkedIn Job Alert",
        received_at=datetime.now(timezone.utc),
        plain_text=(
            "Senior Backend Engineer at Uber - Requires 5+ years of experience. "
            "https://www.linkedin.com/jobs/view/999001\n"
            "---\n"
            "Software Engineer Intern at Razorpay - Bengaluru. 2027 graduates can apply! "
            "https://www.linkedin.com/jobs/view/999002"
        ),
        html_body="",
    )
    await process_gmail_message(db_session, digest_msg, notify=False)
    opps = db_session.query(JobOpportunity).order_by(JobOpportunity.id.asc()).all()
    assert len(opps) == 2
    decisions = {o.eligibility_decision for o in opps}
    assert EligibilityDecision.REJECT.value in decisions
    assert EligibilityDecision.ACCEPT.value in decisions

    ga_res = classify_linkedin_email(
        sender="googlealerts-noreply@google.com",
        subject="Google Alert - site:linkedin.com/posts hiring sde intern",
        body_text="We are hiring SDE Interns! https://www.linkedin.com/posts/founder_sde-intern-activity-404",
    )
    assert ga_res.is_linkedin_hiring_related is True


@pytest.mark.asyncio
async def test_telegram_inbound_linkedin_forward_worker(db_session, monkeypatch):
    import httpx
    import respx
    from app.core.security import encrypt_secret
    from app.integrations.gmail.oauth import get_or_create_default_user
    from app.workers.tasks import run_telegram_inbound_cycle

    user = get_or_create_default_user(db_session)
    user.telegram_bot_token_enc = encrypt_secret("888:INBOUND_TOKEN")
    user.telegram_chat_id = "424242"
    user.telegram_enabled = True
    db_session.commit()

    with respx.mock:
        respx.get("https://api.telegram.org/bot888:INBOUND_TOKEN/getUpdates").mock(
            return_value=httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": [
                        {
                            "update_id": 1001,
                            "message": {
                                "chat": {"id": 424242},
                                "text": "Hiring Software Engineer Intern at Swiggy Bengaluru https://www.linkedin.com/posts/swiggy_intern-activity-123",
                            },
                        }
                    ],
                },
            )
        )
        send_route = respx.post("https://api.telegram.org/bot888:INBOUND_TOKEN/sendMessage").mock(
            return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 9}})
        )
        processed = await run_telegram_inbound_cycle(db_session)
        assert processed == 1
        assert send_route.call_count == 1
        assert db_session.query(JobOpportunity).filter(JobOpportunity.eligibility_decision == "ACCEPT").count() == 1
