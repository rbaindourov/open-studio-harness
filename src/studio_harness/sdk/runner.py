"""Plugin Runner SDK and isolated-subprocess executor (reclaims 100% GPU VRAM per job)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..common.manifest import load_plugin_manifest
from ..common.safety import safe_filename, validate_artifact_bytes

EVENT_PREFIX = "__STUDIO_EVT__:"


@dataclass
class RunnerContext:
    job_id: str
    task_id: str
    prompt: str
    compiled_prompt: str
    params: dict[str, Any]
    director: dict[str, Any]
    output_dir: Path
    input_files: dict[str, Path] = field(default_factory=dict)
    lora_dir: Path | None = None
    _emit: Callable[[dict[str, Any]], None] | None = None
    _artifacts: list[dict[str, Any]] = field(default_factory=list)

    def log(self, message: str) -> None:
        if self._emit:
            self._emit({"type": "log", "line": str(message)})

    def progress(self, value: float, stage: str = "running") -> None:
        clamped = max(0.0, min(1.0, float(value)))
        if self._emit:
            self._emit({"type": "progress", "progress": clamped, "stage": stage})

    def artifact(self, path: str | Path, *, kind: str = "image", label: str = "") -> dict[str, Any]:
        p = Path(path).resolve()
        if not p.is_file():
            raise FileNotFoundError(f"Declared artifact does not exist: {p}")
        clean = safe_filename(p.name)
        audit = validate_artifact_bytes(clean, p.read_bytes())
        rec = {
            "filename": clean,
            "kind": kind or audit["kind"],
            "label": label or clean,
            "size_bytes": audit["size_bytes"],
            "sha256": audit["sha256"],
        }
        self._artifacts.append(rec)
        if self._emit:
            self._emit({"type": "artifact", "artifact": rec})
        return rec


class PluginRunner:
    """Base class for Open Studio Harness plugins."""

    def setup(self, ctx: RunnerContext) -> None:
        return None

    def run(self, ctx: RunnerContext, inputs: dict[str, Any]) -> list[dict[str, Any]]:
        raise NotImplementedError("PluginRunner subclasses must implement run(ctx, inputs).")


def load_runner_class(plugin_dir: Path, entrypoint: str) -> type[PluginRunner]:
    file_part, _, cls_name = entrypoint.partition(":")
    cls_name = cls_name or "Runner"
    target = (plugin_dir / file_part).resolve()
    spec = importlib.util.spec_from_file_location(f"studio_plugin_{plugin_dir.name}", str(target))
    if not spec or not spec.loader:
        raise ImportError(f"Could not load plugin module from {target}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    cls = getattr(mod, cls_name, None)
    if cls is None:
        raise AttributeError(f"Entrypoint class {cls_name!r} not found in {target}")
    return cls


def run_plugin_subprocess(
    *,
    plugin_dir: Path,
    payload: dict[str, Any],
    output_dir: Path,
    timeout_seconds: float = 600.0,
    on_log: Callable[[str], None] | None = None,
    on_progress: Callable[[float, str], None] | None = None,
    cancel_event: threading.Event | None = None,
    python_bin: str | None = None,
) -> list[dict[str, Any]]:
    """
    Execute a plugin inside an isolated child Python subprocess.
    Ensures 100% CUDA memory reclamation on exit and captures structured progress/artifacts.
    """
    manifest = load_plugin_manifest(plugin_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    req_path = output_dir / "_runner_request.json"
    res_path = output_dir / "_runner_result.json"

    req_data = dict(payload)
    req_data["plugin_dir"] = str(plugin_dir.resolve())
    req_data["entrypoint"] = manifest.entrypoint
    req_data["output_dir"] = str(output_dir.resolve())
    req_data["result_path"] = str(res_path.resolve())
    req_path.write_text(json.dumps(req_data, indent=2), encoding="utf-8")

    env = os.environ.copy()
    src_root = str(Path(__file__).resolve().parents[2])
    prev_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_root}{os.pathsep}{prev_pp}" if prev_pp else src_root

    cmd = [
        python_bin or sys.executable,
        "-m",
        "studio_harness.sdk.exec_worker",
        str(req_path.resolve()),
    ]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        env=env,
    )

    artifacts: list[dict[str, Any]] = []
    started = time.monotonic()
    last_lines: list[str] = []

    try:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.rstrip("\r\n")
            if cancel_event and cancel_event.is_set():
                proc.terminate()
                raise RuntimeError("Job cancelled during execution.")
            if (time.monotonic() - started) > timeout_seconds:
                proc.kill()
                raise TimeoutError(f"Plugin execution timed out after {timeout_seconds:.0f}s.")

            if line.startswith(EVENT_PREFIX):
                try:
                    evt = json.loads(line[len(EVENT_PREFIX) :])
                except Exception:
                    continue
                etype = evt.get("type")
                if etype == "log" and on_log:
                    on_log(str(evt.get("line") or ""))
                elif etype == "progress" and on_progress:
                    on_progress(float(evt.get("progress") or 0.0), str(evt.get("stage") or "running"))
                elif etype == "artifact" and isinstance(evt.get("artifact"), dict):
                    artifacts.append(evt["artifact"])
            elif line:
                last_lines.append(line)
                if len(last_lines) > 40:
                    last_lines = last_lines[-40:]
                if on_log:
                    on_log(line)

        ret = proc.wait(timeout=10)
        if ret != 0:
            tail = " | ".join(last_lines[-6:])
            raise RuntimeError(f"Plugin subprocess exited with code {ret}: {tail or 'unknown error'}")
    finally:
        if proc.poll() is None:
            proc.kill()

    if res_path.is_file():
        res_data = json.loads(res_path.read_text(encoding="utf-8"))
        if isinstance(res_data.get("artifacts"), list):
            artifacts = res_data["artifacts"]

    return artifacts
