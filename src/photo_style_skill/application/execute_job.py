from __future__ import annotations

import hashlib
import logging
import time
import uuid
from datetime import timedelta
from threading import Lock
from typing import Any

from photo_style_skill.application.parameter_mapping import (
    map_parameters,
    retry_parameters,
    should_retry,
)
from photo_style_skill.application.prompt_planner import plan_prompt
from photo_style_skill.application.quality import basic_quality_check
from photo_style_skill.config import Settings
from photo_style_skill.domain.enums import ErrorCode, JobStatus
from photo_style_skill.domain.errors import CancelledError, SkillError
from photo_style_skill.domain.jobs import JobRepository, JobSnapshot
from photo_style_skill.domain.provider import (
    GenerationContext,
    PreparedImage,
    PreparedRequest,
    ProviderResult,
    StyleTransferProvider,
)
from photo_style_skill.domain.results import JobResult, PublicError, ResultAsset
from photo_style_skill.infrastructure.moderation.base import ModerationService
from photo_style_skill.infrastructure.observability.metrics import Metrics
from photo_style_skill.infrastructure.security.images import normalize_content, normalize_style
from photo_style_skill.infrastructure.storage.base import AssetStore

logger = logging.getLogger(__name__)


class JobExecutor:
    def __init__(
        self,
        *,
        settings: Settings,
        repository: JobRepository,
        store: AssetStore,
        provider: StyleTransferProvider,
        moderation: ModerationService,
        metrics: Metrics,
        worker_id: str | None = None,
    ) -> None:
        self.settings = settings
        self.repository = repository
        self.store = store
        self.provider = provider
        self.moderation = moderation
        self.metrics = metrics
        self.worker_id = worker_id or f"worker-{uuid.uuid4().hex[:12]}"
        self._load_lock = Lock()

    def execute(self, job_id: str) -> None:
        snapshot = self.repository.claim(job_id, self.worker_id)
        if snapshot is None:
            return
        started = time.monotonic()
        try:
            self._ensure_provider_loaded()
            self._checkpoint(snapshot, started)
            prepared = self._preprocess(snapshot)
            self.repository.transition(job_id, JobStatus.MODERATING_INPUT, 15, "moderating_input")
            decision = self.moderation.moderate_input((prepared.content, *prepared.styles))
            if not decision.allowed:
                raise SkillError(
                    ErrorCode.UNSAFE_INPUT, "The input was rejected by the safety policy."
                )
            self._checkpoint(snapshot, started)
            self.repository.transition(job_id, JobStatus.ENCODING_STYLE, 20, "encoding_style")
            self._checkpoint(snapshot, started)
            self.repository.transition(job_id, JobStatus.GENERATING, 30, "generating")
            provider_result, scores = self._generate_with_quality_retry(snapshot, prepared, started)
            self.repository.transition(job_id, JobStatus.SCORING, 80, "scoring")
            self._checkpoint(snapshot, started)
            output_images = tuple(self._prepared_output(image) for image in provider_result.images)
            self.repository.transition(job_id, JobStatus.MODERATING_OUTPUT, 92, "moderating_output")
            output_decision = self.moderation.moderate_output(output_images)
            if not output_decision.allowed:
                raise SkillError(
                    ErrorCode.UNSAFE_OUTPUT, "The output was rejected by the safety policy."
                )
            self._checkpoint(snapshot, started)
            result = self._store_result(snapshot, provider_result, scores)
            self.repository.complete(
                job_id, result.model_dump(mode="json"), list(provider_result.warnings)
            )
            self.metrics.jobs_terminal.labels(
                JobStatus.COMPLETED.value, self.provider.name, ""
            ).inc()
        except CancelledError as exc:
            self._record_skill_error(job_id, exc, JobStatus.CANCELLED)
        except SkillError as exc:
            status = (
                JobStatus.TIMED_OUT
                if exc.code == ErrorCode.GENERATION_TIMED_OUT
                else JobStatus.CANCELLED
                if exc.code == ErrorCode.CANCELLED
                else JobStatus.FAILED
            )
            self._record_skill_error(job_id, exc, status)
        except MemoryError:
            self._record_skill_error(
                job_id,
                SkillError(
                    ErrorCode.GENERATION_OUT_OF_MEMORY,
                    "The provider ran out of memory.",
                    retryable=True,
                ),
                JobStatus.FAILED,
            )
        except Exception:
            diagnostic_id = uuid.uuid4().hex
            self._record_skill_error(
                job_id,
                SkillError(
                    ErrorCode.INTERNAL_ERROR,
                    "The job failed unexpectedly.",
                    retryable=False,
                    diagnostic_id=diagnostic_id,
                ),
                JobStatus.FAILED,
            )
            logger.error(
                "unexpected worker failure mapped to terminal state",
                extra={"job_id": job_id, "error_code": ErrorCode.INTERNAL_ERROR.value},
            )

    def _ensure_provider_loaded(self) -> None:
        if self.provider.is_ready():
            return
        with self._load_lock:
            if not self.provider.is_ready():
                self.provider.load()
                self.metrics.worker_model_loaded.labels(self.provider.name).set(1)

    def _preprocess(self, snapshot: JobSnapshot) -> PreparedRequest:
        content_ref = snapshot.request.content_image.asset_id
        if content_ref is None:
            raise SkillError(ErrorCode.INTERNAL_ERROR, "The content asset was not materialized.")
        content = normalize_content(
            self.store.get_bytes(content_ref), snapshot.request, self.settings
        )
        styles: list[PreparedImage] = []
        for reference in snapshot.request.style_images:
            if reference.image.asset_id is None:
                raise SkillError(ErrorCode.INTERNAL_ERROR, "A style asset was not materialized.")
            styles.append(
                normalize_style(self.store.get_bytes(reference.image.asset_id), self.settings)
            )
        ttl = timedelta(hours=self.settings.intermediate_ttl_hours)
        self.store.put(content.data, content.media_type, ttl, "normalized-content")
        for style in styles:
            self.store.put(style.data, style.media_type, ttl, "normalized-style")
        prompt = plan_prompt(snapshot.request)
        return PreparedRequest(
            tenant_id=snapshot.tenant_id,
            request=snapshot.request,
            content=content,
            styles=tuple(styles),
            style_weights=tuple(snapshot.request.normalized_style_weights()),
            prompt=prompt.positive,
            negative_prompt=prompt.negative,
            mapped_parameters=map_parameters(snapshot.request),
        )

    def _generate_with_quality_retry(
        self,
        snapshot: JobSnapshot,
        prepared: PreparedRequest,
        started: float,
    ) -> tuple[ProviderResult, dict[str, float | bool | str | None]]:
        attempt = 0
        current = prepared
        while True:
            context = GenerationContext(
                job_id=snapshot.job_id,
                seed=int(snapshot.request.seed or 0),
                is_cancelled=lambda: self._is_cancelled(snapshot),
                report_progress=lambda progress: self.repository.update_progress(
                    snapshot.job_id, progress, self.worker_id
                ),
            )
            result = self.provider.generate(current, context)
            combined_scores: dict[str, float | bool | str | None] = {}
            reason: str | None = None
            for index, image in enumerate(result.images):
                decision = basic_quality_check(image.data, image.width, image.height)
                combined_scores.update(
                    {f"output_{index}_{key}": value for key, value in decision.scores.items()}
                )
                if not decision.valid:
                    reason = decision.reason or "quality_invalid"
            if reason is None:
                return result, combined_scores
            self._checkpoint(snapshot, started)
            if not should_retry(
                snapshot.request.quality, attempt, reason, self._is_cancelled(snapshot)
            ):
                raise SkillError(
                    ErrorCode.QUALITY_GATE_FAILED, "The generated output failed validation."
                )
            attempt = self.repository.increment_retry(snapshot.job_id)
            current = PreparedRequest(
                tenant_id=current.tenant_id,
                request=current.request,
                content=current.content,
                styles=current.styles,
                style_weights=current.style_weights,
                prompt=current.prompt,
                negative_prompt=current.negative_prompt,
                mapped_parameters=retry_parameters(current.mapped_parameters, reason),
            )

    def _store_result(
        self,
        snapshot: JobSnapshot,
        provider_result: ProviderResult,
        quality_scores: dict[str, float | bool | str | None],
    ) -> JobResult:
        outputs: list[ResultAsset] = []
        ttl = timedelta(hours=self.settings.result_ttl_hours)
        for image in provider_result.images:
            info = self.store.put(image.data, image.media_type, ttl, "result")
            outputs.append(
                ResultAsset(
                    asset_id=info.asset_id,
                    url=self.store.create_signed_url(
                        info.asset_id, timedelta(seconds=self.settings.signed_url_seconds)
                    ),
                    media_type=info.media_type,
                    width=image.width,
                    height=image.height,
                    sha256=info.sha256,
                    expires_at=info.expires_at,
                )
            )
        normalized = {
            "mode": snapshot.request.mode.value,
            "quality": snapshot.request.quality.value,
            "style_strength": snapshot.request.style_strength,
            "content_strength": snapshot.request.content_strength,
            "detail_strength": snapshot.request.detail_strength,
            "style_weights": snapshot.request.normalized_style_weights(),
            "num_outputs": snapshot.request.num_outputs,
        }
        return JobResult(
            outputs=outputs,
            seed=int(snapshot.request.seed or 0),
            provider=self.provider.name,
            provider_version=self.provider.version,
            model_versions=provider_result.model_versions,
            normalized_parameters=normalized,
            inference_parameters=provider_result.inference_parameters,
            quality_scores={**provider_result.quality_scores, **quality_scores},
            build_version=self.settings.build_version,
        )

    @staticmethod
    def _prepared_output(image: Any) -> PreparedImage:
        return PreparedImage(
            data=image.data,
            media_type=image.media_type,
            sha256=hashlib.sha256(image.data).hexdigest(),
            width=image.width,
            height=image.height,
            preprocessing={"version": "provider_output_v1"},
        )

    def _checkpoint(self, snapshot: JobSnapshot, started: float) -> None:
        if time.monotonic() - started > self.settings.job_timeout_seconds:
            raise SkillError(
                ErrorCode.GENERATION_TIMED_OUT,
                "The job exceeded its configured time limit.",
                retryable=True,
            )
        if self._is_cancelled(snapshot):
            raise CancelledError()

    def _is_cancelled(self, snapshot: JobSnapshot) -> bool:
        latest = self.repository.get(snapshot.job_id, snapshot.tenant_id)
        return latest is None or latest.cancel_requested or latest.status == JobStatus.CANCELLED

    def _record_skill_error(self, job_id: str, error: SkillError, status: JobStatus) -> None:
        public = PublicError(
            code=error.code,
            message=error.message,
            retryable=error.retryable,
            diagnostic_id=error.diagnostic_id,
        )
        self.repository.fail(job_id, public.model_dump(mode="json"), status)
        self.metrics.jobs_terminal.labels(status.value, self.provider.name, error.code.value).inc()
