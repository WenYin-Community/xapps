#!/usr/bin/env python3
"""Decide which project(s) need a new release and emit build/release matrices.

Runs on the GitHub Actions runner. Discovery is based on upstream semver tags
and existing per-project GitHub Releases (tags ``<project>-v<upstream>.<date>``).
Writes ``include`` (project x format x arch), ``releases`` and ``has_work`` to
GITHUB_OUTPUT.
"""
import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone

PROJECTS = {
    "superlight": "xapp-project/superlight",
    "velocitty": "xapp-project/velocitty",
    "unfold": "xapp-project/unfold",
    "clockenstein": "xapp-project/clockenstein",
    "xepub": "xapp-project/xepub",
}
SEMVER = re.compile(r"^[0-9]+(\.[0-9]+)+$")
TAG_RE = re.compile(r"^(" + "|".join(PROJECTS) + r")-v(.+)$")
DATE_RE = re.compile(r"^(.+)\.(\d{8})$")
CST = timezone(timedelta(hours=8))


def run(cmd):
    return subprocess.run(cmd, check=True, text=True, stdout=subprocess.PIPE).stdout.strip()


def latest_tag(repo):
    out = run(["git", "ls-remote", "--tags", "--refs", f"https://github.com/{repo}.git"])
    tags = [line.split("/")[-1] for line in out.splitlines()]
    sem = sorted((t for t in tags if SEMVER.match(t)), key=lambda s: [int(x) for x in s.split(".")])
    if not sem:
        raise SystemExit(f"ERROR: no semver tag found for {repo}")
    return sem[-1]


def existing_releases(only_assets=True):
    """Tags of releases; by default only ones carrying assets count."""
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if not repo:
        return set()
    out = run(["gh", "api", f"repos/{repo}/releases", "--paginate"])
    rows = json.loads(out or "[]")
    if only_assets:
        rows = [r for r in rows if r.get("assets")]
    return {r.get("tag_name", "") for r in rows}


def today():
    explicit = os.environ.get("BUILD_DATE", "").strip()
    if explicit:
        return explicit[1:] if explicit.lower().startswith("v") else explicit
    return datetime.now(CST).strftime("%Y%m%d")


def main():
    event = os.environ.get("EVENT_NAME", "")
    ref = os.environ.get("REF_NAME", "")
    project_input = (os.environ.get("INPUT_PROJECT") or "all").strip()
    force = os.environ.get("INPUT_FORCE", "").strip().lower() == "true"
    date = today()

    selected = list(PROJECTS) if project_input == "all" else [project_input]
    for p in selected:
        if p not in PROJECTS:
            raise SystemExit(f"ERROR: unknown project {p!r}")

    items = []
    match = TAG_RE.match(ref) if event == "push" else None
    if match:
        project, rest = match.groups()
        dm = DATE_RE.match(rest)
        if dm:
            upstream, date = dm.groups()
        else:
            upstream = rest
        already = existing_releases(only_assets=False)
        if ref in already and not force:
            print(f"skip {project}: tag {ref} already has a release")
        else:
            items.append({"project": project, "upstream": upstream, "date": date})
    else:
        releases = existing_releases()
        for project in selected:
            upstream = latest_tag(PROJECTS[project])
            prefix = f"{project}-v{upstream}."
            exists = any(t == f"{project}-v{upstream}" or t.startswith(prefix) for t in releases)
            if exists and not force:
                print(f"skip {project}: upstream {upstream} already released")
                continue
            print(f"release {project}: upstream {upstream}")
            items.append({"project": project, "upstream": upstream, "date": date})

    include = []
    releases = []
    for it in items:
        version = f"{it['upstream']}.{it['date']}"
        entry = {**it, "version": version, "tag": f"{it['project']}-v{version}"}
        releases.append(entry)
        for fmt in ("deb", "rpm"):
            for arch in ("amd64", "arm64"):
                include.append({**entry, "format": fmt, "arch": arch})

    sentinel = {"project": "none", "upstream": "", "version": "", "date": "", "tag": "", "format": "", "arch": ""}
    has_work = bool(items)
    if not include:
        include = [sentinel]
        releases = [sentinel]

    with open(os.environ["GITHUB_OUTPUT"], "a") as fh:
        fh.write(f"include={json.dumps(include)}\n")
        fh.write(f"releases={json.dumps(releases)}\n")
        fh.write(f"has_work={'true' if has_work else 'false'}\n")
    print("has_work:", has_work)


if __name__ == "__main__":
    main()
