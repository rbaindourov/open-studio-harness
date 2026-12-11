"""Multi-GPU VRAM, system telemetry, Blender 5+, and capability probing for worker nodes."""

from __future__ import annotations

import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..common.manifest import discover_plugins


def probe_gpus() -> list[dict[str, Any]]:
    """Probe NVIDIA GPUs via nvidia-smi, or honor STUDIO_FAKE_GPU_JSON for CI/tests."""
    fake_raw = os.environ.get("STUDIO_FAKE_GPU_JSON", "").strip()
    if fake_raw:
        try:
            parsed = json.loads(fake_raw)
            if isinstance(parsed, dict):
                return [parsed]
            if isinstance(parsed, list):
                return parsed
        except Exception:
            pass

    if not shutil.which("nvidia-smi"):
        return [
            {
                "index": 0,
                "name": "CPU Only",
                "available": False,
                "vram_total_mb": 0,
                "vram_used_mb": 0,
                "vram_free_mb": 0,
                "utilization_pct": 0,
                "temperature_c": None,
            }
        ]

    try:
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=index,name,memory.total,memory.used,memory.free,utilization.gpu,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            raise RuntimeError("nvidia-smi failed")
        devices: list[dict[str, Any]] = []
        for idx, line in enumerate(proc.stdout.strip().splitlines()):
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 5:
                continue
            devices.append(
                {
                    "index": int(parts[0]) if parts[0].isdigit() else idx,
                    "name": parts[1],
                    "available": True,
                    "vram_total_mb": int(float(parts[2])),
                    "vram_used_mb": int(float(parts[3])),
                    "vram_free_mb": int(float(parts[4])),
                    "utilization_pct": int(float(parts[5])) if len(parts) > 5 and parts[5].replace(".", "").isdigit() else 0,
                    "temperature_c": int(float(parts[6])) if len(parts) > 6 and parts[6].replace(".", "").isdigit() else None,
                }
            )
        if devices:
            return devices
    except Exception:
        pass

    return [
        {
            "index": 0,
            "name": "CPU Only",
            "available": False,
            "vram_total_mb": 0,
            "vram_used_mb": 0,
            "vram_free_mb": 0,
            "utilization_pct": 0,
            "temperature_c": None,
        }
    ]


def probe_system() -> dict[str, Any]:
    cpu_cores = os.cpu_count() or 1
    ram_total_mb = 0
    ram_avail_mb = 0
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    ram_total_mb = int(line.split()[1]) // 1024
                elif line.startswith("MemAvailable:"):
                    ram_avail_mb = int(line.split()[1]) // 1024
    except Exception:
        pass
    disk_free_gb = 0.0
    try:
        usage = shutil.disk_usage(str(Path.home()))
        disk_free_gb = round(usage.free / (1024**3), 1)
    except Exception:
        pass
    return {
        "cpu_cores": cpu_cores,
        "ram_total_mb": ram_total_mb,
        "ram_avail_mb": ram_avail_mb,
        "disk_free_gb": disk_free_gb,
        "os": platform.system().lower(),
    }


def resolve_blender_bin() -> tuple[str | None, str]:
    candidates = [
        os.environ.get("STUDIO_BLENDER_BIN", "").strip(),
        str(Path.home() / ".local" / "bin" / "blender"),
        "/opt/blender/blender",
        "/usr/local/bin/blender",
        shutil.which("blender") or "",
    ]
    fallback: tuple[str | None, str] = (None, "")
    seen: set[str] = set()
    for cand in candidates:
        if not cand or cand in seen:
            continue
        seen.add(cand)
        p = Path(cand)
        if not (p.is_file() and os.access(str(p), os.X_OK)):
            continue
        try:
            proc = subprocess.run([str(p), "--version"], capture_output=True, text=True, timeout=4)
            first = (proc.stdout.splitlines() or [""])[0].strip()
            m = re.search(r"Blender\s+(\d+)\.(\d+)", first)
            if m and int(m.group(1)) >= 4:
                return str(p), first
            if fallback[0] is None:
                fallback = (str(p), first)
        except Exception:
            if fallback[0] is None:
                fallback = (str(p), "")
    return fallback


def probe_capabilities(
    plugins_dir: Path,
    lora_dir: Path | None = None,
    *,
    extra_capabilities: list[str] | None = None,
) -> dict[str, Any]:
    gpus = probe_gpus()
    has_cuda = any(bool(g.get("available")) for g in gpus)
    caps: set[str] = {"cpu"}
    if has_cuda:
        caps.add("cuda")
    if importlib.util.find_spec("PIL") is not None:
        caps.add("pillow")
    if importlib.util.find_spec("torch") is not None and has_cuda:
        caps.add("torch_cuda")
    if importlib.util.find_spec("diffusers") is not None:
        caps.add("diffusers")
    if importlib.util.find_spec("rembg") is not None:
        caps.add("rembg")
    if importlib.util.find_spec("realesrgan") is not None:
        caps.add("realesrgan")

    blender_bin, blender_ver = resolve_blender_bin()
    if blender_bin:
        caps.add("blender")
        if "Blender 5." in blender_ver:
            caps.add("blender_5")

    if os.environ.get("STUDIO_LLM_BASE_URL"):
        caps.add("llm_openai")

    if extra_capabilities:
        caps.update(extra_capabilities)

    plugins = discover_plugins(plugins_dir)
    installed_plugins = [
        {"id": m.id, "version": m.version, "sha256": m.manifest_sha256}
        for m in plugins.values()
    ]

    installed_loras: list[str] = []
    if lora_dir and lora_dir.is_dir():
        installed_loras = sorted(p.name for p in lora_dir.glob("*.safetensors"))

    return {
        "gpus": gpus,
        "system": probe_system(),
        "capabilities": sorted(caps),
        "installed_plugins": installed_plugins,
        "installed_loras": installed_loras,
        "blender_version": blender_ver or None,
    }
