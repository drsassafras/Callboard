#!/usr/bin/env python3
"""The check tools' versions, kept current: each tool's pin (the project's dev/tools.toml, else the install's
callboard/tools.toml) beside the newest release where it comes from (its ``upstream``: npm, pypi or github:<owner>/<repo>),
and a pin moved to it. The tools are the Integrations page's (callboard/catalog.py's tool_pins), every one: a package Node
loads that the project pins in its own package.json (DHTML's, its own install) is asked of npm like the rest, and moved
there with npm (npm install --save-exact in that folder), so its lock and node_modules move with it.

    callboard tool pins               each tool: its pin, the newest release, and how big the step is (patch, minor, major)
    callboard tool pins --move        the patch and minor steps moved (a major is a breaking release: named, not moved)
    callboard tool pins --move <id>   that one moved, a major too (read its changes first)

A step's size follows the tool's ``major``: how many leading numbers make a major release (1, the default: 2.x to 3.x;
Ruff's 2, its 0.x minors being its breaking ones). Moving a pin writes its ``version`` (and, for a release binary, each
platform's ``sha256`` of the new download) into the file in place, its comments kept; nothing is committed. The UI's
Integrations page shows the same, a tool's newer release on its row and an Update button (callboard/devui.py: /api/pins).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
import urllib.parse
import urllib.request

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import checks, home  # noqa: E402 — the pins' file, a download, its URL for a platform

ASK = 20   # seconds an upstream may take to answer
NPM_WAIT = 600   # seconds npm may take to move a project's own package (its install resolves the whole tree)
STABLE = re.compile(r"^v?(\d+(?:\.\d+)*)$")   # (a release: numbers only; a pre-release, -rc / b1 / .dev, is not one to pin)


def path(root: str) -> str:
    """The pins' file for the project at ``root``: its own dev/tools.toml, else the install's (as callboard/checks.py reads it)."""
    own = os.path.join(root, "dev", "tools.toml")
    return own if os.path.isfile(own) else os.path.join(home.LIB, "tools.toml")


def parse(version: str) -> tuple[int, ...] | None:
    """A stable version's numbers, or None where it isn't one (a pre-release, or not a version)."""
    m = STABLE.match(version.strip())
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


def step(pinned: str, newest: str, major: int = 1) -> str:
    """How big the move from the pin to the newest release is: "", "patch", "minor" or "major" ("" when it's no newer)."""
    a, b = parse(pinned), parse(newest)
    if a is None or b is None or b <= a:
        return ""
    width = max(len(a), len(b), major + 2)
    a, b = a + (0,) * (width - len(a)), b + (0,) * (width - len(b))
    if a[:major] != b[:major]:
        return "major"
    return "minor" if a[major] != b[major] else "patch"


def _json(url: str):
    headers = {"Accept": "application/json", "User-Agent": "callboard"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token and url.startswith("https://api.github.com/"):   # (GitHub's API answers 60 times an hour without one)
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=ASK) as r:   # (the package registries and GitHub's API: public facts)
        return json.loads(r.read(64 << 20))   # (PyPI's page of a package with many releases runs to megabytes)


def newest(tool: dict) -> str:
    """The newest release of the tool where its ``upstream`` says it comes from (pre-releases left out)."""
    up = str(tool.get("upstream") or "")
    pkg = str(tool.get("package") or "")
    if up == "npm":
        return str(_json(f"https://registry.npmjs.org/{urllib.parse.quote(pkg, safe='@')}/latest").get("version") or "")
    if up == "pypi":
        got = _json(f"https://pypi.org/pypi/{urllib.parse.quote(pkg)}/json")
        versions = [v for v, files in (got.get("releases") or {}).items() if parse(v) and files and not all(f.get("yanked") for f in files)]
        return max(versions, key=lambda v: parse(v) or ()) if versions else str((got.get("info") or {}).get("version") or "")
    if up.startswith("github:"):
        tag = str(_json(f"https://api.github.com/repos/{up[len('github:'):]}/releases/latest").get("tag_name") or "")
        return tag[1:] if tag[:1] == "v" else tag
    raise ValueError(f"no upstream to ask (upstream = {up!r}: npm, pypi or github:<owner>/<repo>)")


def look(root: str, only: str = "") -> list[dict]:
    """Each tool (or ``only`` that one): {"id", "name", "version", "newest", "step", "error"} — asked of its upstream now.
    The tools are the page's (callboard/catalog.py's tool_pins): the pins file's, and the project's own installs at
    their package.json's pins."""
    from callboard import catalog  # (here, not at the top: catalog reads the project as checks finds it)
    out = []
    for key, t in catalog.tool_pins(root).items():
        if only and key != only:
            continue
        row = {"id": key, "name": t["name"], "version": t["version"], "newest": "", "step": "", "error": ""}
        try:
            row["newest"] = newest(t)
            row["step"] = step(row["version"], row["newest"], int(t.get("major") or 1))
        except (OSError, ValueError, KeyError) as e:
            row["error"] = str(getattr(e, "reason", "") or e)
        out.append(row)
    return out


def move(root: str, key: str, version: str, fetch=None, run=None) -> str:
    """The pin of tool ``key`` moved to ``version`` in its file, in place (the file's comments and order kept): its
    ``version``, and for a release binary each platform's ``sha256`` of that version's download (fetched now and hashed,
    so the first run of it checks against what was seen here). A package the project pins in its own package.json is
    moved there with npm (_npm_move). The file's path."""
    fetch = fetch or checks.fetch
    if not parse(version):
        raise ValueError(f"{version!r} isn't a release's version")
    from callboard import catalog
    own = catalog.tool_pins(root).get(key) or {}
    if own.get("own"):
        return _npm_move(root, own, version, run or subprocess.run)
    file = path(root)
    with open(file, encoding="utf-8") as fh:
        text = fh.read()
    with open(file, "rb") as fh:
        tool = tomllib.load(fh).get(key)
    if not isinstance(tool, dict):
        raise ValueError(f"no [{key}] in {file}")
    sums = {plat: hashlib.sha256(fetch(checks.asset_url(tool, plat, version))).hexdigest() for plat in tool.get("assets") or {}} \
        if tool.get("get") == "release" else {}
    text = _set(text, key, "version", version)
    for plat, got in sums.items():
        text = _set(text, f"{key}.sha256", f'"{plat}"', got)
    with open(file + ".tmp", "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(file + ".tmp", file)
    return file


def _npm_move(root: str, tool: dict, version: str, run) -> str:
    """A package the project pins in its own package.json (``own``: its folder) moved to ``version`` there with npm, as
    the project's own upkeep moves it: npm install --save-exact in that folder, so its package-lock.json and node_modules
    move with it, the package kept in the section it's in. The package.json's path."""
    folder = os.path.join(root, tool["own"])
    if not shutil.which("npm"):
        raise ValueError(f"npm isn't installed: {tool['package']} is pinned in {os.path.join(tool['own'], 'package.json')}, moved with npm")
    want = f"{tool['package']}@{version}"
    try:
        got = run(["npm", "install", "--prefix", folder, "--save-exact", "--no-audit", "--no-fund", want],
                  capture_output=True, text=True, timeout=NPM_WAIT)
    except subprocess.TimeoutExpired:
        raise ValueError(f"npm took longer than {NPM_WAIT // 60} minutes to install {want}") from None
    if got.returncode:
        said = [ln.removeprefix("npm error ").strip() for ln in (got.stderr or got.stdout or "").splitlines() if ln.strip()]
        raise ValueError(f"npm couldn't install {want}: " + " ".join(said)[:300])
    return os.path.join(folder, "package.json")


def _set(text: str, table: str, name: str, value: str) -> str:
    """``name = "…"`` in [table] set to ``value``, the rest of the file as it was."""
    lines = text.split("\n")
    head = re.compile(r"^\s*\[([^\]]+)\]\s*(#.*)?$")
    inside = False
    for n, line in enumerate(lines):
        m = head.match(line)
        if m:
            inside = m.group(1).strip() == table
            continue
        if inside and re.match(rf"^\s*{re.escape(name)}\s*=", line):
            lines[n] = re.sub(r'=\s*"[^"]*"', f'= "{value}"', line, count=1)
            return "\n".join(lines)
    raise ValueError(f"no {name} in [{table}]")


_SEEN: dict[str, tuple[float, list[dict]]] = {}


def cached(root: str, keep: float = 3600.0, fresh: bool = False) -> list[dict]:
    """look(), asked once an hour at most (the UI's Integrations page, opened again and again), unless ``fresh``."""
    got = _SEEN.get(root)
    if got and not fresh and time.time() - got[0] < keep:
        return got[1]
    rows = look(root)
    _SEEN[root] = (time.time(), rows)
    return rows


def main(args: list[str]) -> int:
    """``callboard tool pins``: each pin against its newest release, and with --move the pins moved up to them."""
    root = home.on_path()
    if args[:1] not in ([], ["--move"]) or len(args) > 2:
        print("usage: callboard tool pins [--move [<tool>]]", file=sys.stderr)
        return 2
    only = args[1] if len(args) == 2 else ""
    rows = look(root, only)
    if only and not rows:
        print(f"no [{only}] in {path(root)}", file=sys.stderr)
        return 2
    moved = 0
    for r in rows:
        said = r["error"] and f"couldn't ask: {r['error']}" or (f"{r['newest']} out ({r['step']})" if r["step"] else "current")
        print(f"  {r['name']:<12} {r['version']:<10} {said}")
        if args[:1] == ["--move"] and r["step"] and (only or r["step"] != "major"):
            file = move(root, r["id"], r["newest"])
            print(f"    moved to {r['newest']} in {os.path.relpath(file, root)}")
            moved += 1
    if args[:1] == ["--move"]:
        print(f"{moved} moved" + ("" if only else " (a major release is moved by name: --move <tool>)"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
