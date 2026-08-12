from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from photo_style_skill.api.dependencies import AppContainer
from photo_style_skill.api.errors import install_error_handlers
from photo_style_skill.api.middleware import install_observability_middleware
from photo_style_skill.api.routes import assets, health, jobs
from photo_style_skill.application.assets import AssetResolver
from photo_style_skill.application.execute_job import JobExecutor
from photo_style_skill.application.routing import build_provider
from photo_style_skill.application.service import PhotoStyleService
from photo_style_skill.config import Settings, get_settings
from photo_style_skill.infrastructure.database.repository import SqlAlchemyJobRepository
from photo_style_skill.infrastructure.moderation.base import (
    AllowAllModerationService,
    ModerationService,
)
from photo_style_skill.infrastructure.moderation.external import ExternalModerationService
from photo_style_skill.infrastructure.observability import Metrics, configure_logging
from photo_style_skill.infrastructure.queue.base import JobQueue
from photo_style_skill.infrastructure.queue.celery_queue import CeleryJobQueue
from photo_style_skill.infrastructure.queue.inprocess import InProcessJobQueue
from photo_style_skill.infrastructure.security.access import build_rate_limiter
from photo_style_skill.infrastructure.storage.base import AssetStore
from photo_style_skill.infrastructure.storage.local import LocalAssetStore
from photo_style_skill.infrastructure.storage.s3 import S3AssetStore


def build_store(settings: Settings) -> AssetStore:
    if settings.asset_backend == "local":
        return LocalAssetStore(settings.asset_root, settings.public_base_url)
    return S3AssetStore(
        endpoint_url=settings.s3_endpoint_url or "",
        public_endpoint_url=settings.s3_public_endpoint_url,
        bucket=settings.s3_bucket,
        region=settings.s3_region,
        access_key_id=settings.s3_access_key_id,
        secret_access_key=settings.s3_secret_access_key,
    )


def build_moderation(settings: Settings) -> ModerationService:
    if settings.moderation_backend == "allow_all":
        return AllowAllModerationService()
    if not settings.moderation_endpoint:
        raise RuntimeError("external moderation requires an endpoint")
    return ExternalModerationService(settings.moderation_endpoint, settings.moderation_api_key)


def build_container(settings: Settings) -> AppContainer:
    settings.prepare_local_directories()
    repository = SqlAlchemyJobRepository(settings.database_url)
    store = build_store(settings)
    provider = build_provider(settings)
    moderation = build_moderation(settings)
    metrics = Metrics()
    rate_limiter = build_rate_limiter(
        backend=settings.rate_limit_backend,
        requests_per_minute=settings.rate_limit_requests_per_minute,
        redis_url=settings.redis_url,
    )
    executor = JobExecutor(
        settings=settings,
        repository=repository,
        store=store,
        provider=provider,
        moderation=moderation,
        metrics=metrics,
    )
    if settings.queue_backend == "inprocess":
        queue: JobQueue = InProcessJobQueue(executor.execute)
    else:
        queue = CeleryJobQueue(settings.redis_url)
    resolver = AssetResolver(store, settings)
    service = PhotoStyleService(
        settings=settings,
        repository=repository,
        resolver=resolver,
        queue=queue,
        provider=provider,
        metrics=metrics,
    )
    return AppContainer(
        settings=settings,
        repository=repository,
        store=store,
        queue=queue,
        provider=provider,
        moderation=moderation,
        metrics=metrics,
        rate_limiter=rate_limiter,
        service=service,
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    actual_settings = settings or get_settings()
    configure_logging(actual_settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.container = build_container(actual_settings)
        try:
            yield
        finally:
            app.state.container.close()

    app = FastAPI(
        title="Photo Style Transfer Skill",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if actual_settings.environment == "production" else "/docs",
        redoc_url=None,
    )
    install_observability_middleware(app)
    install_error_handlers(app)
    app.include_router(assets.router)
    app.include_router(jobs.router)
    app.include_router(health.router)
    return app


def run() -> None:
    uvicorn.run("photo_style_skill.api.app:create_app", factory=True, host="0.0.0.0", port=8000)
