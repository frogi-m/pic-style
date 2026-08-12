from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status

from photo_style_skill.api.dependencies import AppContainer, get_container, require_agent_access
from photo_style_skill.domain.requests import CreateJobRequest
from photo_style_skill.domain.results import CreateJobResponse, JobStatusResponse

router = APIRouter(prefix="/v1/skills/photo-style-transfer/jobs", tags=["photo-style-transfer"])


@router.post("", response_model=CreateJobResponse, status_code=status.HTTP_202_ACCEPTED)
def create_job(
    body: CreateJobRequest,
    container: Annotated[AppContainer, Depends(get_container)],
    tenant_id: Annotated[str, Depends(require_agent_access)],
) -> CreateJobResponse:
    return container.service.create_job(body, tenant_id)


@router.get("/{job_id}", response_model=JobStatusResponse)
def get_job(
    job_id: str,
    container: Annotated[AppContainer, Depends(get_container)],
    tenant_id: Annotated[str, Depends(require_agent_access)],
) -> JobStatusResponse:
    return container.service.get_job(job_id, tenant_id)


@router.post("/{job_id}/cancel", response_model=JobStatusResponse)
def cancel_job(
    job_id: str,
    container: Annotated[AppContainer, Depends(get_container)],
    tenant_id: Annotated[str, Depends(require_agent_access)],
) -> JobStatusResponse:
    return container.service.cancel_job(job_id, tenant_id)
