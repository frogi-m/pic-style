from __future__ import annotations

from photo_style_skill.config import Settings
from photo_style_skill.model_manifest import load_model_manifest
from photo_style_skill.providers.sdxl_ip_adapter_8gb.provider import (
    SDXLIPAdapter8GBProvider,
    load_gate_record,
    scheduler_steps_for_effective_steps,
    style_layer_scale,
)


def test_accepted_gate_matches_current_manifest() -> None:
    manifest = load_model_manifest(Settings().model_manifest_path)
    gate = load_gate_record(Settings().provider_gate_path)
    assert gate["status"] == "accepted"
    assert gate["provider"] == "sdxl_ip_adapter_8gb_v1"
    assert gate["model_manifest_fingerprint"] == manifest.fingerprint


def test_provider_construction_does_not_load_gpu_runtime() -> None:
    settings = Settings(provider="sdxl_ip_adapter_8gb_v1", queue_backend="celery")
    provider = SDXLIPAdapter8GBProvider(settings)
    assert not provider.is_ready()
    assert provider.health()["gate"] == "unverified"
    assert provider.capabilities().recommended_vram_gb == 8


def test_validated_style_layers_and_effective_step_accounting() -> None:
    assert style_layer_scale(0.85) == {
        "down": {"block_2": [0.0, 0.85]},
        "up": {"block_0": [0.0, 0.85, 0.0]},
    }
    scheduler_steps = scheduler_steps_for_effective_steps(16, 0.42)
    assert int(scheduler_steps * 0.42) == 16
