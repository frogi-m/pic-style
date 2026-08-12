from __future__ import annotations

import hashlib
import io
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, BinaryIO, cast

from photo_style_skill.domain.enums import ErrorCode
from photo_style_skill.domain.errors import SkillError
from photo_style_skill.infrastructure.storage.base import AssetInfo


class S3AssetStore:
    """S3-compatible store with lazy boto3 import so local tests need no S3 dependency."""

    def __init__(
        self,
        *,
        endpoint_url: str,
        public_endpoint_url: str | None,
        bucket: str,
        region: str,
        access_key_id: str | None,
        secret_access_key: str | None,
    ) -> None:
        try:
            import boto3
        except ImportError as exc:
            raise RuntimeError("Install the 's3' extra to use S3 storage") from exc
        self.bucket = bucket
        client_options = {
            "region_name": region,
            "aws_access_key_id": access_key_id,
            "aws_secret_access_key": secret_access_key,
        }
        self.client: Any = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            **client_options,
        )
        self._url_client: Any = (
            boto3.client("s3", endpoint_url=public_endpoint_url, **client_options)
            if public_endpoint_url
            else self.client
        )

    def put(self, data: bytes, media_type: str, ttl: timedelta, kind: str) -> AssetInfo:
        asset_id = f"{kind}_{uuid.uuid4().hex}"
        created_at = datetime.now(UTC)
        expires_at = created_at + ttl
        digest = hashlib.sha256(data).hexdigest()
        self.client.put_object(
            Bucket=self.bucket,
            Key=asset_id,
            Body=data,
            ContentType=media_type,
            Metadata={
                "sha256": digest,
                "created-at": created_at.isoformat(),
                "expires-at": expires_at.isoformat(),
            },
        )
        return AssetInfo(asset_id, media_type, len(data), digest, created_at, expires_at)

    def get_stream(self, asset_id: str) -> BinaryIO:
        return cast(BinaryIO, io.BytesIO(self.get_bytes(asset_id)))

    def get_bytes(self, asset_id: str) -> bytes:
        self.head(asset_id)
        try:
            return cast(
                bytes, self.client.get_object(Bucket=self.bucket, Key=asset_id)["Body"].read()
            )
        except self.client.exceptions.NoSuchKey as exc:
            raise SkillError(
                ErrorCode.ASSET_NOT_FOUND, "The referenced asset does not exist."
            ) from exc

    def head(self, asset_id: str) -> AssetInfo:
        try:
            raw = self.client.head_object(Bucket=self.bucket, Key=asset_id)
        except self.client.exceptions.ClientError as exc:
            raise SkillError(
                ErrorCode.ASSET_NOT_FOUND, "The referenced asset does not exist."
            ) from exc
        metadata = raw.get("Metadata", {})
        info = AssetInfo(
            asset_id=asset_id,
            media_type=str(raw["ContentType"]),
            size_bytes=int(raw["ContentLength"]),
            sha256=str(metadata["sha256"]),
            created_at=datetime.fromisoformat(str(metadata["created-at"])),
            expires_at=datetime.fromisoformat(str(metadata["expires-at"])),
        )
        if info.expires_at <= datetime.now(UTC):
            self.delete(asset_id)
            raise SkillError(ErrorCode.ASSET_NOT_FOUND, "The referenced asset has expired.")
        return info

    def delete(self, asset_id: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=asset_id)

    def create_signed_url(self, asset_id: str, expires_in: timedelta) -> str:
        self.head(asset_id)
        return cast(
            str,
            self._url_client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": asset_id},
                ExpiresIn=int(expires_in.total_seconds()),
            ),
        )

    def exists(self, asset_id: str) -> bool:
        try:
            self.head(asset_id)
        except SkillError:
            return False
        return True

    def purge_expired(self) -> int:
        removed = 0
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket):
            for item in page.get("Contents", []):
                asset_id = str(item["Key"])
                try:
                    self.head(asset_id)
                except SkillError as exc:
                    if exc.code != ErrorCode.ASSET_NOT_FOUND:
                        raise
                    removed += 1
        return removed

    def ping(self) -> bool:
        self.client.head_bucket(Bucket=self.bucket)
        return True
