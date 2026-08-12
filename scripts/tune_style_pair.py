from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageOps

from photo_style_skill.model_manifest import load_model_manifest
from scripts.benchmark_local import (
    _load_combined_pipeline,
    _preflight,
    _run_case,
)

PROMPTS = {
    "architectural_impasto": (
        "architectural oil painting of the same yellow wooden house, preserve the exact "
        "facade, roofline, windows, doorway and frontal composition, expressive thick "
        "impasto brushstrokes, palette knife texture, visible canvas texture, vivid "
        "ultramarine blue, warm ochre, cadmium orange and deep evergreen accents"
    ),
    "plein_air_impasto": (
        "plein-air oil painting of the same yellow wooden house, exact frontal architecture "
        "and proportions, bold hand-painted edges, layered impasto, dynamic palette knife "
        "strokes, rich blue shadows, warm golden facade, autumn red and green accents, "
        "fine-art canvas"
    ),
    "faithful_impasto": (
        "faithful oil painting of the same yellow wooden house, retain the roof geometry, "
        "attic window, three front windows, left entrance, fences, young tree and composition, "
        "no architectural additions, expressive impasto, palette-knife brushwork, hand-painted "
        "edges, layered pigment, blue, ochre, orange and evergreen palette"
    ),
    "structure_first_impasto": (
        "faithful oil painting of the exact same yellow wooden house, preserve the roof, "
        "four windows and frontal composition, thick expressive impasto, palette knife "
        "strokes, visible canvas texture, vivid blue, ochre, orange and evergreen pigments"
    ),
}

NEGATIVE_PROMPT = (
    "photograph, photorealistic, warped architecture, bent roof, crooked windows, extra "
    "windows, duplicate tree, melted details, text, letters, numbers, watermark, signature, "
    "logo, low contrast, blur"
)

BROAD_CANDIDATES: tuple[tuple[str, float, float, float], ...] = (
    ("architectural_impasto", 0.85, 0.38, 5.0),
    ("architectural_impasto", 1.05, 0.40, 5.0),
    ("architectural_impasto", 1.20, 0.42, 5.0),
    ("architectural_impasto", 1.05, 0.46, 5.0),
    ("architectural_impasto", 1.20, 0.46, 5.0),
    ("architectural_impasto", 1.35, 0.46, 5.0),
    ("plein_air_impasto", 0.95, 0.42, 5.0),
    ("plein_air_impasto", 1.10, 0.44, 5.0),
    ("plein_air_impasto", 1.20, 0.46, 5.0),
    ("plein_air_impasto", 1.10, 0.50, 5.0),
)

REFINE_CANDIDATES: tuple[tuple[str, float, float, float], ...] = (
    ("architectural_impasto", 1.10, 0.40, 4.5),
    ("architectural_impasto", 1.15, 0.42, 4.5),
    ("architectural_impasto", 1.20, 0.42, 4.5),
    ("architectural_impasto", 1.20, 0.42, 5.0),
    ("architectural_impasto", 1.20, 0.44, 4.5),
    ("faithful_impasto", 1.15, 0.42, 4.0),
    ("faithful_impasto", 1.20, 0.42, 4.5),
    ("faithful_impasto", 1.20, 0.44, 4.5),
)

ARTIFACT_RESISTANT_CANDIDATES: tuple[tuple[str, float, float, float], ...] = (
    ("structure_first_impasto", 0.55, 0.42, 6.0),
    ("structure_first_impasto", 0.70, 0.42, 6.0),
    ("structure_first_impasto", 0.85, 0.42, 6.0),
    ("structure_first_impasto", 0.70, 0.45, 6.0),
    ("structure_first_impasto", 0.85, 0.45, 6.0),
    ("structure_first_impasto", 0.95, 0.45, 5.5),
)


def _make_contact_sheet(cases: list[dict[str, Any]], output_path: Path) -> None:
    tiles: list[Image.Image] = []
    for index, case in enumerate(cases):
        with Image.open(case["output"]) as source:
            image = ImageOps.contain(source.convert("RGB"), (320, 320), Image.Resampling.LANCZOS)
        tile = Image.new("RGB", (340, 390), "white")
        tile.paste(image, ((340 - image.width) // 2, 10))
        draw = ImageDraw.Draw(tile)
        prompt_name = str(case["prompt_name"])
        draw.text((10, 335), f"{index:02d} {prompt_name}", fill="black")
        draw.text(
            (10, 353),
            f"IP={case['style_scale']:.2f} denoise={case['denoise_strength']:.2f} "
            f"CFG={case['guidance_scale']:.1f}",
            fill="black",
        )
        draw.text(
            (10, 371),
            f"content={case['content_similarity']:.3f} style={case['style_similarity']:.3f}",
            fill="black",
        )
        tiles.append(tile)

    columns = 2
    rows = (len(tiles) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * 340, rows * 390), (225, 225, 225))
    for index, tile in enumerate(tiles):
        sheet.paste(tile, ((index % columns) * 340, (index // columns) * 390))
    sheet.save(output_path)


def main() -> None:
    parser = argparse.ArgumentParser(description="Tune a fixed content/style pair on local SDXL.")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path("models"))
    parser.add_argument("--model-lock", type=Path, default=Path("models/model-lock.json"))
    parser.add_argument("--content", type=Path, required=True)
    parser.add_argument("--style", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--size", type=int, default=640)
    parser.add_argument("--effective-steps", type=int, default=14)
    parser.add_argument(
        "--round", choices=("broad", "refine", "artifact-resistant"), default="broad"
    )
    parser.add_argument("--seed", type=int, default=1701)
    args = parser.parse_args()

    manifest = load_model_manifest(args.manifest)
    preflight = _preflight(manifest, args.root, args.model_lock)
    if not preflight["ready"]:
        raise SystemExit(f"Local provider preflight failed: {preflight}")
    if not args.content.is_file() or not args.style.is_file():
        raise SystemExit("The content/style image pair does not exist.")

    import torch
    from diffusers import DPMSolverMultistepScheduler

    args.output_dir.mkdir(parents=True, exist_ok=True)
    pipeline, base_scheduler_config, load_metrics = _load_combined_pipeline(manifest, args.root)
    pipeline.unload_lora_weights()
    pipeline.scheduler = DPMSolverMultistepScheduler.from_config(  # type: ignore[no-untyped-call]
        base_scheduler_config
    )

    cases: list[dict[str, Any]] = []
    candidates = {
        "broad": BROAD_CANDIDATES,
        "refine": REFINE_CANDIDATES,
        "artifact-resistant": ARTIFACT_RESISTANT_CANDIDATES,
    }[args.round]
    for index, (prompt_name, style_scale, denoise_strength, guidance_scale) in enumerate(
        candidates
    ):
        case = _run_case(
            pipeline=pipeline,
            torch=torch,
            content_path=args.content,
            style_path=args.style,
            output_dir=args.output_dir,
            index=index,
            phase=f"tune_{prompt_name}",
            size=args.size,
            effective_steps=args.effective_steps,
            denoise_strength=denoise_strength,
            scheduler="DPMSolverMultistepScheduler",
            seed=args.seed,
            prompt=PROMPTS[prompt_name],
            negative_prompt=NEGATIVE_PROMPT,
            style_scale=style_scale,
            guidance_scale=guidance_scale,
        )
        case["prompt_name"] = prompt_name
        cases.append(case)
        print(
            f"candidate={index:02d} status={case['status']} "
            f"ip={style_scale:.2f} denoise={denoise_strength:.2f} "
            f"cfg={guidance_scale:.1f} "
            f"latency={case.get('latency_seconds', 0):.2f}s",
            flush=True,
        )

    report = {
        "schema_version": "fixed_pair_tuning_v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "model_manifest_fingerprint": manifest.fingerprint,
        "load": load_metrics,
        "configuration": {
            "size": args.size,
            "effective_steps": args.effective_steps,
            "seed": args.seed,
            "negative_prompt": NEGATIVE_PROMPT,
        },
        "prompts": PROMPTS,
        "cases": cases,
    }
    report_path = args.output_dir / "tuning_report.json"
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    successful = [case for case in cases if case["status"] == "ok"]
    if successful:
        _make_contact_sheet(successful, args.output_dir / "contact_sheet.jpg")
    print(f"Wrote {report_path}; successful={len(successful)}/{len(cases)}")


if __name__ == "__main__":
    main()
