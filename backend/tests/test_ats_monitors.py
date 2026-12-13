"""Integration tests for Phase 5 ATS, Career Page, RSS monitors and worker health tracking."""

import httpx
import pytest
import respx

from app.models.entities import AtsJobSnapshot, Company, CompanyWatchlist, JobOpportunity, SourceMonitoringStatus
from app.models.enums import EligibilityDecision, OpportunityCategory
from app.services.monitors.ats_clients import sync_ats_company
from app.services.monitors.career_pages import sync_public_career_page, sync_rss_job_feed
from app.workers.tasks import run_ats_monitoring_cycle


@pytest.mark.asyncio
@respx.mock
async def test_greenhouse_incremental_detection_and_close_tracking(db_session):
    company = Company(
        name="Stripe",
        slug="stripe",
        ats_provider="greenhouse",
        ats_board_token="stripe",
    )
    db_session.add(company)
    db_session.flush()
    db_session.add(CompanyWatchlist(company_id=company.id, priority=1, industry_group="Fintech", is_active=True))
    db_session.commit()

    # Poll 1: 1 eligible intern + 1 ineligible senior role
    respx.get("https://boards-api.greenhouse.io/v1/boards/stripe/jobs?content=true").mock(
        return_value=httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": 101,
                        "title": "Software Engineer Intern",
                        "location": {"name": "Bengaluru"},
                        "absolute_url": "https://boards.greenhouse.io/stripe/jobs/101",
                        "content": "<p>Join Stripe as a Software Engineer Intern. 2027 batch eligible.</p>",
                        "updated_at": "2026-12-12T10:00:00Z",
                    },
                    {
                        "id": 102,
                        "title": "Senior Staff Engineer",
                        "location": {"name": "Remote"},
                        "absolute_url": "https://boards.greenhouse.io/stripe/jobs/102",
                        "content": "<p>Requires 8+ years of distributed systems experience.</p>",
                        "updated_at": "2026-12-12T10:00:00Z",
                    },
                ]
            },
        )
    )

    res1 = await run_ats_monitoring_cycle(db_session, notify=False)
    assert res1["scanned"] == 2
    assert res1["new_or_updated"] == 2
    assert res1["errors"] == 0

    intern_opp = db_session.query(JobOpportunity).filter(JobOpportunity.title == "Software Engineer Intern").one()
    senior_opp = db_session.query(JobOpportunity).filter(JobOpportunity.title == "Senior Staff Engineer").one()
    assert intern_opp.eligibility_decision == EligibilityDecision.ACCEPT.value
    assert intern_opp.category == OpportunityCategory.INTERNSHIP.value
    assert senior_opp.eligibility_decision == EligibilityDecision.REJECT.value

    status = db_session.query(SourceMonitoringStatus).filter(SourceMonitoringStatus.source_name == "greenhouse:stripe").one()
    assert status.consecutive_failures == 0
    assert status.last_successful_poll_at is not None

    # Poll 2: job 101 unchanged (skipped incrementally), job 102 removed (marked closed)
    respx.get("https://boards-api.greenhouse.io/v1/boards/stripe/jobs?content=true").mock(
        return_value=httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": 101,
                        "title": "Software Engineer Intern",
                        "location": {"name": "Bengaluru"},
                        "absolute_url": "https://boards.greenhouse.io/stripe/jobs/101",
                        "content": "<p>Join Stripe as a Software Engineer Intern. 2027 batch eligible.</p>",
                        "updated_at": "2026-12-12T10:00:00Z",
                    }
                ]
            },
        )
    )
    res2 = await sync_ats_company(db_session, company, notify=False)
    assert res2["scanned"] == 1
    assert res2["new_or_updated"] == 0
    assert res2["closed"] == 1

    closed_snap = db_session.query(AtsJobSnapshot).filter(AtsJobSnapshot.external_job_id == "102").one()
    assert closed_snap.is_open is False
    assert closed_snap.closed_at is not None


@pytest.mark.asyncio
@respx.mock
async def test_lever_and_ashby_monitors(db_session):
    lever_co = Company(name="Atlassian", slug="atlassian", ats_provider="lever", ats_board_token="atlassian")
    ashby_co = Company(name="Linear", slug="linear", ats_provider="ashby", ats_board_token="linear")
    db_session.add_all([lever_co, ashby_co])
    db_session.commit()

    respx.get("https://api.lever.co/v0/postings/atlassian?mode=json").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": "lev-1",
                    "text": "Graduate Software Engineer",
                    "categories": {"location": "Bengaluru", "commitment": "Full-time"},
                    "hostedUrl": "https://jobs.lever.co/atlassian/lev-1",
                    "descriptionPlain": "We are hiring fresh graduates (0-1 years) for our Graduate Software Engineer program.",
                    "createdAt": 1734000000000,
                }
            ],
        )
    )
    respx.get("https://api.ashbyhq.com/posting-api/job-board/linear").mock(
        return_value=httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": "ash-1",
                        "title": "Backend Engineering Intern",
                        "location": "Remote",
                        "jobUrl": "https://jobs.ashbyhq.com/linear/ash-1",
                        "descriptionPlain": "Summer internship for software engineering students.",
                        "publishedAt": "2026-12-12T08:00:00Z",
                    }
                ]
            },
        )
    )

    r_lever = await sync_ats_company(db_session, lever_co, notify=False)
    r_ashby = await sync_ats_company(db_session, ashby_co, notify=False)
    assert r_lever["new_or_updated"] == 1
    assert r_ashby["new_or_updated"] == 1
    assert db_session.query(JobOpportunity).filter(JobOpportunity.eligibility_decision == "ACCEPT").count() == 2


@pytest.mark.asyncio
@respx.mock
async def test_career_page_and_rss_monitors(db_session):
    company = Company(name="Meesho", slug="meesho", career_page_url="https://careers.meesho.test/jobs")
    db_session.add(company)
    db_session.commit()

    respx.get("https://careers.meesho.test/robots.txt").mock(return_value=httpx.Response(200, text="User-agent: *\nAllow: /"))
    respx.get("https://careers.meesho.test/jobs").mock(
        return_value=httpx.Response(
            200,
            text='<html><body><a href="/jobs/sde-intern">Software Development Engineer Intern - Bengaluru</a></body></html>',
        )
    )
    res_career = await sync_public_career_page(db_session, company, notify=False)
    assert res_career["new_or_updated"] == 1

    respx.get("https://startupboard.test/jobs.rss").mock(
        return_value=httpx.Response(
            200,
            text="""<?xml version="1.0" encoding="UTF-8"?>
            <rss version="2.0"><channel><title>Startup Jobs</title>
            <item>
              <title>AI/ML Intern at YCombinator Startup</title>
              <link>https://startupboard.test/jobs/ai-intern</link>
              <description>Looking for Machine Learning Intern with Python experience.</description>
            </item>
            </channel></rss>""",
        )
    )
    res_rss = await sync_rss_job_feed(db_session, "https://startupboard.test/jobs.rss", notify=False)
    assert res_rss["ingested"] == 1
    assert db_session.query(JobOpportunity).filter(JobOpportunity.eligibility_decision == "ACCEPT").count() == 2


@pytest.mark.asyncio
@respx.mock
async def test_workday_and_keka_ats_monitors(db_session):
    wd_co = Company(
        name="Salesforce",
        slug="salesforce",
        ats_provider="workday",
        ats_board_token="https://salesforce.wd12.myworkdayjobs.com/External_Career_Site",
    )
    keka_co = Company(
        name="StartupKeka",
        slug="startupkeka",
        ats_provider="keka",
        ats_board_token="startupkeka|11111111-2222-3333-4444-555555555555",
    )
    db_session.add_all([wd_co, keka_co])
    db_session.commit()

    respx.post("https://salesforce.wd12.myworkdayjobs.com/wday/cxs/salesforce/External_Career_Site/jobs").mock(
        return_value=httpx.Response(
            200,
            json={
                "total": 1,
                "jobPostings": [
                    {
                        "title": "Software Engineering Intern (Summer 2027)",
                        "locationsText": "India - Hyderabad",
                        "externalPath": "/job/India---Hyderabad/SWE-Intern_JR100",
                    }
                ],
            },
        )
    )
    respx.get(
        "https://salesforce.wd12.myworkdayjobs.com/wday/cxs/salesforce/External_Career_Site/job/India---Hyderabad/SWE-Intern_JR100"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "jobPostingInfo": {
                    "location": "Hyderabad, India",
                    "externalUrl": "https://salesforce.wd12.myworkdayjobs.com/External_Career_Site/job/SWE-Intern_JR100",
                    "jobDescription": "<p>Software Engineering Intern for 2027 graduates in Hyderabad.</p>",
                }
            },
        )
    )
    respx.get(
        "https://startupkeka.keka.com/careers/api/embedjobs/default/active/11111111-2222-3333-4444-555555555555"
    ).mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": "keka-job-1",
                    "title": "Associate Software Engineer",
                    "jobLocations": [{"city": "Bengaluru"}],
                    "experience": "0-1 years",
                    "description": "<p>Fresher Python & FastAPI Backend Developer in Bengaluru.</p>",
                    "publishedOn": "2026-12-12T09:00:00Z",
                }
            ],
        )
    )

    r_wd = await sync_ats_company(db_session, wd_co, notify=False)
    r_keka = await sync_ats_company(db_session, keka_co, notify=False)
    assert r_wd["new_or_updated"] == 1
    assert r_keka["new_or_updated"] == 1

    wd_opp = db_session.query(JobOpportunity).filter(JobOpportunity.company_name == "Salesforce").one()
    keka_opp = db_session.query(JobOpportunity).filter(JobOpportunity.company_name == "StartupKeka").one()
    assert wd_opp.eligibility_decision == EligibilityDecision.ACCEPT.value
    assert wd_opp.relevance_score == 100
    assert keka_opp.eligibility_decision == EligibilityDecision.ACCEPT.value
    assert keka_opp.relevance_score == 95
