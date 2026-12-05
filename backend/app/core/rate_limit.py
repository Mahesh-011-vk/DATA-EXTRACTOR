from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from typing import Any

try:
    import redis
except ImportError:  # pragma: no cover - optional in serverless deployments without Redis
    redis = None  # type: ignore[assignment]

from app.core.config import Settings
from app.core.exceptions import RateLimitExceededError


class SlidingWindowRateLimiter:
    """Sliding-window rate limiter backed by Redis with safe in-process fallback."""

    def __init__(self, redis_url: str | None = None) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._redis: Any = None
        if redis_url and redis is not None:
            try:
                self._redis = redis.Redis.from_url(
                    redis_url,
                    socket_connect_timeout=0.5,
                    socket_timeout=0.5,
                    decode_responses=True,
                )
            except Exception:
                self._redis = None

    def check(self, key: str, max_attempts: int, window_seconds: int) -> None:
        now = time.time()
        if self._redis is not None:
            try:
                rkey = f"rl:{key}"
                pipe = self._redis.pipeline()
                pipe.zremrangebyscore(rkey, 0, now - window_seconds)
                pipe.zcard(rkey)
                pipe.zadd(rkey, {f"{now:.6f}": now})
                pipe.expire(rkey, window_seconds)
                _, current_count, _, _ = pipe.execute()
                if int(current_count) >= max_attempts:
                    raise RateLimitExceededError()
                return
            except RateLimitExceededError:
                raise
            except Exception:
                # Fall back to in-memory limiter if Redis is unavailable during local tests.
                pass

        with self._lock:
            bucket = self._buckets[key]
            cutoff = now - window_seconds
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= max_attempts:
                raise RateLimitExceededError()
            bucket.append(now)

    def reset(self, key_prefix: str | None = None) -> None:
        with self._lock:
            if key_prefix is None:
                self._buckets.clear()
            else:
                for key in list(self._buckets.keys()):
                    if key.startswith(key_prefix):
                        del self._buckets[key]


_limiter_instance: SlidingWindowRateLimiter | None = None


def get_rate_limiter(settings: Settings) -> SlidingWindowRateLimiter:
    global _limiter_instance
    if _limiter_instance is None:
        redis_url = None if settings.app_env == "test" else settings.redis_url
        _limiter_instance = SlidingWindowRateLimiter(redis_url=redis_url)
    return _limiter_instance
