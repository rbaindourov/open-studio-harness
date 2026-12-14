# Publishing & Release Verification Guide

Open Studio Harness verifies all code, declarative plugin manifests, tests, and PEP 517 packages locally with a single script before publishing to GitHub Releases, PyPI (`pip install open-studio-harness`), GHCR containers, and Zenodo (DOI).

## 1. Local Verification & Build Gate

Run the full verification and package build pipeline:

```bash
bash scripts/verify_release.sh
```

This runs:
1. `ruff check src tests plugins`
2. `mypy src`
3. `studio plugins validate ./plugins` (all 8 reference plugins)
4. `pytest -q`
5. `python -m build` (wheel + sdist into `dist/`)
6. `twine check` + `SHA256SUMS.txt`

## 2. Publish to GitHub Releases

```bash
bash scripts/publish_release.sh --github-release
```

Attaches `open_studio_harness-<version>-py3-none-any.whl`, `open_studio_harness-<version>.tar.gz`, and `SHA256SUMS.txt` to tag `v<version>`.

## 3. Publish to PyPI (`pip install open-studio-harness`)

Package name `open-studio-harness` is currently available on PyPI.

1. Create a scoped API token in your PyPI account (`https://pypi.org/manage/account/token/`).
2. Upload verified distributions without writing tokens to disk:

```bash
# Optional dry-run on TestPyPI first:
TESTPYPI_API_TOKEN="pypi-..." bash scripts/publish_release.sh --testpypi

# Production PyPI publish:
PYPI_API_TOKEN="pypi-..." bash scripts/publish_release.sh --pypi
```

Verify installation in a clean virtual environment:

```bash
python3 -m venv /tmp/osh-smoke && /tmp/osh-smoke/bin/pip install open-studio-harness
/tmp/osh-smoke/bin/studio --help
```

## 4. Publish Multi-Variant Containers to GHCR

Builds and publishes three container variants under `ghcr.io/rbaindourov/`:
- `ghcr.io/rbaindourov/open-studio-harness-hub` (`docker/hub.Dockerfile`)
- `ghcr.io/rbaindourov/open-studio-harness-worker-cpu` (`docker/worker.cpu.Dockerfile`)
- `ghcr.io/rbaindourov/open-studio-harness-worker-cuda` (`docker/worker.cuda.Dockerfile`)

Prerequisites:
1. Start the local Docker daemon (`sudo systemctl start docker`).
2. Grant package write scope once to GitHub CLI (or export `GHCR_TOKEN`):
   ```bash
   gh auth refresh -h github.com -s write:packages
   ```
3. Build and push tagged + `:latest` images:
   ```bash
   bash scripts/publish_release.sh --ghcr
   ```

## 5. Mint a Permanent Zenodo DOI (Optional Academic / GEO Citation)

1. Sign into `https://zenodo.org` with GitHub.
2. Enable `rbaindourov/open-studio-harness` under **GitHub -> Repositories**.
3. The next GitHub Release (or a `v0.1.1` tag) automatically archives the release on CERN infrastructure and mints a permanent citable DOI badge for `README.md`.
