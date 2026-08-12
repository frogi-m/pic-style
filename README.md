# Photo Style Transfer Skill

`photo_style_transfer` is an asynchronous, provider-neutral image stylization service for a Web
Agent. V1 accepts one content image and one to three style references, returns a `job_id`, and
supports status polling and idempotent cancellation.

The default provider is deterministic `fake`; it needs neither CUDA nor model downloads. The real
SDXL + IP-Adapter provider candidate is deliberately gated behind a target-machine benchmark and
is not selected until the 8 GB feasibility gate passes.

## Current delivery

- Stable Pydantic request/response contracts and state machine.
- FastAPI create/query/cancel and local asset upload endpoints.
- SQLite/local storage for personal mode and PostgreSQL/Redis/MinIO Compose services.
- Safe image decode/normalization with EXIF removal and decompression-bomb limits.
- Deterministic Fake Provider for Web Agent and integration testing.
- Machine-readable Agent manifest and a lightweight HTTP adapter.
- Hardware report and isolated GPU benchmark/preparation entrypoints.

## Windows 11 local Fake path

```powershell
conda activate py11
python -m pip install -e ".[dev]"
Copy-Item .env.example .env
$env:PHOTO_STYLE_ALLOW_INLINE_BASE64 = "true"
python scripts/run_local_api.py --host 127.0.0.1 --port 18000
```

Run checks in another terminal:

```powershell
python -m ruff check .
python -m mypy src
python -m pytest
python scripts/smoke_test.py
python scripts/agent_adapter_smoke.py --base-url http://127.0.0.1:18000
```

Celery is not officially supported on Windows with its prefork pool. For a host-side local worker,
use the single-process pool required by this project:

```powershell
$env:PHOTO_STYLE_QUEUE_BACKEND = "celery"
python -m celery -A photo_style_skill.worker.celery_app:celery_app worker --pool=solo --concurrency=1 --loglevel=INFO
```

## Linux local Fake path

```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
cp .env.example .env
PHOTO_STYLE_ALLOW_INLINE_BASE64=true .venv/bin/python -m uvicorn photo_style_skill.api.app:create_app --factory --host 127.0.0.1 --port 8000
.venv/bin/python -m pytest -m 'not gpu and not slow'
```

## Docker local-dev

```bash
docker compose up --build
python scripts/agent_adapter_smoke.py --base-url http://127.0.0.1:18000 --api-key local-development-api-key
```

The API, Fake worker, Redis, PostgreSQL, and MinIO start as separate services. A one-shot migration
service upgrades PostgreSQL and a one-shot MinIO client creates the private `photo-style` bucket
before API/worker startup. Inputs and outputs use the shared S3-compatible store; returned URLs use
the host-visible MinIO endpoint on port 9000. The Compose-only development API key is
`local-development-api-key`; replace it through `PHOTO_STYLE_API_KEY` outside local development.
The host API port defaults to `18000` because Windows commonly reserves port `8000`; set
`PHOTO_STYLE_API_PORT` before running Compose to override it.

For the verified Windows hybrid path—Docker infrastructure and API with the real GPU worker in
the host `py11` environment—follow [docs/docker.md](docs/docker.md). This keeps CUDA and the model
snapshot out of the API container while preserving the same Agent contract. The latest measured
deployment evidence is recorded in
[docs/test-report-2026-08-11.md](docs/test-report-2026-08-11.md).

## Target 8 GB GPU path

Do not install the GPU extra or download weights just to run ordinary tests. On the actual NVIDIA
machine, first generate a report and inspect the immutable model plan. The plan performs no
downloads and prints the license review links:

```powershell
python scripts/hardware_report.py --output hardware_report.json
python scripts/prepare_models.py --manifest config/model-manifest.yaml --plan
```

After the deployment owner has reviewed and accepted those model terms:

```powershell
python scripts/prepare_models.py --manifest config/model-manifest.yaml `
  --download --accept-model-licenses --verify-checksums
python scripts/benchmark_local.py --manifest config/model-manifest.yaml --suite preflight
python scripts/benchmark_local.py --manifest config/model-manifest.yaml --suite gate `
  --content D:\private-eval\content.png --style D:\private-eval\style.png
```

The allowlisted default download is about 9.84 GiB and excludes ControlNet. Human review of the
generated fixed-pair outputs is required before rerunning the gate with
`--accept-manual-quality`.

Use the reproducible fixed-pair tuning sweep to refine prompt, denoise, IP-Adapter layer scale,
and classifier-free guidance without reloading the model between candidates:

```powershell
python -m scripts.tune_style_pair --manifest config/model-manifest.yaml `
  --content D:\private-eval\content.png --style D:\private-eval\style.png `
  --output-dir benchmark-results\tuning --round artifact-resistant `
  --size 768 --effective-steps 16
```

The script writes every candidate, its timing/memory/similarity evidence, and a contact sheet.
References containing watermarks or signatures must be replaced by clean, authorized copies for
production review; stronger IP-Adapter scales can transfer those artifacts into the output.

To opt into the accepted real Provider, run the API and one single-concurrency GPU worker with the
same pinned configuration and shared storage/database services:

```powershell
$env:PHOTO_STYLE_PROVIDER="sdxl_ip_adapter_8gb_v1"
$env:PHOTO_STYLE_QUEUE_BACKEND="celery"
$env:PHOTO_STYLE_LCM_PREVIEW_ENABLED="false"
python -m uvicorn photo_style_skill.api.app:create_app --factory --host 127.0.0.1 --port 18000
python -m celery -A photo_style_skill.worker.celery_app:celery_app worker `
  --pool=solo --concurrency=1 --loglevel=INFO
```

The API and Agent contract do not change when switching Provider. The worker verifies
`config/provider-gate.json`, the model manifest, model lock, and prepared snapshot markers before
loading. Runtime downloads and ControlNet remain disabled.

Model preparation time, worker cold-start time, and warm generation time are separate metrics.
See `docs/model-setup.md`; no production request is allowed to download weights.

## Agent contract

The machine-readable contract is at `src/photo_style_skill/skill/manifest.yaml`. The Python adapter
contains no model dependencies. A typical Agent flow is: upload assets, create a job, poll the
status URL until a terminal state, then consume the returned result asset URL before its TTL.
Deployments may require `X-API-Key`; the adapter accepts it through its `api_key` constructor
argument. `X-Tenant-ID` remains the tenant scope used for job isolation and rate limiting.

For an isolated local real-Provider E2E check, start the following in three terminals. The first
command is a development-only Redis protocol server; use real Redis in deployment.

```powershell
python -m scripts.fake_redis_server
python -m scripts.web_agent_e2e_service api
python -m scripts.web_agent_e2e_service worker
```

Then exercise the same upload/create/poll/download sequence used by a Web Agent:

```powershell
python -m scripts.agent_real_e2e --content <content.jpg> --style <style.jpg> `
  --output benchmark-results\web-agent-e2e\result.png `
  --idempotency-key <unique-test-key>
```

## Known gate status

The machine probe found an NVIDIA GeForce RTX 4060 Laptop GPU with 8188 MiB VRAM. The `py11`
environment has a compatible CUDA and combined Diffusers runtime (PyTorch 2.2.1+cu121, Diffusers
0.35.2, Transformers 4.57.6, Accelerate 1.14.0, and PEFT 0.19.1). The deployment owner accepted
the printed model terms, and the 9.84 GiB allowlisted set is downloaded, SHA-256 verified, and
locked to the current manifest fingerprint.

The real SDXL img2img + ViT-H IP-Adapter + LCM-LoRA combination loads successfully. A deterministic
synthetic diagnostic completed all 20 cases with zero failures, preview P50/P95 of 6.22/6.78
seconds, 6494 MiB peak reserved VRAM, and ten consecutive outputs without OOM. This is not the
human quality gate. The fixed user pair also passed all engineering checks, and the subsequent
parameter sweep selected a conservative `style_scale=0.85`, `denoise_strength=0.42`, and
`guidance_scale=6.0` candidate. The user explicitly accepted that result on 2026-08-10; the
attestation is recorded in `config/provider-gate.json`. The real Provider is available through
explicit configuration, while `fake` remains the safe development default.
