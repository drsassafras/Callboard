"""The test templates: tests a person keeps in every project of theirs (their standard says which), copied into each
as they are and kept in step with the template (callboard/copies.py, as the theme kits are): the person's own, in their
MyStandards checkout's templates/<name>/ (callboard/standard.py's checkout), else the one callboard ships
(callboard/templates/<name>/). The project's own tests
run the copy, so it holds on GitHub and for everyone; callboard says when a copy isn't there, was edited, or is behind.

    TEMPLATES                 each template: the check tool it's (its toggle), its files (callboard/templates/…; "" one made empty), where its copy goes,
                              its settings file
    build(name)               its files as a copy has them, with the manifest
    state(root, name)         the copy in that project: {"state": "missing" | "edited" | "behind" | "current", "lines": […]}
    sync(root, name)          the copy written (made, or brought back in step); what changed

What's the project's own (which pages, how to start them) is in the settings file beside the copy, never in it.
"""

from __future__ import annotations

import json
import os

from callboard import copies

SHIPPED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")
FORMAT = 1
TEMPLATES = {
    "pagechecks": {"title": "Page checks", "version": 1, "tool": "pages", "folder": "tests/callboard_pagechecks", "settings": "tests/pagechecks.json",
                   "files": {"pagechecks.js": "pagechecks.js", "test_pagechecks.py": "test_pagechecks.py", "__init__.py": ""},
                   "about": "how each page behaves for the person using it (callboard/templates/pagechecks/)"},
}


def applies(root: str, name: str) -> bool:
    """Whether the project at ``root`` has something for that template's tests to test (the page checks: a page)."""
    if name != "pagechecks":
        return True
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "venv", "dist", "build")]
        if folder[len(root):].count(os.sep) > 3:
            dirs[:] = []
        if any(f.endswith((".html", ".htm")) for f in files):
            return True
    return False


def source(name: str) -> tuple[str, dict]:
    """The folder the template is made from, and where that is: the person's MyStandards (with its commit), else callboard's."""
    import subprocess

    from callboard import standard
    mine = standard.checkout()
    if mine and os.path.isdir(os.path.join(mine, "templates", name)):
        try:
            got = subprocess.run(["git", "rev-parse", "HEAD"], cwd=mine, capture_output=True, text=True, timeout=20)
            commit = got.stdout.strip() if got.returncode == 0 else ""
        except (OSError, subprocess.TimeoutExpired):
            commit = ""
        return os.path.join(mine, "templates", name), {"repo": "MyStandards", "commit": commit or "not committed yet"}
    return os.path.join(SHIPPED, name), {"repo": "callboard"}


def build(name: str) -> tuple[dict[str, bytes], dict]:
    """The template's files as a copy has them ({path: bytes}, its manifest.json among them), and the manifest."""
    t = TEMPLATES[name]
    here, made_from = source(name)
    out = {}
    for rel, src in t["files"].items():
        if not src:   # (made here: an empty file, a Python package's __init__.py)
            out[rel] = b""
            continue
        with open(os.path.join(here, src), "rb") as fh:
            out[rel] = fh.read()
    manifest = {"about": f"{t['title']}: a copy of callboard's template, written by callboard. Never edit this folder by hand: "
                         f"say what's this project's in {os.path.basename(t['settings'])}.",
                "kind": "template", "name": name, "version": t["version"], "format": FORMAT, "from": made_from, "files": copies.digest(out)}
    out[copies.MANIFEST] = (json.dumps(manifest, indent=1) + "\n").encode()
    return out, manifest


def _manifest(folder: str) -> dict | None:
    try:
        with open(os.path.join(folder, copies.MANIFEST), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) and got.get("kind") == "template" and isinstance(got.get("files"), dict) else None


def state(root: str, name: str) -> dict:
    """The copy in the project at ``root``: where it goes and its settings file, its state (missing, edited, behind or
    current) and a line for each file that isn't as it should be."""
    t = TEMPLATES[name]
    folder = os.path.join(root, t["folder"])
    m = _manifest(folder)
    out = {"name": name, "title": t["title"], "folder": t["folder"], "settings": t["settings"],
           "has_settings": os.path.isfile(os.path.join(root, t["settings"]))}
    if m is None:
        return {**out, "state": "missing", "lines": [f"{t['folder']}: not in the project"]}
    bad = copies.edited(folder, m["files"])
    if bad:
        return {**out, "state": "edited", "lines": [f"{t['folder']}/{line}" for line in bad]}
    _, fresh = build(name)
    late = sorted(k for k in set(fresh["files"]) | set(m["files"]) if fresh["files"].get(k) != m["files"].get(k))
    if late:
        where = "your MyStandards" if fresh["from"]["repo"] == "MyStandards" else "callboard's template"
        return {**out, "state": "behind", "lines": [f"{t['folder']}/{k}: {where} has moved on" for k in late]}
    return {**out, "state": "current", "lines": []}


def sync(root: str, name: str) -> list[str]:
    """The copy written into the project (and, where it has none, a settings file to start from); what changed."""
    t = TEMPLATES[name]
    files, _ = build(name)
    changed = copies.write(os.path.join(root, t["folder"]), files)
    settings = os.path.join(root, t["settings"])
    if not os.path.isfile(settings):
        with open(settings, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"pages": [], "servers": {}}, indent=1) + "\n")
        changed.append(t["settings"])
    return changed
