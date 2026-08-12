from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import fakeredis
import pytest

from photo_style_skill.infrastructure.security.access import (
    InMemoryFixedWindowRateLimiter,
    RedisFixedWindowRateLimiter,
)


def test_in_memory_limit_is_exact_under_concurrency() -> None:
    limiter = InMemoryFixedWindowRateLimiter(25, window_seconds=3600)

    with ThreadPoolExecutor(max_workers=16) as pool:
        decisions = list(pool.map(limiter.check, ["same-tenant"] * 100))

    assert sum(decision.allowed for decision in decisions) == 25
    assert sum(not decision.allowed for decision in decisions) == 75


def test_redis_limit_is_shared_across_limiter_instances(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = fakeredis.FakeServer()

    class RedisFactory:
        @staticmethod
        def from_url(_url: str, **_kwargs: object) -> fakeredis.FakeRedis:
            return fakeredis.FakeRedis(server=server, decode_responses=True)

    monkeypatch.setitem(sys.modules, "redis", SimpleNamespace(Redis=RedisFactory))
    first = RedisFixedWindowRateLimiter("redis://unused/0", 2, window_seconds=3600)
    second = RedisFixedWindowRateLimiter("redis://unused/0", 2, window_seconds=3600)

    assert first.check("shared-tenant").allowed is True
    assert second.check("shared-tenant").allowed is True
    assert first.check("shared-tenant").allowed is False

    first.close()
    second.close()
