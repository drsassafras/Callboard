#!/usr/bin/env python3
"""Unit Tests, for a project that brings no test runner of its own: one bar, whatever languages its tests are in — its
Python suite (pytest's, or unittest's discovery where it has no pytest), go test ./..., npm test — each runner one after
another into the bar every run of tests has on callboard's board. Each runs where the project has tests in its language,
unless callboard.toml says ([unit] python, go, node = true or false: the Integrations page's checkboxes).

    callboard tool unittests              # the suite, as callboard init sets it up for a Python project
    callboard tool unittests -k export    # what follows is the runner's own (pytest's -k, -x…; unittest's start folder)
    callboard tool unittests --coverage   # and what of the package the Python tests ran, saved for callboard/coverage.py
    callboard tool unittests --workers 4  # four processes at once (auto: one per CPU core); else callboard.toml's
                                          # [unit] workers, else one — safe wherever tests share files or ports

The whole Python suite saves its coverage (callboard/coverage.py's ``measured``) whenever callboard.toml has a Coverage
block, so the block after this one reads it as it is; a part of the suite (-k …) saves it only with --coverage.

The tests run in the project's Python (the one running this: callboard's board activates the project's .venv), with
callboard/testfeed.py inside the runner saying each test as it ends. Here the bar is drawn from that (callboard/progress.py's,
the four counts: failed, warnings, passed and the total), each failure is told as it comes, and the result line is the
one every run of tests says, with what it ran on ("Python 3.15.2 · pytest 9.0.1"). What a failure, a printed warning and
a skipped test are held as is the integration's rules in callboard.toml ([unit] failures, warnings, skipped); the exit
code is callboard/policy.py's from them. A test skipped because something it needs isn't on this computer
(callboard/needs.py) isn't a skip of its own: it's held to [unit] missing (callboard init sets it to warn), and a
whole run keeps what was missing (needs.json in the project's cache) for the Environment block and callboard setup. Exit 2 when the runner couldn't run at all (pytest not installed, the tests
not found).
"""

import contextlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import threading
import time
from typing import IO

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the tests it runs)
from callboard import install, policy, schemas  # noqa: E402 — how a project's tests are found; what each outcome is held as; its settings
from callboard.progress import Progress, counted, detail, feeding, result, said, status, tell, tested, timed  # noqa: E402 — the bar the dev tools share

SCHEMA = schemas.TESTS   # (one schema for the tests: the levels, and a toggle per language's runner)
BAR = "unit"


def runner(root: str, cover: bool = False, part: str = "") -> list[str]:
    """The runner the project's tests are written for, as the code that starts it in the project's Python: pytest where
    the project uses it (install.uses_pytest, what callboard init reads), else unittest's discovery in tests/ or test/.
    ``cover``: run under callboard/coverage.py's tracer, what the tests reached saved for the Coverage block (``part``: a
    worker's, written there for the run to merge)."""
    feed = f"import sys; sys.path.append({HOME!r}); "   # (the install last: the project's own modules, tests/ too, come first)
    if install.uses_pytest(root):
        feed += "import pytest; "
        go = "lambda: pytest.main(['-p', 'callboard.testfeed', '-q', '--no-header', *sys.argv[1:]])"
    else:
        start = "tests" if os.path.isdir(os.path.join(root, "tests")) else "test" if os.path.isdir(os.path.join(root, "test")) else "."
        feed += "import importlib; "   # (testfeed imported as the run starts: under the tracer, when there's one)
        go = f"lambda: importlib.import_module('callboard.testfeed').run_unittest(sys.argv[1] if len(sys.argv) > 1 else {start!r})"
    if not cover:
        return ["-c", feed + f"sys.exit(({go})())"]
    # (coverage.py puts the install first on the path as it's imported: the path put back as it was)
    return ["-c", feed + f"path = sys.path[:]; from callboard import coverage; sys.path[:] = path; sys.exit(coverage.measured({go}, {part!r}))"]


def workers(held: policy.Rules | None, args: list[str]) -> tuple[int, list[str]]:
    """How many processes run the tests, and the runner's arguments without callboard's --workers: the flag (a number,
    or auto: one per CPU core), else callboard.toml's [unit] workers, else one (no file: the safe default)."""
    asked, rest = "", []
    it = iter(args)
    for a in it:
        if a == "--workers":
            asked = next(it, "")
        elif a.startswith("--workers="):
            asked = a.split("=", 1)[1]
        else:
            rest.append(a)
    if not asked and held is not None and "workers" in held.schema.settings:
        asked = held.text("workers")
    asked = asked.strip().lower()
    n = (os.cpu_count() or 1) if asked == "auto" else int(asked) if asked.isdigit() else 1
    return max(1, n), rest


def measuring(args: list[str]) -> bool:
    """Whether the Python tests save their coverage: asked (--coverage), or the whole suite run where callboard.toml has
    a Coverage block, the one that reads it (sys.monitoring, Python 3.12 on, does the counting)."""
    if not hasattr(sys, "monitoring"):
        return False
    if "--coverage" in args:
        return True
    path = policy.find_file()
    if args or not path:
        return False
    try:
        return any(i["kind"] == "coverage" for i in policy.Config(path).integrations(all_=True))
    except policy.ConfigError:
        return False


def rules() -> policy.Rules | None:
    """The rules the run is held to: its block's integration (CALLBOARD_INTEGRATION), else, run by hand, the first one
    that runs this tool, else the first of the tests kind. None without a callboard.toml (a failure fails it, as ever)."""
    path = policy.find_file()
    if not path:
        return None
    try:
        cfg = policy.Config(path)
        every = cfg.integrations(all_=True)
        id_ = os.environ.get("CALLBOARD_INTEGRATION", "")
        if not any(i["id"] == id_ and i["kind"] == "tests" for i in every):
            id_ = next((i["id"] for i in every if policy.runs_tool(i["cmd"], "unittests")), "") \
                or next((i["id"] for i in every if i["kind"] == "tests"), "")
        return policy.rules(id_, cfg=cfg) if id_ else None
    except policy.ConfigError as e:
        raise SystemExit(f"callboard.toml: {e}") from None


def verdict(r: policy.Rules | None, failed: int, warned: int, skipped: int, missing: int = 0) -> tuple[int, str]:
    """The exit code (policy.exit_code of each outcome's level) and the note the board shows beside the title when the
    worst of them is a warning or a note ("2 warnings"). ``missing``: tests skipped as missing what they need, held to
    [unit] missing (callboard init writes it as a warning: the run didn't test what it says it did)."""
    if r is None:
        return (1 if failed else 0), ""
    held = {k: r.level(k) for k in ("failures", "warnings", "skipped", "missing")}
    levels = [held["failures"]] * failed + [held["warnings"]] * warned + [held["skipped"]] * skipped + [held["missing"]] * missing
    worst = policy.worst([lv for lv in levels if lv != "off"])
    note = ""
    if worst in ("warn", "info"):
        note = " · ".join(counted(n, w) if w else f"{counted(n, 'test')} not run: missing what {'it needs' if n == 1 else 'they need'}"
                          for n, w, lv in ((failed, "failure", held["failures"]), (warned, "warning", held["warnings"]),
                                           (skipped, "skipped test", held["skipped"]), (missing, "", held["missing"])) if n and lv == worst)
    return policy.exit_code(levels), note


def wanted(held: policy.Rules | None, lang: str) -> bool:
    """Whether that language's runner runs: as callboard.toml sets it ([unit] python, go, node), else where the project
    has tests in that language (policy.toggle_default: install.test_languages)."""
    if held is not None and lang in held.schema.settings:
        return held.on(lang)
    return policy.toggle_default(SCHEMA.settings[lang])


class Tally:
    """The one bar every runner counts into, and what came of each test: the runners run one after another, each test
    they report one more of the total (a runner that knows its total says it at once; go test's grow as they start)."""

    def __init__(self):
        """A run's tally, its bar made when the first tests are counted."""
        self.progress: Progress | None = None
        self.workers = 1   # (how many processes run the Python tests: at the bar's right on the board)
        self.failed = self.skipped = self.warned = 0
        self.missing: dict[str, list[str]] = {}   # (what a test needed and didn't have, "pytest (package)": the tests)
        self.failures: list[dict] = []
        self.ran: list[str] = []
        self.broken: list[str] = []

    def grow(self, n: int) -> None:
        """``n`` more tests to run: the bar made, or its total grown."""
        if self.progress is None:
            self.progress = Progress(n, bar=BAR, tests=True, unit="tests")
            self.progress.workers = self.workers
            self.progress.show("running the tests", ticking=True)
        else:
            self.progress.total += n

    def warn(self, n: int) -> None:
        """``n`` more warnings, said on the bar."""
        self.warned += n
        if self.progress:
            self.progress.warned = self.warned

    def end(self, name: str, failed: bool = False, skipped: bool = False, text: str = "", counted: bool = True, missing: str = "") -> None:
        """A test ended (``counted``: it moves the bar; a teardown that fails after it doesn't again; ``missing``: skipped
        as missing what it needs, not a skip of its own)."""
        self.failed += 1 if failed else 0
        self.skipped += 1 if skipped and not missing else 0
        if skipped and missing:
            self.missing.setdefault(missing, []).append(name)
        if failed and text:
            self.failures.append({"test": name, "text": text})
            tell(f"{name}\n{text}")
        if counted and self.progress:
            self.progress.draw(name, self.failed, self.warned)


def run_python(t: Tally, args: list[str], cover: bool = False, n: int = 1, python: str = "", flags: tuple[str, ...] = (), on: str = "") -> None:
    """The Python suite (pytest's, or unittest's), callboard/testfeed.py inside it saying each test as it ends (``cover``:
    what it reached saved, runner()). ``n``: that many processes at once, each a share of the classes (testfeed's
    shard), their events read as they come into the one bar and their coverage merged. ``python``: another interpreter
    than the one running this (callboard/previews.py's: the next Python), ``flags`` its own options (-W error…) and
    ``on`` what to say it ran on ("Python 3.16.0a2")."""
    exe = python or sys.executable
    # (each runner's own output kept, not shown as it comes: its failures are told one by one from the feed, and the
    # rest is said at the end only when the run couldn't go at all)
    # (and the tests see nothing of the board's: no bar, no page, no context — a tool a test runs reads its own rules as it
    # would by hand, so the suite comes out the same wherever it's run; the install's whereabouts stay)
    env = {k: v for k, v in os.environ.items() if not (k.startswith("CALLBOARD_") and k != "CALLBOARD_HOME") and k != "PLEXCACHE_PROGRESS"}
    if cover:   # (the tests run with none of callboard's settings: the package the tracer counts, told on its own)
        from callboard import coverage
        env["CALLBOARD_COVERAGE_PACKAGE"] = coverage.PKG_NAME
    parts = tempfile.mkdtemp(prefix="callboard-coverage-") if cover else ""
    seen = {"started": False, "runner": ""}
    failed_before = t.failed
    lock = threading.Lock()
    procs: list[tuple[subprocess.Popen, int, IO[str]]] = []
    t.workers = n
    with contextlib.ExitStack() as files:   # (each worker's output, kept until the run's said what it needs of them)
        for k in range(n):
            read_fd, write_fd = os.pipe()
            e = dict(env, CALLBOARD_TESTS_FD=str(write_fd), **({"CALLBOARD_TESTS_SHARD": f"{k}/{n}"} if n > 1 else {}))
            out = files.enter_context(tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace"))
            try:
                proc = subprocess.Popen([exe, *flags, *runner(ROOT, cover, os.path.join(parts, f"{k}.json") if cover else ""), *args], cwd=ROOT,
                                        env=e, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, pass_fds=(write_fd,))
            except OSError as err:
                os.close(read_fd)
                os.close(write_fd)
                t.broken.append(f"the Python tests couldn't start: {err}")
                continue
            os.close(write_fd)
            procs.append((proc, read_fd, out))

        def take(ev: dict) -> None:
            if "runner" in ev:
                seen["runner"] = str(ev["runner"])
            elif "total" in ev:
                seen["started"] = True
                t.grow(int(ev["total"]))
            elif "warned" in ev:
                t.warn(int(ev["warned"]))
            elif "done" in ev or "failed_after" in ev:
                name = str(ev.get("id") or ev.get("done") or ev.get("failed_after"))
                text = str(ev.get("text") or "")
                if "failed_after" in ev:
                    t.end(name, True, False, text, counted=False)
                else:
                    t.end(str(ev["done"]) if not (ev.get("failed") and text) else name, bool(ev.get("failed")), bool(ev.get("skipped")), text,
                          missing=str(ev.get("missing") or ""))

        def read(fd: int) -> None:
            with os.fdopen(fd, encoding="utf-8", errors="replace") as events:
                for line in events:
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    with lock:   # (one bar, one tally: each worker's events one at a time)
                        take(ev)
        readers = [threading.Thread(target=read, args=(fd,), daemon=True) for _, fd, _ in procs]
        for r in readers:
            r.start()
        for r in readers:
            r.join()
        rcs, output = [], ""
        for proc, _, out in procs:
            rcs.append(proc.wait())
            out.seek(0)
            said_ = out.read()
            if proc.returncode not in (0, 1):
                output += said_
    if cover:   # (every worker's part, merged: what the whole suite reached)
        import shutil

        from callboard import coverage
        got = []
        for name in sorted(os.listdir(parts)):
            try:
                with open(os.path.join(parts, name), encoding="utf-8") as fh:
                    got.append(json.load(fh))
            except (OSError, ValueError):
                continue
        if len(got) == len(procs) and procs:
            coverage.save(coverage.merge(got), "passed" if all(rc == 0 for rc in rcs) else "failed")
        shutil.rmtree(parts, ignore_errors=True)
    runner_name = str(seen["runner"])
    t.ran += [on or f"Python {platform.python_version()}", *([runner_name] if runner_name.startswith("pytest") else [])]
    bad = [rc for rc in rcs if rc not in (0, 1)]
    if procs and (not seen["started"] or (bad and t.failed == failed_before)):
        # (the runner stopped before or between its tests: not installed, a test file that won't import, nothing found)
        lines = [x for x in output.strip().splitlines() if x.strip()]
        why = "pytest isn't installed in " + exe if "No module named 'pytest'" in output else (lines[-1] if lines else f"exit {bad[0] if bad else rcs[0]}")
        print(output.rstrip())
        t.broken.append(f"the Python tests didn't run: {why}")


def keep_missing(missing: dict[str, list[str]]) -> None:
    """What a whole run's tests were missing, kept in the project's cache (callboard/needs.py's needs.json): each need's
    what and kind, and the tests that needed it. Nothing missing: an empty list, so what was missing before is gone."""
    from callboard.needs import saved_path
    path = saved_path(ROOT)
    out = []
    for key, names in sorted(missing.items()):
        what, _, kind = key.partition(" (")
        out += [{"what": w, "kind": kind.rstrip(")"), "tests": names} for w in what.split(",")]   # (tools a test needs together: each its own)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"at": time.time(), "missing": out}, fh)
    except OSError:
        pass


def run_go(t: Tally, n: int = 1) -> None:
    """go test -json ./...: each test one more of the bar as it starts, counted as it ends; a package that won't build
    one failed test (its output the failure)."""
    import shutil
    if not shutil.which("go"):
        t.broken.append("the Go tests didn't run: go isn't installed")
        return
    t.ran.append(subprocess.run(["go", "env", "GOVERSION"], cwd=ROOT, capture_output=True, text=True, timeout=60).stdout.strip() or "Go")
    out: dict[str, list[str]] = {}
    tested: set[str] = set()
    with subprocess.Popen(["go", "test", "-json", *(["-p", str(n)] if n > 1 else []), "./..."], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, errors="replace") as proc:
        for line in proc.stdout or []:
            try:
                ev = json.loads(line)
            except ValueError:
                out.setdefault("", []).append(line)
                continue
            pkg, test, action = str(ev.get("Package") or ""), str(ev.get("Test") or ""), ev.get("Action")
            key = f"{pkg}.{test}" if test else pkg
            if action == "output":
                out.setdefault(key, []).append(str(ev.get("Output") or ""))
            elif test and action == "run":
                tested.add(pkg)
                t.grow(1)
            elif test and action in ("pass", "fail", "skip"):
                t.end(key, action == "fail", action == "skip", "".join(out.get(key, [])).rstrip() if action == "fail" else "")
            elif not test and action == "fail" and pkg not in tested:
                t.grow(1)
                t.end(pkg, True, False, "".join(out.get(pkg, []) or out.get("", [])).rstrip() or "the package didn't build")
    if proc.returncode not in (0, 1) and not t.progress:
        t.broken.append(f"the Go tests didn't run: {''.join(out.get('', [])).strip().splitlines()[-1:] or ['exit ' + str(proc.returncode)]}")


def run_node(t: Tally) -> None:
    """npm test: the project's own test script, which says nothing callboard can count — one test, passed or failed."""
    import shutil
    if not shutil.which("npm"):
        t.broken.append("the Node tests didn't run: npm isn't installed")
        return
    t.ran.append("npm test")
    t.grow(1)
    got = subprocess.run(["npm", "test", "--silent"], cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    t.end("npm test", got.returncode != 0, False, (got.stdout + got.stderr).strip()[-4000:] or f"exit {got.returncode}")


def main(argv: list[str] | None = None) -> int:
    """``callboard tool unittests``: each language's tests the project has on, run, and the result said."""
    args = list(sys.argv[1:] if argv is None else argv)
    held = rules()
    n, args = workers(held, args)
    cover = measuring(args)
    args = [a for a in args if a != "--coverage"]   # (callboard's, not the runner's)
    feed = feeding()
    started = time.monotonic()
    on = [lang for lang in ("python", "go", "node") if wanted(held, lang)]
    t = Tally()
    if not on:
        print(result("no tests to run: none found here, and none turned on ([unit] python, go, node)"))
        said(result("no tests to run"))
        return policy.BROKEN
    for lang in on:   # (one after another, into the one bar: the run's arguments are the Python runner's own)
        run_python(t, args, cover, n) if lang == "python" else run_go(t, n) if lang == "go" else run_node(t)
    return conclude(t, held, started, feed, whole=not args)


def conclude(t: Tally, held: policy.Rules | None, started: float, feed: bool, whole: bool = False) -> int:
    """A run of tests, said: the bar cleared, the result line every run of tests has, each failure and what was missing,
    the page's detail, and the exit code its rules give it (``whole``: every test was asked for, so what they were
    missing is kept). What callboard/previews.py's run ends with too."""
    progress = t.progress
    if progress:
        progress.clear()
    took = time.monotonic() - started
    if progress is None or (t.broken and not t.failed and progress.done == 0):
        why = "; ".join(t.broken) or "the tests didn't run"
        print(result(why))
        said(result(why))
        return policy.BROKEN
    done, failed, warned, skipped = progress.done, t.failed, t.warned, t.skipped
    missing = sum(len(v) for v in t.missing.values())
    if whole:   # (a whole run: what its tests were missing, kept for the Environment block and callboard setup)
        keep_missing(t.missing)
    if not feed and t.failures:
        for f in t.failures:
            print(f"\n{f['test']}\n{f['text']}")
    for what, names in t.missing.items():   # (on the board as each failure is told; by hand, printed)
        line = f"{counted(len(names), 'test')} not run: {what.split(' ')[0].replace(',', ', ')} not on this computer (callboard setup puts it here)"
        if feed:
            tell(line)
        else:
            print(line)
    gaps = [f"{counted(len(names), 'test')} {'needs' if len(names) == 1 else 'need'} {what.split(' ')[0].replace(',', ', ')}" for what, names in t.missing.items()]
    line = result(tested(done, failed, warned, progress.total, feed=feed), *t.ran, *gaps, *t.broken)
    print(line + timed(f"{took:.0f} s", *([counted(t.workers, "worker")] if t.workers > 1 else []), feed=feed))
    said(line)
    code, note = verdict(held, failed, warned, skipped, missing)
    if t.broken and code != policy.FAIL:   # (a runner that couldn't run: the run isn't whole, unless something failed)
        code = policy.BROKEN
    if note:
        status(note)
    detail({"kind": "tests", "passed": done - failed, "failed": failed, "warnings": warned, "skipped": skipped, "total": progress.total,
            "not_run": max(0, progress.total - done), "missing": missing, "took": round(took, 1), "workers": t.workers, "stopped": False, "ran_on": t.ran,
            "failures": [{"kind": "FAIL", "test": f["test"], "text": f["text"]} for f in t.failures], "times": []})
    return code


if __name__ == "__main__":
    sys.exit(main())
