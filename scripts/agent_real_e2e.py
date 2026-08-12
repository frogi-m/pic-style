from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from photo_style_skill.domain.enums import Quality
from photo_style_skill.domain.requests import AssetRef, CreateJobRequest, StyleReference
from photo_style_skill.skill.adapter import PhotoStyleTransferClient
from scripts.real_provider_smoke import OIL_IMPASTO_NEGATIVE, OIL_IMPASTO_PROMPT


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Exercise the real Provider through the Agent API."
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:18000")
    parser.add_argument("--api-key", default=os.getenv("PHOTO_STYLE_API_KEY"))
    parser.add_argument("--content", type=Path, required=True)
    parser.add_argument("--style", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--quality", type=Quality, choices=list(Quality), default=Quality.STANDARD)
    parser.add_argument("--seed", type=int, default=1701)
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--idempotency-key", default="real-agent-e2e-v2")
    args = parser.parse_args()

    with PhotoStyleTransferClient(
        args.base_url,
        tenant_id="real-agent-e2e",
        api_key=args.api_key,
    ) as client:
        content_id = client.upload_image(args.content, "image/jpeg")
        style_id = client.upload_image(args.style, "image/jpeg")
        created = client.create_job(
            CreateJobRequest(
                content_image=AssetRef(asset_id=content_id),
                style_images=[
                    StyleReference(
                        image=AssetRef(asset_id=style_id),
                        exclude_content="watermark, signature, text, logo",
                    )
                ],
                prompt=OIL_IMPASTO_PROMPT,
                negative_prompt=OIL_IMPASTO_NEGATIVE,
                quality=args.quality,
                seed=args.seed,
                idempotency_key=args.idempotency_key,
            )
        )
        print(f"created job={created.job_id} status={created.status}", flush=True)
        terminal = client.wait_for_terminal(created.job_id, timeout_seconds=args.timeout)
        if terminal.result is None:
            raise RuntimeError(f"Agent E2E failed: {terminal.status}: {terminal.error}")
        output = client.download_asset(terminal.result.outputs[0].url)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(output)
        report_path = args.output.with_suffix(".json")
        report_path.write_text(
            json.dumps(terminal.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(
            f"completed job={terminal.job_id} sha256={terminal.result.outputs[0].sha256} "
            f"bytes={len(output)} output={args.output}",
            flush=True,
        )


if __name__ == "__main__":
    main()
