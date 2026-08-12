from __future__ import annotations

import argparse
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter


def _vertical_gradient(
    size: tuple[int, int],
    top: tuple[int, int, int],
    bottom: tuple[int, int, int],
) -> Image.Image:
    width, height = size
    image = Image.new("RGB", size)
    draw = ImageDraw.Draw(image)
    for y in range(height):
        ratio = y / max(1, height - 1)
        color = tuple(round(a * (1 - ratio) + b * ratio) for a, b in zip(top, bottom, strict=True))
        draw.line((0, y, width, y), fill=color)
    return image


def create_content() -> Image.Image:
    image = _vertical_gradient((1024, 640), (91, 157, 213), (241, 197, 133))
    draw = ImageDraw.Draw(image)
    draw.ellipse((770, 55, 895, 180), fill=(250, 219, 124))
    draw.polygon(((0, 365), (220, 155), (390, 365)), fill=(67, 92, 112))
    draw.polygon(((205, 365), (505, 105), (755, 365)), fill=(54, 76, 99))
    draw.polygon(((585, 365), (825, 205), (1024, 365)), fill=(77, 103, 115))
    draw.polygon(((415, 182), (505, 105), (578, 182)), fill=(224, 229, 221))
    draw.rectangle((0, 365, 1024, 640), fill=(45, 121, 139))
    for y in range(390, 640, 34):
        draw.line((0, y, 1024, y - 22), fill=(108, 179, 180), width=4)
    draw.rectangle((662, 317, 838, 470), fill=(205, 154, 101))
    draw.polygon(((630, 325), (750, 240), (870, 325)), fill=(113, 55, 48))
    draw.rectangle((730, 377, 775, 470), fill=(78, 58, 50))
    draw.rectangle((680, 350, 720, 390), fill=(187, 220, 226))
    draw.rectangle((792, 350, 832, 390), fill=(187, 220, 226))
    draw.rectangle((170, 285, 202, 470), fill=(75, 58, 43))
    for center, radius in (((185, 265), 78), ((130, 315), 60), ((235, 320), 62)):
        x, y = center
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=(52, 112, 65))
    draw.ellipse((470, 355, 500, 385), fill=(224, 172, 139))
    draw.rectangle((477, 384, 493, 470), fill=(49, 54, 64))
    draw.line((485, 410, 455, 445), fill=(49, 54, 64), width=9)
    draw.line((485, 410, 515, 445), fill=(49, 54, 64), width=9)
    draw.line((482, 468, 462, 535), fill=(49, 54, 64), width=10)
    draw.line((490, 468, 515, 535), fill=(49, 54, 64), width=10)
    return image


def create_style() -> Image.Image:
    randomizer = random.Random(1701)
    image = _vertical_gradient((720, 960), (32, 24, 51), (199, 84, 69))
    draw = ImageDraw.Draw(image, "RGBA")
    palette = (
        (236, 183, 79, 150),
        (44, 185, 177, 145),
        (187, 67, 119, 150),
        (71, 82, 163, 155),
        (243, 220, 171, 130),
    )
    for _ in range(90):
        x = randomizer.randint(-120, 720)
        y = randomizer.randint(-80, 960)
        length = randomizer.randint(90, 340)
        width = randomizer.randint(8, 42)
        color = randomizer.choice(palette)
        draw.line((x, y, x + length, y - length // 3), fill=color, width=width)
    for _ in range(35):
        x = randomizer.randint(-80, 680)
        y = randomizer.randint(-80, 920)
        radius = randomizer.randint(30, 150)
        draw.ellipse((x, y, x + radius, y + radius), outline=randomizer.choice(palette), width=12)
    return image.filter(ImageFilter.GaussianBlur(radius=1.2))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create a deterministic non-acceptance GPU diagnostic pair."
    )
    parser.add_argument("--output-dir", type=Path, default=Path("benchmark-results/synthetic-pair"))
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    content_path = args.output_dir / "content.png"
    style_path = args.output_dir / "style.png"
    create_content().save(content_path)
    create_style().save(style_path)
    print(f"Wrote diagnostic-only pair: {content_path} and {style_path}")


if __name__ == "__main__":
    main()
