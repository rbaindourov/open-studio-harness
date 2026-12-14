"""Regression tests ensuring wheel/PyPI installs resolve packaged builtin_plugins."""

from __future__ import annotations

from pathlib import Path

from studio_harness.common.config import BUILTIN_PLUGINS_DIR, StudioConfig, resolve_plugins_dir
from studio_harness.common.manifest import discover_plugins


def test_builtin_plugins_fallback_outside_repo(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    cfg = StudioConfig()
    resolved = cfg.hub.resolved_plugins_dir()
    assert resolved == BUILTIN_PLUGINS_DIR
    discovered = discover_plugins(resolved)
    assert len(discovered) == 8
    assert "echo-canvas" in discovered
    assert "flux-schnell-txt2img" in discovered
    assert "blender-cycles-render" in discovered


def test_explicit_local_plugins_dir_takes_precedence(tmp_path: Path) -> None:
    repo_plugins = Path(__file__).resolve().parent.parent / "plugins"
    resolved = resolve_plugins_dir(repo_plugins)
    assert resolved == repo_plugins.resolve()
    assert set(discover_plugins(resolved).keys()) == set(discover_plugins(BUILTIN_PLUGINS_DIR).keys())
