"""Configuration loader for Open Studio Harness (TOML + environment overrides)."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

BUILTIN_PLUGINS_DIR = Path(__file__).resolve().parent.parent / "builtin_plugins"


def resolve_plugins_dir(configured: str | Path | None) -> Path:
    """Resolve the active plugins directory, falling back to packaged builtin_plugins.

    If an explicit/local directory exists and contains at least one plugin manifest,
    it takes precedence. Otherwise, wheel/PyPI installs outside a git checkout
    automatically use the bundled reference plugins so `studio hub` works out of the box.
    """
    raw = str(configured or "").strip()
    if raw:
        candidate = Path(raw).expanduser().resolve()
        if candidate.is_dir() and any(candidate.glob("*/studio-plugin.toml")):
            return candidate
        if raw != "./plugins" and candidate.is_dir():
            return candidate
    if BUILTIN_PLUGINS_DIR.is_dir() and any(BUILTIN_PLUGINS_DIR.glob("*/studio-plugin.toml")):
        return BUILTIN_PLUGINS_DIR
    return Path(raw or "./plugins").expanduser().resolve()


class HubConfig(BaseModel):
    host: str = "0.0.0.0"
    port: int = 7860
    hub_id: str = "studio-hub"
    public_url: str = "http://127.0.0.1:7860"
    data_dir: str = "~/.studio_harness"
    plugins_dir: str = "./plugins"
    enforce_plugin_allowlist: bool = False
    allowlisted_plugins: dict[str, str] = Field(default_factory=dict)
    moderation_enabled: bool = True
    allow_user_registration: bool = True
    starter_credits: float = 250.0
    peer_stale_seconds: float = 45.0
    lease_seconds: float = 120.0
    max_artifact_mb: int = 100
    enable_local_worker: bool = True
    operator_admin_token: str = ""

    def resolved_data_dir(self) -> Path:
        return Path(self.data_dir).expanduser().resolve()

    def resolved_plugins_dir(self) -> Path:
        return resolve_plugins_dir(self.plugins_dir)


class EconomyConfig(BaseModel):
    """3-party marketplace economy: users pay credits -> operator rake + contributor MECHA rewards."""

    token_name: str = "MECHA"
    token_symbol: str = "MCH"
    token_decimals: int = 18
    credits_per_token: float = 1.0
    operator_fee_bps: int = Field(default=1500, ge=0, le=5000)
    chain_name: str = "Base"
    chain_id: int = 8453
    token_contract: str = ""
    operator_treasury_wallet: str = ""
    min_payout_tokens: float = 10.0


class WorkerConfig(BaseModel):
    transport: str = "pull"  # "pull" or "push"
    hub_url: str = "http://127.0.0.1:7860"
    node_id: str = ""
    display_name: str = ""
    push_host: str = "0.0.0.0"
    push_port: int = 7861
    push_advertise_url: str = ""
    heartbeat_seconds: float = 10.0
    claim_wait_seconds: float = 20.0
    wallet_address: str = ""
    allow_community_jobs: bool = True
    data_dir: str = "~/.studio_harness/worker"
    plugins_dir: str = "./plugins"
    sandbox_mode: str = "subprocess"  # "subprocess" | "bwrap" | "docker"

    def resolved_plugins_dir(self) -> Path:
        return resolve_plugins_dir(self.plugins_dir)


class StudioConfig(BaseModel):
    hub: HubConfig = Field(default_factory=HubConfig)
    economy: EconomyConfig = Field(default_factory=EconomyConfig)
    worker: WorkerConfig = Field(default_factory=WorkerConfig)


def load_config(config_path: str | Path | None = None) -> StudioConfig:
    raw: dict[str, Any] = {}
    chosen = config_path or os.environ.get("STUDIO_CONFIG")
    if chosen:
        p = Path(chosen).expanduser()
        if p.is_file():
            raw = tomllib.loads(p.read_text(encoding="utf-8"))
    elif Path("studio.toml").is_file():
        raw = tomllib.loads(Path("studio.toml").read_text(encoding="utf-8"))

    cfg = StudioConfig.model_validate(raw)

    # Environment overrides for container / CI deployments
    if env := os.environ.get("STUDIO_HUB_HOST"):
        cfg.hub.host = env
    if env := os.environ.get("STUDIO_HUB_PORT"):
        cfg.hub.port = int(env)
    if env := os.environ.get("STUDIO_HUB_PUBLIC_URL"):
        cfg.hub.public_url = env.rstrip("/")
    if env := os.environ.get("STUDIO_DATA_DIR"):
        cfg.hub.data_dir = env
    if env := os.environ.get("STUDIO_PLUGINS_DIR"):
        cfg.hub.plugins_dir = env
        cfg.worker.plugins_dir = env
    if env := os.environ.get("STUDIO_OPERATOR_TOKEN"):
        cfg.hub.operator_admin_token = env
    if env := os.environ.get("STUDIO_OPERATOR_FEE_BPS"):
        cfg.economy.operator_fee_bps = max(0, min(5000, int(env)))
    if env := os.environ.get("STUDIO_TOKEN_SYMBOL"):
        cfg.economy.token_symbol = env
    if env := os.environ.get("STUDIO_TOKEN_CONTRACT"):
        cfg.economy.token_contract = env
    if env := os.environ.get("STUDIO_TREASURY_WALLET"):
        cfg.economy.operator_treasury_wallet = env
    if env := os.environ.get("STUDIO_HUB_URL"):
        cfg.worker.hub_url = env.rstrip("/")
    if env := os.environ.get("STUDIO_WORKER_WALLET"):
        cfg.worker.wallet_address = env

    return cfg
