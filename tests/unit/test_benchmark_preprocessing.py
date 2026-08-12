from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from scripts.benchmark_local import _prepare_images, _scheduler_steps_for_effective_steps


def test_benchmark_preprocessing_preserves_aspect_ratio_and_pads_style(tmp_path: Path) -> None:
    content_path = tmp_path / "content.png"
    style_path = tmp_path / "style.png"
    Image.new("RGB", (400, 200), "white").save(content_path)
    style_source = Image.new("RGB", (400, 100), "red")
    ImageDraw.Draw(style_source).rectangle((200, 0, 399, 99), fill="blue")
    style_source.save(style_path)

    content, style = _prepare_images(content_path, style_path, 512)

    assert content.size == (512, 256)
    assert style.size == (512, 512)
    left_pixel = style.getpixel((8, 256))
    right_pixel = style.getpixel((503, 256))
    assert isinstance(left_pixel, tuple)
    assert isinstance(right_pixel, tuple)
    assert left_pixel[0] > 200
    assert right_pixel[2] > 200
    assert style.getpixel((256, 8)) != style.getpixel((256, 256))


def test_scheduler_step_budget_produces_requested_effective_img2img_steps() -> None:
    assert _scheduler_steps_for_effective_steps(4, 0.35) == 12
    assert int(_scheduler_steps_for_effective_steps(6, 0.35) * 0.35) == 6
    assert int(_scheduler_steps_for_effective_steps(16, 0.35) * 0.35) == 16
