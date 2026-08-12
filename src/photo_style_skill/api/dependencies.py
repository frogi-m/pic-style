from __future__ import annotations

import hmac
from dataclasses import dataclass
from typing import cast

from fastapi import Header, Request, Response

from photo_style_skill.application.service import PhotoStyleService
from photo_style_skill.config import Settings
from photo_style_skill.domain.enums import ErrorCode
from photo_style_skill.domain.errors import SkillError
from photo_style_skill.domain.jobs import JobRepository
from photo_style_skill.domain.provider import StyleTransferProvider
from photo_style_skill.infrastructure.moderation.base import ModerationService
from photo_style_skill.infrastructure.observability.metrics import Metrics
from photo_style_skill.infrastructure.queue.base import JobQueue
from photo_style_skill.infrastructure.security.access import RateLimiter, RateLimiterUnavailable
from photo_style_skill.infrastructure.storage.base import AssetStore


@dataclass(slots=True)
class AppContainer:
    settings: Settings
    repository: JobRepository
    store: AssetStore
    queue: JobQueue
    provider: StyleTransferProvider
    moderation: ModerationService
    metrics: Metrics
    rate_limiter: RateLimiter
    service: PhotoStyleService

    def close(self) -> None:
        self.queue.close()
        self.provider.close()
        self.repository.close()
        self.rate_limiter.close()


def get_container(request: Request) -> AppContainer:
    return cast(AppContainer, request.app.state.container)


def get_tenant_id(x_tenant_id: str = Header(default="local", max_length=128)) -> str:
    value = x_tenant_id.strip()
    if not value or any(ord(char) < 33 for char in value):
        return "local"
    return value


def require_agent_access(
    request: Request,
    response: Response,
    x_tenant_id: str = Header(default="local", alias="X-Tenant-ID", max_length=128),
    x_api_key: str | None = Header(default=None, alias="X-API-Key", max_length=512),
) -> str:
    container = get_container(request)
    expected = container.settings.api_key
    if expected is not None and (
        x_api_key is None
        or not hmac.compare_digest(x_api_key, expected.get_secret_value())
    ):
        container.metrics.authentication_failures.inc()
        raise SkillError(
            ErrorCode.AUTHENTICATION_FAILED,
            "The API key is missing or invalid.",
            headers={"WWW-Authenticate": "ApiKey"},
        )
    tenant_id = get_tenant_id(x_tenant_id)
    try:
        decision = container.rate_limiter.check(tenant_id)
    except RateLimiterUnavailable as exc:
        raise SkillError(
            ErrorCode.PROVIDER_UNAVAILABLE,
            "The API request guard is temporarily unavailable.",
            retryable=True,
        ) from exc
    if decision is None:
        return tenant_id
    response.headers["X-RateLimit-Limit"] = str(decision.limit)
    response.headers["X-RateLimit-Remaining"] = str(decision.remaining)
    if not decision.allowed:
        container.metrics.rate_limit_rejections.inc()
        raise SkillError(
            ErrorCode.RATE_LIMITED,
            "The tenant request rate limit was exceeded.",
            retryable=True,
            headers={
                "Retry-After": str(decision.retry_after_seconds),
                "X-RateLimit-Limit": str(decision.limit),
                "X-RateLimit-Remaining": "0",
            },
        )
    return tenant_id
