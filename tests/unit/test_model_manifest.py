from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from photo_style_skill.model_manifest import ModelManifest, load_model_manifest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = PROJECT_ROOT / "config" / "model-manifest.yaml"


def test_checked_in_model_manifest_is_immutable_and_minimal() -> None:
    manifest = load_model_manifest(MANIFEST_PATH)

    assert len(manifest.fingerprint) == 64
    assert manifest.active_download_bytes == 10_561_842_988
    assert all(len(entry.revision) == 40 for _, entry in manifest.components())
    assert manifest.controlnet.enabled is False
    assert manifest.runtime_downloads_allowed is False
    assert "sdxl_models/ip-adapter_sdxl_vit-h.safetensors" in {
        item.path for item in manifest.ip_adapter.required_files
    }
    assert "sdxl_models/image_encoder/model.safetensors" not in {
        item.path for item in manifest.ip_adapter.required_files
    }


def test_model_manifest_rejects_floating_revision() -> None:
    payload = load_model_manifest(MANIFEST_PATH).model_dump(mode="json")
    payload["base"]["revision"] = "main"

    with pytest.raises(ValidationError, match="immutable"):
        ModelManifest.model_validate(payload)


def test_model_manifest_rejects_path_escape() -> None:
    payload = load_model_manifest(MANIFEST_PATH).model_dump(mode="json")
    payload["ip_adapter"]["local_path"] = "../outside"

    with pytest.raises(ValidationError, match="safe relative"):
        ModelManifest.model_validate(payload)


def test_model_manifest_rejects_inconsistent_size_budget() -> None:
    payload = load_model_manifest(MANIFEST_PATH).model_dump(mode="json")
    payload["preview_accelerator"]["estimated_download_bytes"] += 1

    with pytest.raises(ValidationError, match="sum of required file sizes"):
        ModelManifest.model_validate(payload)
