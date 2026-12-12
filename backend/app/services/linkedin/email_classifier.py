"""Classify incoming Gmail messages for LinkedIn hiring intelligence."""

from dataclasses import dataclass
import re

LINKEDIN_SENDER_DOMAINS = (
    "linkedin.com",
    "e.linkedin.com",
    "bounce.linkedin.com",
)

HIRING_SIGNAL_PATTERNS = [
    r"\bwe(?:'| a)?re hiring\b",
    r"\bhiring\b",
    r"\bintern(?:ship|s)?\b",
    r"\bsde\b",
    r"\bsoftware (?:engineer|developer)\b",
    r"\bassociate software\b",
    r"\bgraduate (?:engineer|software|developer)\b",
    r"\bnew grad\b",
    r"\bfresher(?:s)?\b",
    r"\boff[- ]campus\b",
    r"\bentry[- ]level\b",
    r"\bjob alert\b",
    r"\bopenings?\b",
    r"\bapply\b",
    r"\bdm me your resume\b",
    r"\bengineering team is expanding\b",
]

NON_HIRING_NOISE_PATTERNS = [
    r"\bhappy birthday\b",
    r"\bwork anniversary\b",
    r"\bendorsed you\b",
    r"\bviewed your profile\b",
    r"\bcongratulate .+ on\b",
    r"\bpayment receipt\b",
    r"\bsecurity alert\b",
]


@dataclass
class EmailClassificationResult:
    is_linkedin_hiring_related: bool
    email_category: str  # linkedin_job_alert | linkedin_recruiter_inmail | linkedin_post_notification | linkedin_hiring_digest | non_hiring
    confidence_notes: str


def classify_linkedin_email(sender: str, subject: str, body_text: str) -> EmailClassificationResult:
    """Determine if an email is a LinkedIn hiring notification and classify its type."""
    sender_low = (sender or "").lower()
    subject_low = (subject or "").lower()
    body_low = (body_text or "").lower()
    combined = f"{subject_low}\n{body_low}"

    from_linkedin = any(domain in sender_low for domain in LINKEDIN_SENDER_DOMAINS) or "linkedin" in subject_low
    is_google_alert_linkedin = "googlealerts-noreply@google.com" in sender_low and "linkedin.com/" in body_low
    has_linkedin_url = "linkedin.com/" in body_low

    if not (from_linkedin or is_google_alert_linkedin or has_linkedin_url):
        return EmailClassificationResult(
            is_linkedin_hiring_related=False,
            email_category="non_hiring",
            confidence_notes="Sender and body do not reference LinkedIn.",
        )

    for noise in NON_HIRING_NOISE_PATTERNS:
        if re.search(noise, subject_low):
            return EmailClassificationResult(
                is_linkedin_hiring_related=False,
                email_category="non_hiring",
                confidence_notes=f"Matched non-hiring noise pattern in subject: {noise}",
            )

    hiring_hits = [pat for pat in HIRING_SIGNAL_PATTERNS if re.search(pat, combined)]
    if not hiring_hits:
        return EmailClassificationResult(
            is_linkedin_hiring_related=False,
            email_category="non_hiring",
            confidence_notes="No hiring signals detected.",
        )

    if "jobalerts" in sender_low or "jobs-noreply" in sender_low or "job alert" in subject_low:
        category = "linkedin_job_alert"
    elif "inmail" in sender_low or "messages-noreply" in sender_low or "sent you a message" in subject_low:
        category = "linkedin_recruiter_inmail"
    elif "posted" in subject_low or "shared a post" in combined or "linkedin.com/posts/" in body_low or "feed/update" in body_low:
        category = "linkedin_post_notification"
    else:
        category = "linkedin_hiring_digest"

    return EmailClassificationResult(
        is_linkedin_hiring_related=True,
        email_category=category,
        confidence_notes=f"Matched {len(hiring_hits)} hiring signal(s).",
    )
