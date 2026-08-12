from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from photo_style_skill.domain.provider import PreparedImage


@dataclass(frozen=True, slots=True)
class ModerationDecision:
    allowed: bool
    policy_version: str
    reason_code: str | None = None


class ModerationService(Protocol):
    policy_version: str

    def moderate_input(self, images: tuple[PreparedImage, ...]) -> ModerationDecision: ...

    def moderate_output(self, images: tuple[PreparedImage, ...]) -> ModerationDecision: ...

    def health(self) -> bool: ...


class AllowAllModerationService:
    policy_version = "local-allow-all-v1"

    def moderate_input(self, images: tuple[PreparedImage, ...]) -> ModerationDecision:
        del images
        return ModerationDecision(True, self.policy_version)

    def moderate_output(self, images: tuple[PreparedImage, ...]) -> ModerationDecision:
        del images
        return ModerationDecision(True, self.policy_version)

    def health(self) -> bool:
        return True
