from __future__ import annotations

import hashlib
import math
import threading
import time
from dataclasses import dataclass
from typing import Any, Protocol

from redis.exceptions import RedisError


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int


class RateLimiter(Protocol):
    def check(self, tenant_id: str) -> RateLimitDecision | None: ...

    def close(self) -> None: ...


class RateLimiterUnavailable(RuntimeError):
    pass


class DisabledRateLimiter:
    def check(self, tenant_id: str) -> None:
        del tenant_id
        return None

    def close(self) -> None:
        return None


class InMemoryFixedWindowRateLimiter:
    def __init__(self, limit: int, *, window_seconds: int = 60) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, int], int] = {}

    def check(self, tenant_id: str) -> RateLimitDecision:
        now = time.time()
        bucket = int(now // self.window_seconds)
        key = (self._scope(tenant_id), bucket)
        with self._lock:
            count = self._buckets.get(key, 0) + 1
            self._buckets[key] = count
            if len(self._buckets) > 4096:
                self._buckets = {
                    item_key: value
                    for item_key, value in self._buckets.items()
                    if item_key[1] >= bucket - 1
                }
        return self._decision(count, now)

    def close(self) -> None:
        with self._lock:
            self._buckets.clear()

    def _decision(self, count: int, now: float) -> RateLimitDecision:
        retry_after = max(1, math.ceil(self.window_seconds - now % self.window_seconds))
        return RateLimitDecision(
            allowed=count <= self.limit,
            limit=self.limit,
            remaining=max(0, self.limit - count),
            retry_after_seconds=retry_after,
        )

    @staticmethod
    def _scope(tenant_id: str) -> str:
        return hashlib.sha256(tenant_id.encode()).hexdigest()[:32]


class RedisFixedWindowRateLimiter(InMemoryFixedWindowRateLimiter):
    _SCRIPT = """
local current = redis.call('INCR', KEYS[1])
if current == 1 then
  redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return current
"""

    def __init__(self, redis_url: str, limit: int, *, window_seconds: int = 60) -> None:
        super().__init__(limit, window_seconds=window_seconds)
        from redis import Redis

        self._client: Any = Redis.from_url(redis_url, decode_responses=True)

    def check(self, tenant_id: str) -> RateLimitDecision:
        now = time.time()
        bucket = int(now // self.window_seconds)
        key = f"photo-style:rate:v1:{self._scope(tenant_id)}:{bucket}"
        try:
            count = int(self._client.eval(self._SCRIPT, 1, key, self.window_seconds + 1))
        except RedisError as exc:
            raise RateLimiterUnavailable("The Redis rate limiter is unavailable.") from exc
        return self._decision(count, now)

    def close(self) -> None:
        self._client.close()


def build_rate_limiter(
    *,
    backend: str,
    requests_per_minute: int,
    redis_url: str,
) -> RateLimiter:
    if requests_per_minute <= 0:
        return DisabledRateLimiter()
    if backend == "redis":
        return RedisFixedWindowRateLimiter(redis_url, requests_per_minute)
    return InMemoryFixedWindowRateLimiter(requests_per_minute)
