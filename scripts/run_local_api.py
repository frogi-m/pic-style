from __future__ import annotations

import argparse

import uvicorn

from photo_style_skill.api.app import create_app
from photo_style_skill.config import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local API with a matching public URL.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18000)
    args = parser.parse_args()
    settings = get_settings().model_copy(
        update={"public_base_url": f"http://{args.host}:{args.port}"}
    )
    uvicorn.run(create_app(settings), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
