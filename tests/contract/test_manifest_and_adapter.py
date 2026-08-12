from __future__ import annotations

from pathlib import Path

import yaml
from fastapi.testclient import TestClient


def test_manifest_declares_agent_job_contract() -> None:
    path = Path("src/photo_style_skill/skill/manifest.yaml")
    manifest = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert manifest["name"] == "photo_style_transfer"
    assert manifest["async"] is True
    assert manifest["endpoints"]["create_job"]["success_status"] == 202
    assert manifest["capabilities"]["max_style_images"] == 3
    assert manifest["providers"]["sdxl_ip_adapter_8gb_v1"]["status"] == "available"
    assert "generation_out_of_memory" in manifest["errors"]


def test_openapi_exposes_expected_routes(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]
    assert "/v1/skills/photo-style-transfer/jobs" in paths
    assert "/v1/skills/photo-style-transfer/jobs/{job_id}" in paths
    assert "/v1/skills/photo-style-transfer/jobs/{job_id}/cancel" in paths
    assert "/health/ready" in paths
