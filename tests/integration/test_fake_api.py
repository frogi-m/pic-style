from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient


def _upload(
    client: TestClient,
    png_bytes: Callable[[tuple[int, int, int], tuple[int, int]], bytes],
    color: tuple[int, int, int],
    size: tuple[int, int],
) -> str:
    response = client.post(
        "/v1/assets",
        files={"file": ("image.png", png_bytes(color, size), "image/png")},
    )
    assert response.status_code == 201
    return str(response.json()["asset_id"])


def _wait(client: TestClient, job_id: str, timeout: float = 5) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/v1/skills/photo-style-transfer/jobs/{job_id}")
        assert response.status_code == 200
        payload = response.json()
        if payload["status"] in {"completed", "failed", "cancelled", "timed_out"}:
            return dict(payload)
        time.sleep(0.02)
    raise TimeoutError(job_id)


def _payload(content: str, style: str, **changes: Any) -> dict[str, Any]:
    result: dict[str, Any] = {
        "content_image": {"asset_id": content},
        "style_images": [{"image": {"asset_id": style}}],
        "quality": "preview",
        "seed": 1701,
    }
    result.update(changes)
    return result


def test_fake_create_to_download_is_complete_and_reproducible(
    client: TestClient,
    png_bytes: Callable[[tuple[int, int, int], tuple[int, int]], bytes],
) -> None:
    content = _upload(client, png_bytes, (150, 80, 30), (640, 384))
    style = _upload(client, png_bytes, (30, 100, 210), (320, 512))
    first = client.post(
        "/v1/skills/photo-style-transfer/jobs",
        json=_payload(content, style, idempotency_key="first"),
    )
    second = client.post(
        "/v1/skills/photo-style-transfer/jobs",
        json=_payload(content, style, idempotency_key="second"),
    )
    assert first.status_code == second.status_code == 202
    first_job = _wait(client, str(first.json()["job_id"]))
    second_job = _wait(client, str(second.json()["job_id"]))
    assert first_job["status"] == second_job["status"] == "completed"
    first_output = first_job["result"]["outputs"][0]
    second_output = second_job["result"]["outputs"][0]
    assert first_output["sha256"] == second_output["sha256"]
    assert first_job["result"]["seed"] == 1701
    assert first_job["result"]["provider"] == "fake"
    provider_health = client.get("/health/provider").json()
    assert provider_health["embedding_cache_hits"] >= 1
    downloaded = client.get(first_output["url"])
    assert downloaded.status_code == 200
    assert downloaded.headers["content-type"] == "image/png"


def test_idempotent_create_returns_the_original_job(
    client: TestClient,
    png_bytes: Callable[[tuple[int, int, int], tuple[int, int]], bytes],
) -> None:
    content = _upload(client, png_bytes, (1, 2, 3), (256, 256))
    style = _upload(client, png_bytes, (3, 2, 1), (256, 256))
    body = _payload(content, style, idempotency_key="agent-request-1")
    first = client.post("/v1/skills/photo-style-transfer/jobs", json=body)
    second = client.post("/v1/skills/photo-style-transfer/jobs", json=body)
    assert first.status_code == second.status_code == 202
    assert first.json()["job_id"] == second.json()["job_id"]


def test_running_cancel_and_injected_oom_reach_stable_terminal_states(
    client: TestClient,
    png_bytes: Callable[[tuple[int, int, int], tuple[int, int]], bytes],
) -> None:
    content = _upload(client, png_bytes, (80, 100, 120), (256, 256))
    style = _upload(client, png_bytes, (180, 100, 20), (256, 256))
    delayed = client.post(
        "/v1/skills/photo-style-transfer/jobs",
        json=_payload(
            content,
            style,
            idempotency_key="cancel-me",
            metadata={"fake_delay_seconds": 0.5},
        ),
    )
    job_id = str(delayed.json()["job_id"])
    cancelled = client.post(f"/v1/skills/photo-style-transfer/jobs/{job_id}/cancel")
    assert cancelled.status_code == 200
    assert _wait(client, job_id)["status"] == "cancelled"

    oom = client.post(
        "/v1/skills/photo-style-transfer/jobs",
        json=_payload(
            content,
            style,
            quality="standard",
            idempotency_key="oom-me",
            metadata={"fake_behavior": "oom"},
        ),
    )
    failed = _wait(client, str(oom.json()["job_id"]))
    assert failed["status"] == "failed"
    assert failed["error"]["code"] == "generation_out_of_memory"


def test_invalid_upload_and_inline_default_are_rejected(
    client: TestClient,
    png_bytes: Callable[[tuple[int, int, int], tuple[int, int]], bytes],
) -> None:
    invalid = client.post("/v1/assets", files={"file": ("bad.png", b"not-image", "image/png")})
    assert invalid.status_code == 422
    style = _upload(client, png_bytes, (20, 30, 40), (256, 256))
    inline = client.post(
        "/v1/skills/photo-style-transfer/jobs",
        json={
            "content_image": {"inline_base64": "aGVsbG8="},
            "style_images": [{"image": {"asset_id": style}}],
        },
    )
    assert inline.status_code == 403
    assert inline.json()["error"]["code"] == "asset_fetch_denied"
