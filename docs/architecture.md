# Hiring Radar — Architecture & System Design

## 1. Proposed Architecture

Hiring Radar is designed as a modular, event-driven, local-first pipeline built with **FastAPI**, **PostgreSQL**, **Redis**, **APScheduler**, **Ollama (local LLM)**, and a **React + Vite + Tailwind CSS** dashboard.

```text
+-----------------------------------------------------------------------------------+
|                              INGESTION LAYER (Permitted)                          |
|  +-----------------------+  +-----------------------+  +-----------------------+  |
|  | LinkedIn Intelligence |  | ATS & Career Monitors |  | Additional Sources    |  |
|  | - Gmail OAuth2 Reader |  | - Greenhouse API      |  | - YC / Startup RSS    |  |
|  | - Manual Post URL     |  | - Lever API           |  | - Permitted Career    |  |
|  | - Export/JSON Import  |  | - Ashby Public API    |  |   Pages (rate-limited)|  |
|  +-----------+-----------+  +-----------+-----------+  +-----------+-----------+  |
+--------------|--------------------------|--------------------------|--------------+
               v                          v                          v
+-----------------------------------------------------------------------------------+
|                        NORMALIZATION & UNTRUSTED INPUT SANITIZATION               |
|  - HTML stripping, URL canonicalization, LinkedIn vs Application URL separation   |
|  - Prompt-injection guard (untrusted content isolated in strict JSON schema)      |
+-----------------------------------------+-----------------------------------------+
                                          v
+-----------------------------------------------------------------------------------+
|                      AI EXTRACTION & STRICT ELIGIBILITY ENGINE                    |
|  1. Structured Extraction (Ollama local LLM + deterministic regex/NLP fallback)   |
|  2. Hard Exclusion Rules (2+ YOE, Senior/Staff/Lead/Manager, non-tech roles)      |
|  3. Category Classifier: INTERNSHIP | FRESHER_FULLTIME | EXCLUDED                 |
|  4. Decision Engine: ACCEPT | REJECT | NEEDS_REVIEW (score never overrides REJECT)|
+-----------------------------------------+-----------------------------------------+
                                          v
+-----------------------------------------------------------------------------------+
|                  DEDUPLICATION, VERIFICATION & PERSISTENCE (PostgreSQL + Redis)   |
|  - Content & URL fingerprinting across LinkedIn, ATS, and Career Pages            |
|  - Source attribution merging (multiple RawSources -> single Opportunity)         |
|  - HTTP application URL liveness check (stored separately from eligibility)       |
+-----------------------------------------+-----------------------------------------+
                                          v
+-----------------------------------------------------------------------------------+
|                       NOTIFICATION & PRESENTATION LAYER                           |
|  - Instant Alerts ONLY for ACCEPT (Telegram Bot API + optional Gmail alert)       |
|  - Exponential backoff retry & Redis/DB idempotency lock                          |
|  - FastAPI REST API + React/Vite/Tailwind Dashboard (7 dedicated views)           |
+-----------------------------------------------------------------------------------+
```

---

## 2. Component Responsibilities

1. **API Gateway & REST Backend (`backend/app/api`)**: FastAPI service exposing opportunity feeds, LinkedIn ingestion endpoints, watchlist CRUD, settings & Gmail OAuth 2.0 flow, monitoring health, and manual verification triggers.
2. **LinkedIn Intelligence Engine (`backend/app/integrations/gmail`, `backend/app/services/linkedin`)**:
   - Connects via Gmail API OAuth 2.0 (tokens encrypted at rest using Fernet/AES symmetric key).
   - Filters and classifies LinkedIn notification emails, job alerts, and recruiter messages.
   - Extracts LinkedIn post URLs, external application URLs, recruiter names/designations, company names, and post text.
   - Supports manual LinkedIn post URL submission and LinkedIn export/JSON ingestion.
3. **AI Extraction & Strict Eligibility Engine (`backend/app/services/ai`)**:
   - Uses local Ollama (`httpx` async client with structured JSON output) paired with deterministic rule-based extraction & guardrails.
   - Enforces the two-category rule: Software/Tech **Internships** (accepted even if experience unspecified) and **Fresher Full-Time** (**0–1 YOE max**).
   - Forces `NEEDS_REVIEW` when full-time experience is missing and entry-level eligibility is not clearly established.
   - Computes 0–100 relevance score **after** eligibility; a high score can never override `REJECT`.
4. **ATS & Career Page Discovery Engine (`backend/app/services/monitors`)**:
   - Polls public Greenhouse, Lever, and Ashby JSON endpoints incrementally.
   - Monitors permitted company career pages and public RSS feeds (e.g., YC/startup boards) with `robots.txt` / rate-limit respect.
   - Compares against historical snapshots to detect new openings, edits, and closed jobs.
5. **Deduplication & Application Verification (`backend/app/services/dedup.py`, `verifier.py`)**:
   - Computes canonical URL hashes, `(company, normalized_title)` keys, and fuzzy text similarity to merge cross-source duplicates while preserving all source attributions.
   - Verifies application links asynchronously (HTTP status, closed-listing phrases, deadlines) and stores verification status separately from eligibility.
6. **Notification Engine (`backend/app/services/notifications`)**:
   - Sends instant Telegram Bot API alerts (and optional email alerts) **strictly for `ACCEPT`** decisions.
   - Uses DB + Redis idempotency guards to prevent duplicate notifications and retries failures with exponential backoff.
7. **Background Worker & Scheduler (`backend/app/workers`)**:
   - APScheduler with PostgreSQL/Redis coordination for configurable polling intervals, incremental fetching, crash recovery, and source health tracking.
8. **Frontend Dashboard (`frontend/`)**:
   - React + Vite + Tailwind CSS SPA with 7 tabs: Main Dashboard, LinkedIn, Internships, Fresher Full-Time, Needs Review, Company Watchlist, and Settings.

---

## 3. Database Schema (PostgreSQL + SQLAlchemy)

Core tables and relationships:
- `users`: Local/operator profile, notification preferences, preferred locations, batches (`2026`, `2027`), preferred technologies.
- `oauth_tokens`: Encrypted Gmail OAuth 2.0 access/refresh tokens (`encrypted_payload`, `provider`, `expires_at`, `scopes`).
- `companies`: Canonical company metadata (`name`, `slug`, `industry`, `career_url`, `ats_provider`, `ats_board_token`).
- `company_watchlists`: Watched companies (`company_id`, `priority`, `industry_group`, `is_active`, `notes`).
- `recruiters`: Detected LinkedIn recruiters/authors (`name`, `designation`, `company_id`, `profile_url`).
- `job_opportunities`: Deduplicated canonical opportunity (`company_id`, `title`, `category` [`INTERNSHIP` | `FRESHER_FULLTIME` | `OTHER`], `eligibility_decision` [`ACCEPT` | `REJECT` | `NEEDS_REVIEW`], `relevance_score`, `experience_min_years`, `experience_max_years`, `experience_text`, `graduation_batches`, `required_skills`, `location`, `work_mode`, `application_url`, `verification_status`, `dedup_fingerprint`, `is_saved`, `published_at`, `first_detected_at`, `last_seen_at`, `application_deadline`, `last_verified_at`, `notification_sent_at`).
- `job_sources`: Multi-source attribution (`opportunity_id`, `source_type`, `external_job_id`, `source_url`, `raw_hash`, `first_seen_at`, `last_seen_at`).
- `linkedin_posts`: LinkedIn-specific intelligence (`opportunity_id`, `recruiter_id`, `post_url`, `application_url`, `post_content`, `ingestion_channel`, `email_message_id`, `detected_at`).
- `email_notifications`: Ingested Gmail messages (`gmail_message_id`, `sender`, `subject`, `received_at`, `classification`, `processed_at`, `linkedin_post_url`).
- `eligibility_classifications`: Audit trail of AI + rule-based evaluations (`opportunity_id`, `decision`, `reason`, `rule_triggers`, `llm_model`, `raw_llm_json`, `relevance_score`, `evaluated_at`).
- `notification_history`: Delivery log (`opportunity_id`, `channel` [`TELEGRAM` | `EMAIL`], `status`, `attempts`, `last_error`, `sent_at`, `idempotency_key`).
- `monitoring_jobs` & `source_monitoring_status`: Job execution history, last successful poll, failure count, latency, and last detected opportunity timestamp.
- `ats_job_snapshots`: Historical snapshots of ATS listings for diffing new/changed/closed openings.

---

## 4. API Design (FastAPI REST `/api/v1`)

- `GET /health` & `GET /api/v1/monitoring/status`: Service, DB, Redis, Ollama, and per-source health & polling latency.
- `GET /api/v1/dashboard/summary`: Counts for total eligible, new today, internships, fresher full-time, LinkedIn announcements, active hiring companies, approaching deadlines.
- `GET /api/v1/opportunities`: Paginated, filterable list (`decision`, `category`, `company`, `title`, `location`, `graduation_year`, `technology`, `source`, `work_mode`, `detected_after`, `saved_only`).
- `GET /api/v1/opportunities/{id}` | `PATCH /api/v1/opportunities/{id}/decision` | `POST /api/v1/opportunities/{id}/save` | `POST /api/v1/opportunities/{id}/verify`.
- `GET /api/v1/linkedin/posts`: Dedicated LinkedIn intelligence feed with recruiter & URL metadata.
- `POST /api/v1/linkedin/ingest/url`: Submit a manual LinkedIn post URL + optional text for immediate extraction & classification.
- `POST /api/v1/linkedin/ingest/import`: Upload/import exported LinkedIn notifications JSON/CSV or raw email text.
- `POST /api/v1/linkedin/sync-gmail`: Trigger immediate Gmail LinkedIn notification sync.
- `GET /api/v1/auth/gmail/url` | `GET /api/v1/auth/gmail/callback` | `POST /api/v1/auth/gmail/disconnect`: Secure Gmail OAuth 2.0 lifecycle.
- `GET /api/v1/watchlist` | `POST /api/v1/watchlist` | `PATCH /api/v1/watchlist/{id}` | `DELETE /api/v1/watchlist/{id}`.
- `GET /api/v1/settings` | `PUT /api/v1/settings` | `POST /api/v1/settings/test-telegram`.
- `POST /api/v1/monitoring/run/{source}`: Manually trigger ATS/career/Gmail polling cycle.

---

## 5. Project Folder Structure

```text
hiring_assitant/
├── backend/
│   ├── alembic/                  # Database migrations
│   ├── app/
│   │   ├── api/routes/           # FastAPI route modules
│   │   ├── core/                 # Config, security/encryption, structured logging
│   │   ├── db/                   # SQLAlchemy base, engine, session
│   │   ├── integrations/         # Gmail OAuth 2.0 & Telegram Bot clients
│   │   ├── models/               # SQLAlchemy ORM models
│   │   ├── schemas/              # Pydantic request/response & AI schemas
│   │   ├── services/
│   │   │   ├── ai/               # Ollama client, extractor, strict eligibility engine
│   │   │   ├── linkedin/         # Email classifier, URL & post intelligence extractor
│   │   │   ├── monitors/         # Greenhouse, Lever, Ashby, Career pages, RSS
│   │   │   ├── notifications/    # Dispatcher, templates, retry & idempotency
│   │   │   ├── dedup.py          # Cross-source deduplication engine
│   │   │   └── verifier.py       # Application URL & active-listing verifier
│   │   ├── workers/              # APScheduler & background tasks
│   │   └── main.py               # FastAPI application entrypoint
│   ├── tests/                    # Unit, integration, and E2E tests
│   ├── Dockerfile
│   ├── pyproject.toml
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/                  # Typed API client
│   │   ├── components/           # Shared cards, filters, badges, modals
│   │   ├── pages/                # 7 dashboard tabs
│   │   ├── App.tsx
│   │   └── main.tsx
│   ├── Dockerfile
│   ├── package.json
│   └── vite.config.ts
├── docs/
│   ├── architecture.md
│   └── setup_and_deployment.md
├── .env.example
├── .gitignore
├── docker-compose.yml
├── README.md
└── requirements.md
```

---

## 6. LinkedIn Integration Limitations (Documented Honestly)

1. **No LinkedIn Feed Scraping or Cookie Reuse**: LinkedIn prohibits scraping logged-in feeds, automating browsers to read private posts, or reusing `li_at` session cookies. Hiring Radar strictly avoids all of these.
2. **Official LinkedIn API Restrictions**: LinkedIn's Jobs/Marketing/Recruiter APIs require formal partner approval and are not freely open for reading arbitrary user posts.
3. **Permitted Coverage Strategy**:
   - **Gmail OAuth 2.0 Ingestion** (primary automated channel): Reads LinkedIn job alert emails, recruiter InMail notifications, and connection/network hiring emails sent to your Gmail.
   - **Manual LinkedIn Post URL & Text Submission**: Paste any post URL (and optionally copy-pasted text if the post requires login to view) into the dashboard or API.
   - **LinkedIn Data Export / JSON Import**: Import exported LinkedIn messages/notifications data.
   - Because LinkedIn does not expose every public feed post via free official APIs, some feed-only posts not forwarded via email alerts or manually submitted will not be automatically seen.

---

## 7. Free vs. Paid Component Breakdown (₹0 Budget Priority)

| Component | Solution Used | Cost | Limits / Notes |
|---|---|---|---|
| **Backend & Scheduler** | Python, FastAPI, APScheduler | ₹0 | Runs locally; requires machine awake for 24/7 polling |
| **Database & Cache** | Local PostgreSQL 16 + Redis 7 | ₹0 | 100% free locally |
| **AI / LLM Inference** | Local Ollama (`llama3.2` / `qwen2.5`) + Rule Fallback | ₹0 | Requires local CPU/GPU RAM; rule-based fallback works with 0 LLM |
| **Email Ingestion** | Google Gmail API (OAuth 2.0) | ₹0 | Free quota (1B quota units/day; personal Gmail apps in "Testing" mode must add your Gmail as test user or refresh token weekly unless published) |
| **Instant Alerts** | Telegram Bot API | ₹0 | Free, unlimited practical personal alerts (30 msg/sec limit) |
| **ATS Feeds** | Greenhouse, Lever, Ashby public JSON APIs | ₹0 | Publicly accessible per-company board tokens; subject to polite polling |
| **Dashboard** | React + Vite + Tailwind CSS | ₹0 | Self-hosted locally |
| **24/7 Cloud Hosting (Optional)** | Local PC/Laptop/Raspberry Pi vs. Cloud VPS | ₹0 local / Paid cloud | Local hosting is ₹0 while your machine runs; 24/7 unattended operation requires either keeping a local machine running (e.g., old laptop/Mini PC/Pi) or a paid/free-tier cloud VM |
| **LinkedIn Official Partner API** | Not freely available | Paid / Partner-only | Replaced legitimately with Gmail alerts + manual URL + export import |

---

## 8. Phase-by-Phase Implementation Plan

- **Phase 1 — Architecture & Foundation**: Project structure, config, encrypted secrets handling, Docker Compose, PostgreSQL SQLAlchemy models, Alembic, FastAPI health/schemas.
- **Phase 2 — LinkedIn Intelligence**: Gmail OAuth 2.0 + encrypted token store, Gmail API email reader, LinkedIn email classifier, URL & recruiter/role extractor, manual URL/export ingestion, unit & integration tests.
- **Phase 3 — AI Eligibility Engine**: Ollama structured JSON extractor, deterministic experience/batch/skill parser, strict `ACCEPT`/`REJECT`/`NEEDS_REVIEW` enforcement, relevance scoring that never overrides `REJECT`, edge-case tests.
- **Phase 4 — Notifications, Dedup & Verification**: Telegram Bot API + optional email notifier, exponential backoff retries, cross-source deduplication with source attribution, application URL verification, tests.
- **Phase 5 — ATS & Career Page Monitoring**: Greenhouse, Lever, Ashby connectors, permitted career page & RSS monitors, historical snapshot diffing, APScheduler worker with crash/idempotency handling, tests.
- **Phase 6 — Frontend Dashboard**: REST endpoints for all views + React/Vite/Tailwind dashboard with all 7 tabs and multi-criteria filtering.
- **Phase 7 — Testing & Production Readiness**: Full end-to-end pipeline tests, idempotency/restart tests, deployment guide, local dev verification.
