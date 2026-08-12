from __future__ import annotations

import io
import socket
from collections.abc import Callable

import pytest
from PIL import Image

from photo_style_skill.config import Settings
from photo_style_skill.domain.enums import ErrorCode, Quality
from photo_style_skill.domain.errors import SkillError
from photo_style_skill.domain.requests import AssetRef, CreateJobRequest, StyleReference
from photo_style_skill.infrastructure.security.images import (
    inspect_image,
    normalize_content,
    normalize_style,
)
from photo_style_skill.infrastructure.security.urls import validate_remote_url


def _request() -> CreateJobRequest:
    return CreateJobRequest(
        content_image=AssetRef(asset_id="content.png"),
        style_images=[StyleReference(image=AssetRef(asset_id="style.png"))],
        quality=Quality.PREVIEW,
    )


def test_invalid_and_too_small_images_are_rejected(test_settings: Settings) -> None:
    with pytest.raises(SkillError) as invalid:
        inspect_image(b"not an image", test_settings)
    assert invalid.value.code == ErrorCode.INVALID_IMAGE
    stream = io.BytesIO()
    Image.new("RGB", (32, 32)).save(stream, format="PNG")
    with pytest.raises(SkillError) as too_small:
        inspect_image(stream.getvalue(), test_settings)
    assert too_small.value.code == ErrorCode.IMAGE_TOO_SMALL


def test_content_normalization_preserves_non_square_shape_and_strips_metadata(
    test_settings: Settings,
    png_bytes: Callable[[tuple[int, int, int], tuple[int, int]], bytes],
) -> None:
    prepared = normalize_content(png_bytes((120, 80, 40), (640, 384)), _request(), test_settings)
    assert (prepared.width, prepared.height) == (640, 384)
    with Image.open(io.BytesIO(prepared.data)) as output:
        assert output.format == "PNG"
        assert not output.getexif()


def test_style_normalization_uses_padding_not_crop(
    test_settings: Settings,
    png_bytes: Callable[[tuple[int, int, int], tuple[int, int]], bytes],
) -> None:
    prepared = normalize_style(png_bytes((20, 100, 220), (256, 512)), test_settings)
    assert (prepared.width, prepared.height) == (512, 512)
    assert prepared.preprocessing["padding"] == "edge_average"
    assert prepared.preprocessing["offset"] == [128, 0]


def test_remote_url_policy_rejects_disabled_private_and_unlisted_hosts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(SkillError):
        validate_remote_url("https://assets.example/image.png", Settings(environment="test"))
    settings = Settings(
        environment="test",
        allow_remote_urls=True,
        allowed_url_hosts="assets.example",
    )
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))],
    )
    with pytest.raises(SkillError) as private:
        validate_remote_url("https://assets.example/image.png", settings)
    assert private.value.code == ErrorCode.ASSET_FETCH_DENIED
    with pytest.raises(SkillError):
        validate_remote_url("https://other.example/image.png", settings)
