from __future__ import annotations

import os
from collections.abc import Callable

import pytest

from photo_style_skill.application.parameter_mapping import map_parameters
from photo_style_skill.config import Settings
from photo_style_skill.domain.enums import Quality
from photo_style_skill.domain.provider import GenerationContext, PreparedRequest
from photo_style_skill.domain.requests import AssetRef, CreateJobRequest, StyleReference
from photo_style_skill.infrastructure.security.images import normalize_content, normalize_style
from photo_style_skill.providers.sdxl_ip_adapter_8gb.provider import SDXLIPAdapter8GBProvider


@pytest.mark.gpu
@pytest.mark.slow
def test_real_provider_loads_and_generates(
    png_bytes: Callable[[tuple[int, int, int], tuple[int, int]], bytes],
) -> None:
    if os.getenv("PHOTO_STYLE_RUN_GPU_TESTS") != "1":
        pytest.skip("set PHOTO_STYLE_RUN_GPU_TESTS=1 after preparing pinned local weights")
    build_png = png_bytes
    request = CreateJobRequest(
        content_image=AssetRef(asset_id="content.png"),
        style_images=[StyleReference(image=AssetRef(asset_id="style.png"))],
        prompt="oil painting, expressive brushwork",
        quality=Quality.PREVIEW,
        seed=1701,
    )
    settings = Settings(provider="sdxl_ip_adapter_8gb_v1", queue_backend="celery")
    content = normalize_content(build_png((210, 170, 90), (384, 512)), request, settings)
    style = normalize_style(build_png((30, 90, 190), (512, 512)), settings)

    prepared = PreparedRequest(
        tenant_id="gpu-smoke",
        request=request,
        content=content,
        styles=(style,),
        style_weights=(1.0,),
        prompt=request.prompt,
        negative_prompt=request.negative_prompt,
        mapped_parameters=map_parameters(request),
    )
    provider = SDXLIPAdapter8GBProvider(settings)
    try:
        provider.load()
        result = provider.generate(
            prepared,
            GenerationContext(
                job_id="gpu-smoke",
                seed=1701,
                is_cancelled=lambda: False,
                report_progress=lambda _progress: None,
            ),
        )
        assert len(result.images) == 1
        assert result.images[0].width == content.width
        assert result.images[0].height == content.height
        assert result.inference_parameters["actual_steps"] == [12]
    finally:
        provider.close()
