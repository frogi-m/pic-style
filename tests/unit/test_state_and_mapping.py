from __future__ import annotations

import pytest

from photo_style_skill.application.embeddings import embedding_cache_key
from photo_style_skill.application.parameter_mapping import map_parameters, should_retry
from photo_style_skill.application.prompt_planner import plan_prompt
from photo_style_skill.domain.enums import JobStatus, Quality, TransferMode
from photo_style_skill.domain.requests import AssetRef, CreateJobRequest, StyleReference
from photo_style_skill.domain.state_machine import can_transition, validate_transition


def _request(**changes: object) -> CreateJobRequest:
    payload: dict[str, object] = {
        "content_image": AssetRef(asset_id="content.png"),
        "style_images": [
            StyleReference(
                image=AssetRef(asset_id="style.png"),
                exclude_content="letters and the person",
            )
        ],
    }
    payload.update(changes)
    return CreateJobRequest.model_validate(payload)


def test_state_machine_is_linear_and_terminal_states_are_immutable() -> None:
    assert can_transition(JobStatus.QUEUED, JobStatus.PREPROCESSING)
    assert can_transition(JobStatus.GENERATING, JobStatus.FAILED)
    assert not can_transition(JobStatus.QUEUED, JobStatus.GENERATING)
    assert not can_transition(JobStatus.COMPLETED, JobStatus.FAILED)
    with pytest.raises(ValueError):
        validate_transition(JobStatus.PREPROCESSING, JobStatus.MODERATING_INPUT, 10, 9)


def test_content_strength_reduces_denoise_and_recompose_increases_it() -> None:
    weak_content = map_parameters(_request(content_strength=0.2))
    strong_content = map_parameters(_request(content_strength=0.9))
    recompose = map_parameters(_request(content_strength=0.9, mode=TransferMode.RECOMPOSE))
    assert strong_content["denoise_strength"] < weak_content["denoise_strength"]
    assert recompose["denoise_strength"] > strong_content["denoise_strength"]


def test_default_mapping_uses_fixed_pair_validated_safe_region() -> None:
    parameters = map_parameters(_request())
    assert parameters["mapping_version"] == "business_to_sdxl_v2_fixed_pair_tuned"
    assert parameters["style_scale"] == pytest.approx(0.854)
    assert parameters["denoise_strength"] == pytest.approx(0.418)
    assert parameters["guidance_scale"] == pytest.approx(5.98)


def test_preview_never_automatically_retries() -> None:
    assert not should_retry(Quality.PREVIEW, 0, "quality_invalid", False)
    assert should_retry(Quality.STANDARD, 0, "quality_invalid", False)
    assert not should_retry(Quality.HIGH, 1, "quality_invalid", False)
    assert not should_retry(Quality.HIGH, 0, "quality_invalid", True)


def test_prompt_planner_keeps_excluded_style_content_negative() -> None:
    prompt = plan_prompt(_request(prompt="keep the building", style_description="soft watercolor"))
    assert prompt.positive == "keep the building, soft watercolor"
    assert "letters and the person" in prompt.negative
    assert "letters and the person" not in prompt.positive


def test_embedding_cache_key_is_versioned_and_tenant_scoped() -> None:
    common = {
        "image_sha256": "a" * 64,
        "preprocessing_version": "style_square_pad_v1",
        "encoder_version": "encoder-r1",
        "adapter_revision": "adapter-r1",
    }
    first = embedding_cache_key(tenant_id="tenant-a", **common)
    second = embedding_cache_key(tenant_id="tenant-b", **common)
    assert first.startswith("style-embedding-v1:")
    assert first != second
