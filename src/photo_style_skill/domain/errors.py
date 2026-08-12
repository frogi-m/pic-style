from __future__ import annotations

from dataclasses import dataclass, field

from photo_style_skill.domain.enums import ErrorCode


@dataclass(slots=True)
class SkillError(Exception):
    code: ErrorCode
    message: str
    retryable: bool = False
    diagnostic_id: str | None = None
    headers: dict[str, str] = field(default_factory=dict, repr=False)

    def __str__(self) -> str:
        return self.message


class CancelledError(SkillError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.CANCELLED, "The job was cancelled.", retryable=False)
