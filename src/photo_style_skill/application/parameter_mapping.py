from __future__ import annotations

from typing import Any

from photo_style_skill.domain.enums import Quality, TransferMode
from photo_style_skill.domain.requests import CreateJobRequest

_DEFAULTS: dict[Quality, dict[str, Any]] = {
    Quality.PREVIEW: {
        "path": "base_preview_fallback_v1",
        "steps": 12,
        "max_long_edge": 640,
        "pixel_budget": 400_000,
        "quality_retry": False,
    },
    Quality.STANDARD: {
        "path": "base_sdxl_v1",
        "steps": 16,
        "max_long_edge": 768,
        "pixel_budget": 600_000,
        "quality_retry": True,
    },
    Quality.HIGH: {
        "path": "base_sdxl_v1",
        "steps": 22,
        "max_long_edge": 768,
        "pixel_budget": 600_000,
        "quality_retry": True,
    },
}


def map_parameters(request: CreateJobRequest) -> dict[str, Any]:
    profile = dict(_DEFAULTS[request.quality])
    # The local fixed-pair sweep found 0.85 to be the safest default region: lower
    # values under-transfer paint texture, while values near 1.2 can copy reference
    # artifacts. Keep the public 0..1 control useful without entering that range.
    style_scale = _clip(0.35 + 0.72 * request.style_strength, 0.35, 1.07)
    if request.mode == TransferMode.PRESERVE_LAYOUT:
        denoise = (
            0.24
            + 0.45 * (1.0 - request.content_strength)
            + 0.06 * (1.0 - request.detail_strength)
            + 0.10 * request.style_strength
        )
        denoise = _clip(denoise, 0.24, 0.52)
    else:
        denoise = 0.48 + 0.27 * (1.0 - request.content_strength) + 0.08 * request.style_strength
        denoise = _clip(denoise, 0.45, 0.82)
    guidance_scale = _clip(5.0 + 1.4 * request.style_strength, 5.0, 6.4)
    profile.update(
        {
            "mapping_version": "business_to_sdxl_v2_fixed_pair_tuned",
            "style_scale": round(style_scale, 4),
            "denoise_strength": round(denoise, 4),
            "guidance_scale": round(guidance_scale, 4),
            "detail_preservation": round(_clip(0.4 + 0.6 * request.detail_strength, 0.4, 1.0), 4),
            "controlnet_enabled": False,
            "controlnet_scale": None,
            "lcm_preview_requested": request.quality == Quality.PREVIEW,
            "lcm_preview_validated": False,
            "scheduler": "DPMSolverMultistepScheduler",
        }
    )
    return profile


def retry_parameters(parameters: dict[str, Any], reason: str) -> dict[str, Any]:
    updated = dict(parameters)
    if reason == "content_drift":
        updated["denoise_strength"] = round(
            _clip(float(updated["denoise_strength"]) - 0.08, 0.24, 0.82), 4
        )
    elif reason == "style_weak":
        updated["style_scale"] = round(
            _clip(float(updated["style_scale"]) + 0.1, 0.35, 1.07), 4
        )
    elif reason == "oom":
        updated["max_long_edge"] = min(int(updated["max_long_edge"]), 512)
        updated["pixel_budget"] = min(int(updated["pixel_budget"]), 300_000)
    updated["retry_reason"] = reason
    return updated


def should_retry(quality: Quality, retry_count: int, reason: str, cancelled: bool) -> bool:
    if cancelled or quality == Quality.PREVIEW or retry_count >= 1:
        return False
    return reason in {"content_drift", "style_weak", "oom", "quality_invalid"}


def _clip(value: float, minimum: float, maximum: float) -> float:
    return min(maximum, max(minimum, value))
