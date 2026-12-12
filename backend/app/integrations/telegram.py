"""Official Telegram Bot API async client."""

import logging
from typing import Any, Optional
import httpx

logger = logging.getLogger(__name__)


class TelegramDeliveryError(RuntimeError):
    """Raised when Telegram Bot API fails to deliver a message."""


class TelegramBotClient:
    """Async client for Telegram Bot API sendMessage."""

    def __init__(self, bot_token: str, chat_id: str, timeout_seconds: float = 10.0) -> None:
        self.bot_token = bot_token.strip()
        self.chat_id = str(chat_id).strip()
        self.timeout_seconds = timeout_seconds

    @property
    def api_base(self) -> str:
        return f"https://api.telegram.org/bot{self.bot_token}"

    async def send_message(self, text: str, disable_web_page_preview: bool = False) -> dict[str, Any]:
        """Send a plain-text or formatted alert via Telegram Bot API."""
        if not self.bot_token or not self.chat_id:
            raise TelegramDeliveryError("Telegram bot token or chat ID is not configured.")

        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "disable_web_page_preview": disable_web_page_preview,
        }
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(f"{self.api_base}/sendMessage", json=payload)
            if resp.status_code >= 400:
                raise TelegramDeliveryError(f"Telegram HTTP {resp.status_code}: {resp.text[:300]}")
            data = resp.json()
            if not data.get("ok"):
                raise TelegramDeliveryError(f"Telegram API error: {data}")
            return data
