# Wire Protocol (`/v1/*`)

| Endpoint | Auth | Purpose |
| :--- | :--- | :--- |
| `GET /v1/health` | Public | Hub status, online node count, token symbol & operator fee bps |
| `GET /v1/studio/bootstrap` | Optional User Bearer | Initial Web Studio payload (catalog, Cinema presets, nodes, economy, jobs) |
| `POST /v1/users/register` | Public (if enabled) | Register creator account and receive scoped `osh_u_*` Bearer token |
| `POST /v1/users/me/deposit` | User Bearer | Deposit Studio Credits into creator account |
| `POST /v1/nodes/join-codes` | Operator Bearer | Issue single-use join code + copy-paste CLI commands |
| `POST /v1/nodes/join` | Join Code | Enroll a `pull` or `push` node and mint per-node `osh_n_*` token |
| `POST /v1/nodes/{id}/heartbeat` | Node Bearer | Report GPU VRAM, CPU/RAM, installed plugin digests, and wallet address |
| `POST /v1/nodes/{id}/claim?wait=15` | Node Bearer | Long-poll atomic job lease for NAT-friendly `pull` workers |
| `POST /v1/jobs` | User Bearer | Enqueue single job (with Cinema Director compilation + credit escrow) |
| `POST /v1/compare` | User Bearer | Enqueue 2–4 linked jobs for side-by-side model A/B comparison |
| `POST /v1/pipelines` | User Bearer | Execute linear cross-node multi-step pipeline |
| `PUT /v1/jobs/{id}/artifacts/{fn}` | Node Bearer | Upload verified artifact (magic-byte + SHA-256 checked) |
| `POST /v1/jobs/{id}/complete` | Node Bearer | Complete job and atomically settle operator fee + contributor MECHA reward |
| `POST /v1/jobs/{id}/fail` | Node Bearer | Report failure, auto-refund creator credits, and record node reputation impact |
| `POST /v1/economy/payouts/prepare` | Operator Bearer | Prepare SHA-256 payout manifest for all eligible contributor wallets |
| `POST /v1/economy/payouts/{id}/confirm` | Operator Bearer | Record confirmed on-chain ERC-20 settlement tx hash |
| `GET /v1/events` | Public | Real-time SSE stream (`snapshot`, `host_telemetry`, `job_update`, `economy_update`) |

Legacy `/api/health`, `/api/hosts`, `/api/catalog`, `/api/jobs`, `/api/compare`, `/api/loras/upload`, and `/api/events` aliases remain supported for backwards compatibility.
