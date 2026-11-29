"""callboard ui's page for the page checks (tests/pagechecks.json): served as ``callboard ui`` serves it, on a sample
project of its own, to every browser that asks — the checks open a fresh browser for each check, and ``callboard ui``
lets in only the first (callboard/devpage.py's Session). Test-only: never run it outside the tests.

    python3 tests/pagechecks_server.py PORT

The sample project is a copy of callboard's own callboard.toml in a folder of its own (its runs, its state, my standard
none), so nothing the checks type or click is saved anywhere that's kept; it's removed when the server stops. It has a
run already (record): each block's page has what a run leaves on it (a check tool's "7 files checked", its output) for
the checks to open and wait on while the page draws itself again.
"""

import atexit
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "python3 tests/pagechecks_server.py", options=())
    if _rc is not None:
        sys.exit(_rc)


def sample() -> str:
    """A sample project of its own: callboard's own callboard.toml, in a git repository, with a page and a test."""
    base = tempfile.mkdtemp(prefix="callboard-pagechecks-")
    atexit.register(shutil.rmtree, base, True)
    project = os.path.join(base, "project")
    os.makedirs(os.path.join(project, "web"))
    os.makedirs(os.path.join(project, "tests"))
    shutil.copy(os.path.join(ROOT, "callboard.toml"), os.path.join(project, "callboard.toml"))
    with open(os.path.join(project, "web", "index.html"), "w", encoding="utf-8") as fh:
        fh.write('<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Sample</title></head><body><p>Sample</p></body></html>\n')
    with open(os.path.join(project, "tests", "test_sample.py"), "w", encoding="utf-8") as fh:
        fh.write("import unittest\n\n\nclass Sample(unittest.TestCase):\n    def test_it(self):\n        self.assertTrue(True)\n")
    subprocess.run(["git", "init", "-q", project], check=True)
    for k, v in {"XDG_STATE_HOME": os.path.join(base, "state"), "XDG_CACHE_HOME": os.path.join(base, "cache"),
                 "XDG_CONFIG_HOME": os.path.join(base, "config"), "CALLBOARD_STANDARD": os.path.join(base, "standard.toml"),
                 "CALLBOARD_MYSTANDARDS": "", "CALLBOARD_LOCAL": ""}.items():
        os.environ[k] = v
    os.makedirs(os.path.join(base, "runs"))
    record(os.path.join(base, "runs"), project)
    return project


def record(runs: str, project: str) -> None:
    """A run of the sample, ended: each integration of its callboard.toml passed, and each check tool (kind "checks") with
    the page it writes, the files it read in a box that opens (devui.html's KINDS.checks)."""
    import json
    import time
    import tomllib
    with open(os.path.join(project, "callboard.toml"), "rb") as fh:
        ints = [(k, v) for k, v in (tomllib.load(fh).get("integrations") or {}).items() if isinstance(v, dict) and v.get("enabled", True)]
    folder = os.path.join(runs, "20260101-000000-1")
    for sub in ("logs", "detail"):
        os.makedirs(os.path.join(folder, sub))
    now = time.time()
    files = [f"web/page{i}.html" for i in range(1, 8)]
    sections, plan = [], []
    for n, (sid, spec) in enumerate(ints):
        page = str(spec.get("letter") or sid[0])
        plan.append({"id": sid, "title": spec.get("title") or sid, "page": page, "cmd": spec.get("cmd") or ""})
        checks = spec.get("kind") == "checks"
        sections.append({"id": sid, "title": spec.get("title") or sid, "page": page, "key": page, "state": "pass", "shown": "pass", "status": "PASS",
                         "note": "", "last": "0 findings", "rc": 0, "issues": [], "started": now - 60 + n, "ended": now - 50 + n,
                         "bar": {"done": len(files), "total": len(files), "unit": "files checked", "label": ""} if checks else None})
        with open(os.path.join(folder, "logs", f"{sid}.log"), "w", encoding="utf-8") as fh:
            fh.write(f"{spec.get('title') or sid}: done\n")
        if checks:
            with open(os.path.join(folder, "detail", f"{sid}.json"), "w", encoding="utf-8") as fh:
                json.dump({"kind": "checks", "result": "0 findings", "files": files, "level": "", "rc": 0, "note": "", "context": {}, "rules": [], "skipped": [],
                           "tools": [{"name": sid, "tool": "sample", "version": "1.0", "ran": True, "why": "", "fix": "", "facts": ["0 sample findings"],
                                      "failed": False, "level": "", "findings": []}]}, fh)
    with open(os.path.join(folder, "plan.json"), "w", encoding="utf-8") as fh:
        json.dump({"kind": "run", "mode": "local", "started": now - 60, "sections": plan}, fh)
    with open(os.path.join(folder, "state.json"), "w", encoding="utf-8") as fh:
        json.dump({"done": True, "started": now - 60, "ended": now - 40, "sections": sections}, fh)


def orphaned(parent: int, base: str, every: float = 2.0) -> None:
    """Gone with what started it: the page checks' run killed outright (nothing told this server to stop), its folder
    taken away all the same and its port let go, rather than left running till the computer restarts. Stopped as Ctrl-C
    stops it (the page's own folder removed too); if that hasn't ended it in a while, ended outright."""
    import signal
    import time
    while os.getppid() == parent:
        time.sleep(every)
    os.kill(os.getpid(), signal.SIGINT)
    time.sleep(10 * every)
    shutil.rmtree(base, True)
    os._exit(0)


def main(argv: list[str]) -> int:
    if len(argv) != 1 or not argv[0].isdigit():
        print("usage: python3 tests/pagechecks_server.py PORT", file=sys.stderr)
        return 2
    project = sample()
    if os.getppid() > 1:   # (started by something: the page checks' run, a terminal)
        import signal
        import threading
        signal.signal(signal.SIGINT, signal.default_int_handler)   # (as Ctrl-C stops it, even started where it's ignored: a shell's "&")
        threading.Thread(target=orphaned, args=(os.getppid(), os.path.dirname(project)), daemon=True).start()
    os.chdir(project)
    from callboard import devpage, devui
    devpage.Session.ok = lambda self, handler, port: True   # (every browser: the checks' own, a fresh one for each check)
    real = devpage.serve

    def serve(*args, **kw):   # (up until the checks stop it: never closed for a tab gone, nor for being idle)
        kw.update(gone=(1e9, 1e9), idle=None, open_browser=False)
        return real(*args, **kw)
    devpage.serve = serve
    data = devui.Data(runs=os.path.join(os.path.dirname(project), "runs"), root=project)
    return devui.serve(data, open_browser=False, port=int(argv[0]), scan=False)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
