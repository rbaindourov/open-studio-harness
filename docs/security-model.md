# Security & Trust Model

1. **Per-Node Scoped Tokens & Revocation:** Every enrolled GPU node receives an independent `osh_n_*` token stored as a salted SHA-256 digest (`verify_secret` uses constant-time `hmac.compare_digest`). Revoking one compromised node never disrupts the rest of the fleet.
2. **Allowlisted Plugin Digests:** Set `enforce_plugin_allowlist = true` in `studio.toml` on public community hubs so workers can only claim jobs if their `manifest_sha256` matches the operator's audited plugin digest.
3. **`.safetensors` Only:** Both `load_plugin_manifest()` and `/v1/loras/upload` strictly reject `.ckpt`, `.pt`, `.pth`, `.bin`, and `.pkl` pickle formats.
4. **Magic-Byte Artifact Validation & Path Jails:** Uploaded job outputs are validated by extension, size cap, and binary magic bytes (PNG, JPEG, WebP, GIF, GLB, JSON) before saving inside a jailed output directory or releasing escrowed credits.
5. **Job Privacy Controls:** Creators can mark jobs `community` (default, routes to any eligible GPU node), `operator` (runs only on operator-owned infrastructure), or `private` (pinned to a specific node ID).
6. **Zero Hot Keys on Hub:** Payout manifests are exported for offline/multisig signing; the hub process never holds an EVM private key.
