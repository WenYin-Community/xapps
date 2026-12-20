#!/usr/bin/env bash
# Executed inside the build container: install dependencies, then build.
# Env inputs: PROJECT, FORMAT (deb|rpm)
set -euo pipefail

PROJECT="${PROJECT:?PROJECT is required}"
FORMAT="${FORMAT:?FORMAT is required}"

apt_opts=(
    -o Acquire::ForceIPv4=true
    -o Acquire::http::Timeout=30
    -o Acquire::Retries=2
    -o APT::Get::AllowUnauthenticated=true
)
# Honor proxy env (upper or lower case) when present (e.g. local containers).
PROXY_URL="${http_proxy:-${HTTP_PROXY:-}}"
[ -n "${PROXY_URL}" ] && apt_opts+=(-o "Acquire::http::Proxy=${PROXY_URL}" -o "Acquire::https::Proxy=${PROXY_URL}")
export http_proxy="${PROXY_URL}" https_proxy="${https_proxy:-${PROXY_URL}}"

if command -v apt-get >/dev/null 2>&1; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get "${apt_opts[@]}" update -qq
    apt-get "${apt_opts[@]}" install -y -qq --no-install-recommends \
        meson ninja-build gettext libglib2.0-dev libglib2.0-bin pkg-config \
        python3 python3-dev dpkg-dev fakeroot desktop-file-utils \
        libgtk-3-bin libgtk-4-bin ca-certificates curl file xz-utils \
        libgirepository1.0-dev squashfs-tools \
        python3-gi python3-gi-cairo python3-cairo python3-setproctitle python3-xapp \
        python3-psutil python3-babel python3-caldav python3-icalendar python3-googleapi \
        python3-google-auth-httplib2 python3-google-auth-oauthlib python3-httplib2 \
        python3-pycurl python3-requests python3-rich tzdata \
        gir1.2-gtk-3.0 gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-vte-3.91 gir1.2-xapp-1.0 \
        gir1.2-upowerglib-1.0 gir1.2-flatpak-1.0 gir1.2-graphene-1.0 \
        gir1.2-pango-1.0 gir1.2-gdkpixbuf-2.0 gir1.2-webkit2-4.1 gir1.2-soup-3.0 \
        gir1.2-gsound-1.0 gir1.2-secret-1 gir1.2-goa-1.0 \
        upower 7zip adwaita-icon-theme hicolor-icon-theme \
        librsvg2-common dconf-gsettings-backend
elif command -v dnf >/dev/null 2>&1; then
    dnf -q install -y epel-release
    dnf -q config-manager --set-enabled crb 2>/dev/null || true
    sed -i '/^\[crb\]/,/^enabled=/s/^enabled=.*/enabled=1/' /etc/yum.repos.d/rocky.repo 2>/dev/null || true
    dnf -q makecache
    dnf -q install -y \
        meson ninja-build gettext pkgconf-pkg-config glib2-devel \
        gtk3-devel gtk4-devel libadwaita-devel vte291-gtk4-devel \
        cairo-devel gdk-pixbuf2-devel libX11-devel dbus-devel \
        gobject-introspection-devel python3-devel python3-rpm-macros \
        python3-gobject python3-gobject-devel python3-cairo python3-cairo-devel \
        python3-setproctitle python3-psutil python3-babel \
        python3-icalendar python3-google-api-client python3-google-auth-httplib2 \
        python3-google-auth-oauthlib python3-httplib2 python3-pycurl \
        python3-requests python3-rich python3-vobject python3-pytz python3-tzlocal \
        python3-lxml python3-dateutil python3-six python3-uritemplate \
        python3-google-auth python3-google-api-core \
        rpm-build rpmdevtools desktop-file-utils gtk-update-icon-cache \
        gtk3 gtk4 libadwaita vte291-gtk4 gsound libsecret webkit2gtk4.1 libsoup3 \
        gnome-online-accounts tzdata upower upower-libs 7zip
else
    echo "ERROR: neither apt-get nor dnf found" >&2
    exit 1
fi

# refresh schema/icon caches are handled during packaging; nothing else needed
exec python3 scripts/in-container/build_package.py \
    --project "${PROJECT}" --format "${FORMAT}" --repo /repo
