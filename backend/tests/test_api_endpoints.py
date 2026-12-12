"""Integration tests for Phase 6 Dashboard, Watchlist, Opportunities & Settings REST APIs."""


def test_dashboard_summary_and_opportunity_filters(client):
    # Ingest 1 Internship (ACCEPT), 1 Fresher (ACCEPT), 1 Ambiguous (NEEDS_REVIEW), 1 Senior (REJECT)
    client.post(
        "/api/v1/linkedin/ingest/url",
        json={
            "company_name": "Razorpay",
            "post_url": "https://www.linkedin.com/posts/rp_intern-activity-1",
            "application_url": "https://razorpay.com/jobs/intern",
            "post_content": "Hiring Software Engineer Intern in Bengaluru for 2027 graduates. Python and React.",
        },
    )
    client.post(
        "/api/v1/linkedin/ingest/url",
        json={
            "company_name": "PhonePe",
            "post_url": "https://www.linkedin.com/posts/pp_fresher-activity-2",
            "application_url": "https://phonepe.com/careers/ase",
            "post_content": "Hiring Associate Software Engineer (0-1 years) in Hyderabad. Java and Spring Boot.",
        },
    )
    client.post(
        "/api/v1/linkedin/ingest/url",
        json={
            "company_name": "Swiggy",
            "post_content": "Our engineering team is expanding. Interested developers can DM me.",
        },
    )
    client.post(
        "/api/v1/linkedin/ingest/url",
        json={
            "company_name": "Uber",
            "post_content": "Hiring Senior Software Engineer with 5+ years of experience.",
        },
    )

    summary = client.get("/api/v1/dashboard/summary").json()
    assert summary["total_eligible_opportunities"] == 2
    assert summary["internship_opportunities"] == 1
    assert summary["fresher_fulltime_opportunities"] == 1
    assert summary["needs_review_count"] == 1
    assert summary["linkedin_announcements_count"] == 3  # ACCEPT + NEEDS_REVIEW only; REJECT excluded

    # Default /opportunities returns only ACCEPT (never REJECT or NEEDS_REVIEW)
    opps = client.get("/api/v1/opportunities").json()
    assert len(opps) == 2

    # Filter by technology & graduation year
    py_opps = client.get("/api/v1/opportunities", params={"technology": "Python", "graduation_year": "2027"}).json()
    assert len(py_opps) == 1
    assert py_opps[0]["company_name"] == "Razorpay"

    # Needs Review tab query
    review = client.get("/api/v1/opportunities", params={"decision": "NEEDS_REVIEW"}).json()
    assert len(review) == 1
    assert review[0]["company_name"] == "Swiggy"

    # Toggle save
    opp_id = opps[0]["id"]
    saved = client.post(f"/api/v1/opportunities/{opp_id}/save").json()
    assert saved["is_saved"] is True


def test_watchlist_crud_and_seed(client):
    seeded = client.post("/api/v1/watchlist/seed")
    assert seeded.status_code == 200
    assert len(seeded.json()) >= 10

    created = client.post(
        "/api/v1/watchlist",
        json={
            "company_name": "Vercel",
            "industry_group": "Cloud & DevTools",
            "priority": 2,
            "ats_provider": "greenhouse",
            "ats_board_token": "vercel",
        },
    )
    assert created.status_code == 200
    wl_id = created.json()["id"]

    filtered = client.get("/api/v1/watchlist", params={"search": "Vercel"}).json()
    assert len(filtered) == 1
    assert filtered[0]["ats_provider"] == "greenhouse"

    updated = client.patch(f"/api/v1/watchlist/{wl_id}", json={"priority": 1, "is_active": False}).json()
    assert updated["priority"] == 1
    assert updated["is_active"] is False

    deleted = client.delete(f"/api/v1/watchlist/{wl_id}").json()
    assert deleted["deleted"] is True


def test_settings_update_and_encryption(client):
    res = client.put(
        "/api/v1/settings",
        json={
            "telegram_bot_token": "99999:SECRET_TEST_TOKEN",
            "telegram_chat_id": "123456789",
            "telegram_enabled": True,
            "preferred_batches": ["2026", "2027"],
            "preferred_locations": ["Bengaluru", "Remote"],
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["telegram_configured"] is True
    assert body["telegram_enabled"] is True
    assert body["telegram_chat_id"] == "123456789"
    # Raw bot token must never be echoed back in GET/PUT responses
    assert "SECRET_TEST_TOKEN" not in str(body)
