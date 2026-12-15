# Open Studio Harness — Release Status & Unfinished Launch TODOs

- **Latest Release:** `v0.1.1` (`https://github.com/rbaindourov/open-studio-harness/releases/tag/v0.1.1`)
- **Repository:** `https://github.com/rbaindourov/open-studio-harness` (auto-mirrored from `git.local` on commit)
- **Canonical Launch Article:** `https://webdesigner.la/open-studio-harness-distributed-gpu-ai-studio-v0-1-0` (`HTTP 200`, IndexNow submitted)
- **Last Updated:** `2026-12-15`

---

## Completed Milestones

- [x] **Core Apache-2.0 Release (`v0.1.0`, `dafab2a`):** FastAPI studio hub, zero-CDN Higgsfield-style Cinema Director UI, Character/Style IDs, A/B compare, cross-node DAG pipelines, dual-transport (`pull` + `push`) GPU worker mesh, SQLite WAL atomic credit escrow & MECHA (`MCH`) reward ledger with offline SHA-256 payout manifests, Zero-Trust `.safetensors` enforcement, 8 reference plugins, and stdio MCP server (`studio-mcp`).
- [x] **Native Release & Verification Pipeline (`d922d3a`):** Added `scripts/verify_release.sh`, `scripts/publish_release.sh`, `docs/publishing.md`, and live Studio/Economy UI screenshots in `docs/assets/` + `README.md`.
- [x] **Standalone Wheel Packaging Fix (`v0.1.1`, `7f78fb7`):** Bundled all 8 reference plugins inside `src/studio_harness/builtin_plugins/` with automatic fallback in `resolve_plugins_dir()`, added regression tests (`11/11` passing), passed `ruff` + `mypy` + `studio plugins validate` + `twine check`, and verified end-to-end `echo_cinema_frame` PNG render + MECHA ledger split from a clean venv outside the repo.
- [x] **GitHub Releases Published (`HTTP 200`):** Both `v0.1.0` and `v0.1.1` (`Latest`) published with `.whl`, `.tar.gz`, and `SHA256SUMS.txt`.
- [x] **Gitea -> GitHub Push Mirror Active:** Secret/privacy guard passed (`ALLOW_CLEAN_PUBLIC_MIRROR`, `0` findings) and one-way push mirror configured with `sync_on_commit: true`.
- [x] **Flagship Announcement Article Published (`webdesigner.la`):** Passed Layer 6/7 Originality & SERP Quality Gate, visually verified (`0` broken images, `v0.1.1` wheel quickstart), and accepted by IndexNow (`HTTP 200`).
- [x] **Launch Wave Copy Prepared:** Complete Show HN, Reddit (`r/LocalLLaMA`, `r/StableDiffusion`, `r/blender`), X/Twitter, Bluesky, and Tier 3 directory copy saved in `docs/launch_wave_v0_1_0.md`.
- [x] **M8ven Trust Index Badge Added (`8075a3e`):** Added live `v0.1.1`, Apache-2.0, and M8ven Trust Index badge (`https://m8ven.ai/badge/mcp/rbaindourov/open-studio-harness`) to `README.md` (`HTTP 200`, mirrored to GitHub).
- [x] **LinkedIn Launch Post Published Live (`2026-12-15`):** Published with `docs/assets/studio-ui.png` attached at `https://www.linkedin.com/feed/update/urn:li:activity:7538664886193643520/`.
- [x] **Awesome MCP Servers Directory PR Opened (`2026-12-15`):** Opened live PR `#9961` on `TensorBlock/awesome-mcp-servers` (`https://github.com/TensorBlock/awesome-mcp-servers/pull/9961`, `docs/multimedia-processing.md`, listing all 5 `studio-mcp` tools).

---

## Unfinished TODOs (Resume Next Session)

### Package & Container Registries
- [ ] **Publish `open-studio-harness` `0.1.1` to PyPI (`pip install open-studio-harness`):**
  - Package name confirmed available (`HTTP 404` on `pypi.org/pypi/open-studio-harness/json`).
  - Create scoped API token at `https://pypi.org/manage/account/token/` and run:
    ```bash
    PYPI_API_TOKEN="pypi-..." bash scripts/publish_release.sh --pypi
    ```
  - *(Optional)* Store `PYPI_API_TOKEN` in Vault (`vault.local`) and smoke-test `pip install open-studio-harness` in a fresh venv.
- [ ] **Build & Push Multi-Variant Docker Images to GHCR (`ghcr.io/rbaindourov/open-studio-harness-*`):**
  - Start local Docker daemon, grant `write:packages` scope once, and push `hub`, `worker-cpu`, and `worker-cuda`:
    ```bash
    sudo systemctl start docker && gh auth refresh -h github.com -s write:packages
    bash scripts/publish_release.sh --ghcr
    ```
- [ ] **Mint Permanent CERN/DataCite Zenodo DOI:**
  - Connect `rbaindourov/open-studio-harness` at `https://zenodo.org` under GitHub Repositories so the next release tag mints a permanent citable DOI badge for `README.md`.
- [ ] *(Optional)* **Claim M8ven Maintainer Profile:** Install the optional M8ven GitHub App (`https://github.com/apps/m8ven-verify/installations/new`) or claim `https://m8ven.ai/mcp/rbaindourov/open-studio-harness` via browser session to unlock immediate re-scans on every commit.

### Public Launch Wave Execution (`docs/launch_wave_v0_1_0.md`)
- [ ] **Submit Show HN:** Post title + `https://github.com/rbaindourov/open-studio-harness` on `news.ycombinator.com/submit` and immediately add the prepared technical author first comment (no signed-in HN browser session on `darter` on `2026-12-15`).
- [ ] **Publish X/Twitter 4-Tweet Thread & Bluesky Post:** LinkedIn is live (`urn:li:activity:7538664886193643520`); X/Twitter and Bluesky had no signed-in session on `darter` on `2026-12-15` — post from `docs/launch_wave_v0_1_0.md` + `docs/assets/studio-ui.png` & `docs/assets/economy-ui.png` when logged in.
- [ ] **Resolve Reddit Account Status BEFORE Any Reddit Submission:**
  - Unauthenticated check `https://www.reddit.com/user/robert_baindourov.rss` returned **`HTTP/2 404`** on `2026-12-14` and re-confirmed **`HTTP/2 404`** on `2026-12-15T18:26:37Z`.
  - Check account standing / submit appeal at `https://www.reddit.com/appeals` and confirm `HTTP/2 200` on `/user/<handle>.rss` before posting.
  - Once confirmed `HTTP 200`, stage `r/LocalLLaMA`, `r/StableDiffusion`, and `r/blender` **6–24 hours apart** and verify each live post via unauthenticated `.rss` 60s after publishing.
- [ ] **Submit Remaining Tier 3 Directories & Newsletters:** `TensorBlock/awesome-mcp-servers` PR `#9961` is open (`appcypher/awesome-mcp-servers` is archived; `wong2/awesome-mcp-servers` accepts web form submissions at `https://mcpservers.org/submit`). Remaining: `mcpservers.org/submit`, `awesome-selfhosted`, `OpenAlternative.co`, `AlternativeTo.net`, `Console.dev`, `TLDR AI`, and optional DEV.to cross-post with `canonical_url` pointing to `https://webdesigner.la/open-studio-harness-distributed-gpu-ai-studio-v0-1-0`.

### `v0.2.0` Engineering Backlog
- [ ] Add automated drift check in `scripts/verify_release.sh` asserting `plugins/` and `src/studio_harness/builtin_plugins/` remain byte-identical before release builds.
- [ ] Add end-to-end CUDA worker integration tests (`flux-schnell-txt2img`, `sdxl-txt2img`, `blender-cycles-render`) on an ephemeral Colab Pro+ GPU runtime.
- [ ] Evaluate community-requested Blender features (`EXR` multi-layer output, `.blend` asset packing, tile splitting) and live demo sandbox hosting.
