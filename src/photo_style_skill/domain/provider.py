from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from photo_style_skill.domain.enums import Quality
from photo_style_skill.domain.requests import CreateJobRequest


@dataclass(frozen=True, slots=True)
class ProviderCapabilities:
    multi_style: bool
    preserve_layout: bool
    recompose: bool
    per_request_training: bool
    max_width: int
    max_height: int
    recommended_vram_gb: int
    embedding_cache: bool
    license_labels: tuple[str, ...]
    qualities: tuple[Quality, ...]


@dataclass(frozen=True, slots=True)
class PreparedImage:
    data: bytes
    media_type: str
    sha256: str
    width: int
    height: int
    preprocessing: dict[str, Any]


@dataclass(frozen=True, slots=True)
class PreparedRequest:
    tenant_id: str
    request: CreateJobRequest
    content: PreparedImage
    styles: tuple[PreparedImage, ...]
    style_weights: tuple[float, ...]
    prompt: str
    negative_prompt: str
    mapped_parameters: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ProviderImage:
    data: bytes
    media_type: str
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class ProviderResult:
    images: tuple[ProviderImage, ...]
    model_versions: dict[str, str | None]
    inference_parameters: dict[str, Any]
    quality_scores: dict[str, float | bool | str | None] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class GenerationContext:
    job_id: str
    seed: int
    is_cancelled: Callable[[], bool]
    report_progress: Callable[[int], None]


class StyleTransferProvider(Protocol):
    name: str
    version: str

    def capabilities(self) -> ProviderCapabilities: ...

    def load(self) -> None: ...

    def is_ready(self) -> bool: ...

    def estimate(self, request: CreateJobRequest) -> dict[str, Any]: ...

    def generate(self, request: PreparedRequest, context: GenerationContext) -> ProviderResult: ...

    def cancel(self, job_id: str) -> None: ...

    def health(self) -> dict[str, Any]: ...

    def close(self) -> None: ...
