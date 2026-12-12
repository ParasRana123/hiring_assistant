"""Notification dispatcher with strict ACCEPT gating, duplicate prevention, and exponential backoff."""

import asyncio
import logging
from typing import Optional, Sequence
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.redis_client import RedisCoordinator
from app.core.security import decrypt_secret
from app.db.base import utcnow
from app.integrations.gmail.oauth import get_or_create_default_user
from app.integrations.gmail.reader import get_gmail_client
from app.integrations.telegram import TelegramBotClient
from app.models.entities import JobOpportunity, NotificationHistory, User
from app.models.enums import (
    EligibilityDecision,
    NotificationChannel,
    NotificationStatus,
)
from app.services.notifications.templates import format_opportunity_alert

logger = logging.getLogger(__name__)


def _resolve_telegram_config(db: Session) -> tuple[bool, str, str]:
    settings = get_settings()
    user: User = get_or_create_default_user(db)

    token = ""
    if user.telegram_bot_token_enc:
        try:
            token = decrypt_secret(user.telegram_bot_token_enc)
        except Exception:
            token = ""
    if not token:
        token = settings.telegram_bot_token

    chat_id = user.telegram_chat_id or settings.telegram_chat_id
    enabled = bool((user.telegram_enabled or settings.telegram_enabled) and token and chat_id)
    return enabled, token, chat_id


def _resolve_email_config(db: Session) -> tuple[bool, str]:
    settings = get_settings()
    user = get_or_create_default_user(db)
    enabled = bool(user.email_notifications_enabled or settings.email_notifications_enabled)
    recipient = user.notification_email_to or settings.notification_email_to
    return enabled and bool(recipient), recipient or ""


async def dispatch_instant_notifications(
    db: Session,
    opportunity: JobOpportunity,
    *,
    retry_delays: Sequence[float] = (1.0, 2.0, 4.0),
    redis_coordinator: Optional[RedisCoordinator] = None,
) -> list[NotificationHistory]:
    """
    Send instant notifications ONLY for ACCEPT opportunities.
    Prevents duplicate notifications using DB unique idempotency_key + Redis lock.
    Retries failures with exponential backoff.
    """
    if opportunity.eligibility_decision != EligibilityDecision.ACCEPT.value:
        logger.debug(
            "Skipping notification for non-ACCEPT opportunity %s (decision=%s)",
            opportunity.id,
            opportunity.eligibility_decision,
            extra={"opportunity_id": opportunity.id, "decision": opportunity.eligibility_decision},
        )
        return []

    if opportunity.notification_sent_at is not None:
        return []

    coordinator = redis_coordinator or RedisCoordinator()
    subject, body = format_opportunity_alert(opportunity)
    records: list[NotificationHistory] = []

    tg_enabled, tg_token, tg_chat_id = _resolve_telegram_config(db)
    if tg_enabled:
        idem_key = f"notify:telegram:opp:{opportunity.id}"
        already_sent = db.query(NotificationHistory).filter(
            NotificationHistory.idempotency_key == idem_key,
            NotificationHistory.status == NotificationStatus.SENT.value,
        ).first()
        if already_sent is None and coordinator.acquire_idempotency_key(idem_key):
            hist = db.query(NotificationHistory).filter(NotificationHistory.idempotency_key == idem_key).first()
            if hist is None:
                hist = NotificationHistory(
                    opportunity_id=opportunity.id,
                    channel=NotificationChannel.TELEGRAM.value,
                    status=NotificationStatus.RETRYING.value,
                    idempotency_key=idem_key,
                    payload_preview=body,
                )
                db.add(hist)
                db.commit()
                db.refresh(hist)

            tg_client = TelegramBotClient(tg_token, tg_chat_id)
            last_error: Optional[str] = None
            sent_ok = False
            max_attempts = len(retry_delays) + 1
            for attempt in range(1, max_attempts + 1):
                hist.attempts = attempt
                try:
                    await tg_client.send_message(body)
                    sent_ok = True
                    break
                except Exception as exc:
                    last_error = str(exc)
                    logger.warning(
                        "Telegram attempt %s/%s failed for opportunity %s: %s",
                        attempt,
                        max_attempts,
                        opportunity.id,
                        exc,
                    )
                    if attempt <= len(retry_delays):
                        await asyncio.sleep(retry_delays[attempt - 1])

            if sent_ok:
                hist.status = NotificationStatus.SENT.value
                hist.last_error = None
                hist.sent_at = utcnow()
                opportunity.notification_sent_at = hist.sent_at
            else:
                hist.status = NotificationStatus.FAILED.value
                hist.last_error = last_error
            db.commit()
            db.refresh(hist)
            records.append(hist)

    email_enabled, email_to = _resolve_email_config(db)
    if email_enabled:
        idem_key = f"notify:email:opp:{opportunity.id}"
        already_sent = db.query(NotificationHistory).filter(
            NotificationHistory.idempotency_key == idem_key,
            NotificationHistory.status == NotificationStatus.SENT.value,
        ).first()
        if already_sent is None and coordinator.acquire_idempotency_key(idem_key):
            gmail_client = get_gmail_client(db)
            hist = NotificationHistory(
                opportunity_id=opportunity.id,
                channel=NotificationChannel.EMAIL.value,
                status=NotificationStatus.RETRYING.value,
                idempotency_key=idem_key,
                attempts=1,
                payload_preview=body,
            )
            db.add(hist)
            if gmail_client is None:
                hist.status = NotificationStatus.SKIPPED.value
                hist.last_error = "Gmail OAuth not connected."
            else:
                try:
                    gmail_client.send_email(email_to, subject, body)
                    hist.status = NotificationStatus.SENT.value
                    hist.sent_at = utcnow()
                    if opportunity.notification_sent_at is None:
                        opportunity.notification_sent_at = hist.sent_at
                except Exception as exc:
                    hist.status = NotificationStatus.FAILED.value
                    hist.last_error = str(exc)
            db.commit()
            db.refresh(hist)
            records.append(hist)

    return records
