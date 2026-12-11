"""Unit tests for zero-trust safety validators, plugin manifests, Cinema presets, and MECHA math."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from studio_harness.common.cinema import compile_director_prompt
from studio_harness.common.config import EconomyConfig
from studio_harness.common.manifest import discover_plugins, load_plugin_manifest
from studio_harness.common.safety import (
    assert_canonical_host,
    resolve_jailed_path,
    validate_artifact_bytes,
    validate_evm_address,
    validate_safetensors_bytes,
)
from studio_harness.common.schemas import TaskPricing, TaskSpec
from studio_harness.hub.economy import build_payout_manifest, quote_task_cost

REPO_ROOT = Path(__file__).resolve().parents[2]
PLUGINS_DIR = REPO_ROOT / "plugins"


def _make_valid_safetensors() -> bytes:
    header = json.dumps(
        {
            "__metadata__": {"format": "pt", "studio": "test"},
            "lora_down.weight": {"dtype": "F16", "shape": [2, 2], "data_offsets": [0, 8]},
        }
    ).encode("utf-8")
    return struct.pack("<Q", len(header)) + header + b"\x00" * 8


def test_safetensors_validator_positive_and_negative_controls() -> None:
    valid = _make_valid_safetensors()
    audit = validate_safetensors_bytes("style_lora_v1.safetensors", valid)
    assert audit["tensor_count"] == 1
    assert audit["filename"] == "style_lora_v1.safetensors"
    assert len(audit["sha256"]) == 64

    # Negative controls: pickle extensions and corrupt headers must fail
    for bad_name in ("evil.ckpt", "weights.pt", "model.pkl", "dump.bin", "../escape.safetensors"):
        with pytest.raises(ValueError):
            validate_safetensors_bytes(bad_name, valid)

    # Zero tensor entries must fail
    empty_hdr = json.dumps({"__metadata__": {"format": "pt"}}).encode("utf-8")
    with pytest.raises(ValueError, match="zero valid tensor entries"):
        validate_safetensors_bytes("empty.safetensors", struct.pack("<Q", len(empty_hdr)) + empty_hdr)


def test_artifact_magic_bytes_and_path_jail_negative_controls(tmp_path: Path) -> None:
    fake_html_as_png = b"<html><script>alert(1)</script></html>"
    with pytest.raises(ValueError, match="Invalid PNG magic bytes"):
        validate_artifact_bytes("spoofed.png", fake_html_as_png)

    with pytest.raises(ValueError):
        validate_artifact_bytes("../escape.png", b"\x89PNG\r\n\x1a\n1234")

    with pytest.raises(ValueError, match="Disallowed artifact extension"):
        validate_artifact_bytes("malware.exe", b"MZ1234")

    with pytest.raises(ValueError):
        resolve_jailed_path(tmp_path, "../outside.txt")

    valid_png = validate_artifact_bytes("frame.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
    assert valid_png["kind"] == "image"


def test_canonical_host_and_evm_address_validation() -> None:
    assert assert_canonical_host("gpu-node-01.local") == "gpu-node-01.local"
    assert assert_canonical_host("127.0.0.1") == "127.0.0.1"
    with pytest.raises(ValueError, match="Raw IPv4 literal forbidden"):
        assert_canonical_host("10.0.0.42")
    with pytest.raises(ValueError, match="Unsafe host identifier"):
        assert_canonical_host("node1; rm -rf /")

    good_addr = "0x1111111111111111111111111111111111111111"
    assert validate_evm_address(good_addr) == good_addr
    with pytest.raises(ValueError):
        validate_evm_address("0xNOT_HEX")


def test_discover_and_validate_all_reference_plugins_plus_negative_pickle_manifest(tmp_path: Path) -> None:
    plugins = discover_plugins(PLUGINS_DIR)
    expected_ids = {
        "echo-canvas",
        "sdxl-txt2img",
        "flux-schnell-txt2img",
        "sd-img2img-inpaint",
        "realesrgan-upscale",
        "rembg-remove-bg",
        "blender-cycles-render",
        "llm-prompt-enhance",
    }
    assert expected_ids.issubset(set(plugins.keys()))
    for pid, manifest in plugins.items():
        assert len(manifest.manifest_sha256) == 64
        assert manifest.tasks, f"{pid} must declare tasks"

    # Negative control: plugin declaring a .ckpt pickle weight must be rejected
    bad_dir = tmp_path / "bad-pickle-plugin"
    bad_dir.mkdir()
    (bad_dir / "runner.py").write_text("class Runner:\n    pass\n", encoding="utf-8")
    (bad_dir / "studio-plugin.toml").write_text(
        """
[plugin]
id = "bad-pickle"
version = "0.1.0"
name = "Bad Pickle"
license = "MIT"
entrypoint = "runner.py:Runner"

[[task]]
id = "bad_task"
kind = "txt2img"
name = "Bad"
best_for = "none"

[weights."evil/repo"]
files = ["model.ckpt"]
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Zero-Trust violation"):
        load_plugin_manifest(bad_dir)


def test_cinema_director_compiler_and_mecha_split_conservation() -> None:
    compiled = compile_director_prompt(
        "lone courier on neon bridge",
        camera_body="film_35mm",
        lens="anamorphic",
        aperture="f1.4",
        camera_motion="dolly_in",
        lighting_vibe="cyber_neon",
        character_trigger="nova_courier_v1",
    )
    assert compiled["optics_active"] is True
    assert "nova_courier_v1" in compiled["compiled_prompt"]
    assert "35mm motion picture film" in compiled["compiled_prompt"]
    assert "anamorphic lens" in compiled["compiled_prompt"]
    assert compiled["director"]["orbit_deg"] == 15

    eco = EconomyConfig(token_symbol="MCH", operator_fee_bps=1500, credits_per_token=1.0)
    task = TaskSpec(
        id="sdxl_txt2img",
        kind="txt2img",
        name="SDXL",
        best_for="test",
        pricing=TaskPricing(base_credits=8.0, per_megapixel_credits=2.0, per_step_credits=0.1),
    )
    split = quote_task_cost(task, {"width": 1024, "height": 1024, "steps": 20}, eco)
    assert split.total_credits > 10.0
    assert round(split.operator_fee_tokens + split.contributor_reward_tokens, 6) == split.total_tokens
    assert split.operator_fee_tokens == round(split.total_tokens * 0.15, 6)

    manifest, digest = build_payout_manifest(
        batch_id="pay_test_1",
        economy=eco,
        recipients=[
            {
                "node_id": "rig-1",
                "wallet_address": "0x2222222222222222222222222222222222222222",
                "amount_mch": 12.5,
            }
        ],
    )
    assert len(digest) == 64
    assert manifest["total_tokens"] == 12.5
    assert manifest["recipients"][0]["amount_base_units"] == str(int(12.5 * 10**18))
