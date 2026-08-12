from __future__ import annotations

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict

from photo_style_skill.api.dependencies import AppContainer, get_container, require_agent_access
from photo_style_skill.domain.enums import ErrorCode
from photo_style_skill.domain.errors import SkillError
from photo_style_skill.infrastructure.security.images import inspect_image

router = APIRouter(prefix="/v1/assets", tags=["assets"])


class AssetUploadResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_id: str
    media_type: str
    size_bytes: int
    sha256: str
    expires_at: str


@router.post("", response_model=AssetUploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_asset(
    container: Annotated[AppContainer, Depends(get_container)],
    _tenant_id: Annotated[str, Depends(require_agent_access)],
    file: Annotated[UploadFile, File()],
) -> AssetUploadResponse:
    data = await file.read(container.settings.max_download_bytes + 1)
    if len(data) > container.settings.max_download_bytes:
        raise SkillError(ErrorCode.IMAGE_TOO_LARGE, "The image file is larger than allowed.")
    inspection = inspect_image(data, container.settings)
    info = container.store.put(
        data,
        inspection.media_type,
        timedelta(hours=container.settings.original_ttl_hours),
        "upload",
    )
    return AssetUploadResponse(
        asset_id=info.asset_id,
        media_type=info.media_type,
        size_bytes=info.size_bytes,
        sha256=info.sha256,
        expires_at=info.expires_at.isoformat(),
    )


@router.get("/{asset_id}")
def download_asset(
    asset_id: str,
    container: Annotated[AppContainer, Depends(get_container)],
    _tenant_id: Annotated[str, Depends(require_agent_access)],
) -> Response:
    info = container.store.head(asset_id)
    return Response(
        content=container.store.get_bytes(asset_id),
        media_type=info.media_type,
        headers={"Cache-Control": "private, max-age=60", "X-Content-Type-Options": "nosniff"},
    )
