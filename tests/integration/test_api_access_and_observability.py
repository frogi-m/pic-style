from __future__ import annotations

import re

import httpx
from fastapi.testclient import TestClient

from photo_style_skill.api.app import create_app
from photo_style_skill.config import Settings
from photo_style_skill.infrastructure.security.access import RateLimiterUnavailable
from photo_style_skill.skill.adapter import PhotoStyleTransferClient


def _settings(base: Settings, **changes: object) -> Settings:
    return Settings.model_validate({**base.model_dump(), **changes})


def test_api_key_protects_agent_routes_and_preserves_request_id(
    test_settings: Settings,
) -> None:
    settings = _settings(test_settings, api_key="test-api-key-0123456789")
    with TestClient(create_app(settings)) as client:
        denied = client.get(
            "/v1/skills/photo-style-transfer/jobs/missing",
            headers={"X-Request-ID": "agent-request-17"},
        )
        assert denied.status_code == 401
        assert denied.json()["error"]["code"] == "authentication_failed"
        assert denied.headers["www-authenticate"] == "ApiKey"
        assert denied.headers["x-request-id"] == "agent-request-17"

        allowed = client.get(
            "/v1/skills/photo-style-transfer/jobs/missing",
            headers={"X-API-Key": "test-api-key-0123456789"},
        )
        assert allowed.status_code == 404


def test_rate_limit_is_tenant_scoped_and_returns_retry_guidance(
    test_settings: Settings,
) -> None:
    settings = _settings(test_settings, rate_limit_requests_per_minute=2)
    with TestClient(create_app(settings)) as client:
        for _ in range(2):
            response = client.get(
                "/v1/skills/photo-style-transfer/jobs/missing",
                headers={"X-Tenant-ID": "tenant-a"},
            )
            assert response.status_code == 404

        limited = client.get(
            "/v1/skills/photo-style-transfer/jobs/missing",
            headers={"X-Tenant-ID": "tenant-a"},
        )
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "rate_limited"
        assert limited.json()["error"]["retryable"] is True
        assert 1 <= int(limited.headers["retry-after"]) <= 60
        assert limited.headers["x-ratelimit-limit"] == "2"
        assert limited.headers["x-ratelimit-remaining"] == "0"

        other_tenant = client.get(
            "/v1/skills/photo-style-transfer/jobs/missing",
            headers={"X-Tenant-ID": "tenant-b"},
        )
        assert other_tenant.status_code == 404


def test_http_metrics_use_route_templates_and_invalid_request_ids_are_replaced(
    test_settings: Settings,
) -> None:
    with TestClient(create_app(test_settings)) as client:
        live = client.get("/health/live", headers={"X-Request-ID": "invalid request id"})
        assert live.status_code == 200
        request_id = live.headers["x-request-id"]
        assert request_id != "invalid request id"
        assert re.fullmatch(r"[0-9a-f]{32}", request_id)

        client.get("/v1/skills/photo-style-transfer/jobs/high-cardinality-job-id")
        metrics = client.get("/metrics").text
        assert 'route="/health/live",status_code="200"' in metrics
        assert 'route="/v1/skills/photo-style-transfer/jobs/{job_id}"' in metrics
        assert "high-cardinality-job-id" not in metrics


def test_agent_adapter_sends_api_key_when_downloading_asset() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, content=b"image-bytes", request=request)

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as http_client:
        with PhotoStyleTransferClient(
            "https://skill.example",
            tenant_id="agent-tenant",
            api_key="agent-secret-key",
            client=http_client,
        ) as adapter:
            assert adapter.download_asset("https://assets.example/result.png") == b"image-bytes"

    assert captured[0].headers["x-tenant-id"] == "agent-tenant"
    assert captured[0].headers["x-api-key"] == "agent-secret-key"


def test_rate_limiter_backend_failure_is_closed_with_stable_error(
    test_settings: Settings,
) -> None:
    class UnavailableLimiter:
        def check(self, _tenant_id: str) -> None:
            raise RateLimiterUnavailable

        def close(self) -> None:
            return None

    app = create_app(test_settings)
    with TestClient(app) as client:
        app.state.container.rate_limiter = UnavailableLimiter()
        response = client.get("/v1/skills/photo-style-transfer/jobs/missing")

    assert response.status_code == 503
    assert response.json()["error"] == {
        "code": "provider_unavailable",
        "message": "The API request guard is temporarily unavailable.",
        "retryable": True,
        "diagnostic_id": None,
    }
