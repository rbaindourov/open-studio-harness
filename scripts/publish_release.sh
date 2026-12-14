#!/usr/bin/env bash
set -euo pipefail

# Native publisher for Open Studio Harness: PyPI / TestPyPI, GHCR containers, and GitHub Releases.
# Keeps all credentials strictly in environment variables or keyring — never written to disk.
#
# Usage:
#   PYPI_API_TOKEN=pypi-... ./scripts/publish_release.sh --pypi
#   TESTPYPI_API_TOKEN=pypi-... ./scripts/publish_release.sh --testpypi
#   ./scripts/publish_release.sh --ghcr
#   ./scripts/publish_release.sh --github-release

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

PYTHON="${PYTHON:-${ROOT_DIR}/.venv/bin/python}"
TWINE="${TWINE:-${ROOT_DIR}/.venv/bin/twine}"
OUT_DIR="${OUT_DIR:-${ROOT_DIR}/dist}"
GH_OWNER="${GH_OWNER:-rbaindourov}"
GH_REPO="${GH_REPO:-${GH_OWNER}/open-studio-harness}"
VERSION="$("${PYTHON}" -c 'import tomllib, pathlib; print(tomllib.loads(pathlib.Path("pyproject.toml").read_text())["project"]["version"])')"
TAG="v${VERSION}"
WHEEL="${OUT_DIR}/open_studio_harness-${VERSION}-py3-none-any.whl"
SDIST="${OUT_DIR}/open_studio_harness-${VERSION}.tar.gz"
SUMS="${OUT_DIR}/SHA256SUMS.txt"

ensure_built() {
  if [[ ! -f "${WHEEL}" || ! -f "${SDIST}" || ! -f "${SUMS}" ]]; then
    echo "Distributions missing in ${OUT_DIR}; running scripts/verify_release.sh first..."
    OUT_DIR="${OUT_DIR}" bash "${ROOT_DIR}/scripts/verify_release.sh"
  fi
}

publish_pypi() {
  local target="$1"
  ensure_built
  if [[ ! -x "${TWINE}" ]]; then
    echo "ERROR: twine not found at ${TWINE}. Install via: uv pip install --python .venv/bin/python twine" >&2
    exit 1
  fi
  "${TWINE}" check "${WHEEL}" "${SDIST}"

  if [[ "${target}" == "testpypi" ]]; then
    local token="${TESTPYPI_API_TOKEN:-${TWINE_PASSWORD:-}}"
    if [[ -z "${token}" ]]; then
      echo "ERROR: Set TESTPYPI_API_TOKEN (or TWINE_PASSWORD) to upload to TestPyPI." >&2
      exit 1
    fi
    TWINE_USERNAME="__token__" TWINE_PASSWORD="${token}" \
      "${TWINE}" upload --repository testpypi "${WHEEL}" "${SDIST}"
  else
    local token="${PYPI_API_TOKEN:-${TWINE_PASSWORD:-}}"
    if [[ -z "${token}" ]]; then
      echo "ERROR: Set PYPI_API_TOKEN (or TWINE_PASSWORD) to upload to PyPI." >&2
      exit 1
    fi
    TWINE_USERNAME="__token__" TWINE_PASSWORD="${token}" \
      "${TWINE}" upload "${WHEEL}" "${SDIST}"
  fi
}

publish_ghcr() {
  if ! docker info >/dev/null 2>&1; then
    echo "ERROR: Docker daemon is not running. Start dockerd (sudo systemctl start docker) and retry." >&2
    exit 1
  fi

  local registry="ghcr.io/${GH_OWNER}"
  if [[ -n "${GHCR_TOKEN:-}" ]]; then
    printf '%s' "${GHCR_TOKEN}" | docker login ghcr.io -u "${GH_OWNER}" --password-stdin
  elif command -v gh >/dev/null 2>&1; then
    gh auth token | docker login ghcr.io -u "${GH_OWNER}" --password-stdin
  fi

  for variant in hub worker.cpu worker.cuda; do
    local suffix="${variant//./-}"
    local image="${registry}/open-studio-harness-${suffix}"
    echo "==> Building ${image}:${VERSION} (docker/${variant}.Dockerfile)"
    docker build -f "docker/${variant}.Dockerfile" \
      -t "${image}:${VERSION}" \
      -t "${image}:latest" \
      --label "org.opencontainers.image.source=https://github.com/${GH_REPO}" \
      --label "org.opencontainers.image.version=${VERSION}" \
      --label "org.opencontainers.image.licenses=Apache-2.0" \
      .
    docker push "${image}:${VERSION}"
    docker push "${image}:latest"
  done
  echo "✅ Published hub, worker-cpu, and worker-cuda images to ${registry} (:${VERSION} and :latest)."
}

publish_github_release() {
  ensure_built
  if gh release view "${TAG}" --repo "${GH_REPO}" >/dev/null 2>&1; then
    echo "Release ${TAG} already exists; uploading/replacing verified assets..."
    gh release upload "${TAG}" "${WHEEL}" "${SDIST}" "${SUMS}" --repo "${GH_REPO}" --clobber
  else
    gh release create "${TAG}" "${WHEEL}" "${SDIST}" "${SUMS}" \
      --repo "${GH_REPO}" \
      --title "Open Studio Harness ${TAG}" \
      --generate-notes
  fi
}

if [[ $# -eq 0 ]]; then
  echo "Usage: $0 [--pypi | --testpypi | --ghcr | --github-release]" >&2
  exit 1
fi

for arg in "$@"; do
  case "${arg}" in
    --pypi) publish_pypi pypi ;;
    --testpypi) publish_pypi testpypi ;;
    --ghcr) publish_ghcr ;;
    --github-release) publish_github_release ;;
    *)
      echo "Unknown flag: ${arg}" >&2
      exit 1
      ;;
  esac
done
