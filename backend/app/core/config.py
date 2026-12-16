"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for Hiring Radar backend."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Hiring Radar"
    app_env: str = "development"
    debug: bool = True
    secret_key: str = "dev-secret-key-change-in-production-32bytes"
    token_encryption_key: str = ""

    # Database & Redis
    database_url: str = "sqlite:///./hiring_radar.db"
    redis_url: str = "redis://localhost:6379/0"

    # Ollama Local LLM
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_timeout_seconds: int = 45
    ollama_enabled: bool = True

    # Telegram
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_enabled: bool = False
    telegram_poll_inbound: bool = True

    # Official LinkedIn API (optional; requires LinkedIn Partner API approval)
    linkedin_official_access_token: str = ""

    # Public RSS / Google Alerts feeds (comma-separated URLs)
    rss_feed_urls: str = ""

    # Optional Apollo.io API key
    apollo_api_key: str = ""

    # Gmail OAuth 2.0
    gmail_client_secrets_file: str = "secrets/credentials.json"
    gmail_redirect_uri: str = "http://localhost:8000/api/v1/auth/gmail/callback"
    gmail_scopes: str = (
        "https://www.googleapis.com/auth/gmail.readonly,"
        "https://www.googleapis.com/auth/gmail.send"
    )
    email_notifications_enabled: bool = False
    notification_email_to: str = ""

    # Polling intervals (seconds)
    ats_poll_interval_seconds: int = 300
    career_page_poll_interval_seconds: int = 900
    gmail_poll_interval_seconds: int = 120
    rss_poll_interval_seconds: int = 600
    verification_interval_seconds: int = 1800

    # Filtering defaults
    target_graduation_batches: str = "2026,2027"
    preferred_locations: str = "Bengaluru,Hyderabad,Pune,Delhi NCR,Remote"
    preferred_technologies: str = "Python,Java,FastAPI,React,TypeScript,Go,Machine Learning,Backend,Full Stack"

    # CORS
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Scheduler control
    enable_scheduler: bool = True

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def gmail_scope_list(self) -> List[str]:
        return [s.strip() for s in self.gmail_scopes.split(",") if s.strip()]

    @property
    def target_batches_list(self) -> List[str]:
        return [b.strip() for b in self.target_graduation_batches.split(",") if b.strip()]

    @property
    def preferred_locations_list(self) -> List[str]:
        return [loc.strip() for loc in self.preferred_locations.split(",") if loc.strip()]

    @property
    def preferred_technologies_list(self) -> List[str]:
        return [tech.strip() for tech in self.preferred_technologies.split(",") if tech.strip()]

    @property
    def rss_feed_url_list(self) -> List[str]:
        return [u.strip() for u in self.rss_feed_urls.split(",") if u.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
