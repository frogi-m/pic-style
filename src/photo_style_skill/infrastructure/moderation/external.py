from __future__ import annotations

import base64
from typing import Any

import httpx

from photo_style_skill.domain.provider import PreparedImage
from photo_style_skill.infrastructure.moderation.base import ModerationDecision


class ExternalModerationService:
    """Small adapter for a deployment-owned image moderation endpoint."""

    policy_version = "external-configured-v1"

    def __init__(self, endpoint: str, api_key: str | None, timeout_seconds: int = 30) -> None:
        self.endpoint = endpoint
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    def moderate_input(self, images: tuple[PreparedImage, ...]) -> ModerationDecision:
        return self._moderate("input", images)

    def moderate_output(self, images: tuple[PreparedImage, ...]) -> ModerationDecision:
        return self._moderate("output", images)

    def health(self) -> bool:
        try:
            response = httpx.get(f"{self.endpoint.rstrip('/')}/health", timeout=5)
            return response.is_success
        except httpx.HTTPError:
            return False

    def _moderate(self, stage: str, images: tuple[PreparedImage, ...]) -> ModerationDecision:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        payload: dict[str, Any] = {
            "stage": stage,
            "images": [
                {
                    "media_type": image.media_type,
                    "base64": base64.b64encode(image.data).decode("ascii"),
                }
                for image in images
            ],
        }
        response = httpx.post(
            self.endpoint, json=payload, headers=headers, timeout=self.timeout_seconds
        )
        response.raise_for_status()
        data = response.json()
        return ModerationDecision(
            allowed=bool(data["allowed"]),
            policy_version=str(data.get("policy_version", self.policy_version)),
            reason_code=str(data["reason_code"]) if data.get("reason_code") else None,
        )
