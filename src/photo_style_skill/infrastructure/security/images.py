from __future__ import annotations

import hashlib
import io
import math
import warnings
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

from photo_style_skill.config import Settings
from photo_style_skill.domain.enums import ErrorCode, Quality
from photo_style_skill.domain.errors import SkillError
from photo_style_skill.domain.provider import PreparedImage
from photo_style_skill.domain.requests import CreateJobRequest

_ALLOWED_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
_QUALITY_LIMITS: dict[Quality, tuple[int, int]] = {
    Quality.PREVIEW: (640, 400_000),
    Quality.STANDARD: (768, 600_000),
    Quality.HIGH: (768, 600_000),
}


@dataclass(frozen=True, slots=True)
class ImageInspection:
    media_type: str
    width: int
    height: int
    format_name: str


def inspect_image(data: bytes, settings: Settings) -> ImageInspection:
    if len(data) > settings.max_download_bytes:
        raise SkillError(ErrorCode.IMAGE_TOO_LARGE, "The image file is larger than allowed.")
    previous_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = settings.max_image_pixels
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            try:
                with Image.open(io.BytesIO(data)) as image:
                    format_name = image.format or ""
                    width, height = image.size
                    image.verify()
            except Image.DecompressionBombError as exc:
                raise SkillError(
                    ErrorCode.IMAGE_TOO_LARGE, "The image has too many pixels."
                ) from exc
            except Image.DecompressionBombWarning as exc:
                raise SkillError(
                    ErrorCode.IMAGE_TOO_LARGE, "The image has too many pixels."
                ) from exc
            except (UnidentifiedImageError, OSError, ValueError) as exc:
                raise SkillError(
                    ErrorCode.INVALID_IMAGE, "The image cannot be decoded safely."
                ) from exc
    finally:
        Image.MAX_IMAGE_PIXELS = previous_limit
    media_type = _ALLOWED_FORMATS.get(format_name)
    if media_type is None:
        raise SkillError(
            ErrorCode.UNSUPPORTED_IMAGE_FORMAT, "Only JPEG, PNG, and WebP are supported."
        )
    if min(width, height) < settings.min_image_side:
        raise SkillError(ErrorCode.IMAGE_TOO_SMALL, "The image dimensions are too small.")
    if width * height > settings.max_image_pixels:
        raise SkillError(ErrorCode.IMAGE_TOO_LARGE, "The image has too many pixels.")
    return ImageInspection(media_type, width, height, format_name)


def normalize_content(data: bytes, request: CreateJobRequest, settings: Settings) -> PreparedImage:
    inspection = inspect_image(data, settings)
    image = _decode_rgb(data, settings)
    target = _content_dimensions(image.width, image.height, request)
    if request.output_size and request.output_size.width and request.output_size.height:
        source_ratio = image.width / image.height
        requested_ratio = request.output_size.width / request.output_size.height
        if abs(source_ratio - requested_ratio) / source_ratio > 0.02:
            raise SkillError(
                ErrorCode.INVALID_REQUEST,
                "Explicit output width and height must preserve the content image aspect ratio.",
            )
    if image.size != target:
        image = image.resize(target, Image.Resampling.LANCZOS)
    encoded = _encode_png(image)
    return PreparedImage(
        data=encoded,
        media_type="image/png",
        sha256=hashlib.sha256(encoded).hexdigest(),
        width=image.width,
        height=image.height,
        preprocessing={
            "version": "content_rgb_exif_strip_v1",
            "source_format": inspection.format_name,
            "source_size": [inspection.width, inspection.height],
            "target_size": [image.width, image.height],
            "resize": "lanczos_no_crop",
            "exif_removed": True,
        },
    )


def normalize_style(data: bytes, settings: Settings, square_size: int = 512) -> PreparedImage:
    inspection = inspect_image(data, settings)
    image = _decode_rgb(data, settings)
    scale = min(square_size / image.width, square_size / image.height)
    resized = image.resize(
        (max(1, round(image.width * scale)), max(1, round(image.height * scale))),
        Image.Resampling.LANCZOS,
    )
    edge = ImageOps.expand(resized, border=1)
    sample = edge.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
    canvas = Image.new("RGB", (square_size, square_size), sample)
    offset = ((square_size - resized.width) // 2, (square_size - resized.height) // 2)
    canvas.paste(resized, offset)
    encoded = _encode_png(canvas)
    return PreparedImage(
        data=encoded,
        media_type="image/png",
        sha256=hashlib.sha256(encoded).hexdigest(),
        width=canvas.width,
        height=canvas.height,
        preprocessing={
            "version": "style_square_pad_v1",
            "source_format": inspection.format_name,
            "source_size": [inspection.width, inspection.height],
            "target_size": [square_size, square_size],
            "resize": "lanczos_contain",
            "padding": "edge_average",
            "offset": list(offset),
            "exif_removed": True,
        },
    )


def _decode_rgb(data: bytes, settings: Settings) -> Image.Image:
    previous_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = settings.max_image_pixels
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as source:
                source.load()
                return ImageOps.exif_transpose(source).convert("RGB")
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise SkillError(ErrorCode.IMAGE_TOO_LARGE, "The image has too many pixels.") from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise SkillError(ErrorCode.INVALID_IMAGE, "The image cannot be decoded safely.") from exc
    finally:
        Image.MAX_IMAGE_PIXELS = previous_limit


def _content_dimensions(width: int, height: int, request: CreateJobRequest) -> tuple[int, int]:
    if request.output_size and request.output_size.width and request.output_size.height:
        return request.output_size.width, request.output_size.height
    max_edge, pixel_budget = _QUALITY_LIMITS[request.quality]
    if request.output_size and request.output_size.long_edge:
        max_edge = request.output_size.long_edge
    scale = min(1.0, max_edge / max(width, height), math.sqrt(pixel_budget / (width * height)))
    scaled_width = max(64, round(width * scale))
    scaled_height = max(64, round(height * scale))
    if scaled_width >= scaled_height:
        target_width = max(64, min(max_edge, round(scaled_width / 64) * 64))
        target_height = max(64, round((target_width * height / width) / 64) * 64)
    else:
        target_height = max(64, min(max_edge, round(scaled_height / 64) * 64))
        target_width = max(64, round((target_height * width / height) / 64) * 64)
    return min(768, target_width), min(768, target_height)


def _encode_png(image: Image.Image) -> bytes:
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()
