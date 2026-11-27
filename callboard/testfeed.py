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
import unittest

# (taken as the runner starts, before a test module is imported, and out of the environment: a suite that clears
# callboard's variables for its tests, as callboard's own does, still reports; a test that starts a runner of its own
# doesn't report into this one)
_FD = os.environ.pop("CALLBOARD_TESTS_FD", "")
_OUT = None
# (a worker's share of the suite, "k/N", callboard/unittests.py's: the test classes — or, for pytest's tests outside a
# class, the modules — whose place in the suite's order is k counting by N; taken as the FD is, so a runner a test starts
# runs its whole suite)
_SHARD = os.environ.pop("CALLBOARD_TESTS_SHARD", "")


def shard() -> tuple[int, int]:
    """This worker's share: (k, N); (0, 1) when it runs the whole suite."""
    try:
        k, n = (int(x) for x in _SHARD.split("/"))
        return (k, n) if 0 <= k < n else (0, 1)
    except ValueError:
        return 0, 1


def share(keys: list[str], alone: set[str] | frozenset[str] = frozenset()) -> set[str]:
    """Of the suite's groups (each test's class, in the order they're first found), the ones this worker runs: the k-th
    of every N. Every group whole on one worker, so a class's setUpClass and its tests stay together. A group in
    ``alone`` (a class that says ``own_worker``, and why: the page checks, minutes of one run) has a worker of its own,
    the first ones, and the rest share the others: it starts as the run does and runs beside everything else, never
    after the share of the suite it would have been dealt (always one worker left for the rest)."""
    k, n = shard()
    order = list(dict.fromkeys(keys))
    own = [g for g in order if g in alone][:n - 1]
    if k < len(own):
        return {own[k]}
    rest = [g for g in order if g not in own]
    return {g for i, g in enumerate(rest) if i % (n - len(own)) == k - len(own)}


def _alone(cls: object) -> bool:
    """Whether a test class asks for a worker of its own: its ``own_worker`` says why."""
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
    say(total=len(session.items))


def pytest_collection_modifyitems(session, config, items) -> None:
    """pytest's hook: on a worker of several, only its share of the tests kept (the rest deselected, as -k does)."""
    if shard()[1] == 1:
        return
    group = [it.nodeid.split("::")[0] + ("::" + it.nodeid.split("::")[1] if it.nodeid.count("::") > 1 else "") for it in items]
    mine = share(group, {g for it, g in zip(items, group, strict=True) if _alone(getattr(it, "cls", None))})
    keep = [it for it, g in zip(items, group, strict=True) if g in mine]
    gone = [it for it, g in zip(items, group, strict=True) if g not in mine]
    items[:] = keep
    if gone:
        config.hook.pytest_deselected(items=gone)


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
    """unittest's result that says each test as it ends, as pytest's hooks do."""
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
    if shard()[1] > 1:   # (a worker of several: its share of the classes, in the suite's order)
        tests = list(_flat(suite))
        group = [f"{type(t).__module__}.{type(t).__qualname__}" for t in tests]
        mine = share(group, {g for t, g in zip(tests, group, strict=True) if _alone(type(t))})
        suite = unittest.TestSuite([t for t, g in zip(tests, group, strict=True) if g in mine])
    say(runner=f"unittest {sys.version.split()[0]}")
    say(total=suite.countTestCases())
    got = FeedResult()   # (nothing printed: unittests.py says each failure, from what this result says of it)
    suite.run(got)
    return 0 if got.wasSuccessful() else 1
