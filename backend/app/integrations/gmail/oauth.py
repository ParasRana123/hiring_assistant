"""Gmail OAuth 2.0 flow and encrypted token persistence."""

from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import secrets
from typing import Optional
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import decrypt_secret, encrypt_secret
from app.models.entities import OAuthToken, User

logger = logging.getLogger(__name__)

# Short-lived in-memory CSRF state store (also supported via Redis in multi-worker setups)
_PENDING_OAUTH_STATES: set[str] = set()


class GmailCredentialsMissingError(RuntimeError):
    """Raised when Google OAuth client secrets file is missing."""


def get_or_create_default_user(db: Session) -> User:
    """Return the local operator user record, creating it if absent."""
    user = db.query(User).filter(User.email == "operator@local").first()
    if user is None:
        settings = get_settings()
        user = User(
            email="operator@local",
            full_name="Hiring Radar Operator",
            preferred_locations=settings.preferred_locations_list,
            preferred_batches=settings.target_batches_list,
            preferred_technologies=settings.preferred_technologies_list,
            ats_poll_interval_seconds=settings.ats_poll_interval_seconds,
            career_poll_interval_seconds=settings.career_page_poll_interval_seconds,
            gmail_poll_interval_seconds=settings.gmail_poll_interval_seconds,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    return user


def _resolve_client_secrets_path() -> Path:
    settings = get_settings()
    path = Path(settings.gmail_client_secrets_file)
    if not path.is_absolute():
        candidate = Path.cwd() / path
        if candidate.exists():
            return candidate
        parent_candidate = Path.cwd().parent / path
        if parent_candidate.exists():
            return parent_candidate
    return path


def create_gmail_authorization_url() -> tuple[str, str]:
    """Generate a Google OAuth 2.0 authorization URL and CSRF state token."""
    settings = get_settings()
    secrets_path = _resolve_client_secrets_path()
    if not secrets_path.exists():
        raise GmailCredentialsMissingError(
            f"Gmail OAuth client secrets file not found at '{secrets_path}'. "
            "Download OAuth 2.0 credentials JSON from Google Cloud Console and save it there."
        )

    flow = Flow.from_client_secrets_file(
        str(secrets_path),
        scopes=settings.gmail_scope_list,
        redirect_uri=settings.gmail_redirect_uri,
    )
    state = secrets.token_urlsafe(32)
    _PENDING_OAUTH_STATES.add(state)
    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
        state=state,
    )
    return auth_url, state


def save_gmail_credentials(db: Session, creds: Credentials, account_email: Optional[str] = None) -> OAuthToken:
    """Encrypt and store Gmail OAuth 2.0 credentials at rest."""
    user = get_or_create_default_user(db)
    payload = {
        "token": creds.token,
        "refresh_token": creds.refresh_token,
        "token_uri": creds.token_uri,
        "client_id": creds.client_id,
        "client_secret": creds.client_secret,
        "scopes": list(creds.scopes or []),
    }
    encrypted = encrypt_secret(json.dumps(payload))
    expires_at = None
    if creds.expiry:
        expires_at = (
            creds.expiry.replace(tzinfo=timezone.utc)
            if creds.expiry.tzinfo is None
            else creds.expiry.astimezone(timezone.utc)
        )

    existing = (
        db.query(OAuthToken)
        .filter(OAuthToken.user_id == user.id, OAuthToken.provider == "gmail")
        .first()
    )
    if existing:
        existing.encrypted_token_payload = encrypted
        existing.scopes = payload["scopes"]
        existing.expires_at = expires_at
        if account_email:
            existing.account_email = account_email
        db.commit()
        db.refresh(existing)
        return existing

    token_row = OAuthToken(
        user_id=user.id,
        provider="gmail",
        account_email=account_email,
        encrypted_token_payload=encrypted,
        scopes=payload["scopes"],
        expires_at=expires_at,
    )
    db.add(token_row)
    db.commit()
    db.refresh(token_row)
    return token_row


def exchange_gmail_code(db: Session, code: str, state: Optional[str] = None) -> OAuthToken:
    """Validate OAuth state, exchange authorization code, and persist encrypted tokens."""
    if state and _PENDING_OAUTH_STATES and state not in _PENDING_OAUTH_STATES:
        raise ValueError("Invalid or expired OAuth state parameter.")
    if state:
        _PENDING_OAUTH_STATES.discard(state)

    settings = get_settings()
    secrets_path = _resolve_client_secrets_path()
    if not secrets_path.exists():
        raise GmailCredentialsMissingError(f"Gmail OAuth secrets file missing: {secrets_path}")

    flow = Flow.from_client_secrets_file(
        str(secrets_path),
        scopes=settings.gmail_scope_list,
        redirect_uri=settings.gmail_redirect_uri,
    )
    flow.fetch_token(code=code)
    creds = flow.credentials
    return save_gmail_credentials(db, creds)


def load_gmail_credentials(db: Session, auto_refresh: bool = True) -> Optional[Credentials]:
    """Load and optionally refresh encrypted Gmail OAuth credentials."""
    user = get_or_create_default_user(db)
    token_row = (
        db.query(OAuthToken)
        .filter(OAuthToken.user_id == user.id, OAuthToken.provider == "gmail")
        .first()
    )
    if token_row is None:
        return None

    data = json.loads(decrypt_secret(token_row.encrypted_token_payload))
    creds = Credentials(
        token=data.get("token"),
        refresh_token=data.get("refresh_token"),
        token_uri=data.get("token_uri") or "https://oauth2.googleapis.com/token",
        client_id=data.get("client_id"),
        client_secret=data.get("client_secret"),
        scopes=data.get("scopes"),
    )
    if token_row.expires_at:
        creds.expiry = token_row.expires_at.replace(tzinfo=None)

    if auto_refresh and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            save_gmail_credentials(db, creds, account_email=token_row.account_email)
        except Exception as exc:
            logger.error("Failed to refresh Gmail OAuth token: %s", exc)
            raise
    return creds


def disconnect_gmail(db: Session) -> bool:
    """Delete stored Gmail OAuth tokens."""
    user = get_or_create_default_user(db)
    deleted = (
        db.query(OAuthToken)
        .filter(OAuthToken.user_id == user.id, OAuthToken.provider == "gmail")
        .delete()
    )
    db.commit()
    return deleted > 0
