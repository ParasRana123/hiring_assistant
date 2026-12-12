"""Security utilities for encrypting OAuth tokens at rest and sanitizing untrusted input."""

import base64
import hashlib
import re
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


def _build_fernet() -> Fernet:
    """Derive a valid Fernet key from configuration."""
    settings = get_settings()
    if settings.token_encryption_key:
        raw = settings.token_encryption_key.encode("utf-8")
        try:
            return Fernet(raw)
        except Exception:
            digest = hashlib.sha256(raw).digest()
            return Fernet(base64.urlsafe_b64encode(digest))
    digest = hashlib.sha256(settings.secret_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: str) -> str:
    """Encrypt sensitive credentials (e.g., OAuth tokens) for database storage."""
    if not plaintext:
        return ""
    fernet = _build_fernet()
    return fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    """Decrypt sensitive credentials stored in database."""
    if not ciphertext:
        return ""
    fernet = _build_fernet()
    try:
        return fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Failed to decrypt stored token; check SECRET_KEY / TOKEN_ENCRYPTION_KEY.") from exc


def sanitize_untrusted_text(text: str, max_length: int = 12000) -> str:
    """Strip control characters and bound untrusted email/post text before LLM or DB usage."""
    if not text:
        return ""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_length]
