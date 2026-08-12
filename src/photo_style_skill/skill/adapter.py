from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import httpx

from photo_style_skill.domain.enums import JobStatus
from photo_style_skill.domain.requests import CreateJobRequest
from photo_style_skill.domain.results import CreateJobResponse, JobStatusResponse


class SkillApiError(RuntimeError):
    def __init__(self, status_code: int, code: str, message: str, retryable: bool) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.retryable = retryable


class PhotoStyleTransferClient:
    """Lightweight Agent SDK adapter. It intentionally imports no provider/model packages."""

    def __init__(
        self,
        base_url: str,
        *,
        tenant_id: str = "local",
        api_key: str | None = None,
        timeout_seconds: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.tenant_id = tenant_id
        self.api_key = api_key
        self._owns_client = client is None
        self.client = client or httpx.Client(timeout=timeout_seconds)

    def upload_image(self, path: str | Path, media_type: str) -> str:
        file_path = Path(path)
        with file_path.open("rb") as stream:
            response = self.client.post(
                f"{self.base_url}/v1/assets",
                files={"file": (file_path.name, stream, media_type)},
                headers=self._headers(),
            )
        payload = self._payload(response)
        return str(payload["asset_id"])

    def create_job(self, request: CreateJobRequest | dict[str, Any]) -> CreateJobResponse:
        model = (
            request
            if isinstance(request, CreateJobRequest)
            else CreateJobRequest.model_validate(request)
        )
        response = self.client.post(
            f"{self.base_url}/v1/skills/photo-style-transfer/jobs",
            json=model.model_dump(mode="json", exclude_none=True),
            headers=self._headers(),
        )
        return CreateJobResponse.model_validate(self._payload(response))

    def get_job(self, job_id: str) -> JobStatusResponse:
        response = self.client.get(
            f"{self.base_url}/v1/skills/photo-style-transfer/jobs/{job_id}",
            headers=self._headers(),
        )
        return JobStatusResponse.model_validate(self._payload(response))

    def cancel_job(self, job_id: str) -> JobStatusResponse:
        response = self.client.post(
            f"{self.base_url}/v1/skills/photo-style-transfer/jobs/{job_id}/cancel",
            headers=self._headers(),
        )
        return JobStatusResponse.model_validate(self._payload(response))

    def download_asset(self, url: str) -> bytes:
        response = self.client.get(url, headers=self._headers())
        if response.is_error:
            self._payload(response)
        return response.content

    def wait_for_terminal(
        self,
        job_id: str,
        *,
        timeout_seconds: float = 900,
        poll_interval_seconds: float = 0.5,
    ) -> JobStatusResponse:
        deadline = time.monotonic() + timeout_seconds
        while True:
            job = self.get_job(job_id)
            if job.status in {
                JobStatus.COMPLETED,
                JobStatus.FAILED,
                JobStatus.CANCELLED,
                JobStatus.TIMED_OUT,
            }:
                return job
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out waiting for job {job_id}")
            time.sleep(max(0.05, poll_interval_seconds))

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def __enter__(self) -> PhotoStyleTransferClient:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def _headers(self) -> dict[str, str]:
        headers = {"X-Tenant-ID": self.tenant_id}
        if self.api_key is not None:
            headers["X-API-Key"] = self.api_key
        return headers

    @staticmethod
    def _payload(response: httpx.Response) -> dict[str, Any]:
        payload = response.json()
        if response.is_error:
            error = payload.get("error", {})
            raise SkillApiError(
                response.status_code,
                str(error.get("code", "internal_error")),
                str(error.get("message", "The Skill request failed.")),
                bool(error.get("retryable", False)),
            )
        if not isinstance(payload, dict):
            raise SkillApiError(
                response.status_code, "internal_error", "Invalid Skill response.", False
            )
        return payload
