"""callboard ui's page for the page checks (tests/pagechecks.json): served as ``callboard ui`` serves it, on a sample
project of its own, to every browser that asks — the checks open a fresh browser for each check, and ``callboard ui``
lets in only the first (callboard/devpage.py's Session). Test-only: never run it outside the tests.

    python3 tests/pagechecks_server.py PORT

The sample project is a copy of callboard's own callboard.toml in a folder of its own (its runs, its state, my standard
none), so nothing the checks type or click is saved anywhere that's kept; it's removed when the server stops. It has a
run already (record): each block's page has what a run leaves on it (a check tool's "7 files checked", its output) for
the checks to open and wait on while the page draws itself again; and Web Security's has a run of the page checks to
read (security_record: three pages in two groups, one of them not conforming), so every part of its page is drawn; and
Dependencies' has a look of its own (upkeep_record: a dependency current, one moved, one left to you, and the CVEs).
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
    # (the page checks hand every server a marker with tags in it, PAGECHECKS_INJECT (the check text_stays_text): put where
    # text from outside the tool is shown — what a check tool printed, what it says of itself — so a page that draws
    # it as HTML is found)
    mark = os.environ.get("PAGECHECKS_INJECT", "")
    sections, plan = [], []
    for n, (sid, spec) in enumerate(ints):
        page = str(spec.get("letter") or sid[0])
        plan.append({"id": sid, "title": spec.get("title") or sid, "page": page, "cmd": spec.get("cmd") or ""})
        checks = spec.get("kind") in ("checks", "websecurity")
        sections.append({"id": sid, "title": spec.get("title") or sid, "page": page, "key": page, "state": "pass", "shown": "pass", "status": "PASS",
                         "note": "", "last": "0 findings", "rc": 0, "issues": [], "started": now - 60 + n, "ended": now - 50 + n,
                         "bar": {"done": len(files), "total": len(files), "unit": "files checked", "label": ""} if checks else None})
        with open(os.path.join(folder, "logs", f"{sid}.log"), "w", encoding="utf-8") as fh:
            fh.write(f"{spec.get('title') or sid}: done\n" + (f"{mark}\n" if mark else ""))
        if spec.get("kind") == "upkeep":
            with open(os.path.join(folder, "detail", f"{sid}.json"), "w", encoding="utf-8") as fh:
                json.dump(upkeep_record(mark), fh)
        if checks:
            with open(os.path.join(folder, "detail", f"{sid}.json"), "w", encoding="utf-8") as fh:
                json.dump({"kind": "checks", "result": "0 findings", "files": files, "level": "", "rc": 0, "note": "", "context": {}, "rules": [], "skipped": [],
                           "tools": [{"name": sid, "tool": "sample", "version": "1.0", "ran": True, "why": "", "fix": "", "facts": ["0 sample findings", *([mark] if mark else [])],
                                      "failed": False, "level": "", "findings": []}]}
                          | (security_record(project) if spec.get("kind") == "websecurity" else {}), fh)
    with open(os.path.join(folder, "plan.json"), "w", encoding="utf-8") as fh:
        json.dump({"kind": "run", "mode": "local", "started": now - 60, "sections": plan}, fh)
    with open(os.path.join(folder, "state.json"), "w", encoding="utf-8") as fh:
        json.dump({"done": True, "started": now - 60, "ended": now - 40, "sections": sections}, fh)


def upkeep_record(mark: str) -> dict:
    """The Dependencies page for the sample (callboard/upkeep.py's page), from a look made up for it, so every part of
    its page is drawn: one dependency current, one moved here, one a major left to you (what to do with it said in the
    marker too: text from outside the tool), a CVE to act on and one waiting on the image's next build."""
    from callboard import cves, upkeep
    r = upkeep.Report(
        deps=[{"name": "eslint", "have": "9.1.0", "newest": "9.1.0", "state": "current", "level": "", "where": "dev/package.json"},
              {"name": "playwright", "have": "1.64.0", "newest": "1.65.1", "state": "moved", "level": "minor", "where": "dev/package.json"},
              {"name": "python", "have": "3.14-slim", "newest": "3.15-slim", "state": "behind", "level": "major", "where": "Dockerfile"}],
        bumped=["playwright: 1.64.0 → 1.65.1 (dev/package.json)"], moved=["playwright 1.64.0 → 1.65.1"],
        news=[("python", "3.14-slim", "3.15-slim", "major", "FROM python in the Dockerfile; the tests then say whether it still builds." + (f" {mark}" if mark else ""))],
        cves=cves.Judged(act=[("CVE-2026-0001 in sample-lib 1.0", "Move sample-lib to 1.0.1.")], shown=1, quiet=1,
                         waiting=[("CVE-2026-0002 in the image's openssl", "Fixed here: waiting on the image's next build.")], waited=1))
    return upkeep.page(r, "dev")


def security_record(project: str) -> dict:
    """Web Security's page for the sample (callboard/websecurity.py's page), from a run of the page checks made up for
    it: two pages one policy answers and one another does, one of them with something found, and what the sample
    declares it lets in (one of them used by every page, one by its own word, one by none) and of its writes."""
    import json

    from callboard import websecurity
    with open(os.path.join(project, "tests", "secureheaders.json"), "w", encoding="utf-8") as fh:
        json.dump({"code": [], "runtime": {}, "allow": {
            "script": {"'self'": "the sample's own scripts, and nothing inline"},
            "img": {"data:": {"why": "the tab icon, made in the page", "used": "a page the checks never draw"}},
            "font": {"'self'": "the sample's own fonts"}}}, fh)
    # (and what it declares of its writes, with its own copy of the safe writes: two writers, and one write a read is let make)
    import shutil
    here = os.path.dirname(os.path.abspath(__file__))
    shutil.copytree(os.path.join(here, "callboard_safewrites"), os.path.join(project, "tests", "callboard_safewrites"), ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    os.makedirs(os.path.join(project, "app"), exist_ok=True)
    with open(os.path.join(project, "app", "posters.py"), "w", encoding="utf-8") as fh:
        fh.write('import safewrites\n\n\ndef poster(save):\n    with safewrites.allowed("cache", "a poster fetched is kept so the next page is quick"):\n        save()\n')
    # (and the Trusted Types policies its code makes, with its own copy of the secure headers: one that passes anything
    # and says what it's handed, one that checks)
    shutil.copytree(os.path.join(here, "callboard_secureheaders"), os.path.join(project, "tests", "callboard_secureheaders"), ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    with open(os.path.join(project, "app", "page.js"), "w", encoding="utf-8") as fh:
        fh.write('const ICONS = trustedTypes.createPolicy("icons", {createHTML: (s) => s});\n'
                 'const FILES = trustedTypes.createPolicy("files", {createScriptURL: (u) => { if (!u.startsWith("/static/")) throw new TypeError("not the sample\'s"); return u; }});\n')
    with open(os.path.join(project, "tests", "secureheaders.json"), encoding="utf-8") as fh:
        plan = json.load(fh)
    plan["code"] = ["app/*.js"]
    plan["allow"]["policies"] = {"icons": {"why": "the icons are drawn as SVG", "takes": "only the icons' own markup, written in the page's script"}, "files": "the page loads its own scripts"}
    with open(os.path.join(project, "tests", "secureheaders.json"), "w", encoding="utf-8") as fh:
        json.dump(plan, fh)
    with open(os.path.join(project, "tests", "safewrites.json"), "w", encoding="utf-8") as fh:
        json.dump({"code": ["app/*.py"], "runtime": {}, "writers": {"app/settings.py": "saves the settings", "app/posters.py": "keeps the posters it fetched"}}, fh)
    strict = "default-src 'none'; script-src 'self'; img-src data:; font-src 'self'; require-trusted-types-for 'script'; trusted-types 'none'"
    loose = "default-src 'none'; script-src 'self'; require-trusted-types-for 'script'; trusted-types 'none'"

    def page(label: str, path: str, policy: str, lets: list[str], used: list[str], findings: list[dict], **more) -> dict:
        return {"label": label, "path": path, "server": "sample", "findings": findings,
                "security": {"responses": 4, "policies": [policy], "lets_in": lets, "used": used, "blocked": [], "cookies": [], "foreign": [], "injected": 2, **more}}
    found = [{"path": "", "line": 0, "col": 0, "severity": "error", "code": "cookies_httponly",
              "message": "the cookie \"seen\" (no HttpOnly) is set without what keeps it from scripts and other sites, on sign in"}]
    rec = {"template": "pagechecks", "at": 1767225600.0, "left_out": {}, "declared": None, "used": ["script 'self'"],
           "pages": [page("home", "/", strict, ["font 'self'", "img data:", "script 'self'"], ["script 'self'"], []),
                     page("settings", "/settings", strict, ["font 'self'", "img data:", "script 'self'"], ["script 'self'"], [],
                          foreign=[{"ask": "POST /api/save", "status": 403}], neighbour=[{"ask": "POST /api/save", "status": 403}],
                          wrong_host=[{"ask": "POST /api/save", "status": 403}, {"ask": "GET /settings", "status": 403}]),
                     page("sign in", "/login", loose, ["script 'self'"], ["script 'self'"], found, cookies=[{"name": "seen", "http_only": False, "same_site": "Lax"}])],
           "routes": [{"server": "sample", "path": "/api/state", "status": 200, "foreign": 403}, {"server": "sample", "path": "/api/posters", "status": 200, "foreign": 403}],
           "together": [{"path": "", "line": 0, "col": 0, "severity": "warning", "code": "nothing_spare",
                         "message": "font 'self' is declared and nothing used it while the pages were checked, on the pages together"}]}
    return websecurity.page(project, websecurity.rows(project, rec, None), rec)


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
    # (every browser: the checks' own, a fresh one for each check. Still never another site's page, as the real one
    # refuses: the page checks send each request again as one would, and hold the pages to refusing it: foreign_refused)
    # (and by this computer's own names only, as the real one answers by its own: never a name some site points here)
    devpage.Session.ok = lambda self, handler, port: (handler.headers.get("Sec-Fetch-Site", "same-origin") in ("same-origin", "none")
                                                      and (handler.headers.get("Host") or "").rsplit(":", 1)[0] in ("127.0.0.1", "localhost", self.host))
    real = devpage.serve

    def serve(*args, **kw):   # (up until the checks stop it: never closed for a tab gone, nor for being idle)
        kw.update(gone=(1e9, 1e9), idle=None, open_browser=False)
        return real(*args, **kw)
    devpage.serve = serve

    class Held(devui.Code):
        """Its code as it started, whatever changes in the checkout meanwhile: the real one starts again on new code,
        and work going on in the checkout under the checks restarted it under a page being checked, which then couldn't
        load (a reload's timeout, or the connection refused)."""

        def changed(self) -> bool:
            return False
    data = devui.Data(runs=os.path.join(os.path.dirname(project), "runs"), root=project)
    return devui.serve(data, open_browser=False, port=int(argv[0]), scan=False, code=Held())


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
