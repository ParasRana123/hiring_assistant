"""Tests for HR contact extraction, Apollo client, LinkedIn Connections import, and CSV export."""

import httpx
import pytest
import respx

from app.integrations.apollo import ApolloClient, ApolloPlanLimitationError
from app.models.entities import Company, JobOpportunity, Recruiter
from app.services.contact_enrichment import enrich_company_contacts, import_linkedin_connections_csv
from app.services.contacts_exporter import build_company_hr_contacts, extract_emails_from_text


def test_extract_emails_filters_boilerplate_and_prioritizes_hr():
    text = (
        "Contact privacy@acme.com for GDPR or reasonable-accommodations@acme.com. "
        "To apply, email your resume to talent@acme.com or priya.hr@acme.com."
    )
    emails = extract_emails_from_text(text)
    assert "privacy@acme.com" not in emails
    assert "reasonable-accommodations@acme.com" not in emails
    assert "talent@acme.com" in emails
    assert "priya.hr@acme.com" in emails


def test_build_and_export_company_hr_contacts_csv(client, db_session):
    co1 = Company(name="Acme Labs", slug="acme-labs", ats_provider="lever", ats_board_token="acmelabs")
    co2 = Company(name="Beta Systems", slug="beta-systems", ats_provider="greenhouse", ats_board_token="betasys")
    db_session.add_all([co1, co2])
    db_session.flush()

    db_session.add(
        JobOpportunity(
            company_id=co1.id,
            company_name="Acme Labs",
            title="SDE Intern",
            normalized_title="sde intern",
            description="Send your CV to hr@acmelabs.io for SDE Intern!",
            dedup_fingerprint="fp-acme-1",
        )
    )
    db_session.add(
        Recruiter(
            company_id=co1.id,
            name="Riya Kapoor",
            designation="Technical Recruiter",
            profile_url="https://www.linkedin.com/in/riya-kapoor",
        )
    )
    db_session.commit()

    rows = build_company_hr_contacts(db_session)
    assert len(rows) == 2
    assert rows[0]["company_name"] == "Acme Labs"
    assert "hr@acmelabs.io" in rows[0]["hr_contact_details"]
    assert "Riya Kapoor (Technical Recruiter)" in rows[0]["hr_contact_details"]
    assert rows[1]["company_name"] == "Beta Systems"
    assert rows[1]["hr_contact_details"] == ""
    assert rows[1]["contact_status"] == "Not Publicly Listed"

    resp = client.get("/api/v1/watchlist/contacts.csv")
    assert resp.status_code == 200
    assert "text/csv" in resp.headers["content-type"]
    assert "company_name,hr_contact_details" in resp.text
    assert "hr@acmelabs.io" in resp.text


@pytest.mark.asyncio
@respx.mock
async def test_apollo_free_plan_limit_and_public_ats_enrichment(db_session):
    respx.post("https://api.apollo.io/api/v1/mixed_people/api_search").mock(
        return_value=httpx.Response(403, json={"error_code": "API_INACCESSIBLE"})
    )
    client = ApolloClient(api_key="test-key")
    with pytest.raises(ApolloPlanLimitationError):
        await client.search_hr_people(organization_name="Acme")

    co = Company(name="Acme", slug="acme", ats_provider="lever", ats_board_token="acme")
    db_session.add(co)
    db_session.commit()

    respx.get("https://api.lever.co/v0/postings/acme?mode=json").mock(
        return_value=httpx.Response(
            200,
            json=[{"descriptionPlain": "Apply or send questions to talent@acme.dev"}],
        )
    )
    res = await enrich_company_contacts(db_session, max_companies=10, try_apollo=False)
    assert res["public_emails_added"] == 1
    rows = build_company_hr_contacts(db_session)
    assert rows[0]["hr_contact_details"] == "talent@acme.dev"


def test_import_linkedin_connections_csv(db_session):
    co = Company(name="Groww", slug="groww")
    db_session.add(co)
    db_session.commit()

    csv_data = (
        "Notes:\n\n"
        "First Name,Last Name,URL,Email Address,Company,Position,Connected On\n"
        "Aarti,Mehta,https://www.linkedin.com/in/aarti,aarti@groww.in,Groww,Technical Recruiter,10 Dec 2026\n"
    )
    res = import_linkedin_connections_csv(db_session, csv_data)
    assert res["connections_matched"] == 1
    rows = build_company_hr_contacts(db_session)
    assert "aarti@groww.in" in rows[0]["hr_contact_details"]
