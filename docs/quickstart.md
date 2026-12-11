# Quickstart Guide

## Run Locally (Hub + Built-In Local Worker)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[hub,worker,dev]"
studio hub --port 7860
```

Visit `http://127.0.0.1:7860`. A demo creator account (`creator`) is automatically funded with starter credits (`250.0`), and the zero-GPU `echo-canvas`, `rembg-remove-bg`, and `realesrgan-upscale` plugins work immediately.

## Run a Marketplace Hub + External Contributor GPU Node

Run the hub in **operator-only mode** (`--no-local-worker`) so 100% of jobs route to external contributor nodes:

```bash
# Terminal 1 — Operator Hub (takes 15% fee, routes 85% MECHA to contributors)
studio hub --port 7860 --no-local-worker --operator-fee-bps 1500

# Terminal 2 — Operator issues a one-time join code
studio join-code --hub http://127.0.0.1:7860 --label contributor-gpu-1

# Terminal 3 — Contributor joins from behind NAT and binds EVM payout wallet
studio worker join http://127.0.0.1:7860 \
  --code JOIN-XXXX-YYYY \
  --node-id gpu-rig-1 \
  --wallet 0x1111111111111111111111111111111111111111
```

## Connect an AI Coding Agent via MCP

Add to your MCP client config:

```json
{
  "mcpServers": {
    "open-studio-harness": {
      "command": "studio-mcp",
      "args": ["--hub-url", "http://127.0.0.1:7860"]
    }
  }
}
```
