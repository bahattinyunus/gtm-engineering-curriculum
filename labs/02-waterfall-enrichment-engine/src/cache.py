"""TTL cache implementations (in-memory TTLCache + RedisCacheAdapter)."""

from __future__ import annotations

import json
import time
from typing import Any, Callable, Protocol, runtime_checkable


@runtime_checkable
class CacheBackend(Protocol):
    """Async cache interface for enrichment results."""

    async def get(self, key: str) -> dict[str, Any] | None:
        ...

    async def set(self, key: str, value: dict[str, Any], ttl_seconds: float | None = None) -> None:
        ...


class TTLCache:
    """In-memory key-value cache with per-entry TTL expiration."""

    def __init__(
        self,
        default_ttl_seconds: float = 3600.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.default_ttl_seconds = default_ttl_seconds
        self._clock = clock
        self._store: dict[str, tuple[float, dict[str, Any]]] = {}

    async def get(self, key: str) -> dict[str, Any] | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if self._clock() >= expires_at:
            self._store.pop(key, None)
            return None
        return dict(value)

    async def set(self, key: str, value: dict[str, Any], ttl_seconds: float | None = None) -> None:
        ttl = self.default_ttl_seconds if ttl_seconds is None else ttl_seconds
        if ttl <= 0:
            self._store.pop(key, None)
            return
        self._store[key] = (self._clock() + ttl, dict(value))

    def clear(self) -> None:
        self._store.clear()

    def __len__(self) -> int:
        return len(self._store)


class RedisCacheAdapter:
    """Production async Redis cache adapter storing JSON-serialized records with TTL."""

    def __init__(
        self,
        redis_url: str = "redis://localhost:6379/0",
        default_ttl_seconds: int = 86_400,
        key_prefix: str = "gtm:enrich:",
        client: object | None = None,
    ) -> None:
        self.redis_url = redis_url
        self.default_ttl_seconds = default_ttl_seconds
        self.key_prefix = key_prefix
        self._client = client

    def _get_client(self):
        if self._client is not None:
            return self._client
        try:
            import redis.asyncio as aioredis  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError("`redis` package is required for RedisCacheAdapter.") from exc
        self._client = aioredis.from_url(self.redis_url, decode_responses=True)
        return self._client

    async def get(self, key: str) -> dict[str, Any] | None:
        client = self._get_client()
        raw = await client.get(f"{self.key_prefix}{key}")
        if raw is None:
            return None
        return json.loads(raw)

    async def set(self, key: str, value: dict[str, Any], ttl_seconds: float | None = None) -> None:
        client = self._get_client()
        ttl = int(self.default_ttl_seconds if ttl_seconds is None else ttl_seconds)
        await client.set(f"{self.key_prefix}{key}", json.dumps(value), ex=ttl)
