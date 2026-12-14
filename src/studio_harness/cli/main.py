"""Unified CLI for Open Studio Harness (`studio`, `studio-hub`, `studio-worker`)."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import httpx
import uvicorn

from .. import __version__
from ..common.config import load_config, resolve_plugins_dir
from ..common.manifest import discover_plugins, load_plugin_manifest
from ..hub.server import create_hub_app
from ..worker.agent import WorkerAgent
from ..worker.gpu import probe_capabilities


def _cmd_hub(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    if args.host:
        cfg.hub.host = args.host
    if args.port:
        cfg.hub.port = args.port
    if args.public_url:
        cfg.hub.public_url = args.public_url.rstrip("/")
    if args.data_dir:
        cfg.hub.data_dir = args.data_dir
    if args.plugins_dir:
        cfg.hub.plugins_dir = args.plugins_dir
    if args.no_local_worker:
        cfg.hub.enable_local_worker = False
    if args.operator_fee_bps is not None:
        cfg.economy.operator_fee_bps = max(0, min(5000, int(args.operator_fee_bps)))

    app = create_hub_app(cfg)
    hub = app.state.hub
    print(f"Open Studio Harness Hub v{__version__}")
    print(f"  Studio UI      : {cfg.hub.public_url}")
    print(f"  Economy        : {cfg.economy.token_name} ({cfg.economy.token_symbol}) | Operator Fee {cfg.economy.operator_fee_bps / 100:.2f}% | Contributor Share {(10000 - cfg.economy.operator_fee_bps) / 100:.2f}%")
    print(f"  Operator Token : {hub.data_dir / 'operator_token'} (chmod 600)")
    uvicorn.run(app, host=cfg.hub.host, port=cfg.hub.port, log_level="info", timeout_graceful_shutdown=3)
    return 0


def _cmd_worker_doctor(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    pdir = resolve_plugins_dir(args.plugins_dir or cfg.worker.plugins_dir)
    info = probe_capabilities(pdir)
    print(json.dumps({"plugins_dir": str(pdir), **info}, indent=2))
    return 0


def _cmd_worker_join(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    agent = WorkerAgent(
        hub_url=args.hub_url or cfg.worker.hub_url,
        plugins_dir=resolve_plugins_dir(args.plugins_dir or cfg.worker.plugins_dir),
        data_dir=Path(args.data_dir or cfg.worker.data_dir),
        node_id=args.node_id or cfg.worker.node_id or None,
        display_name=args.display_name or cfg.worker.display_name,
        transport="pull",
        wallet_address=args.wallet or cfg.worker.wallet_address,
        allow_community_jobs=not args.private_only,
    )

    async def _run() -> None:
        if args.code:
            res = await agent.enroll(args.code)
            print(f"[worker] Enrolled pull node {agent.node_id!r} -> {agent.hub_url} (wallet={agent.wallet_address or 'unset'})")
            print(f"[worker] Eligible node online: {res['node']['online']}")
        elif not agent.node_token:
            raise SystemExit("Error: pass --code <JOIN-CODE> on first enrollment.")
        if args.once:
            job = await agent.poll_and_execute_once(wait_seconds=args.wait)
            print(json.dumps({"claimed_job": job["job_id"] if job else None}, indent=2))
            return
        print(f"[worker] Listening for jobs on {agent.hub_url} (NAT-friendly outbound pull mode)...")
        await agent.run_pull_forever(
            heartbeat_seconds=cfg.worker.heartbeat_seconds,
            claim_wait_seconds=args.wait,
        )

    asyncio.run(_run())
    return 0


def _cmd_worker_serve(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    advertise = args.advertise_url or f"http://127.0.0.1:{args.port}"
    agent = WorkerAgent(
        hub_url=args.hub_url or cfg.worker.hub_url,
        plugins_dir=resolve_plugins_dir(args.plugins_dir or cfg.worker.plugins_dir),
        data_dir=Path(args.data_dir or cfg.worker.data_dir),
        node_id=args.node_id or cfg.worker.node_id or None,
        display_name=args.display_name or cfg.worker.display_name,
        transport="push",
        push_advertise_url=advertise,
        wallet_address=args.wallet or cfg.worker.wallet_address,
        allow_community_jobs=not args.private_only,
    )
    if args.code:
        asyncio.run(agent.enroll(args.code))
        print(f"[worker] Enrolled LAN push node {agent.node_id!r} at {advertise} -> {agent.hub_url}")
    elif not agent.node_token:
        raise SystemExit("Error: pass --code <JOIN-CODE> on first enrollment.")

    app = agent.build_push_app(heartbeat_seconds=cfg.worker.heartbeat_seconds)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info", timeout_graceful_shutdown=3)
    return 0


def _cmd_plugins_validate(args: argparse.Namespace) -> int:
    target = Path(args.path).expanduser().resolve()
    if (target / "studio-plugin.toml").is_file():
        manifests = [load_plugin_manifest(target)]
    else:
        manifests = list(discover_plugins(target).values())
    if not manifests:
        print(f"No plugins found under {target}", file=sys.stderr)
        return 1
    out: list[dict[str, Any]] = []
    for m in manifests:
        out.append(
            {
                "id": m.id,
                "version": m.version,
                "license": m.license,
                "tasks": [t.id for t in m.tasks],
                "sha256": m.manifest_sha256,
                "status": "valid",
            }
        )
    print(json.dumps({"validated": len(out), "plugins": out}, indent=2))
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    params: dict[str, Any] = {
        "prompt": args.prompt,
        "camera_body": args.camera_body,
        "lens": args.lens,
        "aperture": args.aperture,
        "camera_motion": args.camera_motion,
        "lighting_vibe": args.lighting_vibe,
        "width": args.width,
        "height": args.height,
        "seed": args.seed,
    }
    headers = {"Authorization": f"Bearer {args.token}"} if args.token else {}
    with httpx.Client(base_url=args.hub.rstrip("/"), timeout=60.0, headers=headers) as client:
        r = client.post(
            "/v1/jobs",
            data={"model_id": args.model, "host_id": args.node, "params_json": json.dumps(params)},
        )
        r.raise_for_status()
        print(json.dumps(r.json(), indent=2))
    return 0


def _cmd_simple_get(hub_url: str, endpoint: str) -> int:
    with httpx.Client(base_url=hub_url.rstrip("/"), timeout=20.0) as client:
        r = client.get(endpoint)
        r.raise_for_status()
        print(json.dumps(r.json(), indent=2))
    return 0


def _cmd_join_code(args: argparse.Namespace) -> int:
    tok = args.operator_token
    if not tok:
        cfg = load_config(args.config)
        p = cfg.hub.resolved_data_dir() / "operator_token"
        if p.is_file():
            tok = p.read_text(encoding="utf-8").strip()
    if not tok:
        raise SystemExit("Error: provide --operator-token or run on the hub host.")
    with httpx.Client(
        base_url=args.hub.rstrip("/"),
        timeout=20.0,
        headers={"Authorization": f"Bearer {tok}"},
    ) as client:
        r = client.post("/v1/nodes/join-codes", json={"label": args.label, "ttl_seconds": args.ttl})
        r.raise_for_status()
        print(json.dumps(r.json(), indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="studio", description="Open Studio Harness CLI")
    ap.add_argument("--version", action="version", version=f"open-studio-harness {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    p_hub = sub.add_parser("hub", help="Start the Open Studio Harness Hub server & Web Studio UI")
    p_hub.add_argument("--config", default=None)
    p_hub.add_argument("--host", default=None)
    p_hub.add_argument("--port", type=int, default=None)
    p_hub.add_argument("--public-url", default=None)
    p_hub.add_argument("--data-dir", default=None)
    p_hub.add_argument("--plugins-dir", default=None)
    p_hub.add_argument("--operator-fee-bps", type=int, default=None)
    p_hub.add_argument("--no-local-worker", action="store_true", help="Route all jobs strictly to external contributor GPU nodes")
    p_hub.set_defaults(func=_cmd_hub)

    p_worker = sub.add_parser("worker", help="GPU/CPU contributor node commands (join, serve, doctor)")
    wsub = p_worker.add_subparsers(dest="worker_cmd", required=True)

    p_wdoc = wsub.add_parser("doctor", help="Inspect local GPUs, VRAM, Blender, and installed plugins")
    p_wdoc.add_argument("--config", default=None)
    p_wdoc.add_argument("--plugins-dir", default=None)
    p_wdoc.set_defaults(func=_cmd_worker_doctor)

    p_wjoin = wsub.add_parser("join", help="Join a hub using NAT-friendly outbound pull transport and earn MECHA (MCH)")
    p_wjoin.add_argument("hub_url", nargs="?", default=None)
    p_wjoin.add_argument("--config", default=None)
    p_wjoin.add_argument("--code", default="", help="One-time join code issued by the hub operator")
    p_wjoin.add_argument("--wallet", default="", help="EVM 0x... wallet address for MECHA (MCH) contributor payouts")
    p_wjoin.add_argument("--node-id", default="")
    p_wjoin.add_argument("--display-name", default="")
    p_wjoin.add_argument("--plugins-dir", default=None)
    p_wjoin.add_argument("--data-dir", default=None)
    p_wjoin.add_argument("--wait", type=float, default=15.0)
    p_wjoin.add_argument("--private-only", action="store_true")
    p_wjoin.add_argument("--once", action="store_true")
    p_wjoin.set_defaults(func=_cmd_worker_join)

    p_wserve = wsub.add_parser("serve", help="Run a LAN push-transport worker HTTP server (:7861)")
    p_wserve.add_argument("hub_url", nargs="?", default=None)
    p_wserve.add_argument("--config", default=None)
    p_wserve.add_argument("--code", default="")
    p_wserve.add_argument("--wallet", default="")
    p_wserve.add_argument("--node-id", default="")
    p_wserve.add_argument("--display-name", default="")
    p_wserve.add_argument("--host", default="0.0.0.0")
    p_wserve.add_argument("--port", type=int, default=7861)
    p_wserve.add_argument("--advertise-url", default="")
    p_wserve.add_argument("--plugins-dir", default=None)
    p_wserve.add_argument("--data-dir", default=None)
    p_wserve.add_argument("--private-only", action="store_true")
    p_wserve.set_defaults(func=_cmd_worker_serve)

    p_plug = sub.add_parser("plugins", help="Validate and inspect plugin manifests")
    psub = p_plug.add_subparsers(dest="plugins_cmd", required=True)
    p_pval = psub.add_parser("validate", help="Validate studio-plugin.toml manifests and zero-trust rules")
    p_pval.add_argument("path", nargs="?", default="./plugins")
    p_pval.set_defaults(func=_cmd_plugins_validate)

    p_run = sub.add_parser("run", help="Submit a generation task to a hub")
    p_run.add_argument("--hub", default="http://127.0.0.1:7860")
    p_run.add_argument("--token", default="")
    p_run.add_argument("--model", required=True)
    p_run.add_argument("--node", default="auto")
    p_run.add_argument("--prompt", required=True)
    p_run.add_argument("--camera-body", default="none")
    p_run.add_argument("--lens", default="clean_prime")
    p_run.add_argument("--aperture", default="f2.8")
    p_run.add_argument("--camera-motion", default="static")
    p_run.add_argument("--lighting-vibe", default="auto")
    p_run.add_argument("--width", type=int, default=1024)
    p_run.add_argument("--height", type=int, default=576)
    p_run.add_argument("--seed", type=int, default=42)
    p_run.set_defaults(func=_cmd_run)

    p_nodes = sub.add_parser("nodes", help="List online GPU contributor nodes on a hub")
    p_nodes.add_argument("--hub", default="http://127.0.0.1:7860")
    p_nodes.set_defaults(func=lambda a: _cmd_simple_get(a.hub, "/v1/nodes"))

    p_eco = sub.add_parser("economy", help="Inspect MECHA (MCH) economy summary on a hub")
    p_eco.add_argument("--hub", default="http://127.0.0.1:7860")
    p_eco.set_defaults(func=lambda a: _cmd_simple_get(a.hub, "/v1/economy/summary"))

    p_jc = sub.add_parser("join-code", help="Generate a one-time GPU node join code (operator)")
    p_jc.add_argument("--hub", default="http://127.0.0.1:7860")
    p_jc.add_argument("--config", default=None)
    p_jc.add_argument("--operator-token", default="")
    p_jc.add_argument("--label", default="")
    p_jc.add_argument("--ttl", type=int, default=3600)
    p_jc.set_defaults(func=_cmd_join_code)

    return ap


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


def hub_main(argv: list[str] | None = None) -> int:
    return main(["hub", *(argv if argv is not None else sys.argv[1:])])


def worker_main(argv: list[str] | None = None) -> int:
    return main(["worker", *(argv if argv is not None else sys.argv[1:])])


if __name__ == "__main__":
    raise SystemExit(main())
