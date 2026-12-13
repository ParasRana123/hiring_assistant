"""Strict Eligibility Engine enforcing Internship & 0-1 YOE Fresher rules."""

import re
from typing import Any, List, Optional

from app.core.config import get_settings
from app.models.enums import EligibilityDecision, OpportunityCategory, SourceType
from app.schemas import EligibilityEvaluationResult, ExtractedOpportunityPayload
from app.services.ai.extractor import SENIOR_TITLE_KEYWORDS, has_tech_keyword


INDIA_LOCATION_PATTERNS = [
    re.compile(r"\b" + re.escape(city) + r"\b", re.IGNORECASE)
    for city in (
        "India", "Bengaluru", "Bangalore", "Hyderabad", "Noida",
        "Gurugram", "Gurgaon", "Pune", "Mumbai", "Chennai",
        "Delhi", "New Delhi", "Delhi NCR", "NCR", "Kolkata",
        "Ahmedabad", "Chandigarh", "Mohali", "Jaipur", "Indore",
        "Kochi", "Coimbatore", "Thiruvananthapuram", "Trivandrum",
    )
]


def is_india_location(location: Optional[str], raw_text: str = "") -> bool:
    """Return True if the opportunity location or text targets India / major Indian tech hubs."""
    loc_text = (location or "").strip()
    if any(pat.search(loc_text) for pat in INDIA_LOCATION_PATTERNS):
        return True
    # Also check header/first lines of raw_text if structured location field was omitted
    snippet = (raw_text or "")[:600]
    return any(pat.search(snippet) for pat in INDIA_LOCATION_PATTERNS)


def _has_senior_title(title: Optional[str]) -> bool:
    if not title:
        return False
    low = title.lower()
    return any(kw in low for kw in SENIOR_TITLE_KEYWORDS)


def _has_tech_role(title: Optional[str], summary: Optional[str]) -> bool:
    return has_tech_keyword(f"{title or ''} {summary or ''}")


def compute_relevance_score(
    payload: ExtractedOpportunityPayload,
    decision: EligibilityDecision,
    source_type: str,
    raw_text: str = "",
) -> int:
    """
    Compute 0-100 relevance score.
    India locations (Bengaluru, Hyderabad, Noida, Gurugram, etc.) get:
    - 100 for eligible Internships
    - 95 for eligible Fresher Full-Time roles (0-1 YOE)
    NOTE: A high relevance score can NEVER override a REJECT decision.
    """
    if decision == EligibilityDecision.REJECT:
        return 0

    if decision == EligibilityDecision.ACCEPT and is_india_location(payload.location, raw_text):
        if payload.job_category == OpportunityCategory.INTERNSHIP:
            return 100
        if payload.job_category == OpportunityCategory.FRESHER_FULLTIME:
            return 95

    settings = get_settings()
    score = 40

    # Role & employment type clarity
    if payload.job_category == OpportunityCategory.INTERNSHIP:
        score += 20
    elif payload.job_category == OpportunityCategory.FRESHER_FULLTIME:
        score += 15

    if payload.job_title:
        score += 5

    # Experience clarity
    if payload.experience_max_years is not None and payload.experience_max_years <= 1.0:
        score += 10
    elif payload.is_fresher_or_grad_explicit:
        score += 10

    # Target graduation batch match (2026 / 2027)
    target_batches = set(settings.target_batches_list)
    if any(b in target_batches for b in payload.eligible_graduation_batches):
        score += 10

    # Preferred location match
    pref_locs = [loc.lower() for loc in settings.preferred_locations_list]
    if payload.location and any(loc in payload.location.lower() for loc in pref_locs):
        score += 5

    # Source reliability
    if source_type in {
        SourceType.LINKEDIN_GMAIL.value,
        SourceType.LINKEDIN_MANUAL.value,
        SourceType.ATS_GREENHOUSE.value,
        SourceType.ATS_LEVER.value,
        SourceType.ATS_ASHBY.value,
        SourceType.ATS_WORKDAY.value,
        SourceType.ATS_KEKA.value,
    }:
        score += 5

    # Working application URL present
    if payload.application_url:
        score += 5

    if decision == EligibilityDecision.NEEDS_REVIEW:
        score = min(score, 65)

    return max(0, min(100, score))


def evaluate_eligibility(
    payload: ExtractedOpportunityPayload,
    raw_text: str = "",
    source_type: str = SourceType.OTHER.value,
    llm_model: Optional[str] = None,
    raw_llm_output: Optional[dict[str, Any]] = None,
) -> EligibilityEvaluationResult:
    """
    Apply strict non-negotiable eligibility rules:
    - ACCEPT: Software/Tech Internship (even if exp unspecified) OR Software/Tech Full-time with 0-1 YOE / explicit fresher.
    - REJECT: Non-hiring announcement, non-technical role, Senior/Lead/Manager title, or > 1 year experience required.
    - NEEDS_REVIEW: Potentially relevant tech role missing clear experience or role details.
    """
    triggers: List[str] = []

    # 1. Non-hiring announcement (e.g. "Excited to join Google...")
    if not payload.is_hiring_announcement:
        triggers.append("non_hiring_announcement")
        return EligibilityEvaluationResult(
            decision=EligibilityDecision.REJECT,
            category=OpportunityCategory.EXCLUDED,
            relevance_score=0,
            reason="Post is not an active hiring announcement (e.g., personal update or general announcement).",
            rule_triggers=triggers,
            llm_model=llm_model,
            raw_llm_output=raw_llm_output,
        )

    # 2. Non-technical role exclusion
    if payload.is_non_technical or payload.job_category == OpportunityCategory.EXCLUDED:
        triggers.append("non_technical_role")
        return EligibilityEvaluationResult(
            decision=EligibilityDecision.REJECT,
            category=OpportunityCategory.EXCLUDED,
            relevance_score=0,
            reason="Role is non-technical or unrelated to software/technology engineering.",
            rule_triggers=triggers,
            llm_model=llm_model,
            raw_llm_output=raw_llm_output,
        )

    # 3. Senior / Mid-level / Management title exclusion
    if _has_senior_title(payload.job_title):
        triggers.append("senior_or_management_title")
        return EligibilityEvaluationResult(
            decision=EligibilityDecision.REJECT,
            category=OpportunityCategory.EXCLUDED,
            relevance_score=0,
            reason=f"Title '{payload.job_title}' indicates mid-level, senior, lead, or management role.",
            rule_triggers=triggers,
            llm_model=llm_model,
            raw_llm_output=raw_llm_output,
        )

    # 4. Experience > 1 year hard rejection (applies to full-time; check explicitly)
    exp_min = payload.experience_min_years
    exp_max = payload.experience_max_years
    if payload.job_category != OpportunityCategory.INTERNSHIP:
        if (exp_min is not None and exp_min > 1.0) or (exp_max is not None and exp_max > 1.0):
            triggers.append("experience_exceeds_1_year")
            return EligibilityEvaluationResult(
                decision=EligibilityDecision.REJECT,
                category=OpportunityCategory.EXCLUDED,
                relevance_score=0,
                reason=(
                    f"Requires more than 1 year of professional experience "
                    f"({payload.experience_text or f'{exp_min}-{exp_max} years'})."
                ),
                rule_triggers=triggers,
                llm_model=llm_model,
                raw_llm_output=raw_llm_output,
            )

    # 5. Category A: Software/Tech Internship
    if payload.job_category == OpportunityCategory.INTERNSHIP:
        if not _has_tech_role(payload.job_title, raw_text):
            triggers.append("internship_missing_tech_confirmation")
            score = compute_relevance_score(payload, EligibilityDecision.NEEDS_REVIEW, source_type, raw_text)
            return EligibilityEvaluationResult(
                decision=EligibilityDecision.NEEDS_REVIEW,
                category=OpportunityCategory.INTERNSHIP,
                relevance_score=score,
                reason="Internship detected, but software/technology domain is ambiguous.",
                rule_triggers=triggers,
                llm_model=llm_model,
                raw_llm_output=raw_llm_output,
            )
        triggers.append("eligible_tech_internship")
        score = compute_relevance_score(payload, EligibilityDecision.ACCEPT, source_type, raw_text)
        return EligibilityEvaluationResult(
            decision=EligibilityDecision.ACCEPT,
            category=OpportunityCategory.INTERNSHIP,
            relevance_score=score,
            reason="Eligible software/technology internship (internships accepted regardless of prior experience wording).",
            rule_triggers=triggers,
            llm_model=llm_model,
            raw_llm_output=raw_llm_output,
        )

    # 6. Category B: Fresher / Graduate Full-time (0-1 YOE)
    if payload.job_category == OpportunityCategory.FRESHER_FULLTIME:
        # Check whether 0-1 YOE or explicit fresher/graduate eligibility is established
        exp_within_limit = (exp_max is not None and exp_max <= 1.0) or (
            exp_min is not None and exp_min <= 1.0 and exp_max is None
        )
        # Caution: "Graduate Software Engineer, experience unspecified" without explicit fresher/grad program wording
        # requires NEEDS REVIEW unless graduate eligibility (0-1 YOE / freshers / new grad program) is established.
        has_strong_grad_eligibility = bool(
            re.search(
                r"\b(?:fresh\s+graduates?|fresher(?:s)?|new\s+grad(?:uate)?s?|recent\s+grad(?:uate)?s?|entry[- ]?level|campus\s+hiring|off[- ]?campus|0\s*(?:-|–|to)\s*1\s*(?:years?|yrs?)|0\s*(?:years?|yrs?)|up\s+to\s+1\s*(?:year|yr)|graduate\s+(?:software\s+)?engineer\s+program|graduate\s+engineer\s+trainee)\b",
                raw_text or "",
                re.IGNORECASE,
            )
        )

        if exp_within_limit or has_strong_grad_eligibility:
            triggers.append("eligible_fresher_0_1_yoe")
            score = compute_relevance_score(payload, EligibilityDecision.ACCEPT, source_type, raw_text)
            return EligibilityEvaluationResult(
                decision=EligibilityDecision.ACCEPT,
                category=OpportunityCategory.FRESHER_FULLTIME,
                relevance_score=score,
                reason="Eligible software/technology fresher or 0-1 YOE full-time opportunity.",
                rule_triggers=triggers,
                llm_model=llm_model,
                raw_llm_output=raw_llm_output,
            )

        # Experience unspecified and fresher eligibility not firmly established -> NEEDS REVIEW
        triggers.append("missing_experience_needs_review")
        score = compute_relevance_score(payload, EligibilityDecision.NEEDS_REVIEW, source_type, raw_text)
        return EligibilityEvaluationResult(
            decision=EligibilityDecision.NEEDS_REVIEW,
            category=OpportunityCategory.FRESHER_FULLTIME,
            relevance_score=score,
            reason="Full-time technical role with unspecified experience; placed in Needs Review.",
            rule_triggers=triggers,
            llm_model=llm_model,
            raw_llm_output=raw_llm_output,
        )

    # 7. Ambiguous tech hiring post (e.g., "Our engineering team is expanding. Interested developers can DM me.")
    if _has_tech_role(payload.job_title, raw_text):
        triggers.append("ambiguous_role_or_experience")
        score = compute_relevance_score(payload, EligibilityDecision.NEEDS_REVIEW, source_type, raw_text)
        return EligibilityEvaluationResult(
            decision=EligibilityDecision.NEEDS_REVIEW,
            category=OpportunityCategory.UNKNOWN,
            relevance_score=score,
            reason="Hiring announcement appears technical, but specific role and experience requirements are unclear.",
            rule_triggers=triggers,
            llm_model=llm_model,
            raw_llm_output=raw_llm_output,
        )

    triggers.append("unclassified_excluded")
    return EligibilityEvaluationResult(
        decision=EligibilityDecision.REJECT,
        category=OpportunityCategory.EXCLUDED,
        relevance_score=0,
        reason="Opportunity did not match software/technology internship or 0-1 YOE fresher criteria.",
        rule_triggers=triggers,
        llm_model=llm_model,
        raw_llm_output=raw_llm_output,
    )
