from __future__ import annotations

import hashlib
import io
import time
from typing import Any

from PIL import Image, ImageDraw, ImageStat

from photo_style_skill.application.embeddings import embedding_cache_key
from photo_style_skill.config import Settings
from photo_style_skill.domain.enums import ErrorCode, Quality
from photo_style_skill.domain.errors import CancelledError, SkillError
from photo_style_skill.domain.provider import (
    GenerationContext,
    PreparedRequest,
    ProviderCapabilities,
    ProviderImage,
    ProviderResult,
)
from photo_style_skill.domain.requests import CreateJobRequest


class FakeProvider:
    name = "fake"
    version = "1.0.0"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._ready = False
        self._cancelled: set[str] = set()
        self._embedding_cache: dict[str, tuple[float, float, float]] = {}
        self._embedding_cache_hits = 0

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            multi_style=True,
            preserve_layout=True,
            recompose=True,
            per_request_training=False,
            max_width=768,
            max_height=768,
            recommended_vram_gb=0,
            embedding_cache=True,
            license_labels=("test-only",),
            qualities=(Quality.PREVIEW, Quality.STANDARD, Quality.HIGH),
        )

    def load(self) -> None:
        self._ready = True

    def is_ready(self) -> bool:
        return self._ready

    def estimate(self, request: CreateJobRequest) -> dict[str, Any]:
        return {"quality": request.quality.value, "eta": "test provider; no production ETA"}

    def generate(self, request: PreparedRequest, context: GenerationContext) -> ProviderResult:
        if not self._ready:
            raise SkillError(ErrorCode.MODEL_NOT_READY, "The Fake Provider is not loaded.", True)
        behavior = (
            request.request.metadata.get("fake_behavior")
            if self.settings.allow_fake_faults
            else None
        )
        if behavior == "fail":
            raise SkillError(ErrorCode.GENERATION_FAILED, "Injected Fake Provider failure.")
        if behavior == "oom":
            raise SkillError(ErrorCode.GENERATION_OUT_OF_MEMORY, "Injected out-of-memory failure.")
        delay = (
            float(request.request.metadata.get("fake_delay_seconds", 0))
            if self.settings.allow_fake_faults
            else 0
        )
        self._cooperative_delay(delay, context)
        with Image.open(io.BytesIO(request.content.data)) as source:
            content = source.convert("RGB")
        style_color = self._weighted_style_color(request)
        images: list[ProviderImage] = []
        for index in range(request.request.num_outputs):
            self._check_cancel(context)
            output = self._render(content, style_color, context.seed + index, request)
            buffer = io.BytesIO()
            output.save(buffer, format="PNG", optimize=True)
            images.append(
                ProviderImage(buffer.getvalue(), "image/png", output.width, output.height)
            )
            context.report_progress(30 + round(49 * (index + 1) / request.request.num_outputs))
        return ProviderResult(
            images=tuple(images),
            model_versions={
                "base_model_id": None,
                "base_model_revision": None,
                "adapter_id": None,
                "adapter_revision": None,
                "controlnet_id": None,
                "controlnet_revision": None,
                "accelerator_id": None,
                "accelerator_revision": None,
            },
            inference_parameters={
                **request.mapped_parameters,
                "provider_algorithm": "deterministic_color_overlay_v1",
                "seed": context.seed,
                "actual_steps": 1,
                "scheduler": "none",
                "actual_width": content.width,
                "actual_height": content.height,
            },
            warnings=("Fake Provider output is for integration testing only.",),
        )

    def cancel(self, job_id: str) -> None:
        self._cancelled.add(job_id)

    def health(self) -> dict[str, Any]:
        return {
            "ready": self._ready,
            "provider": self.name,
            "version": self.version,
            "embedding_cache_entries": len(self._embedding_cache),
            "embedding_cache_hits": self._embedding_cache_hits,
        }

    def close(self) -> None:
        self._ready = False
        self._cancelled.clear()
        self._embedding_cache.clear()

    def _weighted_style_color(self, request: PreparedRequest) -> tuple[int, int, int]:
        colors: list[tuple[float, float, float]] = []
        for style in request.styles:
            key = embedding_cache_key(
                tenant_id=request.tenant_id,
                image_sha256=style.sha256,
                preprocessing_version=str(style.preprocessing["version"]),
                encoder_version="fake-average-rgb-v1",
                adapter_revision=self.version,
            )
            color = self._embedding_cache.get(key)
            if color is None:
                with Image.open(io.BytesIO(style.data)) as image:
                    mean = ImageStat.Stat(image.convert("RGB").resize((32, 32))).mean
                    color = (mean[0], mean[1], mean[2])
                self._embedding_cache[key] = color
            else:
                self._embedding_cache_hits += 1
            colors.append(color)
        weighted = tuple(
            round(
                sum(
                    color[channel] * weight
                    for color, weight in zip(colors, request.style_weights, strict=True)
                )
            )
            for channel in range(3)
        )
        return weighted[0], weighted[1], weighted[2]

    def _render(
        self,
        content: Image.Image,
        style_color: tuple[int, int, int],
        seed: int,
        request: PreparedRequest,
    ) -> Image.Image:
        digest = hashlib.sha256(f"{seed}:{request.content.sha256}".encode()).digest()
        jittered = tuple(
            min(255, max(0, channel + digest[index] % 33 - 16))
            for index, channel in enumerate(style_color)
        )
        overlay = Image.new("RGB", content.size, jittered)
        alpha = 0.12 + 0.38 * request.request.style_strength
        output = Image.blend(content, overlay, alpha)
        draw = ImageDraw.Draw(output)
        border = max(2, min(output.size) // 96)
        draw.rectangle((0, 0, output.width - 1, output.height - 1), outline=jittered, width=border)
        stripe_spacing = max(32, min(output.size) // 5)
        stripe_alpha = int(20 + 30 * request.request.detail_strength)
        stripe_color = tuple((value + stripe_alpha) % 256 for value in jittered)
        for offset in range(-(output.height), output.width, stripe_spacing):
            draw.line(
                (offset, 0, offset + output.height, output.height), fill=stripe_color, width=1
            )
        return output

    def _cooperative_delay(self, seconds: float, context: GenerationContext) -> None:
        deadline = time.monotonic() + min(max(seconds, 0), 60)
        while time.monotonic() < deadline:
            self._check_cancel(context)
            time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))

    def _check_cancel(self, context: GenerationContext) -> None:
        if context.job_id in self._cancelled or context.is_cancelled():
            raise CancelledError()
