# Docker and hybrid GPU development

The verified Windows path uses Docker Desktop's WSL 2 backend for PostgreSQL, Redis, MinIO, the
API, migrations, and the deterministic Fake worker. Docker's official Windows installation and
WSL guidance are the authoritative prerequisites:

- <https://docs.docker.com/desktop/setup/install/windows-install/>
- <https://docs.docker.com/desktop/features/wsl/>

## Fake stack

From the repository root:

```powershell
docker compose up --build --detach
docker compose ps
conda run -n py11 python -m scripts.agent_adapter_smoke `
  --base-url http://127.0.0.1:18000 `
  --api-key local-development-api-key
```

Readiness is available at `http://127.0.0.1:18000/health/ready`, metrics at `/metrics`, and the
MinIO console at `http://127.0.0.1:9001`. Published development ports bind only to loopback.
Override conflicts with `PHOTO_STYLE_API_PORT`, `PHOTO_STYLE_POSTGRES_PORT`,
`PHOTO_STYLE_REDIS_PORT`, `PHOTO_STYLE_MINIO_PORT`, and `PHOTO_STYLE_MINIO_CONSOLE_PORT`.

The one-shot `migrate` and `minio-init` services should finish with exit code 0. They are expected
to show `Exited (0)` rather than `Up` in `docker compose ps --all`.

## Docker infrastructure with the host GPU worker

On Windows, keep the NVIDIA worker in the accepted `py11` environment. This avoids requiring GPU
container support and lets the worker use the prepared offline `models/` tree directly.

First stop the Fake worker and recreate only the infrastructure and API with the real provider
selected:

```powershell
docker compose stop fake-worker
$env:PHOTO_STYLE_PROVIDER = "sdxl_ip_adapter_8gb_v1"
docker compose up --build --detach postgres redis minio minio-init migrate api
```

In a second PowerShell terminal, from the repository root:

```powershell
conda activate py11
python -m pip install -e ".[gpu,s3]"
$env:PHOTO_STYLE_ENVIRONMENT = "local"
$env:PHOTO_STYLE_DATABASE_URL = "postgresql+psycopg://photo_style:local-development-only@127.0.0.1:5432/photo_style"
$env:PHOTO_STYLE_ASSET_BACKEND = "s3"
$env:PHOTO_STYLE_S3_ENDPOINT_URL = "http://127.0.0.1:9000"
$env:PHOTO_STYLE_S3_PUBLIC_ENDPOINT_URL = "http://127.0.0.1:9000"
$env:PHOTO_STYLE_S3_BUCKET = "photo-style"
$env:PHOTO_STYLE_S3_REGION = "us-east-1"
$env:PHOTO_STYLE_S3_ACCESS_KEY_ID = "minio-local"
$env:PHOTO_STYLE_S3_SECRET_ACCESS_KEY = "minio-local-password"
$env:PHOTO_STYLE_QUEUE_BACKEND = "celery"
$env:PHOTO_STYLE_REDIS_URL = "redis://127.0.0.1:6379/0"
$env:PHOTO_STYLE_PROVIDER = "sdxl_ip_adapter_8gb_v1"
$env:PHOTO_STYLE_ALLOW_MODEL_DOWNLOADS = "false"
$env:PHOTO_STYLE_LCM_PREVIEW_ENABLED = "false"
python -m celery -A photo_style_skill.worker.celery_app:celery_app worker `
  --pool=solo --concurrency=1 --loglevel=INFO --queues=photo-style
```

The API container remains model-free. The host worker verifies `config/model-manifest.yaml`,
`models/model-lock.json`, and `config/provider-gate.json` before loading the GPU pipeline. Run the
Web Agent E2E client from a third terminal; use a unique idempotency key for each real generation:

```powershell
python -m scripts.agent_real_e2e `
  --base-url http://127.0.0.1:18000 `
  --api-key local-development-api-key `
  --content C:\path\to\content.jpg `
  --style C:\path\to\style.jpg `
  --output benchmark-results\docker-hybrid\result.png `
  --idempotency-key docker-hybrid-001
```

Return to the Fake stack with:

```powershell
Remove-Item Env:PHOTO_STYLE_PROVIDER -ErrorAction SilentlyContinue
docker compose up --build --detach
```

Stop services without deleting persisted volumes using `docker compose stop`. Use
`docker compose down` only when removing the containers and network is intended; adding `--volumes`
also deletes the local PostgreSQL, Redis, and MinIO development data.
