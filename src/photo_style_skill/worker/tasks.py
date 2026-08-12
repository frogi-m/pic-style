from __future__ import annotations

from photo_style_skill.worker.celery_app import celery_app
from photo_style_skill.worker.runtime import get_executor


@celery_app.task(name="photo_style.execute_job", bind=True, max_retries=0)  # type: ignore[untyped-decorator]
def execute_job_task(_task: object, job_id: str) -> None:
    get_executor().execute(job_id)
