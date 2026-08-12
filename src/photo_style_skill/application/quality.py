from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image, ImageStat, UnidentifiedImageError


@dataclass(frozen=True, slots=True)
class QualityDecision:
    valid: bool
    reason: str | None
    scores: dict[str, float | bool | str | None]


def basic_quality_check(data: bytes, expected_width: int, expected_height: int) -> QualityDecision:
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            rgb = image.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError):
        return QualityDecision(False, "quality_invalid", {"decodable": False})
    if rgb.size != (expected_width, expected_height):
        return QualityDecision(
            False,
            "quality_invalid",
            {"decodable": True, "dimensions_match": False},
        )
    variance = sum(ImageStat.Stat(rgb.resize((64, 64))).var) / 3.0
    valid = variance >= 0.25
    return QualityDecision(
        valid,
        None if valid else "quality_invalid",
        {"decodable": True, "dimensions_match": True, "pixel_variance": round(variance, 4)},
    )
