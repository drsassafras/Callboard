#!/usr/bin/env python3
"""Unit Tests, for a project that brings no test runner of its own: one bar, whatever languages its tests are in — its
Python suite (pytest's, or unittest's discovery where it has no pytest), go test ./..., npm test, and each other
language Ghostlight reads tests in: Java and Kotlin (Maven, Gradle), C# (dotnet test), Ruby (RSpec, rake test), PHP
(PHPUnit), Rust (cargo test), Swift (swift test, or an Xcode project's xcodebuild test), C and C++ (CTest, make test),
Perl (prove), Lua (busted), shell (Bats) — each runner one after another into the bar every run of tests has on
callboard's board. Each runs where the project has its tests in that language set up itself (callboard/install.py's
unit_found: the runner's or build's settings, and test files where it looks), unless callboard.toml says ([unit] python,
go, node, jvm… = true or false: the Integrations page's checkboxes).

    callboard tool unittests              # the suite, as callboard init sets it up for a Python project
    callboard tool unittests -k export    # what follows is the runner's own (pytest's -k, -x…; unittest's start folder)
    callboard tool unittests test_a.Class.test_it   # that test alone, by the name its failure gave (pytest's:
                                          # tests/test_a.py::test_it): the failure's fix on the board is this command
    callboard tool unittests --failed     # the Python tests that failed the last time they ran, alone (a whole run
                                          # takes them first, too)
    callboard tool unittests --fresh      # the tests run whatever passed before: without it, a whole Python suite that
                                          # passed clean within the day isn't run again while nothing it reads has
                                          # changed (the project's files, this Python and its packages, callboard) —
                                          # its result line says so, and since when
    callboard tool unittests --coverage   # and what of the package the Python tests ran, saved for callboard/coverage.py
    callboard tool unittests --workers 4  # four processes at once (auto: one and a half per CPU core); else callboard.toml's
                                          # [unit] workers, else one — safe wherever tests share files or ports
    callboard tool unittests --only OptimizerTests     # that class of the Python tests alone, by its name (as often as
                                                       # there are)
    callboard tool unittests --exclude WebCheckTests   # all but that class of the Python tests (as often as there are
                                          # classes to leave out: what another block runs, or what this run can't);
                                          # its coverage is saved only with --coverage

The Python the tests run in is started with the warnings and -X options this run's own was (``python -W
error::DeprecationWarning <the install>/callboard/unittests.py``: every deprecation an error, in each worker).

The whole Python suite saves its coverage (callboard/coverage.py's ``measured``) whenever callboard.toml has a Coverage
block, so the block after this one reads it as it is; a part of the suite (-k …) saves it only with --coverage.

The tests run in the project's Python (the one running this: callboard's board activates the project's .venv), with
callboard/testfeed.py inside the runner saying each test as it ends. Here the bar is drawn from that (callboard/progress.py's,
the four counts: failed, warnings, passed and the total), each failure is told as it comes, and the result line is the
one every run of tests says, with what it ran on ("Python 3.15.2 · pytest 9.0.1"). What a failure, a printed warning and
a skipped test are held as is the integration's rules in callboard.toml ([unit] failures, warnings, skipped); the exit
code is callboard/policy.py's from them. A test skipped because something it needs isn't on this computer
(callboard/needs.py) isn't a skip of its own: it's held to [unit] missing (callboard init sets it to warn), and a
whole run keeps what was missing (the project's own record in its cache: callboard/needs.py's saved_path) for the
Environment block and callboard install-missing. Exit 2 when the runner couldn't run at all (pytest not installed, the tests not
found), or there are no tests to run; in guest mode (a project with no callboard.toml: nothing of its own asks for tests)
no tests is a warning instead (exit 4), never a failure.
"""

import contextlib
import json
import os
import platform
import re
import shlex
import shutil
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
from callboard import budget, install, policy, schemas, settingcheck, toolsettings  # noqa: E402 — how a project's tests are found; what each outcome is held as; its settings; the runners' own, layer by layer
from callboard.progress import Progress, counted, detail, doing, feeding, issue, result, said, status, tell, tested, timed  # noqa: E402 — the bar the dev tools share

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
        go = f"lambda: importlib.import_module('callboard.testfeed').run_unittest({start!r}, sys.argv[1:])"   # (what's named: a folder to start in, or tests by name)
    # (its result said to the run as its last word — testfeed.over — before its Python ends: one that then never ends
    # is the run's to stop, not to wait for; ``LINGER``)
    # (testfeed looked up only once the run is over: pytest loads it itself, as its plugin)
    over = "(lambda rc: __import__('callboard.testfeed', fromlist=['over']).over(rc))"
    if not cover:
        return ["-c", feed + f"sys.exit({over}(({go})()))"]
    # (coverage.py puts the install first on the path as it's imported: the path put back as it was)
    return ["-c", feed + f"path = sys.path[:]; from callboard import coverage; sys.path[:] = path; sys.exit({over}(coverage.measured({go}, {part!r})))"]


def workers(held: policy.Rules | None, args: list[str]) -> tuple[int, list[str]]:
    """How many processes run the tests, and the runner's arguments without callboard's --workers: the flag (a number,
    or auto: one and a half per CPU core, what one tool has at most — budget.each), else callboard.toml's [unit] workers, else
    one (no file: the safe default)."""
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
    n = budget.each(budget.folder()) if asked == "auto" else int(asked) if asked.isdigit() else 1
    return max(1, n), rest


# How long a worker that has said its result may take to end (seconds): its tests are done and its coverage written, and
# what's left is its Python's own shutdown — one a test's thread or lock holds up for good would have the run wait for
# ever on it, so past this it's stopped, its result as it said it, and the run warned.
LINGER = float(os.environ.get("CALLBOARD_TESTS_LINGER") or 30)
PACE = 1.0   # how often a run of several workers asks what its share of the computer's is now (seconds)


def shared(queued: str, n: int) -> None:
    """A run's workers told how many of them work now (testfeed.Queue.has): ``n``, written whole to the queue's folder
    (a worker never reads half of it)."""
    try:
        with open(os.path.join(queued, budget.SHARE + ".new"), "w", encoding="utf-8") as fh:
            fh.write(str(n))
        os.replace(os.path.join(queued, budget.SHARE + ".new"), os.path.join(queued, budget.SHARE))
    except OSError:   # (the folder gone: the run's over)
        pass


def left_out(args: list[str]) -> tuple[tuple[str, ...], list[str]]:
    """The classes of the Python tests the run leaves out (--exclude <Class>, as often as there are: by the class's
    name alone, as Dionysus's tests/run.py took them), and the runner's arguments without callboard's --exclude."""
    out, rest = [], []
    it = iter(args)
    for a in it:
        if a == "--exclude":
            out.append(next(it, ""))
        elif a.startswith("--exclude="):
            out.append(a.split("=", 1)[1])
        else:
            rest.append(a)
    return tuple(dict.fromkeys(x for x in out if x)), rest


def only_of(args: list[str]) -> tuple[tuple[str, ...], list[str]]:
    """The classes of the Python tests the run is of alone (--only <Class>, as often as there are: by the class's name
    alone, as --exclude takes those it leaves out), and the runner's arguments without callboard's --only."""
    out, rest = [], []
    it = iter(args)
    for a in it:
        if a == "--only":
            out.append(next(it, ""))
        elif a.startswith("--only="):
            out.append(a.split("=", 1)[1])
        else:
            rest.append(a)
    return tuple(dict.fromkeys(x for x in out if x)), rest


PAGES_AT_ONCE = "PAGECHECKS_WORKERS"   # (the page checks' template's: how many pages it checks at once)
OWN_START = "lazy_imports"   # (how bin/callboard starts callboard's own Python, a quicker start: not an option for the project's tests)


def own_options() -> tuple[str, ...]:
    """The warnings (-W) and -X options this run's Python was started with, for the Python it runs the tests in: a run
    started with every deprecation an error holds its tests to that, in each of its workers."""
    out = [f"-W{w}" for w in sys.warnoptions]
    for k, v in getattr(sys, "_xoptions", {}).items():
        if k != OWN_START:
            out += ["-X", k if v is True else f"{k}={v}"]
    return tuple(out)


AGAIN = "callboard tool unittests "   # (what runs tests by name: a failure's fix is this and its name)


def again_for(test: str) -> str:
    """The command that runs one Python test again alone, by its name as the runner says it (unittest's
    test_a.Class.test_it, pytest's tests/test_a.py::test_it): a failure's fix, to paste as it is."""
    return AGAIN + shlex.quote(test)


def one_test(name: str) -> bool:
    """Whether a run's argument names one test alone (not a class, a file, a folder or an option of the runner's)."""
    if name.startswith("-") or os.path.exists(os.path.join(ROOT, name)):
        return False
    last = name.rsplit("::", 1)[-1].split("[", 1)[0] if "::" in name else name.rsplit(".", 1)[-1] if name.count(".") >= 2 else ""
    return last.startswith("test")


def measuring(args: list[str]) -> bool:
    """Whether the tests save their coverage (Python's and Go's): asked (--coverage), or the whole suite run where callboard.toml has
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
    """The rules the run is held to: its block's integration (CALLBOARD_INTEGRATION: a tests one, or a previews one
    whose own route runs this tool — the suite in the image a project builds on what comes next, held to that block's
    rules), else, run by hand, the first one that runs this tool, else the first of the tests kind. None without a
    callboard.toml (a failure fails it, as ever)."""
    path = policy.find_file()
    if not path:
        return None
    try:
        cfg = policy.Config(path)
        every = cfg.integrations(all_=True)
        id_ = os.environ.get("CALLBOARD_INTEGRATION", "")
        if not any(i["id"] == id_ and i["kind"] in ("tests", "previews") for i in every):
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


def judged(held: policy.Rules, failed: int, warned: int = 0, skipped: int = 0, missing: int = 0, broken: bool = False):
    """How another gate's rules hold a run that found that much (``verdict``, by them): the judge policy.lit gives each
    gate. A gate whose settings differ can't say: its tests would run another way."""
    def by(r: policy.Rules) -> int:
        if r.settings() != held.settings():
            raise ValueError("another gate's settings: its tests would run another way")
        rc = verdict(r, failed, warned, skipped, missing)[0]
        return policy.BROKEN if broken and rc != policy.FAIL else rc
    return by


def wanted(held: policy.Rules | None, lang: str) -> bool:
    """Whether that language's runner runs: as callboard.toml sets it ([unit] python, go, node, jvm…), else where the
    project has its tests in that language set up (policy.toggle_default: install.test_languages)."""
    if held is not None and lang in held.schema.settings:
        return held.on(lang)
    return policy.toggle_default(SCHEMA.settings[lang])


CAUSE = re.compile(r"^(?:[A-Za-z_][\w.]*\.)?[A-Za-z_]\w*(?:Error|Exception|Exit|Interrupt|Failure)(?::\s*(.*))?$")
CAUSE_WIDE = 160   # (the most of a cause an issue says: an assertion's 100 KB, its start)


def cause(text: str) -> str:
    """What a test failed of, in a line: a Python traceback's last exception (an AssertionError its message alone,
    the first line of it), cut at CAUSE_WIDE — the same for each of twenty tests whose server didn't start, so the
    board folds them into one (board.folded). "" when the text has none (go test's, a runner's own): it isn't folded."""
    found = ""
    for line in text.splitlines():
        m = CAUSE.match(line.strip())
        if m and not line.startswith((" ", "\t")):
            found = line.strip()
            if found.startswith("AssertionError"):
                found = (m.group(1) or "").strip() or "AssertionError"
    if (m := COMPARED.match(found)) and len(found) > CAUSE_WIDE:   # (assertIn's, assertEqual's: each side's start, and its size)
        found = f"{_side(m.group(1))} {m.group(2)} {_side(m.group(3))}"
    return found if len(found) <= CAUSE_WIDE else found[:CAUSE_WIDE] + "…"


COMPARED = re.compile(r"^('.*') (not found in|unexpectedly found in|!=|==) ('.*')$", re.S)


def _side(literal: str) -> str:
    """One side of a comparison an assertion says, as a cause says it: whole when it's short, else its start and how
    long it is ('(function(){let INFO=…' (91,233 characters))."""
    return literal if len(literal) <= 40 else f"{literal[:32]}…' ({len(literal) - 2:,} characters)"


class Tally:
    """The one bar every runner counts into, and what came of each test: the runners run one after another, each test
    they report one more of the total (a runner that knows its total says it at once; go test's grow as they start).
    The total is what's expected of the whole run, not only what's been counted so far: each runner not done yet counts
    as the tests it had the last whole run (``expect``: kept in the project's cache, else go test's own estimate,
    ``estimate``), or as many as it has said, if that's more; one that's done, or that has said its own total (the
    Python suite once every worker has), as just what it said."""

    def __init__(self, expected: dict[str, int] | None = None):
        """A run's tally, its bar made when the first tests are counted (``expected``: each runner's tests, as last run)."""
        self.progress: Progress | None = None
        self.lang = ""   # (the runner counting now: what it grows is its own)
        self.expected = dict(expected or {})
        self.grown: dict[str, int] = {}   # (each runner's tests said so far)
        self.known: set[str] = set()   # (runners done, or that said their own total: just what they said)
        self.workers = 1   # (how many processes run the Python tests: at the bar's right on the board)
        self.failed = self.skipped = self.warned = 0
        # (of what's skipped or missing what it needs, those that are a part of a test — a subtest: told, each with
        # its reason, and held as the rest are, but not counted as a test of its own; the test is, as what it came to)
        self.parts = 0
        self.warn_level = "warning"   # (what a warning the run prints is among the board's issues, as [unit] warnings holds it: main sets it; "" off)
        self.missing: dict[str, list[str]] = {}   # (what a test needed and didn't have, "pytest (package)": the tests)
        self.skips: list[dict] = []   # (each test skipped, not as missing what it needs: {"test", "why"} — why, as it said)
        self.failures: list[dict] = []
        self.causes: set[str] = set()   # (what the tests that failed failed of, as said: cause — a traceback told once a cause)
        self.held: policy.Rules | None = None   # (the rules it runs by: main sets them; as the run finds things, the gates they settle are lit)
        self.lit: tuple = ()   # (what the run had found when the gates were last lit: lit again only when that changes)
        self.ran: list[str] = []
        self.broken: list[str] = []
        # (the Python tests this run ran and those of them that failed, by the names their runner gives them: what the
        # next run takes first, and ``--failed`` runs alone — keep_failed)
        self.ids_run: set[str] = set()
        self.ids_failed: set[str] = set()
        self.followed = False   # (showing another run's bar, waiting its turn behind it: follow)
        # (what the tests counting now run on, when the run has them on more than one thing — the previews of a Home
        # Assistant integration, a row each: said with each failure and skip of theirs)
        self.where = ""
        # (parts of the run that couldn't be set up, as said — a row with no Python for it here, no Docker: each held as
        # a test missing what it needs, never as passed)
        self.notrun: list[str] = []

    def total(self) -> int:
        """The run's tests as expected now: each runner's as said, or as last run while it's under way or still to come."""
        return sum(n if lang in self.known else max(n, self.expected.get(lang, 0)) for lang, n in self.grown.items()) + \
            sum(n for lang, n in self.expected.items() if lang not in self.grown and lang not in self.known)

    def begin(self, lang: str) -> None:
        """``lang``'s runner starts: what's said now is its."""
        self.lang = lang
        self.grown.setdefault(lang, 0)

    def settle(self, lang: str = "") -> None:
        """``lang``'s runner (the one counting) is done, or has said its whole total: its count just what it said."""
        self.known.add(lang or self.lang)
        if self.progress is not None:
            self.progress.total = self.total()

    def bar(self) -> Progress:
        """The run's bar, made now if it isn't yet: its total the tests expected so far."""
        if self.progress is None:
            self.progress = Progress(self.total(), bar=BAR, tests=True, unit="tests")
        return self.progress

    def waiting(self, label: str) -> None:
        """Waiting its turn behind another run of the same tests (``under_way``): the bar made now, none of the tests
        it expects done yet, and saying so: on the board a count from the start, never a row that says nothing of them."""
        self.bar().show(label, ticking=True)

    def follow(self, rec: dict) -> None:
        """The other run's bar as it shares it, this run's meanwhile (``under_way``): its tests as they go, and the
        board's header saying whose they are (FOLLOWING)."""
        if not self.followed:
            doing(FOLLOWING)
            self.followed = True
        self.bar().follow(rec)

    def unfollow(self) -> None:
        """The other run over and nothing of it to take (it didn't pass clean): this run's own bar and header from now."""
        if self.followed:
            doing("")
            self.followed = False
        self.progress = None

    def grow(self, n: int) -> None:
        """``n`` more tests to run: the bar made (or the one waiting its turn taken up), or its total grown."""
        self.grown[self.lang] = self.grown.get(self.lang, 0) + n
        if self.progress is None or self.progress.workers is None:
            bar = self.bar()
            bar.total, bar.workers = self.total(), self.workers
            if self.workers == 1:   # (one process runs them: at work — the row's "1/1 worker"; several say theirs as they go, run_python)
                bar.busy = bar.has = 1
            bar.show("running the tests", ticking=True)
        else:
            self.progress.total = self.total()

    def whole_skipped(self) -> int:
        """The tests skipped, whole (missing what they need, or not): what the bar and the result line count beside
        those passed and failed — the three make the total; a part of a test skipped isn't one of them."""
        return max(0, self.skipped + sum(len(v) for v in self.missing.values()) - self.parts)

    def warn(self, n: int, text: str = "") -> None:
        """``n`` more warnings, said on the bar; and what it is (``text``, as the runner said it) one of the board's
        issues as it comes, as a failure is: never only a count."""
        self.warned += n
        if self.progress:
            self.progress.warned = self.warned
        if self.warn_level:
            issue(self.warn_level, text or counted(n, "warning") + " printed by the tests, with nothing said of what", where=getattr(self, "where", ""))
        self.early()

    def early(self) -> None:
        """Every gate that what the run has found so far already settles lit now, not at the end (policy.lit's early):
        a failed test, a warning, a skipped test or one missing what it needs is that gate's failure, warning or note
        however the rest goes. Lit again only when there's a new kind of thing found: the counts don't change a level."""
        missing = sum(len(v) for v in self.missing.values())
        found = (bool(self.failed), bool(self.warned), bool(self.skipped), bool(missing))
        if self.held is None or found == self.lit or not any(found):
            return
        self.lit = found
        f, w, s, m = (int(x) for x in found)
        policy.lit(self.held.id, judged(self.held, f, w, s, m), verdict(self.held, f, w, s, m)[0], self.held, early=True)

    def end(self, name: str, failed: bool = False, skipped: bool = False, text: str = "", counted: bool = True, missing: str = "",
            why: str = "", fix: str = "", part: bool = False) -> None:
        """A test ended (``counted``: it moves the bar; a teardown that fails after it doesn't again; ``missing``: skipped
        as missing what it needs, not a skip of its own; ``why``: a skip's reason, as the test said it; ``fix``: the
        command that runs it again alone, where there's one). A failure is one of the board's Issues, by its name: never
        the run's last line standing in for it."""
        if part and skipped and not failed:   # (a part of a test, skipped: told and held, its test counted when it ends)
            self.parts += 1
            counted = False
        where = getattr(self, "where", "")
        on = f"{name} ({where})" if where else name   # (kept with what it ran on: the same test fails on one row and not another)
        self.failed += 1 if failed else 0
        self.skipped += 1 if skipped and not missing else 0
        if skipped and not missing:
            self.skips.append({"test": on, "why": why})
        if skipped and missing:
            self.missing.setdefault(missing, []).append(name)
        why = cause(text) if failed else ""
        if failed and text:
            self.failures.append({"test": on, "text": text})
            if why not in self.causes:   # (told in full once a cause: the next of it only in its log, its issue folded with the first's)
                tell(f"{name}\n{text}", where=where) if where else tell(f"{name}\n{text}")   # (said with what it ran on, where the run says)
        if failed:
            log = f"{name}\n{text}" if text and why and why in self.causes else ""
            said_as = f"FAIL: {name}" + (f": {why}" if why else "")
            issue("error", said_as, fix=fix, where=where, log=log) if where else issue("error", said_as, fix=fix, log=log)
            if why:
                self.causes.add(why)
        self.early()
        if counted and self.progress:   # (every test skipped, missing what it needs or not, in the bar's skipped count: never as passed)
            self.progress.draw(name, self.failed, self.warned, self.whole_skipped())


def tests_env() -> dict[str, str]:
    """The environment the tests run in: this one, with none of callboard's settings (CALLBOARD_*, but where the install
    is) and without the install on Python's path, as the board gives its blocks it (home.env) — every program a test
    started would find callboard there, never running the lines a tool has for finding it by hand, and what the tests
    reached would depend on where they ran. The runner puts the install on its own path, last (``runner``)."""
    env = {k: v for k, v in os.environ.items() if not (k.startswith("CALLBOARD_") and k != "CALLBOARD_HOME")}
    if "PYTHONPATH" in env:
        env["PYTHONPATH"] = home.off_path(env["PYTHONPATH"])
        if not env["PYTHONPATH"]:
            del env["PYTHONPATH"]
    return env


def run_python(t: Tally, args: list[str], cover: bool = False, n: int = 1, python: str = "", flags: tuple[str, ...] = (), on: str = "", whole: bool = False,
               exclude: tuple[str, ...] = (), only: tuple[str, ...] = ()) -> None:
    """The Python suite (pytest's, or unittest's), callboard/testfeed.py inside it saying each test as it ends (``cover``:
    what it reached saved, runner()). ``n``: that many processes at once, taking the classes from one queue (testfeed's
    Queue), their events read as they come into the one bar and their coverage merged. ``python``: another interpreter
    than the one running this (callboard/previews.py's: the next Python), ``flags`` its own options (-W error…) and
    ``on`` what to say it ran on ("Python 3.16.0a2"). ``exclude``: the test classes left out (--exclude: testfeed's); ``only``: the classes it's of alone (--only)."""
    exe = python or sys.executable
    # (each runner's own output kept, not shown as it comes: its failures are told one by one from the feed, and the
    # rest is said at the end only when the run couldn't go at all)
    # (and the tests see nothing of the board's: no bar, no page, no context — a tool a test runs reads its own rules as it
    # would by hand, so the suite comes out the same wherever it's run; the install's whereabouts stay)
    env = tests_env()
    if exclude:
        env["CALLBOARD_TESTS_EXCLUDE"] = ",".join(exclude)
    if only:
        env["CALLBOARD_TESTS_ONLY"] = ",".join(only)
    if cover:   # (the tests run with none of callboard's settings: the package the tracer counts, told on its own)
        from callboard import coverage
        env["CALLBOARD_COVERAGE_PACKAGE"] = coverage.PKG_NAME
    parts = tempfile.mkdtemp(prefix="callboard-coverage-") if cover else ""
    # (the runs a test's own tools start are among a folder of this run's, never the computer's: they're the work of
    # the worker running the test, counted there already — budget.folder. The page checks' pages are still borrowed of
    # the computer's, told apart below: RUNS_VAR)
    apart = tempfile.mkdtemp(prefix="callboard-runs-")
    env[budget.APART_VAR] = apart
    seen = {"started": False, "runner": ""}
    totals = [0]   # (the workers that have said their share's total)
    failed_before = t.failed
    lock = threading.Lock()
    procs: list[tuple[subprocess.Popen, int, IO[str]]] = []
    t.workers = n
    # (several workers: one queue of the suite's classes, each worker taking the next as it's done with its last,
    # the longest the last run took first: testfeed's Queue)
    queued = tempfile.mkdtemp(prefix="callboard-queue-") if n > 1 else ""
    among: budget.Among | budget.Lent | None = None
    has = [n]   # (how many of the run's workers may work now)
    with contextlib.ExitStack() as files:   # (each worker's output, kept until the run's said what it needs of them)
        if queued:
            files.callback(lambda: (keep_times(queued, whole), shutil.rmtree(queued, ignore_errors=True)))
            # (its workers, of the computer's: all it asked for alone, its share with other runs under way — said to
            # its workers before the first starts, and again as the others start and end: ``paced``)
            among = budget.among(n, priority=budget.PRIORITY["tests"])   # (the tests: the first priority, unless its board told it another; in a container, the place its starter lent it)
            files.callback(among.close)
            has[0] = among.allowed()
            # (about to be at work, every one it may, and all of them wanted: said at once, so a run that starts beside it counts them)
            among.tell(has[0], n)
            shared(queued, has[0])
        # (the pages a project's page checks draw at once — its copy of the template, one group of the suite and often
        # its longest: as many as the run has workers, not the template's own guess of 2 to 6; most of a page's check
        # is waiting, so on a Mac twelve at once took 132 s where six took 198, for the same processor time. But never
        # more than the CPU cores it may use (budget.pages): a page is a browser's drawing, and in a 4-core VM twelve
        # starved each other until pages timed out. Said only where the run has several workers and nothing has said it already)
        pages = {} if n < 2 or env.get(PAGES_AT_ONCE) else {PAGES_AT_ONCE: str(budget.pages(n))}
        # (and the folder of runs this one is among, for a page check in a worker to borrow its pages from — budget.Borrowed:
        # they count against the run's workers, who wait for them, so pages and workers together are never more than
        # the computer gives; a run lent its place in a container has none to tell)
        if isinstance(among, budget.Among):
            pages[budget.RUNS_VAR] = among.where
        for k in range(n):
            out = files.enter_context(tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace"))
            started_ = _start_worker(t, [exe, *flags, *runner(ROOT, cover, os.path.join(parts, f"{k}.json") if cover else ""), *args],
                                     dict(env, **pages), queued, k, out)
            if started_ is not None:
                procs.append((started_[0], started_[1], out))

        running: dict[int, tuple[str, float]] = {}   # (each worker's test under way, and since when: the bar names the newest)
        held: dict[int, str] = {}   # (each worker's group taken from the queue and not yet done)
        idle: set[int] = set()   # (the workers waiting their turn, done with the queue, or ended: the rest are at work)
        parked: set[int] = set()   # (those of them waiting their turn, with tests still to take: at work as soon as there's room)
        said_over: dict[int, tuple[int, float]] = {}   # (each worker's result as it said it, its tests done, and when)
        stopped: dict[int, int] = {}   # (those stopped for never ending after that, and the result each had said)

        def working() -> None:
            """The bar told how many of its workers are at work, of all it has (a run of several): the rest wait for
            room among the computer's, or have no test left to take."""
            if queued and t.progress is not None:
                t.progress.working(max(0, len(procs) - len(idle)), max(len(procs), 1))

        def take(ev: dict, k: int = 0) -> None:
            if "start" in ev:
                running[k] = (str(ev["start"]), time.time())
                if t.progress is not None:
                    t.progress.show(str(ev["start"]), ticking=True)
            elif "group" in ev:
                held[k] = str(ev["group"])
                idle.discard(k)
                parked.discard(k)
                working()
            elif "idle" in ev:
                idle.add(k)
                parked.add(k) if ev.get("parked") else parked.discard(k)
                working()
            elif "over" in ev:
                said_over[k] = (int(ev["over"]), time.time())
            elif "runner" in ev:
                seen["runner"] = str(ev["runner"])
            elif "total" in ev:
                seen["started"] = True
                totals[0] += 1
                t.grow(int(ev["total"]))
                if totals[0] == len(procs):   # (every worker's share said: the suite's whole total, not a guess)
                    t.settle()
            elif "warned" in ev:
                t.warn(int(ev["warned"]), str(ev.get("text") or ""))
            elif "done" in ev or "failed_after" in ev:
                _test_ended(t, ev, python)
                if "failed_after" not in ev:
                    running.pop(k, None)
                    if running and t.progress is not None:   # (another still under way: named again, its seconds from when it started)
                        label, since = max(running.values(), key=lambda r: r[1])
                        t.progress.show(label, ticking=True, since=since)

        def read(fd: int, k: int) -> None:
            with os.fdopen(fd, encoding="utf-8", errors="replace") as events:
                for line in events:
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    with lock:   # (one bar, one tally: each worker's events one at a time)
                        take(ev, k)
            with lock:   # (its worker ended: at work no longer)
                idle.add(k)
                parked.discard(k)
                working()

        over = threading.Event()

        def paced() -> None:
            """How many of the run's workers may work now, of the computer's (its part, and what the other runs aren't
            using of theirs), worked out again every PACE seconds while it runs: said to its workers (``shared``) when
            it changes, the other runs told how many of its own are at work."""
            while among is not None and not over.wait(PACE):
                with lock:
                    busy = max(0, len(procs) - len(idle))
                    wanted = busy + len(parked)
                among.tell(busy, wanted)
                now = among.allowed()
                with lock:
                    if now != has[0]:
                        has[0] = now
                        shared(queued, now)
                    working()
        if queued:
            threading.Thread(target=paced, name="paced", daemon=True).start()
            files.callback(over.set)
        read_all = threading.Event()

        def lingering() -> None:
            """A worker that said its result and hasn't ended LINGER seconds on, stopped: its Python's shutdown is held
            up (a thread or a lock a test left), and the run would wait on its output for ever."""
            while not read_all.wait(min(1.0, LINGER)):
                with lock:
                    late = [k for k, (_, at) in said_over.items() if k not in stopped and time.time() - at >= LINGER]
                for k in late:
                    if procs[k][0].poll() is None:
                        with lock:
                            stopped[k] = said_over[k][0]
                        procs[k][0].kill()
        threading.Thread(target=lingering, name="lingering", daemon=True).start()
        files.callback(read_all.set)
        readers = [threading.Thread(target=read, args=(fd, k), daemon=True) for k, (_, fd, _) in enumerate(procs)]
        for r in readers:
            r.start()
        for r in readers:
            r.join()
        read_all.set()
        if queued and t.progress is not None:   # (the Python workers are done: what runs next on this bar — another language's tests — isn't theirs to count)
            with lock:
                over.set()
                t.progress.working(None, None)
        rcs, output = _workers_ended(t, procs, stopped, held if seen["started"] else {}, running)
    if cover:   # (every worker's part, merged: what the whole suite reached)
        _merge_coverage(parts, len(procs), rcs)
    shutil.rmtree(apart, ignore_errors=True)
    runner_name = str(seen["runner"])
    t.ran += [on or f"Python {platform.python_version()}", *([runner_name] if runner_name.startswith("pytest") else [])]
    bad = [rc for rc in rcs if rc not in (0, 1)]
    if procs and (not seen["started"] or (bad and t.failed == failed_before)):
        # (the runner stopped before or between its tests: not installed, a test file that won't import, nothing found)
        _said_broken(t, output, exe, bad or rcs)


def _start_worker(t: Tally, cmd: list[str], env: dict[str, str], queued: str, k: int, out: IO[str]) -> tuple[subprocess.Popen, int] | None:
    """Worker ``k`` started (``cmd``, its output to ``out``), its events to come on a pipe of its own: the process and
    the pipe's end to read them from; None where it couldn't start (said as the run's breakage). ``queued``: the
    queue of the suite's classes it takes its share from, where the run has several workers."""
    read_fd, write_fd = os.pipe()
    e = dict(env, CALLBOARD_TESTS_FD=str(write_fd), CALLBOARD_TESTS_PYC=os.path.join(home.cache(ROOT, own=False), "pyc"), **({"CALLBOARD_TESTS_QUEUE": queued, "CALLBOARD_TESTS_WORKER": str(k),
                                                         "CALLBOARD_TESTS_TOOK": times_path(), "CALLBOARD_TESTS_FAILED": failed_path()} if queued else {}))
    try:
        proc = subprocess.Popen(cmd, cwd=ROOT, env=e, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, pass_fds=(write_fd,))
    except OSError as err:
        os.close(read_fd)
        os.close(write_fd)
        t.broken.append(f"the Python tests couldn't start: {err}")
        return None
    os.close(write_fd)
    return proc, read_fd


def _workers_ended(t: Tally, procs: list[tuple[subprocess.Popen, int, IO[str]]], stopped: dict[int, int], held: dict[int, str],
                   running: dict[int, tuple[str, float]]) -> tuple[list[int], str]:
    """Each worker waited for: its exit code (``stopped``: those stopped for never ending once their tests were done,
    and the result each said), and the output of those that ended badly. A worker that ended part way through a group
    it ``held`` (a test that crashed its Python, or ended it: the others took the rest of the queue) has that group said
    as what it left unfinished."""
    rcs, output = [], ""
    for k, (proc, _, out) in enumerate(procs):
        ended = proc.wait()
        if k in stopped:   # (stopped once its tests were done: its result as it said it, and the run warned of it)
            ended = stopped[k]
            t.warn(1, f"A test worker's Python didn't end within {LINGER:g} seconds of its last test (a thread or a lock a test left holds it up): "
                      "stopped, its tests' results as it said them")
        rcs.append(ended)
        if ended not in (0, 1) and k in held:
            t.end(held[k], True, False, f"ERROR: {held[k]}\nThe worker running it ended (exit code {ended}) before its tests were done: "
                  f"{running[k][0] if k in running else 'between two of them'} was the one under way.", counted=False)
        out.seek(0)
        said_ = out.read()
        if ended not in (0, 1):
            output += said_
    return rcs, output


def _test_ended(t: Tally, ev: dict, python: str) -> None:
    """A test's end as a worker said it (``done``, or ``failed_after``: one that failed once it had passed), told to
    the tally: its result, and its fix where it failed (that test alone, run again as this run ran it — not for
    another Python's, which this command doesn't run)."""
    name = str(ev.get("id") or ev.get("done") or ev.get("failed_after"))
    text = str(ev.get("text") or "")
    again = again_for(str(ev["id"])) if ev.get("id") and not python else ""
    if ev.get("id") and not python:
        t.ids_run.add(str(ev["id"]))
        if "failed_after" in ev or ev.get("failed"):
            t.ids_failed.add(str(ev["id"]))
    if "failed_after" in ev:
        t.end(name, True, False, text, counted=False, fix=again)
    else:
        t.end(str(ev["done"]) if not (ev.get("failed") and text) else name, bool(ev.get("failed")), bool(ev.get("skipped")), text,
              missing=str(ev.get("missing") or ""), why=str(ev.get("why") or ""), fix=again if ev.get("failed") else "", part=bool(ev.get("part")))


def _merge_coverage(parts: str, workers: int, rcs: list[int]) -> None:
    """Every worker's part of the coverage (in ``parts``), merged and saved: what the whole suite reached — where each
    of the ``workers`` said its part."""
    from callboard import coverage
    got = []
    for name in sorted(os.listdir(parts)):
        try:
            with open(os.path.join(parts, name), encoding="utf-8") as fh:
                got.append(json.load(fh))
        except (OSError, ValueError):
            continue
    if len(got) == workers and workers:
        coverage.save(coverage.merge(got), "passed" if all(rc == 0 for rc in rcs) else "failed")
    shutil.rmtree(parts, ignore_errors=True)


def _said_broken(t: Tally, output: str, exe: str, rcs: list[int]) -> None:
    """The runner stopped before or between its tests (not installed, a test file that won't import, nothing found):
    its output shown, and why said as the run's breakage (``rcs``: the exit codes, the first one said where nothing else says why)."""
    lines = [x for x in output.strip().splitlines() if x.strip()]
    why = "pytest isn't installed in " + exe if "No module named 'pytest'" in output else (settingcheck.told(output) or (lines[-1] if lines else f"exit {rcs[0]}"))
    print(output.rstrip())
    t.broken.append(f"the Python tests didn't run: {why}")


def keep_missing(missing: dict[str, list[str]]) -> None:
    """What a whole run's tests were missing, kept in the project's own file in its cache (callboard/needs.py's
    saved_path): each need's what and kind, and the tests that needed it. Nothing missing: an empty list, so what was
    missing before is gone."""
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


def run_go(t: Tally, n: int = 1, laid: tuple[str, ...] = (), cover: bool = False) -> None:
    """go test -json ./...: each test one more of the bar as it starts, counted as it ends; a package that won't build
    one failed test (its output the failure). ``cover``: every test binary's coverage of the whole module
    (-coverprofile, -coverpkg=./...) saved for the Coverage block, as the Python tests' is."""
    import shutil
    if not shutil.which("go"):
        t.broken.append("the Go tests didn't run: go isn't installed")
        return
    t.ran.append(subprocess.run(["go", "env", "GOVERSION"], cwd=ROOT, capture_output=True, text=True, timeout=60).stdout.strip() or "Go")
    out: dict[str, list[str]] = {}
    tested: set[str] = set()
    profile = os.path.join(tempfile.mkdtemp(prefix="callboard-gocover-"), "cover.out") if cover else ""
    measure = ["-coverprofile=" + profile, "-coverpkg=./..."] if profile else []
    with subprocess.Popen(["go", "test", "-json", *(["-p", str(n)] if n > 1 else []), *measure, *laid, "./..."], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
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
                why = go_skip_why(out.get(key, [])) if action == "skip" else ""
                t.end(key, action == "fail", action == "skip", "".join(out.get(key, [])).rstrip() if action == "fail" else "",
                      missing=go_missing(why), why=why,   # (run again alone: its package, its name anchored, a subtest's each part)
                      fix="go test " + shlex.quote(pkg) + " -run " + shlex.quote("/".join(f"^{p}$" for p in test.split("/"))) if action == "fail" else "")
            elif not test and action == "fail" and pkg not in tested:
                t.grow(1)
                t.end(pkg, True, False, "".join(out.get(pkg, []) or out.get("", [])).rstrip() or "the package didn't build")
    if profile:   # (what the Go tests reached, saved for callboard/coverage.py; the profile itself gone after)
        from callboard import coverage
        try:
            if os.path.isfile(profile):
                coverage.save_go(coverage.go_profile(profile, ROOT), "passed" if proc.returncode == 0 else "failed", ROOT)
        finally:
            import shutil
            shutil.rmtree(os.path.dirname(profile), ignore_errors=True)
    if proc.returncode not in (0, 1) and not t.progress:
        said_ = "".join(out.get("", [])).strip()
        t.broken.append(f"the Go tests didn't run: {settingcheck.told(said_) or (said_.splitlines() or ['exit ' + str(proc.returncode)])[-1]}")


def go_skip_why(said: list[str]) -> str:
    """A Go test's skip, why: what it logged (t.Skip's message, "deploy_test.go:86: set …"), go test's own lines left out."""
    lines = [s.strip() for s in "".join(said).splitlines()]
    return " ".join(s for s in lines if s and not s.startswith(("=== ", "--- "))).strip()


def go_missing(why: str) -> str:
    """A Go test's skip, where it's a need that wasn't met, said as callboard/needs.py says one (t.Skip("needs docker
    (command), which isn't installed here: …")): what and its kind, "docker (command)", as the Python tests' are; else ""."""
    from callboard.needs import missing
    got = missing(re.sub(r"^\S+\.go:\d+: ", "", why))
    return f"{got[0]} ({got[1]})" if got else ""


def run_node(t: Tally) -> None:
    """npm test: the project's own test script, which says nothing callboard can count — one test, passed or failed. It
    runs on the Node the project asks for (callboard/nodever.py: its .nvmrc, .node-version, engines…), that Node's folder
    first on its PATH where the PATH's own isn't one; where none here is, it doesn't run, and says what to install."""
    import shutil

    from callboard import nodever  # (the Node the project asks for: .nvmrc, .node-version, engines…, found where it's installed)
    node = nodever.pick(ROOT)
    if node and not node.ok:
        t.broken.append(f"the Node tests didn't run: {node.why}")
        return
    env = nodever.env(_env(), node)
    if not shutil.which("npm", path=env.get("PATH")):
        t.broken.append("the Node tests didn't run: npm isn't installed")
        return
    t.ran += [*([node.said] if node else []), "npm test"]
    t.grow(1)
    folder, c8 = "", []
    if COVERING:   # (c8, at its pin: V8's own coverage of every Node process the tests start, written as LCOV)
        from callboard import checks
        c8, why = checks.command("c8")
        if c8 is None:
            not_covered("node", why)
            c8 = []
        else:
            folder = tempfile.mkdtemp(prefix="callboard-c8-")
            c8 = [*nodever.on(c8, node), "--reporter=lcovonly", "--report-dir", folder, "--temp-directory", os.path.join(folder, "tmp")]
    try:
        got = subprocess.run([*c8, "npm", "test", "--silent"], cwd=ROOT, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
        said = (got.stdout + got.stderr).strip()[-4000:] or f"exit {got.returncode}"
        t.end("npm test", got.returncode != 0, False, said + (node_broken_note() if got.returncode else ""))
        if folder:
            covered("node", "lcov", [os.path.join(folder, "lcov.info")], got.returncode)
    finally:
        if folder:
            import shutil
            shutil.rmtree(folder, ignore_errors=True)


def node_broken_note() -> str:
    """Where the PATH's Node can't run (a Homebrew Node whose libraries were taken from under it), the line that says
    so after a Node run that failed, with what mends it: what started that Node was the PATH's, not the project's."""
    from callboard import nodever
    node, why = nodever.path_broken()
    return f"\n\ncallboard: this computer's Node ({node}) can't run ({why}): {nodever.repair(node)}" if node else ""


# ---------------------------------------------------------------- the other languages' runners
# Each one the project's own toolchain, run in the project as it would be by hand, its results read the way it gives
# them: streamed where it says each test as it ends (TAP: prove, busted, Bats; cargo test's lines), else from the report
# it writes (JUnit XML: Maven, Gradle, PHPUnit, swift test, CTest; dotnet test's TRX; RSpec's JSON). What a runner
# can't count (rake test, make test) is one result, as npm test is; a runner that stops before or outside its tests
# (a build that fails) is one failed test, its output the failure.

def _env() -> dict[str, str]:
    """What a runner of the project's runs in: callboard's own settings taken out, as the Python tests have it."""
    return {k: v for k, v in os.environ.items() if not (k.startswith("CALLBOARD_") and k != "CALLBOARD_HOME")}


def _has(rel: str) -> bool:
    return os.path.isfile(os.path.join(ROOT, rel))


def _version(cmd: list[str], fallback: str) -> str:
    """The first line a tool says of its version (``cmd``: its --version), else ``fallback``."""
    try:
        got = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, errors="replace", timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return fallback
    line = next((x.strip() for x in (got.stdout or got.stderr).splitlines() if x.strip()), "")
    return line[:80] if got.returncode == 0 and line else fallback


class Counted:
    """What one runner has put on the bar: how many of its tests ended, and how many failed — so a runner that ends
    badly with nothing of its own counted is told as one failed test, not lost."""

    def __init__(self, t: Tally):
        """Counting into ``t``, the run's bar: nothing ended yet, nothing failed."""
        self.t, self.ended, self.failed = t, 0, 0

    def grow(self, n: int) -> None:
        """``n`` more tests to come, said by the runner (none, or fewer, changes nothing)."""
        if n > 0:
            self.t.grow(n)

    def end(self, name: str, failed: bool = False, skipped: bool = False, text: str = "", grow: bool = False) -> None:
        """A test of this runner's ended (``grow``: one its plan didn't say, counted on as it ends)."""
        if grow or self.t.progress is None:
            self.t.grow(1)
        self.ended += 1
        self.failed += 1 if failed else 0
        self.t.end(name, failed, skipped, text)

    def settle(self, what: str, rc: int, output: str) -> None:
        """The runner has stopped: where it failed with no failed test of its own to say why (a build that broke, a
        runner that counts nothing), the command one failed test, its output the failure; where it counted nothing and
        passed, one passed test."""
        if rc != 0 and self.failed == 0:
            self.end(what, True, False, output.strip()[-4000:] or f"exit {rc}", grow=True)
        elif self.ended == 0:
            self.end(what, False, False, "", grow=True)


def stream(t: Tally, label: str, cmd: list[str], on_line=None, cwd: str = "", env: dict[str, str] | None = None) -> tuple[int, str] | None:
    """``cmd`` run in the project, each line of what it says given to ``on_line`` as it comes; its exit code and its
    output (the last of it). None, said on the run, when the command isn't on this computer. ``env``: more of its
    environment (a coverage tool's, callboard/unittests.py's ``covering``)."""
    import shutil
    exe = cmd[0]
    if not (shutil.which(exe) or os.path.isfile(os.path.join(cwd or ROOT, exe))):
        t.broken.append(f"the {label} tests didn't run: {os.path.basename(exe)} isn't installed")
        return None
    tail: list[str] = []
    try:
        with subprocess.Popen(cmd, cwd=cwd or ROOT, env={**_env(), **(env or {})}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, errors="replace") as proc:
            for line in proc.stdout or []:
                tail.append(line)
                del tail[:-400]   # (only the last of it kept: what a failure that counted nothing is told with)
                if on_line:
                    on_line(line.rstrip("\n"))
    except OSError as err:
        t.broken.append(f"the {label} tests didn't run: {err}")
        return None
    return proc.returncode, "".join(tail)


def junit(path: str) -> list[tuple[str, str, str]]:
    """The tests a JUnit XML report says (Maven's, Gradle's, PHPUnit's, swift test's, CTest's): each (name, outcome —
    passed, failed or skipped —, the failure's text)."""
    import xml.etree.ElementTree as ET
    try:
        tree = ET.parse(path)  # noqa: S314 — the project's own test run wrote this report here; 3.15's expat fetches no external entity and caps entity expansion
    except (OSError, ET.ParseError):
        return []
    out = []
    for case in tree.iter("testcase"):
        cls, name = case.get("classname") or "", case.get("name") or "?"
        full = f"{cls}.{name}" if cls and not name.startswith(cls) else name
        bad = case.find("failure")
        if bad is None:
            bad = case.find("error")
        if bad is not None:
            text = "\n".join(x for x in (bad.get("message") or "", (bad.text or "").strip()) if x)
            out.append((full, "failed", text or "failed"))
        elif case.find("skipped") is not None:
            out.append((full, "skipped", ""))
        else:
            out.append((full, "passed", ""))
    return out


def trx(path: str) -> list[tuple[str, str, str]]:
    """The tests dotnet test's TRX report says, as junit() gives them."""
    import xml.etree.ElementTree as ET
    try:
        tree = ET.parse(path)  # noqa: S314 — the project's own test run wrote this report here; 3.15's expat fetches no external entity and caps entity expansion
    except (OSError, ET.ParseError):
        return []
    out = []
    for r in tree.iter():
        if not r.tag.endswith("UnitTestResult"):
            continue
        outcome = (r.get("outcome") or "").lower()
        text = "\n".join((x.text or "").strip() for x in r.iter() if x.tag.endswith(("}Message", "}StackTrace")) and (x.text or "").strip())
        state = "failed" if outcome in ("failed", "error", "timeout", "aborted") else "skipped" if outcome in ("notexecuted", "inconclusive", "pending") else "passed"
        out.append((r.get("testName") or "?", state, (text or "failed") if state == "failed" else ""))
    return out


def rspec(path: str) -> list[tuple[str, str, str]]:
    """The examples RSpec's JSON formatter says, as junit() gives them."""
    try:
        with open(path, encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return []
    out = []
    for ex in got.get("examples") or []:
        status = str(ex.get("status") or "")
        exc = ex.get("exception") or {}
        text = "\n".join(x for x in (f"{exc.get('class', '')}: {exc.get('message', '')}".strip(": "), "\n".join((exc.get("backtrace") or [])[:10])) if x)
        out.append((str(ex.get("full_description") or ex.get("id") or "?"), "failed" if status == "failed" else "skipped" if status == "pending" else "passed",
                    text if status == "failed" else ""))
    return out


def counted_from(c: Counted, cases: list[tuple[str, str, str]]) -> None:
    """A report's tests, onto the bar at once."""
    c.grow(len(cases))
    for name, outcome, text in cases:
        c.end(name, outcome == "failed", outcome == "skipped", text)


def reports(start: float, *names: str) -> list[str]:
    """The JUnit reports a build tool wrote in the project since ``start``: in the folders of those names, anywhere
    (each module's own target/surefire-reports, build/test-results)."""
    out = []
    for dirpath, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules", ".venv", "venv", ".gradle")]
        if os.path.basename(dirpath) in names or any(f"{os.sep}{n}{os.sep}" in dirpath + os.sep for n in names):
            for f in files:
                p = os.path.join(dirpath, f)
                if f.endswith(".xml") and os.path.getmtime(p) >= start - 1:
                    out.append(p)
    return sorted(out)


class Tap:
    """TAP as it comes (prove -v, busted -o TAP, bats --tap): each plan grows the bar, each ok / not ok ends a test;
    a failure's text is the diagnostics after it, so it's said once they've come. ``file``: prove's line that starts
    each test file ("t/basic.t .."), the file's name put before its tests'."""

    PLAN = re.compile(r"^1\.\.(\d+)")
    TEST = re.compile(r"^(not )?ok\s+(\d+)\s*(?:-\s*)?(.*)$")
    FILE = re.compile(r"^(\S+\.t) \.\.")
    DIRECTIVE = re.compile(r"^(.*?)\s*(?<!\\)#\s*(SKIP|TODO)\b.*$", re.IGNORECASE)

    def __init__(self, c: Counted, files: bool = False):
        """Reading into ``c``, the runner's count; ``files``: prove's lines name each test file."""
        self.c, self.files, self.prefix = c, files, ""
        self.planned = self.unplanned = 0   # (unplanned: tests counted on their own, ahead of a plan at the end)
        self.pending: tuple[str, list[str]] | None = None

    def flush(self) -> None:
        """The failed test waiting on its diagnostics, ended with what came of them."""
        if self.pending:
            name, text = self.pending
            self.pending = None
            self.end(name, True, False, "\n".join(text).strip() or "not ok")

    def end(self, name: str, failed: bool, skipped: bool, text: str = "") -> None:
        """A test ended: one of the plan's, else one counted on its own, ahead of a plan at the end."""
        over = self.planned <= 0
        self.planned -= 0 if over else 1
        self.unplanned += 1 if over else 0
        self.c.end(name, failed, skipped, text, grow=over)

    def line(self, line: str) -> None:
        """One line of the TAP stream, as it comes."""
        if self.files and (m := self.FILE.match(line)):
            self.flush()
            self.prefix = m.group(1) + " "
            self.planned = self.unplanned = 0
            line = line[m.end():].strip()
            if not line:
                return
        if (m := self.PLAN.match(line)):
            self.flush()
            n = max(0, int(m.group(1)) - self.unplanned)   # (a plan at the end: only what wasn't counted yet)
            self.unplanned = 0
            self.planned += n
            self.c.grow(n)
            return
        if (m := self.TEST.match(line)):
            self.flush()
            d = self.DIRECTIVE.match(m.group(3))
            desc, directive = (d.group(1), d.group(2).lower()) if d else (m.group(3), "")
            name = self.prefix + (desc.strip() or f"test {m.group(2)}")
            if directive == "skip":
                self.end(name, False, True)
            elif m.group(1) and directive != "todo":
                self.pending = (name, [])
            else:
                self.end(name, False, False)
            return
        if self.pending and (line.startswith(("#", "  "))):
            self.pending[1].append(line.lstrip("# ").rstrip())

    def close(self) -> None:
        """The stream's done: a failure still waiting on its diagnostics is said."""
        self.flush()


def libtest(c: Counted):
    """cargo test's lines as they come (the Rust test harness's): "running N tests" grows the bar, "test x ... ok"
    ends one; a failure's text is its "---- x stdout ----" section, said when the run's done (close())."""
    running, test = re.compile(r"^running (\d+) tests?$"), re.compile(r"^test (.+?) \.\.\. (ok|FAILED|ignored)")
    section = re.compile(r"^---- (.+?) stdout ----$")
    failed: list[str] = []
    texts: dict[str, list[str]] = {}
    state = {"in": ""}

    def line(s: str) -> None:
        if (m := running.match(s)):
            c.grow(int(m.group(1)))
        elif (m := test.match(s)):
            if m.group(2) == "FAILED":
                failed.append(m.group(1))
            else:
                c.end(m.group(1), False, m.group(2) == "ignored")
        elif (m := section.match(s)):
            state["in"] = m.group(1)
        elif state["in"] and (s.startswith(("failures:", "---- "))):
            state["in"] = ""
        elif state["in"]:
            texts.setdefault(state["in"], []).append(s)

    def close() -> None:
        for name in failed:
            c.end(name, True, False, "\n".join(texts.get(name, [])).strip() or "failed")
    return line, close


# ---------------------------------------------------------------- each language's coverage, as its tests run
# Where the whole suite runs for the Coverage block (``measuring``), each language's runner runs its tests with its own
# coverage tool on, and saves what they reached (callboard/coverage.py's save_lang, the report read by
# callboard/covreport.py) or, where it can't (its tool isn't here), why: the Coverage block says that language not
# measured, the rest held to its rules. The tests run and are counted the same either way.
COVERING = False   # (set by main: whether this run saves the coverage)


def covered(lang: str, kind: str, paths: list[str], rc: int, why: str = "") -> None:
    """A language's coverage report (``kind``: one of callboard/covreport.py's readers; ``paths``: what its run wrote)
    saved for the Coverage block; none written, ``why`` saved in its place."""
    import xml.etree.ElementTree as ET

    from callboard import coverage, covreport
    tests = "passed" if rc == 0 else "failed"
    there = [p for p in paths if os.path.isfile(p)]
    files = None
    if there:
        try:
            files = covreport.read(kind, there, ROOT)
        except (OSError, ValueError, ET.ParseError) as e:
            why = f"its coverage report couldn't be read ({e})"
    coverage.save_lang(lang, files, tests, ROOT, why or "its tests wrote no coverage report")


def not_covered(lang: str, why: str) -> None:
    """A language whose tests run without coverage here (its tool isn't on this computer): why, saved for the block."""
    from callboard import coverage
    coverage.save_lang(lang, None, "", ROOT, why)


def found_since(start: float, *names: str) -> list[str]:
    """The files of those names written in the project since ``start``, anywhere in it (each module's own)."""
    out = []
    for dirpath, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules", ".venv", "venv", ".gradle")]
        out += [os.path.join(dirpath, f) for f in files if f in names and os.path.getmtime(os.path.join(dirpath, f)) >= start - 1]
    return sorted(out)


def _wrapper(name: str) -> list[str]:
    """The project's own build wrapper (mvnw, gradlew), run with sh so it needn't be executable."""
    return ["sh", name]


def run_jvm(t: Tally) -> None:
    """Maven's test (failures counted from its reports, the build going on past them) or Gradle's (--continue): the
    project's wrapper where it has one, else the one installed; each test from the JUnit reports they write."""
    maven = _has("pom.xml")
    tool = "Maven" if maven else "Gradle"
    wrapper = "mvnw" if maven else "gradlew"
    base = _wrapper(wrapper) if _has(wrapper) else ["mvn" if maven else "gradle"]
    cmd = [*base, "-B", "-Dmaven.test.failure.ignore=true", "test"] if maven else [*base, "test", "--continue"]
    shown = " ".join(cmd[1:] if base[0] == "sh" else cmd)
    init = ""
    if COVERING:   # (JaCoCo at its pin, put on by the build tool for this run alone: the project's build files untouched)
        from callboard import checks
        jacoco = checks.version("jacoco")
        if maven:
            cmd = [*base, "-B", "-Dmaven.test.failure.ignore=true", f"org.jacoco:jacoco-maven-plugin:{jacoco}:prepare-agent", "test",
                   f"org.jacoco:jacoco-maven-plugin:{jacoco}:report"]
        else:
            fd, init = tempfile.mkstemp(prefix="callboard-jacoco-", suffix=".gradle")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(GRADLE_JACOCO.replace("{version}", jacoco))
            cmd = [*base, "--init-script", init, "test", "--continue"]
    t.ran.append(tool + (" (wrapper)" if _has(wrapper) else ""))
    c = Counted(t)
    start = time.time()
    try:
        got = stream(t, "Java & Kotlin", cmd)
    finally:
        if init:
            os.unlink(init)
    if got is None:
        return
    counted_from(c, [x for p in reports(start, "surefire-reports", "test-results") for x in junit(p)])
    c.settle(shown, *got)
    if COVERING:
        covered("jvm", "jacoco", found_since(start, "jacoco.xml", "jacocoTestReport.xml"), got[0],
                f"{tool} wrote no JaCoCo report (its tests' plugin, or a build that stopped before them)")


# JaCoCo on every project of a Gradle build that has Java's plugin (Kotlin's JVM plugin applies it too), its XML report
# made after the tests, whether they pass or not: an init script, the project's own build files untouched.
GRADLE_JACOCO = """allprojects {
    afterEvaluate { p ->
        if (p.plugins.hasPlugin('java')) {
            p.apply plugin: 'jacoco'
            p.jacoco { toolVersion = '{version}' }
            p.tasks.withType(Test).configureEach { finalizedBy p.tasks.named('jacocoTestReport') }
            p.tasks.named('jacocoTestReport').configure { reports { xml.required = true } }
        }
    }
}
"""


def run_dotnet(t: Tally) -> None:
    """dotnet test, its results written as TRX to a folder of the run's own, each test counted from it."""
    import shutil
    folder = tempfile.mkdtemp(prefix="callboard-dotnet-")
    try:
        got = stream(t, "C#", ["dotnet", "test", "--logger", "trx", "--results-directory", folder,
                               *(["--collect:XPlat Code Coverage"] if COVERING else [])])
        if got is None:
            return
        if COVERING:   # (coverlet's collector, the one the test projects reference: Cobertura's XML, a folder of each run's)
            covered("dotnet", "cobertura", [os.path.join(d, f) for d, _, fs in os.walk(folder) for f in fs if f == "coverage.cobertura.xml"], got[0],
                    "the test projects don't reference coverlet's collector (dotnet add package coverlet.collector)")
        t.ran.append(("dotnet " + _version(["dotnet", "--version"], "")).strip())
        c = Counted(t)
        counted_from(c, [x for f in sorted(os.listdir(folder)) if f.endswith(".trx") for x in trx(os.path.join(folder, f))])
        c.settle("dotnet test", *got)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def run_ruby(t: Tally) -> None:
    """RSpec (each example, from its JSON beside its own progress) where the project uses it, else rake test (one result)."""
    bundle = ["bundle", "exec"] if _has("Gemfile") else []
    c = Counted(t)
    env: dict[str, str] = {}
    folder = ""
    if COVERING:   # (Ruby's own Coverage module, started before the tests load anything: callboard/hooks/coverage.rb)
        folder = tempfile.mkdtemp(prefix="callboard-rubycov-")
        hook = os.path.join(home.LIB, "hooks", "coverage.rb")
        env = {"RUBYOPT": f"{os.environ.get('RUBYOPT', '')} -r{hook}".strip(), "CALLBOARD_RUBY_COVERAGE": folder}
    try:
        got = _run_ruby(t, c, bundle, env)
        if folder and got is not None:
            covered("ruby", "lines_json", [os.path.join(folder, f) for f in sorted(os.listdir(folder))], got[0],
                    "Ruby's Coverage module wrote nothing (a Ruby older than 2.6?)")
    finally:
        if folder:
            import shutil
            shutil.rmtree(folder, ignore_errors=True)


def _run_ruby(t: Tally, c: Counted, bundle: list[str], env: dict[str, str]) -> tuple[int, str] | None:
    """RSpec, else rake test (run_ruby's): their exit code and output, None where they didn't run."""
    if _has(".rspec") or (bundle and "rspec" in install._text(ROOT, "Gemfile")):
        fd, path = tempfile.mkstemp(prefix="callboard-rspec-", suffix=".json")
        os.close(fd)
        try:
            got = stream(t, "Ruby", [*bundle, "rspec", "--format", "progress", "--format", "json", "--out", path], env=env)
            if got is None:
                return None
            t.ran.append("RSpec")
            counted_from(c, rspec(path))
            c.settle("rspec", *got)
        finally:
            os.unlink(path)
        return got
    got = stream(t, "Ruby", [*bundle, "rake", "test"], env=env)
    if got is not None:
        t.ran.append("rake test")
        c.settle("rake test", *got)
    return got


def run_php(t: Tally) -> None:
    """PHPUnit (the project's vendor/bin/phpunit where composer put it), each test from its JUnit log."""
    own = os.path.join("vendor", "bin", "phpunit")
    cmd = ["php", own] if _has(own) else ["phpunit"]
    fd, path = tempfile.mkstemp(prefix="callboard-phpunit-", suffix=".xml")
    os.close(fd)
    try:
        clover = path[:-4] + "-clover.xml"
        # (its coverage, where PCOV or Xdebug is here to measure it: the project's src/, lib/ or app/, else all of it)
        filters = [x for d in ("src", "lib", "app") if os.path.isdir(os.path.join(ROOT, d)) for x in ("--coverage-filter", d)] or ["--coverage-filter", "."]
        got = stream(t, "PHP", [*cmd, "--log-junit", path, *(["--coverage-clover", clover, *filters] if COVERING else [])])
        if got is None:
            return
        t.ran.append("PHPUnit")
        c = Counted(t)
        counted_from(c, junit(path))
        c.settle("phpunit", *got)
        if COVERING:
            covered("php", "clover", [clover], got[0], "PHPUnit found no coverage driver here: install PCOV (pecl install pcov) or Xdebug")
    finally:
        for p in (path, path[:-4] + "-clover.xml"):
            if os.path.exists(p):
                os.unlink(p)


def run_rust(t: Tally) -> None:
    """cargo test, every test target run past a failing one (--no-fail-fast), each test counted as it ends."""
    import shutil
    c = Counted(t)
    line, close = libtest(c)
    cmd, lcov = ["cargo", "test", "--no-fail-fast"], ""
    if COVERING and shutil.which("cargo-llvm-cov"):   # (cargo llvm-cov runs the same tests, measured: LCOV)
        fd, lcov = tempfile.mkstemp(prefix="callboard-llvm-cov-", suffix=".info")
        os.close(fd)
        cmd = ["cargo", "llvm-cov", "--no-fail-fast", "--lcov", "--output-path", lcov]
    elif COVERING:
        not_covered("rust", "cargo llvm-cov isn't installed (cargo install cargo-llvm-cov; rustup component add llvm-tools)")
    try:
        got = stream(t, "Rust", cmd, line)
        if got is None:
            return
        t.ran.append(_version(["cargo", "--version"], "cargo").split(" (")[0])
        close()
        c.settle("cargo test", *got)
        if lcov:
            covered("rust", "lcov", [lcov] if os.path.getsize(lcov) else [], got[0], "cargo llvm-cov wrote no report (a build that stopped before the tests?)")
    finally:
        if lcov and os.path.exists(lcov):
            os.unlink(lcov)


CLT = "/Library/Developer/CommandLineTools"


def swift_without_xcode(developer: str | None = None, package: str | None = None) -> list[str]:
    """What swift test needs on a Mac with only the Command Line Tools (no Xcode): Swift Testing's framework is there,
    but SwiftPM neither finds it (-F) nor links its runner to it (rpath), and a package that names no macOS of its own
    builds for one older than its macros need (10.13: they need 10.15), so it's built for macOS 14. Nothing elsewhere."""
    if sys.platform != "darwin":
        return []
    if developer is None:
        try:
            developer = subprocess.run(["xcode-select", "-p"], capture_output=True, text=True, timeout=30).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            developer = ""
    if developer != CLT:
        return []
    frameworks = f"{CLT}/Library/Developer/Frameworks"
    flags = ["-Xswiftc", "-F", "-Xswiftc", frameworks, "-Xlinker", "-rpath", "-Xlinker", frameworks,
             "-Xlinker", "-rpath", "-Xlinker", f"{CLT}/Library/Developer/usr/lib"]
    if package is None:
        package = install._text(ROOT, "Package.swift")
    if ".macOS(" not in package:
        flags += ["-Xswiftc", "-target", "-Xswiftc", f"{'arm64' if platform.machine() == 'arm64' else 'x86_64'}-apple-macosx14.0"]
    return flags


def run_swift(t: Tally) -> None:
    """swift test, where the project has a Package.swift: each test from the xUnit report it writes (XCTest's, and Swift
    Testing's beside it), its coverage llvm-cov's export. Else an Xcode project's tests (run_xcode): xcodebuild test."""
    import shutil
    if not _has("Package.swift"):
        run_xcode(t)
        return
    folder = tempfile.mkdtemp(prefix="callboard-swift-")
    try:
        got = stream(t, "Swift", ["swift", "test", "--parallel", "--xunit-output", os.path.join(folder, "xunit.xml"),
                                  *(["--enable-code-coverage"] if COVERING else []), *swift_without_xcode()])
        if got is None:
            return
        t.ran.append("swift test")
        c = Counted(t)
        counted_from(c, [x for f in sorted(os.listdir(folder)) if f.endswith(".xml") for x in junit(os.path.join(folder, f))])
        c.settle("swift test", *got)
        if COVERING:   # (where SwiftPM put llvm-cov's export of it: swift test says)
            where = subprocess.run(["swift", "test", "--show-codecov-path"], cwd=ROOT, env=_env(), capture_output=True, text=True, timeout=600)
            covered("swift", "llvm_json", [where.stdout.strip()] if where.returncode == 0 else [], got[0], "swift test wrote no coverage")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


XCODE = "/Applications/Xcode.app"


def xcode_env(developer: str | None = None) -> dict[str, str]:
    """What xcodebuild needs on a Mac whose selected developer folder is the Command Line Tools (they have no xcodebuild
    of their own) but that has Xcode: Xcode's, as DEVELOPER_DIR — xcode-select left as it is. Nothing elsewhere."""
    if sys.platform != "darwin":
        return {}
    if developer is None:
        try:
            developer = subprocess.run(["xcode-select", "-p"], capture_output=True, text=True, timeout=30).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            developer = ""
    if developer != CLT or not os.path.isdir(XCODE):
        return {}
    return {"DEVELOPER_DIR": f"{XCODE}/Contents/Developer"}


def xcode_container(files: list[str] | None = None) -> tuple[str, str]:
    """The Xcode project xcodebuild tests (``files``: the project's, tracked): ("-workspace", its first .xcworkspace not
    inside an .xcodeproj), else ("-project", its .xcodeproj — one with a unit-test target first); ("", "") where it has
    neither."""
    files = install.tracked(ROOT) if files is None else files
    for f in files:
        if ".xcworkspace/" in f:
            ws = f[:f.index(".xcworkspace/") + len(".xcworkspace")]
            if ".xcodeproj/" not in ws + "/":
                return "-workspace", ws
    projs = [f[:-len("/project.pbxproj")] for f in files if f.endswith(".xcodeproj/project.pbxproj")]
    tested = [p for p in projs if "com.apple.product-type.bundle.unit-test" in install._text(ROOT, p + "/project.pbxproj")]
    return ("-project", (tested or projs)[0]) if projs else ("", "")


def xcode_scheme(listed: str, name: str) -> str:
    """The scheme to test, from what xcodebuild -list -json said (``listed``; anything said before its JSON passed
    over): the one named as the project is (``name``), else its first; "" where it says none."""
    at = listed.find("{")
    try:
        got = json.loads(listed[at:]) if at >= 0 else {}
    except ValueError:
        return ""
    schemes = [str(x) for x in ((got.get("project") or got.get("workspace") or {}).get("schemes") or [])]
    return name if name in schemes else schemes[0] if schemes else ""


def xcresult(tree: dict) -> list[tuple[str, str, str]]:
    """The tests xcresulttool's ``get test-results tests`` JSON says, as junit() gives them: each "Test Case" node, named
    by its bundle and suite, passed (or an expected failure), failed (its first failure message, where it was) or skipped."""
    out: list[tuple[str, str, str]] = []

    def walk(node: dict, where: list[str]) -> None:
        kind = node.get("nodeType") or ""
        if kind == "Test Case":
            name = ".".join([*where, str(node.get("name") or "?")])
            result = node.get("result") or ""
            if result == "Failed":
                bad = next((x for x in node.get("children") or [] if x.get("nodeType") == "Failure Message"), {})
                loc = bad.get("sourceLocation") or {}
                at = f"{os.path.relpath(loc['filePath'], ROOT) if os.path.isabs(loc.get('filePath') or '') else loc.get('filePath')}:{loc.get('lineNumber')}: " \
                    if loc.get("filePath") else ""
                out.append((name, "failed", (at + str(bad.get("name") or "")).strip() or "failed"))
            else:
                out.append((name, "skipped" if result == "Skipped" else "passed", ""))
            return
        inner = [*where, str(node.get("name"))] if kind in ("Unit test bundle", "UI test bundle", "Test Suite") and node.get("name") else where
        for child in node.get("children") or []:
            walk(child, inner)

    for top in tree.get("testNodes") or []:
        walk(top, [])
    return out


NO_TEST_ACTION = "is not currently configured for the test action"


def run_xcode(t: Tally) -> None:
    """An Xcode project's tests (no Package.swift): xcodebuild test on its scheme (the one named as the project, else its
    first) for macOS, unsigned, built in callboard's cache, with Xcode where only the Command Line Tools are selected
    (xcode_env); each test from the .xcresult it writes (xcresulttool), its coverage xccov's. A scheme with no tests is
    said so, not failed."""
    import hashlib
    import shutil
    flag, container = xcode_container()
    if not container:
        t.broken.append("the Swift tests didn't run: no Package.swift, and no Xcode project")
        return
    env = xcode_env()
    full = {**_env(), **env}
    name = os.path.splitext(os.path.basename(container))[0]
    try:
        listed = subprocess.run(["xcodebuild", "-list", "-json", flag, container], cwd=ROOT, env=full, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, errors="replace", timeout=600)
    except OSError:
        t.broken.append("the Swift tests didn't run: xcodebuild isn't installed")
        return
    except subprocess.TimeoutExpired:
        t.broken.append(f"the Swift tests didn't run: xcodebuild -list on {container} didn't answer")
        return
    scheme = xcode_scheme(listed.stdout, name)
    if not scheme:
        t.broken.append(f"the Swift tests didn't run: xcodebuild found no scheme in {container}"
                        + (f" ({(listed.stderr or listed.stdout).strip()[-300:]})" if listed.returncode else ""))
        return
    folder = tempfile.mkdtemp(prefix="callboard-xcode-")
    try:
        bundle = os.path.join(folder, "r.xcresult")
        derived = os.path.join(home.cache(ROOT), "xcode", hashlib.sha256(ROOT.encode()).hexdigest()[:12])
        got = stream(t, "Swift", ["xcodebuild", "test", flag, container, "-scheme", scheme, "-destination", "platform=macOS",
                                  "-resultBundlePath", bundle, "-derivedDataPath", derived, "CODE_SIGNING_ALLOWED=NO",
                                  *(["-enableCodeCoverage", "YES"] if COVERING else [])], env=env)
        if got is None:
            return
        t.ran.append(f"xcodebuild test · {scheme}")
        if got[0] == 66 and NO_TEST_ACTION in got[1]:   # (a scheme with no tests: nothing to count, nothing failed)
            t.grow(1)
            t.end(f"xcodebuild test · {scheme}", skipped=True, why=f"no tests in scheme {scheme}")
            if COVERING:
                not_covered("swift", f"no tests in scheme {scheme}")
            return
        c = Counted(t)
        tree: object = {}
        if os.path.isdir(bundle):
            try:
                read = subprocess.run(["xcrun", "xcresulttool", "get", "test-results", "tests", "--path", bundle], cwd=ROOT, env=full,
                                      stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=600)
                tree = json.loads(read.stdout) if read.returncode == 0 else {}
            except (OSError, subprocess.TimeoutExpired, ValueError):
                tree = {}
        counted_from(c, xcresult(tree if isinstance(tree, dict) else {}))
        c.settle(f"xcodebuild test · {scheme}", *got)
        if COVERING:   # (xccov's report of the result bundle, written beside it)
            report = os.path.join(folder, "xccov.json")
            try:
                cov = subprocess.run(["xcrun", "xccov", "view", "--archive", "--json", bundle], cwd=ROOT, env=full, stdin=subprocess.DEVNULL,
                                     capture_output=True, text=True, errors="replace", timeout=600) if os.path.isdir(bundle) else None
            except (OSError, subprocess.TimeoutExpired):
                cov = None
            if cov is not None and cov.returncode == 0:
                with open(report, "w", encoding="utf-8") as fh:
                    fh.write(cov.stdout)
            covered("swift", "xccov_json", [report], got[0], "xcodebuild test wrote no coverage")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def run_c(t: Tally) -> None:
    """The C and C++ tests: CMake's (configured and built in callboard's cache, never in the project; then CTest, each
    test from its JUnit output), else the Makefile's test or check target (one result)."""
    import hashlib
    c = Counted(t)
    if not install.unit_found(ROOT).get("c", {}).get("needs") == "ctest":
        target = next((x[:-1] for x in ("test:", "check:") if any(ln.startswith(x) for ln in install._text(ROOT, "Makefile").splitlines())), "test")
        got = stream(t, "C/C++", ["make", target])
        if got is not None:
            t.ran.append(f"make {target}")
            c.settle(f"make {target}", *got)
            if COVERING:
                not_covered("c", "C and C++ coverage is measured on a CMake build: a Makefile's own test target can't be built with it")
        return
    build = os.path.join(home.cache(ROOT), "ctest", hashlib.sha256(ROOT.encode()).hexdigest()[:12] + ("-coverage" if COVERING else ""))
    os.makedirs(build, exist_ok=True)
    flags = [f"-D{v}=--coverage" for v in ("CMAKE_C_FLAGS", "CMAKE_CXX_FLAGS", "CMAKE_EXE_LINKER_FLAGS", "CMAKE_SHARED_LINKER_FLAGS")] if COVERING else []
    for step in (["cmake", "-S", ROOT, "-B", build, *flags], ["cmake", "--build", build]):
        got = stream(t, "C/C++", step)
        if got is None:
            return
        if got[0] != 0:   # (the build broke: no test ran)
            c.settle(" ".join(step[:2]), *got)
            return
    path = os.path.join(build, "callboard-junit.xml")
    got = stream(t, "C/C++", ["ctest", "--test-dir", build, "--output-on-failure", "--output-junit", path])
    if got is None:
        return
    t.ran.append(_version(["ctest", "--version"], "CTest").replace("ctest version", "CTest"))
    counted_from(c, junit(path))
    c.settle("ctest", *got)
    if COVERING:
        c_coverage(build, got[0])


def c_coverage(build: str, rc: int) -> None:
    """What CTest's run of the --coverage build reached: gcovr, at its pin, over its .gcda files (Apple's clang: its
    llvm-cov gcov), as Cobertura's XML."""
    import shutil

    from callboard import checks
    gcovr, why = checks.command("gcovr")
    if gcovr is None:
        not_covered("c", why)
        return
    out = os.path.join(build, "callboard-cobertura.xml")
    gcov = ["--gcov-executable", "xcrun llvm-cov gcov"] if sys.platform == "darwin" and shutil.which("xcrun") else []
    try:
        run = subprocess.run([*gcovr, "--root", ROOT, *gcov, "--cobertura", out, build], cwd=build, env=_env(), capture_output=True, text=True, timeout=1800)
    except (OSError, subprocess.TimeoutExpired) as e:
        not_covered("c", f"gcovr didn't run: {e}")
        return
    covered("c", "cobertura", [out] if run.returncode == 0 else [], rc, f"gcovr couldn't read the build's coverage: {checks.last_line(run)}")


def run_tap(t: Tally, label: str, cmd: list[str], ran: str, files: bool = False, env: dict[str, str] | None = None) -> tuple[int, str] | None:
    """A runner that speaks TAP (prove, busted, Bats), each test counted as it ends; its exit code and output."""
    c = Counted(t)
    tap = Tap(c, files)
    got = stream(t, label, cmd, tap.line, env=env)
    if got is None:
        return None
    tap.close()
    t.ran.append(ran)
    c.settle(" ".join(cmd), *got)
    return got


def run_perl(t: Tally) -> None:
    """prove on t/ (the project's lib/ on the path, as a distribution's tests expect; each test's diagnostics merged into
    its TAP, so a failure says why), each test counted."""
    if not COVERING:
        run_tap(t, "Perl", ["prove", "-lrv", "--merge", "t"], "prove", files=True)
        return
    import shutil
    if subprocess.run(["perl", "-MDevel::Cover", "-e", "1"], cwd=ROOT, capture_output=True, timeout=60).returncode != 0:
        not_covered("perl", "Devel::Cover isn't installed for this perl (cpanm Devel::Cover)")
        run_tap(t, "Perl", ["prove", "-lrv", "--merge", "t"], "prove", files=True)
        return
    db = tempfile.mkdtemp(prefix="callboard-cover-")
    try:   # (Devel::Cover in every perl the tests start, its database read back as each statement's count)
        got = run_tap(t, "Perl", ["prove", "-lrv", "--merge", "t"], "prove", files=True,
                      env={"PERL5OPT": f"{os.environ.get('PERL5OPT', '')} -MDevel::Cover=-db,{db},-silent,1".strip()})
        if got is None:
            return
        read = subprocess.run(["perl", "-MDevel::Cover::DB", "-e", PERL_READ, db], cwd=ROOT, capture_output=True, text=True, timeout=600)
        from callboard import coverage, covreport
        if read.returncode == 0:
            coverage.save_lang("perl", covreport.tsv(read.stdout, ROOT), "passed" if got[0] == 0 else "failed", ROOT)
        else:
            not_covered("perl", f"Devel::Cover's database couldn't be read: {(read.stderr.strip().splitlines() or ['?'])[-1]}")
    finally:
        shutil.rmtree(db, ignore_errors=True)


# Devel::Cover's database, each statement as "file<TAB>line<TAB>count" (callboard/covreport.py's tsv): no report module
# needed beyond Devel::Cover itself.
PERL_READ = ("my $db = Devel::Cover::DB->new(db => $ARGV[0])->merge_runs; my $c = $db->cover; "
             "for my $f ($c->items) { my $s = $c->file($f)->statement or next; "
             "for my $l ($s->items) { for my $x (@{$s->location($l)}) { print join(\"\\t\", $f, $l, $x->covered // 0), \"\\n\" } } }")


def run_lua(t: Tally) -> None:
    """busted (its .busted settings, where the project has them), each test counted."""
    if not COVERING:
        run_tap(t, "Lua", ["busted", "-o", "TAP"], "busted")
        return
    import shutil
    if not shutil.which("luacov"):
        not_covered("lua", "LuaCov isn't installed (luarocks install luacov)")
        run_tap(t, "Lua", ["busted", "-o", "TAP"], "busted")
        return
    # (busted's --coverage: LuaCov's stats in the project's folder, then its report beside them; both gone after,
    # unless the project kept its own)
    made = [f for f in ("luacov.stats.out", "luacov.report.out") if not _has(f)]
    try:
        got = run_tap(t, "Lua", ["busted", "-o", "TAP", "--coverage"], "busted")
        if got is None:
            return
        subprocess.run(["luacov"], cwd=ROOT, env=_env(), capture_output=True, timeout=600)
        covered("lua", "luacov", [os.path.join(ROOT, "luacov.report.out")], got[0], "LuaCov wrote no report")
    finally:
        for f in made:
            if _has(f):
                os.unlink(os.path.join(ROOT, f))


def run_shell(t: Tally) -> None:
    """Bats on the folders the project keeps its .bats files in, each test counted."""
    import shutil
    where = [d for d in ("test", "tests") if any(f.endswith(".bats") for _, _, fs in os.walk(os.path.join(ROOT, d)) for f in fs)]
    cmd = ["bats", "--tap", "-r", *(where or ["test"])]
    if not COVERING:
        run_tap(t, "Shell", cmd, "Bats")
        return
    if not shutil.which("kcov"):
        not_covered("shell", "kcov isn't installed (brew install kcov)")
        run_tap(t, "Shell", cmd, "Bats")
        return
    out = tempfile.mkdtemp(prefix="callboard-kcov-")
    try:   # (kcov runs Bats, and every shell script it starts, from the project: Cobertura's XML, merged)
        got = run_tap(t, "Shell", ["kcov", f"--include-path={ROOT}", out, *cmd], "Bats")
        if got is not None:
            reports_ = [os.path.join(d, f) for d, _, fs in os.walk(out) for f in fs if f == "cobertura.xml"]
            merged = [p for p in reports_ if os.sep + "kcov-merged" + os.sep in p]
            covered("shell", "cobertura", merged or reports_, got[0], "kcov wrote no report")
    finally:
        shutil.rmtree(out, ignore_errors=True)


# each runner by its [unit] toggle (callboard/install.py's UNIT_RUNNERS, the order they run in)
OTHERS = {"jvm": run_jvm, "dotnet": run_dotnet, "ruby": run_ruby, "php": run_php, "rust": run_rust, "swift": run_swift,
          "c": run_c, "perl": run_perl, "lua": run_lua, "shell": run_shell}


def alive(pid: int) -> bool:
    """Whether a process of that number is running (one of another person's too: there, only not ours to signal)."""
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, ValueError, OverflowError):
        return False
    return True


def claim(base: str) -> None:
    """A temp folder marked as this run's (its number in a file "pid" there): sweep leaves it while the run lives."""
    with open(os.path.join(base, "pid"), "w", encoding="utf-8") as fh:
        fh.write(str(os.getpid()))


def sweep(prefix: str, day: float = 86400.0) -> list[str]:
    """The temp folders a run that's gone left behind (killed outright, so its own cleanup never ran), removed: each of
    the temp folder's <prefix>* folders whose run (claim's "pid") isn't running, or that has no "pid" and is a day old
    (one from before runs said theirs). Only our own folders, and never this run's. The ones removed."""
    import glob
    gone: list[str] = []
    for base in glob.glob(os.path.join(glob.escape(tempfile.gettempdir()), glob.escape(prefix) + "*")):
        try:
            st = os.lstat(base)
        except OSError:
            continue
        try:
            with open(os.path.join(base, "pid"), encoding="utf-8") as fh:
                pid = int(fh.read().strip() or 0)
        except FileNotFoundError:
            pid = 0
        except (OSError, ValueError):
            continue
        if not os.path.isdir(base) or os.path.islink(base) or (hasattr(os, "getuid") and st.st_uid != os.getuid()):
            continue
        if pid == os.getpid() or (pid and alive(pid)) or (not pid and time.time() - st.st_mtime < day):
            continue
        shutil.rmtree(base, ignore_errors=True)
        gone.append(base)
    return gone


@contextlib.contextmanager
def linked_tmp():
    """The tests' temp folder, reached through a symlink on every system, as a Mac's own is (/var is /private/var): a path
    said as given where one as it really is was meant (git gives a repo's top as it really is) fails in each runner's
    tests, on Linux and GitHub too, and not only on a Mac (MyStandards' templates/tmplink, as Dionysus's tests started
    it). Each runner's temp folders (TMPDIR, TMP, TEMP; tempfile's here) are in it, and it's removed when the run ends.
    Where symlinks can't be made (Windows without the right to), the folder as it is."""
    import shutil
    sweep("callboard-tests-")   # (what runs killed outright left behind)
    base = tempfile.mkdtemp(prefix="callboard-tests-")
    claim(base)
    real, link = os.path.join(base, "real"), os.path.join(base, "link")
    os.mkdir(real)
    try:
        os.symlink(real, link, target_is_directory=True)
    except OSError:
        link = real
    keys = ("TMPDIR", "TMP", "TEMP")
    was, was_dir = {k: os.environ.get(k) for k in keys}, tempfile.tempdir
    os.environ.update(dict.fromkeys(keys, link))
    tempfile.tempdir = link
    try:
        yield link
    finally:
        for k, v in was.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        tempfile.tempdir = was_dir
        shutil.rmtree(base, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    """``callboard tool unittests``: each language's tests the project has on, run, and the result said."""
    args = list(sys.argv[1:] if argv is None else argv)
    held = rules()
    n, args = workers(held, args)
    excluded, args = left_out(args)   # (classes left out: still the whole suite, as this run has it)
    only, args = only_of(args)   # (or of a few classes alone: a part of it)
    if FAILED in args:   # (the tests that failed the last time they ran, alone: by their names, as a run of them by hand)
        before = failed_before()
        if not before:
            print(result("no test failed the last time it ran: nothing to run again"))
            said(result("no test failed the last time it ran"))
            return 0
        args = [a for a in args if a != FAILED] + before
    fresh = FRESH in args or bool(os.environ.get(FRESH_VAR))   # (run them whatever passed before: never a kept pass)
    args = [a for a in args if a != FRESH]
    by_name = bool(args) and all(one_test(a) for a in args)
    if by_name:   # (a few tests by name: no more processes than there are tests to run)
        n = min(n, len(args))
    cover = measuring(args) and ("--coverage" in args or not (excluded or only))   # (with classes left out, only when asked: not every such run is the Coverage block's)
    global COVERING
    COVERING = cover and not [a for a in args if a != "--coverage"]   # (the whole suite: every language's coverage saved)
    args = [a for a in args if a != "--coverage"]   # (callboard's, not the runner's)
    feed = feeding()
    started = time.monotonic()
    on = [lang for lang in install.UNIT_RUNNERS if wanted(held, lang)]
    if by_name and "python" in on:   # (Python tests by name: theirs alone, not every other language's whole suite beside them)
        on = ["python"]
    t = Tally(expect(on) if not args and not only else {})   # (a part of the suite, -k …: no guess from the whole's)
    t.warn_level = SKIP_ISSUE.get(held.level("warnings") if held else "warn", "")
    t.held = held
    if not on and held is not None and held.guest:   # (guest mode: nothing of the project's asks for tests — a warning, never a failure)
        warned = "no tests to run: none set up here. This project has no callboard.toml, so that's a warning, not a failure"
        print("warning: " + warned)
        issue("warning", warned)
        print(result("no tests to run"))
        said(result("no tests to run"))
        status("no tests")
        return policy.WARN
    if not on:
        print(result("no tests to run: none set up here, and none turned on ([unit] python, go, node, jvm…)"))
        said(result("no tests to run"))
        return policy.BROKEN
    # (the runners' own settings callboard's layers set — callboard/toolsettings.py: pytest's over the project's file for
    # it, as pytest's own arguments, the folders only where the run names no tests; go test's, which has no file, as its flags)
    tool_layers = toolsettings.run_layers(held, ROOT)
    own = {"python": toolsettings.flags("python", tool_layers, positional=not args) if install.uses_pytest(ROOT) else [], "go": toolsettings.flags("go", tool_layers)}
    # (and held up against the runners, as every check tool's are — callboard/settingcheck.py: a saved one a runner doesn't
    # take is left out and said; a runner it stopped is said as that setting and its fix, not as the runner's last words)
    held_up = settingcheck.context(held)
    left = [p for p in held_up.problems or [] if p.tool in on]
    for p in left:
        print(p.left_out())
    if left:
        t.ran.append(counted(len(left), "setting") + " left out")
    # (the whole Python suite, nothing left out, where it passed clean the last time and nothing it reads has changed
    # since: that pass said again, the tests not run — ``same``; --fresh runs them whatever)
    whole = on == ["python"] and not args and not excluded and not only and not left
    word = same(own["python"], cover) if whole else ""
    kept = passed_before(word, cover) if word and not fresh else None
    if kept is not None:
        return again(kept, held, started, feed)
    with contextlib.ExitStack() as turn:   # (the same suite of the same code, under way in another run: waited for, and its clean pass taken — ``under_way``)
        if word and turn.enter_context(under_way(word, wait=not fresh, t=t)):
            kept = passed_before(word, cover)
            if kept is not None:
                return again(kept, held, started, feed)
            t.unfollow()
        return whole_run(t, on, args, own, cover, n, excluded, only, held, held_up, started, feed, whole, word)


def whole_run(t: Tally, on: list[str], args: list[str], own: dict, cover: bool, n: int, excluded: tuple[str, ...], only: tuple[str, ...],
              held: policy.Rules | None, held_up: settingcheck.Context, started: float, feed: bool, whole: bool, word: str) -> int:
    """The tests run, each language's runner after the last, and what they came to: the tool's exit code."""
    with linked_tmp():   # (every runner's temp folders reached through a symlink, as a Mac's are)
        for lang in on:   # (one after another, into the one bar: the run's arguments are the Python runner's own)
            t.begin(lang)
            before = len(t.broken)
            run_python(t, args + own["python"], cover, n, flags=own_options(), exclude=excluded, only=only, whole=not args and not only) if lang == "python" else run_go(t, n, tuple(own["go"]), cover) if lang == "go" else run_node(t) if lang == "node" else OTHERS[lang](t)
            t.broken[before:] = [settingcheck.said_for(lang, why, held_up) for why in t.broken[before:]]
            t.settle(lang)
    if not args and not only:   # (a whole run: each runner's count, what the next run expects)
        keep_counts(t.grown)
    keep_failed(t.ids_run, t.ids_failed, whole=not args and not excluded and not only)
    code = conclude(t, held, started, feed, whole=not args and not only)
    if whole:   # (a clean pass, and nothing changed as it ran: kept, for the next run of the same; anything else, none kept)
        keep_pass(t, word if clean(t) and word == same(own["python"], cover) else "", cover, time.monotonic() - started)
    return code


WAITING = "waiting on another run of these tests"   # (what its row says meanwhile, until that run's bar is there: Tally.waiting)
FOLLOWING = "following another run"   # (and its header, once it shows that run's bar: Tally.follow)


def under_way(word: str, wait: bool = True, t: Tally | None = None) -> contextlib.AbstractContextManager[bool]:
    """This run's turn at the whole suite of just what ``word`` says (``same``): where another run is at the very same
    — two boards started on one folder, a gate beside a board — this one waits for it to end and is told so (True):
    the other's clean pass is then this one's too, the tests run once for both. The check tools' own (checks.under_way).
    Its bar (``t``'s) says it waits meanwhile, with the tests it expects, then shows the other's as it goes; its own
    shared while it's the one running them, for a run behind it to show."""
    from callboard import checks

    def waiting() -> None:
        status(WAITING)
        if t is not None:
            t.waiting(WAITING)
    return checks.under_way(pass_path(), word, wait, waiting, PASS_DAYS, bar=BAR, follow=t.follow if t is not None else None)


FRESH = "--fresh"   # callboard tool unittests --fresh: the tests run, whatever passed before (callboard --fresh: every block's)
FRESH_VAR = "CALLBOARD_FRESH"   # (checks.FRESH_VAR: the check tools' kept answers go by it too)
PASS_DAYS = 1.0   # how long a clean pass stands for the same code, the same Python and the same packages (days): then the tests run
SAME_ENV = ("PATH", "PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR", "CALLBOARD_HOME")


def packages() -> list[object] | None:
    """The packages this Python runs the tests with (checks.python_packages, the check tools' own); None where one
    is installed from a folder outside the project: its code can change with nothing here to say so."""
    from callboard import checks
    return checks.python_packages(ROOT)


def same(flags: list[str], cover: bool) -> str:
    """Everything a run of the whole Python suite reads, as one word (checks.reads, the check tools' own): every file
    of the project git doesn't ignore, by what's in it; callboard's own files where the project isn't callboard; this
    Python and its packages; what of the environment the tests go by; the runner's settings. "" where that can't be
    known (no git, a package installed from another folder, a file that can't be read): the tests are simply run."""
    from callboard import checks
    try:
        got = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "-co", "--exclude-standard"], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    if got.returncode != 0:
        return ""
    names = sorted(n for n in got.stdout.decode("utf-8", "replace").split("\0") if n)
    files = [n for n in names if os.path.isfile(os.path.join(ROOT, n)) and not os.path.islink(os.path.join(ROOT, n))]
    others = [(n, os.readlink(os.path.join(ROOT, n)) if os.path.islink(os.path.join(ROOT, n)) else os.path.lexists(os.path.join(ROOT, n)))
              for n in names if n not in set(files)]   # (a link by where it leads; a file gone, or a folder of another repository: that it is)
    with_ = packages()
    if with_ is None:
        return ""
    own: list[str] = []
    if os.path.realpath(HOME) != os.path.realpath(ROOT):   # (callboard's own code runs the tests: a new install is another run)
        for folder in (os.path.join(HOME, "callboard"), os.path.join(HOME, "bin")):
            for dirpath, dirs, found in os.walk(folder):
                dirs[:] = sorted(d for d in dirs if d != "__pycache__")
                own += [os.path.join(dirpath, f) for f in sorted(found)]
    said: list[object] = ["unittests", os.path.realpath(ROOT), sys.version, os.path.realpath(sys.executable), platform.platform(), cover,
            list(flags), list(own_options()), [(k, searched(k, os.environ.get(k))) for k in SAME_ENV], others, with_]
    return checks.reads(said, files, own)


SEARCHED = ("PATH", "PYTHONPATH")   # (lists searched in order, the first that has it found: a folder named twice is found at its first)


def searched(key: str, value: str | None) -> str | None:
    """An environment variable's value as ``same`` reads it: a search list (SEARCHED) with each folder after its first
    left out — what's found through it is the same either way (the board lays this install's bin over a PATH that
    has it already: callboard/plan.py's run_tool); any other, as it is."""
    if key not in SEARCHED or value is None:
        return value
    seen: list[str] = []
    for part in value.split(os.pathsep):
        if part not in seen:
            seen.append(part)
    return os.pathsep.join(seen)


def clean(t: Tally) -> bool:
    """Whether a run passed with nothing to say against it: no test failed, none warned, none missed what it needs, and
    every runner ran. (A test skipped by its own choice is the same skip the next time.)"""
    p = t.progress
    return p is not None and p.done > 0 and p.done == p.total and not (t.failed or t.warned or t.missing or t.broken)


def pass_path() -> str:
    """Where this project's last clean pass of its whole suite is kept: with the check tools' answers (checks.answer_file)."""
    from callboard import checks
    return checks.answer_file("unittests")


def _coverage_now() -> list[int] | None:
    """The saved coverage as it is now (its size, when it was written): what a kept pass saved, still there."""
    from callboard import coverage
    try:
        st = os.stat(coverage.SAVED)
    except OSError:
        return None
    return [st.st_size, st.st_mtime_ns]


def keep_pass(t: Tally, word: str, cover: bool, took: float) -> None:
    """A clean pass of the whole suite kept, with the word for what it read (``same``); with no word, the one kept
    before gone: what ran last didn't pass clean, or can't be known to say the same again."""
    path = pass_path()
    if not word or t.progress is None:
        with contextlib.suppress(OSError):
            os.remove(path)
        return
    kept = {"inputs": word, "at": time.time(), "total": t.progress.total, "skips": t.skips, "parts": t.parts, "ran": t.ran, "took": round(took, 1),
            "workers": t.workers, "coverage": _coverage_now() if cover else None}
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(f"{path}.{os.getpid()}.new", "w", encoding="utf-8") as fh:
            json.dump(kept, fh)
        os.replace(f"{path}.{os.getpid()}.new", path)
    except OSError:
        pass


def passed_before(word: str, cover: bool, now: float | None = None) -> dict | None:
    """The clean pass kept for just what ``word`` says, where it still stands: no older than PASS_DAYS, and — where
    this run saves its coverage — the coverage that pass saved still as it left it. None: the tests run."""
    try:
        with open(pass_path(), encoding="utf-8") as fh:
            kept = json.load(fh)
    except (OSError, ValueError):
        return None
    now = time.time() if now is None else now
    if not (isinstance(kept, dict) and word and kept.get("inputs") == word and isinstance(kept.get("at"), (int, float))
            and isinstance(kept.get("total"), int) and kept["total"] > 0 and isinstance(kept.get("skips"), list)
            and isinstance(kept.get("ran"), list) and 0 <= now - kept["at"] <= PASS_DAYS * 86400):
        return None
    if cover and (kept.get("coverage") is None or kept.get("coverage") != _coverage_now()):
        return None
    return kept


def ago(seconds: float) -> str:
    """How long ago, as a result line says it (checks.ago, the check tools' own): "40 s ago", "12 min ago", "3 h ago"."""
    from callboard import checks
    return checks.ago(seconds)


def again(kept: dict, held: policy.Rules | None, started: float, feed: bool) -> int:
    """A kept clean pass said again as this run's (``passed_before``): its bar full, its skips, what it ran on, and
    that the tests weren't run again, since when, and what runs them — held to the rules as they are now."""
    t = Tally({})
    t.held = held
    t.warn_level = ""
    t.workers = 0   # (nothing ran: no workers on its row, none at work)
    t.begin("python")
    t.grow(kept["total"])
    t.settle("python")
    t.skips = [{"test": str(x.get("test", "")), "why": str(x.get("why", ""))} for x in kept["skips"] if isinstance(x, dict)]
    t.skipped = len(t.skips)
    t.parts = int(kept.get("parts") or 0)
    t.ran = [str(x) for x in kept["ran"]] + [f"not run again: nothing has changed since they passed {ago(time.time() - kept['at'])} ('{AGAIN}{FRESH}' runs them)"]
    if t.progress is not None:
        t.progress.skipped = t.whole_skipped()
        t.progress.at(kept["total"], kept["total"], "passed before: not run again")
    t.early()
    return conclude(t, held, started, feed, reused=kept["at"])


FAILED = "--failed"   # callboard tool unittests --failed: the tests that failed the last time they ran, alone


def failed_path() -> str:
    """Where the tests that failed the last time they ran are kept (Python's, by the names their runner gives them):
    the project's cache."""
    return os.path.join(home.cache(ROOT), "test-failed.json")


def failed_before() -> list[str]:
    """The tests that failed the last time they ran, in order of their names; none where none is kept."""
    try:
        with open(failed_path(), encoding="utf-8") as fh:
            kept = json.load(fh)
    except (OSError, ValueError):
        return []
    return sorted(str(x) for x in kept) if isinstance(kept, list) else []


def keep_failed(ran: set[str], failed: set[str], whole: bool) -> None:
    """The tests that failed, kept for the next run (taken first: testfeed.order) and for ``--failed``: after a whole
    run just those that failed in it; after a part of the suite, those kept before that this run didn't run, and those
    that failed in it — one that passed now is no longer among them. Nothing written where nothing changes."""
    before = failed_before()
    now = sorted(failed if whole else (set(before) - ran) | failed)
    if now == before:
        return
    path = failed_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(f"{path}.{os.getpid()}.new", "w", encoding="utf-8") as fh:
            json.dump(now, fh)
        os.replace(f"{path}.{os.getpid()}.new", path)
    except OSError:
        pass


def times_path() -> str:
    """Where how long each class of the suite took is kept, for the next run's order (testfeed's): the project's cache."""
    return os.path.join(home.cache(ROOT), "test-times.json")


def keep_times(queued: str, whole: bool = False) -> None:
    """What each class took this run (each worker's took-<k>.json in the queue's folder), kept with the rest: a class
    this run didn't reach keeps what it had. ``whole``: the run was of the whole suite, so what it timed is all there
    is — a test renamed, split or gone since is kept no longer (it would head the list of the slowest for good); a
    class the project leaves out of its runs is none of its tests either."""
    path = times_path()
    try:
        with open(path, encoding="utf-8") as fh:
            kept = json.load(fh)
    except (OSError, ValueError):
        kept = {}
    kept = kept if isinstance(kept, dict) else {}
    try:
        names = [x for x in os.listdir(queued) if x.startswith("took-") and x.endswith(".json")]
    except OSError:
        names = []
    timed: dict[str, float] = {}
    for name in names:
        try:
            with open(os.path.join(queued, name), encoding="utf-8") as fh:
                got = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(got, dict):
            timed.update({str(g): round(float(x), 2) for g, x in got.items() if isinstance(x, (int, float))})
    if not names:
        return
    kept = timed if whole and timed else {**kept, **timed}
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        new = f"{path}.{os.getpid()}.new"   # (a run of the next Python beside this one keeps its own the same way)
        with open(new, "w", encoding="utf-8") as fh:
            json.dump(kept, fh)
        os.replace(new, path)
    except OSError:
        pass


def slowest(most: int = 25) -> list[tuple[str, float]]:
    """The groups of the suite that took longest when last timed (``keep_times``: a run of several workers), the
    longest first: the run's page says them."""
    try:
        with open(times_path(), encoding="utf-8") as fh:
            kept = json.load(fh)
    except (OSError, ValueError):
        return []
    took = [(str(g), float(x)) for g, x in kept.items() if isinstance(x, (int, float))] if isinstance(kept, dict) else []
    return sorted(took, key=lambda kv: -kv[1])[:most]


def counts_path() -> str:
    """Where each runner's count of tests the last whole run had is kept: the project's cache."""
    return os.path.join(home.cache(ROOT), "test-counts.json")


def expect(langs: list[str]) -> dict[str, int]:
    """How many tests each of ``langs``' runners is expected to run, for the bar's total before they've said: as many as
    the last whole run counted (``keep_counts``), else go test's own estimate (``estimate_go``); a runner with neither
    counts only as it says its tests (the Python suite says its whole total once its tests are found)."""
    try:
        with open(counts_path(), encoding="utf-8") as fh:
            kept = json.load(fh).get("counts") or {}
    except (OSError, ValueError, AttributeError):
        kept = {}
    out = {}
    for lang in langs:
        n = kept.get(lang) if isinstance(kept.get(lang), int) else estimate_go() if lang == "go" else 0
        if n:
            out[lang] = n
    return out


GO_TEST = re.compile(r"^func Test\w*\(\s*\w+\s+\*testing\.T\s*\)", re.MULTILINE)


def estimate_go() -> int:
    """The Go tests, before go test has run any: each func TestX(t *testing.T) in the project's _test.go files (its
    subtests, counted by go test as they run, can't be seen here)."""
    n = 0
    for dirpath, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("vendor", "node_modules", "testdata")]
        for f in files:
            if f.endswith("_test.go"):
                try:
                    with open(os.path.join(dirpath, f), encoding="utf-8", errors="replace") as fh:
                        n += len(GO_TEST.findall(fh.read()))
                except OSError:
                    continue
    return n


def keep_counts(grown: dict[str, int]) -> None:
    """Each runner's count of tests this whole run, kept for the next run's total (``expect``); a runner that wasn't on
    keeps what it had."""
    path = counts_path()
    try:
        with open(path, encoding="utf-8") as fh:
            kept = json.load(fh).get("counts") or {}
    except (OSError, ValueError, AttributeError):
        kept = {}
    kept.update({lang: n for lang, n in grown.items() if n})
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"at": time.time(), "counts": kept}, fh)
    except OSError:
        pass


SKIP_ISSUE = {"fail": "error", "warn": "warning", "info": "notice"}   # (a skip's level in the board's Issues, as [unit] skipped holds it; off: not there)


def conclude(t: Tally, held: policy.Rules | None, started: float, feed: bool, whole: bool = False, reused: float | None = None) -> int:
    """A run of tests, said: the bar cleared, the result line every run of tests has, each failure and what was missing,
    the page's detail, and the exit code its rules give it (``whole``: every test was asked for, so what they were
    missing is kept; ``reused``: the tests weren't run — a kept clean pass, of that time, said again). What
    callboard/previews.py's run ends with too."""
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
    missing = sum(len(v) for v in t.missing.values()) + len(t.notrun)   # (a part not run: held as a test missing what it needs)
    if whole:   # (a whole run: what its tests were missing, kept for the Environment block and callboard install-missing)
        keep_missing(t.missing)
    if not feed and t.failures:
        for f in t.failures:
            print(f"\n{f['test']}\n{f['text']}")
    if not feed:   # (by hand: each test skipped and why; on the board, in its Issues, at the level [unit] skipped holds them)
        for s in t.skips:
            print(f"skipped: {s['test']}" + (f" ({s['why']})" if s["why"] else ""))
    elif (skip_level := SKIP_ISSUE.get(held.level("skipped") if held else "info", "")):
        for s in t.skips:
            issue(skip_level, f"skipped: {s['test']}" + (f" ({s['why']})" if s["why"] else ""))
    for what, names in t.missing.items():   # (on the board one of its issues, as [unit] missing holds it; by hand, printed)
        line = f"{counted(len(names), 'test')} not run: {what.split(' ')[0].replace(',', ', ')} not on this computer ('callboard install-missing' puts it here)"
        if feed:
            issue(SKIP_ISSUE.get(held.level("missing") if held else "warn", "") or "notice", line, log=line)
        else:
            print(line)
    for line in t.notrun:   # (a part of the run that couldn't be set up: said as the tests missing what they need are)
        if feed:
            issue(SKIP_ISSUE.get(held.level("missing") if held else "warn", "") or "notice", line, log=line)
        else:
            print(line)
    gaps = [f"{counted(len(names), 'test')} {'needs' if len(names) == 1 else 'need'} {what.split(' ')[0].replace(',', ', ')}" for what, names in t.missing.items()]
    line = result(tested(done, failed, warned, progress.total, feed=feed, skipped=t.whole_skipped()), *t.ran, *gaps, *t.notrun, *t.broken)
    print(line + timed(f"{took:.0f} s", *([counted(t.workers, "worker")] if t.workers > 1 else []), feed=feed))
    said(line)
    code, note = verdict(held, failed, warned, skipped, missing)
    if t.broken and code != policy.FAIL:   # (a runner that couldn't run: the run isn't whole, unless something failed)
        code = policy.BROKEN
    if note:
        status(note)
    if held is not None:   # (how every gate holds this same run: the letters on its block, the dots on its page)
        policy.lit(held.id, judged(held, failed, warned, skipped, missing, bool(t.broken)), code, held)
    detail({"kind": "tests", "passed": done - failed - t.whole_skipped(), "failed": failed, "warnings": warned, "skipped": skipped, "total": progress.total,
            "not_run": max(0, progress.total - done), "missing": missing, "took": round(took, 1), "workers": t.workers, "stopped": False, "ran_on": t.ran,
            "failures": [{"kind": "FAIL", "test": f["test"], "text": f["text"]} for f in t.failures], "skips": t.skips,
            "times": slowest() if t.workers > 1 or reused is not None else [], **({"reused": reused} if reused is not None else {})})
    return code


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool unittests", options=("--coverage", "--workers=", "--exclude=", "--only=", "--failed", "--fresh"), runner=True)
    sys.exit(main([a for i, a in enumerate(sys.argv[1:]) if not (a == "--" and "--" not in sys.argv[1:][:i])]) if _rc is None else _rc)
