"""Health check endpoints."""

from datetime import datetime, timezone
from fastapi import APIRouter
import httpx

from app.core.config import get_settings
from app.core.redis_client import RedisCoordinator
from app.db.session import check_db_health
from app.schemas import HealthStatusResponse

router = APIRouter(tags=["health"])


async def check_ollama_health(base_url: str, enabled: bool) -> bool:
    if not enabled:
        return False
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get(f"{base_url.rstrip('/')}/api/tags")
            return resp.status_code == 200
    except Exception:
        return False


@router.get("/health", response_model=HealthStatusResponse)
async def health_check() -> HealthStatusResponse:
    """Report application, DB, Redis, and Ollama health."""
    settings = get_settings()
    db_ok = check_db_health()
    redis_ok = RedisCoordinator().is_connected()
    ollama_ok = await check_ollama_health(settings.ollama_base_url, settings.ollama_enabled)
    return HealthStatusResponse(
        status="ok" if db_ok else "degraded",
        app_name=settings.app_name,
        environment=settings.app_env,
        database_connected=db_ok,
        redis_connected=redis_ok,
        ollama_reachable=ollama_ok,
        timestamp=datetime.now(timezone.utc),
    )
