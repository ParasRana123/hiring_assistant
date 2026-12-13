"""Unit and edge-case tests for Phase 3 AI Extraction & Strict Eligibility Engine."""

import pytest
import respx
import httpx

from app.models.enums import EligibilityDecision, OpportunityCategory, SourceType
from app.schemas import ExtractedOpportunityPayload
from app.services.ai.eligibility import evaluate_eligibility
from app.services.ai.extractor import extract_opportunity
from app.services.ai.ollama_client import OllamaClient


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text,expected_decision,expected_category",
    [
        # Post A
        (
            "We are hiring SDE Interns for our engineering team. 2027 graduates can apply. https://jobs.lever.co/acme/123",
            EligibilityDecision.ACCEPT,
            OpportunityCategory.INTERNSHIP,
        ),
        # Post B
        (
            "We are looking for backend engineers with 3+ years of experience.",
            EligibilityDecision.REJECT,
            OpportunityCategory.EXCLUDED,
        ),
        # Post C
        (
            "Excited to join Google as a Software Engineer!",
            EligibilityDecision.REJECT,
            OpportunityCategory.EXCLUDED,
        ),
        # Post D
        (
            "Our engineering team is expanding. Interested developers can DM me.",
            EligibilityDecision.NEEDS_REVIEW,
            OpportunityCategory.FRESHER_FULLTIME,
        ),
        # Post E
        (
            "We are hiring fresh graduates for our Graduate Software Engineer program.",
            EligibilityDecision.ACCEPT,
            OpportunityCategory.FRESHER_FULLTIME,
        ),
        # Post F
        (
            "Hiring Senior Backend Engineers with 5 years of experience.",
            EligibilityDecision.REJECT,
            OpportunityCategory.EXCLUDED,
        ),
        # Experience table cases
        (
            "We are hiring SDE Intern, 6 months duration. Apply now!",
            EligibilityDecision.ACCEPT,
            OpportunityCategory.INTERNSHIP,
        ),
        (
            "Software Engineer Intern opening at Razorpay Bengaluru.",
            EligibilityDecision.ACCEPT,
            OpportunityCategory.INTERNSHIP,
        ),
        (
            "Hiring Fresher Software Engineer at Zepto. 2026 graduates welcome.",
            EligibilityDecision.ACCEPT,
            OpportunityCategory.FRESHER_FULLTIME,
        ),
        (
            "Graduate Engineer, 0 years experience required. Apply via careers page.",
            EligibilityDecision.ACCEPT,
            OpportunityCategory.FRESHER_FULLTIME,
        ),
        (
            "Associate SDE, 0-1 years experience. Python & FastAPI.",
            EligibilityDecision.ACCEPT,
            OpportunityCategory.FRESHER_FULLTIME,
        ),
        (
            "Software Engineer, 1 year experience required. Apply now.",
            EligibilityDecision.ACCEPT,
            OpportunityCategory.FRESHER_FULLTIME,
        ),
        (
            "Software Engineer, 2 years experience required. Apply now.",
            EligibilityDecision.REJECT,
            OpportunityCategory.EXCLUDED,
        ),
        (
            "SDE-2, 3 years experience required at Flipkart.",
            EligibilityDecision.REJECT,
            OpportunityCategory.EXCLUDED,
        ),
        (
            "Software Engineer, 3-5 years of experience.",
            EligibilityDecision.REJECT,
            OpportunityCategory.EXCLUDED,
        ),
        (
            "We are hiring a Graduate Software Engineer in Hyderabad. Apply here.",
            EligibilityDecision.NEEDS_REVIEW,
            OpportunityCategory.FRESHER_FULLTIME,
        ),
        # Non-technical roles must be rejected even if Intern
        (
            "We are hiring a Marketing Intern and Sales Intern for our growth team.",
            EligibilityDecision.REJECT,
            OpportunityCategory.EXCLUDED,
        ),
        # Internship experience should NOT disqualify a fresher role
        (
            "Hiring Entry Level Software Engineer (0-1 years). Prior 6 months internship experience is a plus.",
            EligibilityDecision.ACCEPT,
            OpportunityCategory.FRESHER_FULLTIME,
        ),
    ],
)
async def test_strict_eligibility_matrix(text, expected_decision, expected_category):
    disabled_ollama = OllamaClient(enabled=False)
    payload, llm_json, llm_model = await extract_opportunity(text, ollama_client=disabled_ollama)
    result = evaluate_eligibility(
        payload,
        raw_text=text,
        source_type=SourceType.LINKEDIN_GMAIL.value,
        llm_model=llm_model,
        raw_llm_output=llm_json,
    )
    assert result.decision == expected_decision, f"Failed on text: {text} -> reason: {result.reason}"
    assert result.category == expected_category


def test_high_relevance_signals_never_override_reject():
    """Verify strict eligibility rules cannot be bypassed by preferred location/batch/skills."""
    payload = ExtractedOpportunityPayload(
        company_name="Google",
        job_title="Software Engineer",
        job_category=OpportunityCategory.FRESHER_FULLTIME,
        experience_min_years=2.0,
        experience_max_years=4.0,
        experience_text="2-4 years",
        eligible_graduation_batches=["2026", "2027"],
        required_skills=["Python", "FastAPI", "React"],
        location="Bengaluru",
        application_url="https://careers.google.com/jobs/123",
        is_hiring_announcement=True,
        is_fresher_or_grad_explicit=False,
        is_non_technical=False,
    )
    result = evaluate_eligibility(payload, raw_text="Software Engineer 2-4 years", source_type=SourceType.ATS_GREENHOUSE.value)
    assert result.decision == EligibilityDecision.REJECT
    assert result.relevance_score == 0


@pytest.mark.parametrize("city", ["Bengaluru", "Hyderabad", "Noida", "Gurugram", "Pune", "India"])
def test_india_priority_100_internship_and_95_fresher(city):
    intern_payload = ExtractedOpportunityPayload(
        company_name="Meesho",
        job_title="Software Engineer Intern",
        job_category=OpportunityCategory.INTERNSHIP,
        location=city,
        is_hiring_announcement=True,
    )
    intern_res = evaluate_eligibility(
        intern_payload,
        raw_text=f"Software Engineer Intern in {city}",
        source_type=SourceType.ATS_LEVER.value,
    )
    assert intern_res.decision == EligibilityDecision.ACCEPT
    assert intern_res.relevance_score == 100

    fresher_payload = ExtractedOpportunityPayload(
        company_name="Groww",
        job_title="Associate Software Engineer",
        job_category=OpportunityCategory.FRESHER_FULLTIME,
        experience_min_years=0.0,
        experience_max_years=1.0,
        location=city,
        is_hiring_announcement=True,
        is_fresher_or_grad_explicit=True,
    )
    fresher_res = evaluate_eligibility(
        fresher_payload,
        raw_text=f"Associate Software Engineer (0-1 years) in {city}",
        source_type=SourceType.ATS_GREENHOUSE.value,
    )
    assert fresher_res.decision == EligibilityDecision.ACCEPT
    assert fresher_res.relevance_score == 95


@pytest.mark.asyncio
@respx.mock
async def test_ollama_client_parses_mocked_llm_response():
    respx.post("http://localhost:11434/api/chat").mock(
        return_value=httpx.Response(
            200,
            json={
                "message": {
                    "content": (
                        '{"is_hiring_announcement": true, "company_name": "Atlassian", '
                        '"recruiter_name": "Priya Nair", "recruiter_designation": "University Recruiter", '
                        '"job_title": "Software Engineer Intern", "job_category": "INTERNSHIP", '
                        '"experience_min_years": null, "experience_max_years": null, '
                        '"experience_text": null, "eligible_graduation_batches": ["2027"], '
                        '"required_skills": ["Java", "Python"], "location": "Bengaluru", '
                        '"work_mode": "HYBRID", "is_fresher_or_grad_explicit": true, '
                        '"is_non_technical": false, "application_url": "https://atlassian.com/apply"}'
                    )
                }
            },
        )
    )
    client = OllamaClient(base_url="http://localhost:11434", model="qwen2.5:7b", enabled=True)
    payload, llm_json, llm_model = await extract_opportunity(
        "Atlassian is hiring Software Engineer Interns for 2027 batch in Bengaluru!",
        ollama_client=client,
    )
    assert llm_model == "qwen2.5:7b"
    assert payload.company_name == "Atlassian"
    assert payload.recruiter_name == "Priya Nair"
    assert "2027" in payload.eligible_graduation_batches
