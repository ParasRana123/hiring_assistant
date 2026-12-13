"""Notification message templates for eligible internships and fresher roles."""

from datetime import datetime, timezone
from typing import Optional

from app.models.entities import JobOpportunity
from app.models.enums import OpportunityCategory, SourceType

SOURCE_LABELS = {
    SourceType.LINKEDIN_GMAIL.value: "LinkedIn Recruiter Announcement",
    SourceType.LINKEDIN_MANUAL.value: "LinkedIn Post",
    SourceType.LINKEDIN_IMPORT.value: "LinkedIn Notification Import",
    SourceType.ATS_GREENHOUSE.value: "Greenhouse ATS",
    SourceType.ATS_LEVER.value: "Lever ATS",
    SourceType.ATS_ASHBY.value: "Ashby ATS",
    SourceType.ATS_WORKDAY.value: "Workday Careers",
    SourceType.ATS_KEKA.value: "Keka Hire",
    SourceType.CAREER_PAGE.value: "Company Careers Page",
    SourceType.RSS_FEED.value: "Startup / RSS Job Feed",
    SourceType.OTHER.value: "Hiring Source",
}


def format_detection_time(detected_at: Optional[datetime]) -> str:
    if not detected_at:
        return "Just now"
    dt = detected_at if detected_at.tzinfo else detected_at.replace(tzinfo=timezone.utc)
    diff = (datetime.now(timezone.utc) - dt).total_seconds()
    if diff < 120:
        return "Just now"
    return dt.strftime("%Y-%m-%d %H:%M UTC")


def format_opportunity_alert(opp: JobOpportunity) -> tuple[str, str]:
    """Return (subject, body_text) formatted clearly for Internship vs Fresher Full-Time."""
    is_internship = opp.category == OpportunityCategory.INTERNSHIP.value
    header = "NEW ELIGIBLE INTERNSHIP!" if is_internship else "NEW FRESHER OPPORTUNITY!"
    batches = ", ".join(opp.graduation_batches) if opp.graduation_batches else "Unspecified"
    source_label = SOURCE_LABELS.get(opp.primary_source, opp.primary_source)
    det_time = format_detection_time(opp.first_detected_at)

    lines = [
        header,
        "",
        f"Company: {opp.company_name}",
        f"Position: {opp.title}",
        f"Category: {'Internship' if is_internship else 'Full-time'}",
    ]
    if is_internship:
        lines.append(f"Eligible Batch: {batches}")
        lines.append(f"Experience: {opp.experience_text or 'Internship'}")
    else:
        lines.append(f"Experience Required: {opp.experience_text or '0-1 years'}")
        lines.append(f"Eligible Batch: {batches}")

    lines.extend([
        f"Location: {opp.location or 'Unspecified'}",
        f"Source: {source_label}",
        f"Detection Time: {det_time}",
        f"Priority: {opp.relevance_score}/100",
    ])
    if opp.application_url:
        lines.append(f"Application URL: {opp.application_url}")
    if opp.original_linkedin_post_url:
        lines.append(f"Original LinkedIn Post: {opp.original_linkedin_post_url}")

    subject = f"{header} {opp.company_name} — {opp.title}"
    return subject, "\n".join(lines)
