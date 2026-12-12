# Setup, Deployment & 24/7 Operations Guide

## 1. Prerequisites & ₹0 Local Stack

Hiring Radar runs 100% locally at **₹0 software/API cost**:
- **Python 3.12+** & **Node.js 20+** (for local non-Docker dev), or **Docker Desktop** (for one-command `docker compose up --build`).
- **PostgreSQL 16** (or SQLite for quick local evaluation/testing)
- **Redis 7** (optional in single-process local dev; automatic in-memory fallback included)
- **Ollama** (free local LLM inference, e.g. `ollama pull qwen2.5:7b` or `llama3.2`; deterministic rule-based extractor/classifier works even when Ollama is offline)

---

## 2. Local Development Setup (Without Docker)

### Backend
```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy ..\.env.example ..\.env
uvicorn app.main:app --reload --port 8000
```

### Frontend
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`.

---

## 3. Docker Compose Setup (PostgreSQL + Redis + Ollama + Backend + Frontend)

```bash
copy .env.example .env
docker compose up --build -d
# Pull a local LLM inside the Ollama container:
docker exec -it hiring_radar_ollama ollama pull qwen2.5:7b
```

---

## 4. Configuring Optional Free Integrations

### A. Telegram Instant Alerts (Free, Unlimited Personal Use)
1. Message `@BotFather` on Telegram -> `/newbot` -> copy your Bot Token.
2. Message your new bot, then inspect `https://api.telegram.org/bot<TOKEN>/getUpdates` (or use `@userinfobot`) to get your numeric `chat_id`.
3. Paste both into `.env` (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TELEGRAM_ENABLED=true`) or configure them directly in the **Settings** tab of the dashboard (stored encrypted at rest).
4. Click **Test Telegram Alert** in Settings.

### B. Gmail OAuth 2.0 for LinkedIn Notification Emails (Free)
1. Open [Google Cloud Console](https://console.cloud.google.com/) and create a free project.
2. Enable the **Gmail API**.
3. Configure **OAuth consent screen** (External -> add your own Gmail address under **Test users**).
   - *Free-tier limitation*: While an app is in "Testing" mode, refresh tokens expire every 7 days unless you submit for Google verification or click Reconnect weekly.
4. Create **OAuth 2.0 Client ID** (Web application) with authorized redirect URI:
   `http://localhost:8000/api/v1/auth/gmail/callback`
5. Download the JSON file and save it as `secrets/credentials.json` (this path is gitignored).
6. In the dashboard **Settings** tab, click **Connect Gmail OAuth** and grant read-only (and optional send) permission. Tokens are encrypted at rest in `oauth_tokens`.

---

## 5. 24/7 Continuous Monitoring Requirements

To receive early-warning alerts **24/7**:
- The **FastAPI + APScheduler worker**, **PostgreSQL**, and **Redis** must remain running continuously.
- If you run purely on a personal laptop and close the lid / shut down the PC, background polling pauses until the machine wakes up.
- **₹0 24/7 options**:
  - Run `docker compose up -d` on an always-on home mini-PC, spare laptop, or Raspberry Pi (with Ollama or rule-based mode).
  - Or deploy the backend + Postgres + Redis to an Oracle Cloud Always-Free ARM VM or similar free-tier VPS (note: small free-tier VMs lack RAM for 7B LLMs, so run with `OLLAMA_ENABLED=false` deterministic mode on low-RAM VMs).

---

## 6. Security & Untrusted Input Guarantees

- Secrets (`.env`, `secrets/credentials.json`) are excluded via `.gitignore`.
- Gmail OAuth tokens and Telegram bot tokens are encrypted at rest via Fernet (`SECRET_KEY` / `TOKEN_ENCRYPTION_KEY`).
- All external emails, LinkedIn posts, and career pages are treated as untrusted text: sanitized, bounded in length, isolated inside `<UNTRUSTED_JOB_POST>` delimiters for LLM prompts, and never executed.
- LinkedIn monitoring strictly uses permitted channels (Gmail notifications, manual post submission, data export import) without scraping or cookie reuse.
