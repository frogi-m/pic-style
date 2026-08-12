from __future__ import annotations

import pytest
from pydantic import ValidationError

from photo_style_skill.config import Settings
from photo_style_skill.domain.requests import (
    AssetRef,
    CreateJobRequest,
    OutputSize,
    StyleReference,
)


def _request(styles: list[StyleReference]) -> CreateJobRequest:
    return CreateJobRequest(content_image=AssetRef(asset_id="content_1.png"), style_images=styles)


def test_asset_ref_requires_one_opaque_reference() -> None:
    with pytest.raises(ValidationError):
        AssetRef(asset_id="content.png", url="https://assets.example/content.png")
    with pytest.raises(ValidationError):
        AssetRef(asset_id=r"C:\users\image.png")
    with pytest.raises(ValidationError):
        AssetRef(url="http://assets.example/content.png")


def test_style_weights_are_normalized() -> None:
    request = _request(
        [
            StyleReference(image=AssetRef(asset_id="style-a.png"), weight=0.2),
            StyleReference(image=AssetRef(asset_id="style-b.png")),
            StyleReference(image=AssetRef(asset_id="style-c.png")),
        ]
    )
    assert request.normalized_style_weights() == pytest.approx([0.2, 0.4, 0.4])


def test_zero_style_weights_are_rejected() -> None:
    with pytest.raises(ValidationError):
        _request(
            [
                StyleReference(image=AssetRef(asset_id="style-a.png"), weight=0),
                StyleReference(image=AssetRef(asset_id="style-b.png"), weight=0),
            ]
        )


def test_output_size_requires_one_strategy_and_aligned_exact_size() -> None:
    assert OutputSize(width=640, height=384).width == 640
    with pytest.raises(ValidationError):
        OutputSize(width=640)
    with pytest.raises(ValidationError):
        OutputSize(width=640, height=385)
    with pytest.raises(ValidationError):
        OutputSize(width=640, height=384, long_edge=640)


def test_production_rejects_unsafe_local_defaults() -> None:
    with pytest.raises(ValidationError):
        Settings(environment="production")


def test_api_key_and_production_rate_limit_configuration_are_safe() -> None:
    assert Settings.model_validate({"api_key": ""}).api_key is None
    with pytest.raises(ValidationError, match="at least 16"):
        Settings.model_validate({"api_key": "too-short"})
    with pytest.raises(ValidationError, match="Redis backend"):
        Settings.model_validate(
            {
                "environment": "production",
                "api_key": "production-api-key-0123456789",
                "queue_backend": "celery",
                "moderation_backend": "external",
                "moderation_endpoint": "https://moderation.example/v1/check",
                "rate_limit_backend": "memory",
                "rate_limit_requests_per_minute": 60,
            }
        )
