from __future__ import annotations

from functools import lru_cache

from photo_style_skill.api.app import build_moderation, build_store
from photo_style_skill.application.execute_job import JobExecutor
from photo_style_skill.application.routing import build_provider
from photo_style_skill.config import get_settings
from photo_style_skill.infrastructure.database.repository import SqlAlchemyJobRepository
from photo_style_skill.infrastructure.observability import Metrics, configure_logging


@lru_cache(maxsize=1)
def get_executor() -> JobExecutor:
    settings = get_settings()
    configure_logging(settings.log_level)
    repository = SqlAlchemyJobRepository(settings.database_url)
    store = build_store(settings)
    provider = build_provider(settings)
    moderation = build_moderation(settings)
    return JobExecutor(
        settings=settings,
        repository=repository,
        store=store,
        provider=provider,
        moderation=moderation,
        metrics=Metrics(),
    )
