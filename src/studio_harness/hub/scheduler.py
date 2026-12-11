"""Hub Scheduler, Multi-Transport Dispatcher (local / push / pull), Pipelines & SSE Bus."""

from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any, AsyncIterator

import httpx

from ..common.cinema import compile_director_prompt, get_cinema_presets
from ..common.config import StudioConfig
from ..common.manifest import discover_plugins
from ..common.safety import (
    generate_token,
    resolve_jailed_path,
    safe_filename,
    validate_artifact_bytes,
    validate_safetensors_bytes,
)
from ..common.schemas import PluginManifest, TaskSpec
from ..sdk.runner import run_plugin_subprocess
from ..worker.gpu import probe_capabilities
from .economy import quote_task_cost
from .moderation import ModerationHook
from .store import StudioStore


class HubManager:
    def __init__(
        self,
        config: StudioConfig,
        *,
        push_http_transport: httpx.AsyncBaseTransport | None = None,
        enable_background_loops: bool = True,
    ) -> None:
        self.config = config
        self.data_dir = config.hub.resolved_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.jobs_dir = self.data_dir / "jobs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.lora_dir = self.data_dir / "loras"
        self.lora_dir.mkdir(parents=True, exist_ok=True)
        self.plugins_dir = config.hub.resolved_plugins_dir()

        self.store = StudioStore(self.data_dir / "studio_hub.db", config.economy)
        self.moderation = ModerationHook(enabled=config.hub.moderation_enabled)
        self.enable_background_loops = enable_background_loops
        self._push_http_transport = push_http_transport

        # Operator admin token + default local creator account
        self.operator_token = self._ensure_operator_token()
        self.operator_user, _ = self.store.ensure_user(
            "operator",
            role="operator",
            starter_credits=10_000.0,
            wallet_address=config.economy.operator_treasury_wallet,
            raw_token=self.operator_token,
        )
        self.default_creator, self.default_creator_token = self._ensure_default_creator()

        # Runtime node tokens held in memory for push dispatch (node_id -> raw_token)
        self._push_tokens: dict[str, str] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._active_local_jobs = 0

        self._loop: asyncio.AbstractEventLoop | None = None
        self._gpu_sem: asyncio.Semaphore | None = None
        self._cpu_sem: asyncio.Semaphore | None = None
        self._pull_cond: asyncio.Condition | None = None
        self._sse_subs: set[asyncio.Queue[dict[str, Any]]] = set()
        self._bg_task: asyncio.Task[None] | None = None

        if self.config.hub.enable_local_worker:
            self.refresh_local_hub_node()

    def _ensure_operator_token(self) -> str:
        if self.config.hub.operator_admin_token:
            return self.config.hub.operator_admin_token
        token_file = self.data_dir / "operator_token"
        if token_file.is_file():
            existing = token_file.read_text(encoding="utf-8").strip()
            if existing:
                return existing
        tok = generate_token("osh_op")
        token_file.write_text(tok, encoding="utf-8")
        try:
            token_file.chmod(0o600)
        except OSError:
            pass
        return tok

    def _ensure_default_creator(self) -> tuple[dict[str, Any], str]:
        token_file = self.data_dir / "default_creator_token"
        saved = token_file.read_text(encoding="utf-8").strip() if token_file.is_file() else ""
        raw = saved or generate_token("osh_u")
        user, created_tok = self.store.ensure_user(
            "creator",
            role="creator",
            starter_credits=self.config.hub.starter_credits,
            raw_token=raw,
        )
        if created_tok:
            token_file.write_text(created_tok, encoding="utf-8")
            try:
                token_file.chmod(0o600)
            except OSError:
                pass
            return user, created_tok
        return user, saved

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self._gpu_sem = asyncio.Semaphore(1)
        self._cpu_sem = asyncio.Semaphore(2)
        self._pull_cond = asyncio.Condition()
        if self.enable_background_loops and self._bg_task is None:
            self._bg_task = loop.create_task(self._maintenance_loop())

    async def shutdown(self) -> None:
        if self._bg_task:
            self._bg_task.cancel()
            try:
                await self._bg_task
            except asyncio.CancelledError:
                pass
            self._bg_task = None

    async def _maintenance_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(5.0)
                if self.config.hub.enable_local_worker:
                    self.refresh_local_hub_node()
                requeued = self.store.requeue_expired_leases()
                for job in requeued:
                    self.broadcast({"type": "job_update", "job": job})
                if requeued:
                    await self.notify_pull_workers()
                if self._sse_subs:
                    self.broadcast({"type": "host_telemetry", "hosts": self.list_nodes()})
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(5.0)

    def broadcast(self, event: dict[str, Any]) -> None:
        if not self._loop or not self._sse_subs:
            return

        def _put() -> None:
            for q in list(self._sse_subs):
                try:
                    q.put_nowait(event)
                except asyncio.QueueFull:
                    pass

        try:
            self._loop.call_soon_threadsafe(_put)
        except RuntimeError:
            pass

    async def subscribe_events(self) -> AsyncIterator[str]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=200)
        self._sse_subs.add(q)
        try:
            snapshot = {
                "type": "snapshot",
                "hosts": self.list_nodes(),
                "catalog": self.get_catalog(),
                "jobs": self.store.list_jobs(limit=40),
                "economy": self.store.get_economy_summary(),
            }
            yield f"data: {json.dumps(snapshot)}\n\n"
            while True:
                try:
                    evt = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield f"data: {json.dumps(evt)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            self._sse_subs.discard(q)

    async def notify_pull_workers(self) -> None:
        if not self._pull_cond:
            return
        async with self._pull_cond:
            self._pull_cond.notify_all()

    # ------------------------------------------------------------------
    # Plugins, Nodes & Eligibility
    # ------------------------------------------------------------------

    def discover_plugins(self) -> dict[str, PluginManifest]:
        return discover_plugins(self.plugins_dir)

    def find_task(self, task_id: str) -> tuple[PluginManifest, TaskSpec] | None:
        for plugin in self.discover_plugins().values():
            for task in plugin.tasks:
                if task.id == task_id:
                    return plugin, task
        return None

    def refresh_local_hub_node(self) -> dict[str, Any]:
        telem = probe_capabilities(self.plugins_dir, self.lora_dir)
        return self.store.upsert_local_hub_node(
            node_id=self.config.hub.hub_id,
            display_name=f"{self.config.hub.hub_id} (Hub Local)",
            base_url=self.config.hub.public_url,
            wallet_address=self.config.economy.operator_treasury_wallet,
            telemetry=telem,
            active_jobs=self._active_local_jobs,
        )

    def list_nodes(self) -> list[dict[str, Any]]:
        if self.config.hub.enable_local_worker:
            self.refresh_local_hub_node()
        return self.store.list_nodes(stale_seconds=self.config.hub.peer_stale_seconds)

    def _node_satisfies_task(self, node: dict[str, Any], plugin: PluginManifest, task: TaskSpec) -> bool:
        if not node.get("online") or node.get("revoked"):
            return False

        # Verify plugin installation & allowlist digest if enforced
        installed = {p["id"]: p for p in (node.get("installed_plugins") or []) if isinstance(p, dict)}
        pinfo = installed.get(plugin.id)
        if not pinfo:
            return False
        if self.config.hub.enforce_plugin_allowlist:
            expected_sha = self.config.hub.allowlisted_plugins.get(plugin.id) or plugin.manifest_sha256
            if pinfo.get("sha256") != expected_sha:
                return False

        # Capabilities check
        node_caps = set(node.get("capabilities") or [])
        for req_cap in task.requires.capabilities:
            if req_cap not in node_caps:
                return False

        # GPU & VRAM check
        if task.requires.gpu:
            gpus = node.get("gpus") or ([node["gpu"]] if node.get("gpu") else [])
            max_vram = max(
                (int(g.get("vram_total_mb") or 0) for g in gpus if g.get("available")),
                default=0,
            )
            if max_vram < int(task.requires.vram_mb or 0):
                return False
        return True

    def eligible_task_ids_for_node(self, node: dict[str, Any]) -> set[str]:
        ids: set[str] = set()
        for plugin in self.discover_plugins().values():
            for task in plugin.tasks:
                if self._node_satisfies_task(node, plugin, task):
                    ids.add(task.id)
        return ids

    def get_catalog(self) -> dict[str, Any]:
        nodes = self.list_nodes()
        plugins = self.discover_plugins()
        models: list[dict[str, Any]] = []

        for plugin in plugins.values():
            for task in plugin.tasks:
                eligible = [n["node_id"] for n in nodes if self._node_satisfies_task(n, plugin, task)]
                default_params = {inp.name: inp.default for inp in task.inputs if inp.default is not None}
                split = quote_task_cost(task, default_params, self.config.economy)
                reason = ""
                if not eligible:
                    reqs = list(task.requires.capabilities)
                    if task.requires.gpu and task.requires.vram_mb:
                        reqs.append(f"VRAM >= {task.requires.vram_mb} MB")
                    reason = f"No online node satisfies: {', '.join(reqs) or plugin.id}"

                models.append(
                    {
                        "id": task.id,
                        "plugin_id": plugin.id,
                        "plugin_version": plugin.version,
                        "plugin_sha256": plugin.manifest_sha256,
                        "license": plugin.license,
                        "kind": task.kind,
                        "studio": task.studio,
                        "name": task.name,
                        "best_for": task.best_for,
                        "typical_seconds": task.typical_seconds,
                        "requires": task.requires.model_dump(),
                        "pricing": task.pricing.model_dump(),
                        "quote": split.model_dump(),
                        "input_fields": [i.model_dump() for i in task.inputs],
                        "outputs": task.outputs,
                        "available": bool(eligible),
                        "eligible_hosts": eligible,
                        "default_host": eligible[0] if eligible else "",
                        "unavailable_reason": reason,
                    }
                )

        loras = []
        for p in sorted(self.lora_dir.glob("*.safetensors")):
            meta_p = p.with_suffix(".meta.json")
            meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.is_file() else {}
            loras.append({"filename": p.name, "size_mb": round(p.stat().st_size / (1024 * 1024), 2), **meta})

        return {
            "models": models,
            "cinema_presets": get_cinema_presets(),
            "loras": loras,
        }

    # ------------------------------------------------------------------
    # Job Submission, Routing, Pull Claim, Push & Local Execution
    # ------------------------------------------------------------------

    def _pick_auto_node(
        self,
        plugin: PluginManifest,
        task: TaskSpec,
        *,
        requested_node: str,
        privacy: str,
    ) -> dict[str, Any]:
        nodes = self.list_nodes()
        eligible = [n for n in nodes if self._node_satisfies_task(n, plugin, task)]
        if privacy == "operator":
            eligible = [n for n in eligible if n["transport"] == "local"]
        elif privacy == "private":
            eligible = [n for n in eligible if n["node_id"] == requested_node]
        else:
            eligible = [n for n in eligible if n.get("allow_community_jobs") or n["transport"] == "local"]

        if not eligible:
            raise ValueError(f"No online node can run {task.name} ({task.id}) under privacy={privacy!r}.")

        if requested_node and requested_node != "auto":
            for n in eligible:
                if n["node_id"] == requested_node:
                    return n
            raise ValueError(
                f"Node {requested_node!r} is offline or incompatible with {task.id}. "
                f"Eligible nodes: {', '.join(n['node_id'] for n in eligible)}"
            )

        # Prefer community GPU contributors over local hub fallback when available,
        # ranked by active load -> reputation -> free VRAM.
        eligible.sort(
            key=lambda n: (
                int(n.get("active_jobs") or 0),
                0 if n["transport"] in {"pull", "push"} else 1,
                -float(n.get("reputation_score") or 0.0),
                -int((n.get("gpu") or {}).get("vram_free_mb") or 0),
            )
        )
        return eligible[0]

    def enqueue_job(
        self,
        *,
        user_id: str,
        task_id: str,
        params: dict[str, Any],
        requested_node: str = "auto",
        privacy: str = "community",
        uploaded_files: dict[str, Path] | None = None,
        compare_group_id: str | None = None,
        pipeline_id: str | None = None,
        pipeline_step: int = 0,
    ) -> dict[str, Any]:
        found = self.find_task(task_id)
        if not found:
            raise ValueError(f"Unknown model/task id: {task_id!r}")
        plugin, task = found

        # Compile Higgsfield Cinema Studio Director preset + Character ID trigger
        clean_params = dict(params or {})
        raw_prompt = str(clean_params.get("prompt") or "").strip()
        char_trigger = str(clean_params.get("character_trigger") or "")
        char_id = str(clean_params.get("character_id") or "").strip()
        if char_id and not char_trigger:
            for ch in self.store.list_character_ids():
                if ch["char_id"] == char_id:
                    char_trigger = ch["trigger_token"]
                    if ch["style_notes"]:
                        char_trigger = f"{char_trigger}, {ch['style_notes']}"
                    break

        compiled = compile_director_prompt(
            raw_prompt,
            camera_body=str(clean_params.get("camera_body") or "none"),
            lens=str(clean_params.get("lens") or "clean_prime"),
            aperture=str(clean_params.get("aperture") or "f2.8"),
            camera_motion=str(clean_params.get("camera_motion") or "static"),
            lighting_vibe=str(clean_params.get("lighting_vibe") or "auto"),
            character_trigger=char_trigger,
        )
        compiled_prompt = compiled["compiled_prompt"] or raw_prompt
        clean_params["_director"] = compiled["director"]

        # Moderation gate BEFORE escrow or dispatch
        decision = self.moderation.check_prompt(compiled_prompt)
        if not decision.allowed:
            raise ValueError(decision.reason)

        # Verify at least one eligible node exists now
        chosen_node = self._pick_auto_node(plugin, task, requested_node=requested_node, privacy=privacy)

        # Dynamic credit quote + MECHA split
        split = quote_task_cost(task, clean_params, self.config.economy)

        job_id = f"job_{int(time.time())}_{uuid.uuid4().hex[:8]}"
        job_root = self.jobs_dir / job_id
        in_dir = job_root / "inputs"
        out_dir = job_root / "outputs"
        in_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)

        staged_slots: dict[str, str] = {}
        for slot, src_path in (uploaded_files or {}).items():
            if src_path and src_path.is_file():
                clean_fn = safe_filename(src_path.name)
                dst = resolve_jailed_path(in_dir, clean_fn)
                dst.write_bytes(src_path.read_bytes())
                staged_slots[slot] = clean_fn

        job = self.store.create_job_with_escrow(
            job_id=job_id,
            user_id=user_id,
            task_id=task.id,
            plugin_id=plugin.id,
            task_kind=task.kind,
            model_name=task.name,
            studio=task.studio,
            privacy=privacy,
            requested_node=requested_node,
            prompt=raw_prompt,
            compiled_prompt=compiled_prompt,
            params=clean_params,
            input_files=staged_slots,
            quoted_credits=split.total_credits,
            operator_fee_mch=split.operator_fee_tokens,
            contributor_reward_mch=split.contributor_reward_tokens,
            compare_group_id=compare_group_id,
            pipeline_id=pipeline_id,
            pipeline_step=pipeline_step,
        )
        self.broadcast({"type": "job_update", "job": job})

        # Dispatch according to chosen node transport
        if self._loop:
            if chosen_node["transport"] == "local":
                self._loop.create_task(self._execute_local_job(job["job_id"], plugin, task, chosen_node["node_id"]))
            elif chosen_node["transport"] == "push":
                self._loop.create_task(self._execute_push_job(job["job_id"], chosen_node))
            else:
                # Pull workers claim atomically via POST /v1/nodes/{id}/claim
                self._loop.create_task(self.notify_pull_workers())

        return job

    async def claim_next_job_for_pull_node(self, node_id: str, wait_seconds: float = 15.0) -> dict[str, Any] | None:
        node = self.store.get_node(node_id, stale_seconds=self.config.hub.peer_stale_seconds)
        if not node or node.get("revoked"):
            raise ValueError(f"Node not authorized: {node_id}")
        eligible_tasks = self.eligible_task_ids_for_node(node)
        deadline = time.monotonic() + max(0.0, min(wait_seconds, 30.0))

        while True:
            job = self.store.lease_next_job_for_node(
                node_id=node_id,
                eligible_task_ids=eligible_tasks,
                lease_seconds=self.config.hub.lease_seconds,
                node_allows_community=bool(node.get("allow_community_jobs", True)),
                is_operator_node=(node["transport"] == "local"),
            )
            if job:
                self.broadcast({"type": "job_update", "job": job})
                return job
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not self._pull_cond:
                return None
            async with self._pull_cond:
                try:
                    await asyncio.wait_for(self._pull_cond.wait(), timeout=min(remaining, 2.0))
                except asyncio.TimeoutError:
                    pass

    async def _execute_local_job(
        self,
        job_id: str,
        plugin: PluginManifest,
        task: TaskSpec,
        node_id: str,
    ) -> None:
        assigned = self.store.assign_job_direct(job_id, node_id, self.config.hub.lease_seconds)
        if not assigned:
            return
        self.broadcast({"type": "job_update", "job": assigned})

        sem = self._gpu_sem if task.requires.gpu else self._cpu_sem
        if sem is None:
            sem = asyncio.Semaphore(1)
        cancel_evt = threading.Event()
        self._cancel_events[job_id] = cancel_evt

        async with sem:
            self._active_local_jobs += 1
            try:
                job = self.store.get_job(job_id)
                if not job or job["status"] == "cancelled":
                    return
                in_dir = self.jobs_dir / job_id / "inputs"
                out_dir = self.jobs_dir / job_id / "outputs"
                input_paths = {
                    slot: str(resolve_jailed_path(in_dir, fn))
                    for slot, fn in (job.get("input_files") or {}).items()
                }
                payload = {
                    "job_id": job_id,
                    "task_id": task.id,
                    "prompt": job["prompt"],
                    "compiled_prompt": job["compiled_prompt"],
                    "params": job["params"],
                    "director": (job["params"] or {}).get("_director") or {},
                    "input_files": input_paths,
                    "lora_dir": str(self.lora_dir),
                }

                def _on_log(line: str) -> None:
                    upd = self.store.update_job_progress(job_id, log_line=line, extend_lease_seconds=self.config.hub.lease_seconds)
                    if upd:
                        self.broadcast({"type": "job_log", "job_id": job_id, "line": line})

                def _on_prog(val: float, stg: str) -> None:
                    upd = self.store.update_job_progress(job_id, progress=val, stage=stg, extend_lease_seconds=self.config.hub.lease_seconds)
                    if upd:
                        self.broadcast({"type": "job_update", "job": upd})

                loop = asyncio.get_running_loop()
                artifacts = await loop.run_in_executor(
                    None,
                    lambda: run_plugin_subprocess(
                        plugin_dir=Path(plugin.plugin_dir),
                        payload=payload,
                        output_dir=out_dir,
                        on_log=_on_log,
                        on_progress=_on_prog,
                        cancel_event=cancel_evt,
                    ),
                )
                enriched = [
                    {**a, "url": f"/artifacts/{job_id}/{a['filename']}"}
                    for a in artifacts
                ]
                done = self.store.complete_job_and_settle_escrow(job_id, node_id=node_id, artifacts=enriched)
                self.broadcast({"type": "job_update", "job": done})
                self.broadcast({"type": "economy_update", "economy": self.store.get_economy_summary()})
            except Exception as exc:
                failed = self.store.fail_job_and_refund(job_id, str(exc))
                if failed:
                    self.broadcast({"type": "job_update", "job": failed})
                    self.broadcast({"type": "economy_update", "economy": self.store.get_economy_summary()})
            finally:
                self._active_local_jobs = max(0, self._active_local_jobs - 1)
                self._cancel_events.pop(job_id, None)

    async def _execute_push_job(self, job_id: str, node: dict[str, Any]) -> None:
        node_id = node["node_id"]
        assigned = self.store.assign_job_direct(job_id, node_id, self.config.hub.lease_seconds)
        if not assigned:
            return
        self.broadcast({"type": "job_update", "job": assigned})

        token = self._push_tokens.get(node_id, "")
        base_url = str(node.get("base_url") or "").rstrip("/")
        if not base_url:
            failed = self.store.fail_job_and_refund(job_id, f"Push node {node_id} missing base_url.")
            if failed:
                self.broadcast({"type": "job_update", "job": failed})
            return

        headers = {"Authorization": f"Bearer {token}"} if token else {}
        in_dir = self.jobs_dir / job_id / "inputs"
        out_dir = self.jobs_dir / job_id / "outputs"
        out_dir.mkdir(parents=True, exist_ok=True)

        try:
            files_payload: list[tuple[str, tuple[str, bytes, str]]] = []
            for slot, fn in (assigned.get("input_files") or {}).items():
                p = resolve_jailed_path(in_dir, fn)
                files_payload.append((slot, (fn, p.read_bytes(), "application/octet-stream")))

            async with httpx.AsyncClient(
                base_url=base_url,
                timeout=300.0,
                transport=self._push_http_transport,
            ) as client:
                r = await client.post(
                    "/v1/execute",
                    headers=headers,
                    data={"job_json": json.dumps(assigned)},
                    files=files_payload or None,
                )
                r.raise_for_status()
                res = r.json()
                fetched: list[dict[str, Any]] = []
                for art in res.get("artifacts") or []:
                    fname = safe_filename(str(art["filename"]))
                    ar = await client.get(f"/v1/artifacts/{job_id}/{fname}", headers=headers)
                    ar.raise_for_status()
                    audit = validate_artifact_bytes(
                        fname, ar.content, max_bytes=self.config.hub.max_artifact_mb * 1024 * 1024
                    )
                    dst = resolve_jailed_path(out_dir, fname)
                    dst.write_bytes(ar.content)
                    fetched.append(
                        {
                            "filename": audit["filename"],
                            "kind": art.get("kind") or audit["kind"],
                            "label": art.get("label") or audit["filename"],
                            "size_bytes": audit["size_bytes"],
                            "sha256": audit["sha256"],
                            "url": f"/artifacts/{job_id}/{audit['filename']}",
                        }
                    )

            done = self.store.complete_job_and_settle_escrow(job_id, node_id=node_id, artifacts=fetched)
            self.broadcast({"type": "job_update", "job": done})
            self.broadcast({"type": "economy_update", "economy": self.store.get_economy_summary()})
        except Exception as exc:
            failed = self.store.fail_job_and_refund(job_id, f"Push execution error on {node_id}: {exc}")
            if failed:
                self.broadcast({"type": "job_update", "job": failed})
                self.broadcast({"type": "economy_update", "economy": self.store.get_economy_summary()})

    def save_uploaded_artifact(
        self,
        *,
        job_id: str,
        filename: str,
        raw_bytes: bytes,
        kind: str = "",
        label: str = "",
    ) -> dict[str, Any]:
        job = self.store.get_job(job_id)
        if not job:
            raise ValueError(f"Job not found: {job_id}")
        audit = validate_artifact_bytes(
            filename,
            raw_bytes,
            max_bytes=self.config.hub.max_artifact_mb * 1024 * 1024,
        )
        out_dir = self.jobs_dir / safe_filename(job_id) / "outputs"
        out_dir.mkdir(parents=True, exist_ok=True)
        dst = resolve_jailed_path(out_dir, audit["filename"])
        dst.write_bytes(raw_bytes)
        record = {
            "filename": audit["filename"],
            "kind": kind or audit["kind"],
            "label": label or audit["filename"],
            "size_bytes": audit["size_bytes"],
            "sha256": audit["sha256"],
            "url": f"/artifacts/{job_id}/{audit['filename']}",
        }
        self.store.record_job_artifact(job_id, record)
        return record

    def cancel_job(self, job_id: str) -> dict[str, Any] | None:
        evt = self._cancel_events.get(job_id)
        if evt:
            evt.set()
        cancelled = self.store.cancel_job_and_refund(job_id)
        if cancelled:
            self.broadcast({"type": "job_update", "job": cancelled})
            self.broadcast({"type": "economy_update", "economy": self.store.get_economy_summary()})
        return cancelled

    def upload_lora(
        self,
        *,
        filename: str,
        raw_bytes: bytes,
        display_name: str = "",
        best_for: str = "",
        trigger_token: str = "",
    ) -> dict[str, Any]:
        audit = validate_safetensors_bytes(filename, raw_bytes)
        clean_name = audit["filename"]
        dst = resolve_jailed_path(self.lora_dir, clean_name)
        dst.write_bytes(raw_bytes)
        meta = {
            "name": display_name.strip() or Path(clean_name).stem.replace("_", " ").title(),
            "best_for": best_for.strip() or f"Custom Style/Character LoRA ({clean_name})",
            "trigger_token": trigger_token.strip(),
            "tensor_count": audit["tensor_count"],
            "sha256": audit["sha256"],
            "uploaded_at": time.time(),
        }
        dst.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        self.broadcast({"type": "catalog_updated", "catalog": self.get_catalog()})
        return {"filename": clean_name, "audit": audit, "meta": meta}

    def start_pipeline(
        self,
        *,
        user_id: str,
        name: str,
        privacy: str,
        steps: list[dict[str, Any]],
    ) -> dict[str, Any]:
        pipeline_id = f"pipe_{int(time.time())}_{uuid.uuid4().hex[:6]}"
        first = steps[0]
        first_job = self.enqueue_job(
            user_id=user_id,
            task_id=str(first["task_id"]),
            params=dict(first.get("params") or {}),
            requested_node=str(first.get("node_id") or "auto"),
            privacy=privacy,
            pipeline_id=pipeline_id,
            pipeline_step=0,
        )
        if self._loop and len(steps) > 1:
            self._loop.create_task(
                self._drive_pipeline_tail(
                    pipeline_id=pipeline_id,
                    user_id=user_id,
                    privacy=privacy,
                    steps=steps,
                    prev_job_id=first_job["job_id"],
                )
            )
        return {
            "pipeline_id": pipeline_id,
            "name": name,
            "step_count": len(steps),
            "first_job": first_job,
        }

    async def _drive_pipeline_tail(
        self,
        *,
        pipeline_id: str,
        user_id: str,
        privacy: str,
        steps: list[dict[str, Any]],
        prev_job_id: str,
    ) -> None:
        current_prev = prev_job_id
        for idx in range(1, len(steps)):
            # Poll until previous step finishes (max 10 minutes)
            prev_job: dict[str, Any] | None = None
            for _ in range(1200):
                prev_job = self.store.get_job(current_prev)
                if prev_job and prev_job["status"] in {"completed", "failed", "cancelled"}:
                    break
                await asyncio.sleep(0.25)
            if not prev_job or prev_job["status"] != "completed":
                return

            # Pipe primary image output from step idx-1 into step idx
            uploaded: dict[str, Path] = {}
            out_dir = self.jobs_dir / current_prev / "outputs"
            for art in prev_job.get("artifacts") or []:
                if art.get("kind") == "image":
                    uploaded["image"] = resolve_jailed_path(out_dir, art["filename"])
                    break
            step = steps[idx]
            next_job = self.enqueue_job(
                user_id=user_id,
                task_id=str(step["task_id"]),
                params=dict(step.get("params") or {}),
                requested_node=str(step.get("node_id") or "auto"),
                privacy=privacy,
                uploaded_files=uploaded,
                pipeline_id=pipeline_id,
                pipeline_step=idx,
            )
            current_prev = next_job["job_id"]
