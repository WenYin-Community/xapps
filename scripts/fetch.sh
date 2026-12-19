#!/usr/bin/env bash
# Download latest upstream release tarballs (by semver tag) into downloads/src/.
# Re-runs are no-ops unless FORCE=1.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC_DIR="${ROOT}/downloads/src"
mkdir -p "${SRC_DIR}"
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

echo "done: ${SRC_DIR}"
ls -lh "${SRC_DIR}"
