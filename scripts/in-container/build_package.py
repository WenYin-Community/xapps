#!/usr/bin/env python3
"""Build a single deb/rpm per project.

Runs inside a Debian 13 (deb) or Rocky Linux 10 (rpm) container.
The host wrapper (scripts/build.sh) prepares the container and mounts the
repository at /repo. All downloads live in <repo>/downloads/src.

Each output package is self-contained with respect to dependencies that are
missing on the target baseline (python-xapp 3.x, xapp-symbolic-icons, and on
el10 also the libxapp C library/typelib built from the upstream tag).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

PROJECTS = {
    "superlight": {
        "section": "utils",
        "summary": "System Monitor for Linux desktops",
        "long": "Monitor the resources used by the system and the processes running on it.",
        "desktop_id": "org.x.superlight",
        "deb_depends": [
            "python3", "python3-gi", "python3-gi-cairo", "python3-cairo",
            "python3-setproctitle",
            "gir1.2-gtk-3.0", "gir1.2-xapp-1.0", "gir1.2-upowerglib-1.0", "upower",
        ],
        "deb_recommends": ["gir1.2-flatpak-1.0", "flatpak"],
        "rpm_requires": [
            "python3", "python3-gobject", "python3-cairo", "python3-setproctitle",
            "python3-psutil", "gtk3", "upower",
        ],
        "rpm_recommends": ["flatpak-libs"],
    },
    "velocitty": {
        "section": "x11",
        "summary": "Terminal emulator for Linux desktops",
        "long": "An easy-to-use terminal emulator.",
        "desktop_id": "org.x.velocitty",
        "deb_depends": [
            "python3", "python3-gi", "python3-setproctitle",
            "gir1.2-gtk-4.0", "gir1.2-adw-1 (>= 1.5)", "gir1.2-vte-3.91",
        ],
        "deb_recommends": [],
        "rpm_requires": [
            "python3", "python3-gobject", "python3-setproctitle", "python3-psutil",
            "gtk4", "libadwaita", "vte291-gtk4", "graphene",
        ],
        "rpm_recommends": [],
    },
    "unfold": {
        "section": "utils",
        "summary": "Archive manager for Linux desktops",
        "long": "Create, browse and extract archives: zip, 7z, tar and its compressed variants, rar and more, including password protected ones.",
        "desktop_id": "org.x.unfold",
        "deb_depends": [
            "python3", "python3-gi", "python3-setproctitle",
            "gir1.2-gtk-3.0", "gir1.2-xapp-1.0", "7zip",
        ],
        "deb_recommends": ["7zip-rar"],
        "rpm_requires": [
            "python3", "python3-gobject", "python3-setproctitle", "python3-psutil",
            "gtk3", "7zip",
        ],
        "rpm_recommends": [],
    },
    "clockenstein": {
        "section": "utils",
        "summary": "Calendar and alarm applications for Linux desktops",
        "long": "Clockenstein provides a calendar with local, Google and CalDAV support, an alarm clock, a background sync/reminder daemon and a notification agent.",
        "desktop_id": "org.x.clockenstein.Calendar",
        "deb_depends": [
            "python3", "python3-gi", "python3-gi-cairo", "python3-cairo",
            "python3-setproctitle", "python3-psutil", "python3-babel", "python3-caldav",
            "python3-icalendar", "python3-googleapi", "python3-google-auth-httplib2",
            "python3-google-auth-oauthlib", "python3-httplib2", "python3-pycurl",
            "python3-requests", "python3-rich", "tzdata",
            "gir1.2-gtk-3.0", "gir1.2-xapp-1.0", "gir1.2-gsound-1.0",
            "gir1.2-secret-1",
        ],
        "deb_recommends": ["gir1.2-goa-1.0", "gnome-online-accounts-gtk", "gnome-keyring"],
        "rpm_requires": [
            "python3", "python3-gobject", "python3-cairo", "python3-setproctitle",
            "python3-psutil", "python3-babel", "python3-icalendar",
            "python3-google-api-client", "python3-google-auth-httplib2",
            "python3-google-auth-oauthlib", "python3-httplib2", "python3-pycurl",
            "python3-requests", "python3-rich", "python3-vobject", "python3-pytz",
            "python3-tzlocal", "python3-lxml", "tzdata",
            "gtk3", "gsound", "libsecret",
        ],
        "rpm_recommends": ["gnome-online-accounts"],
        "smoke_modules": ["clockenstein.alarms", "clockenstein.calendars", "caldav", "backends.caldav", "store"],
        "flat_layout": True,
        "full_xapp": True,
    },
    "xepub": {
        "section": "utils",
        "summary": "EPUB reader for the Linux desktop",
        "long": "Xepub is a secure, comfortable, paginated EPUB reader.",
        "desktop_id": "org.x.Xepub",
        "deb_depends": [
            "python3", "python3-gi", "python3-setproctitle",
            "gir1.2-gtk-3.0", "gir1.2-xapp-1.0", "gir1.2-webkit2-4.1",
            "gir1.2-soup-3.0",
        ],
        "deb_recommends": [],
        "rpm_requires": [
            "python3", "python3-gobject", "python3-setproctitle", "python3-psutil",
            "gtk3", "webkit2gtk4.1", "libsoup3",
        ],
        "rpm_recommends": [],
        "smoke_modules": ["epub", "paginator", "state", "window"],
        "flat_layout": True,
    },
}

# tarball file names accepted in downloads/src (canonical first, legacy after)
TAR_CANDIDATES = {
    "xapp": ["xapp.tar.gz", "xlib.tar.gz"],
    "python-xapp": ["python-xapp.tar.gz", "pxapp3.tar.gz"],
    "xapp-symbolic-icons": ["xapp-symbolic-icons.tar.gz", "xsi.tar.gz"],
    "caldav": ["caldav.tar.gz"],
    "recurring-ical-events": ["recurring-ical-events.tar.gz"],
    "x-wr-timezone": ["x-wr-timezone.tar.gz"],
}

# Extra pure-Python modules missing from el10 repositories, bundled privately
# for the projects that need them (source tarballs fetched by fetch.sh).
PRIVATE_PY_MODULES = {
    "clockenstein": {
        "caldav": ("caldav.tar.gz", "caldav", "caldav"),
        "recurring_ical_events": ("recurring-ical-events.tar.gz", "recurring_ical_events.py", "recurring_ical_events.py"),
        "x_wr_timezone": ("x-wr-timezone.tar.gz", "x_wr_timezone.py", "x_wr_timezone.py"),
    },
}


def log(msg):
    print(f"[build] {msg}", flush=True)


def run(cmd, cwd=None, env=None):
    log("+ " + " ".join(str(c) for c in cmd))
    subprocess.run([str(c) for c in cmd], cwd=cwd, env=env, check=True)


def capture(cmd, cwd=None, env=None):
    return subprocess.run(
        [str(c) for c in cmd], cwd=cwd, env=env, check=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    ).stdout


def find_tar(src_dir: Path, names):
    for n in names:
        p = src_dir / n
        if p.is_file():
            return p
    raise FileNotFoundError(f"none of {names} found in {src_dir}; run scripts/fetch.sh")


def project_tar(src_dir: Path, project: str):
    return find_tar(src_dir, [f"{project}.tar.gz"])


def extract_tar(tar_path: Path, dest: Path):
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tar_path, "r:gz") as tf:
        for member in tf.getmembers():
            parts = Path(member.name).parts
            if len(parts) < 1:
                continue
            member.name = str(Path(*parts[1:])) if len(parts) > 1 else "."
            if member.name in (".", ""):
                continue
            tf.extract(member, dest)
    return dest


def meson_version(src: Path):
    text = (src / "meson.build").read_text(errors="ignore")[:4000]
    m = re.search(r"version\s*:\s*'([^']+)'", text) or re.search(r'version\s*:\s*"([^"]+)"', text)
    if not m:
        raise RuntimeError(f"cannot determine version from {src}/meson.build")
    return m.group(1)


def build_version(project: str, upstream_version: str) -> str:
    """Package version for all formats: <upstream>.<build date>.

    BUILD_DATE may come from CI (tag vYYYYMMDD or explicit value); when unset
    the current UTC date is used.
    """
    date = os.environ.get("BUILD_DATE", "").strip()
    if date.lower().startswith("v"):
        date = date[1:]
    if not date:
        date = subprocess.run(
            ["date", "-u", "+%Y%m%d"], stdout=subprocess.PIPE, text=True, check=True
        ).stdout.strip()
    if not (len(date) == 8 and date.isdigit()):
        raise SystemExit(f"ERROR: BUILD_DATE must be YYYYMMDD (got {date!r})")
    return f"{upstream_version}.{date}"


def meson_install(src: Path, stage: Path, extra_opts):
    build = src.parent / (src.name + "-build")
    if build.exists():
        shutil.rmtree(build)
    run(["meson", "setup", str(build), "--prefix=/usr", *extra_opts], cwd=src)
    run(["meson", "compile", "-C", str(build)], cwd=src)
    env = dict(os.environ)
    env["DESTDIR"] = str(stage)
    log("+ DESTDIR=" + str(stage) + " meson install")
    subprocess.run(["meson", "install", "-C", str(build)], cwd=src, env=env, check=True)
    return build


def copy_preserving(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_symlink():
        target = os.readlink(src)
        if dst.is_symlink() or dst.exists():
            dst.unlink()
        dst.symlink_to(target)
    elif src.is_dir():
        shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)
    else:
        shutil.copy2(src, dst)


def find_app_site(stage: Path, project: str) -> Path:
    for cand in stage.rglob(f"{project}/__init__.py"):
        return cand.parent.parent
    raise FileNotFoundError(f"app module dir for {project} not found under stage")


def relocate_rpm_python_module(stage: Path, project: str):
    """Move the installed app package out of the versioned Python site dir.

    On el10 meson installs under /usr/lib/python3.12/site-packages, which makes
    rpm auto-generate ``Requires: python(abi) = 3.12``.  The package is pure
    Python and the launcher already puts /usr/share/<project>/python on
    PYTHONPATH, so relocating there removes the hard Python minor pin and
    lets the package install on other Python 3 versions (e.g. Fedora).
    """
    matches = list(stage.glob(f"usr/lib*/python*/site-packages/{project}"))
    if not matches:
        return
    src = matches[0]
    dest_py = stage / "usr/share" / project / "python"
    dest_py.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest_py / project))
    parent = src.parent
    stop = stage / "usr"
    while parent != stop and parent != stage and parent.is_dir() and not any(parent.iterdir()):
        parent.rmdir()
        parent = parent.parent
    log(f"relocated {project} module to /usr/share/{project}/python/{project}")


def install_private_payload(work: Path, src_dir: Path, stage: Path, project: str, fmt: str, meta=None):
    """Bundle shared deps privately so packages can be co-installed.

    python-xapp, xsi icons (and, on el10, libxapp) live under
    usr/share/<project>/ (usr/lib64/<project>/ for el10 libxapp). The
    launcher becomes a shell wrapper prepending the private locations.
    """
    meta = meta or PROJECTS[project]
    payload = stage / "usr/share" / project
    payload.mkdir(parents=True, exist_ok=True)

    tar = find_tar(src_dir, TAR_CANDIDATES["python-xapp"])
    pxdest = work / "python-xapp-src"
    if pxdest.exists():
        shutil.rmtree(pxdest)
    extract_tar(tar, pxdest)
    xapp_src = pxdest / "xapp"
    xapp_dst = payload / "python" / "xapp"
    xapp_dst.mkdir(parents=True, exist_ok=True)
    need_full_xapp = fmt == "rpm" or meta.get("full_xapp")
    if need_full_xapp:
        copy_preserving(xapp_src, xapp_dst)
    else:
        copy_preserving(xapp_src / "__init__.py", xapp_dst / "__init__.py")
        for sub in ("util", "threading"):
            copy_preserving(xapp_src / sub, xapp_dst / sub)

    # Extra pure-Python modules not packaged by el10 (caldav stack, ...).
    # Debian 13 ships all of them as system packages, so only bundle for rpm.
    for mod_name, (tar_name, member, dest_rel) in PRIVATE_PY_MODULES.get(project, {}).items():
        if fmt != "rpm":
            continue
        tar_path = find_tar(src_dir, [tar_name])
        mdest = work / f"pymod-{mod_name}"
        if mdest.exists():
            shutil.rmtree(mdest)
        extract_tar(tar_path, mdest)
        src = mdest / member
        dst = payload / "python" / dest_rel
        if not src.exists():
            # tolerate archive top-level dir naming differences
            hits = list(mdest.rglob(Path(member).name))
            if not hits:
                raise FileNotFoundError(f"{member} not found in {tar_name}")
            src = hits[0]
        copy_preserving(src, dst)
        log(f"bundled python module {mod_name} from {tar_name}")

    xtar = find_tar(src_dir, TAR_CANDIDATES["xapp-symbolic-icons"])
    xdest = work / "xsi-src"
    if xdest.exists():
        shutil.rmtree(xdest)
    extract_tar(xtar, xdest)
    xstage = work / "xsi-stage"
    if xstage.exists():
        shutil.rmtree(xstage)
    meson_install(xdest, xstage, [])
    icons_src = xstage / "usr/share/icons/hicolor/scalable/actions"
    icons_dst = payload / "icons/hicolor/scalable/actions"
    icons_dst.mkdir(parents=True, exist_ok=True)
    for svg in sorted(icons_src.glob("xsi-*.svg")):
        copy_preserving(svg, icons_dst / svg.name)
    icon_cache_tool = shutil.which("gtk-update-icon-cache")
    if icon_cache_tool:
        subprocess.run([icon_cache_tool, "-q", "-t", str(payload / "icons/hicolor")], check=False)

    bundled_lib = False
    if fmt == "rpm" and project in ("superlight", "unfold", "clockenstein", "xepub"):
        ltar = find_tar(src_dir, TAR_CANDIDATES["xapp"])
        lsrc = work / "xapp-src"
        if lsrc.exists():
            shutil.rmtree(lsrc)
        extract_tar(ltar, lsrc)
        lstage = work / "xapp-stage"
        if lstage.exists():
            shutil.rmtree(lstage)
        meson_install(lsrc, lstage, [
            "--libdir=/usr/lib64", "-Dapp-lib-only=true", "-Dvapi=false",
            "-Dgtk-layer-shell=disabled", "-Dintrospection=true",
        ])
        privlib = stage / "usr/lib64" / project
        privlib.mkdir(parents=True, exist_ok=True)
        for so in sorted((lstage / "usr/lib64").glob("libxapp.so*")):
            copy_preserving(so, privlib / so.name)
        copy_preserving(lstage / "usr/lib64/girepository-1.0/XApp-1.0.typelib",
                        privlib / "girepository-1.0/XApp-1.0.typelib")
        schema_dst = payload / "glib-2.0/schemas"
        copy_preserving(lstage / "usr/share/glib-2.0/schemas/org.x.apps.gschema.xml",
                        schema_dst / "org.x.apps.gschema.xml")
        comp = shutil.which("glib-compile-schemas")
        if comp:
            subprocess.run([comp, str(schema_dst)], check=False)
        bundled_lib = True

    # Wrap every installed /usr/bin launcher (single-app projects have one,
    # clockenstein has calendar/clocks/daemon/agent/cli).
    launchers = sorted(p for p in (stage / "usr/bin").iterdir() if p.is_file() and not p.is_symlink()) if (stage / "usr/bin").is_dir() else []
    if not launchers:
        # xepub installs a shell launcher that calls usr/share/xepub/main.py
        launchers = []
    for orig in launchers:
        name = orig.name
        real_dst = payload / "bin" / name
        real_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(orig, real_dst)
        real_dst.chmod(0o755)
        wrapper_lines = [
            "#!/bin/sh",
            f'export PYTHONPATH="/usr/share/{project}/python${{PYTHONPATH:+:$PYTHONPATH}}"',
            f'export XDG_DATA_DIRS="/usr/share/{project}:${{XDG_DATA_DIRS:-/usr/local/share:/usr/share}}"',
        ]
        if bundled_lib:
            wrapper_lines.append(
                f'export GI_TYPELIB_PATH="/usr/lib64/{project}/girepository-1.0${{GI_TYPELIB_PATH:+:$GI_TYPELIB_PATH}}"')
            wrapper_lines.append(
                f'export LD_LIBRARY_PATH="/usr/lib64/{project}${{LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}}"')
        # Original launchers are `#!/usr/bin/python3` scripts; the xepub one is
        # `/bin/sh` exec'ing python3 with an absolute @xepub_dir@ path. Run them
        # via the interpreter with the wrapper environment, preserving arguments.
        first = orig.read_bytes().split(b"\n", 1)[0]
        if b"python" in first:
            wrapper_lines.append(f'exec /usr/bin/python3 /usr/share/{project}/bin/{name} "$@"')
        else:
            wrapper_lines.append(f'exec /bin/sh /usr/share/{project}/bin/{name} "$@"')
        orig.write_text("\n".join(wrapper_lines) + "\n")
        orig.chmod(0o755)
        log(f"wrapped launcher /usr/bin/{name}")
    log(f"private payload installed for {project} ({fmt})")


def smoke_import(project: str, stage: Path, fmt: str):
    meta = PROJECTS[project]
    payload_py = stage / "usr/share" / project / "python"
    env = dict(os.environ)
    env.pop("DISPLAY", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if meta.get("flat_layout"):
        # clockenstein/xepub install modules under /usr/share/<project>/ (not
        # a Python package); check the configured modules import cleanly.
        app_dir = stage / "usr/share" / project
        parts = [str(payload_py), str(app_dir), str(app_dir / "calendar"),
                 str(app_dir / "daemon"), str(app_dir / "agent")]
        try:
            parts.insert(1, str(find_app_site(stage, project)))
        except FileNotFoundError:
            pass
        env["PYTHONPATH"] = ":".join(parts)
        modules = meta.get("smoke_modules") or [project]
    else:
        site = find_app_site(stage, project)
        env["PYTHONPATH"] = f"{payload_py}:{site}"
        modules = [f"{project}.application"]
    if fmt == "rpm":
        env["GI_TYPELIB_PATH"] = str(stage / f"usr/lib64/{project}/girepository-1.0")
        env["LD_LIBRARY_PATH"] = str(stage / f"usr/lib64/{project}")
    code = "import " + ", ".join(modules) + f"; print('import-ok {project}')"
    out = capture([sys.executable, "-c", code], env=env)
    log(out.strip())


def installed_size_kib(stage: Path):
    total = 0
    for root, _dirs, files in os.walk(stage):
        for f in files:
            p = Path(root) / f
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return total // 1024


def clean_pycache(stage: Path):
    for cache in stage.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)
    for pyc in stage.rglob("*.pyc"):
        pyc.unlink(missing_ok=True)


def assemble_deb(project, meta, version, stage, outdir):
    arch = capture(["dpkg", "--print-architecture"]).strip()
    control_dir = stage / "DEBIAN"
    if control_dir.exists():
        shutil.rmtree(control_dir)
    control_dir.mkdir(parents=True)
    depends = ",\n ".join(meta["deb_depends"])
    lines = [
        f"Package: {project}",
        f"Version: {version}",
        f"Section: {meta['section']}",
        "Priority: optional",
        f"Architecture: {arch}",
        "Maintainer: xapps maintainers <xapps@localhost>",
        f"Installed-Size: {installed_size_kib(stage)}",
        "Depends: " + depends,
    ]
    if meta["deb_recommends"]:
        lines.append("Recommends: " + ", ".join(meta["deb_recommends"]))
    if project == "velocitty":
        lines.append("Provides: x-terminal-emulator")
    lines.append(f"Description: {meta['summary']}")
    lines.append(f" {meta['long']}")
    lines.append(" Homepage: https://github.com/xapp-project/" + project)
    (control_dir / "control").write_text("\n".join(lines) + "\n")

    postinst = """#!/bin/sh
set -e
#DEBHELPER#
if [ -x /usr/bin/glib-compile-schemas ]; then
    glib-compile-schemas /usr/share/glib-2.0/schemas 2>/dev/null || true
fi
if [ -d /usr/share/icons/hicolor ] && command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t /usr/share/icons/hicolor 2>/dev/null || true
fi
if [ -d /usr/share/applications ] && command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications 2>/dev/null || true
fi
"""
    if project == "velocitty":
        postinst += """if [ "$1" = "configure" ]; then
    update-alternatives --install /usr/bin/x-terminal-emulator x-terminal-emulator /usr/bin/velocitty 50
fi
"""
    postinst += "exit 0\n"
    (control_dir / "postinst").write_text(postinst)

    if project == "velocitty":
        prerm = """#!/bin/sh
set -e
#DEBHELPER#
if [ "$1" = "remove" ] || [ "$1" = "deconfigure" ]; then
    update-alternatives --remove x-terminal-emulator /usr/bin/velocitty
fi
exit 0
"""
        (control_dir / "prerm").write_text(prerm)
        (control_dir / "prerm").chmod(0o755)
    (control_dir / "postinst").chmod(0o755)
    outdir.mkdir(parents=True, exist_ok=True)
    out = outdir / f"{project}_{version}_{arch}.deb"
    run(["dpkg-deb", "--build", "--root-owner-group", str(stage), str(out)])
    return out


def stage_file_list(stage: Path, project: str = ""):
    dirs, files = [], []
    for root, dirnames, filenames in os.walk(stage):
        for d in dirnames:
            p = Path(root) / d
            if p.is_symlink():
                files.append(p)
            else:
                dirs.append(p)
        for f in filenames:
            files.append(Path(root) / f)
    to_abs = lambda p: "/" + str(p.relative_to(stage))

    def owned_dir(a: str) -> bool:
        # Only own app-private directories; shared system dirs are owned by
        # the filesystem/other packages and must not be claimed here.
        return (
            a == f"/usr/share/{project}" or a.startswith(f"/usr/share/{project}/")
            or a == f"/usr/lib64/{project}" or a.startswith(f"/usr/lib64/{project}/")
            or f"/{project}/" in a.replace("/site-packages/", "/X/")
            or a.endswith(f"/{project}")
        )

    return sorted(a for a in (to_abs(p) for p in dirs) if owned_dir(a)), sorted(to_abs(p) for p in files)


def assemble_rpm(project, meta, version, stage, work, outdir):
    arch = capture(["rpm", "--eval", "%{_arch}"]).strip()
    dirs, files = stage_file_list(stage, project)
    requires = "\n".join(f"Requires: {r}" for r in meta["rpm_requires"])
    recommends = "\n".join(f"Recommends: {r}" for r in meta["rpm_recommends"])
    provides = "Provides: x-terminal-emulator\n" if project == "velocitty" else ""
    file_lines = "\n".join(f'%dir {json.dumps(d)}' for d in dirs)
    file_lines += "\n" + "\n".join(json.dumps(f) for f in files)
    post = """if [ -x /usr/bin/glib-compile-schemas ]; then
    glib-compile-schemas /usr/share/glib-2.0/schemas 2>/dev/null || true
fi
if [ -d /usr/share/icons/hicolor ] && [ -x /usr/bin/gtk-update-icon-cache ]; then
    gtk-update-icon-cache -q -t /usr/share/icons/hicolor 2>/dev/null || true
fi
if [ -d /usr/share/applications ] && [ -x /usr/bin/update-desktop-database ]; then
    update-desktop-database -q /usr/share/applications 2>/dev/null || true
fi
"""
    postun = post
    if project == "velocitty":
        post += """if [ -x /usr/sbin/alternatives ]; then
    /usr/sbin/alternatives --install /usr/bin/x-terminal-emulator x-terminal-emulator /usr/bin/velocitty 50
fi
"""
        postun += """if [ "$1" = 0 ] && [ -x /usr/sbin/alternatives ]; then
    /usr/sbin/alternatives --remove x-terminal-emulator /usr/bin/velocitty
fi
"""
    spec = f"""Name:           {project}
Version:        {version}
Release:        1%{{?dist}}
Summary:        {meta['summary']}
License:        GPL-3.0-or-later
URL:            https://github.com/xapp-project/{project}
{requires}
{recommends}
{provides}
%description
{meta['long']}

%prep
true

%build
true

%install
mkdir -p %{{buildroot}}
cp -a %{{stage_dir}}/. %{{buildroot}}/

%post
{post}
%postun
{postun}
%files
%defattr(-,root,root,-)
{file_lines}

%changelog
* Sat Dec 19 2026 xapps packager <xapps@localhost> - {version}-1
- Initial package
"""
    topdir = work / "rpmbuild"
    spec_path = work / f"{project}.spec"
    spec_path.write_text(spec)
    rpmdir = topdir / "RPMS"
    run([
        "rpmbuild", "--define", f"_topdir {topdir}", "--define", f"_rpmdir {rpmdir}",
        "--define", f"stage_dir {stage}", "--undefine", "py_auto_byte_compile", "-bb", str(spec_path),
    ])
    built = sorted(rpmdir.rglob(f"{project}-{version}-1*.rpm"))
    if not built:
        raise RuntimeError("rpmbuild produced no rpm")
    outdir.mkdir(parents=True, exist_ok=True)
    out = outdir / built[-1].name
    shutil.copy2(built[-1], out)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True, choices=sorted(PROJECTS))
    ap.add_argument("--format", required=True, choices=["deb", "rpm"])
    ap.add_argument("--repo", default="/repo")
    ap.add_argument("--work", default="")
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    src_dir = repo / "downloads/src"
    work = Path(args.work) if args.work else Path(f"/tmp/xapps-build/{args.project}-{args.format}")
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    stage = work / "stage"
    stage.mkdir(parents=True)
    outdir = repo / "out"
    meta = PROJECTS[args.project]

    app_src = work / "app-src"
    extract_tar(project_tar(src_dir, args.project), app_src)
    upstream_version = meson_version(app_src)
    version = build_version(args.project, upstream_version)
    log(f"{args.project} upstream={upstream_version} package-version={version} format={args.format}")

    extra = ["--sysconfdir=/etc"] + (["--libdir=/usr/lib64"] if args.format == "rpm" else [])
    meson_install(app_src, stage, extra)
    if args.format == "rpm":
        relocate_rpm_python_module(stage, args.project)
    launcher = stage / f"usr/bin/{args.project}"
    if launcher.is_file():
        launcher.chmod(0o755)

    install_private_payload(work, src_dir, stage, args.project, args.format, meta)
    smoke_import(args.project, stage, args.format)
    clean_pycache(stage)

    if args.format == "deb":
        out = assemble_deb(args.project, meta, version, stage, outdir)
    else:
        out = assemble_rpm(args.project, meta, version, stage, work, outdir)
    print(f"ARTIFACT {out}")
    log(f"built {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
