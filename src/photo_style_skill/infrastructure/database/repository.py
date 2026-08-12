from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import Engine, create_engine, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from photo_style_skill.domain.enums import ErrorCode, JobStatus
from photo_style_skill.domain.errors import SkillError
from photo_style_skill.domain.jobs import JobSnapshot, NewJob
from photo_style_skill.domain.requests import CreateJobRequest
from photo_style_skill.domain.state_machine import validate_transition
from photo_style_skill.infrastructure.database.models import Base, JobRow


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class SqlAlchemyJobRepository:
    def __init__(self, database_url: str, *, create_schema: bool = True) -> None:
        connect_args: dict[str, Any] = {}
        if database_url.startswith("sqlite"):
            connect_args["check_same_thread"] = False
        self.engine: Engine = create_engine(
            database_url, pool_pre_ping=True, connect_args=connect_args
        )
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)
        if create_schema:
            Base.metadata.create_all(self.engine)

    def create(self, job: NewJob) -> JobSnapshot:
        row = JobRow(
            job_id=job.job_id,
            tenant_id=job.tenant_id,
            idempotency_key=job.request.idempotency_key,
            request_fingerprint=job.request_fingerprint,
            request_json=job.request.model_dump_json(),
            request_summary_json=json.dumps(job.request_summary, separators=(",", ":")),
            status=JobStatus.QUEUED.value,
            stage=JobStatus.QUEUED.value,
            progress=0,
            provider_name=job.provider_name,
            provider_version=job.provider_version,
            created_at=job.created_at,
            expires_at=job.expires_at,
            warnings_json="[]",
        )
        try:
            with self._sessions.begin() as session:
                session.add(row)
        except IntegrityError as exc:
            raise SkillError(
                ErrorCode.INVALID_REQUEST,
                "The idempotency key is already associated with another request.",
            ) from exc
        return self._snapshot(row)

    def get(self, job_id: str, tenant_id: str) -> JobSnapshot | None:
        with self._sessions() as session:
            row = session.scalar(
                select(JobRow).where(JobRow.job_id == job_id, JobRow.tenant_id == tenant_id)
            )
            return self._snapshot(row) if row is not None else None

    def get_unscoped(self, job_id: str) -> JobSnapshot | None:
        with self._sessions() as session:
            row = session.get(JobRow, job_id)
            return self._snapshot(row) if row is not None else None

    def get_by_idempotency(self, tenant_id: str, key: str) -> JobSnapshot | None:
        with self._sessions() as session:
            row = session.scalar(
                select(JobRow).where(JobRow.tenant_id == tenant_id, JobRow.idempotency_key == key)
            )
            return self._snapshot(row) if row is not None else None

    def claim(self, job_id: str, worker_id: str) -> JobSnapshot | None:
        now = _utcnow()
        with self._sessions.begin() as session:
            result = cast(
                CursorResult[Any],
                session.execute(
                    update(JobRow)
                    .where(
                        JobRow.job_id == job_id,
                        JobRow.status == JobStatus.QUEUED.value,
                        JobRow.cancel_requested.is_(False),
                    )
                    .values(
                        status=JobStatus.PREPROCESSING.value,
                        stage=JobStatus.PREPROCESSING.value,
                        progress=5,
                        worker_id=worker_id,
                        started_at=now,
                        heartbeat_at=now,
                    )
                ),
            )
            if result.rowcount != 1:
                return None
            row = session.get(JobRow, job_id)
            if row is None:
                return None
            return self._snapshot(row)

    def transition(self, job_id: str, target: JobStatus, progress: int, stage: str) -> JobSnapshot:
        with self._sessions.begin() as session:
            row = self._required_row(session, job_id)
            current = JobStatus(row.status)
            validate_transition(current, target, row.progress, progress)
            row.status = target.value
            row.stage = stage
            row.progress = progress
            row.heartbeat_at = _utcnow()
            if target.terminal:
                row.completed_at = _utcnow()
            session.flush()
            return self._snapshot(row)

    def update_progress(self, job_id: str, progress: int, worker_id: str) -> None:
        with self._sessions.begin() as session:
            row = self._required_row(session, job_id)
            if row.status != JobStatus.GENERATING.value or row.worker_id != worker_id:
                return
            row.progress = max(row.progress, min(79, progress))
            row.heartbeat_at = _utcnow()

    def increment_retry(self, job_id: str) -> int:
        with self._sessions.begin() as session:
            row = self._required_row(session, job_id)
            if row.retry_count >= 1:
                raise SkillError(
                    ErrorCode.INTERNAL_ERROR, "The generation retry limit was exceeded."
                )
            row.retry_count += 1
            row.heartbeat_at = _utcnow()
            return row.retry_count

    def request_cancel(self, job_id: str, tenant_id: str) -> JobSnapshot | None:
        with self._sessions.begin() as session:
            row = session.scalar(
                select(JobRow).where(JobRow.job_id == job_id, JobRow.tenant_id == tenant_id)
            )
            if row is None:
                return None
            current = JobStatus(row.status)
            if current.terminal:
                return self._snapshot(row)
            row.cancel_requested = True
            if current == JobStatus.QUEUED:
                row.status = JobStatus.CANCELLED.value
                row.stage = JobStatus.CANCELLED.value
                row.completed_at = _utcnow()
                row.error_json = json.dumps(
                    {
                        "code": ErrorCode.CANCELLED.value,
                        "message": "The job was cancelled.",
                        "retryable": False,
                        "diagnostic_id": None,
                    },
                    separators=(",", ":"),
                )
            session.flush()
            return self._snapshot(row)

    def complete(self, job_id: str, result: dict[str, Any], warnings: list[str]) -> JobSnapshot:
        with self._sessions.begin() as session:
            row = self._required_row(session, job_id)
            current = JobStatus(row.status)
            validate_transition(current, JobStatus.COMPLETED, row.progress, 100)
            row.status = JobStatus.COMPLETED.value
            row.stage = JobStatus.COMPLETED.value
            row.progress = 100
            row.result_json = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
            row.warnings_json = json.dumps(warnings, ensure_ascii=False, separators=(",", ":"))
            row.completed_at = _utcnow()
            row.heartbeat_at = _utcnow()
            session.flush()
            return self._snapshot(row)

    def fail(self, job_id: str, error: dict[str, Any], status: JobStatus) -> JobSnapshot:
        if status not in {JobStatus.FAILED, JobStatus.CANCELLED, JobStatus.TIMED_OUT}:
            raise ValueError("failure status must be terminal")
        with self._sessions.begin() as session:
            row = self._required_row(session, job_id)
            if JobStatus(row.status).terminal:
                return self._snapshot(row)
            row.status = status.value
            row.stage = status.value
            row.error_json = json.dumps(error, ensure_ascii=False, separators=(",", ":"))
            row.completed_at = _utcnow()
            row.heartbeat_at = _utcnow()
            session.flush()
            return self._snapshot(row)

    def recover_stale(self, stale_before: datetime) -> int:
        terminal = [status.value for status in JobStatus if status.terminal]
        error = json.dumps(
            {
                "code": ErrorCode.PROVIDER_UNAVAILABLE.value,
                "message": "The worker stopped responding; the job was terminated safely.",
                "retryable": True,
                "diagnostic_id": None,
            },
            separators=(",", ":"),
        )
        with self._sessions.begin() as session:
            result = cast(
                CursorResult[Any],
                session.execute(
                    update(JobRow)
                    .where(
                        JobRow.status.not_in(terminal),
                        JobRow.status != JobStatus.QUEUED.value,
                        JobRow.heartbeat_at < stale_before,
                    )
                    .values(
                        status=JobStatus.FAILED.value,
                        stage=JobStatus.FAILED.value,
                        error_json=error,
                        completed_at=_utcnow(),
                    )
                ),
            )
            return int(result.rowcount or 0)

    def ping(self) -> bool:
        with self.engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1")
        return True

    def close(self) -> None:
        self.engine.dispose()

    @staticmethod
    def _required_row(session: Session, job_id: str) -> JobRow:
        row = session.get(JobRow, job_id, with_for_update=True)
        if row is None:
            raise SkillError(ErrorCode.INVALID_REQUEST, "The job does not exist.")
        return row

    @staticmethod
    def _snapshot(row: JobRow) -> JobSnapshot:
        return JobSnapshot(
            job_id=row.job_id,
            tenant_id=row.tenant_id,
            request=CreateJobRequest.model_validate_json(row.request_json),
            request_fingerprint=row.request_fingerprint,
            request_summary=json.loads(row.request_summary_json),
            status=JobStatus(row.status),
            stage=row.stage,
            progress=row.progress,
            provider_name=row.provider_name,
            provider_version=row.provider_version,
            worker_id=row.worker_id,
            cancel_requested=row.cancel_requested,
            retry_count=row.retry_count,
            result=json.loads(row.result_json) if row.result_json else None,
            error=json.loads(row.error_json) if row.error_json else None,
            warnings=list(json.loads(row.warnings_json)),
            created_at=_aware(row.created_at) or _utcnow(),
            started_at=_aware(row.started_at),
            completed_at=_aware(row.completed_at),
            heartbeat_at=_aware(row.heartbeat_at),
            expires_at=_aware(row.expires_at) or _utcnow(),
        )
