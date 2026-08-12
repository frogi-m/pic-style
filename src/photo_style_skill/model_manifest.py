from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

_COMMIT_SHA = re.compile(r"^[0-9a-f]{40}$")
_FILE_SHA256 = re.compile(r"^[0-9a-f]{64}$")
MODEL_MARKER_NAME = ".photo-style-model.json"


def _validate_relative_posix_path(value: str, field_name: str) -> str:
    candidate = PurePosixPath(value)
    if candidate.is_absolute() or ".." in candidate.parts or not candidate.parts:
        raise ValueError(f"{field_name} must be a safe relative POSIX path")
    if "\\" in value:
        raise ValueError(f"{field_name} must use POSIX separators")
    return value


class RequiredModelFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    size_bytes: int = Field(ge=1)
    sha256: str | None = None

    @field_validator("path")
    @classmethod
    def validate_path(cls, value: str) -> str:
        return _validate_relative_posix_path(value, "required file path")

    @field_validator("sha256")
    @classmethod
    def validate_sha256(cls, value: str | None) -> str | None:
        if value is not None and not _FILE_SHA256.fullmatch(value):
            raise ValueError("sha256 must be a lowercase 64-character digest")
        return value


class ModelArtifact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[^/\s]+/[^/\s]+$")
    revision: str
    local_path: str
    source_url: HttpUrl
    license: str = Field(min_length=1)
    license_url: HttpUrl
    requires_license_acceptance: bool = True
    estimated_download_bytes: int = Field(ge=1)
    allow_patterns: tuple[str, ...] = Field(min_length=1)
    required_files: tuple[RequiredModelFile, ...] = Field(min_length=1)

    @field_validator("revision")
    @classmethod
    def validate_revision(cls, value: str) -> str:
        if not _COMMIT_SHA.fullmatch(value):
            raise ValueError("revision must be an immutable lowercase 40-character commit SHA")
        return value

    @field_validator("local_path")
    @classmethod
    def validate_local_path(cls, value: str) -> str:
        return _validate_relative_posix_path(value, "local_path")

    @field_validator("allow_patterns")
    @classmethod
    def validate_patterns(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        for value in values:
            _validate_relative_posix_path(value, "allow pattern")
        return values

    @model_validator(mode="after")
    def validate_file_set(self) -> ModelArtifact:
        paths = [item.path for item in self.required_files]
        if len(paths) != len(set(paths)):
            raise ValueError("required_files contains duplicate paths")
        declared_size = sum(item.size_bytes for item in self.required_files)
        if declared_size != self.estimated_download_bytes:
            raise ValueError(
                "estimated_download_bytes must equal the sum of required file sizes"
            )
        return self


class BaseModelArtifact(ModelArtifact):
    variant: str = "fp16"


class IPAdapterArtifact(ModelArtifact):
    subfolder: str
    weight_name: str
    image_encoder_subfolder: str

    @field_validator("subfolder", "weight_name", "image_encoder_subfolder")
    @classmethod
    def validate_adapter_path(cls, value: str) -> str:
        return _validate_relative_posix_path(value, "IP-Adapter path")


class PreviewAcceleratorArtifact(ModelArtifact):
    weight_name: str

    @field_validator("weight_name")
    @classmethod
    def validate_weight_name(cls, value: str) -> str:
        return _validate_relative_posix_path(value, "preview weight_name")


class ControlNetArtifact(ModelArtifact):
    enabled: bool = False
    experimental: bool = True


class RuntimePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    precision: str
    attention_backend: str
    vae_tiling: bool
    cpu_offload: str
    sequential_cpu_offload: bool
    max_concurrency: int = Field(ge=1, le=1)
    local_files_only: bool


class ProfileConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sizes: tuple[int, ...] = Field(min_length=1)
    steps: tuple[int, ...] = Field(min_length=1)
    scheduler: str
    accelerator: str | None = None


class ModelManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = Field(pattern=r"^model_manifest_v[0-9]+$")
    runtime_downloads_allowed: bool
    provider: str
    base: BaseModelArtifact
    ip_adapter: IPAdapterArtifact
    preview_accelerator: PreviewAcceleratorArtifact
    controlnet: ControlNetArtifact
    runtime: RuntimePolicy
    profiles: dict[str, ProfileConfig]

    @model_validator(mode="after")
    def validate_runtime_safety(self) -> ModelManifest:
        if self.runtime_downloads_allowed:
            raise ValueError("runtime model downloads must remain disabled")
        if not self.runtime.local_files_only:
            raise ValueError("the real provider must load local files only")
        if self.runtime.sequential_cpu_offload:
            raise ValueError("sequential CPU offload is not an approved default")
        return self

    def components(self, include_disabled: bool = False) -> Iterator[tuple[str, ModelArtifact]]:
        yield "base", self.base
        yield "ip_adapter", self.ip_adapter
        yield "preview_accelerator", self.preview_accelerator
        if self.controlnet.enabled or include_disabled:
            yield "controlnet", self.controlnet

    @property
    def fingerprint(self) -> str:
        serialized = json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        return hashlib.sha256(serialized).hexdigest()

    @property
    def active_download_bytes(self) -> int:
        return sum(entry.estimated_download_bytes for _, entry in self.components())


def load_model_manifest(path: Path) -> ModelManifest:
    payload: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("model manifest must be an object")
    return ModelManifest.model_validate(payload)


def resolve_component_dir(root: Path, entry: ModelArtifact) -> Path:
    resolved_root = root.resolve()
    destination = (resolved_root / Path(entry.local_path)).resolve()
    if destination == resolved_root or resolved_root not in destination.parents:
        raise ValueError(f"model path escapes model root: {entry.local_path}")
    return destination


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_prepared_models(
    manifest: ModelManifest,
    root: Path,
    *,
    lock_path: Path | None = None,
    verify_hashes: bool = False,
    include_disabled: bool = False,
) -> list[str]:
    errors: list[str] = []
    resolved_root = root.resolve()
    lock_files: dict[str, dict[str, Any]] = {}
    lock_components: dict[str, dict[str, Any]] = {}
    if lock_path is not None:
        try:
            lock_payload = json.loads(lock_path.read_text(encoding="utf-8"))
            if lock_payload.get("version") != "model_lock_v2":
                errors.append(f"unsupported model lock version: {lock_path}")
            if lock_payload.get("model_manifest_fingerprint") != manifest.fingerprint:
                errors.append("model lock does not match the current model manifest")
            lock_files = {
                str(item.get("path")): item
                for item in lock_payload.get("files", [])
                if isinstance(item, dict)
            }
            lock_components = {
                str(name): item
                for name, item in lock_payload.get("components", {}).items()
                if isinstance(item, dict)
            }
        except (OSError, ValueError, TypeError) as exc:
            errors.append(f"cannot read model lock {lock_path}: {type(exc).__name__}")

    for component, entry in manifest.components(include_disabled=include_disabled):
        directory = resolve_component_dir(resolved_root, entry)
        if not directory.is_dir():
            errors.append(f"missing prepared model directory for {component}: {directory}")
            continue
        marker_path = directory / MODEL_MARKER_NAME
        try:
            marker = json.loads(marker_path.read_text(encoding="utf-8"))
            if marker.get("id") != entry.id or marker.get("revision") != entry.revision:
                errors.append(f"prepared marker mismatch for {component}: {marker_path}")
            if marker.get("model_manifest_fingerprint") != manifest.fingerprint:
                errors.append(f"prepared marker is stale for {component}: {marker_path}")
            if (
                entry.requires_license_acceptance
                and marker.get("license_acceptance_attested") is not True
            ):
                errors.append(f"license acceptance is not attested for {component}")
        except (OSError, ValueError, TypeError):
            errors.append(f"missing or invalid prepared marker for {component}: {marker_path}")

        lock_component = lock_components.get(component) if lock_path is not None else None
        if lock_path is not None and lock_component is None:
            errors.append(f"model lock is missing component metadata for {component}")
        elif (
            lock_component is not None
            and entry.requires_license_acceptance
            and lock_component.get("license_acceptance_attested") is not True
        ):
            errors.append(f"model lock lacks license acceptance for {component}")

        for required in entry.required_files:
            file_path = directory / Path(required.path)
            relative_path = file_path.relative_to(resolved_root).as_posix()
            if not file_path.is_file():
                errors.append(f"missing required model file: {relative_path}")
                continue
            actual_size = file_path.stat().st_size
            if actual_size != required.size_bytes:
                errors.append(
                    f"size mismatch for {relative_path}: {actual_size} != {required.size_bytes}"
                )
                continue
            lock_entry = lock_files.get(relative_path) if lock_path is not None else None
            if lock_path is not None and lock_entry is None:
                errors.append(f"model lock is missing {relative_path}")
            elif lock_entry is not None:
                if lock_entry.get("size_bytes") != required.size_bytes:
                    errors.append(f"model lock size mismatch for {relative_path}")
                if required.sha256 and lock_entry.get("sha256") != required.sha256:
                    errors.append(f"model lock SHA-256 mismatch for {relative_path}")
            if verify_hashes and required.sha256:
                actual_sha256 = sha256_file(file_path)
                if actual_sha256 != required.sha256:
                    errors.append(f"SHA-256 mismatch for {relative_path}")
    return errors
