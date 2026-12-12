# Hiring Radar — AI-Powered Internship & Fresher Hiring Intelligence Platform

**Hiring Radar** is a production-ready, local-first early-warning hiring intelligence system focused exclusively on two categories:
1. **Software & Technology Internships** (accepted regardless of prior experience wording)
2. **Fresher / Graduate Full-Time Software & Technology Roles** (**0–1 years** of professional full-time experience maximum)

## Key Capabilities

- **LinkedIn Hiring Intelligence (Highest Priority)**:
  - Official **Gmail API OAuth 2.0** ingestion (with Fernet-encrypted token storage at rest) for LinkedIn job alerts, recruiter InMails, and network hiring announcements.
  - Redirect URL unwrapping and separation of `original_linkedin_post_url` vs. `application_url`.
  - Manual LinkedIn post URL/text ingestion and LinkedIn notification export/JSON import.
  - Strict compliance with LinkedIn safety rules (no scraping, no cookie reuse, no auth bypass).
- **AI Extraction & Strict Eligibility Engine**:
  - Local **Ollama** LLM structured JSON extraction paired with a deterministic rule engine & fallback.
  - Enforces **ACCEPT** (Internships & 0–1 YOE Fresher), **REJECT** (2+ YOE, Senior/Staff/Lead/Manager, non-technical, non-hiring personal announcements), and **NEEDS_REVIEW** (ambiguous full-time roles missing experience details).
  - A high relevance score (0–100) **never** overrides a `REJECT` decision.
- **ATS, Career Page & Startup Monitors**:
  - Public **Greenhouse**, **Lever**, and **Ashby** API connectors with historical `AtsJobSnapshot` diffing (new openings, edits, and closed listings).
  - Permitted public career page monitoring (`robots.txt` compliant) and RSS/Atom startup job feeds.
- **Deduplication, Link Verification & Instant Alerts**:
  - Cross-source deduplication merging LinkedIn + ATS + Career Page listings while preserving multi-source attribution.
  - Application URL liveness & deadline verification stored separately from eligibility.
  - **Telegram Bot API** instant alerts (and optional Gmail alerts) sent **strictly for `ACCEPT`** with exponential backoff retries and DB/Redis idempotency.
- **React + Vite + Tailwind CSS Dashboard**:
  - 7 dedicated views: Main Dashboard, LinkedIn, Internships, Fresher Full-Time, Needs Review, Company Watchlist, and Settings, with multi-criteria filters.

## Documentation

- [System Architecture, Schema, API & Free-First Breakdown](docs/architecture.md)
- [Setup, Deployment & 24/7 Operations Guide](docs/setup_and_deployment.md)

## Running Tests

```bash
cd backend
.\.venv\Scripts\python.exe -m pytest tests -v
```
