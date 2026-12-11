"""Minimal zero-dependency stdio MCP server exposing Open Studio Harness to AI agents."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

import httpx

from .. import __version__

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "studio_list_nodes",
        "description": "List online GPU/CPU contributor nodes, free VRAM, reputation, and MECHA earnings on the hub.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "studio_list_models",
        "description": "List available image, cinema, utility, and Blender 3D model tasks with dynamic credit pricing and MECHA split.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "studio_run_task",
        "description": "Delegate an image, cinema, upscale, cutout, or Blender render task to a specific model & GPU node.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "model_id": {"type": "string", "description": "Task/model ID from studio_list_models"},
                "prompt": {"type": "string", "description": "Visual generation prompt"},
                "host_id": {"type": "string", "default": "auto"},
                "camera_body": {"type": "string", "default": "none"},
                "lens": {"type": "string", "default": "clean_prime"},
                "aperture": {"type": "string", "default": "f2.8"},
                "camera_motion": {"type": "string", "default": "static"},
                "lighting_vibe": {"type": "string", "default": "auto"},
                "width": {"type": "integer", "default": 1024},
                "height": {"type": "integer", "default": 576},
                "seed": {"type": "integer", "default": 42},
            },
            "required": ["model_id", "prompt"],
            "additionalProperties": True,
        },
    },
    {
        "name": "studio_get_job",
        "description": "Fetch live status, artifact URLs, and MECHA escrow settlement details for a job.",
        "inputSchema": {
            "type": "object",
            "properties": {"job_id": {"type": "string"}},
            "required": ["job_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "studio_economy_summary",
        "description": "Inspect MECHA (MCH) tokenomics, operator fee totals, contributor pending rewards, and payout batches.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


def _call_tool(hub_url: str, token: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    with httpx.Client(base_url=hub_url.rstrip("/"), timeout=60.0, headers=headers) as client:
        if name == "studio_list_nodes":
            return client.get("/v1/nodes").json()
        if name == "studio_list_models":
            return client.get("/v1/catalog").json()
        if name == "studio_economy_summary":
            return client.get("/v1/economy/summary").json()
        if name == "studio_get_job":
            return client.get(f"/v1/jobs/{args['job_id']}").json()
        if name == "studio_run_task":
            model_id = str(args["model_id"])
            host_id = str(args.get("host_id") or "auto")
            params = {k: v for k, v in args.items() if k not in {"model_id", "host_id"}}
            return client.post(
                "/v1/jobs",
                data={"model_id": model_id, "host_id": host_id, "params_json": json.dumps(params)},
            ).json()
        raise ValueError(f"Unknown MCP tool: {name}")


def handle_rpc_request(req: dict[str, Any], *, hub_url: str, token: str) -> dict[str, Any] | None:
    req_id = req.get("id")
    method = req.get("method")
    if method == "notifications/initialized":
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "open-studio-harness", "version": __version__},
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}
    if method == "tools/call":
        params = req.get("params") or {}
        try:
            out = _call_tool(hub_url, token, str(params.get("name") or ""), dict(params.get("arguments") or {}))
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, indent=2)}]},
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"isError": True, "content": [{"type": "text", "text": str(exc)}]},
            }
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Open Studio Harness stdio MCP server")
    ap.add_argument("--hub-url", default=os.environ.get("STUDIO_HUB_URL", "http://127.0.0.1:7860"))
    ap.add_argument("--token", default=os.environ.get("STUDIO_USER_TOKEN", ""))
    args = ap.parse_args(argv)

    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        resp = handle_rpc_request(req, hub_url=args.hub_url, token=args.token)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
