"""Operator settings & notification test endpoints."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.security import encrypt_secret
from app.db.session import get_db
from app.integrations.gmail.oauth import get_or_create_default_user
from app.integrations.telegram import TelegramBotClient, TelegramDeliveryError
from app.models.entities import OAuthToken
from app.schemas import SettingsOut, SettingsUpdateRequest
from app.services.notifications.dispatcher import _resolve_telegram_config

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])


def _build_settings_out(db: Session) -> SettingsOut:
    user = get_or_create_default_user(db)
    tg_enabled, tg_token, tg_chat = _resolve_telegram_config(db)
    gmail_tok = db.query(OAuthToken).filter(OAuthToken.user_id == user.id, OAuthToken.provider == "gmail").first()
    return SettingsOut(
        telegram_configured=bool(tg_token and tg_chat),
        telegram_chat_id=tg_chat or None,
        telegram_enabled=tg_enabled,
        gmail_connected=gmail_tok is not None,
        gmail_account_email=gmail_tok.account_email if gmail_tok else None,
        email_notifications_enabled=user.email_notifications_enabled,
        notification_email_to=user.notification_email_to,
        preferred_locations=user.preferred_locations or [],
        preferred_batches=user.preferred_batches or [],
        preferred_technologies=user.preferred_technologies or [],
        ats_poll_interval_seconds=user.ats_poll_interval_seconds,
        career_poll_interval_seconds=user.career_poll_interval_seconds,
        gmail_poll_interval_seconds=user.gmail_poll_interval_seconds,
    )


@router.get("", response_model=SettingsOut)
def get_settings_route(db: Session = Depends(get_db)) -> SettingsOut:
    return _build_settings_out(db)


@router.put("", response_model=SettingsOut)
def update_settings_route(req: SettingsUpdateRequest, db: Session = Depends(get_db)) -> SettingsOut:
    user = get_or_create_default_user(db)
    if req.telegram_bot_token is not None and req.telegram_bot_token.strip():
        user.telegram_bot_token_enc = encrypt_secret(req.telegram_bot_token.strip())
    if req.telegram_chat_id is not None:
        user.telegram_chat_id = req.telegram_chat_id.strip() or None
    if req.telegram_enabled is not None:
        user.telegram_enabled = req.telegram_enabled
    if req.email_notifications_enabled is not None:
        user.email_notifications_enabled = req.email_notifications_enabled
    if req.notification_email_to is not None:
        user.notification_email_to = req.notification_email_to.strip() or None
    if req.preferred_locations is not None:
        user.preferred_locations = req.preferred_locations
    if req.preferred_batches is not None:
        user.preferred_batches = req.preferred_batches
    if req.preferred_technologies is not None:
        user.preferred_technologies = req.preferred_technologies
    if req.ats_poll_interval_seconds is not None:
        user.ats_poll_interval_seconds = req.ats_poll_interval_seconds
    if req.career_poll_interval_seconds is not None:
        user.career_poll_interval_seconds = req.career_poll_interval_seconds
    if req.gmail_poll_interval_seconds is not None:
        user.gmail_poll_interval_seconds = req.gmail_poll_interval_seconds

    db.commit()
    return _build_settings_out(db)


@router.post("/test-telegram")
async def test_telegram_notification(db: Session = Depends(get_db)):
    _, token, chat_id = _resolve_telegram_config(db)
    if not token or not chat_id:
        raise HTTPException(status_code=400, detail="Telegram Bot Token and Chat ID must be configured first.")
    client = TelegramBotClient(token, chat_id)
    try:
        res = await client.send_message(
            "Hiring Radar test alert: Telegram instant notifications are connected and working!"
        )
        return {"ok": True, "result": res}
    except TelegramDeliveryError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
