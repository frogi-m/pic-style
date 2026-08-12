from __future__ import annotations

from enum import StrEnum


class Quality(StrEnum):
    PREVIEW = "preview"
    STANDARD = "standard"
    HIGH = "high"


class TransferMode(StrEnum):
    PRESERVE_LAYOUT = "preserve_layout"
    RECOMPOSE = "recompose"


class JobStatus(StrEnum):
    QUEUED = "queued"
    PREPROCESSING = "preprocessing"
    MODERATING_INPUT = "moderating_input"
    ENCODING_STYLE = "encoding_style"
    GENERATING = "generating"
    SCORING = "scoring"
    MODERATING_OUTPUT = "moderating_output"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"

    @property
    def terminal(self) -> bool:
        return self in {
            JobStatus.COMPLETED,
            JobStatus.FAILED,
            JobStatus.CANCELLED,
            JobStatus.TIMED_OUT,
        }


class ErrorCode(StrEnum):
    AUTHENTICATION_FAILED = "authentication_failed"
    RATE_LIMITED = "rate_limited"
    INVALID_REQUEST = "invalid_request"
    INVALID_IMAGE = "invalid_image"
    UNSUPPORTED_IMAGE_FORMAT = "unsupported_image_format"
    IMAGE_TOO_LARGE = "image_too_large"
    IMAGE_TOO_SMALL = "image_too_small"
    ASSET_NOT_FOUND = "asset_not_found"
    ASSET_FETCH_DENIED = "asset_fetch_denied"
    UNSAFE_INPUT = "unsafe_input"
    UNSAFE_OUTPUT = "unsafe_output"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    MODEL_NOT_READY = "model_not_ready"
    GENERATION_FAILED = "generation_failed"
    GENERATION_OUT_OF_MEMORY = "generation_out_of_memory"
    GENERATION_TIMED_OUT = "generation_timed_out"
    QUALITY_GATE_FAILED = "quality_gate_failed"
    STORAGE_FAILED = "storage_failed"
    CANCELLED = "cancelled"
    INTERNAL_ERROR = "internal_error"
