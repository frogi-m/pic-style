from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from photo_style_skill.domain.enums import JobStatus
from photo_style_skill.domain.requests import CreateJobRequest


@dataclass(frozen=True, slots=True)
class NewJob:
    job_id: str
    tenant_id: str
    request: CreateJobRequest
    request_fingerprint: str
    request_summary: dict[str, Any]
    provider_name: str
    provider_version: str
    created_at: datetime
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class JobSnapshot:
    job_id: str
    tenant_id: str
    request: CreateJobRequest
    request_fingerprint: str
    request_summary: dict[str, Any]
    status: JobStatus
    stage: str
    progress: int
    provider_name: str
    provider_version: str
    worker_id: str | None
    cancel_requested: bool
    retry_count: int
    result: dict[str, Any] | None
    error: dict[str, Any] | None
    warnings: list[str]
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    heartbeat_at: datetime | None
    expires_at: datetime


class JobRepository(Protocol):
    def create(self, job: NewJob) -> JobSnapshot: ...

    def get(self, job_id: str, tenant_id: str) -> JobSnapshot | None: ...

    def get_by_idempotency(self, tenant_id: str, key: str) -> JobSnapshot | None: ...

    def claim(self, job_id: str, worker_id: str) -> JobSnapshot | None: ...

    def transition(
        self, job_id: str, target: JobStatus, progress: int, stage: str
    ) -> JobSnapshot: ...

    def update_progress(self, job_id: str, progress: int, worker_id: str) -> None: ...

    def increment_retry(self, job_id: str) -> int: ...

    def request_cancel(self, job_id: str, tenant_id: str) -> JobSnapshot | None: ...

    def complete(self, job_id: str, result: dict[str, Any], warnings: list[str]) -> JobSnapshot: ...

    def fail(self, job_id: str, error: dict[str, Any], status: JobStatus) -> JobSnapshot: ...

    def recover_stale(self, stale_before: datetime) -> int: ...

    def ping(self) -> bool: ...

    def close(self) -> None: ...
