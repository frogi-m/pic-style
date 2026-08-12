from __future__ import annotations

import os
from pathlib import Path

import pytest

from photo_style_skill.model_manifest import load_model_manifest
from scripts.benchmark_local import _preflight

pytestmark = pytest.mark.gpu


def test_cuda_runtime_and_prepared_models_are_gate_ready() -> None:
    if os.environ.get("PHOTO_STYLE_RUN_GPU_TESTS") != "1":
        pytest.skip("set PHOTO_STYLE_RUN_GPU_TESTS=1 after preparing pinned local weights")
    root = Path(__file__).resolve().parents[2]
    manifest = load_model_manifest(root / "config" / "model-manifest.yaml")

    report = _preflight(manifest, root / "models", root / "models" / "model-lock.json")

    assert report["ready"], report
