from __future__ import annotations

from celery import Celery

from photo_style_skill.config import get_settings
from photo_style_skill.infrastructure.queue.constants import PHOTO_STYLE_QUEUE

settings = get_settings()
celery_app = Celery("photo_style_skill", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_reject_on_worker_lost=True,
    task_soft_time_limit=max(30, settings.job_timeout_seconds - 15),
    task_time_limit=settings.job_timeout_seconds,
    task_default_queue=PHOTO_STYLE_QUEUE,
)
celery_app.autodiscover_tasks(["photo_style_skill.worker"])
