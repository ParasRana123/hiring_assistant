"""Tests for global company discovery outside watchlist and automatic ATS board registration."""

import httpx
import pytest
import respx

from app.models.entities import Company, CompanyWatchlist, JobOpportunity
from app.models.enums import EligibilityDecision
from app.services.monitors.global_discovery import (
    extract_ats_from_url,
    probe_company_ats_board,
    sync_global_discovery,
)


def test_extract_ats_from_url():
    assert extract_ats_from_url("https://boards.greenhouse.io/razorpay/jobs/123") == ("greenhouse", "razorpay")
    assert extract_ats_from_url("https://jobs.lever.co/atlassian/abc-123") == ("lever", "atlassian")
    assert extract_ats_from_url("https://jobs.ashbyhq.com/linear/xyz") == ("ashby", "linear")
    assert extract_ats_from_url("https://salesforce.wd12.myworkdayjobs.com/en-US/External_Career_Site/job/123") == (
        "workday",
        "https://salesforce.wd12.myworkdayjobs.com/en-US/External_Career_Site",
    )
    assert extract_ats_from_url("https://acme.keka.com/careers/jobdetails/123") == ("keka", "https://acme.keka.com/careers")
    assert extract_ats_from_url("https://example.com/careers") == (None, None)


@pytest.mark.asyncio
@respx.mock
async def test_probe_company_ats_board():
    respx.get("https://boards-api.greenhouse.io/v1/boards/postman/jobs").mock(return_value=httpx.Response(404))
    respx.get("https://api.lever.co/v0/postings/postman?mode=json").mock(
        return_value=httpx.Response(200, json=[{"id": "1", "text": "SDE Intern"}])
    )
    provider, token = await probe_company_ats_board("Postman")
    assert provider == "lever"
    assert token == "postman"


@pytest.mark.asyncio
@respx.mock
async def test_sync_global_discovery_discovers_new_companies_and_ats_boards(db_session):
    respx.get("https://remotive.com/api/remote-jobs?category=software-dev").mock(
        return_value=httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": 9001,
                        "title": "Software Engineer Intern",
                        "company_name": "Supabase",
                        "candidate_required_location": "Remote",
                        "url": "https://jobs.ashbyhq.com/supabase/intern-9001",
                        "description": "<p>Join Supabase as a Software Engineer Intern for 2027 batch.</p>",
                        "publication_date": "2026-12-12T10:00:00Z",
                    },
                    {
                        "id": 9002,
                        "title": "Staff Backend Engineer",
                        "company_name": "BigCorp",
                        "candidate_required_location": "Remote",
                        "url": "https://bigcorp.example/jobs/staff",
                        "description": "<p>Requires 8+ years of experience.</p>",
                        "publication_date": "2026-12-12T10:00:00Z",
                    },
                ]
            },
        )
    )
    respx.get("https://remotive.com/api/remote-jobs?search=intern").mock(
        return_value=httpx.Response(200, json={"jobs": []})
    )
    respx.get("https://remotive.com/api/remote-jobs?search=junior").mock(
        return_value=httpx.Response(200, json={"jobs": []})
    )
    respx.get("https://www.arbeitnow.com/api/job-board-api").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [
                    {
                        "slug": "vercel-fresher-swe",
                        "title": "Graduate Software Engineer",
                        "company_name": "Vercel",
                        "location": "Remote",
                        "url": "https://boards.greenhouse.io/vercel/jobs/555",
                        "description": "<p>Fresher Graduate Software Engineer (0-1 years experience). Python & TypeScript.</p>",
                        "created_at": 1797000000,
                    }
                ]
            },
        )
    )
    respx.get("https://hn.algolia.com/api/v1/search_by_date").mock(
        return_value=httpx.Response(200, json={"hits": []})
    )
    respx.get("https://raw.githubusercontent.com/SimplifyJobs/Summer2026-Internships/dev/.github/scripts/listings.json").mock(
        return_value=httpx.Response(200, json=[])
    )
    respx.get("https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json").mock(
        return_value=httpx.Response(200, json=[])
    )

    res = await sync_global_discovery(db_session, notify=False)
    assert res["scanned"] == 3
    assert res["new_opportunities"] == 2
    assert res["discovered_ats_boards"] == 2

    accepted = db_session.query(JobOpportunity).filter(
        JobOpportunity.eligibility_decision == EligibilityDecision.ACCEPT.value
    ).all()
    assert len(accepted) == 2

    # Newly discovered companies outside watchlist should have ATS tokens auto-registered
    supabase_co = db_session.query(Company).filter(Company.slug == "supabase").one()
    vercel_co = db_session.query(Company).filter(Company.slug == "vercel").one()
    assert supabase_co.ats_provider == "ashby"
    assert supabase_co.ats_board_token == "supabase"
    assert supabase_co.is_discovered_outside_watchlist is True
    assert vercel_co.ats_provider == "greenhouse"
    assert vercel_co.ats_board_token == "vercel"
    assert db_session.query(CompanyWatchlist).count() == 2
