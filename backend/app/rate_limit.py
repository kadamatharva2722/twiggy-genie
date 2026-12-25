import math
import time
from collections import defaultdict, deque

from app.errors import AppError, ErrorCode


class SlidingWindowRateLimiter:
    """In-memory per-key sliding-window rate limiter (60-second window).

    Note: on serverless platforms (e.g. Vercel), this state is per instance —
    it resets on cold starts and is not shared across concurrent instances.
    Use a shared store (such as Redis/Upstash) for global enforcement.
    """

    def __init__(self, window_seconds: float = 60.0) -> None:
        self._window = window_seconds
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def check(self, scope: str, key: str, limit: int) -> None:
        now = time.monotonic()
        bucket_key = f"{scope}:{key}"
        bucket = self._events[bucket_key]
        cutoff = now - self._window
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            retry_after = max(1, math.ceil(self._window - (now - bucket[0])))
            raise AppError(
                ErrorCode.RATE_LIMITED,
                "Too many requests. Please try again later.",
                status_code=429,
                headers={"Retry-After": str(retry_after)},
            )
        bucket.append(now)

    def reset(self) -> None:
        self._events.clear()


rate_limiter = SlidingWindowRateLimiter(window_seconds=60.0)
