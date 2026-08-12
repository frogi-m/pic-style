from __future__ import annotations

import io
import json
import logging
import math
import time
from collections import OrderedDict
from pathlib import Path
from threading import Lock, RLock
from typing import Any

from PIL import Image

from photo_style_skill.application.embeddings import embedding_cache_key
from photo_style_skill.application.parameter_mapping import map_parameters
from photo_style_skill.config import Settings
from photo_style_skill.domain.enums import ErrorCode, Quality
from photo_style_skill.domain.errors import CancelledError, SkillError
from photo_style_skill.domain.provider import (
    GenerationContext,
    PreparedImage,
    PreparedRequest,
    ProviderCapabilities,
    ProviderImage,
    ProviderResult,
)
from photo_style_skill.domain.requests import CreateJobRequest
from photo_style_skill.model_manifest import (
    ModelManifest,
    load_model_manifest,
    resolve_component_dir,
    verify_prepared_models,
)

logger = logging.getLogger(__name__)


def scheduler_steps_for_effective_steps(effective_steps: int, strength: float) -> int:
    scheduler_steps = max(effective_steps, math.ceil(effective_steps / strength))
    while int(scheduler_steps * strength) < effective_steps:
        scheduler_steps += 1
    return scheduler_steps


def style_layer_scale(scale: float) -> dict[str, dict[str, list[float]]]:
    return {
        "down": {"block_2": [0.0, scale]},
        "up": {"block_0": [0.0, scale, 0.0]},
    }


class SDXLIPAdapter8GBProvider:
    """Accepted local SDXL img2img provider for one 8 GB NVIDIA worker."""

    name = "sdxl_ip_adapter_8gb_v1"
    version = "1.0.0"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._pipeline: Any | None = None
        self._torch: Any | None = None
        self._manifest: ModelManifest | None = None
        self._base_scheduler_config: dict[str, Any] | None = None
        self._ready = False
        self._gate_verified = False
        self._lcm_loaded = False
        self._load_seconds: float | None = None
        self._load_error: str | None = None
        self._generation_lock = RLock()
        self._cancel_lock = Lock()
        self._cancelled: set[str] = set()
        self._embedding_cache: OrderedDict[str, tuple[Any, Any]] = OrderedDict()
        self._embedding_cache_hits = 0

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            multi_style=True,
            preserve_layout=True,
            recompose=True,
            per_request_training=False,
            max_width=768,
            max_height=768,
            recommended_vram_gb=8,
            embedding_cache=True,
            license_labels=("OpenRAIL++", "Apache-2.0"),
            qualities=(Quality.PREVIEW, Quality.STANDARD, Quality.HIGH),
        )

    def load(self) -> None:
        if self._ready:
            return
        with self._generation_lock:
            if self._ready:
                return
            started = time.perf_counter()
            try:
                manifest = load_model_manifest(self.settings.model_manifest_path)
                self._validate_configuration(manifest)
                self._validate_quality_gate(manifest)
                model_errors = verify_prepared_models(
                    manifest,
                    self.settings.model_root,
                    lock_path=self.settings.model_lock_path,
                    verify_hashes=False,
                )
                if model_errors:
                    raise SkillError(
                        ErrorCode.MODEL_NOT_READY,
                        "The pinned local model snapshots failed verification.",
                    )

                import torch
                from diffusers import AutoPipelineForImage2Image

                if not torch.cuda.is_available():
                    raise SkillError(
                        ErrorCode.MODEL_NOT_READY,
                        "The real provider requires an available CUDA device.",
                    )
                base = resolve_component_dir(self.settings.model_root, manifest.base)
                adapter = resolve_component_dir(self.settings.model_root, manifest.ip_adapter)
                pipeline = AutoPipelineForImage2Image.from_pretrained(  # type: ignore[no-untyped-call]
                    base,
                    torch_dtype=torch.float16,
                    variant=manifest.base.variant,
                    local_files_only=True,
                    use_safetensors=True,
                    add_watermarker=self.settings.invisible_watermark_enabled,
                )
                base_scheduler_config = dict(pipeline.scheduler.config)
                pipeline.load_ip_adapter(
                    adapter,
                    subfolder=manifest.ip_adapter.subfolder,
                    weight_name=manifest.ip_adapter.weight_name,
                    image_encoder_folder=manifest.ip_adapter.image_encoder_subfolder,
                    local_files_only=True,
                )
                pipeline.set_ip_adapter_scale(style_layer_scale(0.85))
                if self.settings.lcm_preview_enabled:
                    accelerator = resolve_component_dir(
                        self.settings.model_root, manifest.preview_accelerator
                    )
                    pipeline.load_lora_weights(
                        accelerator,
                        weight_name=manifest.preview_accelerator.weight_name,
                        adapter_name="lcm-preview",
                        local_files_only=True,
                    )
                    pipeline.disable_lora()
                    self._lcm_loaded = True
                pipeline.enable_vae_tiling()
                # Cached image embeddings skip image_encoder inside Pipeline.__call__. Keeping
                # it in the chained offload sequence would leave text_encoder_2 resident until
                # the UNet starts. Give image_encoder its own hook and keep the main chain exact.
                pipeline.model_cpu_offload_seq = "text_encoder->text_encoder_2->unet->vae"
                pipeline.enable_model_cpu_offload()

                self._pipeline = pipeline
                self._torch = torch
                self._manifest = manifest
                self._base_scheduler_config = base_scheduler_config
                self._load_seconds = time.perf_counter() - started
                self._load_error = None
                self._gate_verified = True
                self._ready = True
            except SkillError as exc:
                self._load_error = exc.code.value
                self._gate_verified = False
                self._ready = False
                raise
            except Exception as exc:
                self._load_error = type(exc).__name__
                self._gate_verified = False
                self._ready = False
                logger.exception("real provider model load failed")
                raise SkillError(
                    ErrorCode.MODEL_NOT_READY,
                    "The real provider could not load its pinned local models.",
                    retryable=True,
                ) from exc

    def is_ready(self) -> bool:
        return self._ready

    def estimate(self, request: CreateJobRequest) -> dict[str, Any]:
        parameters = map_parameters(request)
        seconds_per_output = {
            Quality.PREVIEW: 12,
            Quality.STANDARD: 18,
            Quality.HIGH: 28,
        }[request.quality]
        return {
            "quality": request.quality.value,
            "estimated_seconds": seconds_per_output * request.num_outputs,
            "path": parameters["path"],
            "max_long_edge": parameters["max_long_edge"],
        }

    def generate(self, request: PreparedRequest, context: GenerationContext) -> ProviderResult:
        if not self._ready or self._pipeline is None or self._torch is None:
            raise SkillError(
                ErrorCode.MODEL_NOT_READY,
                "The real provider is not loaded.",
                retryable=True,
            )
        with self._generation_lock:
            self._check_cancelled(context)
            pipeline = self._pipeline
            torch = self._torch
            try:
                path = self._configure_inference_path(request)
                style_scale = float(request.mapped_parameters["style_scale"])
                denoise = float(request.mapped_parameters["denoise_strength"])
                guidance = float(request.mapped_parameters["guidance_scale"])
                effective_steps = int(request.mapped_parameters["steps"])
                if path == "lcm_lora_sdxl_preview_v1":
                    effective_steps = min(6, effective_steps)
                    guidance = 1.0
                pipeline.set_ip_adapter_scale(style_layer_scale(style_scale))
                do_classifier_free_guidance = guidance > 1.0
                image_embeds = self._weighted_style_embeddings(
                    request, do_classifier_free_guidance
                )
                content = self._decode_image(request.content)
                scheduler_steps = scheduler_steps_for_effective_steps(effective_steps, denoise)

                images: list[ProviderImage] = []
                actual_step_counts: list[int] = []
                output_seeds: list[int] = []
                for output_index in range(request.request.num_outputs):
                    self._check_cancelled(context)
                    actual_steps = 0

                    def on_step_end(
                        _pipeline: Any,
                        _step_index: int,
                        _timestep: Any,
                        callback_kwargs: dict[str, Any],
                        current_output_index: int = output_index,
                    ) -> dict[str, Any]:
                        nonlocal actual_steps
                        actual_steps += 1
                        self._check_cancelled(context)
                        completed = current_output_index + actual_steps / effective_steps
                        progress = 30 + round(
                            49 * completed / request.request.num_outputs
                        )
                        context.report_progress(min(79, progress))
                        return callback_kwargs

                    output_seed = context.seed + output_index
                    output_seeds.append(output_seed)
                    generator = torch.Generator(device="cpu").manual_seed(output_seed)
                    result = pipeline(
                        prompt=request.prompt,
                        negative_prompt=request.negative_prompt,
                        image=content,
                        ip_adapter_image_embeds=image_embeds,
                        strength=denoise,
                        num_inference_steps=scheduler_steps,
                        guidance_scale=guidance,
                        generator=generator,
                        callback_on_step_end=on_step_end,
                        callback_on_step_end_tensor_inputs=[],
                    ).images[0]
                    if actual_steps != effective_steps:
                        raise SkillError(
                            ErrorCode.GENERATION_FAILED,
                            "The scheduler did not execute the requested effective steps.",
                        )
                    actual_step_counts.append(actual_steps)
                    images.append(self._encode_output(result))
                warnings = self._warnings_for_path(path)
                manifest = self._require_manifest()
                return ProviderResult(
                    images=tuple(images),
                    model_versions={
                        "base_model_id": manifest.base.id,
                        "base_model_revision": manifest.base.revision,
                        "adapter_id": manifest.ip_adapter.id,
                        "adapter_revision": manifest.ip_adapter.revision,
                        "controlnet_id": None,
                        "controlnet_revision": None,
                        "accelerator_id": (
                            manifest.preview_accelerator.id
                            if path == "lcm_lora_sdxl_preview_v1"
                            else None
                        ),
                        "accelerator_revision": (
                            manifest.preview_accelerator.revision
                            if path == "lcm_lora_sdxl_preview_v1"
                            else None
                        ),
                    },
                    inference_parameters={
                        **request.mapped_parameters,
                        "provider_algorithm": "sdxl_img2img_ip_adapter_style_layers_v1",
                        "path": path,
                        "seed": context.seed,
                        "output_seeds": output_seeds,
                        "scheduler": type(pipeline.scheduler).__name__,
                        "scheduler_steps": scheduler_steps,
                        "actual_steps": actual_step_counts,
                        "actual_width": content.width,
                        "actual_height": content.height,
                        "style_embedding_mode": "tenant_cached_weighted_mean_v1",
                        "invisible_watermark_enabled": self.settings.invisible_watermark_enabled,
                        "controlnet_enabled": False,
                    },
                    warnings=warnings,
                )
            except CancelledError:
                raise
            except SkillError:
                raise
            except torch.cuda.OutOfMemoryError as exc:
                torch.cuda.empty_cache()
                raise SkillError(
                    ErrorCode.GENERATION_OUT_OF_MEMORY,
                    "The real provider ran out of GPU memory.",
                    retryable=True,
                ) from exc
            except Exception as exc:
                logger.exception(
                    "real provider generation failed",
                    extra={"job_id": context.job_id, "provider": self.name},
                )
                raise SkillError(
                    ErrorCode.GENERATION_FAILED,
                    "The real provider could not generate the requested output.",
                    retryable=False,
                ) from exc
            finally:
                try:
                    pipeline.set_ip_adapter_scale(style_layer_scale(0.85))
                    pipeline.maybe_free_model_hooks()
                except Exception:
                    logger.warning("provider state cleanup failed", exc_info=True)
                with self._cancel_lock:
                    self._cancelled.discard(context.job_id)

    def cancel(self, job_id: str) -> None:
        with self._cancel_lock:
            self._cancelled.add(job_id)

    def health(self) -> dict[str, Any]:
        return {
            "ready": self._ready,
            "gate": "accepted" if self._gate_verified else "unverified",
            "provider": self.name,
            "version": self.version,
            "load_seconds": self._load_seconds,
            "load_error": self._load_error,
            "lcm_preview_enabled": self.settings.lcm_preview_enabled,
            "lcm_loaded": self._lcm_loaded,
            "embedding_cache_entries": len(self._embedding_cache),
            "embedding_cache_hits": self._embedding_cache_hits,
            "max_concurrency": 1,
            "model_cpu_offload_sequence": "text_encoder->text_encoder_2->unet->vae",
        }

    def close(self) -> None:
        with self._generation_lock:
            pipeline = self._pipeline
            self._pipeline = None
            self._manifest = None
            self._base_scheduler_config = None
            self._ready = False
            self._gate_verified = False
            self._lcm_loaded = False
            self._embedding_cache.clear()
            with self._cancel_lock:
                self._cancelled.clear()
            if pipeline is not None:
                del pipeline
            if self._torch is not None:
                self._torch.cuda.empty_cache()
            self._torch = None

    def _configure_inference_path(self, request: PreparedRequest) -> str:
        pipeline = self._require_pipeline()
        base_config = self._base_scheduler_config
        if base_config is None:
            raise SkillError(ErrorCode.MODEL_NOT_READY, "The scheduler is not initialized.")
        if request.request.quality == Quality.PREVIEW and self._lcm_loaded:
            from diffusers import LCMScheduler

            pipeline.scheduler = LCMScheduler.from_config(  # type: ignore[no-untyped-call]
                base_config
            )
            pipeline.enable_lora()
            pipeline.set_adapters("lcm-preview")
            return "lcm_lora_sdxl_preview_v1"

        from diffusers import DPMSolverMultistepScheduler

        if self._lcm_loaded:
            pipeline.disable_lora()
        pipeline.scheduler = DPMSolverMultistepScheduler.from_config(  # type: ignore[no-untyped-call]
            base_config
        )
        return str(request.mapped_parameters["path"])

    def _weighted_style_embeddings(
        self, request: PreparedRequest, do_classifier_free_guidance: bool
    ) -> list[Any]:
        pipeline = self._require_pipeline()
        manifest = self._require_manifest()
        torch = self._torch
        if torch is None:
            raise SkillError(ErrorCode.MODEL_NOT_READY, "The torch runtime is not loaded.")
        device = pipeline._execution_device
        projection_layers = pipeline.unet.encoder_hid_proj.image_projection_layers
        if len(projection_layers) != 1:
            raise SkillError(
                ErrorCode.MODEL_NOT_READY,
                "The pinned provider expects exactly one IP-Adapter projection.",
            )
        from diffusers.models.embeddings import ImageProjection

        output_hidden_state = not isinstance(projection_layers[0], ImageProjection)
        cached: list[tuple[Any, Any]] = []
        encoded_any = False
        for style in request.styles:
            key = embedding_cache_key(
                tenant_id=request.tenant_id,
                image_sha256=style.sha256,
                preprocessing_version=str(style.preprocessing["version"]),
                encoder_version=(
                    f"{manifest.ip_adapter.id}:{manifest.ip_adapter.revision}:"
                    f"{manifest.ip_adapter.image_encoder_subfolder}"
                ),
                adapter_revision=manifest.ip_adapter.revision,
            )
            entry = self._embedding_cache.get(key)
            if entry is None:
                image = self._decode_image(style)
                positive, negative = pipeline.encode_image(
                    image,
                    device,
                    1,
                    output_hidden_state,
                )
                entry = (
                    positive.detach().to(device="cpu"),
                    negative.detach().to(device="cpu"),
                )
                encoded_any = True
                self._embedding_cache[key] = entry
                while len(self._embedding_cache) > self.settings.embedding_cache_entries:
                    self._embedding_cache.popitem(last=False)
            else:
                self._embedding_cache_hits += 1
                self._embedding_cache.move_to_end(key)
            cached.append(entry)

        if encoded_any:
            # Encoding outside Pipeline.__call__ advances Accelerate's model-offload hook chain.
            # Reinstall the hooks so the following text encoder -> UNet -> VAE order starts clean.
            pipeline.maybe_free_model_hooks()

        positive = cached[0][0] * request.style_weights[0]
        negative = cached[0][1] * request.style_weights[0]
        for weight, (item_positive, item_negative) in zip(
            request.style_weights[1:], cached[1:], strict=True
        ):
            positive = positive + item_positive * weight
            negative = negative + item_negative * weight
        positive = positive.unsqueeze(0)
        negative = negative.unsqueeze(0)
        if do_classifier_free_guidance:
            return [torch.cat([negative, positive], dim=0)]
        return [positive]

    def _validate_configuration(self, manifest: ModelManifest) -> None:
        configured = (
            (self.settings.base_model_id, self.settings.base_model_revision),
            (self.settings.ip_adapter_id, self.settings.ip_adapter_revision),
            (self.settings.lcm_lora_id, self.settings.lcm_lora_revision),
        )
        pinned = (
            (manifest.base.id, manifest.base.revision),
            (manifest.ip_adapter.id, manifest.ip_adapter.revision),
            (manifest.preview_accelerator.id, manifest.preview_accelerator.revision),
        )
        if configured != pinned or manifest.provider != self.name:
            raise SkillError(
                ErrorCode.MODEL_NOT_READY,
                "Runtime model settings do not match the pinned model manifest.",
            )
        if self.settings.controlnet_enabled:
            raise SkillError(
                ErrorCode.PROVIDER_UNAVAILABLE,
                "ControlNet remains experimental and is not enabled for this provider version.",
            )

    def _validate_quality_gate(self, manifest: ModelManifest) -> None:
        try:
            payload = json.loads(self.settings.provider_gate_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError) as exc:
            raise SkillError(
                ErrorCode.MODEL_NOT_READY,
                "The provider quality-gate record is missing or invalid.",
            ) from exc
        if (
            payload.get("schema_version") != "provider_gate_v1"
            or payload.get("provider") != self.name
            or payload.get("status") != "accepted"
            or payload.get("model_manifest_fingerprint") != manifest.fingerprint
        ):
            raise SkillError(
                ErrorCode.MODEL_NOT_READY,
                "The provider quality-gate record does not match the current model manifest.",
            )

    def _check_cancelled(self, context: GenerationContext) -> None:
        with self._cancel_lock:
            provider_cancelled = context.job_id in self._cancelled
        if provider_cancelled or context.is_cancelled():
            raise CancelledError()

    @staticmethod
    def _decode_image(image: PreparedImage) -> Image.Image:
        with Image.open(io.BytesIO(image.data)) as source:
            source.load()
            return source.convert("RGB")

    @staticmethod
    def _encode_output(image: Image.Image) -> ProviderImage:
        output = io.BytesIO()
        image.convert("RGB").save(output, format="PNG", optimize=True)
        return ProviderImage(output.getvalue(), "image/png", image.width, image.height)

    def _warnings_for_path(self, path: str) -> tuple[str, ...]:
        if path == "base_preview_fallback_v1":
            return (
                "LCM preview is disabled; the validated base-scheduler preview fallback was used.",
            )
        return ()

    def _require_pipeline(self) -> Any:
        if self._pipeline is None:
            raise SkillError(ErrorCode.MODEL_NOT_READY, "The pipeline is not loaded.")
        return self._pipeline

    def _require_manifest(self) -> ModelManifest:
        if self._manifest is None:
            raise SkillError(ErrorCode.MODEL_NOT_READY, "The model manifest is not loaded.")
        return self._manifest


def load_gate_record(path: Path) -> dict[str, Any]:
    """Read-only helper used by contract tests and deployment diagnostics."""
    payload: Any = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("provider gate record must be an object")
    return payload
