#!/usr/bin/env bash
set -euo pipefail

# Native local / job-runner verification & PEP 517 release build gate for Open Studio Harness.
# Runs lint, strict static typing, declarative plugin manifest validation, pytest, wheel/sdist build,
# PyPI metadata validation (twine check), and SHA-256 checksum manifest generation.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

PYTHON="${PYTHON:-${ROOT_DIR}/.venv/bin/python}"
RUFF="${RUFF:-${ROOT_DIR}/.venv/bin/ruff}"
MYPY="${MYPY:-${ROOT_DIR}/.venv/bin/mypy}"
PYTEST="${PYTEST:-${ROOT_DIR}/.venv/bin/pytest}"
STUDIO="${STUDIO:-${ROOT_DIR}/.venv/bin/studio}"
TWINE="${TWINE:-${ROOT_DIR}/.venv/bin/twine}"
OUT_DIR="${OUT_DIR:-${ROOT_DIR}/dist}"

echo "==> [1/6] Ruff lint check"
"${RUFF}" check src tests plugins

echo "==> [2/6] Mypy static type check"
"${MYPY}" src

echo "==> [3/6] Plugin manifest & schema validation"
"${STUDIO}" plugins validate ./plugins

echo "==> [4/6] Unit & integration test suite"
"${PYTEST}" -q

echo "==> [5/6] PEP 517 wheel & sdist build -> ${OUT_DIR}"
mkdir -p "${OUT_DIR}"
"${PYTHON}" -m build --outdir "${OUT_DIR}"

VERSION="$("${PYTHON}" -c 'import tomllib, pathlib; print(tomllib.loads(pathlib.Path("pyproject.toml").read_text())["project"]["version"])')"
WHEEL="${OUT_DIR}/open_studio_harness-${VERSION}-py3-none-any.whl"
SDIST="${OUT_DIR}/open_studio_harness-${VERSION}.tar.gz"

echo "==> [6/6] PyPI distribution metadata check & SHA-256 manifest (v${VERSION})"
if [[ -x "${TWINE}" ]]; then
  "${TWINE}" check "${WHEEL}" "${SDIST}"
else
  echo "  (twine not installed in .venv — install with: uv pip install --python .venv/bin/python twine)"
fi

(
  cd "${OUT_DIR}"
  sha256sum "$(basename "${WHEEL}")" "$(basename "${SDIST}")" > SHA256SUMS.txt
)
cat "${OUT_DIR}/SHA256SUMS.txt"
echo "✅ Release v${VERSION} verified and built cleanly in ${OUT_DIR}."
