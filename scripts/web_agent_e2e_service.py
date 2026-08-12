from __future__ import annotations

import argparse
import os


def _configure_environment(args: argparse.Namespace) -> None:
    values = {
        "PHOTO_STYLE_DATABASE_URL": args.database_url,
        "PHOTO_STYLE_ASSET_ROOT": args.asset_root,
        "PHOTO_STYLE_PUBLIC_BASE_URL": args.public_base_url,
        "PHOTO_STYLE_QUEUE_BACKEND": "celery",
        "PHOTO_STYLE_REDIS_URL": args.redis_url,
        "PHOTO_STYLE_PROVIDER": args.provider,
        "PHOTO_STYLE_LCM_PREVIEW_ENABLED": "false",
        "PHOTO_STYLE_CONTROLNET_ENABLED": "false",
        "PHOTO_STYLE_ALLOW_MODEL_DOWNLOADS": "false",
    }
    os.environ.update(values)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run an isolated API or worker for the real Web Agent E2E check."
    )
    parser.add_argument("service", choices=("api", "worker"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18000)
    parser.add_argument("--redis-url", default="redis://127.0.0.1:19000/0")
    parser.add_argument(
        "--database-url",
        default="sqlite:///./benchmark-results/web-agent-e2e/jobs.sqlite3",
    )
    parser.add_argument(
        "--asset-root",
        default="./benchmark-results/web-agent-e2e/assets",
    )
    parser.add_argument("--public-base-url", default="http://127.0.0.1:18000")
    parser.add_argument("--provider", default="sdxl_ip_adapter_8gb_v1")
    args = parser.parse_args()
    _configure_environment(args)

    from photo_style_skill.config import get_settings

    settings = get_settings()
    print(
        f"Starting {args.service}: provider={settings.provider} "
        f"redis={settings.redis_url} public_base_url={settings.public_base_url}",
        flush=True,
    )
    if args.service == "api":
        import uvicorn

        uvicorn.run(
            "photo_style_skill.api.app:create_app",
            factory=True,
            host=args.host,
            port=args.port,
        )
        return

    from photo_style_skill.infrastructure.queue.constants import PHOTO_STYLE_QUEUE
    from photo_style_skill.worker.celery_app import celery_app

    celery_app.worker_main(
        [
            "worker",
            "--pool=solo",
            "--concurrency=1",
            "--loglevel=INFO",
            f"--queues={PHOTO_STYLE_QUEUE}",
        ]
    )


if __name__ == "__main__":
    main()
