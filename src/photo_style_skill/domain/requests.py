from __future__ import annotations

import json
import re
from typing import Any, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

from photo_style_skill.domain.enums import Quality, TransferMode

_ASSET_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class AssetRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_id: str | None = None
    url: str | None = None
    inline_base64: str | None = None

    @model_validator(mode="after")
    def require_exactly_one_reference(self) -> Self:
        populated = sum(
            value is not None for value in (self.asset_id, self.url, self.inline_base64)
        )
        if populated != 1:
            raise ValueError("exactly one of asset_id, url, or inline_base64 is required")
        if self.asset_id is not None and not _ASSET_ID_PATTERN.fullmatch(self.asset_id):
            raise ValueError("asset_id is not a valid opaque identifier")
        if self.url is not None:
            parts = urlsplit(self.url)
            if parts.scheme.lower() != "https" or not parts.hostname:
                raise ValueError("asset URL must use HTTPS and include a hostname")
            if parts.username or parts.password:
                raise ValueError("asset URL must not contain user information")
        return self


class StyleReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image: AssetRef
    weight: float | None = Field(default=None, ge=0.0, le=1.0)
    description: str | None = Field(default=None, max_length=1000)
    exclude_content: str | None = Field(default=None, max_length=1000)


class OutputSize(BaseModel):
    model_config = ConfigDict(extra="forbid")

    width: int | None = Field(default=None, ge=64, le=768, multiple_of=64)
    height: int | None = Field(default=None, ge=64, le=768, multiple_of=64)
    long_edge: int | None = Field(default=None, ge=64, le=768)

    @model_validator(mode="after")
    def validate_shape(self) -> Self:
        exact = self.width is not None or self.height is not None
        if exact and (self.width is None or self.height is None):
            raise ValueError("width and height must be specified together")
        if exact == (self.long_edge is not None):
            raise ValueError("specify either width/height or long_edge")
        return self


class CreateJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_image: AssetRef
    style_images: list[StyleReference] = Field(min_length=1, max_length=3)
    prompt: str = Field(default="", max_length=1000)
    negative_prompt: str = Field(default="", max_length=1000)
    content_description: str | None = Field(default=None, max_length=1000)
    style_description: str | None = Field(default=None, max_length=1000)
    mode: TransferMode = TransferMode.PRESERVE_LAYOUT
    quality: Quality = Quality.STANDARD
    style_strength: float = Field(default=0.70, ge=0.0, le=1.0)
    content_strength: float = Field(default=0.80, ge=0.0, le=1.0)
    detail_strength: float = Field(default=0.70, ge=0.0, le=1.0)
    output_size: OutputSize | None = None
    seed: int | None = Field(default=None, ge=0, le=2**63 - 1)
    num_outputs: int = Field(default=1, ge=1, le=4)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_weights_and_metadata(self) -> Self:
        explicit = [item.weight for item in self.style_images if item.weight is not None]
        if (
            explicit
            and all(weight == 0 for weight in explicit)
            and len(explicit) == len(self.style_images)
        ):
            raise ValueError("at least one style weight must be positive")
        encoded = json.dumps(self.metadata, ensure_ascii=False, separators=(",", ":")).encode()
        if len(encoded) > 8192:
            raise ValueError("metadata exceeds 8192 bytes")
        if self.idempotency_key is not None and any(
            ord(char) < 33 for char in self.idempotency_key
        ):
            raise ValueError("idempotency_key must not contain whitespace or control characters")
        return self

    def normalized_style_weights(self) -> list[float]:
        values = [item.weight for item in self.style_images]
        unspecified = [index for index, weight in enumerate(values) if weight is None]
        explicit_total = sum(weight or 0.0 for weight in values)
        if unspecified:
            remaining = max(0.0, 1.0 - explicit_total)
            fill = remaining / len(unspecified) if remaining > 0 else 1.0 / len(unspecified)
            resolved = [fill if value is None else float(value) for value in values]
        else:
            resolved = [float(value) for value in values if value is not None]
        total = sum(resolved)
        if total <= 0:
            return [1.0 / len(resolved)] * len(resolved)
        return [value / total for value in resolved]
