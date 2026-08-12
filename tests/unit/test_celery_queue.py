from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from photo_style_skill.infrastructure.queue.celery_queue import CeleryJobQueue
from photo_style_skill.infrastructure.queue.constants import PHOTO_STYLE_QUEUE


def test_enqueue_routes_task_to_worker_queue(monkeypatch: Any) -> None:
    queue = CeleryJobQueue("memory://")
    calls: list[tuple[str, Sequence[object] | None, str | None]] = []

    def record_send_task(
        name: str,
        args: Sequence[object] | None = None,
        *,
        queue: str | None = None,
        **_: object,
    ) -> None:
        calls.append((name, args, queue))

    monkeypatch.setattr(queue.app, "send_task", record_send_task)

    queue.enqueue("job-123")

    assert queue.app.conf.task_default_queue == PHOTO_STYLE_QUEUE
    assert calls == [("photo_style.execute_job", ["job-123"], PHOTO_STYLE_QUEUE)]
