"""Async Token Bucket rate limiter and Circuit Breaker (CLOSED / OPEN / HALF_OPEN)."""

from __future__ import annotations

import asyncio
import time
from enum import Enum
from typing import Callable


class CircuitState(str, Enum):
    """Finite state machine states for a provider Circuit Breaker."""

    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class TokenBucketRateLimiter:
    """Async token bucket rate limiter for bounding outbound provider RPS."""

    def __init__(
        self,
        rate_per_second: float,
        capacity: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if rate_per_second <= 0:
            raise ValueError("rate_per_second must be positive")
        self.rate_per_second = float(rate_per_second)
        self.capacity = float(capacity if capacity is not None else max(1.0, rate_per_second))
        self._tokens = self.capacity
        self._clock = clock
        self._last_refill = self._clock()
        self._lock = asyncio.Lock()

    def _refill(self) -> None:
        now = self._clock()
        elapsed = max(0.0, now - self._last_refill)
        self._tokens = min(self.capacity, self._tokens + elapsed * self.rate_per_second)
        self._last_refill = now

    async def acquire(self, tokens: float = 1.0) -> None:
        """Wait until `tokens` are available and consume them."""
        if tokens > self.capacity:
            raise ValueError("Requested tokens exceed bucket capacity")
        while True:
            async with self._lock:
                self._refill()
                if self._tokens >= tokens:
                    self._tokens -= tokens
                    return
                wait_seconds = (tokens - self._tokens) / self.rate_per_second
            await asyncio.sleep(wait_seconds)


class CircuitBreaker:
    """Resilience circuit breaker protecting downstream API calls.

    - CLOSED: requests flow normally; consecutive failures are counted.
    - OPEN: requests are rejected immediately until `recovery_timeout_seconds` elapses.
    - HALF_OPEN: allows a probe request; success resets to CLOSED, failure re-opens.
    """

    def __init__(
        self,
        failure_threshold: int = 3,
        recovery_timeout_seconds: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be >= 1")
        self.failure_threshold = failure_threshold
        self.recovery_timeout_seconds = recovery_timeout_seconds
        self._clock = clock
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._opened_at: float | None = None

    @property
    def state(self) -> CircuitState:
        """Return current circuit state, transitioning OPEN -> HALF_OPEN after recovery timeout."""
        if self._state == CircuitState.OPEN and self._opened_at is not None:
            if (self._clock() - self._opened_at) >= self.recovery_timeout_seconds:
                self._state = CircuitState.HALF_OPEN
        return self._state

    def allow_request(self) -> bool:
        """Return True if a request is permitted in the current state."""
        return self.state in (CircuitState.CLOSED, CircuitState.HALF_OPEN)

    def record_success(self) -> None:
        """Record a successful call and reset the breaker to CLOSED."""
        self._failure_count = 0
        self._opened_at = None
        self._state = CircuitState.CLOSED

    def record_failure(self) -> None:
        """Record a failed call; trip to OPEN once `failure_threshold` is reached."""
        self._failure_count += 1
        if self._state == CircuitState.HALF_OPEN or self._failure_count >= self.failure_threshold:
            self._state = CircuitState.OPEN
            self._opened_at = self._clock()
