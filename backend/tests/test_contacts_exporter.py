"""Tests for HR contact extraction and CSV export endpoint."""

from app.models.entities import Company, JobOpportunity, Recruiter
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
