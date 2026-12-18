# Open Studio Harness

[![Release v0.1.1](https://img.shields.io/github/v/release/rbaindourov/open-studio-harness?style=flat-square)](https://github.com/rbaindourov/open-studio-harness/releases/tag/v0.1.1)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue?style=flat-square)](LICENSE)
[![M8ven Trust](https://m8ven.ai/badge/mcp/rbaindourov/open-studio-harness)](https://m8ven.ai/mcp/rbaindourov/open-studio-harness?s=readme)
[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-rbaindourov-open-studio-harness-bfa45424/badge.svg)](https://www.tensorblock.co/mcp/servers/github-rbaindourov-open-studio-harness-bfa45424)


**An open-source (Apache-2.0), Higgsfield-style multi-model AI Cinema, Image & Blender 3D Studio powered by a decentralized GPU contributor mesh and MECHA (`MCH`) reward ledger.**

Anyone can spin up a hub, invite GPU contributors from behind any home router/NAT (`studio worker join`) or trusted LAN (`studio worker serve`), let creators pay dynamic per-model credits across interchangeable image/cinema/3D models, automatically split earnings (**hub operator rake + contributor MECHA rewards**), and settle payouts verifiably.

---

## Key Capabilities

- **Higgsfield-Style Multi-Model Studio UI (Zero-CDN):**
  - **Cinema Director's Panel:** Structured camera bodies (Digital 8K, 35mm, 16mm, IMAX 70mm), lenses (Anamorphic, Warm Halation, 50mm Prime, 85mm Portrait), apertures (`f/1.4`–`f/11`), camera motions (Dolly-In, Crash Zoom, 360° Orbit, FPV Drone, Crane, Robot Arm), and lighting vibes.
  - **Character & Style IDs (`Soul-ID` style):** Save consistent trigger tokens, style notes, and Zero-Trust `.safetensors` LoRAs across shots.
  - **Side-by-Side A/B Compare & Cross-Node Pipelines:** Compare 2–4 models on the exact same prompt, or chain `txt2img → remove-bg → upscale → blender-render` where each step routes independently to the best GPU/CPU node.
- **3-Party Compute Marketplace & MECHA (`MCH`) Coin Ledger:**
  - Creators purchase/deposit **Studio Credits** and pay dynamic per-model/megapixel/step pricing.
  - On submit, the hub atomically **escrows** credits in SQLite WAL.
  - On verified artifact completion (magic-byte + SHA-256 checked), escrow splits atomically:
    - **Operator Fee** (`operator_fee_bps`, default `1500` = `15%`) → `operator:treasury`
    - **Contributor Reward** (`85%`) → credited in **MECHA (`MCH`)** to the contributing GPU node's payout wallet (`0x...`)
  - On failure, cancellation, or timeout → **100% automatic refund** to the creator.
  - Offline/multisig payout batching (`POST /v1/economy/payouts/prepare`) exports canonical SHA-256 payout manifests in base units (`18` decimals) for EVM ERC-20 / Base settlement—never holding hot private keys inside the hub.
- **Dual-Transport GPU Node Mesh (`pull` + `push`):**
  - **Outbound `pull` (NAT-friendly):** `studio worker join <hub-url> --code <JOIN-...> --wallet 0x...` dials out over HTTPS—zero port forwarding required for community GPU contributors.
  - **Direct `push` (LAN/VPN):** `studio worker serve <hub-url> --code <JOIN-...> --port 7861` runs a low-latency peer listener on trusted networks.
- **Declarative Plugin SDK & 8 Open-Weight Reference Plugins:**
  - `echo-canvas` (zero-GPU instant storyboard & testing), `sdxl-txt2img`, `flux-schnell-txt2img` (Apache-2.0), `sd-img2img-inpaint`, `realesrgan-upscale`, `rembg-remove-bg`, `blender-cycles-render` (headless Blender Cycles CUDA/OptiX/CPU), and `llm-prompt-enhance` (local OpenAI/vLLM).
- **Zero-Trust Guardrails & AI Agent MCP Server:**
  - `.safetensors`-only weights (rejects `.ckpt`/`.pt`/`.bin`/`.pkl`), per-node hashed Bearer tokens, single-use join codes, plugin manifest SHA-256 allowlisting, prompt moderation hook, isolated subprocess VRAM reclamation, and a built-in stdio MCP server (`studio-mcp`).

---

## Live Studio & MECHA Economy UI

| Multi-Model Cinema & Blender 3D Studio | MECHA (`MCH`) Marketplace & Payout Ledger |
| :---: | :---: |
| ![Open Studio Harness Studio UI](docs/assets/studio-ui.png) | ![Open Studio Harness MECHA Economy UI](docs/assets/economy-ui.png) |

---

## 5-Minute Quickstart

Install directly from the latest `v0.1.1` release wheel (bundles all 8 reference plugins out of the box) or from source:

```bash
# Option A: Install prebuilt wheel from GitHub Releases (zero-config, works outside git clone)
pip install https://github.com/rbaindourov/open-studio-harness/releases/download/v0.1.1/open_studio_harness-0.1.1-py3-none-any.whl
studio hub --port 7860

# Option B: Clone & install from source (editable dev mode)
git clone https://github.com/rbaindourov/open-studio-harness.git
cd open-studio-harness
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[hub,worker,dev]"

# Validate all 8 built-in plugins
studio plugins validate ./plugins

# Start the Studio Hub (opens Web Studio UI at http://127.0.0.1:7860)
studio hub --port 7860

# (Optional) Join a remote GPU/CPU contributor node from another terminal or machine
studio join-code --hub http://127.0.0.1:7860
studio worker join http://127.0.0.1:7860 \
  --code JOIN-XXXX-YYYY \
  --wallet 0x1111111111111111111111111111111111111111
```

Open `http://127.0.0.1:7860` in your browser, pick a model or Cinema Director preset, and click **Generate on GPU Mesh**!

---

## Documentation

- [Quickstart Guide](docs/quickstart.md)
- [Architecture & Transport Design](docs/architecture.md)
- [Wire Protocol (`/v1/*` + `/api/*`)](docs/protocol.md)
- [Plugin Authoring SDK](docs/plugin-authoring.md)
- [MECHA (`MCH`) Economy & Payout Settlement](docs/mecha-economy.md)
- [Security & Trust Model](docs/security-model.md)
- [Publishing & Release Verification (PyPI / GHCR / Zenodo)](docs/publishing.md)

## License

Licensed under the [Apache License 2.0](LICENSE). Model weights referenced by optional plugins remain under their respective upstream open licenses.
