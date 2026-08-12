from __future__ import annotations

import base64
import binascii
from datetime import timedelta

from photo_style_skill.config import Settings
from photo_style_skill.domain.enums import ErrorCode
from photo_style_skill.domain.errors import SkillError
from photo_style_skill.domain.requests import AssetRef, CreateJobRequest, StyleReference
from photo_style_skill.infrastructure.security.images import inspect_image
from photo_style_skill.infrastructure.security.urls import download_remote_image
from photo_style_skill.infrastructure.storage.base import AssetStore


class AssetResolver:
    def __init__(self, store: AssetStore, settings: Settings) -> None:
        self.store = store
        self.settings = settings

    def materialize_request(self, request: CreateJobRequest) -> CreateJobRequest:
        content = self._materialize(request.content_image, "content-input")
        styles = [
            reference.model_copy(
                update={"image": self._materialize(reference.image, "style-input")}
            )
            for reference in request.style_images
        ]
        weights = request.normalized_style_weights()
        normalized_styles = [
            StyleReference(
                image=reference.image,
                weight=weights[index],
                description=reference.description,
                exclude_content=reference.exclude_content,
            )
            for index, reference in enumerate(styles)
        ]
        return request.model_copy(
            update={"content_image": content, "style_images": normalized_styles}
        )

    def _materialize(self, reference: AssetRef, kind: str) -> AssetRef:
        if reference.asset_id:
            data = self.store.get_bytes(reference.asset_id)
            inspect_image(data, self.settings)
            return AssetRef(asset_id=reference.asset_id)
        if reference.inline_base64 is not None:
            if not self.settings.allow_inline_base64:
                raise SkillError(ErrorCode.ASSET_FETCH_DENIED, "Inline base64 images are disabled.")
            try:
                data = base64.b64decode(reference.inline_base64, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise SkillError(
                    ErrorCode.INVALID_IMAGE, "The inline image is not valid base64."
                ) from exc
            if len(data) > self.settings.max_inline_bytes:
                raise SkillError(
                    ErrorCode.IMAGE_TOO_LARGE, "The inline image is larger than allowed."
                )
        elif reference.url is not None:
            data, _declared_type = download_remote_image(reference.url, self.settings)
        else:
            raise SkillError(ErrorCode.INVALID_REQUEST, "The asset reference is empty.")
        inspection = inspect_image(data, self.settings)
        info = self.store.put(
            data,
            inspection.media_type,
            timedelta(hours=self.settings.original_ttl_hours),
            kind,
        )
        return AssetRef(asset_id=info.asset_id)
