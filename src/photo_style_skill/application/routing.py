from __future__ import annotations

from photo_style_skill.config import Settings
from photo_style_skill.domain.provider import StyleTransferProvider
from photo_style_skill.providers.fake import FakeProvider
from photo_style_skill.providers.sdxl_ip_adapter_8gb.provider import SDXLIPAdapter8GBProvider


def build_provider(settings: Settings) -> StyleTransferProvider:
    if settings.provider == "fake":
        return FakeProvider(settings)
    return SDXLIPAdapter8GBProvider(settings)
