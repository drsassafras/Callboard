"""Where things are: the callboard install (this folder's parent), the project being worked on, and its cache.

callboard is installed once on a computer (a checkout, its ``bin/callboard`` on the PATH) and used by every project that
has a ``callboard.toml`` at its root. So nothing here is found from a tool's own file: a tool's code is the install's,
and the code it checks is the project's.

    HOME        the install (the folder with bin/ and callboard/)
    LIB         its Python (the ``callboard`` package: this folder)
    project()   the project: CALLBOARD_PROJECT when it names a folder, else the nearest folder from here up that has a
                callboard.toml (no higher than the repository's top), else the repository's top, else this folder.
                callboard runs each check in the code it checks (a copy from git has its own callboard.toml), so a
                check's project is the copy.
    cache()     where the project's tools keep what they fetched and saved: CALLBOARD_CACHE, else ~/.cache/<name>, the
                name callboard.toml's [config] cache; where it doesn't say, a folder of the project's own under
                ~/.cache/callboard/projects (by its first commit, so a copy of it from git is the same project), the
                tools callboard fetches kept once beside them
"""

from __future__ import annotations

import os
import subprocess
import sys

from callboard import memo

LIB = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.dirname(LIB)
SCRIPT = os.path.join(HOME, "bin", "callboard")
FILE = "callboard.toml"
LOCAL = "callboard.local.toml"   # (this computer's own, beside it or alone: callboard/policy.py)


def version() -> str:
    """The install's version (bin/callboard's CALLBOARD_VERSION)."""
    import re
    try:
        with open(SCRIPT, encoding="utf-8") as fh:
            m = re.search(r'^CALLBOARD_VERSION="([^"]+)"', fh.read(), re.M)
    except OSError:
        return ""
    return m.group(1) if m else ""


GIT_SAYS_WHERE = ("GIT_DIR", "GIT_WORK_TREE", "GIT_CEILING_DIRECTORIES", "GIT_DISCOVERY_ACROSS_FILESYSTEM")   # (set, where a checkout is is git's own to say)


def top_seen(here: str) -> str | None:
    """The top of the checkout ``here`` is in, as the folders themselves show it (the nearest one up that holds a .git
    folder with a HEAD), git not asked: the plain case, a call of git saved for every command and every test. None
    where only git can say: a .git that is a file (a worktree, a submodule), inside a .git or a bare repository, a
    folder that is another's or on another disk, git told where to look (GIT_SAYS_WHERE), or a folder that isn't
    there. "" when no folder up to the root is a checkout."""
    if any(k in os.environ for k in GIT_SAYS_WHERE):
        return None
    try:
        at = os.path.realpath(here)
        first = os.stat(at)
        if not os.path.isdir(at):
            return None
        while True:
            now = os.stat(at)
            if now.st_dev != first.st_dev or now.st_uid != os.getuid():
                return None
            dot = os.path.join(at, ".git")
            if os.path.basename(at) == ".git" or (os.path.isfile(os.path.join(at, "HEAD")) and os.path.isdir(os.path.join(at, "objects"))):
                return None   # (inside a repository's own folder, or a bare one)
            if os.path.lexists(dot):
                if os.path.islink(dot) or not os.path.isdir(dot) or os.stat(dot).st_uid != os.getuid():
                    return None
                return at if os.path.isfile(os.path.join(dot, "HEAD")) and os.path.isdir(os.path.join(dot, "objects")) else None
            up = os.path.dirname(at)
            if up == at:
                return ""
            at = up
    except OSError:
        return None


@memo.held
def top_of(here: str) -> str:
    """The top of the checkout ``here`` is in, as it really is; "" when it's in none (asked once a command: callboard/memo.py).
    Seen in the folders where that's plain (top_seen), git asked otherwise."""
    seen = top_seen(here)
    if seen is not None:
        return seen
    try:
        got = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=here, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return os.path.realpath(got.stdout.strip()) if got.returncode == 0 and got.stdout.strip() else ""


def project(start: str | None = None) -> str:
    """The project's root: $CALLBOARD_PROJECT where it's named, else the top of the checkout ``start`` (or here) is in.
    """
    named = os.environ.get("CALLBOARD_PROJECT", "")
    if named and start is None and os.path.isdir(named):
        return os.path.realpath(named)
    here = os.path.realpath(start or os.getcwd())
    top = top_of(here)
    d = here
    while True:
        if os.path.isfile(os.path.join(d, FILE)) or os.path.isfile(os.path.join(d, LOCAL)):
            return d
        if d == top or os.path.dirname(d) == d:
            return top or here
        d = os.path.dirname(d)


def on_path(root: str | None = None) -> str:
    """The install and the project on Python's path (the install first: ``callboard`` is its package; the project's own
    tools are ``dev.…``, its schemas among them). The project."""
    root = root or project()
    if HOME not in sys.path:
        sys.path.insert(0, HOME)
    if root not in sys.path:
        sys.path.insert(1, root)
    return root


def settings_file(root: str | None = None) -> str:
    """The file [config] is read from: CALLBOARD_CONFIG when it names one (and no ``root`` is asked for), else the
    project's callboard.toml, else its callboard.local.toml; in defaults mode (neither), CALLBOARD_CONFIG still, where
    it's the defaults callboard wrote for that project ([config] defaults: the folder it's for). "" when there's none."""
    import tomllib
    named = os.environ.get("CALLBOARD_CONFIG", "")
    named = named if named.endswith(".toml") and os.path.isfile(named) else ""
    if named and root is None:
        return named
    folder = root or project()
    for name in (FILE, LOCAL):
        if os.path.isfile(os.path.join(folder, name)):
            return os.path.join(folder, name)
    if named:
        try:
            with open(named, "rb") as fh:
                said = tomllib.load(fh).get("config", {}).get("defaults", "")
        except (OSError, tomllib.TOMLDecodeError):
            said = ""
        if said and os.path.realpath(said) == os.path.realpath(folder):
            return named
    # (no file named: the defaults callboard wrote for it in this computer's cache, if any)
    from callboard import policy

    made = policy.defaults_file(folder)
    return made if os.path.isfile(made) else ""


def setting(name: str, root: str | None = None) -> str:
    """callboard.toml's [config] ``name`` as text ("" when it isn't set, or there's no file to read)."""
    import tomllib
    path = settings_file(root)
    if not path:
        return ""
    try:
        got = memo.toml(path).get("config", {}).get(name, "")   # (read once a command: asked a hundred times a run)
    except (OSError, tomllib.TOMLDecodeError):
        return ""
    return got if isinstance(got, str) else ""


def cache(root: str | None = None, own: bool = True) -> str:
    """The project's cache folder: $CALLBOARD_CACHE, else the one its settings name, under the user's cache. In defaults
    mode, the folder of the defaults callboard wrote for it; where its settings name none, a folder of its own under
    callboard's (``project_id``): two projects never share a saved result (one's coverage, test counts, kept answers
    read as another's). ``own`` False: the one they'd share (the tools callboard fetches, kept once)."""
    named = os.environ.get("CALLBOARD_CACHE", "")
    if named:
        return named
    if own and setting("defaults", root):   # (defaults mode: beside the defaults callboard wrote for it, that project's alone)
        return os.path.dirname(settings_file(root))
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    name = setting("cache", root)
    if name and os.sep not in name and not name.startswith("."):
        return os.path.join(base, name)
    if not own:
        return os.path.join(base, "callboard")
    return os.path.join(base, "callboard", "projects", project_id(root or project()))


_IDS: dict[str, str] = {}


def project_id(root: str) -> str:
    """A project's own name in the cache: its first commit (the oldest with no parent: every copy and checkout of it
    from git has it, wherever it's put), else, outside git, its folder's path, hashed."""
    import hashlib
    where = os.path.realpath(root)
    if where not in _IDS:
        try:
            got = subprocess.run(["git", "-C", where, "rev-list", "--max-parents=0", "HEAD"], capture_output=True, text=True, timeout=30)
            first = min(got.stdout.split()) if got.returncode == 0 and got.stdout.split() else ""
        except (OSError, subprocess.SubprocessError):
            first = ""
        _IDS[where] = first[:16] if first else "path-" + hashlib.sha256(where.encode()).hexdigest()[:16]
    return _IDS[where]


def off_path(path: str) -> str:
    """``path`` (PYTHONPATH's form) without this install on it: what ``env`` put there, taken off again."""
    here = os.path.realpath(HOME)
    return os.pathsep.join(p for p in path.split(os.pathsep) if p and os.path.realpath(p) != here)


def env() -> dict[str, str]:
    """What a block's command is given so the project's own tools reach this install: CALLBOARD_HOME, the install on
    Python's path (``from callboard import …``) and its bin first on PATH (``callboard tool …``)."""
    path = os.environ.get("PYTHONPATH", "")
    return {"CALLBOARD_HOME": HOME, "PYTHONPATH": HOME + (os.pathsep + path if path else ""),
            "PATH": os.path.join(HOME, "bin") + os.pathsep + os.environ.get("PATH", "")}
