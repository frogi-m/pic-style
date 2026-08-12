from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from photo_style_skill.domain.enums import ErrorCode, JobStatus, Quality


class PublicError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: ErrorCode
    message: str
    retryable: bool
    diagnostic_id: str | None = None


class ResultAsset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_id: str
    url: str
    media_type: str
    width: int
    height: int
    sha256: str
    expires_at: datetime


class JobResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outputs: list[ResultAsset]
    seed: int
    provider: str
    provider_version: str
    model_versions: dict[str, str | None]
    normalized_parameters: dict[str, Any]
    inference_parameters: dict[str, Any]
    quality_scores: dict[str, float | bool | str | None] = Field(default_factory=dict)
    build_version: str


class CreateJobResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    status: JobStatus
    status_url: str
    cancel_url: str
    created_at: datetime
    request_fingerprint: str
    quality: Quality
    eta: str = "pending benchmark"


class JobStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    status: JobStatus
    progress: int = Field(ge=0, le=100)
    stage: str
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    request_summary: dict[str, Any]
    result: JobResult | None = None
    error: PublicError | None = None
    warnings: list[str] = Field(default_factory=list)
