"""Apollo.io API client with graceful Free-plan capability detection."""

from dataclasses import dataclass
import logging
from typing import Any, List, Optional
import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class ApolloPlanLimitationError(RuntimeError):
    """Raised when an Apollo endpoint is blocked on the current API plan (e.g., 403 API_INACCESSIBLE)."""


@dataclass
class ApolloOrganizationInfo:
    name: Optional[str]
    website_url: Optional[str]
    primary_domain: Optional[str]
    linkedin_url: Optional[str]


class ApolloClient:
    """Client for official Apollo.io REST API."""

    BASE_URL = "https://api.apollo.io/api/v1"

    def __init__(self, api_key: Optional[str] = None, timeout_seconds: float = 12.0) -> None:
        settings = get_settings()
        self.api_key = (api_key or settings.apollo_api_key).strip()
        self.timeout_seconds = timeout_seconds

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key)

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Cache-Control": "no-cache",
            "X-Api-Key": self.api_key,
        }

    async def enrich_organization(self, domain: str) -> Optional[ApolloOrganizationInfo]:
        """Enrich organization metadata (website_url, linkedin_url) — supported on Apollo Free plan."""
        if not self.is_configured or not domain:
            return None
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.get(
                f"{self.BASE_URL}/organizations/enrich",
                params={"domain": domain},
                headers=self._headers,
            )
            if resp.status_code == 403:
                raise ApolloPlanLimitationError(resp.text[:300])
            if resp.status_code >= 400:
                return None
            org = (resp.json() or {}).get("organization") or {}
            if not org:
                return None
            return ApolloOrganizationInfo(
                name=org.get("name"),
                website_url=org.get("website_url"),
                primary_domain=org.get("primary_domain"),
                linkedin_url=org.get("linkedin_url"),
            )

    async def search_hr_people(
        self,
        *,
        organization_name: Optional[str] = None,
        domain: Optional[str] = None,
        limit: int = 5,
    ) -> List[dict[str, Any]]:
        """
        Search HR / Talent / Recruiter contacts via Apollo People Search.
        NOTE: Apollo blocks mixed_people/api_search on Free plans (403 API_INACCESSIBLE);
        raises ApolloPlanLimitationError cleanly when plan does not include People Search.
        """
        if not self.is_configured:
            return []
        payload: dict[str, Any] = {
            "person_titles": ["HR", "Recruiter", "Talent Acquisition", "People Operations", "Campus Recruiter"],
            "per_page": limit,
        }
        if domain:
            payload["q_organization_domains_list"] = [domain]
        elif organization_name:
            payload["q_organization_name"] = organization_name

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(
                f"{self.BASE_URL}/mixed_people/api_search",
                json=payload,
                headers=self._headers,
            )
            if resp.status_code == 403:
                raise ApolloPlanLimitationError(
                    "Apollo People Search (mixed_people/api_search) is blocked on the Free plan (HTTP 403 API_INACCESSIBLE)."
                )
            resp.raise_for_status()
            return list((resp.json() or {}).get("people") or [])
