# Hiring Radar — AI-Powered Internship & Fresher Hiring Intelligence Platform

**Hiring Radar** is an early-warning hiring intelligence platform focused exclusively on discovering, verifying, and alerting on:
1. **Software & Technology Internships** (regardless of prior experience wording)
2. **Fresher / Graduate Full-Time Software & Technology Roles** (**0–1 years** of professional full-time experience maximum)

It prioritizes **LinkedIn Hiring Intelligence** via permitted channels (Gmail OAuth 2.0 LinkedIn notification/job-alert email ingestion, manual LinkedIn post URL submission, and LinkedIn data import/export), alongside **public ATS monitoring** (Greenhouse, Lever, Ashby), permitted public career pages, and RSS/open startup boards, backed by **local LLM semantic analysis (Ollama)** + **strict deterministic eligibility rules**, **deduplication**, **link verification**, **instant Telegram alerts**, and a **React + Vite + Tailwind CSS dashboard**.

> See [docs/architecture.md](docs/architecture.md) for the complete system architecture, database schema, API design, LinkedIn integration boundaries, and ₹0 free-first breakdown.

## Quick Start (Planned)

1. Copy `.env.example` to `.env` and configure optional Telegram / Gmail OAuth credentials.
2. Start PostgreSQL, Redis, Ollama, Backend (FastAPI + APScheduler), and Frontend (React/Vite) via `docker compose up --build` or local Python/Node environments.
3. Run tests with `pytest`.
