#!/usr/bin/env python3
"""Build a single deb/rpm/AppImage per project.

Runs inside a Debian 13 (deb, AppImage) or Rocky Linux 10 (rpm) container.
The host wrapper (scripts/build.sh) prepares the container and mounts the
repository at /repo. All downloads live in <repo>/downloads/src.

Each output package is self-contained with respect to dependencies that are
missing on the target baseline (python-xapp 3.x, xapp-symbolic-icons, and on
el10 also the libxapp C library/typelib built from the upstream tag).
"""
import argparse
import fnmatch
import json
import os
import platform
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
        "apt_packages": [
            "python3", "python3-gi", "python3-gi-cairo", "python3-cairo",
            "python3-setproctitle", "gir1.2-gtk-3.0", "gir1.2-xapp-1.0",
            "gir1.2-upowerglib-1.0", "gir1.2-flatpak-1.0", "gir1.2-graphene-1.0",
            "gir1.2-pango-1.0", "gir1.2-gdkpixbuf-2.0",
            "adwaita-icon-theme", "hicolor-icon-theme", "librsvg2-common",
            "dconf-gsettings-backend",
        ],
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
        "apt_packages": [
            "python3", "python3-gi", "python3-setproctitle",
            "gir1.2-gtk-4.0", "gir1.2-adw-1", "gir1.2-vte-3.91",
            "gir1.2-graphene-1.0", "gir1.2-pango-1.0", "gir1.2-gdkpixbuf-2.0",
            "adwaita-icon-theme", "hicolor-icon-theme", "librsvg2-common",
            "dconf-gsettings-backend",
        ],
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
        "apt_packages": [
            "python3", "python3-gi", "python3-setproctitle",
            "gir1.2-gtk-3.0", "gir1.2-xapp-1.0", "7zip",
            "gir1.2-graphene-1.0", "gir1.2-pango-1.0", "gir1.2-gdkpixbuf-2.0",
            "adwaita-icon-theme", "hicolor-icon-theme", "librsvg2-common",
            "dconf-gsettings-backend",
        ],
    },
}

# tarball file names accepted in downloads/src (canonical first, legacy after)
TAR_CANDIDATES = {
    "xapp": ["xapp.tar.gz", "xlib.tar.gz"],
    "python-xapp": ["python-xapp.tar.gz", "pxapp3.tar.gz"],
    "xapp-symbolic-icons": ["xapp-symbolic-icons.tar.gz", "xsi.tar.gz"],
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


def copy_tree_contents(src: Path, dst: Path):
    for root, dirs, files in os.walk(src):
        for name in dirs + files:
            s = Path(root) / name
            if Path(root) == src and name in dirs:
                continue  # handled below recursively via copytree
            copy_preserving(s, dst / s.relative_to(src))


def find_app_site(stage: Path, project: str) -> Path:
    for cand in stage.rglob(f"{project}/__init__.py"):
        return cand.parent.parent
    raise FileNotFoundError(f"app module dir for {project} not found under stage")


def overlay_python_xapp(work: Path, src_dir: Path, site_parent: Path, minimal: bool):
    tar = find_tar(src_dir, TAR_CANDIDATES["python-xapp"])
    dest = work / "python-xapp-src"
    if dest.exists():
        shutil.rmtree(dest)
    extract_tar(tar, dest)
    xapp_src = dest / "xapp"
    xapp_dst = site_parent / "xapp"
    xapp_dst.mkdir(parents=True, exist_ok=True)
    if minimal:
        for sub in ("util", "threading"):
            copy_preserving(xapp_src / sub, xapp_dst / sub)
    else:
        copy_preserving(xapp_src, xapp_dst)
        (xapp_dst / "__init__.py").exists() or log("warning: xapp/__init__.py missing")


def overlay_xsi(work: Path, src_dir: Path, stage: Path):
    tar = find_tar(src_dir, TAR_CANDIDATES["xapp-symbolic-icons"])
    dest = work / "xsi-src"
    if dest.exists():
        shutil.rmtree(dest)
    extract_tar(tar, dest)
    meson_install(dest, stage, [])


def build_xapp_lib(work: Path, src_dir: Path, stage: Path):
    tar = find_tar(src_dir, TAR_CANDIDATES["xapp"])
    src = work / "xapp-src"
    if src.exists():
        shutil.rmtree(src)
    extract_tar(tar, src)
    stage2 = work / "xapp-stage"
    if stage2.exists():
        shutil.rmtree(stage2)
    meson_install(src, stage2, [
        "--libdir=/usr/lib64", "-Dapp-lib-only=true", "-Dvapi=false",
        "-Dgtk-layer-shell=disabled", "-Dintrospection=true",
    ])
    keep = [
        "usr/lib64/libxapp.so", "usr/lib64/libxapp.so.1",
    ]
    # versioned actual file libxapp.so.<ver>
    for p in sorted((stage2 / "usr/lib64").glob("libxapp.so*")):
        keep.append(str(p.relative_to(stage2)))
    keep += [
        "usr/lib64/girepository-1.0/XApp-1.0.typelib",
        "usr/share/glib-2.0/schemas/org.x.apps.gschema.xml",
    ]
    for p in stage2.rglob("gi/overrides/XApp.py"):
        keep.append(str(p.relative_to(stage2)))
    for rel in sorted(set(keep)):
        s = stage2 / rel
        if s.exists() or s.is_symlink():
            copy_preserving(s, stage / rel)
            log(f"bundled xapp: {rel}")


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


def install_private_payload(work: Path, src_dir: Path, stage: Path, project: str, fmt: str):
    """Bundle shared deps privately so packages can be co-installed.

    python-xapp, xsi icons (and, on el10, libxapp) live under
    usr/share/<project>/ (usr/lib64/<project>/ for el10 libxapp). The
    launcher becomes a shell wrapper prepending the private locations.
    """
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
    if fmt == "deb":
        copy_preserving(xapp_src / "__init__.py", xapp_dst / "__init__.py")
        for sub in ("util", "threading"):
            copy_preserving(xapp_src / sub, xapp_dst / sub)
    else:
        copy_preserving(xapp_src, xapp_dst)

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
    if fmt == "rpm" and project in ("superlight", "unfold"):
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

    orig = stage / f"usr/bin/{project}"
    real_dst = payload / "bin" / project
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
    wrapper_lines.append(f'exec /usr/bin/python3 /usr/share/{project}/bin/{project} "$@"')
    orig.write_text("\n".join(wrapper_lines) + "\n")
    orig.chmod(0o755)
    log(f"private payload installed for {project} ({fmt})")


def smoke_import(project: str, stage: Path, fmt: str):
    site = find_app_site(stage, project)
    payload_py = stage / "usr/share" / project / "python"
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{payload_py}:{site}"
    env.pop("DISPLAY", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if fmt == "rpm":
        env["GI_TYPELIB_PATH"] = str(stage / f"usr/lib64/{project}/girepository-1.0")
        env["LD_LIBRARY_PATH"] = str(stage / f"usr/lib64/{project}")
    code = f"import {project}.application; print('import-ok {project}')"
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


def cached_closure_packages(roots):
    try:
        out = capture([
            "apt-cache", "depends", "--recurse", "--no-recommends", "--no-suggests",
            "--no-conflicts", "--no-breaks", "--no-replaces", "--no-enhances", *roots,
        ])
    except subprocess.CalledProcessError:
        return list(roots)
    pkgs = set(roots)
    for line in out.splitlines():
        line = line.strip()
        if not line or line.startswith(("|", "<", "[")):
            continue
        for kind in ("Depends:", "PreDepends:"):
            if line.startswith(kind):
                name = line[len(kind):].strip().split()[0]
                if not name.startswith("<"):
                    pkgs.add(name)
        if ":" not in line and " " not in line:
            pkgs.add(line.split()[0])
    valid = []
    for p in sorted(pkgs):
        r = subprocess.run(["dpkg", "-s", p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode == 0:
            valid.append(p)
    return valid or list(roots)


SKIP_PREFIXES = (
    "/usr/share/doc/", "/usr/share/man/", "/usr/share/lintian/",
    "/usr/include/", "/usr/share/gtk-doc/", "/usr/share/gir-1.0/",
    "/etc/", "/var/",
)


def copy_dpdpkg_files(pkg, appdir: Path):
    out = capture(["dpkg", "-L", pkg])
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("/"):
            continue
        if line.startswith(SKIP_PREFIXES) or line.endswith(".a"):
            continue
        if any(fnmatch.fnmatch(Path(line).name, pat) for pat in GLIBC_PRUNE):
            continue
        if "/pkgconfig/" in line or "/share/doc/" in line:
            continue
        src = Path(line)
        dst = appdir / line.lstrip("/")
        try:
            if src.is_symlink():
                copy_preserving(src, dst)
            elif src.is_dir():
                dst.mkdir(parents=True, exist_ok=True)
            elif src.is_file():
                copy_preserving(src, dst)
        except FileNotFoundError:
            continue


GRAPHICS_PRUNE = [
    "libGL*", "libEGL*", "libgbm*", "libdrm*", "libglapi*", "libglvnd*",
    "libGLES*", "libOpenGL*", "libwayland-egl*", "libxcb-dri*", "libxcb-glx*",
    "libxcb-present*", "libLLVM*", "libgallium*", "libz3*", "libmesa*",
    "libvulkan_*", "libVkLayer*",
]

# Host libc/loader files must never be bundled: mixing the build distro's
# glibc with the host's ld-linux crashes on other distros (e.g. Fedora 45).
GLIBC_PRUNE = [
    "libc.so*", "libc-*.so", "ld-linux*.so*", "ld-*.so*", "libm.so*", "libmvec.so*",
    "libdl.so*", "libpthread.so*", "librt.so*", "libresolv.so*", "libnsl.so*",
    "libutil.so*", "libanl.so*", "libBrokenLocale.so*", "libthread_db.so*",
    "libnss_*.so*",
]

# Directories that must never be bundled (host services / driver stacks).
PRUNE_DIRS = [
    "usr/sbin", "usr/lib/dbus-1.0",
    "usr/lib/x86_64-linux-gnu/systemd", "usr/lib/x86_64-linux-gnu/dri",
    "usr/lib/x86_64-linux-gnu/vulkan", "usr/lib/x86_64-linux-gnu/gio/modules/systemd",
]


def prune_appdir(appdir: Path, python_bin: str, keep_bins=()):
    for junk in ("bin", "boot", "dev", "etc", "home", "var", "root", "tmp",
                 "mnt", "media", "srv", "opt", "lib", "lib64", "sbin"):
        target = appdir / junk
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target, ignore_errors=True)
        elif target.is_symlink() or target.exists():
            target.unlink(missing_ok=True)
    bindir = appdir / "usr/bin"
    keep = {"python3", python_bin, "7z", *keep_bins}
    if bindir.is_dir():
        for p in list(bindir.iterdir()):
            if p.name not in keep:
                p.unlink() if (p.is_file() or p.is_symlink()) else shutil.rmtree(p)
    for rel in PRUNE_DIRS:
        target = appdir / rel
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
    for libroot in (appdir / "usr/lib").glob("*"):
        if not libroot.is_dir():
            continue
        for p in list(libroot.rglob("*")):
            if any(fnmatch.fnmatch(p.name, pat) for pat in GLIBC_PRUNE + GRAPHICS_PRUNE):
                if p.is_dir() and not p.is_symlink():
                    shutil.rmtree(p, ignore_errors=True)
                elif p.exists() or p.is_symlink():
                    p.unlink(missing_ok=True)
    # drop dangling relative symlinks left behind by pruning, clear
    # setuid/setgid bits (AppImages are mounted nosuid), ensure a+rX
    for root, dirs, files in os.walk(appdir):
        for name in dirs + files:
            p = Path(root) / name
            try:
                mode = p.lstat().st_mode
            except OSError:
                continue
            if p.is_symlink():
                target = os.readlink(p)
                if not os.path.isabs(target) and not (p.parent / target).exists():
                    p.unlink(missing_ok=True)
                continue
            try:
                p.chmod((mode & ~0o6000) | (0o555 if p.is_dir() else 0o444) | (mode & 0o111))
            except OSError:
                pass
    for cache in appdir.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)
    for p in appdir.rglob("*.pyc"):
        p.unlink(missing_ok=True)


def fix_pixbuf_cache(appdir: Path):
    loader_dirs = list(appdir.glob("usr/lib/*/gdk-pixbuf-2.0/*/loaders"))
    if not loader_dirs:
        return None
    loaders = loader_dirs[0]
    modules = sorted(str(p) for p in loaders.glob("*.so"))
    if not modules:
        return None
    tool = None
    for cand in ("gdk-pixbuf-query-loaders", "gdk-pixbuf-query-loaders-64"):
        tool = shutil.which(cand)
        if tool:
            break
    if not tool:
        found = list(appdir.glob("usr/lib/*/gdk-pixbuf-2.0/gdk-pixbuf-query-loaders*"))
        tool = str(found[0]) if found else None
    if not tool:
        log("warning: gdk-pixbuf-query-loaders not found; AppImage image loaders may not work")
        return None
    out = capture([tool, *modules])
    prefix = str(appdir) + "/"
    lines = []
    for line in out.splitlines():
        if line.startswith('"') and prefix in line:
            # Runtime mount path differs from the build path; AppRun expands
            # @APPDIR@ to the actual location before pointing gdk-pixbuf at it.
            line = line.replace(prefix, "@APPDIR@/")
        lines.append(line)
    (loaders.parent / "loaders.cache").write_text("\n".join(lines) + "\n")
    return loaders


def appimage_env(root: Path, python_bin: str):
    triplets = list((root / "usr/lib").glob("*-linux-gnu")) if (root / "usr/lib").exists() else []
    libdir = triplets[0] if triplets else root / "usr/lib"
    env = {
        "PYTHONHOME": str(root / "usr"),
        "PYTHONPATH": str(root / "usr/lib/python3/dist-packages"),
        "LD_LIBRARY_PATH": str(libdir),
        "GI_TYPELIB_PATH": str(libdir / "girepository-1.0"),
        "GSETTINGS_SCHEMA_DIR": str(root / "usr/share/glib-2.0/schemas"),
        "XDG_DATA_DIRS": str(root / "usr/share"),
    }
    pix = list(libdir.glob("gdk-pixbuf-2.0/*/loaders"))
    if pix:
        env["GDK_PIXBUF_MODULEDIR"] = str(pix[0])
        env["GDK_PIXBUF_MODULE_FILE"] = str(pix[0].parent / "loaders.cache")
    gio = libdir / "gio/modules"
    if gio.is_dir():
        env["GIO_MODULE_DIR"] = str(gio)
    return env


def assemble_appimage(project, meta, version, stage, work, outdir, repo: Path):
    appdir = work / "AppDir"
    if appdir.exists():
        shutil.rmtree(appdir)
    appdir.mkdir(parents=True)
    python_bin = f"python{sys.version_info.major}.{sys.version_info.minor}"

    for pkg in cached_closure_packages(meta["apt_packages"]):
        log(f"appimage: copying package {pkg}")
        copy_dpdpkg_files(pkg, appdir)

    # overlay application install (usr/ tree)
    copy_preserving(stage / "usr", appdir / "usr")

    # xapp schema (system libxapp1 may not ship it in every distro)
    xapp_tar = find_tar(repo / "downloads/src", TAR_CANDIDATES["xapp"])
    xsrc = work / "xapp-schema-src"
    if xsrc.exists():
        shutil.rmtree(xsrc)
    extract_tar(xapp_tar, xsrc)
    schema_src = xsrc / "schemas/org.x.apps.gschema.xml"
    if schema_src.is_file():
        copy_preserving(schema_src, appdir / "usr/share/glib-2.0/schemas/org.x.apps.gschema.xml")
    schemas = appdir / "usr/share/glib-2.0/schemas"
    if schemas.is_dir() and (schemas.glob("*.gschema.xml")):
        run(["glib-compile-schemas", str(schemas)])

    fix_pixbuf_cache(appdir)
    prune_appdir(appdir, python_bin, keep_bins=(project,))
    launcher = appdir / f"usr/bin/{project}"
    if not launcher.is_file():
        raise RuntimeError(f"AppDir launcher missing after prune: {launcher}")
    leftover_glibc = [str(p) for p in appdir.rglob("*") if p.is_file() and any(fnmatch.fnmatch(p.name, pat) for pat in GLIBC_PRUNE)]
    if leftover_glibc:
        raise RuntimeError(f"AppDir contains bundled glibc files: {leftover_glibc[:5]}")

    # desktop entry + icon at AppDir root
    desktop_src = appdir / f"usr/share/applications/{meta['desktop_id']}.desktop"
    if not desktop_src.is_file():
        raise FileNotFoundError(f"desktop file not found: {desktop_src}")
    copy_preserving(desktop_src, appdir / f"{meta['desktop_id']}.desktop")
    icon_src = appdir / f"usr/share/icons/hicolor/scalable/apps/{project}.svg"
    if icon_src.is_file():
        copy_preserving(icon_src, appdir / f"{project}.svg")
        png_dst = appdir / f"{project}.png"
        code = (
            "import gi\n"
            "gi.require_version('GdkPixbuf', '2.0')\n"
            "from gi.repository import GdkPixbuf\n"
            f"pb = GdkPixbuf.Pixbuf.new_from_file_at_scale({str(icon_src)!r}, 256, 256, True)\n"
            f"pb.savev({str(png_dst)!r}, 'png', [], [])\n"
        )
        try:
            subprocess.run([sys.executable, "-c", code], check=True)
            link = appdir / ".DirIcon"
            if link.exists() or link.is_symlink():
                link.unlink()
            link.symlink_to(f"{project}.png")
        except Exception as exc:
            log(f"warning: PNG icon generation failed: {exc}")

    apprun = f"""#!/bin/sh
HERE="$(cd "$(dirname "$0")" && pwd)"
export PYTHONHOME="$HERE/usr"
export PYTHONPATH="$HERE/usr/lib/python3/dist-packages${{PYTHONPATH:+:$PYTHONPATH}}"
LIBDIR="$(echo $HERE/usr/lib/*-linux-gnu)"
export LD_LIBRARY_PATH="$LIBDIR${{LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}}"
export GI_TYPELIB_PATH="$LIBDIR/girepository-1.0"
export GSETTINGS_SCHEMA_DIR="$HERE/usr/share/glib-2.0/schemas"
export XDG_DATA_DIRS="$HERE/usr/share${{XDG_DATA_DIRS:+:$XDG_DATA_DIRS}}"
PIXDIR="$(echo $LIBDIR/gdk-pixbuf-2.0/*/loaders)"
if [ -d "$PIXDIR" ]; then
  export GDK_PIXBUF_MODULEDIR="$PIXDIR"
  CACHE="$(dirname "$PIXDIR")/loaders.cache"
  if [ -f "$CACHE" ]; then
    CACHE_OUT="${{TMPDIR:-/tmp}}/xapps-{project}-${{USER:-user}}-loaders.cache"
    sed "s|@APPDIR@|$HERE|g" "$CACHE" > "$CACHE_OUT" 2>/dev/null || true
    [ -s "$CACHE_OUT" ] && export GDK_PIXBUF_MODULE_FILE="$CACHE_OUT" || export GDK_PIXBUF_MODULE_FILE="$CACHE"
  fi
fi
if [ -d "$LIBDIR/gio/modules" ]; then
  export GIO_MODULE_DIR="$LIBDIR/gio/modules"
fi
export PATH="$HERE/usr/bin:$PATH"
exec "$HERE/usr/bin/{python_bin}" "$HERE/usr/bin/{project}" "$@"
"""
    (appdir / "AppRun").write_text(apprun)
    (appdir / "AppRun").chmod(0o755)

    machine = platform.machine()
    tool_arch = {"x86_64": "x86_64", "aarch64": "aarch64"}.get(machine, machine)
    tool = find_tar(repo / "downloads/tools", [f"appimagetool-{tool_arch}.AppImage"])
    outdir.mkdir(parents=True, exist_ok=True)
    deb_arch = capture(["dpkg", "--print-architecture"]).strip() if shutil.which("dpkg") else machine
    out = outdir / f"{project}-{version}-{deb_arch}.AppImage"
    env = dict(os.environ)
    env["APPIMAGE_EXTRACT_AND_RUN"] = "1"
    env["ARCH"] = tool_arch
    log(f"appimagetool -> {out}")
    subprocess.run([str(tool), "--no-appstream", str(appdir), str(out)], env=env, check=True)
    out.chmod(0o755)

    # smoke test: extract and import the app with the bundled interpreter
    smoke_dir = work / "appimage-smoke"
    if smoke_dir.exists():
        shutil.rmtree(smoke_dir)
    smoke_dir.mkdir(parents=True)
    subprocess.run([str(out), "--appimage-extract"], cwd=smoke_dir, check=True,
                   env={**os.environ, "APPIMAGE_EXTRACT_AND_RUN": "1"})
    root = smoke_dir / "squashfs-root"
    env2 = dict(os.environ)
    env2.update(appimage_env(root, python_bin))
    env2["PYTHONPATH"] = env2["PYTHONPATH"] + ":" + str(root / "usr/lib/python3/dist-packages")
    env2.pop("DISPLAY", None)
    code = f"import {project}.application; print('appimage-import-ok {project}')"
    res = subprocess.run([str(root / f"usr/bin/{python_bin}"), "-c", code],
                         env=env2, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    log(res.stdout.strip())
    if res.returncode != 0:
        raise RuntimeError(f"AppImage smoke import failed rc={res.returncode}")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True, choices=sorted(PROJECTS))
    ap.add_argument("--format", required=True, choices=["deb", "rpm", "appimage"])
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

    extra = ["--libdir=/usr/lib64"] if args.format == "rpm" else []
    meson_install(app_src, stage, extra)
    if args.format == "rpm":
        relocate_rpm_python_module(stage, args.project)
    launcher = stage / f"usr/bin/{args.project}"
    if launcher.is_file():
        launcher.chmod(0o755)

    if args.format == "appimage":
        site_parent = find_app_site(stage, args.project)
        overlay_python_xapp(work, src_dir, site_parent, minimal=False)
        overlay_xsi(work, src_dir, stage)
    else:
        install_private_payload(work, src_dir, stage, args.project, args.format)

    if args.format in ("deb", "rpm"):
        smoke_import(args.project, stage, args.format)
        clean_pycache(stage)

    if args.format == "deb":
        out = assemble_deb(args.project, meta, version, stage, outdir)
    elif args.format == "rpm":
        out = assemble_rpm(args.project, meta, version, stage, work, outdir)
    else:
        out = assemble_appimage(args.project, meta, version, stage, work, outdir, repo)
    print(f"ARTIFACT {out}")
    log(f"built {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
