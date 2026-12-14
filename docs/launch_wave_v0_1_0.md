# Open Studio Harness v0.1.0 — Public Launch Wave Kit

Ready-to-publish launch copy and compliance checklist for **Open Studio Harness `v0.1.0`** (Apache-2.0).

## Verified Canonical URLs (All `HTTP 200`)

- **GitHub Repository:** `https://github.com/rbaindourov/open-studio-harness`
- **GitHub Release `v0.1.0` (`.whl`, `.tar.gz`, `SHA256SUMS.txt`):** `https://github.com/rbaindourov/open-studio-harness/releases/tag/v0.1.0`
- **Technical Deep-Dive Article:** `https://webdesigner.la/open-studio-harness-distributed-gpu-ai-studio-v0-1-0`
- **Attached Media Assets:** `docs/assets/studio-ui.png` (Studio UI), `docs/assets/economy-ui.png` (MECHA Ledger UI)

---

## 1. Show HN (`news.ycombinator.com/submit`)

- **Title (85 chars — trim optional):** `Show HN: Open Studio Harness – Apache-2.0 AI cinema & Blender 3D GPU mesh` *(73 chars)*
- **URL:** `https://github.com/rbaindourov/open-studio-harness`

### Author First Comment (Post immediately after submission)

> Hi HN — I open-sourced our internal multi-model AI image, cinema, and headless Blender 3D studio as **Open Studio Harness v0.1.0** (Apache-2.0).
>
> **Why we built it:**
> Running real visual pipelines across our studio meant juggling four separate runtimes (`FLUX.1-schnell`/`SDXL`, `rembg`, `Real-ESRGAN`, and headless Blender Cycles CUDA) on machines with 4–12 GB GPUs that cannot hold every weight resident at once. Most open-source tools either assume a single local GPU or expect contributors to open firewall ports for worker nodes.
>
> **Key architectural choices in v0.1.0:**
> - **Dual-transport GPU mesh (`pull` + `push`):** Remote contributors behind residential NAT run `studio worker join <hub> --code JOIN-... --wallet 0x...` over outbound HTTPS (zero port forwarding). Trusted LAN/WireGuard nodes can run `studio worker serve` for low-latency direct push.
> - **Zero-Trust weight & plugin boundaries:** The loader rejects pickle-backed weight extensions (`.ckpt`, `.pt`, `.bin`, `.pkl`) outright and enforces `.safetensors` only, paired with SHA-256 plugin manifest validation (`studio plugins validate ./plugins`) and per-node hashed Bearer tokens.
> - **Subprocess VRAM isolation:** Every heavy inference or Blender Cycles job executes in an isolated subprocess so CUDA contexts return memory to the OS cleanly on exit or OOM.
> - **Deterministic 3-party ledger without hot keys:** Studio Credits escrow atomically in SQLite WAL on submit, split on verified artifact delivery (magic-byte + SHA-256 checked) into an operator fee (default 15%) and contributor MECHA (`MCH`) reward (85%), refund 100% on failure/timeout, and export canonical SHA-256 payout manifests in 18-decimal base units for offline/multisig settlement—the hub never holds blockchain private keys.
> - **Zero-GPU local tryout & MCP server:** Ships with an `echo-canvas` plugin so you can spin up the zero-CDN Studio UI (`studio hub --port 7860`) and test the entire scheduling, A/B compare, pipeline DAG, and ledger flow without a GPU, plus a stdio MCP server (`studio-mcp`) for AI agents.
>
> **Install from the v0.1.0 wheel:**
> ```bash
> pip install https://github.com/rbaindourov/open-studio-harness/releases/download/v0.1.0/open_studio_harness-0.1.0-py3-none-any.whl
> studio hub --port 7860
> ```
>
> Full architecture write-up: https://webdesigner.la/open-studio-harness-distributed-gpu-ai-studio-v0-1-0
>
> Would love feedback on the pull-transport lease protocol, plugin manifest schema, and how people are isolating untrusted open-weight inference across heterogeneous GPUs.

---

## 2. Reddit Launch Posts (Staged — Read Compliance Gate First!)

> **⚠️ MANDATORY PRE-FLIGHT ALERT (2026-12-14):**
> Unauthenticated RSS verification of `https://www.reddit.com/user/robert_baindourov.rss` returned **`HTTP/2 404`**.
> **Do NOT submit any Reddit post from `u/robert_baindourov`** until checking account status / submitting an appeal at `https://www.reddit.com/appeals` and confirming `HTTP/2 200` on `/user/<username>.rss` (or using a verified `HTTP 200` account with `Moderate+` CQS).
>
> **Pacing rules once account is verified `HTTP 200`:**
> - Space submissions **at least 6–24 hours apart** (never post across multiple subreddits in one sitting).
> - Never add `"DM me"` or agency CTAs.
> - 60 seconds after posting, verify public visibility via unauthenticated `.rss` (`https://www.reddit.com/r/<sub >/comments/<id>.rss`).

### 2A. `r/LocalLLaMA` (Focus: Distributed Heterogeneous Mesh, `.safetensors` Security & MCP)

- **Suggested Flair:** `Resources` or `Showcase`
- **Title:** `Open Studio Harness v0.1.0 (Apache-2.0): NAT-friendly distributed GPU mesh for FLUX/SDXL, vLLM prompt expansion, and headless Blender Cycles`
- **Body:**

> I just released **Open Studio Harness v0.1.0** under Apache-2.0 after extracting our internal multi-GPU studio orchestrator into a standalone Python package.
>
> **Problem it solves:**
> When your hardware is split across mismatched machines (e.g., a 10 GB RTX workstation, a 4 GB laptop GPU, a headless Linux server with Blender Cycles, and a local vLLM endpoint), no single box holds everything in VRAM. We wanted one lightweight FastAPI hub where any GPU node—even behind residential NAT—can join with a single-use code and execute only the tasks matching its VRAM and installed plugins.
>
> **Architecture highlights:**
> - **NAT-friendly outbound `pull` workers (`studio worker join`)** alongside direct LAN `push` workers (`studio worker serve`), authenticated with per-node hashed Bearer tokens.
> - **Isolated subprocess execution** per job so PyTorch/CUDA and Blender reclaim 100% of VRAM cleanly between mismatched models without long-lived process fragmentation.
> - **Strict `.safetensors`-only policy:** Rejects `.ckpt`, `.pt`, `.bin`, and `.pkl` weights outright to avoid pickle deserialization RCE on contributor machines, plus SHA-256 allowlisting on declarative `plugin.toml` manifests.
> - **8 built-in plugins:** `flux-schnell-txt2img`, `sdxl-txt2img`, `sd-img2img-inpaint`, `realesrgan-upscale`, `rembg-remove-bg`, `blender-cycles-render`, `llm-prompt-enhance` (local OpenAI-compatible / vLLM), and `echo-canvas` (zero-GPU test plugin).
> - **Native stdio MCP server (`studio-mcp`)** so local agents can query GPU nodes, quote jobs, and dispatch cross-node pipelines (`txt2img -> rembg -> upscale -> blender-render`).
> - Optional SQLite WAL credit escrow + contributor reward ledger with offline SHA-256 payout manifests (no hot keys in the hub) if you run a shared community or team mesh.
>
> Repo & `v0.1.0` wheel: https://github.com/rbaindourov/open-studio-harness
>
> Curious how others here handle dynamic VRAM unloading and job leasing across heterogeneous home/lab GPUs—especially when mixing diffusion models with local LLMs and 3D renderers.

### 2B. `r/StableDiffusion` (Focus: Cinema Director's Panel, Character/Style IDs & Cross-Node DAGs)

- **Suggested Flair:** `Tool` or `Open Source`
- **Title:** `I open-sourced a Higgsfield-style Cinema Director UI & multi-GPU studio mesh (Apache-2.0) with FLUX/SDXL A/B compare and .safetensors LoRA IDs`
- **Body:**

> Released **Open Studio Harness v0.1.0** (Apache-2.0) — a self-hosted, zero-CDN web studio and distributed GPU runner for FLUX.1-schnell, SDXL, inpainting, rembg cutouts, Real-ESRGAN upscaling, and headless Blender Cycles.
>
> **What makes it different from node-graph UIs:**
> - **Cinema Director's Panel:** Structured controls for camera body (`Digital 8K`, `35mm`, `16mm`, `IMAX 70mm`), lens (`Anamorphic`, `Warm Halation`, `50mm Prime`, `85mm Portrait`), aperture (`f/1.4`–`f/11`), camera motion (`Dolly-In`, `Crash Zoom`, `360° Orbit`, `FPV Drone`, `Crane`), and lighting vibes compiled deterministically into prompts.
> - **Character & Style IDs:** Save reusable trigger tokens, style notes, and `.safetensors`-only LoRA bindings across shots (pickle formats `.ckpt`/`.pt`/`.pkl` are rejected by default).
> - **Parallel A/B Model Compare:** Fire the exact same prompt across 2–4 models side by side.
> - **Multi-node DAG Pipelines:** Chain `txt2img -> rembg -> realesrgan -> blender-cycles` where each step routes to whichever LAN or remote GPU node fits its VRAM requirement—no port forwarding needed for remote workers (`studio worker join`).
>
> Screenshots of the Studio UI and 5-minute wheel install are in the repo (includes a zero-GPU `echo-canvas` mode if you just want to test the UI first):
> https://github.com/rbaindourov/open-studio-harness
>
> What camera/lens presets or multi-stage post-processing plugins would be most useful to add for `v0.2.0`?

### 2C. `r/blender` (Focus: Headless Cycles GPU Mesh Offloading — Zero Token/Crypto Angle)

- **Suggested Flair:** `Resources` or `Scripting`
- **Title:** `Open-source (Apache-2.0) headless Blender Cycles GPU mesh runner + plugin pipeline for offloading renders across LAN or remote machines`
- **Body:**

> While building 3D web configurator assets and game props, we kept hitting a workflow bottleneck: rendering Cycles turntables and chaining texture/cutout post-processing across multiple studio workstations without manually syncing `.blend` files or leaving a GUI session open.
>
> We just open-sourced the orchestrator as **Open Studio Harness v0.1.0** (Apache-2.0).
>
> **Relevant parts for Blender artists & TDs:**
> - **`blender-cycles-render` declarative plugin:** Runs headless Blender (`blender -b`) on CUDA/OptiX GPU or CPU nodes inside isolated subprocesses so GPU memory resets cleanly after every frame/scene.
> - **Zero port-forwarding worker join:** Idle workstations on your LAN (`studio worker serve`) or remote collaborators behind home routers (`studio worker join`) dial out over HTTPS to claim Cycles jobs matching their hardware capabilities.
> - **Multi-stage asset pipelines:** Chain background removal (`rembg`), 4× texture/render upscaling (`Real-ESRGAN`), and headless Cycles renders in one job DAG from a browser UI or CLI.
> - **SHA-256 verified artifacts & plugin manifests:** Every uploaded render and plugin definition is checksum-verified before completion.
>
> GitHub repo & Docker/wheel setup: https://github.com/rbaindourov/open-studio-harness
>
> For anyone running small studio Cycles render farms today—what features (tile splitting, `.blend` asset packing, EXR multi-layer passes, Flamenco interoperability) would make a lightweight Python mesh runner actually replace ad-hoc scripts for you?

---

## 3. X / Twitter Thread & Bluesky Launch Copy

### Tweet 1 (Attach `docs/assets/studio-ui.png`)
> We just open-sourced **Open Studio Harness v0.1.0** (Apache-2.0) — a Higgsfield-style multi-model AI Cinema, Image & Blender 3D Studio built on a decentralized GPU contributor mesh.
>
> - Zero-CDN Cinema Director UI + Character/Style IDs
> - NAT-friendly `studio worker join` (no port forwarding)
> - Strict `.safetensors`-only security + subprocess VRAM cleanup
> - Atomic SQLite escrow + MECHA (`MCH`) contributor rewards (zero hot keys)
>
> Code + `v0.1.0` wheel: https://github.com/rbaindourov/open-studio-harness

### Tweet 2 (Attach `docs/assets/economy-ui.png`)
> How the 3-party compute marketplace works without trusting the hub with private keys:
>
> 1. Creators escrow Studio Credits on job submit (dynamic model/MP/step quote)
> 2. Hub verifies uploaded artifacts (magic-byte + SHA-256)
> 3. Atomic split: operator fee (default 15%) + contributor MECHA (`MCH`) reward (85%)
> 4. Failure or timeout = 100% automatic refund
> 5. `POST /v1/economy/payouts/prepare` exports canonical SHA-256 manifests for offline multisig settlement

### Tweet 3
> Ships with 8 validated open-weight plugins out of the box:
> `flux-schnell-txt2img`, `sdxl-txt2img`, `sd-img2img-inpaint`, `realesrgan-upscale`, `rembg-remove-bg`, `blender-cycles-render`, `llm-prompt-enhance` (local vLLM/OpenAI), and `echo-canvas` (zero-GPU instant test).
>
> Plus a native stdio MCP server (`studio-mcp`) for AI agents.

### Tweet 4
> Try `v0.1.0` locally in 60 seconds:
>
> ```
> pip install https://github.com/rbaindourov/open-studio-harness/releases/download/v0.1.0/open_studio_harness-0.1.0-py3-none-any.whl
> studio hub --port 7860
> ```
>
> Full architecture breakdown: https://webdesigner.la/open-studio-harness-distributed-gpu-ai-studio-v0-1-0
> Release & SHA256SUMS: https://github.com/rbaindourov/open-studio-harness/releases/tag/v0.1.0

### Bluesky Single Post (<= 300 chars — attach `docs/assets/studio-ui.png`)
> Open Studio Harness v0.1.0 (Apache-2.0) is live: self-hosted AI cinema, FLUX/SDXL, and headless Blender Cycles across NAT-friendly GPU worker nodes, `.safetensors`-only security, stdio MCP server, and atomic MECHA reward ledger.
>
> Repo: https://github.com/rbaindourov/open-studio-harness

---

## 4. Tier 3 Developer Directories, Newsletters & Zenodo Checklist ($0 Spend)

1. **Zenodo DOI (`zenodo.org`):** Connect `rbaindourov/open-studio-harness` via GitHub integration to mint a permanent CERN/DataCite DOI on the next release tag.
2. **Open-Source Directories:** Submit `https://github.com/rbaindourov/open-studio-harness` to:
   - `awesome-selfhosted` (Media / AI self-hosted category)
   - `awesome-mcp-servers` (`studio-mcp` stdio server for distributed GPU image/3D pipelines)
   - `OpenAlternative.co` & `AlternativeTo.net` (open-source self-hosted alternative to Higgsfield / closed multi-model AI studios)
   - `Console.dev` & `TLDR AI` (3-line technical tip pointing to the GitHub repo + architecture write-up)
3. **DEV.to Cross-Post (Optional):** Repost the `webdesigner.la` article with `canonical_url: https://webdesigner.la/open-studio-harness-distributed-gpu-ai-studio-v0-1-0` and strictly 2 outbound links (GitHub repo + canonical write-up).
