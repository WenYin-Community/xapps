#!/usr/bin/env bash
# Host wrapper: build one package in a container.
# Usage: scripts/build.sh <superlight|velocitty|unfold> <deb|rpm|appimage> [amd64|arm64]
# Env: CONTAINER_ENGINE (podman|docker, auto-detected),
#      CONTAINER_NETWORK (default host; needed for the local proxy setup)
set -euo pipefail

PROJECT="${1:?usage: build.sh <project> <deb|rpm|appimage> [arch]}"
FORMAT="${2:?usage: build.sh <project> <deb|rpm|appimage> [arch]}"
ARCH="${3:-$(uname -m)}"
case "${ARCH}" in
    x86_64) ARCH=amd64 ;;
    aarch64) ARCH=arm64 ;;
esac

case "${PROJECT}" in
    superlight|velocitty|unfold) ;;
    *) echo "ERROR: unknown project '${PROJECT}'" >&2; exit 1 ;;
esac
case "${FORMAT}" in
    deb|appimage) IMAGE="docker.io/library/debian:13-slim" ;;
    rpm) IMAGE="docker.io/rockylinux/rockylinux:10" ;;
    *) echo "ERROR: unknown format '${FORMAT}'" >&2; exit 1 ;;
esac
case "${ARCH}" in
    amd64) PLATFORM="linux/amd64" ;;
    arm64) PLATFORM="linux/arm64" ;;
    *) echo "ERROR: unknown arch '${ARCH}'" >&2; exit 1 ;;
esac

ENGINE="${CONTAINER_ENGINE:-}"
if [ -z "${ENGINE}" ]; then
    if command -v podman >/dev/null 2>&1; then
        ENGINE=podman
    elif command -v docker >/dev/null 2>&1; then
        ENGINE=docker
    else
        echo "ERROR: neither podman nor docker found" >&2
        exit 1
    fi
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# Make sure sources (and the appimagetool for AppImage builds) are present.
# Skip the network fetch when the tarballs are already downloaded locally.
SRC_DIR="${ROOT}/downloads/src"
need_fetch=0
[ -f "${SRC_DIR}/${PROJECT}.tar.gz" ] || need_fetch=1
for f in "${SRC_DIR}/"${PROJECT}.tar.gz; do [ -f "$f" ] || need_fetch=1; done
ls "${SRC_DIR}"/xapp.tar.gz "${SRC_DIR}"/xlib.tar.gz >/dev/null 2>&1 || need_fetch=1
ls "${SRC_DIR}"/python-xapp.tar.gz "${SRC_DIR}"/pxapp3.tar.gz >/dev/null 2>&1 || need_fetch=1
ls "${SRC_DIR}"/xapp-symbolic-icons.tar.gz "${SRC_DIR}"/xsi.tar.gz >/dev/null 2>&1 || need_fetch=1
if [ "${FORMAT}" = "appimage" ]; then
    case "${ARCH}" in
        amd64) [ -f "${ROOT}/downloads/tools/appimagetool-x86_64.AppImage" ] || need_fetch=1 ;;
        arm64) [ -f "${ROOT}/downloads/tools/appimagetool-aarch64.AppImage" ] || need_fetch=1 ;;
    esac
fi
if [ "${need_fetch}" = "1" ]; then
    APPIMAGE_ARCH="${ARCH}" "${ROOT}/scripts/fetch.sh"
fi

NETWORK_ARGS=()
if [ "${CONTAINER_NETWORK:-host}" != "none" ]; then
    NETWORK_ARGS=(--network "${CONTAINER_NETWORK:-host}")
fi

PROXY_ARGS=()
for var in HTTP_PROXY HTTPS_PROXY http_proxy https_proxy; do
    if [ -n "${!var:-}" ]; then
        PROXY_ARGS+=(-e "${var}=${!var}")
    fi
done

mkdir -p "${ROOT}/out"
echo "build ${PROJECT} ${FORMAT} ${ARCH} via ${ENGINE} (${IMAGE})"
exec "${ENGINE}" run --rm --platform "${PLATFORM}" \
    "${NETWORK_ARGS[@]}" "${PROXY_ARGS[@]}" \
    -v "${ROOT}:/repo" -w /repo \
    -e "PROJECT=${PROJECT}" -e "FORMAT=${FORMAT}" \
    "${IMAGE}" bash scripts/in-container/setup-and-build.sh
