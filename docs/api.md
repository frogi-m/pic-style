# API

The canonical machine contract is `src/photo_style_skill/skill/manifest.yaml`; FastAPI also exposes
OpenAPI at `/docs` in non-production deployments.

Core endpoints:

- `POST /v1/assets` uploads JPEG, PNG, or WebP and returns an `asset_id`.
- `POST /v1/skills/photo-style-transfer/jobs` returns HTTP 202 and a job handle.
- `GET /v1/skills/photo-style-transfer/jobs/{job_id}` returns status and progress.
- `POST /v1/skills/photo-style-transfer/jobs/{job_id}/cancel` is idempotent.
- `GET /v1/assets/{asset_id}` streams an allowed asset while it is retained.
- `GET /health/live`, `GET /health/ready`, and `GET /metrics` support operations.

Agent-facing endpoints accept `X-Tenant-ID` and, when configured, require `X-API-Key`. Production
configuration refuses to start without an API key. Every response includes `X-Request-ID`; a
caller-supplied request ID is preserved only when it contains safe ASCII identifier characters.
Rate-limited requests return HTTP 429 with `rate_limited`, `Retry-After`, and low-cardinality rate
headers. Authentication failures return HTTP 401 with `authentication_failed` and never echo the
provided credential.

URLs are disabled by default. When enabled they must be HTTPS, match the configured hostname
allowlist, resolve only to public IP addresses, and pass the same checks after every redirect.
Inline base64 is disabled by default and size-limited when enabled.

Default retention is configurable: original/intermediate inputs 24 hours and results 7 days.
Returned local URLs are not permanent. Prompts, signed query strings, image bytes, and internal
paths are excluded from normal logs and status responses.
