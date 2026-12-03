"""The unedited code's coverage: the shares a project's own tests reached before anyone edited it, kept by commit.

One place for them, read by everything that says them: callboard/coverage.py keeps them and holds edits to them (its
``unedited`` rule), callboard/baseline.py says them on the Rules page's Baseline — so the numbers shown are the numbers
held, never two readings of one file.

    path(root)               where they're kept: the project's cache, coverage-unedited.json
    kept(path)               {commit: {"at", "every_line", "files": {path: %}}}
    keep(path, commit, got)  one more kept (the newest 20)
    clean(root)              the commit the code is, when no file of measured code differs from it; "" when it's edited
    newest(root, path)       the newest kept for a commit the code is built on (HEAD's own among them), with its commit
"""

from __future__ import annotations

import json
import os
import subprocess

from callboard import home, memo


def path(root: str) -> str:
    """Where the unedited code's shares are kept: the project's cache."""
    return os.path.join(home.cache(root), "coverage-unedited.json")


@memo.kept
@memo.asked_once
def _git(root: str, args: list[str]) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None


def head(root: str) -> str:
    """The commit checked out, "" where there's none."""
    got = _git(root, ["rev-parse", "HEAD"])
    return got.stdout.strip() if got and got.returncode == 0 else ""


def clean(root: str) -> str:
    """The commit the code is, when no file of the code Coverage measures (every measured language's: callboard/languages.py)
    differs from it; "" when it's edited (or not a repository)."""
    from callboard import languages
    at = head(root)
    got = _git(root, ["status", "--porcelain", "--untracked-files=all", "--", *languages.code_globs()])
    return at if at and got and got.returncode == 0 and not got.stdout.strip() else ""


def built_on(root: str, commit: str, at: str) -> bool:
    """Whether ``at`` is ``commit`` or built on it."""
    got = _git(root, ["merge-base", "--is-ancestor", commit, at])
    return commit == at or bool(got and got.returncode == 0)


def kept(where: str) -> dict:
    """Every commit's unedited shares kept there ({} where none)."""
    try:
        with open(where, encoding="utf-8") as fh:
            got = json.load(fh)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def keep(where: str, commit: str, got: dict) -> None:
    """``got`` kept as ``commit``'s unedited shares (the newest 20 commits' kept)."""
    all_ = kept(where)
    all_[commit] = got
    all_ = dict(sorted(all_.items(), key=lambda kv: kv[1].get("at", 0))[-20:])
    os.makedirs(os.path.dirname(where), exist_ok=True)
    with open(where + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(all_, fh)
    os.replace(where + ".tmp", where)


def newest(root: str, where: str) -> tuple[str, dict] | None:
    """The newest shares kept for a commit the code is built on (HEAD's own among them), with that commit; None where
    none is."""
    at = head(root)
    if not at:
        return None
    for commit, got in sorted(kept(where).items(), key=lambda kv: -kv[1].get("at", 0)):
        if built_on(root, commit, at):
            return commit, got
    return None
