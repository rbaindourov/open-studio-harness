"""FastAPI Hub Server (`/v1/*` + `/api/*` compatibility) for Open Studio Harness."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..common.cinema import get_cinema_presets
from ..common.config import StudioConfig, load_config
from ..common.safety import (
    ALLOWED_IMAGE_EXTS,
    ALLOWED_MESH_EXTS,
    resolve_jailed_path,
    safe_filename,
)
from ..common.schemas import (
    CharacterIdCreateRequest,
    DepositCreditsRequest,
    NodeHeartbeatPayload,
    NodeJoinRequest,
    PipelineCreateRequest,
    UserRegisterRequest,
)
from .scheduler import HubManager
from .store import InsufficientCreditsError

UI_DIR = Path(__file__).resolve().parent.parent / "ui"


def _extract_bearer(authorization: str | None) -> str:
    raw = str(authorization or "").strip()
    if raw.lower().startswith("bearer "):
        return raw[7:].strip()
    return ""


def create_hub_app(
    config: StudioConfig | None = None,
    *,
    manager: HubManager | None = None,
    enable_background_loops: bool = True,
) -> FastAPI:
    cfg = config or load_config()
    hub = manager or HubManager(cfg, enable_background_loops=enable_background_loops)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        hub.attach_loop(asyncio.get_running_loop())
        try:
            yield
        finally:
            await hub.shutdown()

    app = FastAPI(
        title="Open Studio Harness — AI Cinema, Image & 3D GPU Marketplace Hub",
        version=__version__,
        lifespan=lifespan,
    )
    app.state.hub = hub

    if UI_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(UI_DIR)), name="static")

    # ------------------------------------------------------------------
    # Auth Helpers
    # ------------------------------------------------------------------

    def _require_operator(authorization: str | None) -> dict[str, Any]:
        tok = _extract_bearer(authorization)
        if not tok:
            raise HTTPException(status_code=401, detail="Operator Bearer token required.")
        user = hub.store.authenticate_user(tok)
        if not user or user["role"] != "operator":
            raise HTTPException(status_code=403, detail="Operator privileges required.")
        return user

    def _resolve_user(authorization: str | None) -> dict[str, Any]:
        tok = _extract_bearer(authorization)
        if tok:
            user = hub.store.authenticate_user(tok)
            if not user:
                raise HTTPException(status_code=401, detail="Invalid user API token.")
            return user
        # Frictionless default studio creator for local/interactive browser sessions
        return hub.store.get_user(hub.default_creator["user_id"]) or hub.default_creator

    def _require_node(node_id: str, authorization: str | None) -> dict[str, Any]:
        tok = _extract_bearer(authorization)
        if not tok:
            raise HTTPException(status_code=401, detail="Missing node Bearer token.")
        node = hub.store.authenticate_node(node_id, tok)
        if not node:
            raise HTTPException(status_code=401, detail="Invalid or revoked node Bearer token.")
        return node

    def _require_any_node(authorization: str | None) -> dict[str, Any]:
        tok = _extract_bearer(authorization)
        if not tok:
            raise HTTPException(status_code=401, detail="Missing node Bearer token.")
        node = hub.store.authenticate_any_node(tok)
        if not node:
            raise HTTPException(status_code=401, detail="Invalid or revoked node Bearer token.")
        return node

    # ------------------------------------------------------------------
    # Web UI & Health
    # ------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    async def studio_ui() -> HTMLResponse:
        idx = UI_DIR / "index.html"
        if not idx.is_file():
            return HTMLResponse("<h1>Open Studio Harness UI not installed</h1>", status_code=500)
        return HTMLResponse(idx.read_text(encoding="utf-8"))

    @app.get("/v1/health")
    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        nodes = hub.list_nodes()
        return {
            "ok": True,
            "service": "open-studio-harness",
            "version": __version__,
            "hub_id": hub.config.hub.hub_id,
            "online_nodes": sum(1 for n in nodes if n.get("online")),
            "total_nodes": len(nodes),
            "token_symbol": hub.config.economy.token_symbol,
            "operator_fee_bps": hub.config.economy.operator_fee_bps,
            "timestamp": time.time(),
        }

    @app.get("/v1/studio/bootstrap")
    async def studio_bootstrap(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        user = _resolve_user(authorization)
        return {
            "version": __version__,
            "hub_id": hub.config.hub.hub_id,
            "public_url": hub.config.hub.public_url,
            "user": user,
            "nodes": hub.list_nodes(),
            "catalog": hub.get_catalog(),
            "cinema_presets": get_cinema_presets(),
            "characters": hub.store.list_character_ids(),
            "economy": hub.store.get_economy_summary(),
            "jobs": hub.store.list_jobs(limit=40),
        }

    # ------------------------------------------------------------------
    # Catalog & Cinema Studio Presets
    # ------------------------------------------------------------------

    @app.get("/v1/catalog")
    @app.get("/api/catalog")
    async def catalog() -> dict[str, Any]:
        return hub.get_catalog()

    @app.get("/v1/cinema/presets")
    async def cinema_presets() -> dict[str, Any]:
        return get_cinema_presets()

    # ------------------------------------------------------------------
    # Creator Users, Credits & Character IDs (Soul-ID style)
    # ------------------------------------------------------------------

    @app.post("/v1/users/register")
    async def register_user(req: UserRegisterRequest) -> dict[str, Any]:
        if not hub.config.hub.allow_user_registration:
            raise HTTPException(status_code=403, detail="Public user registration is disabled on this hub.")
        try:
            existing = hub.store.get_user_by_username(req.username)
            if existing:
                raise HTTPException(status_code=409, detail=f"Username {req.username!r} already exists.")
            user, token = hub.store.ensure_user(
                req.username,
                role="creator",
                starter_credits=hub.config.hub.starter_credits,
                wallet_address=req.wallet_address,
            )
            return {"ok": True, "user": user, "api_token": token}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/v1/users/me")
    async def get_me(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return {"user": _resolve_user(authorization)}

    @app.post("/v1/users/me/deposit")
    async def deposit_credits(
        req: DepositCreditsRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        user = _resolve_user(authorization)
        updated = hub.store.deposit_credits(
            user["user_id"],
            req.amount_credits,
            payment_method=req.payment_method,
            external_tx_ref=req.external_tx_ref,
        )
        hub.broadcast({"type": "economy_update", "economy": hub.store.get_economy_summary()})
        return {"ok": True, "user": updated}

    @app.get("/v1/characters")
    async def list_characters() -> dict[str, Any]:
        return {"characters": hub.store.list_character_ids()}

    @app.post("/v1/characters")
    async def create_character(
        req: CharacterIdCreateRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        user = _resolve_user(authorization)
        if not req.name.strip() or not req.trigger_token.strip():
            raise HTTPException(status_code=400, detail="Character name and trigger_token are required.")
        char = hub.store.create_character_id(
            user_id=user["user_id"],
            name=req.name,
            trigger_token=req.trigger_token,
            style_notes=req.style_notes,
            lora_filename=req.lora_filename,
        )
        return {"ok": True, "character": char}

    # ------------------------------------------------------------------
    # GPU Contributor Nodes (Enrollment, Push & Pull Transports)
    # ------------------------------------------------------------------

    @app.get("/v1/nodes")
    @app.get("/api/hosts")
    async def list_nodes() -> dict[str, Any]:
        nodes = hub.list_nodes()
        return {"nodes": nodes, "hosts": nodes}

    @app.post("/v1/nodes/join-codes")
    async def create_join_code(
        payload: dict[str, Any] | None = None,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_operator(authorization)
        body = payload or {}
        code_info = hub.store.create_join_code(
            label=str(body.get("label") or ""),
            allow_community_jobs=bool(body.get("allow_community_jobs", True)),
            ttl_seconds=int(body.get("ttl_seconds") or 3600),
        )
        pub = hub.config.hub.public_url.rstrip("/")
        code = code_info["join_code"]
        return {
            "ok": True,
            **code_info,
            "join_command": f"studio worker join {pub} --code {code} --wallet 0xYOUR_EVM_WALLET",
            "push_command": f"studio worker serve {pub} --code {code} --port 7861 --wallet 0xYOUR_EVM_WALLET",
        }

    @app.post("/v1/nodes/join")
    async def join_node(req: NodeJoinRequest) -> dict[str, Any]:
        try:
            telem = {
                "gpus": [g.model_dump() for g in req.gpus],
                "system": req.system.model_dump(),
                "capabilities": req.capabilities,
                "installed_plugins": [p.model_dump() for p in req.installed_plugins],
                "labels": req.labels,
            }
            node, token = hub.store.redeem_join_code_and_enroll_node(
                join_code=req.join_code,
                node_id=req.node_id,
                display_name=req.display_name,
                transport=req.transport,
                base_url=req.base_url,
                wallet_address=req.wallet_address,
                allow_community_jobs=req.allow_community_jobs,
                telemetry=telem,
            )
            if req.transport == "push":
                hub._push_tokens[node["node_id"]] = token
            hub.broadcast({"type": "host_telemetry", "hosts": hub.list_nodes()})
            hub.broadcast({"type": "catalog_updated", "catalog": hub.get_catalog()})
            return {"ok": True, "node": node, "node_token": token}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/v1/nodes/{node_id}/heartbeat")
    async def node_heartbeat(
        node_id: str,
        req: NodeHeartbeatPayload,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_node(node_id, authorization)
        telem = {
            "gpus": [g.model_dump() for g in req.gpus],
            "system": req.system.model_dump(),
            "capabilities": req.capabilities,
            "installed_plugins": [p.model_dump() for p in req.installed_plugins],
            "installed_loras": req.installed_loras,
            "labels": req.labels,
        }
        updated = hub.store.update_node_heartbeat(
            node_id,
            display_name=req.display_name,
            base_url=req.base_url,
            wallet_address=req.wallet_address,
            active_jobs=req.active_jobs,
            telemetry=telem,
        )
        hub.broadcast({"type": "host_telemetry", "hosts": hub.list_nodes()})
        return {"ok": True, "node": updated}

    @app.post("/v1/nodes/{node_id}/claim")
    async def claim_job(
        node_id: str,
        wait: float = 15.0,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_node(node_id, authorization)
        job = await hub.claim_next_job_for_pull_node(node_id, wait_seconds=wait)
        return {"ok": True, "job": job}

    @app.post("/v1/nodes/{node_id}/revoke")
    async def revoke_node(
        node_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_operator(authorization)
        ok = hub.store.revoke_node(node_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Node not found.")
        hub._push_tokens.pop(node_id, None)
        hub.broadcast({"type": "host_telemetry", "hosts": hub.list_nodes()})
        return {"ok": True, "node_id": node_id, "revoked": True}

    # ------------------------------------------------------------------
    # Jobs, Side-by-Side Compare & Multi-Step Pipelines
    # ------------------------------------------------------------------

    async def _stage_uploads(image: UploadFile | None, mesh: UploadFile | None) -> dict[str, Path]:
        staged: dict[str, Path] = {}
        tmp_dir = hub.data_dir / "_incoming" / uuid.uuid4().hex[:10]
        if image and image.filename:
            clean = safe_filename(image.filename)
            ext = Path(clean).suffix.lower()
            if ext not in ALLOWED_IMAGE_EXTS:
                raise HTTPException(status_code=400, detail=f"Unsupported image extension: {ext}")
            tmp_dir.mkdir(parents=True, exist_ok=True)
            dst = resolve_jailed_path(tmp_dir, clean)
            dst.write_bytes(await image.read())
            staged["image"] = dst
        if mesh and mesh.filename:
            clean = safe_filename(mesh.filename)
            ext = Path(clean).suffix.lower()
            if ext not in ALLOWED_MESH_EXTS:
                raise HTTPException(status_code=400, detail=f"Unsupported 3D mesh extension: {ext}")
            tmp_dir.mkdir(parents=True, exist_ok=True)
            dst = resolve_jailed_path(tmp_dir, clean)
            dst.write_bytes(await mesh.read())
            staged["mesh"] = dst
        return staged

    @app.get("/v1/jobs")
    @app.get("/api/jobs")
    async def list_jobs(limit: int = 50) -> dict[str, Any]:
        return {"jobs": hub.store.list_jobs(limit=max(1, min(limit, 200)))}

    @app.get("/v1/jobs/{job_id}")
    @app.get("/api/jobs/{job_id}")
    async def get_job(job_id: str) -> dict[str, Any]:
        job = hub.store.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        return {"job": job}

    @app.post("/v1/jobs")
    @app.post("/api/jobs")
    async def create_job(
        model_id: str = Form(...),
        host_id: str = Form("auto"),
        privacy: str = Form("community"),
        params_json: str = Form("{}"),
        image: UploadFile | None = File(default=None),
        mesh: UploadFile | None = File(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        user = _resolve_user(authorization)
        try:
            params = json.loads(params_json or "{}")
            if not isinstance(params, dict):
                raise ValueError("params_json must be a JSON object")
            staged = await _stage_uploads(image, mesh)
            job = hub.enqueue_job(
                user_id=user["user_id"],
                task_id=model_id,
                params=params,
                requested_node=host_id,
                privacy=privacy,
                uploaded_files=staged,
            )
            refreshed_user = hub.store.get_user(user["user_id"])
            return {"ok": True, "job": job, "user": refreshed_user}
        except InsufficientCreditsError as exc:
            raise HTTPException(status_code=402, detail=str(exc)) from exc
        except HTTPException:
            raise
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/v1/compare")
    @app.post("/api/compare")
    async def create_compare(
        model_ids_json: str = Form(...),
        host_id: str = Form("auto"),
        privacy: str = Form("community"),
        params_json: str = Form("{}"),
        image: UploadFile | None = File(default=None),
        mesh: UploadFile | None = File(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        user = _resolve_user(authorization)
        try:
            model_ids = json.loads(model_ids_json)
            if not isinstance(model_ids, list) or len(model_ids) < 2 or len(model_ids) > 4:
                raise ValueError("Select between 2 and 4 models for side-by-side comparison.")
            params = json.loads(params_json or "{}")
            staged = await _stage_uploads(image, mesh)
            cmp_id = f"cmp_{int(time.time())}_{uuid.uuid4().hex[:6]}"
            created = [
                hub.enqueue_job(
                    user_id=user["user_id"],
                    task_id=str(mid),
                    params=dict(params),
                    requested_node=host_id,
                    privacy=privacy,
                    uploaded_files=staged,
                    compare_group_id=cmp_id,
                )
                for mid in model_ids
            ]
            return {"ok": True, "compare_group_id": cmp_id, "jobs": created, "user": hub.store.get_user(user["user_id"])}
        except InsufficientCreditsError as exc:
            raise HTTPException(status_code=402, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/v1/pipelines")
    async def create_pipeline(
        req: PipelineCreateRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        user = _resolve_user(authorization)
        try:
            pipe = hub.start_pipeline(
                user_id=user["user_id"],
                name=req.name,
                privacy=req.privacy,
                steps=[s.model_dump() for s in req.steps],
            )
            return {"ok": True, **pipe}
        except InsufficientCreditsError as exc:
            raise HTTPException(status_code=402, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/v1/jobs/{job_id}/cancel")
    @app.post("/api/jobs/{job_id}/cancel")
    async def cancel_job(job_id: str) -> dict[str, Any]:
        job = hub.cancel_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        return {"ok": True, "job": job}

    # ------------------------------------------------------------------
    # Worker Job Lifecycle Callbacks (Pull Transport)
    # ------------------------------------------------------------------

    @app.get("/v1/jobs/{job_id}/inputs/{slot}")
    async def download_job_input(
        job_id: str,
        slot: str,
        authorization: str | None = Header(default=None),
    ) -> FileResponse:
        _require_any_node(authorization)
        job = hub.store.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        fname = (job.get("input_files") or {}).get(slot)
        if not fname:
            raise HTTPException(status_code=404, detail=f"Input slot {slot!r} not found")
        target = resolve_jailed_path(hub.jobs_dir / safe_filename(job_id) / "inputs", fname)
        if not target.is_file():
            raise HTTPException(status_code=404, detail="Input file missing on disk")
        return FileResponse(str(target))

    @app.post("/v1/jobs/{job_id}/events")
    async def post_job_event(
        job_id: str,
        payload: dict[str, Any],
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        node = _require_any_node(authorization)
        job = hub.store.get_job(job_id)
        if not job or job["assigned_node"] != node["node_id"]:
            raise HTTPException(status_code=403, detail="Node does not hold lease for this job.")
        updated = hub.store.update_job_progress(
            job_id,
            stage=payload.get("stage"),
            progress=payload.get("progress"),
            log_line=payload.get("log_line"),
            extend_lease_seconds=hub.config.hub.lease_seconds,
        )
        if payload.get("log_line"):
            hub.broadcast({"type": "job_log", "job_id": job_id, "line": payload["log_line"]})
        if updated:
            hub.broadcast({"type": "job_update", "job": updated})
        return {"ok": True, "job": updated}

    @app.put("/v1/jobs/{job_id}/artifacts/{filename}")
    async def upload_job_artifact(
        job_id: str,
        filename: str,
        request: Request,
        authorization: str | None = Header(default=None),
        x_artifact_kind: str = Header(default=""),
        x_artifact_label: str = Header(default=""),
    ) -> dict[str, Any]:
        node = _require_any_node(authorization)
        job = hub.store.get_job(job_id)
        if not job or job["assigned_node"] != node["node_id"]:
            raise HTTPException(status_code=403, detail="Node does not hold lease for this job.")
        raw = await request.body()
        try:
            art = hub.save_uploaded_artifact(
                job_id=job_id,
                filename=filename,
                raw_bytes=raw,
                kind=x_artifact_kind,
                label=x_artifact_label,
            )
            return {"ok": True, "artifact": art}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/v1/jobs/{job_id}/complete")
    async def complete_job(
        job_id: str,
        payload: dict[str, Any],
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        node = _require_any_node(authorization)
        job = hub.store.get_job(job_id)
        if not job or job["assigned_node"] != node["node_id"]:
            raise HTTPException(status_code=403, detail="Node does not hold lease for this job.")
        artifacts = payload.get("artifacts")
        done = hub.store.complete_job_and_settle_escrow(job_id, node_id=node["node_id"], artifacts=artifacts)
        hub.broadcast({"type": "job_update", "job": done})
        hub.broadcast({"type": "host_telemetry", "hosts": hub.list_nodes()})
        hub.broadcast({"type": "economy_update", "economy": hub.store.get_economy_summary()})
        return {"ok": True, "job": done}

    @app.post("/v1/jobs/{job_id}/fail")
    async def fail_job(
        job_id: str,
        payload: dict[str, Any],
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        node = _require_any_node(authorization)
        job = hub.store.get_job(job_id)
        if not job or job["assigned_node"] != node["node_id"]:
            raise HTTPException(status_code=403, detail="Node does not hold lease for this job.")
        failed = hub.store.fail_job_and_refund(job_id, str(payload.get("error") or "Worker execution failed"))
        if failed:
            hub.broadcast({"type": "job_update", "job": failed})
            hub.broadcast({"type": "host_telemetry", "hosts": hub.list_nodes()})
            hub.broadcast({"type": "economy_update", "economy": hub.store.get_economy_summary()})
        return {"ok": True, "job": failed}

    # ------------------------------------------------------------------
    # Zero-Trust `.safetensors` LoRA Upload
    # ------------------------------------------------------------------

    @app.post("/v1/loras/upload")
    @app.post("/api/loras/upload")
    async def upload_lora(
        file: UploadFile = File(...),
        display_name: str = Form(""),
        best_for: str = Form(""),
        trigger_token: str = Form(""),
    ) -> dict[str, Any]:
        if not file.filename:
            raise HTTPException(status_code=400, detail="Missing filename.")
        raw = await file.read()
        try:
            res = hub.upload_lora(
                filename=file.filename,
                raw_bytes=raw,
                display_name=display_name,
                best_for=best_for,
                trigger_token=trigger_token,
            )
            return {"ok": True, **res, "catalog": hub.get_catalog()}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ------------------------------------------------------------------
    # MECHA (MCH) Marketplace Economy & Operator Payout Batches
    # ------------------------------------------------------------------

    @app.get("/v1/economy/summary")
    async def economy_summary() -> dict[str, Any]:
        return hub.store.get_economy_summary()

    @app.post("/v1/economy/payouts/prepare")
    async def prepare_payout(
        payload: dict[str, Any] | None = None,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_operator(authorization)
        body = payload or {}
        min_tok = body.get("min_tokens")
        try:
            batch = hub.store.prepare_payout_batch(min_tokens=float(min_tok) if min_tok is not None else None)
            hub.broadcast({"type": "economy_update", "economy": hub.store.get_economy_summary()})
            hub.broadcast({"type": "host_telemetry", "hosts": hub.list_nodes()})
            return {"ok": True, **batch}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/v1/economy/payouts/{batch_id}/confirm")
    async def confirm_payout(
        batch_id: str,
        payload: dict[str, Any],
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_operator(authorization)
        try:
            res = hub.store.confirm_payout_batch(batch_id, str(payload.get("tx_hash") or ""))
            hub.broadcast({"type": "economy_update", "economy": hub.store.get_economy_summary()})
            return {"ok": True, **res}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ------------------------------------------------------------------
    # SSE Stream & Safe Artifact Serving
    # ------------------------------------------------------------------

    @app.get("/v1/events")
    @app.get("/api/events")
    async def events() -> StreamingResponse:
        return StreamingResponse(
            hub.subscribe_events(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/artifacts/{job_id}/{filename}")
    async def get_artifact(job_id: str, filename: str) -> FileResponse:
        try:
            base = hub.jobs_dir / safe_filename(job_id) / "outputs"
            target = resolve_jailed_path(base, filename)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not target.is_file():
            raise HTTPException(status_code=404, detail="Artifact not found")
        return FileResponse(str(target))

    return app
