from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


def test_compose_uses_shared_s3_store_and_ordered_initialization() -> None:
    compose = yaml.safe_load(Path("docker-compose.yml").read_text(encoding="utf-8"))
    services: dict[str, Any] = compose["services"]
    environment = compose["x-app-environment"]

    assert environment["PHOTO_STYLE_ASSET_BACKEND"] == "s3"
    assert (
        environment["PHOTO_STYLE_PUBLIC_BASE_URL"]
        == "http://localhost:${PHOTO_STYLE_API_PORT:-18000}"
    )
    assert environment["PHOTO_STYLE_S3_ENDPOINT_URL"] == "http://minio:9000"
    assert environment["PHOTO_STYLE_S3_PUBLIC_ENDPOINT_URL"] == "http://localhost:9000"
    assert environment["PHOTO_STYLE_RATE_LIMIT_BACKEND"] == "redis"
    assert services["minio-init"]["image"] == "minio/mc:RELEASE.2025-07-21T05-28-08Z"
    assert services["migrate"]["command"][-2:] == ["upgrade", "head"]
    assert services["api"]["ports"] == [
        "127.0.0.1:${PHOTO_STYLE_API_PORT:-18000}:8000"
    ]
    assert services["api"]["healthcheck"]["test"][:2] == ["CMD", "python"]

    for service_name in ("postgres", "redis", "minio", "api"):
        for published_port in services[service_name]["ports"]:
            assert published_port.startswith("127.0.0.1:")

    for service_name in ("api", "fake-worker"):
        dependencies = services[service_name]["depends_on"]
        assert dependencies["migrate"]["condition"] == "service_completed_successfully"
        assert dependencies["minio-init"]["condition"] == "service_completed_successfully"


def test_container_images_install_the_s3_runtime_extra() -> None:
    for dockerfile in ("Dockerfile.api", "Dockerfile.worker"):
        content = Path(dockerfile).read_text(encoding="utf-8")
        assert 'pip install --no-cache-dir ".[s3]"' in content
