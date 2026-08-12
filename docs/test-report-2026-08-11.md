# Deployment verification report — 2026-08-11

## Environment

- Windows 11 build `10.0.26200.8875`
- WSL `2.7.3.0`, kernel `6.6.114.1`
- Docker Desktop `4.85.0`
- Docker Engine client/server `29.6.2`, Linux container context `desktop-linux`
- Docker Compose `v5.3.1`
- Host GPU worker: `py11`, NVIDIA GeForce RTX 4060 Laptop GPU, 8188 MiB VRAM

## Automated checks

```text
ruff:     passed
mypy:     78 source files, no issues
pytest:   47 passed, 2 GPU tests skipped by the normal-test gate
pip check: no broken requirements
```

The two skipped tests require `PHOTO_STYLE_RUN_GPU_TESTS=1` by design. Real GPU execution was
verified separately through the Agent-facing deployment path below, using the already accepted
provider gate and prepared offline model snapshot.

## Docker Fake Provider E2E

The stack built and started the API, Fake worker, PostgreSQL 17, Redis 7.4, and MinIO. Alembic and
MinIO bucket initialization both exited with code 0. API, PostgreSQL, and Redis health checks
passed. The Agent smoke performed two uploads, asynchronous job creation, polling, and download
through a MinIO presigned URL.

```text
readiness: database=true, queue=true, storage=true, moderation=true
result bytes: 3881
result sha256: 3932e9844a6e070f06e162e00f158a447e81266a0e8887412c092310a6bd6a5c
```

The smoke was run twice after changing it to generate a unique idempotency key by default; both
runs completed. An explicit key remains available for dedicated idempotency tests.

## Docker infrastructure + host real GPU worker E2E

The Docker API selected `sdxl_ip_adapter_8gb_v1`; the Docker Fake worker was stopped. A single
Celery worker in `py11` connected to Docker PostgreSQL, Redis, and MinIO through loopback ports.
The Web Agent client uploaded the supplied house content image and oil-painting style reference,
created a standard-quality job, polled it to completion, downloaded the result through MinIO, and
verified its digest.

```text
job: f286fd9e-3606-4311-b439-07ce5e594175
created:   2026-08-11T10:10:59.605025Z
started:   2026-08-11T10:11:00.460387Z
completed: 2026-08-11T10:11:57.047944Z
worker duration including cold model load: 56.59 s
end-to-end create-to-complete: 57.44 s
output: 576 x 768 PNG, 689018 bytes
sha256: fda9985a9b3c629be6742f5d4fe8fbb7051a011704d1a505ab28a5c7c36ce485
provider path: base_sdxl_v1
effective steps: 16
style scale: 0.854
denoise strength: 0.418
guidance scale: 5.98
```

The first hybrid attempt exposed a missing host-only `boto3` dependency before the job could be
claimed. The queued job was cancelled through the public API, `.[s3]` was installed in `py11`, and
database/storage diagnostics then passed. The clean rerun above completed successfully. The
required host installation is now explicit in `docs/docker.md`.

## Final state

The default Fake development stack was restored and left running. All published Compose ports
bind to `127.0.0.1`; API is at `http://127.0.0.1:18000`, and its Docker health status is healthy.
Persistent PostgreSQL, Redis, and MinIO volumes were retained.
