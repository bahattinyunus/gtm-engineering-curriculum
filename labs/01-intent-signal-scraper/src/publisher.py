"""Event bus publisher abstractions (In-Memory for offline tests/demos + Redis Streams for prod)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from .models import IntentSignalEvent


@runtime_checkable
class EventPublisher(Protocol):
    """Protocol for publishing intent signal events to a downstream stream or queue."""

    async def publish(self, event: IntentSignalEvent) -> str:
        """Publish `event` and return the broker-assigned message ID."""
        ...


class InMemoryStreamPublisher:
    """In-memory event stream with idempotency tracking for tests and local demos."""

    def __init__(self, stream_name: str = "gtm:intent_signals") -> None:
        self.stream_name = stream_name
        self.events: list[IntentSignalEvent] = []
        self._seen_keys: set[str] = set()
        self._seq: int = 0

    async def publish(self, event: IntentSignalEvent) -> str:
        self._seq += 1
        msg_id = f"{self._seq}-0"
        if event.idempotency_key not in self._seen_keys:
            self._seen_keys.add(event.idempotency_key)
            self.events.append(event)
        return msg_id

    def clear(self) -> None:
        self.events.clear()
        self._seen_keys.clear()
        self._seq = 0


class RedisStreamPublisher:
    """Production publisher writing events to a Redis Stream via `XADD`.

    Accepts any async Redis client implementing `xadd(name, fields, maxlen=...)`
    or creates one lazily from `redis_url` using `redis.asyncio`.
    """

    def __init__(
        self,
        redis_url: str = "redis://localhost:6379/0",
        stream_name: str = "gtm:intent_signals",
        maxlen: int = 10_000,
        client: object | None = None,
    ) -> None:
        self.redis_url = redis_url
        self.stream_name = stream_name
        self.maxlen = maxlen
        self._client = client

    def _get_client(self):
        if self._client is not None:
            return self._client
        try:
            import redis.asyncio as aioredis  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError("`redis` package is required for RedisStreamPublisher.") from exc
        self._client = aioredis.from_url(self.redis_url, decode_responses=True)
        return self._client

    async def publish(self, event: IntentSignalEvent) -> str:
        client = self._get_client()
        payload = event.to_stream_payload()
        msg_id = await client.xadd(
            self.stream_name,
            payload,
            maxlen=self.maxlen,
            approximate=True,
        )
        return str(msg_id)
