from __future__ import annotations

import argparse
import json

from photo_style_skill.api.app import build_store
from photo_style_skill.config import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Delete expired assets from the configured local or S3 store."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Required confirmation; without this flag no deletion is performed.",
    )
    args = parser.parse_args()
    if not args.apply:
        parser.error("refusing to delete assets without --apply")

    settings = get_settings()
    removed = build_store(settings).purge_expired()
    print(
        json.dumps(
            {"asset_backend": settings.asset_backend, "expired_assets_removed": removed},
            separators=(",", ":"),
        )
    )


if __name__ == "__main__":
    main()
