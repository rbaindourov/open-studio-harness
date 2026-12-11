# Security Policy

## Supported Security Guarantees

Open Studio Harness is engineered for zero-trust distributed GPU inference:

1. **Zero Pickle Weights (`.safetensors` Only):** `validate_safetensors_bytes()` strictly blocks `.ckpt`, `.pt`, `.pth`, `.bin`, `.pkl`, and malformed headers lacking valid tensor entries.
2. **Scoped Per-Node Authentication:** Workers enroll using single-use join codes and receive per-node Bearer tokens stored as salted SHA-256 hashes in SQLite. Individual node tokens can be revoked at any time without rotating the entire fleet.
3. **Artifact & Path Jailing:** Every job ID, plugin ID, and output filename is validated against strict allowlists (`safe_filename`), path-resolved inside the job output directory, and verified by magic-byte inspection before serving or releasing escrow.
4. **Subprocess & VRAM Isolation:** Each GPU plugin runs in an isolated subprocess behind a per-GPU lane semaphore (`1` active CUDA process per GPU) with configurable timeouts so VRAM is reclaimed cleanly between jobs.
5. **Escrow-First Settlement & Offline Payout Signing:** User credits are atomically escrowed before dispatch and released only after verified artifact upload. Private blockchain signing keys are **never** loaded by the hub process; operators export verifiable payout batches for offline/hardware/multisig settlement.
6. **Plugin Allowlisting & Manifest Digests:** Public hub operators can enforce signed/allowlisted plugin SHA-256 hashes so untrusted community nodes cannot run unreviewed code.

## Reporting a Vulnerability

Please report security issues privately to the repository maintainers via GitHub Security Advisories rather than opening a public issue. Include reproduction steps, affected version, and impact assessment.
