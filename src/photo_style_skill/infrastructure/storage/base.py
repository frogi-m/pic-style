from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import BinaryIO, Protocol


@dataclass(frozen=True, slots=True)
class AssetInfo:
    asset_id: str
    media_type: str
    size_bytes: int
    sha256: str
    created_at: datetime
    expires_at: datetime


class AssetStore(Protocol):
    def put(self, data: bytes, media_type: str, ttl: timedelta, kind: str) -> AssetInfo: ...

    def get_stream(self, asset_id: str) -> BinaryIO: ...

    def get_bytes(self, asset_id: str) -> bytes: ...

    def head(self, asset_id: str) -> AssetInfo: ...

    def delete(self, asset_id: str) -> None: ...

    def create_signed_url(self, asset_id: str, expires_in: timedelta) -> str: ...

    def exists(self, asset_id: str) -> bool: ...

    def purge_expired(self) -> int: ...

    def ping(self) -> bool: ...
