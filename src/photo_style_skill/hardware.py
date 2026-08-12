from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def collect_hardware_report() -> dict[str, Any]:
    report: dict[str, Any] = {
        "schema_version": "hardware_report_v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "operating_system": {
            "system": platform.system(),
            "release": platform.release(),
            "version": platform.version(),
            "machine": platform.machine(),
        },
        "python": {"version": sys.version.split()[0], "executable": Path(sys.executable).name},
        "cpu": {"model": platform.processor() or "unknown", "logical_count": os.cpu_count()},
        "memory": _memory_report(),
        "disk": _disk_report(),
        "gpu": _gpu_report(),
        "packages": {
            name: _package_version(name)
            for name in (
                "torch",
                "diffusers",
                "transformers",
                "accelerate",
                "peft",
                "xformers",
                "safetensors",
            )
        },
    }
    gpu = report["gpu"]
    packages = report["packages"]
    report["local_8gb_preflight"] = {
        "capacity_detected": bool(gpu.get("devices"))
        and any(int(device.get("memory_total_mib", 0)) >= 7800 for device in gpu["devices"]),
        "runtime_packages_present": all(
            packages[name] for name in ("torch", "diffusers", "accelerate", "peft")
        ),
        "feasibility_gate": "not_run",
    }
    return report


def write_hardware_report(path: Path) -> dict[str, Any]:
    report = collect_hardware_report()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def _memory_report() -> dict[str, Any]:
    try:
        import psutil

        memory = psutil.virtual_memory()
        return {"total_bytes": int(memory.total), "available_bytes": int(memory.available)}
    except ImportError:
        return {"total_bytes": None, "available_bytes": None}


def _disk_report() -> dict[str, Any]:
    usage = shutil.disk_usage(Path.cwd().anchor or Path.cwd())
    return {
        "filesystem_root": Path.cwd().anchor,
        "total_bytes": usage.total,
        "free_bytes": usage.free,
        "media_type": "unknown; confirm NVMe manually",
    }


def _gpu_report() -> dict[str, Any]:
    executable = shutil.which("nvidia-smi")
    if executable is None:
        return {"nvidia_smi_available": False, "devices": []}
    command = [
        executable,
        "--query-gpu=index,name,memory.total,driver_version",
        "--format=csv,noheader,nounits",
    ]
    try:
        query = subprocess.run(command, capture_output=True, text=True, timeout=10, check=True)
        banner = subprocess.run(
            [executable], capture_output=True, text=True, timeout=10, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return {"nvidia_smi_available": False, "devices": []}
    devices = []
    for line in query.stdout.splitlines():
        fields = [field.strip() for field in line.split(",")]
        if len(fields) == 4:
            devices.append(
                {
                    "index": int(fields[0]),
                    "name": fields[1],
                    "memory_total_mib": int(fields[2]),
                    "driver_version": fields[3],
                }
            )
    cuda_match = re.search(r"CUDA Version:\s*([0-9.]+)", banner.stdout)
    return {
        "nvidia_smi_available": True,
        "driver_reported_cuda": cuda_match.group(1) if cuda_match else None,
        "devices": devices,
    }


def _package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Write a privacy-safe local hardware report.")
    parser.add_argument("--output", type=Path, default=Path("hardware_report.json"))
    args = parser.parse_args()
    report = write_hardware_report(args.output)
    print(json.dumps(report["local_8gb_preflight"], ensure_ascii=False))


if __name__ == "__main__":
    main()
