"""Optional Official LinkedIn API adapter (active only with approved partner credentials)."""

import logging
from typing import Any, List, Optional
import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class OfficialLinkedInClient:
    """
    Adapter for officially authorized LinkedIn REST APIs.
    Requires an approved OAuth access token configured via LINKEDIN_OFFICIAL_ACCESS_TOKEN.
    Does NOT use session cookies or undocumented endpoints.
    """

    BASE_URL = "https://api.linkedin.com/rest"

    def __init__(self, access_token: Optional[str] = None) -> None:
        settings = get_settings()
        self.access_token = (access_token or settings.linkedin_official_access_token).strip()

    @property
    def is_configured(self) -> bool:
        return bool(self.access_token)

    async def fetch_authorized_posts(self, author_urn: str, count: int = 20) -> List[dict[str, Any]]:
        """Fetch posts via official LinkedIn Posts API when partner token is configured."""
        if not self.is_configured:
            return []
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "LinkedIn-Version": "202401",
            "X-Restli-Protocol-Version": "2.0.0",
        }
        params = {"q": "author", "author": author_urn, "count": count}
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(f"{self.BASE_URL}/posts", headers=headers, params=params)
            resp.raise_for_status()
            return list((resp.json() or {}).get("elements") or [])
