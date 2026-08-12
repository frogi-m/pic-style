from __future__ import annotations

from dataclasses import dataclass

from photo_style_skill.domain.requests import CreateJobRequest


@dataclass(frozen=True, slots=True)
class PlannedPrompt:
    positive: str
    negative: str
    version: str = "deterministic_prompt_planner_v1"


def plan_prompt(request: CreateJobRequest) -> PlannedPrompt:
    positive_parts = [request.prompt.strip()]
    if request.content_description:
        positive_parts.append(request.content_description.strip())
    if request.style_description:
        positive_parts.append(request.style_description.strip())
    negative_parts = [request.negative_prompt.strip()]
    negative_parts.extend(
        reference.exclude_content.strip()
        for reference in request.style_images
        if reference.exclude_content and reference.exclude_content.strip()
    )
    return PlannedPrompt(
        positive=", ".join(part for part in positive_parts if part),
        negative=", ".join(part for part in negative_parts if part),
    )
