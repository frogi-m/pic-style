from __future__ import annotations

import argparse
import os
import tempfile
import uuid
from pathlib import Path

from PIL import Image

from photo_style_skill.domain.enums import Quality
from photo_style_skill.domain.requests import AssetRef, CreateJobRequest, StyleReference
from photo_style_skill.skill.adapter import PhotoStyleTransferClient


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Exercise the Agent adapter against a running API."
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:18000")
    parser.add_argument("--api-key", default=os.getenv("PHOTO_STYLE_API_KEY"))
    parser.add_argument("--idempotency-key")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="photo-style-agent-") as directory:
        root = Path(directory)
        content_path = root / "content.png"
        style_path = root / "style.png"
        Image.new("RGB", (640, 384), (150, 80, 40)).save(content_path)
        Image.new("RGB", (320, 512), (30, 110, 220)).save(style_path)
        with PhotoStyleTransferClient(
            args.base_url,
            tenant_id="agent-smoke",
            api_key=args.api_key,
        ) as client:
            content_id = client.upload_image(content_path, "image/png")
            style_id = client.upload_image(style_path, "image/png")
            created = client.create_job(
                CreateJobRequest(
                    content_image=AssetRef(asset_id=content_id),
                    style_images=[StyleReference(image=AssetRef(asset_id=style_id))],
                    quality=Quality.PREVIEW,
                    seed=1701,
                    idempotency_key=(
                        args.idempotency_key or f"agent-adapter-smoke-{uuid.uuid4().hex}"
                    ),
                )
            )
            terminal = client.wait_for_terminal(created.job_id, timeout_seconds=15)
            if terminal.result is None:
                raise RuntimeError(f"Agent smoke failed: {terminal.status}: {terminal.error}")
            output = client.download_asset(terminal.result.outputs[0].url)
            print(
                f"Agent adapter completed: job={terminal.job_id}, "
                f"sha256={terminal.result.outputs[0].sha256}, bytes={len(output)}"
            )


if __name__ == "__main__":
    main()
