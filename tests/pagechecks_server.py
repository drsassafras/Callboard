"""callboard ui's page for the page checks (tests/pagechecks.json): served as ``callboard ui`` serves it, on a sample
project of its own, to every browser that asks — the checks open a fresh browser for each check, and ``callboard ui``
lets in only the first (callboard/devpage.py's Session). Test-only: never run it outside the tests.

    python3 tests/pagechecks_server.py PORT

The sample project is a copy of callboard's own callboard.toml in a folder of its own (its runs, its state, my standard
none), so nothing the checks type or click is saved anywhere that's kept; it's removed when the server stops.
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
    return project


def main(argv: list[str]) -> int:
    if len(argv) != 1 or not argv[0].isdigit():
        print("usage: python3 tests/pagechecks_server.py PORT", file=sys.stderr)
        return 2
    project = sample()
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
