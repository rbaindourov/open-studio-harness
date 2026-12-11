"""Declarative `studio-plugin.toml` manifest loader, validator, and SHA-256 digester."""

from __future__ import annotations

import hashlib
import tomllib
from pathlib import Path
from typing import Any

from .safety import FORBIDDEN_WEIGHT_EXTS, safe_id
from .schemas import InputFieldSpec, PluginManifest, TaskPricing, TaskRequirements, TaskSpec, WeightSpec


def compute_plugin_digest(plugin_dir: Path) -> str:
    """Compute a deterministic SHA-256 digest over manifest + Python source files in a plugin directory."""
    h = hashlib.sha256()
    root = plugin_dir.resolve()
    files = sorted(
        p
        for p in root.rglob("*")
        if p.is_file()
        and "__pycache__" not in p.parts
        and p.suffix in {".toml", ".py", ".json"}
    )
    for f in files:
        rel = f.relative_to(root).as_posix().encode("utf-8")
        h.update(rel + b"\x00")
        h.update(f.read_bytes())
        h.update(b"\x00")
    return h.hexdigest()


def _parse_inputs(raw_inputs: Any) -> list[InputFieldSpec]:
    specs: list[InputFieldSpec] = []
    if isinstance(raw_inputs, dict):
        for name, cfg in raw_inputs.items():
            if not isinstance(cfg, dict):
                continue
            item = dict(cfg)
            item["name"] = name
            item.setdefault("label", name.replace("_", " ").title())
            specs.append(InputFieldSpec.model_validate(item))
    elif isinstance(raw_inputs, list):
        for entry in raw_inputs:
            if isinstance(entry, dict):
                specs.append(InputFieldSpec.model_validate(entry))
    return specs


def load_plugin_manifest(plugin_dir: Path) -> PluginManifest:
    root = plugin_dir.resolve()
    manifest_path = root / "studio-plugin.toml"
    if not manifest_path.is_file():
        raise ValueError(f"Missing studio-plugin.toml in {root}")

    raw = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    meta = raw.get("plugin")
    if not isinstance(meta, dict):
        raise ValueError(f"Missing [plugin] table in {manifest_path}")

    plugin_id = safe_id(str(meta.get("id") or ""), label="plugin.id")
    entrypoint = str(meta.get("entrypoint") or "runner.py:Runner")
    entry_file = entrypoint.split(":", 1)[0]
    if not (root / entry_file).is_file():
        raise ValueError(f"Plugin {plugin_id!r} entrypoint file missing: {entry_file}")

    raw_tasks = raw.get("task") or []
    if not isinstance(raw_tasks, list) or not raw_tasks:
        raise ValueError(f"Plugin {plugin_id!r} must declare at least one [[task]] entry.")

    tasks: list[TaskSpec] = []
    for t in raw_tasks:
        if not isinstance(t, dict):
            continue
        tid = safe_id(str(t.get("id") or plugin_id), label="task.id")
        reqs = TaskRequirements.model_validate(t.get("requires") or {})
        pricing = TaskPricing.model_validate(t.get("pricing") or {})
        inputs = _parse_inputs(t.get("inputs") or {})
        outputs_raw = t.get("outputs") or ["image"]
        outputs = list(outputs_raw.keys()) if isinstance(outputs_raw, dict) else list(outputs_raw)
        tasks.append(
            TaskSpec(
                id=tid,
                kind=t["kind"],
                name=str(t.get("name") or tid),
                studio=t.get("studio", "image"),
                best_for=str(t.get("best_for") or ""),
                typical_seconds=str(t.get("typical_seconds") or "2-8s"),
                requires=reqs,
                pricing=pricing,
                inputs=inputs,
                outputs=outputs,
            )
        )

    weights: list[WeightSpec] = []
    raw_weights = raw.get("weights") or {}
    if isinstance(raw_weights, dict):
        for repo_id, wcfg in raw_weights.items():
            if not isinstance(wcfg, dict):
                continue
            files = [str(x) for x in (wcfg.get("files") or [])]
            for fn in files:
                lower = fn.lower()
                for bad in FORBIDDEN_WEIGHT_EXTS:
                    if lower.endswith(bad):
                        raise ValueError(
                            f"Zero-Trust violation in plugin {plugin_id!r}: forbidden pickle weight {fn!r}"
                        )
            weights.append(
                WeightSpec(
                    repo_id=repo_id,
                    rev=str(wcfg.get("rev") or "main"),
                    sha256=str(wcfg.get("sha256") or ""),
                    files=files,
                    license=str(wcfg.get("license") or meta.get("license") or ""),
                )
            )

    return PluginManifest(
        id=plugin_id,
        version=str(meta.get("version") or "0.1.0"),
        name=str(meta.get("name") or plugin_id),
        license=str(meta.get("license") or "Apache-2.0"),
        description=str(meta.get("description") or ""),
        entrypoint=entrypoint,
        runtime=meta.get("runtime", "host"),
        python=str(meta.get("python") or ">=3.11"),
        requirements=[str(r) for r in (meta.get("requirements") or [])],
        tasks=tasks,
        weights=weights,
        plugin_dir=str(root),
        manifest_sha256=compute_plugin_digest(root),
    )


def discover_plugins(plugins_dir: Path) -> dict[str, PluginManifest]:
    root = plugins_dir.expanduser().resolve()
    found: dict[str, PluginManifest] = {}
    if not root.is_dir():
        return found
    for child in sorted(root.iterdir()):
        if child.is_dir() and (child / "studio-plugin.toml").is_file():
            manifest = load_plugin_manifest(child)
            found[manifest.id] = manifest
    return found
