from __future__ import annotations

import argparse
import json
from pathlib import Path

from photo_style_skill.application.parameter_mapping import map_parameters
from photo_style_skill.config import Settings
from photo_style_skill.domain.enums import Quality
from photo_style_skill.domain.provider import GenerationContext, PreparedRequest
from photo_style_skill.domain.requests import AssetRef, CreateJobRequest, StyleReference
from photo_style_skill.infrastructure.security.images import normalize_content, normalize_style
from photo_style_skill.providers.sdxl_ip_adapter_8gb.provider import SDXLIPAdapter8GBProvider

OIL_IMPASTO_PROMPT = (
    "faithful oil painting of the exact same yellow wooden house, preserve the roof, four "
    "windows and frontal composition, thick expressive impasto, palette knife strokes, "
    "visible canvas texture, vivid blue, ochre, orange and evergreen pigments"
)
OIL_IMPASTO_NEGATIVE = (
    "photograph, photorealistic, warped architecture, bent roof, crooked windows, extra "
    "windows, duplicate tree, melted details, text, letters, numbers, watermark, signature, "
    "logo, low contrast, blur"
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run one real Provider generation without the API."
    )
    parser.add_argument("--content", type=Path, required=True)
    parser.add_argument("--style", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prompt", default="")
    parser.add_argument("--negative-prompt", default="")
    parser.add_argument("--preset", choices=("none", "oil-impasto-v1"), default="none")
    parser.add_argument("--quality", type=Quality, choices=list(Quality), default=Quality.STANDARD)
    parser.add_argument("--seed", type=int, default=1701)
    args = parser.parse_args()
    prompt = OIL_IMPASTO_PROMPT if args.preset == "oil-impasto-v1" else args.prompt
    negative_prompt = (
        OIL_IMPASTO_NEGATIVE
        if args.preset == "oil-impasto-v1"
        else args.negative_prompt
    )

    settings = Settings(provider="sdxl_ip_adapter_8gb_v1", queue_backend="celery")
    request = CreateJobRequest(
        content_image=AssetRef(asset_id="smoke-content"),
        style_images=[StyleReference(image=AssetRef(asset_id="smoke-style"))],
        prompt=prompt,
        negative_prompt=negative_prompt,
        quality=args.quality,
        seed=args.seed,
    )
    content = normalize_content(args.content.read_bytes(), request, settings)
    style = normalize_style(args.style.read_bytes(), settings)
    prepared = PreparedRequest(
        tenant_id="real-provider-smoke",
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
                job_id="real-provider-smoke",
                seed=args.seed,
                is_cancelled=lambda: False,
                report_progress=lambda value: print(f"progress={value}", flush=True),
            ),
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(result.images[0].data)
        report_path = args.output.with_suffix(".json")
        report_path.write_text(
            json.dumps(
                {
                    "provider": provider.name,
                    "provider_version": provider.version,
                    "model_versions": result.model_versions,
                    "inference_parameters": result.inference_parameters,
                    "warnings": result.warnings,
                    "output": str(args.output),
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"Wrote {args.output} and {report_path}")
    finally:
        provider.close()


if __name__ == "__main__":
    main()
