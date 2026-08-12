from __future__ import annotations

from datetime import UTC, datetime, timedelta

from photo_style_skill.config import get_settings
from photo_style_skill.infrastructure.database.repository import SqlAlchemyJobRepository


def main() -> None:
    settings = get_settings()
    repository = SqlAlchemyJobRepository(settings.database_url)
    stale_before = datetime.now(UTC) - timedelta(seconds=settings.stale_job_seconds)
    recovered = repository.recover_stale(stale_before)
    print(f"Recovered {recovered} stale jobs")


if __name__ == "__main__":
    main()
