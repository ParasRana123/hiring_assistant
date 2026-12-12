"""Redis helper with graceful fallback when local Redis is unavailable."""

import logging
from typing import Optional
import redis

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class RedisCoordinator:
    """Provides distributed locking / idempotency keys via Redis with in-memory fallback."""

    def __init__(self, redis_url: Optional[str] = None) -> None:
        settings = get_settings()
        self.redis_url = redis_url or settings.redis_url
        self._client: Optional[redis.Redis] = None
        self._memory_fallback: set[str] = set()

    def _get_client(self) -> Optional[redis.Redis]:
        if self._client is not None:
            return self._client
        try:
            client = redis.Redis.from_url(self.redis_url, decode_responses=True, socket_connect_timeout=1.5)
            client.ping()
            self._client = client
            return self._client
        except Exception as exc:
            logger.debug("Redis unavailable (%s); using in-memory lock fallback.", exc)
            return None

    def is_connected(self) -> bool:
        """Return True if Redis responds to PING."""
        try:
            client = redis.Redis.from_url(self.redis_url, decode_responses=True, socket_connect_timeout=1.5)
            return bool(client.ping())
        except Exception:
            return False

    def acquire_idempotency_key(self, key: str, ttl_seconds: int = 86400) -> bool:
        """Return True if key was newly acquired, False if already present."""
        client = self._get_client()
        if client is not None:
            try:
                return bool(client.set(key, "1", nx=True, ex=ttl_seconds))
            except Exception as exc:
                logger.warning("Redis set failed (%s); falling back to memory.", exc)
        if key in self._memory_fallback:
            return False
        self._memory_fallback.add(key)
        return True
