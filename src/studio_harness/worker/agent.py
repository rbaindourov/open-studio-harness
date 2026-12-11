"""Worker agent supporting BOTH outbound NAT-friendly `pull` and LAN `push` transports."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse

from ..common.manifest import discover_plugins
from ..common.safety import (
    assert_canonical_host,
    hash_secret,
    resolve_jailed_path,
    safe_filename,
    validate_evm_address,
    validate_safetensors_bytes,
    verify_secret,
)
from ..sdk.runner import run_plugin_subprocess
from .gpu import probe_capabilities


def default_node_id() -> str:
    short = socket.gethostname().split(".")[0].strip().lower() or "worker"
    return assert_canonical_host(f"{short}-node")


class WorkerAgent:
    """Connects a GPU/CPU machine to an Open Studio Harness hub via pull or push transport."""

    def __init__(
        self,
        *,
        hub_url: str,
        plugins_dir: Path,
        data_dir: Path,
        node_id: str | None = None,
        display_name: str = "",
        transport: str = "pull",
        push_advertise_url: str = "",
        wallet_address: str = "",
        allow_community_jobs: bool = True,
        extra_capabilities: list[str] | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.hub_url = hub_url.rstrip("/")
        self.plugins_dir = plugins_dir.expanduser().resolve()
        self.data_dir = data_dir.expanduser().resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.jobs_dir = self.data_dir / "jobs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.lora_dir = self.data_dir / "loras"
        self.lora_dir.mkdir(parents=True, exist_ok=True)
        self.creds_path = self.data_dir / "node_credentials.json"

        self.node_id = assert_canonical_host(node_id or default_node_id())
        self.display_name = display_name or self.node_id
        self.transport = transport
        self.push_advertise_url = push_advertise_url.rstrip("/")
        self.wallet_address = validate_evm_address(wallet_address, allow_empty=True)
        self.allow_community_jobs = allow_community_jobs
        self.extra_capabilities = extra_capabilities or []
        self._http_transport = http_transport

        self.node_token: str = self._load_saved_token()
        self._token_hash: str = hash_secret(self.node_token) if self.node_token else ""
        self._active_jobs = 0
        self._gpu_lock = asyncio.Semaphore(1)
        self._cpu_lock = asyncio.Semaphore(2)
        self._stop_event = asyncio.Event()

    def _load_saved_token(self) -> str:
        if self.creds_path.is_file():
            try:
                data = json.loads(self.creds_path.read_text(encoding="utf-8"))
                if data.get("node_id") == self.node_id and data.get("hub_url") == self.hub_url:
                    return str(data.get("node_token") or "")
            except Exception:
                pass
        return ""

    def _save_token(self, token: str) -> None:
        self.node_token = token
        self._token_hash = hash_secret(token)
        payload = {
            "hub_url": self.hub_url,
            "node_id": self.node_id,
            "node_token": token,
            "wallet_address": self.wallet_address,
        }
        self.creds_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        try:
            self.creds_path.chmod(0o600)
        except OSError:
            pass

    def _client(self, timeout: float = 35.0) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.hub_url,
            timeout=timeout,
            transport=self._http_transport,
        )

    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.node_token}"}

    def build_telemetry(self) -> dict[str, Any]:
        return probe_capabilities(
            self.plugins_dir,
            self.lora_dir,
            extra_capabilities=self.extra_capabilities,
        )

    async def enroll(self, join_code: str) -> dict[str, Any]:
        telem = self.build_telemetry()
        payload = {
            "join_code": join_code.strip(),
            "node_id": self.node_id,
            "display_name": self.display_name,
            "transport": self.transport,
            "base_url": self.push_advertise_url if self.transport == "push" else "",
            "wallet_address": self.wallet_address,
            "allow_community_jobs": self.allow_community_jobs,
            **telem,
        }
        async with self._client(timeout=20.0) as client:
            resp = await client.post("/v1/nodes/join", json=payload)
            resp.raise_for_status()
            data = resp.json()
        self._save_token(str(data["node_token"]))
        return data

    async def send_heartbeat(self) -> dict[str, Any]:
        telem = self.build_telemetry()
        payload = {
            "node_id": self.node_id,
            "display_name": self.display_name,
            "transport": self.transport,
            "base_url": self.push_advertise_url if self.transport == "push" else "",
            "wallet_address": self.wallet_address,
            "allow_community_jobs": self.allow_community_jobs,
            "active_jobs": self._active_jobs,
            **telem,
        }
        async with self._client(timeout=15.0) as client:
            resp = await client.post(
                f"/v1/nodes/{self.node_id}/heartbeat",
                json=payload,
                headers=self._auth_headers(),
            )
            resp.raise_for_status()
            return resp.json()

    async def execute_job_payload(self, job: dict[str, Any], *, upload_to_hub: bool = True) -> list[dict[str, Any]]:
        job_id = str(job["job_id"])
        plugin_id = str(job["plugin_id"])
        task_id = str(job["task_id"])
        plugins = discover_plugins(self.plugins_dir)
        manifest = plugins.get(plugin_id)
        if not manifest:
            raise RuntimeError(f"Plugin {plugin_id!r} not installed on node {self.node_id}")

        task_spec = next((t for t in manifest.tasks if t.id == task_id), manifest.tasks[0])
        lock = self._gpu_lock if task_spec.requires.gpu else self._cpu_lock

        work_dir = self.jobs_dir / safe_filename(job_id)
        in_dir = work_dir / "inputs"
        out_dir = work_dir / "outputs"
        in_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)

        # Download any job input files (for pull mode)
        local_inputs: dict[str, str] = {}
        input_slots = job.get("input_files") or {}
        if upload_to_hub and input_slots:
            async with self._client(timeout=60.0) as client:
                for slot, fname in input_slots.items():
                    clean_fname = safe_filename(str(fname))
                    r = await client.get(
                        f"/v1/jobs/{job_id}/inputs/{slot}",
                        headers=self._auth_headers(),
                    )
                    r.raise_for_status()
                    dst = in_dir / clean_fname
                    dst.write_bytes(r.content)
                    local_inputs[slot] = str(dst.resolve())
        elif not upload_to_hub:
            local_inputs = {k: str(v) for k, v in input_slots.items()}

        async with lock:
            self._active_jobs += 1
            loop = asyncio.get_running_loop()
            pending_events: list[dict[str, Any]] = []

            def _on_log(line: str) -> None:
                pending_events.append({"log_line": line})

            def _on_progress(val: float, stage: str) -> None:
                pending_events.append({"progress": val, "stage": stage})

            try:
                if upload_to_hub:
                    async with self._client(timeout=15.0) as client:
                        await client.post(
                            f"/v1/jobs/{job_id}/events",
                            json={"stage": "running", "progress": 0.05, "log_line": f"Started on node {self.node_id}"},
                            headers=self._auth_headers(),
                        )

                payload = {
                    "job_id": job_id,
                    "task_id": task_id,
                    "prompt": job.get("prompt") or "",
                    "compiled_prompt": job.get("compiled_prompt") or job.get("prompt") or "",
                    "params": job.get("params") or {},
                    "director": (job.get("params") or {}).get("_director") or {},
                    "input_files": local_inputs,
                    "lora_dir": str(self.lora_dir.resolve()),
                }
                cancel_evt = threading.Event()
                artifacts = await loop.run_in_executor(
                    None,
                    lambda: run_plugin_subprocess(
                        plugin_dir=Path(manifest.plugin_dir),
                        payload=payload,
                        output_dir=out_dir,
                        on_log=_on_log,
                        on_progress=_on_progress,
                        cancel_event=cancel_evt,
                    ),
                )

                if upload_to_hub:
                    async with self._client(timeout=120.0) as client:
                        for ev in pending_events[-20:]:
                            await client.post(
                                f"/v1/jobs/{job_id}/events",
                                json=ev,
                                headers=self._auth_headers(),
                            )
                        uploaded: list[dict[str, Any]] = []
                        for art in artifacts:
                            fname = safe_filename(str(art["filename"]))
                            apath = resolve_jailed_path(out_dir, fname)
                            raw = apath.read_bytes()
                            ur = await client.put(
                                f"/v1/jobs/{job_id}/artifacts/{fname}",
                                content=raw,
                                headers={
                                    **self._auth_headers(),
                                    "X-Artifact-Kind": str(art.get("kind") or "image"),
                                    "X-Artifact-Label": str(art.get("label") or fname),
                                },
                            )
                            ur.raise_for_status()
                            uploaded.append(ur.json()["artifact"])

                        cr = await client.post(
                            f"/v1/jobs/{job_id}/complete",
                            json={"node_id": self.node_id, "artifacts": uploaded},
                            headers=self._auth_headers(),
                        )
                        cr.raise_for_status()
                        return uploaded
                return artifacts
            except Exception as exc:
                if upload_to_hub:
                    try:
                        async with self._client(timeout=15.0) as client:
                            await client.post(
                                f"/v1/jobs/{job_id}/fail",
                                json={"node_id": self.node_id, "error": str(exc)},
                                headers=self._auth_headers(),
                            )
                    except Exception:
                        pass
                raise
            finally:
                self._active_jobs = max(0, self._active_jobs - 1)

    async def poll_and_execute_once(self, wait_seconds: float = 5.0) -> dict[str, Any] | None:
        """Pull-transport single claim-and-execute cycle (also used directly in integration tests)."""
        async with self._client(timeout=wait_seconds + 15.0) as client:
            resp = await client.post(
                f"/v1/nodes/{self.node_id}/claim",
                params={"wait": wait_seconds},
                headers=self._auth_headers(),
            )
            resp.raise_for_status()
            data = resp.json()
        job = data.get("job")
        if not job:
            return None
        await self.execute_job_payload(job, upload_to_hub=True)
        return job

    async def run_pull_forever(self, *, heartbeat_seconds: float = 10.0, claim_wait_seconds: float = 15.0) -> None:
        async def _hb_loop() -> None:
            while not self._stop_event.is_set():
                try:
                    await self.send_heartbeat()
                except Exception:
                    pass
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=heartbeat_seconds)
                except asyncio.TimeoutError:
                    pass

        hb_task = asyncio.create_task(_hb_loop())
        try:
            while not self._stop_event.is_set():
                try:
                    await self.poll_and_execute_once(wait_seconds=claim_wait_seconds)
                except asyncio.CancelledError:
                    break
                except Exception:
                    await asyncio.sleep(2.0)
        finally:
            self._stop_event.set()
            hb_task.cancel()
            try:
                await hb_task
            except asyncio.CancelledError:
                pass

    def build_push_app(self, *, enable_heartbeat: bool = True, heartbeat_seconds: float = 10.0) -> FastAPI:
        """Build the LAN push-transport FastAPI worker app (equivalent to legacy :7861 peer)."""

        @asynccontextmanager
        async def lifespan(_app: FastAPI):
            hb_task: asyncio.Task[None] | None = None
            if enable_heartbeat:
                async def _hb() -> None:
                    while True:
                        try:
                            if self.node_token:
                                await self.send_heartbeat()
                        except Exception:
                            pass
                        await asyncio.sleep(heartbeat_seconds)

                hb_task = asyncio.create_task(_hb())
            try:
                yield
            finally:
                if hb_task:
                    hb_task.cancel()
                    try:
                        await hb_task
                    except asyncio.CancelledError:
                        pass

        app = FastAPI(title=f"Open Studio Worker ({self.node_id})", lifespan=lifespan)

        def _check_bearer(authorization: str | None) -> None:
            raw = str(authorization or "").strip()
            if not raw.lower().startswith("bearer "):
                raise HTTPException(status_code=401, detail="Missing Bearer token.")
            provided = raw[7:].strip()
            if not self._token_hash or not verify_secret(provided, self._token_hash):
                raise HTTPException(status_code=401, detail="Invalid node Bearer token.")

        @app.get("/v1/health")
        async def peer_health() -> dict[str, Any]:
            return {"ok": True, "node_id": self.node_id, "transport": "push", **self.build_telemetry()}

        @app.post("/v1/execute")
        async def peer_execute(
            job_json: str = Form(...),
            image: UploadFile | None = File(default=None),
            mesh: UploadFile | None = File(default=None),
            authorization: str | None = Header(default=None),
        ) -> dict[str, Any]:
            _check_bearer(authorization)
            job = json.loads(job_json)
            job_id = safe_filename(str(job["job_id"]))
            in_dir = self.jobs_dir / job_id / "inputs"
            in_dir.mkdir(parents=True, exist_ok=True)
            local_inputs: dict[str, str] = {}
            if image and image.filename:
                dst = resolve_jailed_path(in_dir, image.filename)
                dst.write_bytes(await image.read())
                local_inputs["image"] = str(dst)
            if mesh and mesh.filename:
                dst = resolve_jailed_path(in_dir, mesh.filename)
                dst.write_bytes(await mesh.read())
                local_inputs["mesh"] = str(dst)
            job["input_files"] = local_inputs
            artifacts = await self.execute_job_payload(job, upload_to_hub=False)
            return {"ok": True, "node_id": self.node_id, "artifacts": artifacts}

        @app.get("/v1/artifacts/{job_id}/{filename}")
        async def peer_artifact(
            job_id: str,
            filename: str,
            authorization: str | None = Header(default=None),
        ) -> FileResponse:
            _check_bearer(authorization)
            base = self.jobs_dir / safe_filename(job_id) / "outputs"
            target = resolve_jailed_path(base, filename)
            if not target.is_file():
                raise HTTPException(status_code=404, detail="Artifact not found")
            return FileResponse(str(target))

        @app.post("/v1/loras/sync")
        async def peer_sync_lora(
            file: UploadFile = File(...),
            meta_json: str = Form("{}"),
            authorization: str | None = Header(default=None),
        ) -> dict[str, Any]:
            _check_bearer(authorization)
            if not file.filename:
                raise HTTPException(status_code=400, detail="Missing LoRA filename.")
            raw = await file.read()
            try:
                audit = validate_safetensors_bytes(file.filename, raw)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            dst = resolve_jailed_path(self.lora_dir, audit["filename"])
            dst.write_bytes(raw)
            dst.with_suffix(".meta.json").write_text(meta_json, encoding="utf-8")
            return {"ok": True, "audit": audit}

        return app
