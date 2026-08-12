from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import BinaryIO, cast

from photo_style_skill.domain.enums import ErrorCode
from photo_style_skill.domain.errors import SkillError
from photo_style_skill.infrastructure.storage.base import AssetInfo

_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_MEDIA_EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


class LocalAssetStore:
    """Opaque-ID local store; callers can never turn an asset reference into a filesystem path."""

    def __init__(self, root: Path, public_base_url: str) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.public_base_url = public_base_url.rstrip("/")

    def put(self, data: bytes, media_type: str, ttl: timedelta, kind: str) -> AssetInfo:
        extension = _MEDIA_EXTENSIONS.get(media_type)
        if extension is None:
            raise SkillError(
                ErrorCode.UNSUPPORTED_IMAGE_FORMAT, "The output image format is unsupported."
            )
        safe_kind = re.sub(r"[^a-z0-9-]", "-", kind.lower()).strip("-") or "asset"
        asset_id = f"{safe_kind}_{uuid.uuid4().hex}.{extension}"
        created_at = datetime.now(UTC)
        info = AssetInfo(
            asset_id=asset_id,
            media_type=media_type,
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            created_at=created_at,
            expires_at=created_at + ttl,
        )
        destination = self._asset_path(asset_id)
        metadata_path = self._metadata_path(asset_id)
        self._atomic_write(destination, data)
        self._atomic_write(
            metadata_path,
            json.dumps(
                {
                    "asset_id": info.asset_id,
                    "media_type": info.media_type,
                    "size_bytes": info.size_bytes,
                    "sha256": info.sha256,
                    "created_at": info.created_at.isoformat(),
                    "expires_at": info.expires_at.isoformat(),
                },
                separators=(",", ":"),
            ).encode(),
        )
        return info

    def get_stream(self, asset_id: str) -> BinaryIO:
        self._require_live(asset_id)
        return cast(BinaryIO, self._asset_path(asset_id).open("rb"))

    def get_bytes(self, asset_id: str) -> bytes:
        self._require_live(asset_id)
        return self._asset_path(asset_id).read_bytes()

    def head(self, asset_id: str) -> AssetInfo:
        return self._require_live(asset_id)

    def delete(self, asset_id: str) -> None:
        path = self._asset_path(asset_id)
        metadata = self._metadata_path(asset_id)
        path.unlink(missing_ok=True)
        metadata.unlink(missing_ok=True)

    def create_signed_url(self, asset_id: str, expires_in: timedelta) -> str:
        del expires_in
        self._require_live(asset_id)
        return f"{self.public_base_url}/v1/assets/{asset_id}"

    def exists(self, asset_id: str) -> bool:
        try:
            self._require_live(asset_id)
        except SkillError:
            return False
        return True

    def purge_expired(self) -> int:
        removed = 0
        now = datetime.now(UTC)
        for metadata_path in self.root.glob("*.json"):
            try:
                raw = json.loads(metadata_path.read_text(encoding="utf-8"))
                asset_id = str(raw["asset_id"])
                expires_at = datetime.fromisoformat(str(raw["expires_at"]))
                self._asset_path(asset_id)
            except (KeyError, TypeError, ValueError, OSError, json.JSONDecodeError, SkillError):
                continue
            if expires_at <= now:
                self.delete(asset_id)
                removed += 1
        return removed

    def ping(self) -> bool:
        self.root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=self.root):
            return True

    def _require_live(self, asset_id: str) -> AssetInfo:
        path = self._asset_path(asset_id)
        metadata_path = self._metadata_path(asset_id)
        if not path.is_file() or not metadata_path.is_file():
            raise SkillError(ErrorCode.ASSET_NOT_FOUND, "The referenced asset does not exist.")
        try:
            raw = json.loads(metadata_path.read_text(encoding="utf-8"))
            info = AssetInfo(
                asset_id=str(raw["asset_id"]),
                media_type=str(raw["media_type"]),
                size_bytes=int(raw["size_bytes"]),
                sha256=str(raw["sha256"]),
                created_at=datetime.fromisoformat(str(raw["created_at"])),
                expires_at=datetime.fromisoformat(str(raw["expires_at"])),
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise SkillError(ErrorCode.STORAGE_FAILED, "The asset metadata is invalid.") from exc
        if info.expires_at <= datetime.now(UTC):
            self.delete(asset_id)
            raise SkillError(ErrorCode.ASSET_NOT_FOUND, "The referenced asset has expired.")
        return info

    def _asset_path(self, asset_id: str) -> Path:
        if not _SAFE_ID.fullmatch(asset_id):
            raise SkillError(ErrorCode.ASSET_NOT_FOUND, "The referenced asset does not exist.")
        path = (self.root / asset_id).resolve()
        if path.parent != self.root:
            raise SkillError(ErrorCode.ASSET_FETCH_DENIED, "The asset reference was denied.")
        return path

    def _metadata_path(self, asset_id: str) -> Path:
        return self._asset_path(asset_id).with_suffix(self._asset_path(asset_id).suffix + ".json")

    @staticmethod
    def _atomic_write(path: Path, data: bytes) -> None:
        descriptor, temporary_name = tempfile.mkstemp(prefix=".write-", dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_name, path)
        finally:
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass
