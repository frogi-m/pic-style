from __future__ import annotations

from photo_style_skill.domain.enums import JobStatus

_ORDERED = (
    JobStatus.QUEUED,
    JobStatus.PREPROCESSING,
    JobStatus.MODERATING_INPUT,
    JobStatus.ENCODING_STYLE,
    JobStatus.GENERATING,
    JobStatus.SCORING,
    JobStatus.MODERATING_OUTPUT,
    JobStatus.COMPLETED,
)

PROGRESS_FLOORS: dict[JobStatus, int] = {
    JobStatus.QUEUED: 0,
    JobStatus.PREPROCESSING: 5,
    JobStatus.MODERATING_INPUT: 15,
    JobStatus.ENCODING_STYLE: 20,
    JobStatus.GENERATING: 30,
    JobStatus.SCORING: 80,
    JobStatus.MODERATING_OUTPUT: 92,
    JobStatus.COMPLETED: 100,
    JobStatus.FAILED: 0,
    JobStatus.CANCELLED: 0,
    JobStatus.TIMED_OUT: 0,
}


def can_transition(current: JobStatus, target: JobStatus) -> bool:
    if current.terminal:
        return False
    if target in {JobStatus.FAILED, JobStatus.CANCELLED, JobStatus.TIMED_OUT}:
        return True
    try:
        return _ORDERED.index(target) == _ORDERED.index(current) + 1
    except ValueError:
        return False


def validate_transition(
    current: JobStatus, target: JobStatus, old_progress: int, progress: int
) -> None:
    if not can_transition(current, target):
        raise ValueError(f"illegal job transition: {current} -> {target}")
    if progress < old_progress:
        raise ValueError("job progress cannot decrease")
    if not target.terminal and progress < PROGRESS_FLOORS[target]:
        raise ValueError(f"progress is below the floor for {target}")
