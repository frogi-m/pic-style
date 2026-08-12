# Model setup

The accepted real provider is offline-only at runtime. `config/model-manifest.yaml` is the
authoritative record for repository IDs, immutable commit SHAs, required files, upstream LFS
SHA-256 values, license review URLs, and the tested runtime policy.

## 1. Inspect the plan

In the `py11` environment, run:

```powershell
python scripts/prepare_models.py --manifest config/model-manifest.yaml --plan
```

The default set is about 9.84 GiB: FP16 SDXL components, the ViT-H image encoder, one SDXL
IP-Adapter safetensors file, and LCM-LoRA. The command deliberately excludes the disabled
ControlNet and does not fetch weights. Keep more free space for Hub staging, reports, outputs,
and later experiments; the project specification recommends 30–50 GB total model workspace.

Review every printed model card/license link. License acceptance is a user/deployment-owner
decision and is not implied by installing this repository.

## 2. Download after explicit review

Only after accepting the displayed terms, run:

```powershell
python scripts/prepare_models.py --manifest config/model-manifest.yaml `
  --download --accept-model-licenses --verify-checksums
```

The preparation command uses allowlisted files only, validates the expected size and upstream
SHA-256 for every large safetensors file, writes per-component provenance markers, and creates
`models/model-lock.json`. It fails before download if available disk is below the selected model
set plus a safety reserve.

To verify an already prepared offline directory without network access:

```powershell
python scripts/prepare_models.py --manifest config/model-manifest.yaml --verify-checksums
```

`--include-controlnet` is explicit and diagnostic only. It does not enable ControlNet in the
runtime manifest or the default 8 GB path.

## 3. Run preflight and the measured gate

```powershell
python scripts/benchmark_local.py --manifest config/model-manifest.yaml --suite preflight
python scripts/benchmark_local.py --manifest config/model-manifest.yaml --suite gate `
  --content D:\private-eval\content.png --style D:\private-eval\style.png
```

The gate uses a fixed private pair and records only its SHA-256 identifiers in the report. It
covers first warm generation, three 512 px and three 640 px preview measurements, ten consecutive
512 px stability generations, and 512/640/768 px base-scheduler cases. It records allocated and
reserved VRAM, sampled process RSS, failures/OOM, output validity, and dependency-free content
and style similarity proxies.

Inspect the generated images. A report cannot pass until the same fixed pair is rerun with
`--accept-manual-quality` after explicit human review. Do not use that flag as an automated CI
shortcut.

When no private pair is available yet, the deterministic fixture can exercise the same inference
and stability path without creating false quality evidence:

```powershell
python scripts/create_synthetic_benchmark_pair.py
python scripts/benchmark_local.py --manifest config/model-manifest.yaml --suite gate `
  --content benchmark-results/synthetic-pair/content.png `
  --style benchmark-results/synthetic-pair/style.png `
  --evaluation-label synthetic_diagnostic_fixture `
  --output-dir benchmark-results/synthetic-gate
```

This can only produce `diagnostic_passed`; the command rejects manual acceptance for synthetic
fixtures. Use `--suite load` when only combined model loading needs to be checked.

## 4. Runtime constraints

- Keep `PHOTO_STYLE_ALLOW_MODEL_DOWNLOADS=false`.
- Mount the prepared `models/` directory read-only in production.
- Keep the API process model-free; only the single-concurrency GPU Worker may load the pipeline.
- Enable `sdxl_ip_adapter_8gb_v1` only when ADR 0002 and `config/provider-gate.json` remain accepted
  for the current hardware and model-manifest fingerprint.
- If the gate fails, follow ADR 0002 and compare a measured lighter base instead of weakening the
  acceptance criteria.
