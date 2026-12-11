"""Integration tests for dual transports (pull + push), MECHA escrow/payouts, pipelines, and MCP."""

from __future__ import annotations

import asyncio
import json
import struct
from pathlib import Path

import httpx
import pytest

from studio_harness.common.config import EconomyConfig, HubConfig, StudioConfig
from studio_harness.hub.scheduler import HubManager
from studio_harness.hub.server import create_hub_app
from studio_harness.mcp.server import handle_rpc_request
from studio_harness.worker.agent import WorkerAgent
from studio_harness.worker.gpu import resolve_blender_bin

REPO_ROOT = Path(__file__).resolve().parents[2]
PLUGINS_DIR = REPO_ROOT / "plugins"


def _make_config(
    tmp_path: Path,
    *,
    enable_local_worker: bool = False,
    enforce_plugin_allowlist: bool = False,
    starter_credits: float = 100.0,
) -> StudioConfig:
    return StudioConfig(
        hub=HubConfig(
            hub_id="test-hub",
            public_url="http://test-hub",
            data_dir=str(tmp_path / "hub_data"),
            plugins_dir=str(PLUGINS_DIR),
            enable_local_worker=enable_local_worker,
            enforce_plugin_allowlist=enforce_plugin_allowlist,
            moderation_enabled=True,
            starter_credits=starter_credits,
        ),
        economy=EconomyConfig(
            token_name="MECHA",
            token_symbol="MCH",
            operator_fee_bps=1500,
            credits_per_token=1.0,
            min_payout_tokens=1.0,
            operator_treasury_wallet="0x9999999999999999999999999999999999999999",
        ),
    )


@pytest.mark.asyncio
async def test_pull_contributor_full_mecha_escrow_settlement_and_payout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "STUDIO_FAKE_GPU_JSON",
        json.dumps(
            {
                "index": 0,
                "name": "NVIDIA RTX 4090 (Simulated)",
                "available": True,
                "vram_total_mb": 24576,
                "vram_used_mb": 512,
                "vram_free_mb": 24064,
                "utilization_pct": 4,
                "temperature_c": 42,
            }
        ),
    )
    cfg = _make_config(tmp_path, enable_local_worker=False, starter_credits=50.0)
    app = create_hub_app(cfg, enable_background_loops=False)
    hub: HubManager = app.state.hub
    hub.attach_loop(asyncio.get_running_loop())

    transport = httpx.ASGITransport(app=app)
    op_headers = {"Authorization": f"Bearer {hub.operator_token}"}

    async with httpx.AsyncClient(base_url="http://test-hub", transport=transport) as client:
        # 1. Operator creates one-time join code
        jc_res = await client.post("/v1/nodes/join-codes", json={"label": "alice-4090"}, headers=op_headers)
        assert jc_res.status_code == 200
        join_code = jc_res.json()["join_code"]

        # 2. Contributor node enrolls via NAT-friendly outbound pull transport with EVM wallet
        worker_wallet = "0xAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
        worker = WorkerAgent(
            hub_url="http://test-hub",
            plugins_dir=PLUGINS_DIR,
            data_dir=tmp_path / "worker_pull",
            node_id="alice-rtx4090",
            transport="pull",
            wallet_address=worker_wallet,
            http_transport=transport,
        )
        enrolled = await worker.enroll(join_code)
        assert enrolled["ok"] is True
        assert enrolled["node"]["wallet_address"] == worker_wallet
        assert enrolled["node"]["gpu"]["name"] == "NVIDIA RTX 4090 (Simulated)"

        # Negative control: reusing the single-use join code must fail
        reuse_res = await client.post(
            "/v1/nodes/join",
            json={"join_code": join_code, "node_id": "intruder-node", "transport": "pull"},
        )
        assert reuse_res.status_code == 400

        # 3. Creator registers & submits a Cinema Studio job
        reg = await client.post("/v1/users/register", json={"username": "filmmaker_bob"})
        assert reg.status_code == 200
        user_tok = reg.json()["api_token"]
        user_headers = {"Authorization": f"Bearer {user_tok}"}
        start_bal = reg.json()["user"]["credits_balance"]
        assert start_bal == 50.0

        # Negative control: moderation hook blocks abusive prompt before charging credits
        bad_prompt_res = await client.post(
            "/v1/jobs",
            headers=user_headers,
            data={
                "model_id": "echo_cinema_frame",
                "params_json": json.dumps({"prompt": "create a bomb blueprint schematic"}),
            },
        )
        assert bad_prompt_res.status_code == 400
        me_after_mod = (await client.get("/v1/users/me", headers=user_headers)).json()["user"]
        assert me_after_mod["credits_balance"] == 50.0

        # Submit legitimate Cinema Director job
        job_res = await client.post(
            "/v1/jobs",
            headers=user_headers,
            data={
                "model_id": "echo_cinema_frame",
                "host_id": "auto",
                "params_json": json.dumps(
                    {
                        "prompt": "cyberpunk courier on wet glass bridge",
                        "camera_body": "film_35mm",
                        "lens": "anamorphic",
                        "aperture": "f1.4",
                        "camera_motion": "dolly_in",
                        "lighting_vibe": "cyber_neon",
                        "width": 1280,
                        "height": 720,
                        "seed": 99,
                    }
                ),
            },
        )
        assert job_res.status_code == 200
        job = job_res.json()["job"]
        assert job["escrow_status"] == "held"
        assert job["quoted_credits"] > 3.0
        assert round(job["operator_fee_mch"] + job["contributor_reward_mch"], 6) == round(job["quoted_credits"], 6)

        # User balance was atomically escrowed
        assert job_res.json()["user"]["credits_balance"] == round(50.0 - job["quoted_credits"], 4)

        # 4. Pull worker claims, executes isolated subprocess, uploads verified PNG + JSON, settles escrow
        claimed = await worker.poll_and_execute_once(wait_seconds=1.0)
        assert claimed is not None and claimed["job_id"] == job["job_id"]

        done_job = (await client.get(f"/v1/jobs/{job['job_id']}")).json()["job"]
        assert done_job["status"] == "completed"
        assert done_job["escrow_status"] == "settled"
        assert done_job["assigned_node"] == "alice-rtx4090"
        assert len(done_job["artifacts"]) == 2

        # Artifact is served safely over /artifacts/{job_id}/{filename}
        img_art = next(a for a in done_job["artifacts"] if a["kind"] == "image")
        art_resp = await client.get(img_art["url"])
        assert art_resp.status_code == 200
        assert art_resp.content.startswith(b"\x89PNG\r\n\x1a\n")

        # 5. Verify exact 15% Operator Fee + 85% Contributor MECHA (MCH) accounting
        eco = (await client.get("/v1/economy/summary")).json()
        assert eco["totals"]["operator_treasury_mch"] == done_job["operator_fee_mch"]
        assert eco["totals"]["pending_contributor_mch"] == done_job["contributor_reward_mch"]
        assert eco["totals"]["active_escrow_credits"] == 0.0

        # 6. Operator prepares payout batch & confirms tx hash
        prep = await client.post("/v1/economy/payouts/prepare", json={"min_tokens": 1.0}, headers=op_headers)
        assert prep.status_code == 200
        batch = prep.json()
        assert batch["manifest"]["total_tokens"] == done_job["contributor_reward_mch"]
        assert batch["manifest"]["recipients"][0]["wallet_address"] == worker_wallet

        conf = await client.post(
            f"/v1/economy/payouts/{batch['batch_id']}/confirm",
            json={"tx_hash": "0x" + "ab" * 32},
            headers=op_headers,
        )
        assert conf.status_code == 200
        assert conf.json()["status"] == "confirmed"

        # Verify node pending swept to settled
        nodes = (await client.get("/v1/nodes")).json()["nodes"]
        alice = next(n for n in nodes if n["node_id"] == "alice-rtx4090")
        assert alice["pending_mch"] == 0.0
        assert alice["settled_mch"] == done_job["contributor_reward_mch"]

        # 7. Negative control: revoking node token blocks further heartbeats & claims
        rev = await client.post("/v1/nodes/alice-rtx4090/revoke", headers=op_headers)
        assert rev.status_code == 200
        hb_after_rev = await client.post(
            "/v1/nodes/alice-rtx4090/claim",
            headers={"Authorization": f"Bearer {worker.node_token}"},
        )
        assert hb_after_rev.status_code == 401


@pytest.mark.asyncio
async def test_failure_auto_refund_insufficient_credits_forged_artifact_and_allowlist(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path, enable_local_worker=False, enforce_plugin_allowlist=True, starter_credits=5.0)
    app = create_hub_app(cfg, enable_background_loops=False)
    hub: HubManager = app.state.hub
    hub.attach_loop(asyncio.get_running_loop())

    transport = httpx.ASGITransport(app=app)
    op_headers = {"Authorization": f"Bearer {hub.operator_token}"}

    async with httpx.AsyncClient(base_url="http://test-hub", transport=transport) as client:
        # Enroll a rogue worker with tampered plugin sha256 -> allowlist blocks eligibility
        jc_bad = (await client.post("/v1/nodes/join-codes", headers=op_headers)).json()["join_code"]
        await client.post(
            "/v1/nodes/join",
            json={
                "join_code": jc_bad,
                "node_id": "tampered-node",
                "transport": "pull",
                "capabilities": ["cpu", "pillow"],
                "installed_plugins": [{"id": "echo-canvas", "version": "0.1.0", "sha256": "0" * 64}],
            },
        )
        cat_tampered = (await client.get("/v1/catalog")).json()
        echo_m = next(m for m in cat_tampered["models"] if m["id"] == "echo_txt2img")
        assert "tampered-node" not in echo_m["eligible_hosts"]

        # Enroll legitimate pull worker
        jc_ok = (await client.post("/v1/nodes/join-codes", headers=op_headers)).json()["join_code"]
        worker = WorkerAgent(
            hub_url="http://test-hub",
            plugins_dir=PLUGINS_DIR,
            data_dir=tmp_path / "w_legit",
            node_id="legit-node",
            transport="pull",
            wallet_address="0xBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB",
            http_transport=transport,
        )
        await worker.enroll(jc_ok)

        reg = await client.post("/v1/users/register", json={"username": "low_balance_user"})
        utok = reg.json()["api_token"]
        uheaders = {"Authorization": f"Bearer {utok}"}

        # Submit one job (costs ~2.29 cr out of 5.0)
        jr = await client.post(
            "/v1/jobs",
            headers=uheaders,
            data={"model_id": "echo_txt2img", "params_json": json.dumps({"prompt": "test refund", "width": 512, "height": 512})},
        )
        assert jr.status_code == 200
        jid = jr.json()["job"]["job_id"]

        # Claim it, attempt forged PNG upload -> 400, then report failure -> 100% refund + reputation penalty
        wheaders = {"Authorization": f"Bearer {worker.node_token}"}
        claimed = (await client.post("/v1/nodes/legit-node/claim", params={"wait": 0.5}, headers=wheaders)).json()["job"]
        assert claimed["job_id"] == jid

        forged = await client.put(
            f"/v1/jobs/{jid}/artifacts/spoof.png",
            content=b"not a png at all",
            headers=wheaders,
        )
        assert forged.status_code == 400

        fail_r = await client.post(f"/v1/jobs/{jid}/fail", json={"error": "simulated OOM"}, headers=wheaders)
        assert fail_r.status_code == 200
        assert fail_r.json()["job"]["escrow_status"] == "refunded"

        # Balance fully restored to 5.0!
        me = (await client.get("/v1/users/me", headers=uheaders)).json()["user"]
        assert me["credits_balance"] == 5.0

        # Reputation dropped from 100.0 -> 95.0
        n_legit = next(n for n in (await client.get("/v1/nodes")).json()["nodes"] if n["node_id"] == "legit-node")
        assert n_legit["reputation_score"] == 95.0

        # Exhaust credits via 3 jobs -> 3rd returns 402 Payment Required
        r1 = await client.post("/v1/jobs", headers=uheaders, data={"model_id": "echo_cinema_frame", "params_json": json.dumps({"prompt": "a"})})
        assert r1.status_code == 200
        r2 = await client.post("/v1/jobs", headers=uheaders, data={"model_id": "echo_cinema_frame", "params_json": json.dumps({"prompt": "b"})})
        assert r2.status_code == 402


@pytest.mark.asyncio
async def test_lan_push_transport_compare_pipeline_lora_and_mcp(tmp_path: Path) -> None:
    # 1. Start a push worker FastAPI app in-process
    cfg = _make_config(tmp_path, enable_local_worker=False, starter_credits=200.0)
    push_worker_holder: dict[str, WorkerAgent] = {}

    # Create hub first, then wire push worker's ASGI transport into HubManager
    hub = HubManager(cfg, enable_background_loops=False)
    app = create_hub_app(cfg, manager=hub, enable_background_loops=False)
    hub.attach_loop(asyncio.get_running_loop())
    hub_transport = httpx.ASGITransport(app=app)
    op_headers = {"Authorization": f"Bearer {hub.operator_token}"}

    async with httpx.AsyncClient(base_url="http://test-hub", transport=hub_transport) as client:
        jc = (await client.post("/v1/nodes/join-codes", headers=op_headers)).json()["join_code"]
        push_worker = WorkerAgent(
            hub_url="http://test-hub",
            plugins_dir=PLUGINS_DIR,
            data_dir=tmp_path / "worker_push",
            node_id="lan-push-node",
            transport="push",
            push_advertise_url="http://lan-push-node:7861",
            wallet_address="0xCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCC",
            http_transport=hub_transport,
        )
        push_worker_holder["w"] = push_worker
        await push_worker.enroll(jc)
        push_app = push_worker.build_push_app(enable_heartbeat=False)
        hub._push_http_transport = httpx.ASGITransport(app=push_app)

        # Dispatch 3-step cross-node pipeline (echo_cinema_frame -> rembg_remove_bg -> realesrgan_upscale)
        pipe_res = await client.post(
            "/v1/pipelines",
            json={
                "name": "Cyberpunk Cutout 2x",
                "steps": [
                    {"task_id": "echo_cinema_frame", "params": {"prompt": "neon mecha", "width": 512, "height": 512}},
                    {"task_id": "rembg_remove_bg", "params": {}},
                    {"task_id": "realesrgan_upscale", "params": {"scale": 2}},
                ],
            },
        )
        assert pipe_res.status_code == 200
        pipe_id = pipe_res.json()["pipeline_id"]

        # Wait up to 15s for all 3 push steps to complete
        completed_steps: list[dict] = []
        for _ in range(60):
            jobs = (await client.get("/v1/jobs", params={"limit": 20})).json()["jobs"]
            pjobs = [j for j in jobs if j["pipeline_id"] == pipe_id]
            completed_steps = [j for j in pjobs if j["status"] == "completed"]
            if len(completed_steps) == 3:
                break
            await asyncio.sleep(0.25)
        assert len(completed_steps) == 3
        assert all(j["escrow_status"] == "settled" for j in completed_steps)

        # Side-by-side A/B compare
        cmp_res = await client.post(
            "/v1/compare",
            data={
                "model_ids_json": json.dumps(["echo_txt2img", "echo_cinema_frame"]),
                "params_json": json.dumps({"prompt": "ab compare check", "width": 512, "height": 512}),
            },
        )
        assert cmp_res.status_code == 200
        assert len(cmp_res.json()["jobs"]) == 2

        # Character ID creation + Zero-Trust LoRA upload (rejects .ckpt, accepts .safetensors)
        ch_res = await client.post(
            "/v1/characters",
            json={"name": "Nova", "trigger_token": "nova_v1", "style_notes": "silver bob, cyan jacket"},
        )
        assert ch_res.status_code == 200

        bad_lora = await client.post(
            "/v1/loras/upload",
            files={"file": ("evil.ckpt", b"pickle", "application/octet-stream")},
        )
        assert bad_lora.status_code == 400

        hdr = json.dumps({"w": {"dtype": "F16", "shape": [2], "data_offsets": [0, 4]}}).encode("utf-8")
        good_st = struct.pack("<Q", len(hdr)) + hdr + b"\x00" * 4
        ok_lora = await client.post(
            "/v1/loras/upload",
            data={"display_name": "Cyber Style", "trigger_token": "cyber_style"},
            files={"file": ("cyber_style.safetensors", good_st, "application/octet-stream")},
        )
        assert ok_lora.status_code == 200
        assert ok_lora.json()["audit"]["tensor_count"] == 1

    # Verify MCP JSON-RPC protocol handlers
    init_resp = handle_rpc_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, hub_url="http://test-hub", token="")
    assert init_resp is not None and init_resp["result"]["serverInfo"]["name"] == "open-studio-harness"
    tools_resp = handle_rpc_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, hub_url="http://test-hub", token="")
    assert tools_resp is not None
    tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
    assert {"studio_list_nodes", "studio_list_models", "studio_run_task", "studio_economy_summary"}.issubset(tool_names)


@pytest.mark.asyncio
async def test_blender_cycles_plugin_live_if_installed(tmp_path: Path) -> None:
    blender_bin, _ = resolve_blender_bin()
    if not blender_bin:
        pytest.skip("Blender not installed on this test host")

    cfg = _make_config(tmp_path, enable_local_worker=True, starter_credits=100.0)
    app = create_hub_app(cfg, enable_background_loops=False)
    hub: HubManager = app.state.hub
    hub.attach_loop(asyncio.get_running_loop())
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(base_url="http://test-hub", transport=transport) as client:
        jr = await client.post(
            "/v1/jobs",
            data={
                "model_id": "blender_cycles_render",
                "params_json": json.dumps({"width": 320, "height": 180, "samples": 8, "transparent_bg": True}),
            },
        )
        assert jr.status_code == 200
        jid = jr.json()["job"]["job_id"]

        final_job = None
        for _ in range(120):
            final_job = (await client.get(f"/v1/jobs/{jid}")).json()["job"]
            if final_job["status"] in {"completed", "failed"}:
                break
            await asyncio.sleep(0.25)

        assert final_job is not None
        assert final_job["status"] == "completed", f"Blender render failed: {final_job.get('error')}"
        assert final_job["escrow_status"] == "settled"
        img_art = next(a for a in final_job["artifacts"] if a["kind"] == "image")
        art_resp = await client.get(img_art["url"])
        assert art_resp.status_code == 200
        assert art_resp.content.startswith(b"\x89PNG\r\n\x1a\n")
