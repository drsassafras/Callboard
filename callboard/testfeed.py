"""What a run of tests tells callboard/unittests.py as it goes, from inside the runner's own process: a pytest plugin
(``-p callboard.testfeed``) and, for a project without pytest, unittest's runner with a result that says the same.

Each event is one JSON line on the file descriptor CALLBOARD_TESTS_FD names: {"total": n} once the tests are found,
{"done": name, "failed": bool, "skipped": bool, "text": "…", "missing": "…"} as each one ends (``text``: a failure as the
runner prints it; ``missing``: for a test skipped as missing what it needs, callboard/needs.py's, "pytest (package)"), {"warned": n} for the warnings the run prints, {"runner": "pytest 9.0.1"} once. unittests.py draws the bar from
them and says the result: nothing here draws or decides anything.
"""

import json
import os
import sys
import time
import unittest

# (taken as the runner starts, before a test module is imported, and out of the environment: a suite that clears
# callboard's variables for its tests, as callboard's own does, still reports; a test that starts a runner of its own
# doesn't report into this one)
_FD = os.environ.pop("CALLBOARD_TESTS_FD", "")
_OUT = None
# (a run of several workers: the folder their queue is kept in, callboard/unittests.py's, this worker's number, and the
# file of how long each group took last time; taken as the FD is, so a runner a test starts runs its whole suite)
_QUEUE = os.environ.pop("CALLBOARD_TESTS_QUEUE", "")
_WORKER = os.environ.pop("CALLBOARD_TESTS_WORKER", "")
_TOOK = os.environ.pop("CALLBOARD_TESTS_TOOK", "")


def order(keys: list[str], alone: set[str] | frozenset[str] = frozenset(), took: dict | None = None,
          sizes: dict[str, int] | None = None) -> list[str]:
    """The suite's groups (in the order they're first found) in the order the workers take them: a group in ``alone``
    first (a class that says ``own_worker``, and why: the page checks, minutes of one run), then the longest the last
    run took first (``took``: seconds a group; one not timed yet, half a second a test it has: ``sizes``), the rest as
    the suite has them. The longest first, so none is left to run on its own at the end while the other workers wait."""
    groups = list(dict.fromkeys(keys))
    took, sizes = took or {}, sizes or {}

    def secs(g: str) -> float:
        try:
            return float(took[g]) if g in took else 0.5 * sizes.get(g, 0)
        except (TypeError, ValueError):
            return 0.0
    return [g for g in groups if g in alone] + sorted((g for g in groups if g not in alone), key=lambda g: -secs(g))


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

    def take(self) -> str | None:
        """The next group no worker has taken, now this one's; None once every one is taken."""
        import hashlib
        while self.at < len(self.groups):
            g = self.groups[self.at]
            self.at += 1
            try:
                os.close(os.open(os.path.join(self.folder, hashlib.sha1(g.encode(), usedforsecurity=False).hexdigest()), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            except FileExistsError:
                continue
            except OSError:   # (the folder gone: the run's over)
                return None
            say(group=g)   # (the runner's to say, should this worker end part way through it)
            return g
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
    return Queue(_QUEUE, order(keys, alone, took if isinstance(took, dict) else {}, sizes), _WORKER or "0")


def _counts() -> bool:
    """Whether this worker says the suite's total: the only one or the first of several (each finds the whole suite)."""
    return _WORKER in ("", "0")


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

    def startTest(self, test):  # noqa: N802 — unittest's name
        """A test begun: said, so the bar names the one under way."""
        super().startTest(test)
        say(start=f"{type(test).__name__}.{getattr(test, '_testMethodName', '')}")

    def _ended(self, test, failed: bool = False, skipped: bool = False, text: str = "", why: str = "") -> None:
        say(done=f"{type(test).__name__}.{getattr(test, '_testMethodName', '')}", id=test.id(), failed=failed, skipped=skipped, text=text,
            missing=_missing(why), **({"why": why} if why else {}))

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


def run_unittest(start: str) -> int:
    """unittest's discovery from ``start`` (tests/), run with the result that says each test as it ends."""
    import warnings
    shown = warnings.showwarning

    def showwarning(*args, **kwargs):
        message, category, filename, lineno = (*args, *(kwargs.get(k) for k in ("message", "category", "filename", "lineno")[len(args):]))[:4]
        say(warned=1, text=_warning(category, message, filename, lineno))
        shown(*args, **kwargs)
    warnings.showwarning = showwarning
    suite = unittest.defaultTestLoader.discover(start)   # (as python -m unittest discover -s <start> finds them)
    if _QUEUE:   # (a worker of several: the groups it takes from the run's queue, as it takes them)
        by = groups(list(_flat(suite)))
        q = queue(list(by), {g for g, ts in by.items() if _alone(type(ts[0]))}, {g: len(ts) for g, ts in by.items()})
        if q is not None:
            suite = _Taken(by, q)
    say(runner=f"unittest {sys.version.split()[0]}")
    say(total=suite.countTestCases() if _counts() else 0)   # (a worker of several: the first says the whole suite's)
    got = FeedResult()   # (nothing printed: unittests.py says each failure, from what this result says of it)
    suite.run(got)
    return 0 if got.wasSuccessful() else 1
