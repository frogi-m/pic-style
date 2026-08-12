from __future__ import annotations

import argparse
import json
import os
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from photo_style_skill.model_manifest import (
    MODEL_MARKER_NAME,
    ModelArtifact,
    ModelManifest,
    load_model_manifest,
    resolve_component_dir,
    sha256_file,
    verify_prepared_models,
)


def _human_bytes(value: int) -> str:
    size = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{size:.2f} {unit}"
        size /= 1024
    raise AssertionError("unreachable")


def _components(
    manifest: ModelManifest, include_controlnet: bool
) -> list[tuple[str, ModelArtifact]]:
    return list(manifest.components(include_disabled=include_controlnet))


def print_plan(manifest: ModelManifest, root: Path, include_controlnet: bool) -> None:
    print(f"Manifest: {manifest.version} sha256={manifest.fingerprint}")
    print(f"Destination root: {root.resolve()}")
    total = 0
    for component, entry in _components(manifest, include_controlnet):
        total += entry.estimated_download_bytes
        print(
            f"- {component}: {entry.id} @ {entry.revision}\n"
            f"  license={entry.license} review={entry.license_url}\n"
            f"  download={_human_bytes(entry.estimated_download_bytes)} "
            f"files={len(entry.required_files)} destination={resolve_component_dir(root, entry)}"
        )
    print(f"Selected download total: {_human_bytes(total)}")
    if not manifest.controlnet.enabled and not include_controlnet:
        print("ControlNet: disabled and excluded from the default 8 GB path")


def _existing_ancestor(path: Path) -> Path:
    candidate = path.resolve()
    while not candidate.exists() and candidate.parent != candidate:
        candidate = candidate.parent
    return candidate


def _assert_disk_capacity(manifest: ModelManifest, root: Path, include_controlnet: bool) -> None:
    total = sum(
        entry.estimated_download_bytes
        for _, entry in _components(manifest, include_controlnet)
    )
    free = shutil.disk_usage(_existing_ancestor(root)).free
    reserve = max(2 * 1024**3, int(total * 0.10))
    if free < total + reserve:
        raise RuntimeError(
            f"insufficient disk space: need {_human_bytes(total + reserve)}, "
            f"have {_human_bytes(free)}"
        )


def _verify_required_files(entry: ModelArtifact, destination: Path) -> None:
    for required in entry.required_files:
        file_path = destination / Path(required.path)
        if not file_path.is_file():
            raise RuntimeError(f"download did not produce required file: {file_path}")
        if file_path.stat().st_size != required.size_bytes:
            raise RuntimeError(f"downloaded file has unexpected size: {file_path}")
        if required.sha256 and sha256_file(file_path) != required.sha256:
            raise RuntimeError(f"downloaded file failed SHA-256 validation: {file_path}")


def _write_marker(
    manifest: ModelManifest,
    component: str,
    entry: ModelArtifact,
    destination: Path,
) -> None:
    marker = {
        "version": "prepared_model_v1",
        "prepared_at": datetime.now(UTC).isoformat(),
        "component": component,
        "id": entry.id,
        "revision": entry.revision,
        "license": entry.license,
        "license_url": str(entry.license_url),
        "license_acceptance_attested": True,
        "model_manifest_fingerprint": manifest.fingerprint,
    }
    (destination / MODEL_MARKER_NAME).write_text(
        json.dumps(marker, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def _download_snapshot_with_retries(
    snapshot_download: Any,
    *,
    entry: ModelArtifact,
    destination: Path,
    hub_cache: Path,
    attempts: int = 5,
) -> None:
    for attempt in range(1, attempts + 1):
        try:
            snapshot_download(
                repo_id=entry.id,
                revision=entry.revision,
                local_dir=destination,
                allow_patterns=list(entry.allow_patterns),
                cache_dir=hub_cache,
            )
            return
        except Exception as exc:
            if attempt == attempts:
                raise
            delay_seconds = min(20, 2**attempt)
            print(
                f"Download attempt {attempt}/{attempts} failed for {entry.id}: "
                f"{type(exc).__name__}; retrying in {delay_seconds}s"
            )
            time.sleep(delay_seconds)


def download_models(manifest: ModelManifest, root: Path, include_controlnet: bool) -> None:
    cache_root = (root.resolve() / ".cache" / "huggingface").resolve()
    xet_cache = cache_root / "xet"
    hub_cache = cache_root / "hub"
    xet_cache.mkdir(parents=True, exist_ok=True)
    hub_cache.mkdir(parents=True, exist_ok=True)
    os.environ["HF_HOME"] = str(cache_root)
    os.environ["HF_XET_CACHE"] = str(xet_cache)
    try:
        from huggingface_hub import snapshot_download
    except ImportError as exc:
        raise RuntimeError("huggingface_hub is required for model preparation") from exc

    _assert_disk_capacity(manifest, root, include_controlnet)
    for component, entry in _components(manifest, include_controlnet):
        destination = resolve_component_dir(root, entry)
        destination.mkdir(parents=True, exist_ok=True)
        print(f"Downloading {component}: {entry.id} @ {entry.revision}")
        _download_snapshot_with_retries(
            snapshot_download,
            entry=entry,
            destination=destination,
            hub_cache=hub_cache,
        )
        _verify_required_files(entry, destination)
        _write_marker(manifest, component, entry, destination)
        print(f"Verified {component}: {destination}")


def write_lock(
    manifest: ModelManifest,
    root: Path,
    output: Path,
    include_controlnet: bool,
) -> None:
    resolved_root = root.resolve()
    files: list[dict[str, Any]] = []
    component_records: dict[str, dict[str, Any]] = {}
    for component, entry in _components(manifest, include_controlnet):
        directory = resolve_component_dir(root, entry)
        marker = json.loads((directory / MODEL_MARKER_NAME).read_text(encoding="utf-8"))
        component_records[component] = {
            "id": entry.id,
            "revision": entry.revision,
            "license": entry.license,
            "license_url": str(entry.license_url),
            "license_acceptance_attested": marker.get(
                "license_acceptance_attested", False
            ),
        }
        for required in entry.required_files:
            path = directory / Path(required.path)
            files.append(
                {
                    "component": component,
                    "path": path.relative_to(resolved_root).as_posix(),
                    "size_bytes": path.stat().st_size,
                    "sha256": sha256_file(path),
                }
            )
    payload = {
        "version": "model_lock_v2",
        "generated_at": datetime.now(UTC).isoformat(),
        "model_manifest_version": manifest.version,
        "model_manifest_fingerprint": manifest.fingerprint,
        "components": component_records,
        "files": files,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Plan, explicitly download, and verify pinned model snapshots."
    )
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path("models"))
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--accept-model-licenses", action="store_true")
    parser.add_argument("--include-controlnet", action="store_true")
    parser.add_argument("--verify-checksums", action="store_true")
    parser.add_argument("--lock-output", type=Path, default=Path("models/model-lock.json"))
    args = parser.parse_args()

    manifest = load_model_manifest(args.manifest)
    print_plan(manifest, args.root, args.include_controlnet)
    if args.plan and not args.download:
        return
    if args.download:
        if not args.accept_model_licenses:
            raise SystemExit(
                "Review every printed license URL, then rerun with "
                "--accept-model-licenses to record your explicit acceptance."
            )
        download_models(manifest, args.root, args.include_controlnet)

    errors = verify_prepared_models(
        manifest,
        args.root,
        lock_path=None,
        verify_hashes=args.verify_checksums or args.download,
        include_disabled=args.include_controlnet,
    )
    if errors:
        raise SystemExit("\n".join(errors))
    write_lock(manifest, args.root, args.lock_output, args.include_controlnet)
    print(f"Prepared model lock: {args.lock_output}")


if __name__ == "__main__":
    main()
