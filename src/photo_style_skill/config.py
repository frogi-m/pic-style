from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings; deployment differences belong here, not in domain code."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="PHOTO_STYLE_",
        extra="ignore",
        case_sensitive=False,
    )

    environment: Literal["local", "test", "production"] = "local"
    database_url: str = "sqlite:///./data/photo_style.sqlite3"
    asset_backend: Literal["local", "s3"] = "local"
    asset_root: Path = Path("./data/assets")
    public_base_url: str = "http://127.0.0.1:8000"
    queue_backend: Literal["inprocess", "celery"] = "inprocess"
    redis_url: str = "redis://127.0.0.1:6379/0"
    provider: Literal["fake", "sdxl_ip_adapter_8gb_v1"] = "fake"

    api_key: SecretStr | None = None
    rate_limit_backend: Literal["memory", "redis"] = "memory"
    rate_limit_requests_per_minute: int = Field(default=0, ge=0, le=100_000)

    allow_inline_base64: bool = False
    allow_remote_urls: bool = False
    allowed_url_hosts: str = ""
    max_download_bytes: int = Field(default=15 * 1024 * 1024, ge=1024)
    max_inline_bytes: int = Field(default=2 * 1024 * 1024, ge=1024)
    max_image_pixels: int = Field(default=40_000_000, ge=1_000_000)
    min_image_side: int = Field(default=64, ge=16)
    max_metadata_bytes: int = Field(default=8192, ge=256)
    image_decode_timeout_seconds: int = Field(default=15, ge=1, le=120)
    url_timeout_seconds: int = Field(default=15, ge=1, le=120)
    max_url_redirects: int = Field(default=3, ge=0, le=10)

    job_timeout_seconds: int = Field(default=900, ge=30)
    stale_job_seconds: int = Field(default=1800, ge=60)
    max_generation_retries: int = Field(default=1, ge=0, le=1)
    original_ttl_hours: int = Field(default=24, ge=1)
    intermediate_ttl_hours: int = Field(default=24, ge=1)
    result_ttl_hours: int = Field(default=168, ge=1)
    signed_url_seconds: int = Field(default=3600, ge=60)

    moderation_backend: Literal["allow_all", "external"] = "allow_all"
    moderation_endpoint: str | None = None
    moderation_api_key: str | None = None
    log_level: str = "INFO"
    build_version: str = "dev"
    allow_fake_faults: bool = False

    s3_endpoint_url: str | None = None
    s3_public_endpoint_url: str | None = None
    s3_bucket: str = "photo-style"
    s3_region: str = "us-east-1"
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None

    model_root: Path = Path("./models")
    model_manifest_path: Path = Path("./config/model-manifest.yaml")
    model_lock_path: Path = Path("./models/model-lock.json")
    provider_gate_path: Path = Path("./config/provider-gate.json")
    embedding_cache_entries: int = Field(default=32, ge=1, le=512)
    lcm_preview_enabled: bool = False
    invisible_watermark_enabled: bool = False
    base_model_id: str = "stabilityai/stable-diffusion-xl-base-1.0"
    base_model_revision: str = "462165984030d82259a11f4367a4eed129e94a7b"
    ip_adapter_id: str = "h94/IP-Adapter"
    ip_adapter_revision: str = "018e402774aeeddd60609b4ecdb7e298259dc729"
    lcm_lora_id: str = "latent-consistency/lcm-lora-sdxl"
    lcm_lora_revision: str = "a18548dd4956b174ec5b0d78d340c8dae0a129cd"
    controlnet_enabled: bool = False
    controlnet_id: str = "xinsir/controlnet-tile-sdxl-1.0"
    controlnet_revision: str = "1ae8d9529efe58f7362a987363ff86a7904dc84f"
    allow_model_downloads: bool = False

    @field_validator("api_key", mode="before")
    @classmethod
    def normalize_empty_api_key(cls, value: object) -> object:
        return None if value == "" else value

    @property
    def allowed_url_host_set(self) -> frozenset[str]:
        return frozenset(
            host.strip().lower() for host in self.allowed_url_hosts.split(",") if host.strip()
        )

    @model_validator(mode="after")
    def validate_deployment_safety(self) -> Settings:
        if self.api_key is not None and len(self.api_key.get_secret_value()) < 16:
            raise ValueError("API keys must contain at least 16 characters")
        if self.provider != "fake" and self.queue_backend == "inprocess":
            raise ValueError("real providers require a separate worker queue")
        if self.environment == "production":
            if self.api_key is None:
                raise ValueError("production requires an API key")
            if self.moderation_backend == "allow_all":
                raise ValueError("AllowAll moderation is forbidden in production")
            if self.queue_backend == "inprocess":
                raise ValueError("the in-process queue is forbidden in production")
            if self.allow_inline_base64:
                raise ValueError("inline base64 is forbidden in production")
            if self.allow_model_downloads:
                raise ValueError("runtime model downloads are forbidden in production")
            if self.rate_limit_requests_per_minute and self.rate_limit_backend != "redis":
                raise ValueError("production rate limiting requires the Redis backend")
        if self.allow_remote_urls and not self.allowed_url_host_set:
            raise ValueError("remote URLs require a non-empty hostname allowlist")
        if self.asset_backend == "s3" and not self.s3_endpoint_url:
            raise ValueError("S3 storage requires an endpoint URL")
        return self

    def prepare_local_directories(self) -> None:
        if self.asset_backend == "local":
            self.asset_root.mkdir(parents=True, exist_ok=True)
        if self.database_url.startswith("sqlite:///"):
            database_path = Path(self.database_url.removeprefix("sqlite:///"))
            database_path.parent.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.prepare_local_directories()
    return settings
