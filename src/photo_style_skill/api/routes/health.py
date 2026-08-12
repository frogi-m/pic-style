from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response, status

from photo_style_skill.api.dependencies import AppContainer, get_container

logger = logging.getLogger(__name__)
router = APIRouter(tags=["operations"])


@router.get("/health/live")
def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready")
def ready(
    response: Response,
    container: Annotated[AppContainer, Depends(get_container)],
) -> dict[str, Any]:
    checks: dict[str, bool] = {}
    for name, check in (
        ("database", container.repository.ping),
        ("queue", container.queue.ping),
        ("storage", container.store.ping),
        ("moderation", container.moderation.health),
    ):
        try:
            checks[name] = bool(check())
        except Exception:
            logger.error("readiness dependency failed", extra={"stage": name})
            checks[name] = False
    healthy = all(checks.values())
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ready" if healthy else "not_ready", "checks": checks}


@router.get("/health/provider")
def provider_health(
    container: Annotated[AppContainer, Depends(get_container)],
) -> dict[str, Any]:
    return container.provider.health()


@router.get("/metrics")
def metrics(container: Annotated[AppContainer, Depends(get_container)]) -> Response:
    return Response(container.metrics.render(), media_type="text/plain; version=0.0.4")
