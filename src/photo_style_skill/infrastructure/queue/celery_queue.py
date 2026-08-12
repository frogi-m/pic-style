from __future__ import annotations

from celery import Celery

from photo_style_skill.infrastructure.queue.constants import PHOTO_STYLE_QUEUE


class CeleryJobQueue:
    def __init__(self, redis_url: str) -> None:
        self.app = Celery("photo_style_dispatch", broker=redis_url, backend=redis_url)
        self.app.conf.task_default_queue = PHOTO_STYLE_QUEUE

    def enqueue(self, job_id: str) -> None:
        self.app.send_task(
            "photo_style.execute_job",
            args=[job_id],
            queue=PHOTO_STYLE_QUEUE,
        )

    def ping(self) -> bool:
        with self.app.connection_for_write() as connection:
            connection.ensure_connection(max_retries=1)
        return True

    def close(self) -> None:
        self.app.close()
