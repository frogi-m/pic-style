from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest


class Metrics:
    def __init__(self) -> None:
        self.registry = CollectorRegistry(auto_describe=True)
        self.jobs_created = Counter(
            "photo_style_jobs_created_total",
            "Created style transfer jobs",
            ("quality", "provider"),
            registry=self.registry,
        )
        self.jobs_terminal = Counter(
            "photo_style_jobs_terminal_total",
            "Terminal style transfer jobs",
            ("status", "provider", "error_code"),
            registry=self.registry,
        )
        self.stage_duration = Histogram(
            "photo_style_stage_duration_seconds",
            "Worker stage durations",
            ("stage", "provider"),
            registry=self.registry,
        )
        self.worker_model_loaded = Gauge(
            "photo_style_worker_model_loaded",
            "Whether the worker provider is loaded",
            ("provider",),
            registry=self.registry,
        )
        self.http_requests = Counter(
            "photo_style_http_requests_total",
            "HTTP requests handled by the Skill API",
            ("method", "route", "status_code"),
            registry=self.registry,
        )
        self.http_request_duration = Histogram(
            "photo_style_http_request_duration_seconds",
            "HTTP request duration for the Skill API",
            ("method", "route"),
            registry=self.registry,
        )
        self.authentication_failures = Counter(
            "photo_style_authentication_failures_total",
            "Rejected API authentication attempts",
            registry=self.registry,
        )
        self.rate_limit_rejections = Counter(
            "photo_style_rate_limit_rejections_total",
            "Requests rejected by the tenant rate limiter",
            registry=self.registry,
        )

    def observe_http(
        self,
        *,
        method: str,
        route: str,
        status_code: int,
        duration_seconds: float,
    ) -> None:
        self.http_requests.labels(method, route, str(status_code)).inc()
        self.http_request_duration.labels(method, route).observe(duration_seconds)

    def render(self) -> bytes:
        return generate_latest(self.registry)
