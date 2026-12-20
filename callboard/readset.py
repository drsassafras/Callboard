"""What a run read, kept as it went, and its answer said again while all of that is as it was: a check that draws pages
from the project's own servers (axe-core's, html-validate's pages as drawn, the page checks) reads what those servers
read — some of the project's files, not all of them — so an edit to a test, a note or a doc leaves its answer as it was,
where the whole project's word (checks.project_reads) would have it all drawn again.

    env = readset.recording(folder)    the environment for the run: every Python it starts (a server, the plan) writes
                                       what it reads into ``folder`` (callboard/readset_hook/sitecustomize.py)
    got = readset.collect(folder)      what they read: {"procs": [...], "opened": [...], "listed": [...]}, or None
    readset.word(said, got)            what all of that is now, as one word: the same word, the same answer
    readset.covers(got, servers)       whether every server of the plan said what it read (a Python one, as Python ran it)
    readset.context(...)               what a drawing runs with beside what its servers read: its own files, which
                                       files the project has, the installs, the browsers, the servers' interpreters
    readset.kept(name, said) / keep(name, said, got, answer)   the answer kept in the project's cache, and asked for again

A file of the project's (under its root) is read by what's in it; one outside it (Python's own, a package's) by its
size and when it was last written; a folder listed by the names in it — a file added beside what was read is a change
too. A compiled module (__pycache__/*.pyc) stands for its source, read by what's in that. What's the run's own is
left out: a file a program of it wrote, anything in a temp folder (its own, or the computer's), and a device (/dev). Nothing is kept for a run
whose servers didn't all say what they read (one that isn't Python, or is run with -I or -S): the caller runs it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time

from callboard import checks, home

HOOK = os.path.join(home.LIB, "readset_hook")
VAR = "CALLBOARD_READS"
DAYS = checks.CLEAN_DAYS   # (an answer kept no longer than a whole clean run is)
PYC = re.compile(r"^(?P<dir>.*)[\\/]__pycache__[\\/](?P<name>[^\\/.]+)\.[^\\/]+?\.pyc$")
FILES_MOST = 20000   # (checks.READS_MOST's: past it, simply run)


def recording(folder: str, env: dict[str, str] | None = None) -> dict[str, str]:
    """The environment for a run whose Python programs write what they read into ``folder``: ``env`` (else this one)
    with the hook first on PYTHONPATH."""
    base = dict(os.environ if env is None else env)
    os.makedirs(folder, exist_ok=True)
    path = base.get("PYTHONPATH", "")
    return base | {VAR: folder, "PYTHONPATH": HOOK + (os.pathsep + path if path else "")}


def source_of(path: str) -> str:
    """A compiled module's source (a/__pycache__/b.cpython-315.pyc: a/b.py), else the path as it is."""
    m = PYC.match(path)
    return os.path.join(m["dir"], m["name"] + ".py") if m else path


def collect(folder: str) -> dict | None:
    """What the programs that ran with ``recording(folder)`` read: each one's own line ({"argv", "exe", "version",
    "cwd"}), every file opened and folder listed by any of them (sorted, each once). None where none said anything,
    or a record can't be read."""
    procs: list[dict] = []
    opened: set[str] = set()
    written: set[str] = set()
    listed: set[str] = set()
    try:
        names = sorted(n for n in os.listdir(folder) if n.startswith("reads-") and n.endswith(".jsonl"))
    except OSError:
        return None
    for name in names:
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as fh:
                lines = [json.loads(x) for x in fh if x.strip()]
        except (OSError, ValueError):
            return None
        for line in lines:
            if "argv" in line:
                procs.append({k: line.get(k) for k in ("argv", "exe", "version", "cwd", "tmp")})
            elif isinstance(line.get("o"), str):
                opened.add(source_of(line["o"]))
            elif isinstance(line.get("w"), str):
                written.add(line["w"])
            elif isinstance(line.get("l"), str):
                listed.add(line["l"])
    if not procs:
        return None
    own = [os.path.realpath(t) for t in {tempfile.gettempdir(), "/dev", "/proc", "/sys", *(str(p.get("tmp") or "") for p in procs)} if t]

    root = os.path.realpath(checks.ROOT)

    def theirs(path: str) -> bool:   # (not the run's own: a temp folder's, a device's — but the project's, wherever it is)
        real = os.path.realpath(path)
        return real == root or real.startswith(root + os.sep) or not any(real == o or real.startswith(o.rstrip(os.sep) + os.sep) for o in own)
    # (each program once, as it was started: a port it was handed, and where its temp folder is, differ from run to run)
    procs = list({json.dumps(p, sort_keys=True): p for p in ({"argv": [("#" if str(x).isdigit() else x) for x in p.get("argv") or []],
                                                              "exe": p.get("exe"), "version": p.get("version"), "cwd": p.get("cwd")} for p in procs)}.values())
    procs.sort(key=lambda p: json.dumps(p, sort_keys=True))
    return {"procs": procs, "opened": sorted(p for p in opened - written if theirs(p)), "listed": sorted(p for p in listed if theirs(p))}


def covers(got: dict | None, servers: dict) -> bool:
    """Whether every server of a plan ({name: {"cmd": [...]}}) said what it read: each one's program (its command's
    first argument past the interpreter's own options) among what the runs that said so were started with."""
    if not got:
        return False
    ran = {os.path.basename(str(p["argv"][0])) for p in got["procs"] if p.get("argv")}
    for spec in servers.values():
        cmd = [str(c) for c in (spec or {}).get("cmd") or []]
        script = next((c for c in cmd[1:] if not c.startswith("-")), "")
        if not cmd or not os.path.basename(cmd[0]).startswith("python") or os.path.basename(script) not in ran:
            return False
    return True


BROWSERS = ("~/Library/Caches/ms-playwright", "~/.cache/ms-playwright")   # (where Playwright keeps the browsers it fetched)
ENV = ("PLAYWRIGHT_BROWSERS_PATH", "CALLBOARD_CHROMIUM", "NODE_OPTIONS", "TZ", "LANG", "LC_ALL")   # (what of the environment a drawing goes by)


def content(path: str) -> str | None:
    """A file by what's in it (a SHA-256); None where it can't be read."""
    try:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        return None


def context(servers: dict, files: list[tuple[str, str]], installs: list[str], node: str, said: list[object]) -> list[object] | None:
    """What a drawing of a plan's pages runs with, beside what its servers read (``collect``): ``said`` (what it's
    told), each of ``files`` ((name, path): its own code, its settings, a file it's handed) by what's in it, which
    files the project has (one added or gone is a change, read or not), each of ``installs`` (a package's
    package.json, its lock) by its size and when it was written, ``node`` (its version), the browsers Playwright
    fetched, each server's interpreter, and what of the environment a drawing goes by (ENV). None where that can't be
    known (no Node, no git, a file that can't be read): nothing is kept, the drawing is simply run."""
    import shutil
    import subprocess
    if not node:
        return None
    try:
        got = subprocess.run(["git", "-C", checks.ROOT, "ls-files", "-z", "-co", "--exclude-standard"], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if got.returncode != 0:
        return None
    read = [(name, content(path)) for name, path in files]
    if any(h is None for _, h in read):
        return None
    stats: list[object] = []
    for path in installs:
        try:
            st = os.stat(path)
            stats.append((path, st.st_size, st.st_mtime_ns))
        except OSError:
            stats.append((path, None))
    browsers: list[object] = []
    for b in sorted({os.path.expanduser(b) for b in ((os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or ""), *BROWSERS) if b}):
        try:
            browsers.append((b, sorted((n, os.stat(os.path.join(b, n)).st_mtime_ns) for n in os.listdir(b))))
        except OSError:
            browsers.append((b, None))
    interpreters: list[object] = []
    for spec in servers.values():
        exe = shutil.which(str(((spec or {}).get("cmd") or [""])[0]))
        try:
            interpreters.append((os.path.realpath(exe), os.stat(exe).st_mtime_ns) if exe else (None, None))
        except OSError:
            interpreters.append((exe, None))
    names = sorted(n for n in got.stdout.decode("utf-8", "replace").split("\0") if n)
    return [*said, os.path.realpath(checks.ROOT), node, read, names, stats, browsers, interpreters, [(k, os.environ.get(k)) for k in ENV]]


def word(said: list[object], got: dict) -> str:
    """Everything ``got`` names as it is now, with ``said`` (what the run was told), as one word (a SHA-256): the
    same word, the same run. "" where it's past what's worth looking at."""
    root = os.path.realpath(checks.ROOT)
    if len(got["opened"]) + len(got["listed"]) > FILES_MOST:
        return ""
    h = hashlib.sha256()

    def add(*words: object) -> None:
        for w in words:
            h.update(repr(w).encode("utf-8", "replace") + b"\0")
    add("said", *said)
    for p in got["procs"]:
        try:
            st = os.stat(p["exe"])
            add("proc", p.get("argv"), p["exe"], p.get("version"), st.st_size, st.st_mtime_ns)
        except (OSError, TypeError):
            add("proc", p.get("argv"), None)
    for path in got["opened"]:
        real = os.path.realpath(path)
        mine = real == root or real.startswith(root + os.sep)
        try:
            if os.path.isdir(real):
                add("dir", path)
            elif mine:
                with open(real, "rb") as fh:
                    add("file", path, hashlib.sha256(fh.read()).hexdigest())
            else:
                st = os.stat(real)
                add("seen", path, st.st_size, st.st_mtime_ns)
        except OSError:
            add("gone", path)
    for path in got["listed"]:
        try:
            add("listed", path, sorted(os.listdir(path)))
        except OSError:
            add("listed", path, None)
    return h.hexdigest()


def changed_since(got: dict, started: float) -> bool:
    """Whether a file of the project's that the run read was written after ``started`` (an edit made while it ran):
    what it read may not be what's there now."""
    root = os.path.realpath(checks.ROOT)
    for path in got["opened"]:
        real = os.path.realpath(path)
        if real.startswith(root + os.sep):
            try:
                if os.stat(real).st_mtime > started:
                    return True
            except OSError:
                continue
    return False


def _said_word(said: list[object]) -> str:
    return hashlib.sha256(json.dumps(said, sort_keys=True, default=str).encode()).hexdigest()


def kept(name: str, said: list[object], now: float | None = None) -> dict | None:
    """The answer kept for ``name`` where it was run as ``said`` and all it read is as it was then, within the day:
    {"answer": what it said, "extra": what the caller kept beside it}; None where there's none, or anything changed.
    None too with callboard --fresh (checks.FRESH_VAR)."""
    if os.environ.get(checks.FRESH_VAR):
        return None
    try:
        with open(checks.answer_file(name), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(got, dict) or got.get("said") != _said_word(said) or not isinstance(got.get("reads"), dict):
        return None
    if (now if now is not None else time.time()) - float(got.get("at") or 0) > DAYS * 86400:
        return None
    w = word(said, got["reads"])
    if not w or w != got.get("word"):
        return None
    return {"answer": got.get("answer"), "extra": got.get("extra")}


def keep(name: str, said: list[object], got: dict, answer: object, extra: object = None, started: float = 0.0) -> bool:
    """``answer`` kept for ``name``: what it was told (``said``) and all it read (``got``, from ``collect``), as it is
    now. Not kept where what it read changed while it ran (``started``: when it began). Written whole, or not at all."""
    if started and changed_since(got, started):
        return False
    w = word(said, got)
    if not w:
        return False
    where = checks.answer_file(name)
    try:
        os.makedirs(os.path.dirname(where), exist_ok=True)
        with open(f"{where}.{os.getpid()}.new", "w", encoding="utf-8") as fh:
            json.dump({"said": _said_word(said), "reads": got, "word": w, "at": time.time(), "answer": answer, "extra": extra}, fh)
        os.replace(f"{where}.{os.getpid()}.new", where)
    except OSError:
        return False
    return True
