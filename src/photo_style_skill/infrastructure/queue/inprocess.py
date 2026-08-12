from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

logger = logging.getLogger(__name__)


class InProcessJobQueue:
    def __init__(self, executor: Callable[[str], None], max_workers: int = 1) -> None:
        self._executor = executor
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="fake-worker")
        self._closed = False

    def enqueue(self, job_id: str) -> None:
        if self._closed:
            raise RuntimeError("the in-process queue is closed")
        future = self._pool.submit(self._executor, job_id)
        future.add_done_callback(lambda item: self._report_failure(job_id, item))

    def ping(self) -> bool:
        return not self._closed

    def close(self) -> None:
        self._closed = True
        self._pool.shutdown(wait=False, cancel_futures=False)

    @staticmethod
    def _report_failure(job_id: str, future: Future[None]) -> None:
        error = future.exception()
        if error is not None:
            logger.error(
                "in-process worker task raised after terminal mapping",
                extra={"job_id": job_id, "error_code": "internal_error"},
            )
