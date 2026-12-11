#!/usr/bin/env python3
"""In every project: MyStandards' shared tests and libraries held to the Code Validation of every project that keeps a
copy of them, so a template that would turn a project's board red is red here first, before it's synced anywhere.

    callboard tool everywhere          each project beside the MyStandards checkout that keeps a copy, checked

MyStandards says no lint rules of its own: each project's are the ones that hold, as that project has them now. For
each project (a folder beside the checkout with a callboard.toml, that keeps a copy of one of the templates), a scratch
project is made of what its Code Validation reads (its ruff.toml, pyrightconfig.json, callboard.toml, tool pins …),
with the templates written where the project has them: the copy's folder (tests/callboard_routes) and the app's own
copy (its settings file's "runtime", plexcache/safewrites.py), each held to the rules of where it lives. Then
``callboard tool typecheck`` runs there, as the project's board runs it, and what it finds in a template is said here.

A project is checked again only when something its verdict depends on has changed since the last run: a template it
keeps, a file that says its rules, or callboard's own Code Validation (``fingerprint``). Otherwise its last verdict is
said as it was, from the cache (``everywhere.json``), and nothing is run.

A check (callboard.toml: ``kind = "checks"``), reported through the common code every check tool uses
(callboard/checks.py's run): one check per project, its findings held at the levels the project's typecheck gave them,
then to MyStandards' own errors, warnings and information rules.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import checks, home, policy  # noqa: E402 — the check tools' shared code; where the install and cache are; the rules
from callboard.checks import Check, Finding, Outcome  # noqa: E402

CACHE = "everywhere.json"
# What a project's Code Validation reads besides the code: each one changed means its verdict may have.
RULE_FILES = ("callboard.toml", "callboard.local.toml", "ruff.toml", ".ruff.toml", "pyproject.toml", "pyrightconfig.json",
              "setup.cfg", ".flake8", "mypy.ini", ".mypy.ini", ".pylintrc", "dev/tools.toml", "go.mod", "go.sum")
# callboard's own, for the same reason: what Code Validation runs, at which pins, with which standards.
OWN_FILES = ("callboard/everywhere.py", "callboard/typecheck.py", "callboard/checks.py", "callboard/standards.py", "callboard/standards.toml",
             "callboard/tools.toml", "callboard/toolsettings.py")
CHECKED = (".py", ".go")   # (what Code Validation reads of a template: the rest — JSON, JS, TOML — is other blocks')
# A finding as checks.say prints it: "  path:line:col - word: message (Tool CODE)".
SAID = re.compile(r"^\s+(?P<path>[^\s:][^:]*):(?P<line>\d+):(?P<col>\d+) - (?P<word>[a-z]+): (?P<msg>.*?)(?: \((?P<tool>[^()]+?)(?: (?P<code>[A-Za-z]+\d*[A-Za-z]*\d*))?\))?(?: \[\*\])?$")
START = re.compile(r"^  [^\s:][^:]*:\d+:\d+ - [a-z]+: ")
SEVERITY = {"error": "error", "failure": "error", "fail": "error", "warning": "warning", "warn": "warning"}


def projects(mine: str) -> list[str]:
    """Each project beside the MyStandards checkout (``mine``) that has a callboard.toml, by name."""
    base = os.path.dirname(os.path.realpath(mine))
    out = []
    for name in sorted(os.listdir(base)):
        here = os.path.join(base, name)
        if not name.startswith(".") and os.path.realpath(here) != os.path.realpath(mine) and os.path.isfile(os.path.join(here, "callboard.toml")):
            out.append(here)
    return out


def placed(root: str) -> dict[str, tuple[str, str]]:
    """Where each template's checked files are in the project at ``root``: {path in the project: (template, file)}, for
    each template it keeps a copy of (its folder has the manifest sync wrote), the copy's files and the app's own
    copies its settings file names ("runtime": {"<folder>": ["<file>", …]})."""
    from callboard import copies, templates
    out: dict[str, tuple[str, str]] = {}
    for name, t in templates.registry().items():
        if t.get("error") or t.get("from") != "MyStandards" or not os.path.isfile(os.path.join(root, t["folder"], copies.MANIFEST)):
            continue
        mine = [f for f in t["files"] if f.endswith(CHECKED)]
        for f in mine:
            out[f"{t['folder']}/{f}"] = (name, f)
        said = templates._settings(root, t).get("runtime")    # (the settings file, read as Shared Code reads it)
        for folder, names in (said.items() if isinstance(said, dict) else ()):
            for f in names if isinstance(names, list) else ():
                if isinstance(f, str) and f in mine and isinstance(folder, str) and ".." not in folder.split("/"):
                    out[f"{folder.rstrip('/')}/{f}"] = (name, f)
    return out


def _digest(label: str, path: str) -> bytes:
    """One input of a fingerprint: its label and its file's hash ("-" where there's no such file)."""
    try:
        with open(path, "rb") as fh:
            got = hashlib.sha256(fh.read()).digest()
    except OSError:
        got = b"-"
    return label.encode() + b"\0" + got


def fingerprint(root: str, where: dict[str, tuple[str, str]]) -> str:
    """What the project's verdict depends on, as one hash: the template files as MyStandards has them, the project's
    files that say its rules, my standard, and callboard's own Code Validation."""
    from callboard import standard, templates
    h = hashlib.sha256()
    for rel_, (name, f) in sorted(where.items()):
        h.update(_digest(f"template:{rel_}", os.path.join(templates.spec(name)["source"], f)))
    for f in RULE_FILES:
        h.update(_digest(f"project:{f}", os.path.join(root, f)))
    for f in OWN_FILES:
        h.update(_digest(f"callboard:{f}", os.path.join(home.HOME, f)))
    h.update(_digest("standard", standard.path()))
    return h.hexdigest()


def _overlay(src: str, into: str, mine: set[str], at: str = "") -> None:
    """``into`` made as ``src`` is, each entry a link to the project's own but the folders a template is written in
    (made, and filled the same way): the project's code is there to import, and nothing of it is changed. Beside a
    template, a file that isn't code (what its package embeds) is copied, not linked: Go's //go:embed won't embed a
    link."""
    beside_template = bool(at) and any(m.startswith(at + "/") and "/" not in m[len(at) + 1:] for m in mine)
    for name in os.listdir(os.path.join(src, at) if at else src):
        rel_ = f"{at}/{name}" if at else name
        if name in (".git", "__pycache__", ".ruff_cache", ".pytest_cache", ".mypy_cache") or rel_ in mine:
            continue
        if any(m.startswith(rel_ + "/") for m in mine):
            os.makedirs(os.path.join(into, rel_), exist_ok=True)
            _overlay(src, into, mine, rel_)
        elif beside_template and not name.endswith(CHECKED) and os.path.isfile(os.path.join(src, rel_)) and not os.path.islink(os.path.join(src, rel_)):
            shutil.copyfile(os.path.join(src, rel_), os.path.join(into, rel_))
        else:
            os.symlink(os.path.join(src, rel_), os.path.join(into, rel_))


def scratch(root: str, where: dict[str, tuple[str, str]], into: str) -> None:
    """A project to check, in ``into``: the project as it is (linked, never copied), with the templates as MyStandards
    has them written where the project keeps them."""
    from callboard import templates
    rules = {f for f in RULE_FILES if os.path.isfile(os.path.join(root, f))}
    _overlay(root, into, set(where) | rules)
    for f in rules:   # (copied, not linked: a link's real path is the project's, and the check would find its root there)
        shutil.copyfile(os.path.join(root, f), os.path.join(into, f))
    for rel_, (name, f) in where.items():
        dest = os.path.join(into, rel_)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copyfile(os.path.join(templates.spec(name)["source"], f), dest)


def heard(out: str, where: dict[str, tuple[str, str]], project: str) -> list[Finding]:
    """What typecheck said of the templates (a line on any other file is the scratch project's, not a template's), each
    said at the template's own file in MyStandards, with where it is in the project."""
    found: list[Finding] = []
    said: list[str] = []
    for line in out.splitlines():   # (a finding is its line and the deeper-indented lines under it: pyright's say more)
        if START.match(line):
            said.append(line)
        elif said and line.startswith("   "):
            said[-1] += " " + line.strip()
        elif line.strip():
            said.append("")
    for line in said:
        m = SAID.match(line)
        if not m or m["path"] not in where:
            continue
        name, f = where[m["path"]]
        found.append(Finding(m["tool"] or "Code Validation", f"templates/{name}/{f}", int(m["line"]), int(m["col"]),
                             SEVERITY.get(m["word"], "information"), f"{project}: {m['path']}: {m['msg']}", m["code"] or ""))
    return found


def run_one(root: str, where: dict[str, tuple[str, str]]) -> tuple[list[dict] | None, str]:
    """The project's Code Validation on the templates, in a scratch project: the findings (as dicts, for the cache), or
    None and why it couldn't say."""
    project = os.path.basename(root)
    with tempfile.TemporaryDirectory(prefix="callboard-everywhere-") as into:
        scratch(root, where, into)
        env = {k: v for k, v in os.environ.items() if not k.startswith("CALLBOARD_") or k in ("CALLBOARD_MYSTANDARDS", "CALLBOARD_STANDARD")}
        env.update(home.env())
        try:
            got = subprocess.run([sys.executable, os.path.join(home.LIB, "typecheck.py")], cwd=into, env=env,
                                 capture_output=True, text=True, timeout=900)
        except (OSError, subprocess.TimeoutExpired) as e:
            return None, f"{project}: Code Validation couldn't run: {e}"
    if got.returncode == policy.BROKEN:
        last = [x for x in (got.stdout + got.stderr).splitlines() if x.strip()][-1:] or ["no output"]
        return None, f"{project}: Code Validation couldn't run: {last[0].strip()}"
    return [vars(f) for f in heard(got.stdout, where, project)], ""


def _load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def check() -> int:
    """``callboard tool everywhere``: each project that keeps a template, its Code Validation on them, run again only
    where its fingerprint moved; outside a MyStandards checkout, said and passed."""
    from callboard import standard
    found = policy.find_file()
    mine = standard.checkout()
    root = os.path.dirname(os.path.realpath(found)) if found else ""
    if not mine or os.path.realpath(mine) != root:
        return checks.run([], facts=["not a MyStandards checkout: nothing here is copied into other projects"])
    cache_path = os.path.join(home.cache(root), CACHE)
    kept = _load(cache_path)
    fresh: dict[str, dict] = {}

    def unit(root_: str, where: dict[str, tuple[str, str]]) -> Check:
        project = os.path.basename(root_)
        mark = fingerprint(root_, where)

        def run() -> Outcome:
            last = kept.get(project) or {}
            if last.get("fingerprint") == mark and isinstance(last.get("findings"), list):
                fresh[project] = last
                return Outcome(project, "unchanged", [Finding(**f) for f in last["findings"]])
            got, why = run_one(root_, where)
            if got is None:
                return Outcome(project, "", None, why)
            fresh[project] = {"fingerprint": mark, "findings": got}
            return Outcome(project, "", [Finding(**f) for f in got])
        return Check(project, run)

    units = [unit(p, where) for p in projects(mine) if (where := placed(p))]
    if not units:
        return checks.run([], facts=["no project beside this checkout keeps a copy of a template"])

    rc = checks.run(units, facts=None)
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    with open(cache_path, "w", encoding="utf-8") as fh:
        json.dump(fresh, fh, indent=1)
    return rc


def main(args: list[str]) -> int:
    """``callboard tool everywhere [check]``."""
    if args and args != ["check"]:
        print("usage: callboard tool everywhere [check]")
        return 2
    try:
        return check()
    except policy.ConfigError as e:
        from callboard.progress import result
        print(result(str(e)))
        return policy.BROKEN


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool everywhere", options=(), commands=("check",))
    sys.exit(main(sys.argv[1:]) if _rc is None else _rc)
