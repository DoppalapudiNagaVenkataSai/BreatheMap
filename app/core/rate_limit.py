"""Sliding window rate limiters (in-memory per-instance and store-ready)."""

import time
from collections import defaultdict

from app.core.errors import RateLimitedError


class InMemorySlidingWindowLimiter:
    """In-memory sliding window rate limiter."""

    def __init__(self) -> None:
        self._history: dict[str, list[float]] = defaultdict(list)

    def check_and_record(self, key: str, max_requests: int, window_seconds: int) -> None:
        """Check if request within window exceeds max_requests; raises RateLimitedError if so."""
        now = time.monotonic()
        cutoff = now - window_seconds

        if len(self._history) > 1000:
            stale = [k for k, vals in self._history.items() if not vals or vals[-1] <= cutoff]
            for stale_key in stale:
                self._history.pop(stale_key, None)

        timestamps = [ts for ts in self._history[key] if ts > cutoff]
        if len(timestamps) >= max_requests:
            self._history[key] = timestamps
            raise RateLimitedError()

        timestamps.append(now)
        self._history[key] = timestamps

    def reset(self) -> None:
        """Reset history."""
        self._history.clear()


limiter = InMemorySlidingWindowLimiter()
