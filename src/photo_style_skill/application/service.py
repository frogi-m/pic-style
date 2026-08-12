from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from photo_style_skill.application.assets import AssetResolver
from photo_style_skill.config import Settings
from photo_style_skill.domain.enums import ErrorCode, JobStatus
from photo_style_skill.domain.errors import SkillError
from photo_style_skill.domain.jobs import JobRepository, JobSnapshot, NewJob
from photo_style_skill.domain.provider import StyleTransferProvider
from photo_style_skill.domain.requests import CreateJobRequest
from photo_style_skill.domain.results import (
    CreateJobResponse,
    JobResult,
    JobStatusResponse,
    PublicError,
)
from photo_style_skill.infrastructure.observability.metrics import Metrics
from photo_style_skill.infrastructure.queue.base import JobQueue


class PhotoStyleService:
    def __init__(
        self,
        *,
        settings: Settings,
        repository: JobRepository,
        resolver: AssetResolver,
        queue: JobQueue,
        provider: StyleTransferProvider,
        metrics: Metrics,
    ) -> None:
        self.settings = settings
        self.repository = repository
        self.resolver = resolver
        self.queue = queue
        self.provider = provider
        self.metrics = metrics

    def create_job(self, request: CreateJobRequest, tenant_id: str) -> CreateJobResponse:
        fingerprint = request_fingerprint(request)
        if request.idempotency_key:
            existing = self.repository.get_by_idempotency(tenant_id, request.idempotency_key)
            if existing is not None:
                if existing.request_fingerprint != fingerprint:
                    raise SkillError(
                        ErrorCode.INVALID_REQUEST,
                        "The idempotency key was already used with a different request.",
                    )
                return self._created_response(existing)
        materialized = self.resolver.materialize_request(request)
        if materialized.seed is None:
            materialized = materialized.model_copy(update={"seed": secrets.randbits(63)})
        now = datetime.now(UTC)
        new_job = NewJob(
            job_id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            request=materialized,
            request_fingerprint=fingerprint,
            request_summary=request_summary(materialized),
            provider_name=self.provider.name,
            provider_version=self.provider.version,
            created_at=now,
            expires_at=now + timedelta(hours=self.settings.result_ttl_hours),
        )
        snapshot = self.repository.create(new_job)
        try:
            self.queue.enqueue(snapshot.job_id)
        except (RuntimeError, OSError) as exc:
            self.repository.fail(
                snapshot.job_id,
                PublicError(
                    code=ErrorCode.PROVIDER_UNAVAILABLE,
                    message="The job queue is temporarily unavailable.",
                    retryable=True,
                ).model_dump(mode="json"),
                JobStatus.FAILED,
            )
            raise SkillError(
                ErrorCode.PROVIDER_UNAVAILABLE,
                "The job queue is temporarily unavailable.",
                retryable=True,
            ) from exc
        self.metrics.jobs_created.labels(materialized.quality.value, self.provider.name).inc()
        return self._created_response(snapshot)

    def get_job(self, job_id: str, tenant_id: str) -> JobStatusResponse:
        snapshot = self.repository.get(job_id, tenant_id)
        if snapshot is None:
            raise SkillError(ErrorCode.ASSET_NOT_FOUND, "The job does not exist.")
        return self._status_response(snapshot)

    def cancel_job(self, job_id: str, tenant_id: str) -> JobStatusResponse:
        snapshot = self.repository.request_cancel(job_id, tenant_id)
        if snapshot is None:
            raise SkillError(ErrorCode.ASSET_NOT_FOUND, "The job does not exist.")
        if not snapshot.status.terminal:
            self.provider.cancel(job_id)
        return self._status_response(snapshot)

    def _created_response(self, snapshot: JobSnapshot) -> CreateJobResponse:
        base = self.settings.public_base_url.rstrip("/")
        return CreateJobResponse(
            job_id=snapshot.job_id,
            status=snapshot.status,
            status_url=f"{base}/v1/skills/photo-style-transfer/jobs/{snapshot.job_id}",
            cancel_url=f"{base}/v1/skills/photo-style-transfer/jobs/{snapshot.job_id}/cancel",
            created_at=snapshot.created_at,
            request_fingerprint=snapshot.request_fingerprint,
            quality=snapshot.request.quality,
            eta=str(self.provider.estimate(snapshot.request).get("eta", "pending benchmark")),
        )

    @staticmethod
    def _status_response(snapshot: JobSnapshot) -> JobStatusResponse:
        return JobStatusResponse(
            job_id=snapshot.job_id,
            status=snapshot.status,
            progress=snapshot.progress,
            stage=snapshot.stage,
            created_at=snapshot.created_at,
            started_at=snapshot.started_at,
            completed_at=snapshot.completed_at,
            request_summary=snapshot.request_summary,
            result=JobResult.model_validate(snapshot.result) if snapshot.result else None,
            error=PublicError.model_validate(snapshot.error) if snapshot.error else None,
            warnings=snapshot.warnings,
        )


def request_fingerprint(request: CreateJobRequest) -> str:
    payload = request.model_dump(mode="json", exclude={"idempotency_key"})
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def request_summary(request: CreateJobRequest) -> dict[str, Any]:
    return {
        "mode": request.mode.value,
        "quality": request.quality.value,
        "style_image_count": len(request.style_images),
        "style_strength": request.style_strength,
        "content_strength": request.content_strength,
        "detail_strength": request.detail_strength,
        "num_outputs": request.num_outputs,
        "seed": request.seed,
        "prompt_present": bool(request.prompt),
        "negative_prompt_present": bool(request.negative_prompt),
        "metadata_keys": sorted(request.metadata.keys()),
    }
