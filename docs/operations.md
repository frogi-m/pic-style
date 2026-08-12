# Operations

Run one generation task per GPU worker. Worker heartbeat and stale-job recovery must use a schedule
shorter than the configured stale threshold. API readiness depends on database, queue, and storage,
not model readiness. Provider health is exposed independently by the worker.

Use `scripts/recover_stale_jobs.py` after a worker crash. A stale non-terminal job becomes failed
with a retryable `provider_unavailable` error rather than remaining indefinitely active.

Never log credentials, image data, full prompts, full signed URLs, or stack traces in public error
responses. Production configuration rejects AllowAll moderation, inline base64, model downloads,
an in-process queue, and a missing API key.

`PHOTO_STYLE_RATE_LIMIT_REQUESTS_PER_MINUTE=0` disables API rate limiting. When enabled in
production, `PHOTO_STYLE_RATE_LIMIT_BACKEND=redis` is mandatory so counters remain atomic across
API replicas. Monitor `photo_style_http_requests_total`,
`photo_style_http_request_duration_seconds`, authentication failures, and rate-limit rejections.
Prometheus labels use route templates and never include job IDs, tenant IDs, prompts, or URLs.

The Compose path runs Alembic before application startup and creates a private MinIO bucket before
the API and worker become eligible to start. `PHOTO_STYLE_S3_ENDPOINT_URL` is the internal service
endpoint; `PHOTO_STYLE_S3_PUBLIC_ENDPOINT_URL` is used only to generate externally reachable
signed URLs. Back up PostgreSQL and the object bucket together. S3 objects are checked against
their stored expiry metadata before read or signing; expired objects are deleted on access.
Schedule `python -m scripts.purge_expired_assets --apply` at least hourly to remove expired objects
that are never accessed again. Run it with the same AssetStore configuration as the API/worker.
