#!/usr/bin/env python3
"""callboard in a project: set up, and taken out again. Nothing here happens by itself: a project has callboard because
someone ran ``callboard init`` in it.

    callboard init            # this project's callboard.toml, to commit (the checks its code has, found here), and the
                              # pre-push hook if you want it; in a project that came with a callboard.toml, only the hook
    callboard init --local    # this computer's alone: callboard.local.toml, never committed (listed in .git/info/exclude),
                              # no hook. The whole setup where the project has no callboard.toml; else what's laid over it
    callboard init --yes      # no questions: the hook installed (init), as each answer's default has it
    callboard remove          # callboard out of this checkout: the hook, callboard.local.toml and its line in
                              # .git/info/exclude (callboard.toml is the project's, committed: git rm it yourself)

The four ways a project has callboard:
    set up to ship            callboard init: callboard.toml committed, the hook here
    set up here only          callboard init --local: callboard.local.toml alone, no hook, nothing of it in git
    came with it              callboard.toml arrived with the clone; callboard init installs the hook (git never copies one)
    came with it, made yours  the same, and callboard init --local for what's different on this computer

What's found (``detect``): Python (pytest, or unittest in tests/), Node (package.json's test script), Go (go.mod), and
what Build Validation reads (shell scripts, GitHub workflows, Dockerfiles). Each integration names the commands it runs
(``requires``), so one that isn't installed here is said by name. The rules are callboard/starter.toml's for each kind.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tomllib

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import policy  # noqa: E402 — the files' names, how one is written and checked

HOOK = ('#!/bin/sh\n# callboard: the push gate (callboard.toml [gates.push]) before each push. callboard hook remove takes this out.\n'
        'command -v callboard >/dev/null 2>&1 || { echo "callboard is not on your PATH: the push gate was not run" >&2; exit 1; }\n'
        'exec callboard gate push\n')
HEADER = """# callboard.toml — what this project's checks are, and what each finding is held to. Written by `callboard init` from
# what it found here; yours to change (by hand, or the Config tabs of `callboard ui`). A rule not set here is off.
# The shape, and every setting: `callboard config --help`, and callboard's README.
#
# This file is committed: everyone who clones the project gets the same checks, and the gates (the pre-push hook,
# GitHub) read it alone. What's yours on this computer only goes in callboard.local.toml (`callboard init --local`),
# laid over this file and never committed.

"""
LOCAL_HEADER = """# callboard.local.toml — this computer's own: never committed (it's listed in .git/info/exclude), never read by a gate.
# {what}
# Anything callboard.toml may say, this may: more integrations, other rules, a [tour] (the copy to a TrueNAS app).

"""


def git(args: list[str], cwd: str) -> str:
    try:
        got = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return got.stdout.strip() if got.returncode == 0 else ""


def tracked(root: str) -> list[str]:
    """The project's files: git's (tracked, and new ones it doesn't ignore), else what's in the folder."""
    out = git(["ls-files", "--cached", "--others", "--exclude-standard"], root)
    if out:
        return out.split("\n")
    found = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules", ".venv", "venv", "__pycache__")]
        found += [os.path.relpath(os.path.join(dirpath, f), root) for f in files]
    return found


def _text(root: str, rel: str) -> str:
    try:
        with open(os.path.join(root, rel), encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def detect(root: str) -> list[dict]:
    """The integrations this project's code has: each {"id", "title", "kind", "cmd", "requires", "rules"} (``rules``: the
    starter integration whose rules it takes), in the board's order."""
    files = tracked(root)
    has = set(files)
    tops = {f.split("/", 1)[0] for f in files}
    found: list[dict] = []
    python = any(f.endswith(".py") for f in files) and bool(has & {"pyproject.toml", "setup.py", "setup.cfg", "pytest.ini", "requirements.txt"}
                                                           or any(f.startswith(("tests/", "test/")) and f.endswith(".py") for f in files))
    if python:
        pytest = "pytest.ini" in has or "[tool.pytest" in _text(root, "pyproject.toml") or "[tool:pytest]" in _text(root, "setup.cfg") \
            or any(os.path.basename(f) == "conftest.py" for f in files) or "pytest" in _text(root, "requirements_test.txt") + _text(root, "requirements-dev.txt")
        folder = "tests" if "tests" in tops else "test" if "test" in tops else ""
        if pytest:
            found.append({"id": "unit", "title": "Unit Tests", "kind": "tests", "cmd": "python3 -m pytest -q", "requires": ["python3"], "rules": "unit"})
        elif folder:
            found.append({"id": "unit", "title": "Unit Tests", "kind": "tests", "cmd": f"python3 -m unittest discover -s {folder}", "requires": ["python3"], "rules": "unit"})
    if "go.mod" in has:
        found.append({"id": "unit" if not found else "go", "title": "Unit Tests" if not found else "Go Tests", "kind": "tests", "cmd": "go test ./...",
                      "requires": ["go"], "rules": "unit"})
        found.append({"id": "vet", "title": "Go Vet", "kind": "checks", "cmd": "go vet ./...", "requires": ["go"], "rules": "types"})
    if "package.json" in has:
        try:
            scripts = json.loads(_text(root, "package.json") or "{}").get("scripts") or {}
        except ValueError:
            scripts = {}
        test = str(scripts.get("test") or "")
        if test and "no test specified" not in test:
            first = not any(i["kind"] == "tests" for i in found)
            found.append({"id": "unit" if first else "node", "title": "Unit Tests" if first else "Node Tests", "kind": "tests", "cmd": "npm test",
                          "requires": ["npm"], "rules": "unit"})
    if python:
        found.append({"id": "types", "title": "Python Validation", "kind": "checks", "cmd": "callboard tool typecheck", "requires": ["python3", "npx"], "rules": "types"})
    scripts_ = [f for f in files if f.endswith((".sh", ".bash"))]
    if scripts_ or any(f.startswith(".github/workflows/") for f in files) or any(os.path.basename(f).startswith("Dockerfile") for f in files):
        found.append({"id": "build", "title": "Build Validation", "kind": "checks", "cmd": "callboard tool buildcheck", "requires": [], "rules": "build"})
    return found


def branches(root: str) -> dict:
    """The branches' roles, from the branches the repository has: a dev branch beside the default one makes that one
    the release's (dev-main); else the default branch is where the work is, and releases are its tags (github-flow)."""
    names = set(git(["for-each-ref", "--format=%(refname:short)", "refs/heads", "refs/remotes/origin"], root).replace("origin/", "").split())
    main = "master" if "master" in names and "main" not in names else "main"
    if names & {"dev", "develop"}:
        dev = "dev" if "dev" in names else "develop"
        return {"preset": "dev-main", main: {"role": "release"}, dev: {"role": "development"}, "hotfix/*": {"role": "hotfix"}, "*": {"role": "feature"}}
    return {"preset": "github-flow", main: {"role": "development"}, "*": {"role": "feature"}}


def starter() -> dict:
    with open(policy.STARTER, "rb") as fh:
        return tomllib.load(fh)


def config_for(root: str) -> tuple[dict, list[dict]]:
    """A callboard.toml for the project as it is: the starter's roles, tags, phases and gates, the integrations found
    here and the starter's rules for each."""
    base = starter()
    found = detect(root)
    data: dict = {"config": {"version": 1, "read_only": False}, "branches": branches(root)}
    for k in ("tags", "phases", "roles", "github", "gates"):
        data[k] = base[k]
    data["integrations"] = {}
    for i in found:
        spec = {"title": i["title"], "kind": i["kind"], "cmd": i["cmd"]}
        if i["requires"]:
            spec["requires"] = i["requires"]
        data["integrations"][i["id"]] = spec
    for i in found:
        data[i["id"]] = {k: v for k, v in base.get(i["rules"], {}).items()}
    return data, found


def exclude(root: str, add: bool) -> bool:
    """callboard.local.toml in (or out of) .git/info/exclude: this checkout's own ignore list, itself never committed —
    so a project set up here only has nothing of callboard's in git, a .gitignore line included. Whether it changed."""
    path = git(["rev-parse", "--git-path", "info/exclude"], root)
    if not path:
        return False
    path = os.path.join(root, path)
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().split("\n")
    except OSError:
        lines = []
    line = "/" + policy.LOCAL
    if add == (line in lines):
        return False
    lines = [*[ln for ln in lines if ln != line], *([line] if add else [])]
    while lines and lines[-1] == "":
        lines.pop()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return True


def hook_path(root: str) -> str:
    path = git(["rev-parse", "--git-path", "hooks/pre-push"], root)
    return os.path.join(root, path) if path else ""


def install_hook(root: str) -> str:
    """The pre-push hook: the push gate before each push. What was done, said."""
    path = hook_path(root)
    if not path:
        return "not a git repository: no hook"
    if os.path.exists(path):
        with open(path, encoding="utf-8", errors="replace") as fh:
            if "callboard gate push" in fh.read():
                return f"{path} is callboard's already"
        return f"{path} is a hook of your own: left as it is (add `callboard gate push` to it to run the push gate)"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(HOOK)
    os.chmod(path, 0o755)  # noqa: S103 — (a hook is a command git runs: executable, as git's own samples are)
    return f"wrote {path}: the push gate runs before each push (callboard hook remove takes it out)"


def remove_hook(root: str) -> str:
    path = hook_path(root)
    if not path or not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8", errors="replace") as fh:
        if "callboard gate push" not in fh.read():
            return f"{path} isn't callboard's: left as it is"
    os.remove(path)
    return f"removed {path}"


def ask(question: str, default: bool, yes: bool) -> bool:
    if yes or not sys.stdin.isatty():
        return default
    got = input(f"  {question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
    return default if not got else got.startswith("y")


def said_found(found: list[dict]) -> None:
    for i in found:
        missing = [n for n in i["requires"] if shutil.which(n) is None]
        print(f"  {i['title']}: {i['cmd']}" + (f"   (not installed here: {', '.join(missing)})" if missing else ""))
    if not found:
        print("  no tests or checks found: add them under [integrations] (callboard's README: Use it in a project)")


def init(root: str, local: bool, yes: bool) -> int:
    shared, own = os.path.join(root, policy.FILE), os.path.join(root, policy.LOCAL)
    if local:
        if os.path.exists(own):
            print(f"{own} already exists")
        elif os.path.exists(shared):
            with open(own, "w", encoding="utf-8") as fh:
                fh.write(LOCAL_HEADER.format(what=f"Laid over {policy.FILE} table by table: what's set here wins, on this computer's board and UI."))
            print(f"wrote {own}: empty, for what's different on this computer (laid over {policy.FILE})")
        else:
            data, found = config_for(root)
            policy.Config(own, data).check()
            with open(own, "w", encoding="utf-8") as fh:
                fh.write(LOCAL_HEADER.format(what="This project has no callboard.toml: this file is the whole setup, here only, with no gate.") + policy.dumps(data))
            print(f"wrote {own}: this computer's alone, nothing of it in git, no hook")
            said_found(found)
        if exclude(root, True):
            print("listed it in .git/info/exclude: git never sees it")
        return 0
    if os.path.exists(shared):
        policy.Config(shared, local=False).check()
        print(f"{shared} is here already: this project comes with callboard")
    else:
        data, found = config_for(root)
        policy.Config(shared, data).check()
        with open(shared, "w", encoding="utf-8") as fh:
            fh.write(HEADER + policy.dumps(data))
        print(f"wrote {shared}: commit it, and everyone who clones the project has these checks")
        said_found(found)
    if not hook_path(root):
        return 0
    if ask("Run the push gate before each push (a pre-push hook in this checkout)?", True, yes):
        print(install_hook(root))
    else:
        print("no hook: callboard hook install adds it later")
    return 0


def remove(root: str, yes: bool) -> int:
    said = remove_hook(root)
    if said:
        print(said)
    own = os.path.join(root, policy.LOCAL)
    if os.path.exists(own) and ask(f"Delete {own} (this computer's setup: it isn't in git, so it can't be had back)?", False, yes):
        os.remove(own)
        print(f"removed {own}")
        if exclude(root, False):
            print("took it out of .git/info/exclude")
    elif os.path.exists(own):
        print(f"{own} kept")
    if os.path.exists(os.path.join(root, policy.FILE)):
        print(f"{policy.FILE} is the project's, committed: left as it is (git rm {policy.FILE} takes callboard out for everyone)")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["hook"] and args[1:] in (["install"], ["remove"]):
        root = git(["rev-parse", "--show-toplevel"], os.getcwd())
        if not root:
            print("callboard hook: not in a git repository", file=sys.stderr)
            return 1
        print((install_hook(root) if args[1] == "install" else remove_hook(root)) or "no pre-push hook here")
        return 0
    if not args or args[0] in ("-h", "--help") or args[0] not in ("init", "remove"):
        print((__doc__ or "").split("\n\n")[1])
        return 0 if args and args[0] in ("-h", "--help") else 2
    cmd, rest = args[0], args[1:]
    unknown = [a for a in rest if a not in ("--local", "--yes", "-y")]
    if unknown or (cmd == "remove" and "--local" in rest):
        print(f"callboard {cmd}: unknown option {' '.join(unknown) or '--local'} (callboard init [--local] [--yes], callboard remove [--yes])", file=sys.stderr)
        return 2
    root = git(["rev-parse", "--show-toplevel"], os.getcwd()) or os.getcwd()
    try:
        if cmd == "init":
            return init(root, "--local" in rest, "--yes" in rest or "-y" in rest)
        return remove(root, "--yes" in rest or "-y" in rest)
    except policy.ConfigError as e:
        print(f"callboard {cmd}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
