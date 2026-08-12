# Architecture

The API owns validation, persistence, asset references, and queue dispatch. It never imports a GPU
pipeline. A worker atomically claims a queued job, moves it through monotonic stages, invokes a
`StyleTransferProvider`, persists the provider-neutral result, and writes terminal state.

```text
Web Agent -> FastAPI -> JobRepository / AssetStore -> JobQueue
                                                  -> worker -> Provider
```

The domain, application, infrastructure, provider, worker, and Agent adapter packages remain
separate. The local in-process queue is a Fake-only development convenience. Production selects
Celery/Redis so API and GPU worker lifecycles are independent.

SQLite and local files are supported for personal development. PostgreSQL and an S3-compatible
store are production targets. Database rows contain references and metadata, never image bytes.
Agent-facing routes pass through optional API-key authentication and a tenant-scoped fixed-window
limiter. Production counters are stored atomically in Redis; request metrics use route templates
to keep Prometheus label cardinality bounded.

## Reliability decisions

- Job claims are compare-and-swap updates from `queued` to `preprocessing`.
- Terminal states are immutable and progress updates are monotonic.
- Duplicate delivery is harmless because a second worker cannot claim the same job.
- Cancellation is a durable flag checked between stages and inside cooperative providers.
- Retries are explicit and bounded to one generation retry; errors use stable public codes.
- The API readiness probe checks only API dependencies, never GPU model load state.
