from __future__ import annotations

import io
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from photo_style_skill.api.app import create_app
from photo_style_skill.config import Settings


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    root = tmp_path
    return Settings(
        environment="test",
        database_url=f"sqlite:///{root / 'jobs.sqlite3'}",
        asset_root=root / "assets",
        public_base_url="http://testserver",
        queue_backend="inprocess",
        provider="fake",
        allow_inline_base64=False,
        allow_fake_faults=True,
        max_download_bytes=2 * 1024 * 1024,
        max_image_pixels=2_000_000,
    )


@pytest.fixture
def client(test_settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(test_settings)) as test_client:
        yield test_client


@pytest.fixture
def png_bytes() -> Callable[[tuple[int, int, int], tuple[int, int]], bytes]:
    def build(color: tuple[int, int, int], size: tuple[int, int]) -> bytes:
        stream = io.BytesIO()
        Image.new("RGB", size, color).save(stream, format="PNG")
        return stream.getvalue()

    return build
