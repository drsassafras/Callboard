"""What a run of tests tells callboard/unittests.py as it goes, from inside the runner's own process: a pytest plugin
(``-p callboard.testfeed``) and, for a project without pytest, unittest's runner with a result that says the same.

Each event is one JSON line on the file descriptor CALLBOARD_TESTS_FD names: {"total": n} once the tests are found,
{"done": name, "failed": bool, "skipped": bool, "text": "…", "missing": "…"} as each one ends (``text``: a failure as the
runner prints it; ``missing``: for a test skipped as missing what it needs, callboard/needs.py's, "pytest (package)"), {"warned": n} for the warnings the run prints, {"runner": "pytest 9.0.1"} once. unittests.py draws the bar from
them and says the result: nothing here draws or decides anything.

The test classes a run leaves out (``callboard tool unittests --exclude <Class>``: CALLBOARD_TESTS_EXCLUDE, their names
with commas between) are neither run nor counted: pytest's deselected, unittest's taken out of its suite. The classes it's of alone
(``--only <Class>``: CALLBOARD_TESTS_ONLY) the same way: every other class left out.
"""

import contextlib
import json
import os
import sys
import time
import unittest
from collections.abc import Generator
from typing import TextIO

# (taken as the runner starts, before a test module is imported, and out of the environment: a suite that clears
# callboard's variables for its tests, as callboard's own does, still reports; a test that starts a runner of its own
# doesn't report into this one)
_FD = os.environ.pop("CALLBOARD_TESTS_FD", "")
PYC_VAR = "CALLBOARD_TESTS_PYC"   # (the run's: a folder of callboard's own cache, for the test modules as Python compiled them; taken as the FD is)
_PYC = os.environ.pop(PYC_VAR, "")
_OUT: TextIO | None = None
# (a run of several workers: the folder their queue is kept in, callboard/unittests.py's, this worker's number, and the
# file of how long each group took last time; taken as the FD is, so a runner a test starts runs its whole suite)
_QUEUE = os.environ.pop("CALLBOARD_TESTS_QUEUE", "")
_WORKER = os.environ.pop("CALLBOARD_TESTS_WORKER", "")
_TOOK = os.environ.pop("CALLBOARD_TESTS_TOOK", "")
# (the file of the tests that failed the last time they ran, callboard/unittests.py's: their groups are taken first)
_FAILED = os.environ.pop("CALLBOARD_TESTS_FAILED", "")
# (the test classes the run leaves out, by their names — callboard tool unittests --exclude: taken as the rest are)
_LEFT_OUT = frozenset(x for x in os.environ.pop("CALLBOARD_TESTS_EXCLUDE", "").split(",") if x)
# (the test classes the run is of alone, by their names — callboard tool unittests --only: none named, every class)
_ONLY = frozenset(x for x in os.environ.pop("CALLBOARD_TESTS_ONLY", "").split(",") if x)
# (the folder of the computer's runs the run is among, for the page checks in this worker to borrow their pages from —
# callboard/budget.py's RUNS_VAR and Borrowed: taken as the rest are, so a tool a test starts — the accessibility check,
# whose pages are Borrowed too — isn't told it, and is among the run's own runs (budget.APART_VAR), the test's work, not
# one more run beside it: three such took the tests of a board alone down to 2 of their 12 workers. And ``RUNS``, what
# Borrowed reads, only while the worker runs a group that says ``own_worker`` (the project's page checks): a test of
# another group that draws pages — callboard's own, of its page checks' template — is that test's work too)
_RUNS = os.environ.pop("CALLBOARD_TESTS_RUNS", "")
RUNS = ""


def _borrowing(cls: object) -> None:
    """The group a worker runs now is of ``cls``: the computer's runs its pages are borrowed of where it says
    ``own_worker`` (RUNS), else none — what a test draws is its worker's (budget.APART_VAR)."""
    global RUNS
    RUNS = _RUNS if _alone(cls) else ""


def order(keys: list[str], alone: set[str] | frozenset[str] = frozenset(), took: dict | None = None,
          sizes: dict[str, int] | None = None, failed: list[str] | None = None) -> list[str]:
    """The suite's groups (in the order they're first found) in the order the workers take them: a group with a test
    that failed the last time it ran first (``failed``: those tests, by the names their runner gives them), so a fix is
    known for one within seconds; then a group in ``alone`` (a class that says ``own_worker``, and why: the page
    checks, minutes of one run), then the longest the last run took first (``took``: seconds a group; one not timed
    yet, half a second a test it has: ``sizes``), the rest as the suite has them. The longest first, so none is left to
    run on its own at the end while the other workers wait."""
    groups = list(dict.fromkeys(keys))
    took, sizes = took or {}, sizes or {}
    again = {g for g in groups if g not in alone and any(t == g or t.startswith((g + ".", g + "::")) for t in failed or [])}

    def secs(g: str) -> float:
        try:
            return float(took[g]) if g in took else 0.5 * sizes.get(g, 0)
        except (TypeError, ValueError):
            return 0.0
    return sorted((g for g in groups if g in again), key=lambda g: -secs(g)) + [g for g in groups if g in alone] + \
        sorted((g for g in groups if g not in alone and g not in again), key=lambda g: -secs(g))


def _fixtures(cls: type) -> bool:
    """Whether a test class is set up once for all its tests (setUpClass or tearDownClass of its own)."""
    return any(getattr(cls, n, None) is not None and getattr(getattr(cls, n), "__func__", None) is not getattr(unittest.TestCase, n).__func__
               for n in ("setUpClass", "tearDownClass"))


def groups(tests: list) -> dict[str, list]:
    """unittest's tests in the groups a worker takes whole: a class set up once for its tests (setUpClass) is one, its
    tests together and in order; any other test is a group of its own, so one long class is shared out among the
    workers too, and the run isn't left waiting on it at the end (Dionysus's tests/run.py, where this was first)."""
    by: dict[str, list] = {}
    for t in tests:
        cls = type(t)
        name = f"{cls.__module__}.{cls.__qualname__}"
        by.setdefault(name if _fixtures(cls) or _alone(cls) or not hasattr(t, "_testMethodName") else f"{name}.{t._testMethodName}", []).append(t)
    return by


SHARE = "share"   # the file in the queue's folder that says how many of the run's workers work now (Queue.has)
WAIT = 0.25       # how often a worker waiting its turn looks again (seconds)


class Queue:
    """The run's one queue of groups, shared by its workers: each takes the next group no worker has yet (a file made
    for it in the queue's folder, one worker's alone: O_EXCL), so a worker that's done takes more, and none waits on a
    share dealt it at the start. Each group whole on one worker: a class's setUpClass and its tests stay together.
    What each group took is written for the next run's order (took-<worker>.json)."""

    def __init__(self, folder: str, groups: list[str], worker: str = "0") -> None:
        """The queue in ``folder`` of ``groups``, in the order they're taken, for ``worker``: none taken yet."""
        self.folder, self.groups, self.worker = folder, groups, worker
        self.at = 0
        self.took: dict[str, float] = {}
        self.idle = False   # (said to the runner: waiting its turn, or done with the queue)
        self.parked = False   # (said with it: waiting its turn, with tests still to take)

    def _file(self, group: str) -> str:
        """The file that says ``group`` is taken."""
        import hashlib
        return os.path.join(self.folder, hashlib.sha1(group.encode(), usedforsecurity=False).hexdigest())

    def has(self) -> int | None:
        """The workers the run has now (its ``share`` file, the runner's to write: callboard/budget.py's share of the
        computer's with other runs under way); None where none is said, or the folder's gone."""
        try:
            with open(os.path.join(self.folder, SHARE), encoding="utf-8") as fh:
                return int(fh.read().strip())
        except (OSError, ValueError):
            return None

    def turn(self) -> bool:
        """Waits while this worker is past the workers the run has now (the first ``has()`` of them work, the rest wait
        for a share that grows as other runs end): True when it's this worker's turn, False once there's nothing left
        to take (every group taken, or the run over)."""
        try:
            k = int(self.worker)
        except ValueError:
            return True
        while True:
            while self.at < len(self.groups) and os.path.exists(self._file(self.groups[self.at])):
                self.at += 1
            if self.at >= len(self.groups) or not os.path.isdir(self.folder):
                return False
            n = self.has()
            if n is None or k < n:
                return True
            if not self.idle:
                self.idle = self.parked = True
                say(idle=True, parked=True)   # (waiting for room, with tests still to take: wanted, should there be room)
            time.sleep(WAIT)

    def take(self) -> str | None:
        """The next group no worker has taken, now this one's, once it's this worker's turn (``turn``); None once every
        one is taken."""
        while self.turn():
            g = self.groups[self.at]
            self.at += 1
            try:
                os.close(os.open(self._file(g), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            except FileExistsError:
                continue
            except OSError:   # (the folder gone: the run's over)
                break
            self.idle = self.parked = False
            say(group=g)   # (the runner's to say, should this worker end part way through it)
            return g
        if not self.idle or self.parked:   # (done with the queue: no longer waiting for room either)
            self.idle, self.parked = True, False
            say(idle=True)
        return None

    def spent(self, group: str, secs: float) -> None:
        """Time a group took, kept; written out at once, so a worker stopped part way still says what it ran."""
        self.took[group] = self.took.get(group, 0.0) + secs
        try:
            with open(os.path.join(self.folder, f"took-{self.worker}.json"), "w", encoding="utf-8") as fh:
                json.dump(self.took, fh)
        except OSError:
            pass


def queue(keys: list[str], alone: set[str] | frozenset[str] = frozenset(), sizes: dict[str, int] | None = None) -> Queue | None:
    """This run's queue (a worker of several), its groups in order(); None when this worker runs the whole suite."""
    if not _QUEUE:
        return None
    try:
        with open(_TOOK, encoding="utf-8") as fh:
            took = json.load(fh)
    except (OSError, ValueError):
        took = {}
    try:
        with open(_FAILED, encoding="utf-8") as fh:
            failed = json.load(fh)
    except (OSError, ValueError):
        failed = []
    return Queue(_QUEUE, order(keys, alone, took if isinstance(took, dict) else {}, sizes, [str(t) for t in failed] if isinstance(failed, list) else []),
                 _WORKER or "0")


def _counts() -> bool:
    """Whether this worker says the suite's total: the only one or the first of several (each finds the whole suite)."""
    return _WORKER in ("", "0")


def over(rc: object) -> int:
    """The run's result, said to the runner as this worker's last word before its Python ends (its tests done, its
    coverage written): a Python that then doesn't end — a thread or a lock a test left — is the runner's to stop, with
    this as its result (callboard/unittests.py's LINGER). The result, as given."""
    code = int(rc) if isinstance(rc, int) else 0 if rc is None else 1
    say(over=code)
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(OSError, ValueError):
            stream.flush()
    return code


def _alone(cls: object) -> bool:
    """Whether a test class asks to be taken first: its ``own_worker`` says why."""
    why = getattr(cls, "own_worker", None)
    return isinstance(why, str) and bool(why.strip())


def say(**event) -> None:
    """One event said to the runner (callboard/unittests.py) on the pipe it gave, a JSON line; nothing when there's
    none."""
    global _OUT
    if not _FD:
        return
    if _OUT is None:
        _OUT = os.fdopen(int(_FD), "w", buffering=1, encoding="utf-8")
    _OUT.write(json.dumps(event, default=str) + "\n")


# ---------------------------------------------------------------- pytest's plugin (its hooks, by name)
def pytest_collection_modifyitems(config, items) -> None:
    """pytest's hook: the tests of the classes the run leaves out (--exclude) deselected, as pytest's own -k does it."""
    name = lambda it: getattr(getattr(it, "cls", None), "__name__", "")   # noqa: E731
    out = [it for it in items if name(it) in _LEFT_OUT or (_ONLY and name(it) not in _ONLY)]
    if out:
        items[:] = [it for it in items if it not in out]
        config.hook.pytest_deselected(items=out)


def pytest_collection_finish(session) -> None:
    """pytest's hook: the runner and the number of tests said, once they're collected."""
    # (its version from its install's record, not ``import pytest``: callboard needs nothing from PyPI, so the pytest a
    # project's run brings isn't one callboard's own type check can see)
    from importlib.metadata import PackageNotFoundError, version
    try:
        say(runner=f"pytest {version('pytest')}")
    except PackageNotFoundError:
        say(runner="pytest")
    say(total=len(session.items) if _counts() else 0)   # (a worker of several: the first says the whole suite's)


def _group(item) -> str:
    """A pytest test's group: its class (file::Class), else its file."""
    return item.nodeid.split("::")[0] + ("::" + item.nodeid.split("::")[1] if item.nodeid.count("::") > 1 else "")


def pytest_runtestloop(session):
    """pytest's hook: on a worker of several, the tests of each group it takes from the run's queue (Queue), as it
    takes them; else pytest's own loop (None)."""
    if not _QUEUE or session.config.option.collectonly:
        return None
    if session.testsfailed and not session.config.option.continue_on_collection_errors:
        raise session.Interrupted(f"{session.testsfailed} error{'s' if session.testsfailed != 1 else ''} during collection")
    by: dict[str, list] = {}
    for it in session.items:
        by.setdefault(_group(it), []).append(it)
    q = queue(list(by), {g for g, its in by.items() if _alone(getattr(its[0], "cls", None))})
    if q is None:
        return None

    def taken():
        while (g := q.take()) is not None:
            yield from by[g]
    prev = None
    for item in taken():   # (one ahead: a test's next one said, so pytest keeps the fixtures they share)
        if prev is not None:
            _protocol(session, q, prev, item)
        prev = item
    if prev is not None:
        _protocol(session, q, prev, None)
    return True


def _protocol(session, q: Queue, item, nextitem) -> None:
    """One test run as pytest's own loop runs it, its time kept for its group."""
    t0 = time.monotonic()
    _borrowing(getattr(item, "cls", None))
    item.config.hook.pytest_runtest_protocol(item=item, nextitem=nextitem)
    q.spent(_group(item), time.monotonic() - t0)
    if session.shouldfail:
        raise session.Failed(session.shouldfail)
    if session.shouldstop:
        raise session.Interrupted(session.shouldstop)


def pytest_runtest_logstart(nodeid, location) -> None:
    """pytest's hook: a test begun, said, so the bar names the one under way."""
    say(start=nodeid.split("::", 1)[-1])


def pytest_runtest_logreport(report) -> None:
    """pytest's hook: a test said as it ends (at its call, or at its setup when that failed or skipped it), and a
    teardown that failed it after all."""
    # a test ends at its call, or at its setup when that failed or skipped it; a teardown that fails fails it after all
    # (the bar's label the test's own name; a failure said by its whole id, file and all: tests/test_a.py::test_bad)
    name = report.nodeid.split("::", 1)[-1]
    if report.when == "call" or (report.when == "setup" and not report.passed):
        # (a skip's longrepr: (file, line, "Skipped: <reason>"))
        why = str(report.longrepr[2]) if report.skipped and isinstance(report.longrepr, tuple) and len(report.longrepr) == 3 else ""
        say(done=name, id=report.nodeid, failed=report.failed, skipped=report.skipped, text=report.longreprtext if report.failed else "",
            missing=_missing(why), **({"why": why.removeprefix("Skipped: ")} if why else {}))
    elif report.when == "teardown" and report.failed:
        say(failed_after=name, id=report.nodeid, text=report.longreprtext)


def pytest_warning_recorded(warning_message, when, nodeid, location) -> None:
    """pytest's hook: a warning the run recorded, counted, and said as pytest has it (its kind, what it says, where)."""
    say(warned=1, text=_warning(warning_message.category, warning_message.message, warning_message.filename, warning_message.lineno))


def _warning(category, message, filename, lineno) -> str:
    """A warning the run printed, as one line: "DeprecationWarning: … (tests/test_x.py:12)"."""
    kind = getattr(category, "__name__", "") or "Warning"
    where = f" ({os.path.relpath(filename) if filename and os.path.isabs(str(filename)) else filename}:{lineno})" if filename else ""
    return f"{kind}: {' '.join(str(message).split())}{where}"


# ---------------------------------------------------------------- unittest's runner
def _missing(why: str) -> str:
    """A skip's reason, where it's a need that wasn't met (callboard/needs.py): what and its kind, "pytest (package)"; else ""."""
    from callboard.needs import missing
    got = missing(why)
    return f"{got[0]} ({got[1]})" if got else ""


class FeedResult(unittest.TestResult):
    """unittest's result that says each test as it starts and ends, as pytest's hooks do."""

    def __init__(self, *args, **kwargs) -> None:
        """The result, with no test said yet."""
        super().__init__(*args, **kwargs)
        self.said: set[str] = set()   # (the tests said as ended)
        self.subs: dict[str, list[str]] = {}   # (a test's subtests that failed, as unittest says each: said with their test)
        self.under_way = 0   # (its tests begun and not yet over: a module torn down while one is, is torn down by a run inside it — held)

    def startTest(self, test):  # noqa: N802 — unittest's name
        """A test begun: said, so the bar names the one under way."""
        super().startTest(test)
        self.under_way += 1
        say(start=f"{type(test).__name__}.{getattr(test, '_testMethodName', '')}")

    def _ended(self, test, failed: bool = False, skipped: bool = False, text: str = "", why: str = "") -> None:
        subs = self.subs.pop(test.id(), [])   # (its subtests that failed: its failure too, each said before its own)
        self.said.add(test.id())
        # (a subtest skipped — unittest says each as a skip of its own, and its test as nothing: stopTest says that
        # one — is a part of its test, said by its test's name with its own after it, and marked: the test is counted
        # once, as what it came to, and what its part was missing is still told)
        whole = getattr(test, "test_case", None) if hasattr(test, "_subDescription") else None   # (unittest's own subtest: its test, and what it's called)
        named = whole if whole is not None else test
        name = f"{type(named).__name__}.{getattr(named, '_testMethodName', '')}"
        if whole is not None:
            name = f"{name} {test._subDescription()}".rstrip()
        say(done=name, id=test.id(), failed=failed or bool(subs), skipped=skipped,
            text="\n".join([*subs, text]).rstrip("\n") if subs else text, missing=_missing(why), **({"why": why} if why else {}),
            **({"part": True} if whole is not None else {}))

    def addSubTest(self, test, subtest, err):  # noqa: N802 — unittest's name
        """A subtest ended: one that failed is kept (unittest's own account of it, under the subtest's name) for its
        test's end — to unittest it's a failure of its own, and the test then gets no result at all (stopTest)."""
        super().addSubTest(test, subtest, err)
        if err is not None:
            held = self.failures if err[0] is not None and issubclass(err[0], test.failureException) else self.errors
            self.subs.setdefault(test.id(), []).append(f"{subtest}\n{held[-1][1]}")

    def stopTest(self, test):  # noqa: N802 — unittest's name
        """A test over: one unittest gave no result of its own (a subtest of it failed) said now, failed by them — so
        it's counted, and a failure inside a subtest is never a test that passed (Dionysus's tests/run.py, where this
        was first)."""
        super().stopTest(test)
        self.under_way = max(0, self.under_way - 1)
        if test.id() not in self.said:
            self._ended(test)

    def addSuccess(self, test):  # noqa: N802 — unittest's name
        """A test passed: said."""
        super().addSuccess(test)
        self._ended(test)

    def addFailure(self, test, err):  # noqa: N802 — unittest's name
        """A test failed: said with its traceback."""
        super().addFailure(test, err)
        self._ended(test, failed=True, text=self.failures[-1][1])

    def addError(self, test, err):  # noqa: N802 — unittest's name
        """A test errored: said as a failure, with its traceback."""
        super().addError(test, err)
        self._ended(test, failed=True, text=self.errors[-1][1])

    def addSkip(self, test, reason):  # noqa: N802 — unittest's name
        """A test skipped: said."""
        super().addSkip(test, reason)
        self._ended(test, skipped=True, why=reason)

    def addExpectedFailure(self, test, err):  # noqa: N802 — unittest's name
        """A test expected to fail that did: said as a pass."""
        super().addExpectedFailure(test, err)
        self._ended(test)

    def addUnexpectedSuccess(self, test):  # noqa: N802 — unittest's name
        """A test expected to fail that passed: said as a failure."""
        super().addUnexpectedSuccess(test)
        self._ended(test, failed=True, text="unexpected success")


def _flat(suite):
    """Each test of a suite, in its order (unittest's suites hold suites)."""
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from _flat(t)
        else:
            yield t


class _Taken(unittest.TestSuite):
    """A worker's tests, each group's as it takes it from the run's queue: run as one suite, so unittest's own
    setUpClass and setUpModule, and their tearDowns, go as they do in any run."""

    _cleanup = False   # (nothing held in a list to let go of: the tests come from the queue)

    def __init__(self, by: dict[str, list], q: Queue) -> None:
        super().__init__()
        self.by, self.q = by, q

    def __iter__(self):
        while (g := self.q.take()) is not None:
            t0 = time.monotonic()
            _borrowing(type(self.by[g][0]) if self.by[g] else None)
            yield from self.by[g]
            self.q.spent(g, time.monotonic() - t0)

    def countTestCases(self) -> int:  # noqa: N802 — unittest's name
        """Every test of the suite (none taken from the queue to count them)."""
        return sum(len(ts) for ts in self.by.values())

    # (a worker's classes come from the queue in no order of their modules, so it can go from one module to another and
    # back: each module set up once, the first time one of its tests comes, and every one torn down at the end, the last
    # set up first, as a run of one module after another would — not torn down each time the worker moves on, which
    # took a module's temporary folder away from its classes still to come)
    def _handleModuleFixture(self, test, result) -> None:  # noqa: N802 — unittest's name
        name = type(test).__module__
        up = self.__dict__.setdefault("_up", {})   # module -> its setUpModule failed
        if name not in up:
            result._moduleSetUpFailed = False
            result._previousTestClass = None   # (unittest's own then sets it up, with nothing to tear down first)
            self.__dict__["_setting"] = True
            try:
                super()._handleModuleFixture(test, result)  # type: ignore[misc]  # (unittest's own)
            finally:
                self.__dict__["_setting"] = False
            up[name] = bool(result._moduleSetUpFailed)
        result._moduleSetUpFailed = up[name]

    def _handleModuleTearDown(self, result) -> None:  # noqa: N802 — unittest's name
        if self.__dict__.get("_setting"):   # (unittest's own, as it sets a module up: nothing torn down then)
            return
        up = self.__dict__.get("_up", {})
        for name in reversed(list(up)):
            if up[name] or name not in sys.modules:
                continue
            down = getattr(sys.modules[name], "tearDownModule", None)
            if down is None:
                continue
            try:
                down()
            except Exception as e:  # noqa: BLE001 — said as unittest says it
                self._createClassOrModuleLevelException(result, e, "tearDownModule", name)  # type: ignore[attr-defined]  # (unittest's own way of saying it)
        try:
            unittest.case.doModuleCleanups()
        except Exception as e:  # noqa: BLE001 — said as unittest says it
            self._createClassOrModuleLevelException(result, e, "tearDownModule", next(reversed(list(up)), ""))  # type: ignore[attr-defined]
        up.clear()


def held(names: list[str], result: FeedResult):
    """The run's modules (``names``) held to the run ``result`` is: each set up once (setUpModule), and torn down
    (tearDownModule, and unittest's module cleanups) only by the run itself — never by a run a test makes inside it
    (unittest.TextTestRunner().run(…) of one of its own classes, in its own process: unittest tears that class's module
    down as the inner run ends, and every test of the module still to come in this worker lost its temporary folder and
    its fake servers). Undone as the context ends."""
    import contextlib
    stack = contextlib.ExitStack()
    up: set[str] = set()   # (the modules set up, by the run or a run inside it)

    def setting(name: str, up_fn):
        def setUpModule():
            if name not in up:
                up_fn()
                up.add(name)
        return setUpModule

    def tearing(name: str, down_fn):
        def tearDownModule():
            if result.under_way:   # (a run inside one of the run's tests: the module is still the run's)
                return
            up.discard(name)
            if down_fn is not None:
                down_fn()
        return tearDownModule
    cleanups = unittest.case.doModuleCleanups

    def doModuleCleanups():  # noqa: N802 — unittest's name
        if not result.under_way:   # (as tearDownModule: a run inside a test leaves the run's module cleanups be)
            cleanups()
    for name in names:
        mod = sys.modules.get(name)
        if mod is None or getattr(getattr(mod, "tearDownModule", None), "held", False):   # (a run inside a run of callboard's: the outer one holds it)
            continue
        up_fn, down_fn = getattr(mod, "setUpModule", None), getattr(mod, "tearDownModule", None)
        if callable(up_fn):
            stack.enter_context(_swapped(mod, "setUpModule", setting(name, up_fn)))
        if callable(down_fn) or callable(up_fn):
            fn = tearing(name, down_fn if callable(down_fn) else None)
            fn.held = True  # type: ignore[attr-defined]
            stack.enter_context(_swapped(mod, "tearDownModule", fn))
    stack.enter_context(_swapped(unittest.case, "doModuleCleanups", doModuleCleanups))
    return stack


_NONE = object()


def _swapped(owner, name: str, value):
    """``owner``'s ``name`` set to ``value`` until the context ends, then as it was (none, where it had none)."""
    import contextlib

    @contextlib.contextmanager
    def swap():
        was = owner.__dict__.get(name, _NONE) if hasattr(owner, "__dict__") else getattr(owner, name, _NONE)
        setattr(owner, name, value)
        try:
            yield
        finally:
            if was is _NONE:
                delattr(owner, name)
            else:
                setattr(owner, name, was)
    return swap()


@contextlib.contextmanager
def compiled_kept() -> Generator[None]:
    """While the test modules are loaded: where the run's Python writes no bytecode (the board's blocks: nothing put in
    the project), what it compiles of them is kept in callboard's own cache instead (PYC_VAR, sys.pycache_prefix) and
    read from there the next time — a big test file isn't compiled again by every worker of every run. Only for the
    loading: the tests themselves run as the run's Python was started, and nothing is written in the project."""
    where = _PYC
    if not where or not sys.dont_write_bytecode or sys.pycache_prefix is not None:
        yield
        return
    sys.pycache_prefix, sys.dont_write_bytecode = where, False
    try:
        yield
    finally:
        sys.pycache_prefix, sys.dont_write_bytecode = None, True


def named(start: str, names: list[str]) -> unittest.TestSuite:
    """The tests ``names`` say, each as a failure names it (test_a.Class.test_it, from the folder discovery starts in:
    a test alone, a class, a module), as python -m unittest <name> finds them with that folder on the path."""
    top = os.path.abspath(start)
    if top not in sys.path:
        sys.path.insert(0, top)   # (as discovery puts it there: the names are read from it)
    return unittest.defaultTestLoader.loadTestsFromNames(names)


def run_unittest(start: str, args: list[str] | None = None) -> int:
    """unittest's discovery from ``start`` (tests/), run with the result that says each test as it ends. ``args``: what
    the run named — one folder: discovery starts there instead; else tests by name (``named``), run alone: a failed
    test again, without the rest of the suite."""
    args = [a for a in args or [] if a]
    if len(args) == 1 and os.path.isdir(args[0]):
        start, args = args[0], []
    import warnings
    shown = warnings.showwarning

    def showwarning(*args, **kwargs):
        message, category, filename, lineno = (*args, *(kwargs.get(k) for k in ("message", "category", "filename", "lineno")[len(args):]))[:4]
        say(warned=1, text=_warning(category, message, filename, lineno))
        shown(*args, **kwargs)
    warnings.showwarning = showwarning
    if args:
        try:
            with compiled_kept():
                suite = named(start, args)
        except (ImportError, AttributeError, ValueError, TypeError) as e:   # (no such test: said, nothing run)
            print(f"no test named as asked ({' '.join(args)}): {e}")
            return 2
        broken = [t for t in _flat(suite) if type(t).__name__ == "_FailedTest"]   # (unittest's own stand-in for a name it couldn't load)
        if broken:
            print(f"no test named {getattr(broken[0], '_testMethodName', '') or ' '.join(args)}: nothing run")
            return 2
    else:
        with compiled_kept():
            suite = unittest.defaultTestLoader.discover(start)   # (as python -m unittest discover -s <start> finds them)
    if _LEFT_OUT:   # (--exclude: those classes' tests out of the suite, the rest in the order they were found)
        suite = unittest.TestSuite(t for t in _flat(suite) if type(t).__name__ not in _LEFT_OUT)
    if _ONLY:   # (--only: those classes' tests alone)
        suite = unittest.TestSuite(t for t in _flat(suite) if type(t).__name__ in _ONLY)
    modules = list(dict.fromkeys(type(t).__module__ for t in _flat(suite)))   # (the run's, before a worker's queue takes them as it goes)
    if _QUEUE:   # (a worker of several: the groups it takes from the run's queue, as it takes them)
        by = groups(list(_flat(suite)))
        q = queue(list(by), {g for g, ts in by.items() if _alone(type(ts[0]))}, {g: len(ts) for g, ts in by.items()})
        if q is not None:
            suite = _Taken(by, q)
    say(runner=f"unittest {sys.version.split()[0]}")
    say(total=suite.countTestCases() if _counts() else 0)   # (a worker of several: the first says the whole suite's)
    got = FeedResult()   # (nothing printed: unittests.py says each failure, from what this result says of it)
    with held(modules, got):   # (its modules torn down by this run alone: never by a run one of its tests makes inside it)
        suite.run(got)
    return 0 if got.wasSuccessful() else 1
