"""Official Gmail API message fetcher for LinkedIn hiring notifications."""

import base64
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import logging
from typing import Any, List, Optional
from bs4 import BeautifulSoup
from googleapiclient.discovery import build
from sqlalchemy.orm import Session

from app.integrations.gmail.oauth import load_gmail_credentials

logger = logging.getLogger(__name__)


@dataclass
class RawGmailMessage:
    message_id: str
    sender: str
    subject: str
    received_at: Optional[datetime]
    plain_text: str
    html_body: str
    links: List[str] = field(default_factory=list)


def _decode_b64url(data: str) -> str:
    if not data:
        return ""
    padding = "=" * ((4 - len(data) % 4) % 4)
    return base64.urlsafe_b64decode(data + padding).decode("utf-8", errors="replace")


def _extract_parts(payload: dict[str, Any]) -> tuple[str, str]:
    """Recursively extract plain text and HTML bodies from a Gmail message payload."""
    plain_parts: List[str] = []
    html_parts: List[str] = []

    def _walk(part: dict[str, Any]) -> None:
        mime = (part.get("mimeType") or "").lower()
        body = part.get("body") or {}
        data = body.get("data")
        if data:
            decoded = _decode_b64url(data)
            if mime == "text/plain":
                plain_parts.append(decoded)
            elif mime == "text/html":
                html_parts.append(decoded)
        for sub in part.get("parts") or []:
            _walk(sub)

    _walk(payload)
    return "\n".join(plain_parts), "\n".join(html_parts)


def extract_links_from_html(html_body: str) -> List[str]:
    """Extract all hyperlink hrefs from HTML email body."""
    if not html_body:
        return []
    soup = BeautifulSoup(html_body, "lxml")
    links: List[str] = []
    for tag in soup.find_all("a", href=True):
        href = str(tag["href"]).strip()
        if href.startswith("http://") or href.startswith("https://"):
            links.append(href)
    return links


def html_to_text(html_body: str) -> str:
    """Convert HTML email content to readable plain text."""
    if not html_body:
        return ""
    soup = BeautifulSoup(html_body, "lxml")
    for bad in soup(["script", "style"]):
        bad.decompose()
    return soup.get_text(separator="\n", strip=True)


def parse_gmail_api_message(raw_msg: dict[str, Any]) -> RawGmailMessage:
    """Convert raw Gmail API JSON response into a RawGmailMessage."""
    payload = raw_msg.get("payload") or {}
    headers = {h["name"].lower(): h["value"] for h in (payload.get("headers") or []) if "name" in h and "value" in h}
    sender = headers.get("from", "")
    subject = headers.get("subject", "")
    received_at: Optional[datetime] = None
    if headers.get("date"):
        try:
            dt = parsedate_to_datetime(headers["date"])
            received_at = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            received_at = None

    plain_text, html_body = _extract_parts(payload)
    if not plain_text and html_body:
        plain_text = html_to_text(html_body)
    links = extract_links_from_html(html_body)
    return RawGmailMessage(
        message_id=raw_msg["id"],
        sender=sender,
        subject=subject,
        received_at=received_at,
        plain_text=plain_text,
        html_body=html_body,
        links=links,
    )


class GmailClient:
    """Official Gmail API client wrapper."""

    def __init__(self, credentials: Any) -> None:
        self.service = build("gmail", "v1", credentials=credentials, cache_discovery=False)

    def get_profile_email(self) -> Optional[str]:
        profile = self.service.users().getProfile(userId="me").execute()
        return profile.get("emailAddress")

    def fetch_linkedin_messages(self, max_results: int = 25, query: Optional[str] = None) -> List[RawGmailMessage]:
        """Fetch recent LinkedIn notification, job alert, and Google Alert emails from Gmail."""
        search_q = (
            query
            or "(from:linkedin.com OR from:googlealerts-noreply@google.com OR subject:(LinkedIn OR hiring OR intern OR graduate)) newer_than:7d"
        )
        listing = self.service.users().messages().list(userId="me", q=search_q, maxResults=max_results).execute()
        messages = listing.get("messages") or []
        results: List[RawGmailMessage] = []
        for item in messages:
            msg_id = item["id"]
            full_msg = self.service.users().messages().get(userId="me", id=msg_id, format="full").execute()
            results.append(parse_gmail_api_message(full_msg))
        return results

    def send_email(self, to_email: str, subject: str, body_text: str) -> str:
        """Send an email notification using the authorized Gmail account."""
        from email.mime.text import MIMEText

        message = MIMEText(body_text)
        message["to"] = to_email
        message["subject"] = subject
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")
        sent = self.service.users().messages().send(userId="me", body={"raw": raw}).execute()
        return sent.get("id", "")


def get_gmail_client(db: Session) -> Optional[GmailClient]:
    """Return an authenticated GmailClient if OAuth credentials are stored."""
    creds = load_gmail_credentials(db)
    if creds is None:
        return None
    return GmailClient(creds)
