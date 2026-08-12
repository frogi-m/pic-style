from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import json
import math
import statistics
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageFilter, ImageOps, ImageStat

from photo_style_skill.hardware import collect_hardware_report
from photo_style_skill.model_manifest import (
    ModelManifest,
    load_model_manifest,
    resolve_component_dir,
    sha256_file,
    verify_prepared_models,
)


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(percentile * len(ordered)) - 1))
    return ordered[index]


def _package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _runtime_diagnostics() -> dict[str, Any]:
    packages: dict[str, dict[str, Any]] = {}
    import_errors: list[str] = []
    for name in ("torch", "torchvision", "diffusers", "transformers", "accelerate", "peft"):
        record: dict[str, Any] = {"version": _package_version(name), "importable": False}
        try:
            importlib.import_module(name)
            record["importable"] = True
        except Exception as exc:  # import compatibility is exactly what this preflight audits
            record["error"] = f"{type(exc).__name__}: {exc}"
            import_errors.append(name)
        packages[name] = record

    pipeline_importable = False
    try:
        from diffusers import (
            AutoPipelineForImage2Image,
            DPMSolverMultistepScheduler,
            LCMScheduler,
        )

        del AutoPipelineForImage2Image, DPMSolverMultistepScheduler, LCMScheduler
        pipeline_importable = True
    except Exception as exc:
        import_errors.append("diffusers_combined_pipeline")
        packages["diffusers_combined_pipeline"] = {
            "importable": False,
            "error": f"{type(exc).__name__}: {exc}",
        }

    cuda: dict[str, Any] = {
        "available": False,
        "device_count": 0,
        "compiled_cuda": None,
        "cudnn_version": None,
        "devices": [],
    }
    if packages["torch"]["importable"]:
        import torch

        cuda["available"] = torch.cuda.is_available()
        cuda["device_count"] = torch.cuda.device_count()
        cuda["compiled_cuda"] = torch.version.cuda
        cuda["cudnn_version"] = torch.backends.cudnn.version()  # type: ignore[no-untyped-call]
        cuda["sdpa_available"] = hasattr(torch.nn.functional, "scaled_dot_product_attention")
        if torch.cuda.is_available():
            for index in range(torch.cuda.device_count()):
                properties = torch.cuda.get_device_properties(index)
                free_bytes, total_bytes = torch.cuda.mem_get_info(index)
                cuda["devices"].append(
                    {
                        "index": index,
                        "name": properties.name,
                        "compute_capability": list(torch.cuda.get_device_capability(index)),
                        "total_memory_mib": total_bytes / 1024**2,
                        "free_memory_mib_at_preflight": free_bytes / 1024**2,
                    }
                )
    capacity_ok = bool(cuda["devices"]) and any(
        float(device["total_memory_mib"]) >= 7800 for device in cuda["devices"]
    )
    ready = not import_errors and pipeline_importable and bool(cuda["available"]) and capacity_ok
    return {
        "packages": packages,
        "import_errors": import_errors,
        "combined_pipeline_importable": pipeline_importable,
        "cuda": cuda,
        "target_capacity_detected": capacity_ok,
        "ready": ready,
    }


def _preflight(
    manifest: ModelManifest,
    root: Path,
    lock_path: Path,
) -> dict[str, Any]:
    runtime = _runtime_diagnostics()
    model_errors = verify_prepared_models(
        manifest,
        root,
        lock_path=lock_path,
        verify_hashes=False,
    )
    return {
        "runtime": runtime,
        "model_lock": str(lock_path),
        "model_errors": model_errors,
        "ready": runtime["ready"] and not model_errors,
    }


def _edge_mean(image: Image.Image) -> tuple[int, int, int]:
    width, height = image.size
    bands = (
        image.crop((0, 0, width, 1)),
        image.crop((0, height - 1, width, height)),
        image.crop((0, 0, 1, height)),
        image.crop((width - 1, 0, width, height)),
    )
    sums = [0.0, 0.0, 0.0]
    pixels = 0
    for band in bands:
        stats = ImageStat.Stat(band)
        count = band.width * band.height
        pixels += count
        for channel, total in enumerate(stats.sum[:3]):
            sums[channel] += total
    return tuple(round(value / pixels) for value in sums)  # type: ignore[return-value]


def _prepare_images(
    content_path: Path, style_path: Path, long_edge: int
) -> tuple[Image.Image, Image.Image]:
    with Image.open(content_path) as source:
        content = ImageOps.exif_transpose(source).convert("RGB")
    scale = long_edge / max(content.size)
    width = max(64, round(content.width * scale / 8) * 8)
    height = max(64, round(content.height * scale / 8) * 8)
    content = content.resize((width, height), Image.Resampling.LANCZOS)

    with Image.open(style_path) as source:
        style_source = ImageOps.exif_transpose(source).convert("RGB")
    contained = ImageOps.contain(style_source, (512, 512), Image.Resampling.LANCZOS)
    style = Image.new("RGB", (512, 512), _edge_mean(style_source))
    offset = ((512 - contained.width) // 2, (512 - contained.height) // 2)
    style.paste(contained, offset)
    return content, style


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return max(-1.0, min(1.0, dot / (left_norm * right_norm)))


def _content_similarity_proxy(content: Image.Image, output: Image.Image) -> float:
    content_edges = content.convert("L").filter(ImageFilter.FIND_EDGES).resize((32, 32))
    output_edges = output.convert("L").filter(ImageFilter.FIND_EDGES).resize((32, 32))
    left = [float(value) for value in _image_values(content_edges)]
    right = [float(value) for value in _image_values(output_edges)]
    return _cosine_similarity(left, right)


def _style_similarity_proxy(style: Image.Image, output: Image.Image) -> float:
    style_histogram = [float(value) for value in style.resize((128, 128)).histogram()]
    output_histogram = [float(value) for value in output.resize((128, 128)).histogram()]
    return _cosine_similarity(style_histogram, output_histogram)


def _image_values(image: Image.Image) -> Any:
    flattened = getattr(image, "get_flattened_data", None)
    return flattened() if flattened is not None else image.getdata()


def _scheduler_steps_for_effective_steps(effective_steps: int, strength: float) -> int:
    scheduler_steps = max(effective_steps, math.ceil(effective_steps / strength))
    while int(scheduler_steps * strength) < effective_steps:
        scheduler_steps += 1
    return scheduler_steps


class _PeakRSSSampler:
    def __init__(self) -> None:
        self.peak_mib = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def __enter__(self) -> _PeakRSSSampler:
        import psutil

        process = psutil.Process()

        def sample() -> None:
            while not self._stop.wait(0.05):
                self.peak_mib = max(self.peak_mib, process.memory_info().rss / 1024**2)

        self.peak_mib = process.memory_info().rss / 1024**2
        self._thread = threading.Thread(target=sample, name="benchmark-rss", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_args: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1)


def _run_case(
    *,
    pipeline: Any,
    torch: Any,
    content_path: Path,
    style_path: Path,
    output_dir: Path,
    index: int,
    phase: str,
    size: int,
    effective_steps: int,
    denoise_strength: float,
    scheduler: str,
    seed: int,
    prompt: str = "",
    negative_prompt: str = "",
    style_scale: float = 1.0,
    guidance_scale: float = 1.0,
) -> dict[str, Any]:
    content, style = _prepare_images(content_path, style_path, size)
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
    torch.cuda.synchronize()
    started = time.perf_counter()
    scheduler_steps = _scheduler_steps_for_effective_steps(effective_steps, denoise_strength)
    actual_steps = 0

    def count_step(
        _pipeline: Any,
        _step_index: int,
        _timestep: Any,
        callback_kwargs: dict[str, Any],
    ) -> dict[str, Any]:
        nonlocal actual_steps
        actual_steps += 1
        return callback_kwargs

    case: dict[str, Any] = {
        "phase": phase,
        "long_edge": size,
        "target_effective_steps": effective_steps,
        "scheduler_steps": scheduler_steps,
        "denoise_strength": denoise_strength,
        "scheduler": scheduler,
        "seed": seed,
        "prompt": prompt,
        "negative_prompt": negative_prompt,
        "style_scale": style_scale,
        "guidance_scale": guidance_scale,
    }
    with _PeakRSSSampler() as memory:
        try:
            pipeline.set_ip_adapter_scale(
                {
                    "down": {"block_2": [0.0, style_scale]},
                    "up": {"block_0": [0.0, style_scale, 0.0]},
                }
            )
            generator = torch.Generator(device="cpu").manual_seed(seed)
            result = pipeline(
                prompt=prompt,
                negative_prompt=negative_prompt,
                image=content,
                ip_adapter_image=style,
                strength=denoise_strength,
                num_inference_steps=scheduler_steps,
                guidance_scale=guidance_scale,
                generator=generator,
                callback_on_step_end=count_step,
                callback_on_step_end_tensor_inputs=[],
            ).images[0]
            torch.cuda.synchronize()
            latency = time.perf_counter() - started
            output_path = (
                output_dir
                / f"gate_{index:02d}_{phase}_{size}px_{effective_steps}effective.png"
            )
            result.save(output_path)
            variance = sum(ImageStat.Stat(result.resize((64, 64))).var) / 3.0
            valid = (
                result.size == content.size
                and variance >= 0.25
                and actual_steps == effective_steps
            )
            case.update(
                {
                    "status": "ok" if valid else "invalid",
                    "latency_seconds": latency,
                    "actual_inference_steps": actual_steps,
                    "width": result.width,
                    "height": result.height,
                    "pixel_variance": variance,
                    "content_similarity": _content_similarity_proxy(content, result),
                    "content_similarity_method": "32x32_edge_cosine_proxy",
                    "style_similarity": _style_similarity_proxy(style, result),
                    "style_similarity_method": "128x128_rgb_histogram_cosine_proxy",
                    "output": str(output_path),
                }
            )
        except torch.cuda.OutOfMemoryError as exc:
            case.update(
                {
                    "status": "oom",
                    "latency_seconds": time.perf_counter() - started,
                    "error": str(exc),
                }
            )
            torch.cuda.empty_cache()
        except Exception as exc:  # preserve evidence and continue the remaining gate cases
            case.update(
                {
                    "status": "error",
                    "latency_seconds": time.perf_counter() - started,
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                }
            )
    case["peak_vram_allocated_mib"] = torch.cuda.max_memory_allocated() / 1024**2
    case["peak_vram_reserved_mib"] = torch.cuda.max_memory_reserved() / 1024**2
    case["peak_system_rss_mib"] = memory.peak_mib
    return case


def _load_combined_pipeline(
    manifest: ModelManifest, root: Path
) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    import torch
    from diffusers import AutoPipelineForImage2Image, LCMScheduler

    base = resolve_component_dir(root, manifest.base)
    adapter = resolve_component_dir(root, manifest.ip_adapter)
    accelerator = resolve_component_dir(root, manifest.preview_accelerator)
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
    load_started = time.perf_counter()
    with _PeakRSSSampler() as load_memory:
        pipeline = AutoPipelineForImage2Image.from_pretrained(  # type: ignore[no-untyped-call]
            base,
            torch_dtype=torch.float16,
            variant=manifest.base.variant,
            local_files_only=True,
            use_safetensors=True,
        )
        base_scheduler_config = dict(pipeline.scheduler.config)
        pipeline.load_ip_adapter(
            adapter,
            subfolder=manifest.ip_adapter.subfolder,
            weight_name=manifest.ip_adapter.weight_name,
            image_encoder_folder=manifest.ip_adapter.image_encoder_subfolder,
            local_files_only=True,
        )
        pipeline.set_ip_adapter_scale(
            {
                "down": {"block_2": [0.0, 1.0]},
                "up": {"block_0": [0.0, 1.0, 0.0]},
            }
        )
        pipeline.load_lora_weights(
            accelerator,
            weight_name=manifest.preview_accelerator.weight_name,
            adapter_name="lcm-preview",
            local_files_only=True,
        )
        pipeline.scheduler = LCMScheduler.from_config(  # type: ignore[no-untyped-call]
            base_scheduler_config
        )
        pipeline.enable_vae_tiling()
        pipeline.enable_model_cpu_offload()
    cold_load_seconds = time.perf_counter() - load_started
    active_adapters = (
        list(pipeline.get_active_adapters())
        if hasattr(pipeline, "get_active_adapters")
        else []
    )
    metrics = {
        "loaded": True,
        "cold_load_seconds": cold_load_seconds,
        "cold_load_peak_system_rss_mib": load_memory.peak_mib,
        "vram_allocated_mib_after_load": torch.cuda.memory_allocated() / 1024**2,
        "vram_reserved_mib_after_load": torch.cuda.memory_reserved() / 1024**2,
        "pipeline_class": type(pipeline).__name__,
        "scheduler_class": type(pipeline.scheduler).__name__,
        "ip_adapter_image_encoder_loaded": getattr(pipeline, "image_encoder", None) is not None,
        "active_lora_adapters": active_adapters,
        "model_cpu_offload_enabled": True,
        "vae_tiling_enabled": True,
    }
    return pipeline, base_scheduler_config, metrics


def _run_gate(
    manifest: ModelManifest,
    root: Path,
    content_path: Path,
    style_path: Path,
    output_dir: Path,
    stability_runs: int,
    manual_quality_accepted: bool,
) -> dict[str, Any]:
    import torch
    from diffusers import DPMSolverMultistepScheduler

    output_dir.mkdir(parents=True, exist_ok=True)
    pipeline, base_scheduler_config, load_metrics = _load_combined_pipeline(manifest, root)
    cold_load_seconds = float(load_metrics["cold_load_seconds"])
    cold_load_peak_rss_mib = float(load_metrics["cold_load_peak_system_rss_mib"])

    cases: list[dict[str, Any]] = []
    index = 0
    denoise_strength = 0.35

    def run(phase: str, size: int, effective_steps: int, scheduler: str) -> None:
        nonlocal index
        cases.append(
            _run_case(
                pipeline=pipeline,
                torch=torch,
                content_path=content_path,
                style_path=style_path,
                output_dir=output_dir,
                index=index,
                phase=phase,
                size=size,
                effective_steps=effective_steps,
                denoise_strength=denoise_strength,
                scheduler=scheduler,
                seed=1701 + index,
            )
        )
        index += 1

    run("first_warm_preview", 512, 4, "LCMScheduler")
    for size, steps in ((512, 4), (640, 6)):
        for _ in range(3):
            run("preview_measurement", size, steps, "LCMScheduler")
    for _ in range(stability_runs):
        run("stability_preview", 512, 4, "LCMScheduler")

    pipeline.unload_lora_weights()
    pipeline.scheduler = DPMSolverMultistepScheduler.from_config(  # type: ignore[no-untyped-call]
        base_scheduler_config
    )
    for size, steps in ((512, 10), (640, 12), (768, 16)):
        run("base_path", size, steps, "DPMSolverMultistepScheduler")

    measured_latencies = [
        float(case["latency_seconds"])
        for case in cases
        if case["phase"] == "preview_measurement" and case["status"] == "ok"
    ]
    preview_p50 = statistics.median(measured_latencies) if measured_latencies else None
    preview_p95 = _percentile(measured_latencies, 0.95)
    stability_cases = [case for case in cases if case["phase"] == "stability_preview"]
    stability_passed = len(stability_cases) == stability_runs and all(
        case["status"] == "ok" for case in stability_cases
    )
    failures = sum(case["status"] != "ok" for case in cases)
    peak_vram_mib = max(
        [torch.cuda.max_memory_allocated() / 1024**2]
        + [float(case["peak_vram_allocated_mib"]) for case in cases]
    )
    peak_vram_reserved_mib = max(float(case["peak_vram_reserved_mib"]) for case in cases)
    peak_system_rss_mib = max(
        [cold_load_peak_rss_mib] + [float(case["peak_system_rss_mib"]) for case in cases]
    )
    _, total_vram_bytes = torch.cuda.mem_get_info()
    total_vram_mib = total_vram_bytes / 1024**2
    engineering_passed = bool(
        failures == 0
        and stability_passed
        and preview_p50 is not None
        and preview_p50 <= 60
        and preview_p95 is not None
        and preview_p95 <= 120
        and peak_vram_reserved_mib <= total_vram_mib
    )
    gate_passed = engineering_passed and manual_quality_accepted
    return {
        "cold_load_seconds": cold_load_seconds,
        "cold_load_peak_system_rss_mib": cold_load_peak_rss_mib,
        "load_smoke": load_metrics,
        "first_warm_preview_seconds": cases[0].get("latency_seconds"),
        "cases": cases,
        "preview_p50_seconds": preview_p50,
        "preview_p95_seconds": preview_p95,
        "peak_vram_allocated_mib": peak_vram_mib,
        "peak_vram_reserved_mib": peak_vram_reserved_mib,
        "vram_capacity_mib": total_vram_mib,
        "peak_system_rss_mib": peak_system_rss_mib,
        "stability_runs_required": stability_runs,
        "stability_passed": stability_passed,
        "manual_quality_accepted": manual_quality_accepted,
        "failures": failures,
        "engineering_passed": engineering_passed,
        "gate_passed": gate_passed,
        "coverage": {
            "resolutions": [512, 640, 768],
            "accelerated_steps": [4, 6],
            "base_steps": [10, 12, 16],
            "controlnet_experimental": "not_run_disabled",
        },
        "configuration": {
            "precision": manifest.runtime.precision,
            "attention_backend": manifest.runtime.attention_backend,
            "vae_tiling": manifest.runtime.vae_tiling,
            "cpu_offload": manifest.runtime.cpu_offload,
            "controlnet": False,
            "denoise_strength": denoise_strength,
            "step_accounting": "callback-counted effective img2img denoising steps",
            "pipeline": "LCM-LoRA + IP-Adapter style layers + SDXL img2img",
        },
    }


def _write_markdown(report: dict[str, Any], path: Path) -> None:
    gate = report.get("gate", {})
    preflight = report.get("preflight", {})
    load_smoke = report.get("load_smoke", gate.get("load_smoke", {}))
    lines = [
        "# Local 8 GB benchmark",
        "",
        f"Generated: {report['generated_at']}",
        f"Status: {report['status']}",
        f"Manifest fingerprint: {report['model_manifest_fingerprint']}",
        f"Preflight ready: {preflight.get('ready', False)}",
        f"Gate passed: {gate.get('gate_passed', False)}",
        f"Combined load: {load_smoke.get('loaded', False)}",
        f"Cold load seconds: {gate.get('cold_load_seconds', 'not measured')}",
        f"First warm preview seconds: {gate.get('first_warm_preview_seconds', 'not measured')}",
        f"Preview P50 seconds: {gate.get('preview_p50_seconds', 'not measured')}",
        f"Preview P95 seconds: {gate.get('preview_p95_seconds', 'not measured')}",
        f"Peak VRAM reserved MiB: {gate.get('peak_vram_reserved_mib', 'not measured')}",
        f"Peak system RSS MiB: {gate.get('peak_system_rss_mib', 'not measured')}",
        f"Ten-run stability: {gate.get('stability_passed', False)}",
        f"Manual quality accepted: {gate.get('manual_quality_accepted', False)}",
        "",
        "Similarity values are dependency-free proxies; final content/style acceptance is human.",
        "A pass requires all cases, timing/memory thresholds, ten stable runs, "
        "and explicit review.",
    ]
    model_errors = preflight.get("model_errors", [])
    if model_errors:
        lines.extend(["", "## Preflight blockers", ""])
        lines.extend(f"- {error}" for error in model_errors)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the isolated local 8 GB provider gate.")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path("models"))
    parser.add_argument("--model-lock", type=Path, default=Path("models/model-lock.json"))
    parser.add_argument(
        "--suite", choices=("preflight", "load", "gate"), default="preflight"
    )
    parser.add_argument("--content", type=Path)
    parser.add_argument("--style", type=Path)
    parser.add_argument(
        "--evaluation-label",
        choices=("fixed_private_pair", "synthetic_diagnostic_fixture"),
        default="fixed_private_pair",
    )
    parser.add_argument("--output-dir", type=Path, default=Path("benchmark-results"))
    parser.add_argument("--stability-runs", type=int, default=10)
    parser.add_argument("--accept-manual-quality", action="store_true")
    args = parser.parse_args()

    if args.stability_runs < 10:
        raise SystemExit("--stability-runs must be at least 10 for the feasibility gate")
    if args.evaluation_label == "synthetic_diagnostic_fixture" and args.accept_manual_quality:
        raise SystemExit("synthetic diagnostic fixtures cannot receive manual quality acceptance")
    manifest = load_model_manifest(args.manifest)
    preflight = _preflight(manifest, args.root, args.model_lock)
    report: dict[str, Any] = {
        "schema_version": "local_8gb_benchmark_v2",
        "generated_at": datetime.now(UTC).isoformat(),
        "hardware": collect_hardware_report(),
        "model_manifest_version": manifest.version,
        "model_manifest_fingerprint": manifest.fingerprint,
        "model_revisions": {
            key: entry.revision for key, entry in manifest.components()
        },
        "preflight": preflight,
        "status": "blocked",
    }
    if args.suite == "preflight":
        report["status"] = "ready" if preflight["ready"] else "blocked"
    elif args.suite == "load":
        if not preflight["ready"]:
            report["blocker"] = "CUDA runtime or verified local model snapshots are not ready."
        else:
            pipeline, _scheduler_config, load_smoke = _load_combined_pipeline(
                manifest, args.root
            )
            report["load_smoke"] = load_smoke
            report["status"] = "loaded"
            del pipeline
            import torch

            torch.cuda.empty_cache()
    elif args.suite == "gate":
        if not preflight["ready"]:
            report["blocker"] = "CUDA runtime or verified local model snapshots are not ready."
        elif args.content is None or args.style is None:
            report["blocker"] = "--content and --style are required for the gate suite."
        elif not args.content.is_file() or not args.style.is_file():
            report["blocker"] = "The fixed content/style image pair does not exist."
        else:
            report["evaluation_inputs"] = {
                "label": args.evaluation_label,
                "content_sha256": sha256_file(args.content),
                "style_sha256": sha256_file(args.style),
            }
            report["gate"] = _run_gate(
                manifest,
                args.root,
                args.content,
                args.style,
                args.output_dir,
                args.stability_runs,
                args.accept_manual_quality,
            )
            if args.evaluation_label == "synthetic_diagnostic_fixture":
                report["status"] = (
                    "diagnostic_passed"
                    if report["gate"]["engineering_passed"]
                    else "diagnostic_failed"
                )
            else:
                if report["gate"]["gate_passed"]:
                    report["status"] = "passed"
                elif report["gate"]["engineering_passed"]:
                    report["status"] = "awaiting_manual_quality"
                else:
                    report["status"] = "failed"
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "local_8gb_benchmark.json"
    markdown_path = args.output_dir / "local_8gb_benchmark.md"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _write_markdown(report, markdown_path)
    print(f"Wrote {json_path} and {markdown_path}; status={report['status']}")
    if args.suite == "gate" and report["status"] not in {"passed", "diagnostic_passed"}:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
