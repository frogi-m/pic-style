from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from photo_style_skill.domain.errors import SkillError
from photo_style_skill.infrastructure.storage.s3 import S3AssetStore


class _FakeS3Client:
    def __init__(self, endpoint_url: str) -> None:
        self.endpoint_url = endpoint_url
        self.expired = False
        self.deleted: list[str] = []

    def generate_presigned_url(
        self,
        operation: str,
        *,
        Params: dict[str, str],
        ExpiresIn: int,
    ) -> str:
        return (
            f"{self.endpoint_url}/{Params['Bucket']}/{Params['Key']}"
            f"?operation={operation}&expires={ExpiresIn}"
        )

    def head_object(self, *, Bucket: str, Key: str) -> dict[str, object]:
        del Bucket, Key
        now = datetime.now(UTC)
        return {
            "ContentType": "image/png",
            "ContentLength": 10,
            "Metadata": {
                "sha256": "a" * 64,
                "created-at": now.isoformat(),
                "expires-at": (
                    now + timedelta(minutes=-5 if self.expired else 5)
                ).isoformat(),
            },
        }

    def delete_object(self, *, Bucket: str, Key: str) -> None:
        del Bucket
        self.deleted.append(Key)


def test_presigned_urls_use_public_endpoint_while_storage_uses_internal_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clients: list[_FakeS3Client] = []

    def build_client(_service: str, *, endpoint_url: str, **_kwargs: Any) -> _FakeS3Client:
        client = _FakeS3Client(endpoint_url)
        clients.append(client)
        return client

    monkeypatch.setitem(sys.modules, "boto3", SimpleNamespace(client=build_client))
    store = S3AssetStore(
        endpoint_url="http://minio:9000",
        public_endpoint_url="http://localhost:9000",
        bucket="photo-style",
        region="us-east-1",
        access_key_id="local",
        secret_access_key="local-secret",
    )

    url = store.create_signed_url("result_123.png", expires_in=timedelta(seconds=60))

    assert clients[0].endpoint_url == "http://minio:9000"
    assert url.startswith("http://localhost:9000/photo-style/result_123.png")

    clients[0].expired = True
    with pytest.raises(SkillError, match="expired"):
        store.head("expired.png")
    assert clients[0].deleted == ["expired.png"]
