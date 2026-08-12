# ADR 0002: 8 GB feasibility gate

Status: accepted

Probe on 2026-08-07 found an NVIDIA GeForce RTX 4060 Laptop GPU with 8188 MiB VRAM, driver 592.00
and driver-reported CUDA 13.1. The selected `py11` environment imports PyTorch 2.2.1+cu121,
Diffusers 0.35.2, Transformers 4.57.6, and Accelerate 1.14.0. A combined import preflight also
confirmed CUDA availability, compute capability 8.9, SDPA, and the required Diffusers pipeline
classes. Candidate model revisions and required file hashes are now immutable in the manifest,
but their licenses have not been accepted and the local weights/model lock do not exist.

Consequently, `sdxl_ip_adapter_8gb_v1` is a candidate, not an accepted default. The service defaults
to Fake. Acceptance requires the isolated gate to record local model revisions, peak VRAM/system
RAM, VAE tiling, model CPU offload, attention backend, valid 512/640/768 outputs, accelerated and
base scheduler paths, preview P50/P95, and ten consecutive outputs without OOM. If the gate fails
after the specified mitigations, this ADR must be superseded by a measured SD 1.5 + IP-Adapter or
other lightweight comparison.

## Synthetic engineering diagnostic (2026-08-07)

After explicit license acceptance, the three allowlisted model components were downloaded,
SHA-256 verified, and locked to manifest fingerprint
`4b42cfcbd6febc8c79a6970dcb3ff580b080d1a53aaaf4b908ab0a77c38a23d8`.
The real combined pipeline loaded with SDXL img2img, ViT-H IP-Adapter, LCM-LoRA, model CPU offload,
VAE tiling, and SDPA.

A deterministic synthetic pair completed all 20 diagnostic cases with zero failures: first warm
preview, three 512 px and three 640 px preview samples, ten consecutive 512 px stability samples,
and 512/640/768 px base-scheduler samples. Preview P50 was 6.22 seconds and P95 was 6.78 seconds;
peak reserved VRAM was 6494 MiB, peak process RSS was 11.9 GiB, and every callback-counted
effective step matched its target.

## Fixed-pair quality acceptance (2026-08-10)

The user-supplied fixed pair completed all 20 engineering cases with zero failures. Preview P50/P95
were 5.8114/6.3312 seconds, peak reserved VRAM was 6572 MiB, and ten consecutive stability runs
completed without OOM. A three-round, 24-candidate refinement selected the 576x768 base-scheduler
result with IP-Adapter scale 0.85, denoise 0.42, CFG 6.0, 16 effective steps, and seed 1701.

The user explicitly accepted that result as the V1 quality baseline. The accepted output SHA-256 is
`2fee493d9d4b687db2d9fc8e7f189dec9575f413a146f8e9ebb9b67ac4db3ac2`; the complete machine-readable
attestation is `config/provider-gate.json`. This accepts `sdxl_ip_adapter_8gb_v1` for explicit
deployment selection. Fake remains the default so ordinary development and API processes never
load GPU weights implicitly. ControlNet and LCM preview remain disabled by default.
