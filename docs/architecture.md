# Architecture & Dual-Transport GPU Mesh

```mermaid
flowchart LR
    subgraph Clients
      UI["Zero-CDN Cinema & Image Studio UI"]
      CLI["studio CLI"]
      MCP["studio-mcp (AI Agents)"]
    end

    subgraph Hub["studio-hub (FastAPI + SQLite WAL)"]
      SCH["VRAM-Aware Scheduler"]
      ECO["MECHA Escrow & Fee Ledger"]
      MOD["Moderation & Allowlist Gate"]
    end

    subgraph Pull["Community GPU Nodes (NAT / Pull)"]
      W1["studio worker join\nRTX 4090 / A100"]
    end

    subgraph Push["Trusted LAN Nodes (Push)"]
      W2["studio worker serve :7861\nBlender / Local GPU"]
    end

    Clients --> Hub
    Hub --> ECO
    Hub --> MOD
    SCH -->|"HTTP POST /v1/execute"| W2
    W1 -->|"HTTPS long-poll /v1/nodes/{id}/claim"| SCH
    W1 -->|"PUT /v1/jobs/{id}/artifacts/{file}"| Hub
```

## Isolation & Subprocess Lifecycle

Every plugin executes inside a fresh child Python process (`studio_harness.sdk.exec_worker`) guarded by a per-GPU `asyncio.Semaphore(1)`. When a diffusion or Cycles render finishes, the OS and GPU driver reclaim 100% of VRAM before the next job starts, preventing fragmentation across mixed SDXL / FLUX / Blender workloads.
