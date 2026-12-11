"""Pydantic v2 domain models shared by Hub, Worker, Plugin SDK, CLI, and MCP."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

TaskKind = Literal[
    "txt2img",
    "img2img",
    "inpaint",
    "upscale",
    "remove-bg",
    "blender-render",
    "img-to-3d",
    "texture-pbr",
    "prompt-enhance",
]


class InputFieldSpec(BaseModel):
    name: str
    type: Literal["string", "int", "float", "bool", "select", "image", "mesh"] = "string"
    label: str = ""
    ui: str = "input"
    required: bool = False
    default: Any = None
    enum: list[Any] = Field(default_factory=list)
    placeholder: str = ""
    min_value: float | None = None
    max_value: float | None = None


class TaskRequirements(BaseModel):
    gpu: bool = False
    vram_mb: int = 0
    capabilities: list[str] = Field(default_factory=list)


class TaskPricing(BaseModel):
    base_credits: float = Field(default=1.0, ge=0.0)
    per_megapixel_credits: float = Field(default=0.0, ge=0.0)
    per_step_credits: float = Field(default=0.0, ge=0.0)


class TaskSpec(BaseModel):
    id: str
    kind: TaskKind
    name: str
    studio: Literal["image", "cinema", "3d", "utility"] = "image"
    best_for: str
    typical_seconds: str = "2-8s"
    requires: TaskRequirements = Field(default_factory=TaskRequirements)
    pricing: TaskPricing = Field(default_factory=TaskPricing)
    inputs: list[InputFieldSpec] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=lambda: ["image"])


class WeightSpec(BaseModel):
    repo_id: str
    rev: str = "main"
    sha256: str = ""
    files: list[str] = Field(default_factory=list)
    license: str = ""


class PluginManifest(BaseModel):
    id: str
    version: str
    name: str
    license: str
    description: str = ""
    entrypoint: str = "runner.py:Runner"
    runtime: Literal["venv", "host", "docker"] = "host"
    python: str = ">=3.11"
    requirements: list[str] = Field(default_factory=list)
    tasks: list[TaskSpec] = Field(default_factory=list)
    weights: list[WeightSpec] = Field(default_factory=list)
    # Populated by manifest loader
    plugin_dir: str = ""
    manifest_sha256: str = ""


class GpuDevice(BaseModel):
    index: int = 0
    name: str = "CPU Only"
    available: bool = False
    vram_total_mb: int = 0
    vram_used_mb: int = 0
    vram_free_mb: int = 0
    utilization_pct: int = 0
    temperature_c: int | None = None


class SystemTelemetry(BaseModel):
    cpu_cores: int = 1
    ram_total_mb: int = 0
    ram_avail_mb: int = 0
    disk_free_gb: float = 0.0
    os: str = "linux"


class InstalledPluginInfo(BaseModel):
    id: str
    version: str
    sha256: str


class NodeHeartbeatPayload(BaseModel):
    node_id: str
    display_name: str = ""
    transport: Literal["push", "pull", "local"] = "pull"
    base_url: str = ""
    wallet_address: str = ""
    allow_community_jobs: bool = True
    active_jobs: int = 0
    gpus: list[GpuDevice] = Field(default_factory=list)
    system: SystemTelemetry = Field(default_factory=SystemTelemetry)
    capabilities: list[str] = Field(default_factory=list)
    installed_plugins: list[InstalledPluginInfo] = Field(default_factory=list)
    installed_loras: list[str] = Field(default_factory=list)
    labels: dict[str, str] = Field(default_factory=dict)


class NodeJoinRequest(BaseModel):
    join_code: str
    node_id: str
    display_name: str = ""
    transport: Literal["push", "pull"] = "pull"
    base_url: str = ""
    wallet_address: str = ""
    allow_community_jobs: bool = True
    gpus: list[GpuDevice] = Field(default_factory=list)
    system: SystemTelemetry = Field(default_factory=SystemTelemetry)
    capabilities: list[str] = Field(default_factory=list)
    installed_plugins: list[InstalledPluginInfo] = Field(default_factory=list)
    labels: dict[str, str] = Field(default_factory=dict)


class UserRegisterRequest(BaseModel):
    username: str
    wallet_address: str = ""


class DepositCreditsRequest(BaseModel):
    amount_credits: float = Field(gt=0.0, le=1_000_000.0)
    payment_method: Literal["fiat_card", "mecha_erc20", "x402_usdc", "operator_grant"] = "fiat_card"
    external_tx_ref: str = ""


class CharacterIdCreateRequest(BaseModel):
    name: str
    trigger_token: str
    style_notes: str = ""
    lora_filename: str = ""


class EconomySplit(BaseModel):
    total_credits: float
    token_symbol: str
    total_tokens: float
    operator_fee_bps: int
    operator_fee_tokens: float
    contributor_reward_tokens: float


class PipelineStepRequest(BaseModel):
    task_id: str
    node_id: str = "auto"
    params: dict[str, Any] = Field(default_factory=dict)


class PipelineCreateRequest(BaseModel):
    name: str = "Studio Pipeline"
    privacy: Literal["community", "operator", "private"] = "community"
    steps: list[PipelineStepRequest] = Field(min_length=1, max_length=6)
