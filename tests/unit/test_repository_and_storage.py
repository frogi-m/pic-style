from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from photo_style_skill.domain.enums import JobStatus
from photo_style_skill.domain.errors import SkillError
from photo_style_skill.domain.jobs import NewJob
from photo_style_skill.domain.requests import AssetRef, CreateJobRequest, StyleReference
from photo_style_skill.infrastructure.database.repository import SqlAlchemyJobRepository
from photo_style_skill.infrastructure.storage.local import LocalAssetStore


def _new_job(job_id: str = "00000000-0000-0000-0000-000000000001") -> NewJob:
    request = CreateJobRequest(
        content_image=AssetRef(asset_id="content.png"),
        style_images=[StyleReference(image=AssetRef(asset_id="style.png"))],
        seed=1,
        idempotency_key="same-request",
    )
    now = datetime.now(UTC)
    return NewJob(
        job_id=job_id,
        tenant_id="tenant",
        request=request,
        request_fingerprint="a" * 64,
        request_summary={"quality": "standard"},
        provider_name="fake",
        provider_version="1.0.0",
        created_at=now,
        expires_at=now + timedelta(days=1),
    )


def test_repository_claims_once_and_enforces_monotonic_transitions(
    tmp_path: Path,
) -> None:
    repository = SqlAlchemyJobRepository(f"sqlite:///{tmp_path / 'jobs.sqlite3'}")
    try:
        repository.create(_new_job())
        assert repository.claim(_new_job().job_id, "worker-a") is not None
        assert repository.claim(_new_job().job_id, "worker-b") is None
        current = repository.transition(
            _new_job().job_id, JobStatus.MODERATING_INPUT, 15, "moderating_input"
        )
        assert current.progress == 15
        with pytest.raises(ValueError):
            repository.transition(_new_job().job_id, JobStatus.GENERATING, 30, "generating")
    finally:
        repository.close()


def test_queued_cancellation_is_immediate_and_idempotent(tmp_path: Path) -> None:
    repository = SqlAlchemyJobRepository(f"sqlite:///{tmp_path / 'jobs.sqlite3'}")
    try:
        repository.create(_new_job())
        first = repository.request_cancel(_new_job().job_id, "tenant")
        second = repository.request_cancel(_new_job().job_id, "tenant")
        assert first is not None and first.status == JobStatus.CANCELLED
        assert second is not None and second.status == JobStatus.CANCELLED
    finally:
        repository.close()


def test_local_asset_store_uses_opaque_ids_and_ttl(tmp_path: Path) -> None:
    store = LocalAssetStore(tmp_path / "assets", "http://testserver")
    info = store.put(b"png bytes", "image/png", timedelta(minutes=5), "test")
    assert store.get_bytes(info.asset_id) == b"png bytes"
    assert store.create_signed_url(info.asset_id, timedelta(minutes=1)).endswith(info.asset_id)
    with pytest.raises(SkillError):
        store.get_bytes("../secret.png")
    expired = store.put(b"old", "image/png", timedelta(seconds=-1), "test")
    assert store.purge_expired() == 1
    assert not store.exists(expired.asset_id)
