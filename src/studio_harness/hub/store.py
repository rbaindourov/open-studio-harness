"""SQLite WAL state store: users, nodes, join codes, jobs, Character IDs, and MECHA ledger."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from ..common.config import EconomyConfig
from ..common.safety import (
    generate_join_code,
    generate_token,
    hash_secret,
    safe_id,
    validate_evm_address,
    verify_secret,
)
from .economy import build_payout_manifest


class InsufficientCreditsError(ValueError):
    """Raised when a creator lacks credits to escrow a generation job."""


class StudioStore:
    def __init__(self, db_path: Path, economy: EconomyConfig) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.economy = economy
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    role TEXT NOT NULL DEFAULT 'creator',
                    api_token_hash TEXT NOT NULL,
                    wallet_address TEXT NOT NULL DEFAULT '',
                    credits_balance REAL NOT NULL DEFAULT 0.0,
                    total_spent_credits REAL NOT NULL DEFAULT 0.0,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS join_codes (
                    code_id TEXT PRIMARY KEY,
                    code_hash TEXT NOT NULL,
                    code_preview TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    allow_community_jobs INTEGER NOT NULL DEFAULT 1,
                    expires_at REAL NOT NULL,
                    used_by_node_id TEXT,
                    used_at REAL,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS nodes (
                    node_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    transport TEXT NOT NULL,
                    base_url TEXT NOT NULL DEFAULT '',
                    token_hash TEXT NOT NULL,
                    wallet_address TEXT NOT NULL DEFAULT '',
                    allow_community_jobs INTEGER NOT NULL DEFAULT 1,
                    revoked INTEGER NOT NULL DEFAULT 0,
                    active_jobs INTEGER NOT NULL DEFAULT 0,
                    completed_jobs INTEGER NOT NULL DEFAULT 0,
                    failed_jobs INTEGER NOT NULL DEFAULT 0,
                    reputation_score REAL NOT NULL DEFAULT 100.0,
                    pending_mch REAL NOT NULL DEFAULT 0.0,
                    settled_mch REAL NOT NULL DEFAULT 0.0,
                    telemetry_json TEXT NOT NULL DEFAULT '{}',
                    last_seen REAL NOT NULL,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    compare_group_id TEXT,
                    pipeline_id TEXT,
                    pipeline_step INTEGER NOT NULL DEFAULT 0,
                    user_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    plugin_id TEXT NOT NULL,
                    task_kind TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    studio TEXT NOT NULL DEFAULT 'image',
                    privacy TEXT NOT NULL DEFAULT 'community',
                    requested_node TEXT NOT NULL DEFAULT 'auto',
                    assigned_node TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    progress REAL NOT NULL DEFAULT 0.0,
                    prompt TEXT NOT NULL DEFAULT '',
                    compiled_prompt TEXT NOT NULL DEFAULT '',
                    params_json TEXT NOT NULL DEFAULT '{}',
                    input_files_json TEXT NOT NULL DEFAULT '{}',
                    artifacts_json TEXT NOT NULL DEFAULT '[]',
                    logs_json TEXT NOT NULL DEFAULT '[]',
                    error TEXT NOT NULL DEFAULT '',
                    quoted_credits REAL NOT NULL DEFAULT 0.0,
                    operator_fee_mch REAL NOT NULL DEFAULT 0.0,
                    contributor_reward_mch REAL NOT NULL DEFAULT 0.0,
                    escrow_status TEXT NOT NULL DEFAULT 'held',
                    lease_expires_at REAL,
                    attempt INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    started_at REAL,
                    finished_at REAL
                );
                CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, created_at);
                CREATE INDEX IF NOT EXISTS idx_jobs_user ON jobs(user_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_jobs_compare ON jobs(compare_group_id);
                CREATE INDEX IF NOT EXISTS idx_jobs_pipeline ON jobs(pipeline_id, pipeline_step);

                CREATE TABLE IF NOT EXISTS ledger_entries (
                    entry_id TEXT PRIMARY KEY,
                    entry_type TEXT NOT NULL,
                    account_id TEXT NOT NULL,
                    job_id TEXT,
                    batch_id TEXT,
                    delta_credits REAL NOT NULL DEFAULT 0.0,
                    delta_mch REAL NOT NULL DEFAULT 0.0,
                    token_symbol TEXT NOT NULL DEFAULT 'MCH',
                    external_ref TEXT NOT NULL DEFAULT '',
                    memo TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ledger_created ON ledger_entries(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_ledger_account ON ledger_entries(account_id);

                CREATE TABLE IF NOT EXISTS payout_batches (
                    batch_id TEXT PRIMARY KEY,
                    token_symbol TEXT NOT NULL,
                    token_contract TEXT NOT NULL DEFAULT '',
                    chain_name TEXT NOT NULL DEFAULT 'Base',
                    chain_id INTEGER NOT NULL DEFAULT 8453,
                    total_mch REAL NOT NULL DEFAULT 0.0,
                    recipient_count INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'prepared',
                    tx_hash TEXT NOT NULL DEFAULT '',
                    items_json TEXT NOT NULL DEFAULT '{}',
                    batch_sha256 TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    settled_at REAL
                );

                CREATE TABLE IF NOT EXISTS character_ids (
                    char_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    trigger_token TEXT NOT NULL,
                    style_notes TEXT NOT NULL DEFAULT '',
                    lora_filename TEXT NOT NULL DEFAULT '',
                    reference_images_json TEXT NOT NULL DEFAULT '[]',
                    created_at REAL NOT NULL
                );
                """
            )
            conn.commit()

    # ------------------------------------------------------------------
    # Users & Credits
    # ------------------------------------------------------------------

    def _row_to_user(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "user_id": row["user_id"],
            "username": row["username"],
            "role": row["role"],
            "wallet_address": row["wallet_address"],
            "credits_balance": round(float(row["credits_balance"]), 4),
            "total_spent_credits": round(float(row["total_spent_credits"]), 4),
            "created_at": row["created_at"],
        }

    def ensure_user(
        self,
        username: str,
        *,
        role: str = "creator",
        starter_credits: float = 0.0,
        wallet_address: str = "",
        raw_token: str | None = None,
    ) -> tuple[dict[str, Any], str | None]:
        clean_name = safe_id(username, label="username").lower()
        clean_wallet = validate_evm_address(wallet_address, allow_empty=True)
        now = time.time()
        with self._lock, self._connect() as conn:
            existing = conn.execute("SELECT * FROM users WHERE username = ?", (clean_name,)).fetchone()
            if existing:
                return self._row_to_user(existing), None
            user_id = f"usr_{uuid.uuid4().hex[:10]}"
            token = raw_token or generate_token("osh_u")
            conn.execute(
                """
                INSERT INTO users (user_id, username, role, api_token_hash, wallet_address, credits_balance, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (user_id, clean_name, role, hash_secret(token), clean_wallet, float(starter_credits), now),
            )
            if starter_credits > 0:
                conn.execute(
                    """
                    INSERT INTO ledger_entries
                    (entry_id, entry_type, account_id, delta_credits, delta_mch, token_symbol, memo, created_at)
                    VALUES (?, 'deposit', ?, ?, 0.0, ?, 'Starter studio credits', ?)
                    """,
                    (f"led_{uuid.uuid4().hex[:12]}", f"user:{user_id}", float(starter_credits), self.economy.token_symbol, now),
                )
            conn.commit()
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
            return self._row_to_user(row), token

    def authenticate_user(self, raw_token: str) -> dict[str, Any] | None:
        if not raw_token:
            return None
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM users").fetchall()
            for r in rows:
                if verify_secret(raw_token, r["api_token_hash"]):
                    return self._row_to_user(r)
        return None

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
            return self._row_to_user(row) if row else None

    def get_user_by_username(self, username: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username.lower(),)).fetchone()
            return self._row_to_user(row) if row else None

    def list_users(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY created_at ASC").fetchall()
            return [self._row_to_user(r) for r in rows]

    def deposit_credits(
        self,
        user_id: str,
        amount_credits: float,
        *,
        payment_method: str = "fiat_card",
        external_tx_ref: str = "",
    ) -> dict[str, Any]:
        if amount_credits <= 0:
            raise ValueError("Deposit amount must be positive.")
        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if not row:
                raise ValueError(f"User not found: {user_id}")
            new_bal = round(float(row["credits_balance"]) + float(amount_credits), 4)
            conn.execute("UPDATE users SET credits_balance = ? WHERE user_id = ?", (new_bal, user_id))
            conn.execute(
                """
                INSERT INTO ledger_entries
                (entry_id, entry_type, account_id, delta_credits, delta_mch, token_symbol, external_ref, memo, created_at)
                VALUES (?, 'deposit', ?, ?, 0.0, ?, ?, ?, ?)
                """,
                (
                    f"led_{uuid.uuid4().hex[:12]}",
                    f"user:{user_id}",
                    round(float(amount_credits), 4),
                    self.economy.token_symbol,
                    external_tx_ref,
                    f"Credit deposit via {payment_method}",
                    now,
                ),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
            return self._row_to_user(updated)

    # ------------------------------------------------------------------
    # Join Codes & GPU Nodes
    # ------------------------------------------------------------------

    def create_join_code(
        self,
        *,
        label: str = "",
        allow_community_jobs: bool = True,
        ttl_seconds: int = 3600,
    ) -> dict[str, Any]:
        now = time.time()
        raw_code = generate_join_code()
        code_id = f"jc_{uuid.uuid4().hex[:8]}"
        preview = f"{raw_code[:9]}...{raw_code[-4:]}"
        expires_at = now + max(60, int(ttl_seconds))
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO join_codes (code_id, code_hash, code_preview, label, allow_community_jobs, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (code_id, hash_secret(raw_code), preview, label, 1 if allow_community_jobs else 0, expires_at, now),
            )
            conn.commit()
        return {
            "code_id": code_id,
            "join_code": raw_code,
            "label": label,
            "allow_community_jobs": allow_community_jobs,
            "expires_at": expires_at,
        }

    def redeem_join_code_and_enroll_node(
        self,
        *,
        join_code: str,
        node_id: str,
        display_name: str,
        transport: str,
        base_url: str,
        wallet_address: str,
        allow_community_jobs: bool,
        telemetry: dict[str, Any],
    ) -> tuple[dict[str, Any], str]:
        clean_node = safe_id(node_id, label="node_id")
        clean_wallet = validate_evm_address(wallet_address, allow_empty=True)
        now = time.time()
        with self._lock, self._connect() as conn:
            codes = conn.execute(
                "SELECT * FROM join_codes WHERE used_at IS NULL AND expires_at > ?", (now,)
            ).fetchall()
            matched = None
            for c in codes:
                if verify_secret(join_code, c["code_hash"]):
                    matched = c
                    break
            if not matched:
                raise ValueError("Invalid, expired, or already-used join code.")

            node_token = generate_token("osh_n")
            conn.execute(
                "UPDATE join_codes SET used_by_node_id = ?, used_at = ? WHERE code_id = ?",
                (clean_node, now, matched["code_id"]),
            )
            effective_community = 1 if (allow_community_jobs and bool(matched["allow_community_jobs"])) else 0
            conn.execute(
                """
                INSERT INTO nodes
                (node_id, display_name, transport, base_url, token_hash, wallet_address, allow_community_jobs,
                 revoked, active_jobs, telemetry_json, last_seen, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?)
                ON CONFLICT(node_id) DO UPDATE SET
                    display_name = excluded.display_name,
                    transport = excluded.transport,
                    base_url = excluded.base_url,
                    token_hash = excluded.token_hash,
                    wallet_address = CASE WHEN excluded.wallet_address != '' THEN excluded.wallet_address ELSE nodes.wallet_address END,
                    allow_community_jobs = excluded.allow_community_jobs,
                    revoked = 0,
                    telemetry_json = excluded.telemetry_json,
                    last_seen = excluded.last_seen
                """,
                (
                    clean_node,
                    display_name or clean_node,
                    transport,
                    base_url.rstrip("/"),
                    hash_secret(node_token),
                    clean_wallet,
                    effective_community,
                    json.dumps(telemetry),
                    now,
                    now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM nodes WHERE node_id = ?", (clean_node,)).fetchone()
            return self._row_to_node(row, stale_seconds=45.0), node_token

    def upsert_local_hub_node(
        self,
        *,
        node_id: str,
        display_name: str,
        base_url: str,
        wallet_address: str,
        telemetry: dict[str, Any],
        active_jobs: int = 0,
    ) -> dict[str, Any]:
        now = time.time()
        with self._lock, self._connect() as conn:
            existing = conn.execute("SELECT node_id FROM nodes WHERE node_id = ?", (node_id,)).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE nodes
                    SET display_name = ?, base_url = ?, active_jobs = ?, telemetry_json = ?, last_seen = ?, revoked = 0
                    WHERE node_id = ?
                    """,
                    (display_name, base_url.rstrip("/"), active_jobs, json.dumps(telemetry), now, node_id),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO nodes
                    (node_id, display_name, transport, base_url, token_hash, wallet_address,
                     allow_community_jobs, revoked, active_jobs, telemetry_json, last_seen, created_at)
                    VALUES (?, ?, 'local', ?, ?, ?, 1, 0, ?, ?, ?, ?)
                    """,
                    (
                        node_id,
                        display_name,
                        base_url.rstrip("/"),
                        hash_secret(generate_token("osh_local")),
                        validate_evm_address(wallet_address, allow_empty=True),
                        active_jobs,
                        json.dumps(telemetry),
                        now,
                        now,
                    ),
                )
            conn.commit()
            row = conn.execute("SELECT * FROM nodes WHERE node_id = ?", (node_id,)).fetchone()
            return self._row_to_node(row, stale_seconds=45.0)

    def authenticate_node(self, node_id: str, raw_token: str) -> dict[str, Any] | None:
        if not node_id or not raw_token:
            return None
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM nodes WHERE node_id = ? AND revoked = 0", (node_id,)).fetchone()
            if not row:
                return None
            if verify_secret(raw_token, row["token_hash"]):
                return self._row_to_node(row, stale_seconds=45.0)
        return None

    def authenticate_any_node(self, raw_token: str) -> dict[str, Any] | None:
        if not raw_token:
            return None
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM nodes WHERE revoked = 0").fetchall()
            for row in rows:
                if verify_secret(raw_token, row["token_hash"]):
                    return self._row_to_node(row, stale_seconds=45.0)
        return None

    def update_node_heartbeat(
        self,
        node_id: str,
        *,
        display_name: str = "",
        base_url: str = "",
        wallet_address: str = "",
        active_jobs: int = 0,
        telemetry: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = time.time()
        clean_wallet = validate_evm_address(wallet_address, allow_empty=True)
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM nodes WHERE node_id = ?", (node_id,)).fetchone()
            if not row:
                raise ValueError(f"Node not enrolled: {node_id}")
            conn.execute(
                """
                UPDATE nodes
                SET display_name = ?,
                    base_url = ?,
                    wallet_address = ?,
                    active_jobs = ?,
                    telemetry_json = ?,
                    last_seen = ?
                WHERE node_id = ?
                """,
                (
                    display_name or row["display_name"],
                    base_url.rstrip("/") if base_url else row["base_url"],
                    clean_wallet or row["wallet_address"],
                    int(active_jobs),
                    json.dumps(telemetry if telemetry is not None else json.loads(row["telemetry_json"] or "{}")),
                    now,
                    node_id,
                ),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM nodes WHERE node_id = ?", (node_id,)).fetchone()
            return self._row_to_node(updated, stale_seconds=45.0)

    def revoke_node(self, node_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("UPDATE nodes SET revoked = 1 WHERE node_id = ?", (node_id,))
            conn.commit()
            return cur.rowcount > 0

    def _row_to_node(self, row: sqlite3.Row, stale_seconds: float) -> dict[str, Any]:
        telemetry = json.loads(row["telemetry_json"] or "{}")
        gpus = telemetry.get("gpus") or []
        primary_gpu = gpus[0] if gpus else {
            "index": 0,
            "name": "CPU Only",
            "available": False,
            "vram_total_mb": 0,
            "vram_used_mb": 0,
            "vram_free_mb": 0,
            "utilization_pct": 0,
            "temperature_c": None,
        }
        online = (not bool(row["revoked"])) and ((time.time() - float(row["last_seen"])) <= stale_seconds)
        return {
            "node_id": row["node_id"],
            "host_id": row["node_id"],  # legacy /api/hosts compatibility
            "display_name": row["display_name"],
            "transport": row["transport"],
            "role": "hub" if row["transport"] == "local" else "peer",
            "base_url": row["base_url"],
            "wallet_address": row["wallet_address"],
            "allow_community_jobs": bool(row["allow_community_jobs"]),
            "revoked": bool(row["revoked"]),
            "online": online,
            "active_jobs": int(row["active_jobs"]),
            "completed_jobs": int(row["completed_jobs"]),
            "failed_jobs": int(row["failed_jobs"]),
            "reputation_score": round(float(row["reputation_score"]), 2),
            "pending_mch": round(float(row["pending_mch"]), 6),
            "settled_mch": round(float(row["settled_mch"]), 6),
            "gpu": primary_gpu,
            "gpus": gpus,
            "system": telemetry.get("system") or {},
            "capabilities": telemetry.get("capabilities") or [],
            "installed_plugins": telemetry.get("installed_plugins") or [],
            "installed_loras": telemetry.get("installed_loras") or [],
            "labels": telemetry.get("labels") or {},
            "last_seen": row["last_seen"],
        }

    def list_nodes(self, *, stale_seconds: float = 45.0, include_revoked: bool = False) -> list[dict[str, Any]]:
        q = "SELECT * FROM nodes" if include_revoked else "SELECT * FROM nodes WHERE revoked = 0"
        q += " ORDER BY CASE WHEN transport = 'local' THEN 0 ELSE 1 END, node_id ASC"
        with self._lock, self._connect() as conn:
            rows = conn.execute(q).fetchall()
        return [self._row_to_node(r, stale_seconds=stale_seconds) for r in rows]

    def get_node(self, node_id: str, *, stale_seconds: float = 45.0) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM nodes WHERE node_id = ?", (node_id,)).fetchone()
        return self._row_to_node(row, stale_seconds=stale_seconds) if row else None

    # ------------------------------------------------------------------
    # Jobs & Escrow Settlement
    # ------------------------------------------------------------------

    def _row_to_job(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "job_id": row["job_id"],
            "compare_group_id": row["compare_group_id"],
            "pipeline_id": row["pipeline_id"],
            "pipeline_step": int(row["pipeline_step"]),
            "user_id": row["user_id"],
            "task_id": row["task_id"],
            "model_id": row["task_id"],  # legacy compatibility
            "plugin_id": row["plugin_id"],
            "task_kind": row["task_kind"],
            "model_name": row["model_name"],
            "studio": row["studio"],
            "privacy": row["privacy"],
            "requested_node": row["requested_node"],
            "assigned_node": row["assigned_node"],
            "target_host": row["assigned_node"] or row["requested_node"],
            "status": row["status"],
            "stage": row["stage"],
            "progress": float(row["progress"]),
            "prompt": row["prompt"],
            "compiled_prompt": row["compiled_prompt"],
            "params": json.loads(row["params_json"] or "{}"),
            "input_files": json.loads(row["input_files_json"] or "{}"),
            "artifacts": json.loads(row["artifacts_json"] or "[]"),
            "logs": json.loads(row["logs_json"] or "[]"),
            "error": row["error"],
            "quoted_credits": round(float(row["quoted_credits"]), 4),
            "operator_fee_mch": round(float(row["operator_fee_mch"]), 6),
            "contributor_reward_mch": round(float(row["contributor_reward_mch"]), 6),
            "escrow_status": row["escrow_status"],
            "lease_expires_at": row["lease_expires_at"],
            "attempt": int(row["attempt"]),
            "created_at": row["created_at"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
        }

    def create_job_with_escrow(
        self,
        *,
        job_id: str,
        user_id: str,
        task_id: str,
        plugin_id: str,
        task_kind: str,
        model_name: str,
        studio: str,
        privacy: str,
        requested_node: str,
        prompt: str,
        compiled_prompt: str,
        params: dict[str, Any],
        input_files: dict[str, str],
        quoted_credits: float,
        operator_fee_mch: float,
        contributor_reward_mch: float,
        compare_group_id: str | None = None,
        pipeline_id: str | None = None,
        pipeline_step: int = 0,
    ) -> dict[str, Any]:
        now = time.time()
        with self._lock, self._connect() as conn:
            u = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if not u:
                raise ValueError(f"Unknown user: {user_id}")
            bal = float(u["credits_balance"])
            if quoted_credits > 0 and bal < quoted_credits:
                raise InsufficientCreditsError(
                    f"Insufficient credits: need {quoted_credits:.2f}, available {bal:.2f}."
                )
            new_bal = round(bal - quoted_credits, 4)
            new_spent = round(float(u["total_spent_credits"]) + quoted_credits, 4)
            escrow_status = "held" if quoted_credits > 0 else "waived"

            if quoted_credits > 0:
                conn.execute(
                    "UPDATE users SET credits_balance = ?, total_spent_credits = ? WHERE user_id = ?",
                    (new_bal, new_spent, user_id),
                )
                conn.execute(
                    """
                    INSERT INTO ledger_entries
                    (entry_id, entry_type, account_id, job_id, delta_credits, delta_mch, token_symbol, memo, created_at)
                    VALUES (?, 'escrow_hold', ?, ?, ?, 0.0, ?, ?, ?)
                    """,
                    (
                        f"led_{uuid.uuid4().hex[:12]}",
                        f"user:{user_id}",
                        job_id,
                        -round(quoted_credits, 4),
                        self.economy.token_symbol,
                        f"Escrow hold for {task_id}",
                        now,
                    ),
                )

            conn.execute(
                """
                INSERT INTO jobs (
                    job_id, compare_group_id, pipeline_id, pipeline_step, user_id, task_id, plugin_id,
                    task_kind, model_name, studio, privacy, requested_node, assigned_node, status, stage,
                    progress, prompt, compiled_prompt, params_json, input_files_json, quoted_credits,
                    operator_fee_mch, contributor_reward_mch, escrow_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'queued', 'queued', 0.0, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    compare_group_id,
                    pipeline_id,
                    pipeline_step,
                    user_id,
                    task_id,
                    plugin_id,
                    task_kind,
                    model_name,
                    studio,
                    privacy,
                    requested_node,
                    prompt,
                    compiled_prompt,
                    json.dumps(params),
                    json.dumps(input_files),
                    quoted_credits,
                    operator_fee_mch,
                    contributor_reward_mch,
                    escrow_status,
                    now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            return self._row_to_job(row)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        return self._row_to_job(row) if row else None

    def list_jobs(self, *, limit: int = 50, user_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if user_id:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
                    (user_id, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (int(limit),)
                ).fetchall()
        return [self._row_to_job(r) for r in rows]

    def lease_next_job_for_node(
        self,
        *,
        node_id: str,
        eligible_task_ids: set[str],
        lease_seconds: float,
        node_allows_community: bool,
        is_operator_node: bool,
    ) -> dict[str, Any] | None:
        """Atomically claim the oldest queued job compatible with `node_id`."""
        if not eligible_task_ids:
            return None
        now = time.time()
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE status = 'queued' ORDER BY created_at ASC LIMIT 50"
            ).fetchall()
            for r in rows:
                if r["task_id"] not in eligible_task_ids:
                    continue
                req_node = str(r["requested_node"] or "auto")
                if req_node != "auto" and req_node != node_id:
                    continue
                privacy = str(r["privacy"] or "community")
                if privacy == "operator" and not is_operator_node:
                    continue
                if privacy == "private" and req_node != node_id:
                    continue
                if privacy == "community" and not node_allows_community and not is_operator_node:
                    continue

                cur = conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'leased',
                        stage = 'leased',
                        assigned_node = ?,
                        lease_expires_at = ?,
                        attempt = attempt + 1,
                        started_at = COALESCE(started_at, ?)
                    WHERE job_id = ? AND status = 'queued'
                    """,
                    (node_id, now + lease_seconds, now, r["job_id"]),
                )
                if cur.rowcount == 1:
                    conn.commit()
                    claimed = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (r["job_id"],)).fetchone()
                    return self._row_to_job(claimed)
        return None

    def assign_job_direct(self, job_id: str, node_id: str, lease_seconds: float) -> dict[str, Any] | None:
        now = time.time()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE jobs
                SET status = 'running',
                    stage = 'dispatched',
                    assigned_node = ?,
                    lease_expires_at = ?,
                    attempt = attempt + 1,
                    started_at = COALESCE(started_at, ?)
                WHERE job_id = ? AND status = 'queued'
                """,
                (node_id, now + lease_seconds, now, job_id),
            )
            conn.commit()
            if cur.rowcount != 1:
                return None
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            return self._row_to_job(row)

    def requeue_expired_leases(self, max_attempts: int = 3) -> list[dict[str, Any]]:
        now = time.time()
        requeued: list[dict[str, Any]] = []
        with self._lock, self._connect() as conn:
            expired = conn.execute(
                """
                SELECT * FROM jobs
                WHERE status IN ('leased', 'running') AND lease_expires_at IS NOT NULL AND lease_expires_at < ?
                """,
                (now,),
            ).fetchall()
            for r in expired:
                if int(r["attempt"]) >= max_attempts:
                    # Refund after max lease retries
                    self._refund_in_tx(conn, r, "Worker lease expired after max retries", now)
                else:
                    conn.execute(
                        """
                        UPDATE jobs
                        SET status = 'queued', stage = 'requeued', assigned_node = '', lease_expires_at = NULL
                        WHERE job_id = ?
                        """,
                        (r["job_id"],),
                    )
                updated = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (r["job_id"],)).fetchone()
                if updated:
                    requeued.append(self._row_to_job(updated))
            conn.commit()
        return requeued

    def update_job_progress(
        self,
        job_id: str,
        *,
        stage: str | None = None,
        progress: float | None = None,
        log_line: str | None = None,
        extend_lease_seconds: float | None = None,
    ) -> dict[str, Any] | None:
        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if not row:
                return None
            logs = json.loads(row["logs_json"] or "[]")
            if log_line:
                logs.append(str(log_line)[:600])
                logs = logs[-250:]
            next_status = "running" if row["status"] == "leased" else row["status"]
            next_stage = stage if stage is not None else row["stage"]
            next_prog = max(0.0, min(1.0, float(progress))) if progress is not None else float(row["progress"])
            next_lease = (now + extend_lease_seconds) if extend_lease_seconds else row["lease_expires_at"]
            conn.execute(
                """
                UPDATE jobs
                SET status = ?, stage = ?, progress = ?, logs_json = ?, lease_expires_at = ?
                WHERE job_id = ?
                """,
                (next_status, next_stage, next_prog, json.dumps(logs), next_lease, job_id),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            return self._row_to_job(updated)

    def record_job_artifact(self, job_id: str, artifact: dict[str, Any]) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT artifacts_json FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if not row:
                return None
            artifacts = json.loads(row["artifacts_json"] or "[]")
            # Deduplicate by filename
            artifacts = [a for a in artifacts if a.get("filename") != artifact.get("filename")]
            artifacts.append(artifact)
            conn.execute("UPDATE jobs SET artifacts_json = ? WHERE job_id = ?", (json.dumps(artifacts), job_id))
            conn.commit()
            updated = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            return self._row_to_job(updated)

    def complete_job_and_settle_escrow(
        self,
        job_id: str,
        *,
        node_id: str,
        artifacts: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Atomically complete a job, credit operator fee + contributor MECHA reward, and boost reputation."""
        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if not row:
                raise ValueError(f"Job not found: {job_id}")
            if row["status"] in {"completed", "cancelled"}:
                return self._row_to_job(row)

            final_artifacts = artifacts if artifacts is not None else json.loads(row["artifacts_json"] or "[]")
            op_fee = round(float(row["operator_fee_mch"]), 6)
            contrib_mch = round(float(row["contributor_reward_mch"]), 6)
            escrow_status = row["escrow_status"]
            next_escrow = escrow_status

            if escrow_status == "held":
                next_escrow = "settled"
                if op_fee > 0:
                    conn.execute(
                        """
                        INSERT INTO ledger_entries
                        (entry_id, entry_type, account_id, job_id, delta_credits, delta_mch, token_symbol, memo, created_at)
                        VALUES (?, 'operator_fee', 'operator:treasury', ?, 0.0, ?, ?, ?, ?)
                        """,
                        (
                            f"led_{uuid.uuid4().hex[:12]}",
                            job_id,
                            op_fee,
                            self.economy.token_symbol,
                            f"Hub operator fee ({self.economy.operator_fee_bps} bps) on {row['task_id']}",
                            now,
                        ),
                    )
                if contrib_mch > 0:
                    conn.execute(
                        """
                        INSERT INTO ledger_entries
                        (entry_id, entry_type, account_id, job_id, delta_credits, delta_mch, token_symbol, memo, created_at)
                        VALUES (?, 'contributor_reward', ?, ?, 0.0, ?, ?, ?, ?)
                        """,
                        (
                            f"led_{uuid.uuid4().hex[:12]}",
                            f"node:{node_id}",
                            job_id,
                            contrib_mch,
                            self.economy.token_symbol,
                            f"GPU contributor reward for {row['task_id']}",
                            now,
                        ),
                    )
                    conn.execute(
                        """
                        UPDATE nodes
                        SET pending_mch = ROUND(pending_mch + ?, 6),
                            completed_jobs = completed_jobs + 1,
                            reputation_score = MIN(100.0, reputation_score + 0.5)
                        WHERE node_id = ?
                        """,
                        (contrib_mch, node_id),
                    )
            else:
                conn.execute(
                    """
                    UPDATE nodes
                    SET completed_jobs = completed_jobs + 1,
                        reputation_score = MIN(100.0, reputation_score + 0.5)
                    WHERE node_id = ?
                    """,
                    (node_id,),
                )

            conn.execute(
                """
                UPDATE jobs
                SET status = 'completed',
                    stage = 'done',
                    progress = 1.0,
                    assigned_node = ?,
                    artifacts_json = ?,
                    escrow_status = ?,
                    lease_expires_at = NULL,
                    finished_at = ?
                WHERE job_id = ?
                """,
                (node_id, json.dumps(final_artifacts), next_escrow, now, job_id),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            return self._row_to_job(updated)

    def _refund_in_tx(
        self,
        conn: sqlite3.Connection,
        row: sqlite3.Row,
        error_msg: str,
        now: float,
        *,
        status: str = "failed",
        penalize_node: bool = True,
    ) -> None:
        escrow_status = row["escrow_status"]
        quoted = round(float(row["quoted_credits"]), 4)
        next_escrow = escrow_status

        if escrow_status == "held" and quoted > 0:
            next_escrow = "refunded"
            conn.execute(
                """
                UPDATE users
                SET credits_balance = ROUND(credits_balance + ?, 4),
                    total_spent_credits = MAX(0.0, ROUND(total_spent_credits - ?, 4))
                WHERE user_id = ?
                """,
                (quoted, quoted, row["user_id"]),
            )
            conn.execute(
                """
                INSERT INTO ledger_entries
                (entry_id, entry_type, account_id, job_id, delta_credits, delta_mch, token_symbol, memo, created_at)
                VALUES (?, 'refund', ?, ?, ?, 0.0, ?, ?, ?)
                """,
                (
                    f"led_{uuid.uuid4().hex[:12]}",
                    f"user:{row['user_id']}",
                    row["job_id"],
                    quoted,
                    self.economy.token_symbol,
                    f"Automatic escrow refund ({status}): {error_msg[:120]}",
                    now,
                ),
            )

        if penalize_node and row["assigned_node"]:
            conn.execute(
                """
                UPDATE nodes
                SET failed_jobs = failed_jobs + 1,
                    reputation_score = MAX(0.0, reputation_score - 5.0)
                WHERE node_id = ?
                """,
                (row["assigned_node"],),
            )

        conn.execute(
            """
            UPDATE jobs
            SET status = ?, stage = ?, error = ?, escrow_status = ?, lease_expires_at = NULL, finished_at = ?
            WHERE job_id = ?
            """,
            (status, status, error_msg[:1000], next_escrow, now, row["job_id"]),
        )

    def fail_job_and_refund(self, job_id: str, error_msg: str, *, penalize_node: bool = True) -> dict[str, Any] | None:
        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if not row:
                return None
            if row["status"] in {"completed", "failed", "cancelled"}:
                return self._row_to_job(row)
            self._refund_in_tx(conn, row, error_msg, now, status="failed", penalize_node=penalize_node)
            conn.commit()
            updated = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            return self._row_to_job(updated)

    def cancel_job_and_refund(self, job_id: str) -> dict[str, Any] | None:
        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if not row:
                return None
            if row["status"] in {"completed", "failed", "cancelled"}:
                return self._row_to_job(row)
            self._refund_in_tx(conn, row, "Cancelled by user", now, status="cancelled", penalize_node=False)
            conn.commit()
            updated = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            return self._row_to_job(updated)

    # ------------------------------------------------------------------
    # Economy Summary & MECHA Payout Batches
    # ------------------------------------------------------------------

    def get_economy_summary(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            op_row = conn.execute(
                "SELECT COALESCE(SUM(delta_mch), 0.0) AS total FROM ledger_entries WHERE entry_type = 'operator_fee'"
            ).fetchone()
            contrib_row = conn.execute(
                "SELECT COALESCE(SUM(delta_mch), 0.0) AS total FROM ledger_entries WHERE entry_type = 'contributor_reward'"
            ).fetchone()
            pending_row = conn.execute(
                "SELECT COALESCE(SUM(pending_mch), 0.0) AS pending, COALESCE(SUM(settled_mch), 0.0) AS settled FROM nodes"
            ).fetchone()
            escrow_row = conn.execute(
                "SELECT COALESCE(SUM(quoted_credits), 0.0) AS held FROM jobs WHERE escrow_status = 'held'"
            ).fetchone()
            entries = conn.execute(
                "SELECT * FROM ledger_entries ORDER BY created_at DESC LIMIT 30"
            ).fetchall()
            batches = conn.execute(
                "SELECT * FROM payout_batches ORDER BY created_at DESC LIMIT 20"
            ).fetchall()

        return {
            "token": {
                "name": self.economy.token_name,
                "symbol": self.economy.token_symbol,
                "decimals": self.economy.token_decimals,
                "credits_per_token": self.economy.credits_per_token,
                "operator_fee_bps": self.economy.operator_fee_bps,
                "operator_fee_pct": round(self.economy.operator_fee_bps / 100.0, 2),
                "contributor_share_pct": round((10_000 - self.economy.operator_fee_bps) / 100.0, 2),
                "chain_name": self.economy.chain_name,
                "chain_id": self.economy.chain_id,
                "token_contract": self.economy.token_contract,
                "operator_treasury_wallet": self.economy.operator_treasury_wallet,
                "min_payout_tokens": self.economy.min_payout_tokens,
            },
            "totals": {
                "operator_treasury_mch": round(float(op_row["total"]), 6),
                "total_contributor_earned_mch": round(float(contrib_row["total"]), 6),
                "pending_contributor_mch": round(float(pending_row["pending"]), 6),
                "settled_contributor_mch": round(float(pending_row["settled"]), 6),
                "active_escrow_credits": round(float(escrow_row["held"]), 4),
            },
            "recent_ledger": [dict(e) for e in entries],
            "payout_batches": [
                {
                    "batch_id": b["batch_id"],
                    "token_symbol": b["token_symbol"],
                    "total_mch": round(float(b["total_mch"]), 6),
                    "recipient_count": int(b["recipient_count"]),
                    "status": b["status"],
                    "tx_hash": b["tx_hash"],
                    "batch_sha256": b["batch_sha256"],
                    "created_at": b["created_at"],
                    "settled_at": b["settled_at"],
                    "manifest": json.loads(b["items_json"] or "{}"),
                }
                for b in batches
            ],
        }

    def prepare_payout_batch(self, *, min_tokens: float | None = None) -> dict[str, Any]:
        threshold = self.economy.min_payout_tokens if min_tokens is None else float(min_tokens)
        now = time.time()
        batch_id = f"pay_{int(now)}_{uuid.uuid4().hex[:6]}"
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT node_id, wallet_address, pending_mch
                FROM nodes
                WHERE wallet_address != '' AND pending_mch >= ?
                ORDER BY node_id ASC
                """,
                (threshold,),
            ).fetchall()
            if not rows:
                raise ValueError(
                    f"No contributor nodes have a bound EVM wallet and pending >= {threshold} {self.economy.token_symbol}."
                )

            recipients = [
                {
                    "node_id": r["node_id"],
                    "wallet_address": r["wallet_address"],
                    "amount_mch": round(float(r["pending_mch"]), 6),
                }
                for r in rows
            ]
            manifest, digest = build_payout_manifest(
                batch_id=batch_id,
                economy=self.economy,
                recipients=recipients,
            )

            for rec in recipients:
                conn.execute(
                    """
                    UPDATE nodes
                    SET pending_mch = MAX(0.0, ROUND(pending_mch - ?, 6)),
                        settled_mch = ROUND(settled_mch + ?, 6)
                    WHERE node_id = ?
                    """,
                    (rec["amount_mch"], rec["amount_mch"], rec["node_id"]),
                )
                conn.execute(
                    """
                    INSERT INTO ledger_entries
                    (entry_id, entry_type, account_id, batch_id, delta_credits, delta_mch, token_symbol, external_ref, memo, created_at)
                    VALUES (?, 'payout_settlement', ?, ?, 0.0, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"led_{uuid.uuid4().hex[:12]}",
                        f"node:{rec['node_id']}",
                        batch_id,
                        -rec["amount_mch"],
                        self.economy.token_symbol,
                        rec["wallet_address"],
                        f"Prepared {self.economy.token_symbol} payout batch {batch_id}",
                        now,
                    ),
                )

            conn.execute(
                """
                INSERT INTO payout_batches
                (batch_id, token_symbol, token_contract, chain_name, chain_id, total_mch,
                 recipient_count, status, items_json, batch_sha256, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'prepared', ?, ?, ?)
                """,
                (
                    batch_id,
                    self.economy.token_symbol,
                    self.economy.token_contract,
                    self.economy.chain_name,
                    self.economy.chain_id,
                    manifest["total_tokens"],
                    manifest["recipient_count"],
                    json.dumps(manifest),
                    digest,
                    now,
                ),
            )
            conn.commit()

        return {
            "batch_id": batch_id,
            "status": "prepared",
            "batch_sha256": digest,
            "manifest": manifest,
        }

    def confirm_payout_batch(self, batch_id: str, tx_hash: str) -> dict[str, Any]:
        clean_tx = str(tx_hash or "").strip()
        if not clean_tx:
            raise ValueError("tx_hash is required to confirm an on-chain payout batch.")
        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM payout_batches WHERE batch_id = ?", (batch_id,)).fetchone()
            if not row:
                raise ValueError(f"Payout batch not found: {batch_id}")
            conn.execute(
                "UPDATE payout_batches SET status = 'confirmed', tx_hash = ?, settled_at = ? WHERE batch_id = ?",
                (clean_tx, now, batch_id),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM payout_batches WHERE batch_id = ?", (batch_id,)).fetchone()
            return {
                "batch_id": updated["batch_id"],
                "status": updated["status"],
                "tx_hash": updated["tx_hash"],
                "settled_at": updated["settled_at"],
                "batch_sha256": updated["batch_sha256"],
            }

    # ------------------------------------------------------------------
    # Character / Style IDs (Higgsfield Soul-ID-style persistence)
    # ------------------------------------------------------------------

    def create_character_id(
        self,
        *,
        user_id: str,
        name: str,
        trigger_token: str,
        style_notes: str = "",
        lora_filename: str = "",
        reference_images: list[str] | None = None,
    ) -> dict[str, Any]:
        char_id = f"char_{uuid.uuid4().hex[:10]}"
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO character_ids
                (char_id, user_id, name, trigger_token, style_notes, lora_filename, reference_images_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    char_id,
                    user_id,
                    name.strip(),
                    trigger_token.strip(),
                    style_notes.strip(),
                    lora_filename.strip(),
                    json.dumps(reference_images or []),
                    now,
                ),
            )
            conn.commit()
        return {
            "char_id": char_id,
            "user_id": user_id,
            "name": name.strip(),
            "trigger_token": trigger_token.strip(),
            "style_notes": style_notes.strip(),
            "lora_filename": lora_filename.strip(),
            "reference_images": reference_images or [],
            "created_at": now,
        }

    def list_character_ids(self, user_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if user_id:
                rows = conn.execute(
                    "SELECT * FROM character_ids WHERE user_id = ? ORDER BY created_at DESC", (user_id,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM character_ids ORDER BY created_at DESC").fetchall()
        return [
            {
                "char_id": r["char_id"],
                "user_id": r["user_id"],
                "name": r["name"],
                "trigger_token": r["trigger_token"],
                "style_notes": r["style_notes"],
                "lora_filename": r["lora_filename"],
                "reference_images": json.loads(r["reference_images_json"] or "[]"),
                "created_at": r["created_at"],
            }
            for r in rows
        ]
