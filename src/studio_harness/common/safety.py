"""Zero-trust security validators: .safetensors, artifact magic bytes, tokens, and path jails."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import struct
from pathlib import Path
from typing import Any

FORBIDDEN_WEIGHT_EXTS = {".ckpt", ".pt", ".pth", ".bin", ".pkl", ".pickle"}
ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
ALLOWED_MESH_EXTS = {".glb", ".gltf", ".blend"}
ALLOWED_ARTIFACT_EXTS = ALLOWED_IMAGE_EXTS | ALLOWED_MESH_EXTS | {".mp4", ".webm", ".json", ".txt"}

_EVM_ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}$")


def safe_slug(text: str, fallback: str = "asset", max_len: int = 48) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "_", str(text or "").lower()).strip("_-")
    return slug[:max_len] or fallback


def safe_id(value: str, label: str = "identifier") -> str:
    clean = str(value or "").strip()
    if not clean or not _SAFE_ID_RE.match(clean) or ".." in clean:
        raise ValueError(f"Invalid {label}: {value!r}")
    return clean


def safe_filename(name: str) -> str:
    raw = str(name or "").strip()
    if not raw or "/" in raw or "\\" in raw or "\x00" in raw or raw in {".", ".."}:
        raise ValueError(f"Invalid filename: {name!r}")
    cleaned = Path(raw).name
    if cleaned != raw or ".." in cleaned:
        raise ValueError(f"Unsafe filename: {name!r}")
    return cleaned


def resolve_jailed_path(base_dir: Path, filename: str) -> Path:
    clean = safe_filename(filename)
    base = base_dir.resolve()
    target = (base / clean).resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise ValueError(f"Path traversal blocked: {filename!r}") from exc
    return target


def assert_canonical_host(host: str, *, allow_loopback: bool = True) -> str:
    """Validate node hostname; reject shell chars and raw non-loopback IPv4 literals."""
    h = str(host or "").strip()
    if not h or any(ch in h for ch in " ;&|$`\n\r\t/\\"):
        raise ValueError(f"Unsafe host identifier: {host!r}")
    parts = h.split(".")
    if len(parts) == 4 and all(p.isdigit() for p in parts):
        if allow_loopback and h == "127.0.0.1":
            return h
        raise ValueError(
            f"Raw IPv4 literal forbidden ({host!r}); use a DNS or .local hostname."
        )
    return h


def validate_evm_address(address: str, *, allow_empty: bool = False) -> str:
    clean = str(address or "").strip()
    if not clean:
        if allow_empty:
            return ""
        raise ValueError("EVM wallet address is required (expected 0x followed by 40 hex chars).")
    if not _EVM_ADDRESS_RE.match(clean):
        raise ValueError(f"Invalid EVM wallet address: {address!r}")
    return clean


def generate_token(prefix: str = "osh") -> str:
    return f"{prefix}_{secrets.token_urlsafe(32)}"


def generate_join_code() -> str:
    return f"JOIN-{secrets.token_hex(3).upper()}-{secrets.token_hex(3).upper()}"


def hash_secret(raw: str, salt: str | None = None) -> str:
    s = salt or secrets.token_hex(16)
    digest = hashlib.sha256(f"{s}:{raw}".encode("utf-8")).hexdigest()
    return f"sha256${s}${digest}"


def verify_secret(raw: str, stored: str) -> bool:
    if not raw or not stored:
        return False
    parts = stored.split("$")
    if len(parts) != 3 or parts[0] != "sha256":
        return False
    _, salt, expected = parts
    candidate = hashlib.sha256(f"{salt}:{raw}".encode("utf-8")).hexdigest()
    return hmac.compare_digest(candidate, expected)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_safetensors_bytes(filename: str, raw_bytes: bytes) -> dict[str, Any]:
    """
    Zero-Trust `.safetensors` structural validator.
    Rejects pickle formats (`.ckpt`/`.pt`/`.pth`/`.bin`/`.pkl`) and malformed headers.
    """
    clean_name = safe_filename(filename)
    ext = Path(clean_name).suffix.lower()
    if ext in FORBIDDEN_WEIGHT_EXTS or ext != ".safetensors":
        raise ValueError(
            f"Zero-Trust security block: only .safetensors weights are allowed (got {ext or 'none'})."
        )
    if len(raw_bytes) < 16:
        raise ValueError("Invalid .safetensors file: payload too small (< 16 bytes).")

    header_len = struct.unpack("<Q", raw_bytes[:8])[0]
    if header_len < 2 or header_len > 100_000_000:
        raise ValueError(f"Invalid .safetensors header length: {header_len}.")
    if 8 + header_len > len(raw_bytes):
        raise ValueError("Truncated .safetensors file: header length exceeds payload size.")

    try:
        header = json.loads(raw_bytes[8 : 8 + header_len].decode("utf-8"))
    except Exception as exc:
        raise ValueError(f"Corrupt .safetensors JSON header: {exc}") from exc

    if not isinstance(header, dict):
        raise ValueError("Invalid .safetensors header: root must be a JSON object.")

    tensor_entries = [
        k
        for k, v in header.items()
        if k != "__metadata__"
        and isinstance(v, dict)
        and "dtype" in v
        and "shape" in v
        and "data_offsets" in v
    ]
    if not tensor_entries:
        raise ValueError("Invalid .safetensors file: zero valid tensor entries found in header.")

    meta = header.get("__metadata__") if isinstance(header.get("__metadata__"), dict) else {}
    return {
        "filename": clean_name,
        "size_bytes": len(raw_bytes),
        "header_bytes": int(header_len),
        "tensor_count": len(tensor_entries),
        "sha256": sha256_bytes(raw_bytes),
        "metadata": meta,
    }


def validate_artifact_bytes(
    filename: str,
    raw_bytes: bytes,
    *,
    max_bytes: int = 100 * 1024 * 1024,
) -> dict[str, Any]:
    """Validate uploaded job artifact filename, size, and magic-byte header."""
    clean = safe_filename(filename)
    ext = Path(clean).suffix.lower()
    if ext not in ALLOWED_ARTIFACT_EXTS:
        raise ValueError(f"Disallowed artifact extension: {ext or 'none'}")
    if not raw_bytes:
        raise ValueError("Artifact payload is empty.")
    if len(raw_bytes) > max_bytes:
        raise ValueError(f"Artifact exceeds max allowed size ({max_bytes} bytes).")

    # Magic-byte verification prevents spoofed HTML/scripts disguised as media
    if ext == ".png" and not raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Invalid PNG magic bytes.")
    if ext in {".jpg", ".jpeg"} and not raw_bytes.startswith(b"\xff\xd8\xff"):
        raise ValueError("Invalid JPEG magic bytes.")
    if ext == ".webp" and not (raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP"):
        raise ValueError("Invalid WebP magic bytes.")
    if ext == ".gif" and not (raw_bytes.startswith(b"GIF87a") or raw_bytes.startswith(b"GIF89a")):
        raise ValueError("Invalid GIF magic bytes.")
    if ext == ".glb" and not raw_bytes.startswith(b"glTF"):
        raise ValueError("Invalid GLB magic bytes.")
    if ext == ".json":
        try:
            json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            raise ValueError(f"Invalid JSON artifact: {exc}") from exc

    kind = (
        "image"
        if ext in ALLOWED_IMAGE_EXTS
        else "mesh"
        if ext in ALLOWED_MESH_EXTS
        else "video"
        if ext in {".mp4", ".webm"}
        else "data"
    )
    return {
        "filename": clean,
        "ext": ext,
        "kind": kind,
        "size_bytes": len(raw_bytes),
        "sha256": sha256_bytes(raw_bytes),
    }
