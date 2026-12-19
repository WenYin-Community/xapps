#!/usr/bin/env bash
# Download latest upstream release tarballs (by semver tag) into downloads/src/.
# Re-runs are no-ops unless FORCE=1. appimagetool is fetched per-arch on demand.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC_DIR="${ROOT}/downloads/src"
TOOL_DIR="${ROOT}/downloads/tools"
mkdir -p "${SRC_DIR}" "${TOOL_DIR}"
: > "${SRC_DIR}/versions.txt.tmp"

latest_tag() {
    local repo="$1"
    git ls-remote --tags --refs "https://github.com/${repo}.git" \
        | awk -F/ '{print $NF}' \
        | grep -E '^[0-9]+(\.[0-9]+)+$' \
        | sort -V | tail -1
}

fetch_tar() {
    local repo="$1" local_name="$2" tag="${3:-}"
    local dest url
    if [ -z "${tag}" ]; then
        tag="$(latest_tag "${repo}")"
    fi
    if [ -z "${tag}" ]; then
        echo "ERROR: no semver tag found for ${repo}" >&2
        exit 1
    fi
    dest="${SRC_DIR}/${local_name}"
    url="https://codeload.github.com/${repo}/tar.gz/refs/tags/${tag}"
    echo "${local_name}=${tag}" >> "${SRC_DIR}/versions.txt.tmp"
    if [ -f "${dest}" ] && [ "${FORCE:-0}" != "1" ] && [ "${REUSE_DOWNLOADS:-0}" = "1" ]; then
        echo "have ${local_name} (tag ${tag})"
        return 0
    fi
    echo "fetch ${repo}@${tag} -> ${local_name}"
    curl -fsSL --retry 3 -o "${dest}.tmp" "${url}"
    mv "${dest}.tmp" "${dest}"
}

# Optional per-project upstream tag override (used when CI pins a detected tag).
fetch_tar xapp-project/superlight superlight.tar.gz "${TAG_SUPERLIGHT:-}"
fetch_tar xapp-project/velocitty velocitty.tar.gz "${TAG_VELOCITTY:-}"
fetch_tar xapp-project/unfold unfold.tar.gz "${TAG_UNFOLD:-}"
fetch_tar linuxmint/xapp xapp.tar.gz
fetch_tar linuxmint/python-xapp python-xapp.tar.gz
fetch_tar xapp-project/xapp-symbolic-icons xapp-symbolic-icons.tar.gz

fetch_appimagetool() {
    local arch="$1" dest url
    case "${arch}" in
        amd64) dest="${TOOL_DIR}/appimagetool-x86_64.AppImage" ;;
        arm64) dest="${TOOL_DIR}/appimagetool-aarch64.AppImage" ;;
        *) echo "ERROR: unknown arch ${arch}" >&2; exit 1 ;;
    esac
    url="https://github.com/AppImage/appimagetool/releases/download/continuous/$(basename "${dest}")"
    if [ -f "${dest}" ] && [ "${FORCE:-0}" != "1" ]; then
        echo "have $(basename "${dest}")"
        return 0
    fi
    echo "fetch $(basename "${dest}")"
    curl -fsSL --retry 3 -o "${dest}.tmp" "${url}"
    chmod +x "${dest}.tmp"
    mv "${dest}.tmp" "${dest}"
}

# Default: fetch the tool for the host arch; CI passes amd64/arm64 explicitly.
host_arch="$(uname -m)"
case "${host_arch}" in
    x86_64) host_arch=amd64 ;;
    aarch64) host_arch=arm64 ;;
esac
mv "${SRC_DIR}/versions.txt.tmp" "${SRC_DIR}/versions.txt"

fetch_appimagetool "${APPIMAGE_ARCH:-${host_arch}}"

echo "done: ${SRC_DIR}"
ls -lh "${SRC_DIR}"
