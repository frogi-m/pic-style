from __future__ import annotations

import io
import tempfile
import time
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from photo_style_skill.api.app import create_app
from photo_style_skill.config import Settings


def _png(color: tuple[int, int, int], size: tuple[int, int]) -> bytes:
    stream = io.BytesIO()
    Image.new("RGB", size, color).save(stream, format="PNG")
    return stream.getvalue()


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="photo-style-smoke-") as directory:
        root = Path(directory)
        settings = Settings(
            environment="test",
            database_url=f"sqlite:///{root / 'jobs.sqlite3'}",
            asset_root=root / "assets",
            public_base_url="http://testserver",
            queue_backend="inprocess",
            provider="fake",
            allow_inline_base64=False,
        )
        with TestClient(create_app(settings)) as client:
            content = client.post(
                "/v1/assets",
                files={"file": ("content.png", _png((160, 80, 40), (640, 384)), "image/png")},
            )
            style = client.post(
                "/v1/assets",
                files={"file": ("style.png", _png((40, 120, 200), (320, 512)), "image/png")},
            )
            content.raise_for_status()
            style.raise_for_status()
            created = client.post(
                "/v1/skills/photo-style-transfer/jobs",
                json={
                    "content_image": {"asset_id": content.json()["asset_id"]},
                    "style_images": [{"image": {"asset_id": style.json()["asset_id"]}}],
                    "quality": "preview",
                    "seed": 1701,
                    "idempotency_key": "smoke-1701",
                },
            )
            created.raise_for_status()
            job_id = created.json()["job_id"]
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                status = client.get(f"/v1/skills/photo-style-transfer/jobs/{job_id}")
                status.raise_for_status()
                payload = status.json()
                if payload["status"] == "completed":
                    result = client.get(payload["result"]["outputs"][0]["url"])
                    result.raise_for_status()
                    print(f"Smoke test completed: job={job_id}, bytes={len(result.content)}")
                    return
                if payload["status"] in {"failed", "cancelled", "timed_out"}:
                    raise RuntimeError(
                        f"Smoke job ended as {payload['status']}: {payload.get('error')}"
                    )
                time.sleep(0.05)
            raise TimeoutError("Smoke job did not reach a terminal state")


if __name__ == "__main__":
    main()
