#!/usr/bin/env python3
"""callboard's own tests: the board, the rules (callboard.toml), the gates, the check tools' shared code, Coverage and the UI.

Run from the checkout: ``python3 -m unittest discover -s tests`` (callboard.toml's Unit Tests block). They need
Python 3.15 and git, nothing from PyPI. Each works in a project of its own made in a temp folder; none reads another
project. (They were in Plex Cache's suite until callboard became its own project; Plex Cache keeps the tests of its own
dev tools on callboard.)
"""

import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
from typing import Any, cast
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (this checkout: the project these tests check)
sys.path.insert(0, ROOT)
os.environ["CALLBOARD_HOME"] = ROOT
# The board's context is the run's, not the tests': each test sets what it means callboard to have told it (a run of
# these tests on callboard's own board, or by its gate, would otherwise feed the board from inside a test).
for _k in [k for k in os.environ if (k.startswith("CALLBOARD_") and k != "CALLBOARD_HOME") or k.startswith("PLEXCACHE_")]:
    del os.environ[_k]
CALLBOARD = ROOT   # (the install under test: bin/callboard, and its Python in callboard/)
DEVLIB = os.path.join(CALLBOARD, "callboard")

# The tests' temp folder, reached through a symlink on every system, as a Mac's own is (/var is /private/var): a path
# said as given where one as it really is was meant (or the other way round) fails here, on Linux and GitHub too, and
# not only on a Mac. Every temp folder the tests make (tempfile's, and a program's TMPDIR) is in it.
_TMP_BASE = tempfile.mkdtemp(prefix="callboard-test-")
os.mkdir(os.path.join(_TMP_BASE, "real"))
os.symlink(os.path.join(_TMP_BASE, "real"), os.path.join(_TMP_BASE, "link"))
TMP = os.path.join(_TMP_BASE, "link")
tempfile.tempdir = TMP
os.environ["TMPDIR"] = TMP


def tearDownModule():
    shutil.rmtree(_TMP_BASE, ignore_errors=True)


def some[T](x: T | None) -> T:
    """What the code may give as None, here known not to be: said so (the type check holds the test to it)."""
    assert x is not None
    return x


def _read(path, *args, **kw):
    """A file's content, the file closed again."""
    with open(path, *args, **kw) as fh:
        return fh.read()


def wait_for(cond, timeout=10.0, step=0.05):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(step)
    return False


def _toml(project: str, **cmds: str) -> str:
    """A callboard.toml for a test project: each integration given (unit, future, dhtml, types, build, coverage, audit, i18n,
    release, upkeep, style) with its command, and the rules callboard/starter.toml gives it; the rest left out. The path."""
    import tomllib

    from callboard import policy
    with open(os.path.join(DEVLIB, "starter.toml"), "rb") as fh:
        data = tomllib.load(fh)
    unknown = set(cmds) - set(data["integrations"])
    assert not unknown, f"not integrations of callboard/starter.toml: {unknown}"
    data["integrations"] = {i: {k: v for k, v in spec.items() if k != "needs"} | {"cmd": cmds[i]} for i, spec in data["integrations"].items() if i in cmds}
    for k in list(data):
        if k not in ("config", "branches", "tags", "phases", "roles", "github", "gates", "integrations") and k not in cmds:
            del data[k]
    path = os.path.join(project, "callboard.toml")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(policy.dumps(data))
    return path

def _policy_env(role: str = "development", diff: bool = False, gate: str = "", base: str = "", **more: str) -> dict[str, str]:
    """The context callboard gives each check (callboard/policy.py), for a test that runs a tool as the board would: that role's
    rules, whatever branch this checkout is on."""
    return {"CALLBOARD_CONFIG": os.path.join(ROOT, "callboard.toml"), "CALLBOARD_CODE": "local", "CALLBOARD_BRANCH": "dev",
            "CALLBOARD_ROLE": role, "CALLBOARD_PHASE": "", "CALLBOARD_TAG": "", "CALLBOARD_DIFF": "1" if diff else "0",
            "CALLBOARD_GATE": gate, "CALLBOARD_BASE": base, **more}


class BoardTests(unittest.TestCase):
    """callboard's board (callboard/board.py, plan.py, progress.py): the sections run at once, drawn as they go, the result line every tool says, and bin/callboard's own steps and settings."""

    def test_callboard_stays_executable(self):
        """The installed callboard (bin/callboard in its own project) is run as `callboard`, so it must be executable, and
        where that install is a git checkout that tracks it, git must record it executable (100755). An editor or tool
        that rewrites the file can drop the bit, and a commit then makes every checkout say 'permission denied'."""
        import subprocess
        self.assertTrue(os.access(os.path.join(CALLBOARD, "bin", "callboard"), os.X_OK),
                        "bin/callboard lost its executable bit: run `chmod +x bin/callboard` in the callboard project")
        if not (os.path.isdir(os.path.join(CALLBOARD, ".git")) and shutil.which("git")):
            self.skipTest("the callboard install is a copy, not a checkout, or no git here: no git record to read")
        listed = subprocess.run(["git", "-C", CALLBOARD, "ls-files", "-s", "--", "bin/callboard"],
                                capture_output=True, text=True, check=True).stdout.split()
        if not listed:
            self.skipTest("bin/callboard isn't committed in the callboard project yet: no git record to read")
        self.assertEqual(listed[0], "100755", "git records bin/callboard as not executable: run `chmod +x bin/callboard` and commit")

    def test_a_bar_goes_to_the_board_and_is_drawn_there_with_the_same_code(self):
        """PLEXCACHE_PROGRESS=feed: callboard/progress.py's bar sends each change as a line the board reads (FEED, then JSON)
        instead of drawing it; the board puts that into a bar of its own and draws it with the same code — the line a
        terminal would have had, the seconds of a step under way counted there."""
        import io

        from callboard.progress import FEED, Progress, feeding, record
        out = io.StringIO()
        bar = Progress(3, stream=out, feed=True, bar="tests")
        self.assertFalse(bar.tty)
        bar.draw("A.test_1")
        bar.draw("A.test_2", bad=1)
        bar.show("looking up ffmpeg", ticking=True)
        bar.at(5, 9, "step 5 of 9")
        recs = [some(record(line)) for line in out.getvalue().split("\n")[:-1]]   # (not splitlines: it splits at FEED too)
        self.assertNotIn(None, recs)
        self.assertEqual([(r["bar"], r["done"], r["total"], r["bad"]) for r in recs], [("tests", 1, 3, 0), ("tests", 2, 3, 1), ("tests", 2, 3, 1), ("tests", 5, 9, 1)])
        assert recs is not None
        self.assertEqual((some(recs[2])["label"], some(recs[2])["ticking"], some(recs[3])["ticking"]), ("looking up ffmpeg", True, False))
        self.assertIsNone(record("    2 tests passed"))
        self.assertIsNone(record(FEED + "not a record"))
        with mock.patch.dict(os.environ, {"PLEXCACHE_PROGRESS": "feed"}):
            self.assertTrue(feeding())
            self.assertTrue(Progress(1, stream=io.StringIO()).feed)
        # the board's side: the same line a terminal would have drawn
        board = Progress(0, tty=True, feed=False)
        board.apply(some(recs[1]))
        term = io.StringIO()
        drawn = Progress(3, tty=True, stream=term)
        drawn.draw("A.test_1")
        drawn.draw("A.test_2", bad=1)
        with mock.patch.dict(os.environ, {"COLUMNS": "80"}):
            self.assertEqual(term.getvalue().split("\r\033[K")[-1], board.render(80))
        board.apply(some(recs[2]))
        self.assertIsNotNone(board.since)
        self.assertIn("looking up ffmpeg  (0 s)", re.sub(r"\033\[[0-9;]*m", "", board.render(100)))
        self.assertLess(len(re.sub(r"\033\[[0-9;]*m", "", Progress(3, tty=True).render(40))), 40)

    def test_the_bar_names_the_test_under_way(self):
        """The bar's label: the test running now, its seconds counting from when it started — on the board too (the
        record says how long it's been going), whichever of the workers' tests it is."""
        import io

        from callboard.progress import Progress, record
        out = io.StringIO()
        bar = Progress(4, stream=out, feed=True)
        bar.show("A.test_slow", ticking=True, since=time.time() - 30)
        rec = record(out.getvalue().split("\n")[-2])
        assert rec is not None
        self.assertEqual((rec["label"], rec["ticking"]), ("A.test_slow", True))
        assert rec is not None
        self.assertGreaterEqual(rec["age"], 30)
        board = Progress(0, tty=True, feed=False)
        board.apply(rec)
        self.assertIn("A.test_slow  (30 s)", re.sub(r"\033\[[0-9;]*m", "", board.render(80)))

    def test_the_board_lists_every_issue_under_it(self):
        """Under the board, at the end: its Issues — each section's errors, warnings and notices, as it sent them
        (callboard/progress.issue), a fix on a line of its own; a section that failed or warned and sent none, its result as
        one; nothing at all when there are none."""
        import subprocess
        folder = tempfile.mkdtemp(dir=TMP)
        issue = lambda level, text, fix="": "printf '%s\\n' " + shlex.quote("\x1e" + json.dumps({"issue": {"level": level, "text": text, "fix": fix}}))
        plan = [{"id": "deps", "title": "Dependencies", "cmd": f"echo current; {issue('warning', 'stylelint 17.16.0 → 18.0.0 (major)', 'npm i x@18')}; {issue('notice', 'moved Node')}", "upkeep": True},
                {"id": "bad", "title": "Current Tests", "cmd": "echo 3/550 tests failed; exit 1"},
                {"id": "fine", "title": "Python Validation", "cmd": "echo 0 errors"}]
        with open(os.path.join(folder, "plan.json"), "w", encoding="utf-8") as fh:
            json.dump(plan, fh)
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "board.py"), os.path.join(folder, "plan.json"), os.path.join(folder, "res")],
                             capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        issues = got.stdout[got.stdout.index("  Issues: "):]
        self.assertEqual(issues, "  Issues: 1 error · 1 warning · 1 notice\n"
                                 "    Dependencies\n      warning  stylelint 17.16.0 → 18.0.0 (major)\n               npm i x@18\n      notice   moved Node\n"
                                 "    Current Tests\n      error    3/550 tests failed\n")
        with open(os.path.join(folder, "plan.json"), "w", encoding="utf-8") as fh:
            json.dump([plan[2]], fh)
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "board.py"), os.path.join(folder, "plan.json"), os.path.join(folder, "res")],
                             capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        self.assertNotIn("Issues", got.stdout)   # (none: nothing said)

    def test_nothing_is_written_under_the_board_on_a_terminal(self):
        """On a terminal, everything the board says (what a section printed, its Issues) goes above it, through Board.above:
        the board is the last thing on the screen, nothing printed under it."""
        import pty
        import re
        import subprocess

        from callboard import board
        folder = tempfile.mkdtemp(dir=TMP)
        plan = [{"id": "bad", "title": "Current Tests", "cmd": "echo boom; echo 3/550 tests failed; exit 1"},
                {"id": "fine", "title": "Python Validation", "cmd": "echo 0 errors"}]
        with open(os.path.join(folder, "plan.json"), "w", encoding="utf-8") as fh:
            json.dump(plan, fh)
        main, sub = pty.openpty()
        proc = subprocess.Popen([sys.executable, os.path.join(DEVLIB, "board.py"), os.path.join(folder, "plan.json"), os.path.join(folder, "res")],
                                stdout=sub, stderr=sub, stdin=subprocess.DEVNULL, env={**os.environ, "COLUMNS": "100", "LINES": "40"})
        os.close(sub)
        got = b""
        while True:
            try:
                chunk = os.read(main, 65536)
            except OSError:   # (the board done: the terminal closed)
                break
            if not chunk:
                break
            got += chunk
        os.close(main)
        self.assertEqual(proc.wait(timeout=60), 0)
        text = got.decode("utf-8", "replace")
        last = text.rindex("Python Validation")                             # (the last frame's last block)
        self.assertLess(text.rindex("Issues: "), last)                     # (the Issues above it)
        self.assertLess(text.rindex("boom"), last)                          # (what the failed section printed too)
        tail = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text[last:])        # (after it: its own lines, then only the cursor)
        self.assertNotIn("Issues", tail)
        self.assertLessEqual(len([line for line in tail.split("\n") if line.strip()]), board.ROWS, tail)

    def test_the_board_runs_its_sections_at_once(self):
        """callboard/board.py starts every section at once (two that each take a second take a second together); one that waits
        on another ("after") starts when that has passed, and isn't run when it didn't; one stopped with another
        ("stop_with": the future tests with the current ones) is stopped when that fails; an exit code that means "couldn't
        be set up" is not run, not failed; the dependencies' section ("upkeep") looks, then runs again once the checks are
        done ("then"), its colour from that run's first line. What a failed section printed comes after the board; the
        results say how each went, for callboard."""
        import subprocess
        folder = tempfile.mkdtemp(dir=TMP)
        plan = [{"id": "slow1", "title": "One", "cmd": "sleep 1; echo one done"},
                {"id": "slow2", "title": "Two", "cmd": "sleep 1; echo two done"},
                {"id": "bad", "title": "Bad", "cmd": "echo the reason it failed; echo 1 thing failed; exit 1"},
                {"id": "gone", "title": "Gone", "cmd": "sleep 30", "stop_with": ["bad"]},
                {"id": "next", "title": "Next", "cmd": "echo after one", "after": ["slow1"]},
                {"id": "never", "title": "Never", "cmd": "echo ran", "after": ["bad"]},
                {"id": "unset", "title": "Unset", "cmd": "echo download failed; exit 3", "not_run_rc": 3},
                {"id": "deps", "title": "Dependencies", "cmd": "echo current; echo looked: $CALLBOARD_PHASE", "env": {"CALLBOARD_PHASE": "look"}, "upkeep": True,
                 "then": {"cmd": "echo behind; echo moved", "after": ["slow1", "slow2", "bad", "gone"]}}]
        with open(os.path.join(folder, "plan.json"), "w", encoding="utf-8") as fh:
            json.dump(plan, fh)
        results = os.path.join(folder, "results")
        started = time.time()
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "board.py"), os.path.join(folder, "plan.json"), results],
                             capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        took = time.time() - started
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertLess(took, 8)   # (not the 2 s of the two one after the other plus the 30 s of the one stopped)
        res = dict(line.split("=", 1) for line in _read(results, encoding="utf-8").splitlines())
        self.assertEqual({k: res[k] for k in ("slow1", "slow2", "bad", "gone", "next", "never", "unset", "deps", "aborted")},
                         {"slow1": "pass", "slow2": "pass", "bad": "fail", "gone": "skipped", "next": "pass", "never": "skipped",
                          "unset": "notrun", "deps": "warn", "aborted": "0"})
        self.assertEqual((res["bad_rc"], res["deps_first"], res["slow1_last"], res["bad_last"]), ("1", "behind", "one done", "1 thing failed"))
        self.assertEqual(_read(res["deps_log"], encoding="utf-8"), "behind\nmoved\n")   # (the box: the second run's)
        self.assertIn("looked: look", _read(os.path.join(folder, "logs", "deps.log"), encoding="utf-8"))
        self.assertIn("\nthe reason it failed\n", got.stdout)   # (what it printed, just that: whose it is, its block says)
        self.assertNotIn("\n1 thing failed\n", got.stdout)   # (its last line: in its block, not said again)
        self.assertIn("Never: NOT RUN: BAD DIDN'T PASS", got.stdout)
        self.assertIn("Gone: STOPPED: BAD FAILED", got.stdout)
        self.assertNotIn("\none done\n", got.stdout)   # (only a failed section's output is printed)

    def test_the_board_stops_what_waits_on_a_suite_at_its_first_failing_test(self):
        """A suite's first failing test (its bar's failure count above 0) is enough: what stops with it ("stop_with": the
        future tests) is stopped and what waits on it ("after": the copy with --tests-first) isn't run, there and then,
        each saying why; the suite itself runs to its end, so all its failures are still said."""
        import subprocess
        folder = tempfile.mkdtemp(dir=TMP)
        feed = r"""printf '\036{"bar": "tests", "done": 1, "total": 3, "bad": 1}\n'"""   # (its bar: 1 of 3 done, 1 failed)
        plan = [{"id": "current", "title": "Current Tests", "cmd": f"{feed}; sleep 2; echo the last failure; echo 1/3 tests failed; exit 1"},
                {"id": "future", "title": "Future Tests", "cmd": "sleep 30", "stop_with": ["current"]},
                {"id": "sync", "title": "Sync", "cmd": "echo copied", "after": ["current"]}]
        with open(os.path.join(folder, "plan.json"), "w", encoding="utf-8") as fh:
            json.dump(plan, fh)
        results = os.path.join(folder, "results")
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "board.py"), os.path.join(folder, "plan.json"), results],
                             capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        res = dict(line.split("=", 1) for line in _read(results, encoding="utf-8").splitlines())
        self.assertEqual({k: res[k] for k in ("current", "future", "sync")}, {"current": "fail", "future": "skipped", "sync": "skipped"})
        self.assertIn("Future Tests: STOPPED: CURRENT TESTS FAILING", got.stdout)   # (while it ran: not once it had ended)
        self.assertIn("Sync: NOT RUN: CURRENT TESTS FAILING", got.stdout)
        self.assertLess(got.stdout.index("Future Tests: STOPPED"), got.stdout.index("Current Tests: FAILED"))
        self.assertIn("\nthe last failure\n", got.stdout)   # (the suite ran on to its end: everything it said is there)

    def test_a_result_line_is_said_one_way_by_every_dev_tool(self):
        """callboard/progress.py's result line, which every dev tool's last line on the board is made with: facts joined with
        " · ", sentence case, no full stop; counts n/total; the count the bar shows left out on the board (part of it
        said without the total); versions short (a nightly's build stamp off, a git snapshot "snapshot")."""
        from callboard.progress import counted, counts, result, short_version, tally, tested
        self.assertEqual((counted(1, "test"), counted(550, "test"), counted(3, "test", of=550), counted(2, "dependency", "dependencies")),
                         ("1 test", "550 tests", "3/550 tests", "2 dependencies"))
        self.assertEqual(result("copied 2 files.", "", "restarted myapp"), "Copied 2 files · restarted myapp")
        self.assertEqual(result(tally(550, "test", "passed", feed=False), "Python 3.15.2"), "550 tests passed · Python 3.15.2")   # (off the board)
        self.assertEqual(result(tally(550, "test", "passed", feed=True), "Python 3.15.2"), "Python 3.15.2")                    # (the bar says 550/550)
        self.assertEqual(result(tally(3, "test", "failed", of=550, feed=True), "Python 3.15.2"), "3 failed · Python 3.15.2")
        self.assertEqual(result(tally(26, "dependency", "up to date", "dependencies", feed=True)), "")                           # (its header says it)
        # a run of tests: passed, failed, warnings and the total, always all four; on the board its bar says them, so
        # its result line doesn't (only passed or failed, with nothing else to say)
        self.assertEqual(counts(571, 571, 3, 2), "568 passed · 3 failed · 2 warnings · 571 total")
        self.assertEqual(counts(1, 3, 0, 1), "1 passed · 0 failed · 1 warning · 3 total")
        self.assertEqual(result(tested(571, 3, 2, feed=False), "Python 3.16.0a1"), "568 passed · 3 failed · 2 warnings · 571 total · Python 3.16.0a1")
        self.assertEqual(result(tested(571, 3, 2, feed=True), "Python 3.16.0a1"), "Python 3.16.0a1")
        self.assertEqual((result(tested(571, 3, 0, feed=True)), result(tested(571, 0, 0, feed=True))), ("", ""))   # (FAILED, PASSED: its header)
        self.assertEqual([short_version(v) for v in ("28.0.0-nightly202611022758c59105", "3.16.0a1", "24.0.0-rc.1", "1.2-dev-20261102-abc123",
                                                     "1.0+git.abc", "N-121234-g1a2b3c4d", "103.0")],
                         ["28.0.0-nightly", "3.16.0a1", "24.0.0-rc.1", "1.2-dev", "1.0", "snapshot", "103.0"])

    def test_a_two_step_section_waits_between_its_steps_and_ends_when_the_second_has_nothing_to_do(self):
        """A section of two steps ("then": the dependencies' look, then their pins moved once the checks pass): between
        them, WAITING: CHECKS (blue), no bar (none at work) and what its first step said; when the first says its second
        has nothing to do (callboard/progress.then(0)), it ends there, green, its second step never run."""
        from callboard import board
        from callboard.progress import FEED
        folder = tempfile.mkdtemp(dir=TMP)
        bar = FEED + json.dumps({"bar": "upkeep", "done": 26, "total": 26, "label": "looked up"})
        s = board.Section({"id": "upkeep", "title": "Dependencies", "cmd": "true", "upkeep": True,
                           "then": {"cmd": "echo moved", "after": ["current"]}}, folder)
        self.addCleanup(lambda s=s: s.out.close())
        s.state = "running"
        for line in ("behind", bar, FEED + json.dumps({"then": 2}), FEED + json.dumps({"said": "26/26 looked up · 2 to move once the checks pass"})):
            s.line(line)
        s.finished(0)
        drawn = [re.sub(r"\033\[[0-9;]*m", "", x) for x in s.lines(100)]
        self.assertEqual((s.state, s.phase), ("waiting", 1))
        self.assertIn("WAITING: CHECKS", drawn[0])
        self.assertEqual(drawn[1].strip(), "")   # (no full bar while it isn't working)
        self.assertIn("26/26 looked up · 2 to move once the checks pass", drawn[2])
        s = board.Section({"id": "upkeep", "title": "Dependencies", "cmd": "true", "upkeep": True,
                           "then": {"cmd": "echo moved", "after": ["current"]}}, folder)
        self.addCleanup(lambda s=s: s.out.close())
        s.state = "running"
        for line in ("current", bar, FEED + json.dumps({"then": 0}), FEED + json.dumps({"said": "26 dependencies up to date"})):
            s.line(line)
        s.finished(0)
        drawn = [re.sub(r"\033\[[0-9;]*m", "", x) for x in s.lines(100)]
        self.assertEqual((s.state, s.phase, s.first), ("pass", 0, "current"))
        self.assertIn("UP TO DATE", drawn[0])
        self.assertNotIn("ALL UP TO DATE", drawn[0])
        self.assertIn(" 26 / 26 ", drawn[1])
        self.assertIn("26 dependencies up to date", drawn[2])

    def test_a_section_is_blue_while_it_runs_then_green_orange_red_or_grey(self):
        """Each of the board's sections: a block of three lines from the start, so nothing moves as it fills in, all of it
        blue while it runs (or waits), then green (passed), orange (stopped with Enter, the dependencies behind), red
        (failed) or grey (for the record: not run, skipped, already in sync): a header, the bar its command moved last (callboard/progress.py's) and the last line it printed; no line wider
        than the board."""
        from callboard import board
        from callboard.progress import FEED
        folder = tempfile.mkdtemp(dir=TMP)

        def section(**spec):
            s = board.Section({"id": "x", "title": "Current Tests", "cmd": "true", **spec}, folder)
            self.addCleanup(lambda: s.out.close())   # (its log, open while it runs)
            return s
        s = section()
        self.assertEqual(len(s.lines(60)), board.ROWS)
        self.assertTrue(all(line.startswith((board.WAIT, board.BODY["waiting"])) for line in s.lines(60)))   # (blue: under way)
        s.state = "running"
        s.line(FEED + json.dumps({"bar": "tests", "done": 3, "total": 10, "bad": 0, "label": "A.test_" + "x" * 200, "ticking": False}))
        s.line("\033[32mlast line\033[0m " + "y" * 200)
        s.line(FEED + json.dumps({"bar": "build", "done": 2, "total": 7, "bad": 0, "label": "step 2", "ticking": False}))
        drawn = s.lines(80)
        self.assertEqual(len(drawn), board.ROWS)
        self.assertTrue(drawn[0].startswith(board.BLUE))
        plain = lambda line: re.sub(r"\033\[[0-9;]*m", "", line)
        self.assertIn(" 0 │ 0 │ 2 / 7 ", plain(drawn[1]))   # (the bar moved last; every bar's counts in one capsule, no space kept)
        s.line(FEED + json.dumps({"bar": "tests", "done": 3, "total": 10, "bad": 0, "label": "A.test_1", "ticking": False}))
        drawn = s.lines(80)
        self.assertIn(" 0 │ 0 │  3 / 10 ", plain(drawn[1]))   # (its fields as wide as the widest it's had: the total's)
        self.assertIn("    0 │    0 │    3 / 10   ", plain(s.lines(100, (4, 4))[1]))   # (on the board: the widest of every bar's)
        self.assertNotIn("last line", drawn[2])   # (while its bar runs, no stray line: the bar says how it goes)
        for line in drawn:
            self.assertLessEqual(len(re.sub(r"\033\[[0-9;]*m", "", line)), 80)
            self.assertTrue(line.startswith((board.BLUE, board.BODY["running"])))
        s.line(FEED + json.dumps({"said": "3 tests passed"}))
        self.assertIn("3 tests passed", s.lines(60)[2])   # (what the tool says of it: shown, running or not)
        for rc, spec, colour in ((0, {}, board.GOOD), (1, {}, board.BAD), (3, {"not_run_rc": 3}, board.GREY), (0, {"info": "in sync"}, board.GREY),
                                 (1, {"info": "can't connect"}, board.BAD)):
            s = section(**spec)
            s.state = "running"
            s.finished(rc)
            got = s.lines(60)
            self.assertTrue(got[0].startswith(colour) and all(line.startswith(colour.replace("[1;", "[")) for line in got[1:]), (rc, spec))
        s = section(warn={"rc": 1, "note": "looks waiting for your approval"})   # (a warning of its own: orange, its note)
        s.state = "running"
        s.finished(1)
        self.assertEqual((s.state, s.lines(60)[0].startswith(board.MEH)), ("warn", True))
        self.assertIn("LOOKS WAITING FOR YOUR APPROVAL", s.lines(60)[0])
        for first, colour, note in (("current", board.GOOD, "UP TO DATE"), ("behind", board.MEH, "NEW VERSIONS UPSTREAM"),
                                    ("cves", board.MEH, "UP TO DATE · CVES TO ACT ON"), ("unknown", board.GREY, "NOT CHECKED")):
            s = section(upkeep=True)
            s.state = "running"
            s.line(first)
            s.finished(0)
            self.assertTrue(s.lines(60)[0].startswith(colour), first)
            self.assertIn(note, s.lines(60)[0])   # (every one current but CVEs to act on: never "new versions upstream")
        # a run of tests: red from its first failure and orange from its first warning, while it runs; passed with
        # warnings, orange, its result a pass; the counts in their capsule (failed │ warnings │ passed / total)
        for bad, warned, colour in ((0, 0, board.BLUE), (1, 0, board.BAD), (0, 2, board.MEH), (1, 2, board.BAD)):
            s = section()
            s.state = "running"
            s.line(FEED + json.dumps({"bar": "tests", "done": 30, "total": 571, "bad": bad, "warned": warned, "tests": True, "label": "A.test_1"}))
            drawn = s.lines(100)
            self.assertTrue(drawn[0].startswith(colour), (bad, warned))
            self.assertIn(f" {bad} │ {warned} │ {30 - bad:>3} / 571 ", re.sub(r"\033\[[0-9;]*m", "", drawn[1]))
        s = section()
        s.state = "running"
        s.line(FEED + json.dumps({"bar": "tests", "done": 571, "total": 571, "bad": 0, "warned": 2, "tests": True, "label": "A.test_1"}))
        s.finished(0)
        self.assertEqual((s.state, s.lines(60)[0].startswith(board.MEH)), ("pass", True))   # (a pass, in orange)
        self.assertIn("PASSED · 2 WARNINGS", s.lines(60)[0])

    def test_a_section_that_only_tells(self):
        """A section with "tell" (the Translations and Release checks blocks between releases): its exit code means
        nothing is wrong, only how things stand — grey, its note in the header, its last line the detail. Exit 0 is
        still a pass, and any other code still a failure: the tool decides which, not the board."""
        from callboard import board
        folder = tempfile.mkdtemp(dir=TMP)
        for rc, state, header in ((3, "info", "IN PROGRESS"), (0, "pass", "PASSED"), (1, "fail", "FAILED")):
            with self.subTest(rc):
                s = board.Section({"id": "release", "title": "Release checks", "cmd": "true",
                                   "tell": {"rc": 3, "note": "in progress"}}, folder)
                self.addCleanup(s.out.close)
                s.line("4 of 7 ready · to go: version, translations, coverage")
                s.finished(rc)
                self.assertEqual(s.state, state)
                self.assertIn(header, s.lines(80)[0])
                if rc == 3:
                    self.assertTrue(s.lines(80)[0].startswith(board.COLOUR["info"]))   # (grey)
                    self.assertIn("4 of 7 ready", s.lines(80)[2])

    @unittest.skipUnless(shutil.which("rsync") and shutil.which("bash"), "no rsync here (callboard copies with it)")
    def test_callboard_copies_no_link_out_and_keeps_its_socket_private(self):
        """callboard's copy never puts a link that leads out of the copy on the NAS (one committed to /mnt/..., say, would
        be the running app's), and its SSH connection's socket is in a folder only you can open, not a name anyone could
        take first in the shared /tmp."""
        import stat
        import subprocess
        folder = tempfile.mkdtemp(dir=TMP)
        project, nas, fake = (os.path.join(folder, d) for d in ("project", "nas", "bin"))
        for d in (os.path.join(project, "app"), nas, fake):
            os.makedirs(d)
        with open(os.path.join(fake, "ssh"), "w", encoding="utf-8") as fh:   # (the NAS: this machine, a folder of it)
            fh.write(f'#!/bin/bash\nprintf "%s\\n" "$*" >> {folder}/ssh-args\n'
                     'while [ $# -gt 0 ]; do case "$1" in -o|-p|-l) shift 2 ;; -O) exit 0 ;; -*) shift ;; *) break ;; esac; done\n'
                     'shift; [ $# -eq 0 ] && exit 0; exec bash -c "$*"\n')
        with open(os.path.join(fake, "midclt"), "w", encoding="utf-8") as fh:
            fh.write("#!/bin/bash\n")
        for name in ("ssh", "midclt"):
            os.chmod(os.path.join(fake, name), 0o755)
        with open(os.path.join(project, "app", "code.py"), "w", encoding="utf-8") as fh:
            fh.write("one\n")
        with open(os.path.join(folder, "secret"), "w", encoding="utf-8") as fh:
            fh.write("not the app's\n")
        os.symlink(os.path.join(folder, "secret"), os.path.join(project, "app", "out"))   # (out of the copy)
        os.symlink("/etc", os.path.join(project, "app", "etc"))
        with open(os.path.join(folder, "config"), "w", encoding="utf-8") as fh:
            fh.write("TN_HOST=nas.example\nTN_USER=me\n")
        with open(os.path.join(project, ".callboard"), "w", encoding="utf-8") as fh:
            fh.write(f"TN_APP=myapp\nTN_DEST={nas}\nTN_PATHS=app\n")
        _toml(project, unit="echo 1 test passed")
        state = os.path.join(folder, "state")
        env = dict(os.environ, PATH=fake + os.pathsep + os.environ.get("PATH", ""), CALLBOARD_CONFIG=os.path.join(folder, "config"),
                   XDG_STATE_HOME=state, TMPDIR=folder)
        env.pop("PLEXCACHE_PROGRESS", None)
        got = subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), "push", "local"], cwd=project, env=env, capture_output=True,
                             text=True, timeout=120, stdin=subprocess.DEVNULL)
        out = got.stdout + got.stderr
        self.assertEqual(_read(os.path.join(nas, "app", "code.py"), encoding="utf-8"), "one\n", out)
        self.assertFalse(os.path.lexists(os.path.join(nas, "app", "out")), out)
        self.assertFalse(os.path.lexists(os.path.join(nas, "app", "etc")), out)
        args = _read(os.path.join(folder, "ssh-args"), encoding="utf-8")
        sock = os.path.dirname(some(re.search(r"ControlPath=(\S+)", args)).group(1))
        # (the state folder's; one of your own in /tmp only when that path is too long for a socket's name, as here maybe)
        self.assertIn(sock, (os.path.join(state, "callboard", "ssh"), f"/tmp/callboard-ssh-{os.getuid()}"))
        self.assertEqual((stat.S_IMODE(os.lstat(sock).st_mode), os.lstat(sock).st_uid), (0o700, os.getuid()))

    @unittest.skipUnless(shutil.which("rsync") and shutil.which("bash") and shutil.which("git"), "no rsync here (callboard copies with it)")
    def test_callboard_holds_its_settings_to_what_they_say(self):
        """callboard's settings can't be walked round: TN_DEST is never the NAS's root however it's written (rsync --delete
        works on it), a TN_PATHS entry stays in the project and TN_DEST and carries no quote into the NAS's shell, TN_HOST
        and TN_USER are plain names (one starting with - would be an option to ssh), and ssh has -- before the NAS. The
        .callboard is the project's own: never one in a folder above the repository, nor one others may change. The dev
        tools' packages (dev/ only) are installed with no install scripts run, and not at all with --skip-tests
        (F-2026-017 to 020)."""
        import subprocess
        folder = tempfile.mkdtemp(dir=TMP)
        project, nas, fake = (os.path.join(folder, d) for d in ("project", "nas", "bin"))
        for d in (os.path.join(project, "app"), os.path.join(project, "dev"), os.path.join(project, "sub"), nas, fake):
            os.makedirs(d)
        subprocess.run(["git", "init", "-q", project], check=True)
        with open(os.path.join(fake, "ssh"), "w", encoding="utf-8") as fh:   # (the NAS: this machine, a folder of it)
            fh.write(f'#!/bin/bash\nprintf "%s\\n" "$*" >> {folder}/ssh-args\n'
                     'while [ $# -gt 0 ]; do case "$1" in -o|-p|-l) shift 2 ;; -O) exit 0 ;; -*) shift ;; *) break ;; esac; done\n'
                     'shift; [ $# -eq 0 ] && exit 0; exec bash -c "$*"\n')
        with open(os.path.join(fake, "npm"), "w", encoding="utf-8") as fh:
            fh.write(f'#!/bin/bash\nprintf "%s\\n" "$*" >> {folder}/npm-args\n')
        for name in ("ssh", "npm"):
            os.chmod(os.path.join(fake, name), 0o755)
        for rel, text in (("app/code.py", "one\n"), ("dev/package-lock.json", "{}\n"), ("sub/package-lock.json", "{}\n")):
            with open(os.path.join(project, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        config = os.path.join(folder, "config")
        env = dict(os.environ, PATH=fake + os.pathsep + os.environ.get("PATH", ""), CALLBOARD_CONFIG=config,
                   XDG_STATE_HOME=os.path.join(folder, "state"), TMPDIR=folder)
        env.pop("PLEXCACHE_PROGRESS", None)
        good = f"TN_APP=myapp\nTN_DEST={nas}\nTN_PATHS=app\n"
        _toml(project, unit="echo 1 test passed")

        def run(settings, *args, cwd=project, shared="TN_HOST=nas.example\nTN_USER=me\n"):
            with open(config, "w", encoding="utf-8") as fh:
                fh.write(shared)
            if settings is not None:
                with open(os.path.join(project, ".callboard"), "w", encoding="utf-8") as fh:
                    fh.write(settings)
                os.chmod(os.path.join(project, ".callboard"), 0o644)
            got = subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), "local", *args], cwd=cwd, env=env, capture_output=True,
                                 text=True, timeout=120, stdin=subprocess.DEVNULL)
            return got.returncode, got.stdout + got.stderr
        for dest in ("//", "/.", "/mnt/..", f"{nas}/../..", "/./"):
            rc, out = run(f"TN_APP=myapp\nTN_DEST={dest}\nTN_PATHS=app\n", "-n", "--skip-tests")
            self.assertEqual(rc, 1, out)
            self.assertRegex(out, r"TN_DEST can't (be /|have \. or \.\. in it)")
        os.makedirs(os.path.join(project, "x';touch pwned;'"))
        for paths in ("app/../../x", "x';touch pwned;'", "/etc", "../x"):
            rc, out = run(f"TN_APP=myapp\nTN_DEST={nas}\nTN_PATHS={paths}\n", "-n", "--skip-tests")
            self.assertEqual(rc, 1, out)
            self.assertIn("TN_PATHS entries must be", out)
        self.assertFalse(os.path.exists(os.path.join(project, "pwned")))
        for shared, what in (("TN_HOST=nas.example\nTN_USER=-oProxyCommand=touch pwned\n", "TN_USER"),
                             ("TN_HOST=-oProxyCommand=touch pwned\nTN_USER=me\n", "TN_HOST"),
                             ("TN_HOST=nas.example\nTN_USER=me@x\n", "TN_USER")):
            rc, out = run(good, "-n", "--skip-tests", shared=shared)
            self.assertEqual(rc, 1, out)
            self.assertIn(f"{what} '", out)
        self.assertFalse(os.path.exists(os.path.join(folder, "ssh-args")))   # (none of those got as far as ssh)
        # a good run: ssh with -- before the NAS; no packages with --skip-tests, and dev's alone, scripts off, without it
        rc, out = run(good, "-n", "--skip-tests")
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(os.path.join(folder, "npm-args")), out)
        args = _read(os.path.join(folder, "ssh-args"), encoding="utf-8")
        self.assertIn("-- me@nas.example", args)
        self.assertTrue(all("-- me@nas.example" in line for line in args.splitlines() if "-O exit" in line or line.endswith("me@nas.example true")), args)
        rc, out = run(good, "-n")
        self.assertEqual(rc, 0, out)
        # (the folder as it really is: on a Mac, /var is /private/var)
        self.assertEqual(_read(os.path.join(folder, "npm-args"), encoding="utf-8"),
                         f"ci --prefix {os.path.realpath(project)}/dev --ignore-scripts --no-audit --no-fund\n")
        # the .callboard: the project's own, from a folder of the project below it (and said which), never one others may change
        rc, out = run(None, "-n", "--skip-tests", cwd=os.path.join(project, "app"))
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"Settings from \S*/project/\.callboard")
        os.chmod(os.path.join(project, ".callboard"), 0o664)
        rc, out = run(None, "-n", "--skip-tests")
        self.assertEqual(rc, 1, out)
        self.assertIn(".callboard isn't used", out)
        # and never one in a folder above the repository (/tmp, say)
        with open(os.path.join(folder, ".callboard"), "w", encoding="utf-8") as fh:
            fh.write(good + "TN_TEST=touch pwned\n")
        other = os.path.join(folder, "other")
        os.makedirs(other)
        subprocess.run(["git", "init", "-q", other], check=True)
        rc, out = run(None, "-n", cwd=other)
        self.assertEqual(rc, 1, out)
        self.assertIn("no callboard.toml (or callboard.local.toml) here", out)
        self.assertFalse(os.path.exists(os.path.join(other, "pwned")))

    def test_callboard_runs_its_steps_at_once(self):
        """callboard push local: the copy and restart and every check .callboard sets run at the same time, each a section of
        the board (each passing only while the other two run); nothing is said again after it, the result kept, so
        the next run with nothing changed says the tests already passed. With --tests-first, a check that fails means
        nothing is copied. callboard local only checks: the NAS is compared, never changed, and how far out it is said.
        A push always restarts, files to copy or not; callboard restart restarts alone; -y is gone."""
        import subprocess
        folder = tempfile.mkdtemp(dir=TMP)
        project, nas, fake = (os.path.join(folder, d) for d in ("project", "nas", "bin"))
        for d in (os.path.join(project, "app"), nas, fake):
            os.makedirs(d)
        with open(os.path.join(fake, "ssh"), "w", encoding="utf-8") as fh:   # (the NAS: this machine, a folder of it)
            fh.write('#!/bin/bash\n[ -z "$SSH_LOG" ] || echo "$*" >> "$SSH_LOG"\n[ -z "$NAS_DOWN" ] || { echo "ssh: connect to host nas.example: timed out" >&2; exit 255; }\nwhile [ $# -gt 0 ]; do case "$1" in -o|-p|-l) shift 2 ;; -O) exit 0 ;; -*) shift ;; *) break ;; esac; done\n'
                     'shift; [ $# -eq 0 ] && exit 0; exec bash -c "$*"\n')
        with open(os.path.join(fake, "midclt"), "w", encoding="utf-8") as fh:   # (MIDCLT_FAIL: the restart refused)
            fh.write(f'#!/bin/bash\n[ -z "$MIDCLT_FAIL" ] || exit 1\necho "$*" >> {folder}/restarts\n')
        with open(os.path.join(fake, "sudo"), "w", encoding="utf-8") as fh:   # (no sudo on the NAS: what the first try said stands)
            fh.write("#!/bin/bash\nexit 1\n")
        for name in ("ssh", "midclt", "sudo"):
            os.chmod(os.path.join(fake, name), 0o755)
        with open(os.path.join(project, "app", "code.py"), "w", encoding="utf-8") as fh:
            fh.write("one\n")
        with open(os.path.join(folder, "config"), "w", encoding="utf-8") as fh:
            fh.write("TN_HOST=nas.example\nTN_USER=me\n")

        def together(me: str, said: str) -> str:   # a check that passes only while the others run too
            others = " && ".join(f"[ -f {folder}/{o} ]" for o in ("test", "validate", "types", "build") if o != me)
            return (f"touch {folder}/{me}; for i in $(seq 200); do {others} && break; sleep 0.05; done; "
                    f"{others} && echo {said}; s=$?; sleep 0.3; rm -f {folder}/{me}; exit $s")

        def settings(failing: bool = False):
            checks = ("echo the failure; echo 1/1 test failed; exit 1", "echo checked", "echo 0 errors", "echo 0 findings") if failing else \
                (together("test", "12 tests passed"), together("validate", "checked"), together("types", "0 errors"),
                 together("build", "0 ShellCheck findings"))
            with open(os.path.join(project, ".callboard"), "w", encoding="utf-8") as fh:
                fh.write(f"TN_APP=myapp\nTN_DEST={nas}\nTN_PATHS=app\n")
            status = lambda note: f"printf '\\036{{\"status\": \"{note}\"}}\\n'"   # (the note beside the block's title, as a tool sends it)
            _toml(project, unit=checks[0], dhtml=checks[1], types=checks[2], build=checks[3],
                  # (once the tests are done: their marker gone; a test to add is a warning (exit 4), not a failure)
                  coverage=f"[ ! -f {folder}/test ] && echo 2 fresh functions no test reaches; {status('tests to add')}; exit 4",
                  upkeep="echo current; echo DEPENDENCIES  -  ALL UP TO DATE; echo; echo upkeep: $CALLBOARD_UPKEEP",
                  audit=f"echo 3 lines no audit has seen; {status('code to audit')}; exit 4",   # (code to audit: a warning, straight away)
                  style=f"echo '  new: css .a'; echo 2 looks need your approval: /the/page.html; {status('looks waiting')}; exit 4")
        env = dict(os.environ, PATH=fake + os.pathsep + os.environ.get("PATH", ""), CALLBOARD_CONFIG=os.path.join(folder, "config"),
                   XDG_STATE_HOME=os.path.join(folder, "state"), TMPDIR=folder)
        env.pop("PLEXCACHE_PROGRESS", None)

        def callboard(*args, **more):   # callboard local …, or callboard push local … ("push" first), or callboard restart
            words = list(args) if args[:1] == ("restart",) else ["push", "local", *args[1:]] if args[:1] == ("push",) else ["local", *args]
            got = subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), *words], cwd=project, env=dict(env, **more), capture_output=True,
                                 text=True, timeout=120, stdin=subprocess.DEVNULL)
            return got.returncode, got.stdout + got.stderr
        settings()
        rc, out = callboard("-y")   # (gone: a push restarts, a check never copies)
        self.assertEqual(rc, 1, out)
        self.assertIn("-y is gone: a push always restarts the app (callboard push <code>)", out)
        # a check: the NAS compared, how far out said, nothing copied
        rc, out = callboard()
        self.assertEqual(rc, 0, out)
        self.assertIn("Tour: nas.example: OUT OF SYNC (1 file to push · 1 new · to push it: callboard push local)", out)
        self.assertFalse(os.path.exists(os.path.join(nas, "app", "code.py")))
        self.assertFalse(os.path.exists(os.path.join(folder, "restarts")))
        rc, out = callboard("push")
        self.assertEqual(rc, 0, out)   # (the four checks at once, each passing only while the others run: not one after the other)
        self.assertEqual(_read(os.path.join(nas, "app", "code.py"), encoding="utf-8"), "one\n")
        self.assertIn("Copied 1 file · restarted myapp", out)   # (the files alone: not a folder, nor openrsync's "Transfer starting" note)
        self.assertEqual(_read(os.path.join(folder, "restarts"), encoding="utf-8"), "call -j app.redeploy myapp\n")
        self.assertNotIn("ALL CHECKS PASSED", out)   # (each section said its own: nothing said again)
        self.assertNotIn("\n  DEPENDENCIES  -  ALL UP TO DATE", out)   # (its box: none when all are current)
        for said in ("Unit Tests: PASSED (12 tests passed)", "DHTML: PASSED (checked)", "Python Validation: PASSED (0 errors)",
                     "Build Validation: PASSED (0 ShellCheck findings)", "Dependencies: UP TO DATE", "==> Dependencies: export CALLBOARD_UPKEEP=move",
                     "Wardrobe: LOOKS WAITING (2 looks need your approval: /the/page.html)",
                     "Coverage: TESTS TO ADD (2 fresh functions no test reaches)",
                     "Security Audit: CODE TO AUDIT (3 lines no audit has seen)"):
            self.assertIn(said, out)
        self.assertNotIn("\n  new: css .a\n", out)   # (the looks waiting: its block says how many and where, the rest not printed; nor a failure: rc 0)
        rc, out = callboard()   # (a check, in sync: said, nothing restarted)
        self.assertEqual(rc, 0, out)
        self.assertIn("Tour: nas.example: ALREADY IN SYNC (Nothing copied · nas.example already has these files", out)   # (in its block, as each check is)
        self.assertRegex(out, r"Unit Tests: ALREADY PASSED \(Passed just now \(\d{4}-\d\d-\d\d \d\d:\d\d\) · 12 tests passed\)")   # (when, and its result from then)
        self.assertRegex(out, r"Python Validation: ALREADY PASSED \(Passed just now \(\d{4}-\d\d-\d\d \d\d:\d\d\) · 0 errors\)")
        self.assertIn("Security Audit: CODE TO AUDIT (3 lines no audit has seen)", out)   # (the audits, read again)
        self.assertNotIn("passed on this code", out)
        self.assertIn("Build Validation: ALREADY PASSED", out)
        self.assertIn("Coverage: TESTS TO ADD (2 fresh functions no test reaches)", out)   # (said again: from what the tests saved)
        self.assertNotIn("ALREADY IN SYNC  -", out)   # (no box of its own: its block says it)
        if shutil.which("git"):   # a change outside what's copied (the tests, the dev tools) is a change to the code too: tested again
            subprocess.run(["git", "init", "-q", "-b", "topic", project], check=True)   # (a feature branch: the role as it was)
            rc, out = callboard("push")   # (now a checkout: what the tests ran on is known, and this is the first time it is)
            self.assertIn("The code has changed since the last test run", out)
            rc, out = callboard("push")
            self.assertRegex(out, r"Unit Tests: ALREADY PASSED")
            os.makedirs(os.path.join(project, "tests"))
            with open(os.path.join(project, "tests", "test_it.py"), "w", encoding="utf-8") as fh:
                fh.write("one more\n")
            rc, out = callboard("push")
            self.assertEqual(rc, 0, out)
            self.assertIn("Tour: nas.example: PASSED (The code has changed since the last test run (the tests or the dev tools, if not the app) · nothing copied · restarted myapp)", out)
            self.assertIn("Unit Tests: PASSED (12 tests passed)", out)
            rc, out = callboard("push")
            self.assertRegex(out, r"Unit Tests: ALREADY PASSED")
        # the NAS out of reach: the Sync block says so, red, with what ssh said; the checks run all the same
        rc, out = callboard("push", "--no-sample")   # (Style Approval only checks: said in the header's modes)
        self.assertRegex(out, r"\nLocal Copy[^\n]* · No sample")
        rc, out = callboard("push", NAS_DOWN="1")
        self.assertEqual(rc, 1, out)
        self.assertIn("Tour: nas.example: CAN'T CONNECT: NOTHING COPIED (ssh: connect to host nas.example: timed out)", out)
        self.assertIn("Unit Tests: PASSED", out)
        # a failing check with --tests-first: nothing copied (nor restarted)
        with open(os.path.join(project, "app", "code.py"), "w", encoding="utf-8") as fh:
            fh.write("two\n")
        settings(failing=True)
        rc, out = callboard("push", "--tests-first")
        self.assertEqual(rc, 1, out)
        self.assertEqual(_read(os.path.join(nas, "app", "code.py"), encoding="utf-8"), "one\n")
        self.assertIn("Tour: nas.example: NOT RUN: UNIT TESTS DIDN'T PASS", out)
        self.assertIn("\nthe failure\n", out)
        self.assertIn("\nLocal Copy", out)   # (the board's header)
        settings()
        restarts = _read(os.path.join(folder, "restarts"), encoding="utf-8").count("\n")
        rc, out = callboard()   # (a check: one file changed)
        self.assertIn("OUT OF SYNC (1 file to push · 1 changed · to push it: callboard push local)", out)
        self.assertEqual(_read(os.path.join(nas, "app", "code.py"), encoding="utf-8"), "one\n")
        rc, out = callboard("push")
        self.assertEqual(rc, 0, out)
        self.assertEqual(_read(os.path.join(nas, "app", "code.py"), encoding="utf-8"), "two\n")
        self.assertRegex(out, r"Copied \d+ files? · restarted myapp")
        self.assertEqual(_read(os.path.join(folder, "restarts"), encoding="utf-8").count("\n"), restarts + 1)
        # a push with nothing to copy restarts all the same: the app runs the code the NAS has
        rc, out = callboard("push")
        self.assertEqual(rc, 0, out)
        self.assertIn("Nothing copied · nas.example already has these files · restarted myapp", out)
        self.assertEqual(_read(os.path.join(folder, "restarts"), encoding="utf-8").count("\n"), restarts + 2)
        # a copy whose restart failed: the app still runs the code from before (its Python), so a check says so, and the
        # next push restarts it
        with open(os.path.join(project, "app", "code.py"), "w", encoding="utf-8") as fh:
            fh.write("three\n")
        rc, out = callboard("push", MIDCLT_FAIL="1")
        self.assertEqual(rc, 1, out)   # (the Sync block failed: the run did)
        self.assertIn("myapp couldn't be restarted", out)
        rc, out = callboard()
        self.assertEqual(rc, 0, out)
        self.assertIn("ALREADY IN SYNC · NOT RESTARTED", out)
        self.assertIn("myapp not restarted since the copy (", out)
        rc, out = callboard("push")
        self.assertEqual(rc, 0, out)
        self.assertIn("restarted myapp", out)
        self.assertEqual(_read(os.path.join(folder, "restarts"), encoding="utf-8").count("\n"), restarts + 3)
        rc, out = callboard()
        self.assertNotIn("NOT RESTARTED", out)
        # callboard restart: the restart alone, nothing compared or checked
        rc, out = callboard("restart")
        self.assertEqual(rc, 0, out)
        self.assertIn("Nothing copied · restarted myapp", out)
        self.assertNotIn("Unit Tests", out)
        self.assertEqual(_read(os.path.join(folder, "restarts"), encoding="utf-8").count("\n"), restarts + 4)
        rc, out = callboard("restart", MIDCLT_FAIL="1")
        self.assertEqual(rc, 4, out)
        # callboard status: how the NAS stands, as JSON alone on stdout. Quick, while a run's under way too: not the
        # dependencies' check a run ends with, and the run's SSH connection kept to (never one of its own left open, which
        # would hold the JSON's pipe, nor the shared one closed under the run); a NAS that doesn't answer said in seconds
        log = os.path.join(folder, "ssh.log")
        got = subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), "status", "local"], cwd=project, env=dict(env, SSH_LOG=log), capture_output=True,
                             text=True, timeout=120, stdin=subprocess.DEVNULL)
        st = json.loads(got.stdout)
        self.assertNotIn("Checking the dependencies", got.stderr)
        self.assertNotIn("upkeep:", got.stdout + got.stderr)
        calls = _read(log, encoding="utf-8").splitlines()
        self.assertTrue(calls)
        for call in calls:
            self.assertIn("ControlMaster=no", call)
            self.assertIn("ConnectTimeout=10", call)
            self.assertNotIn("-O exit", call)
        self.assertEqual((st["host"], st["app"], st["web_port"], st["reachable"], st["changes"]["known"], st["changes"]["total"], st["owed"]),
                         ("nas.example", "myapp", 8642, True, True, 0, ""))
        self.assertEqual(st["pushed"]["mode"], "local")
        self.assertIsInstance(st["pushed"]["at"], int)
        with open(os.path.join(project, "app", "new.py"), "w", encoding="utf-8") as fh:
            fh.write("new\n")
        st = json.loads(subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), "status"], cwd=project, env=env, capture_output=True,
                                       text=True, timeout=120, stdin=subprocess.DEVNULL).stdout)
        self.assertEqual((st["mode"], st["changes"]["total"], st["changes"]["new"], st["changes"]["changed"]), ("local", 1, 1, 0))
        st = json.loads(subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), "status"], cwd=project, env=dict(env, NAS_DOWN="1"),
                                       capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL).stdout)
        self.assertEqual((st["reachable"], st["changes"]["known"]), (False, False))
        self.assertIn("timed out", st["error"])


    def test_a_project_without_a_tour_runs_its_checks_alone(self):
        """The Tour (the copy to a TrueNAS app, and its restart) is a project's choice: its [tour] table, in callboard.toml
        or this computer's callboard.local.toml (or the .callboard file from before). A project without one runs its
        checks alone, no NAS asked and none needed on this computer; push, restart and status say there's no Tour. A
        project with the local file alone runs the same, and has no gate."""
        import subprocess
        folder = tempfile.mkdtemp(dir=TMP)
        project, fake = os.path.join(folder, "project"), os.path.join(folder, "bin")
        os.makedirs(project)
        os.makedirs(fake)
        with open(os.path.join(fake, "ssh"), "w", encoding="utf-8") as fh:
            fh.write(f'#!/bin/bash\necho "$*" >> {folder}/ssh-calls\n')
        os.chmod(os.path.join(fake, "ssh"), 0o755)
        toml = _toml(project, unit="echo 3 tests passed")
        env = dict(os.environ, PATH=fake + os.pathsep + os.environ.get("PATH", ""), CALLBOARD_CONFIG=os.path.join(folder, "none"),
                   XDG_STATE_HOME=os.path.join(folder, "state"), TMPDIR=folder)

        def run(*args):
            got = subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), *args], cwd=project, env=env, capture_output=True,
                                 text=True, timeout=120, stdin=subprocess.DEVNULL)
            return got.returncode, got.stdout + got.stderr
        rc, out = run()
        self.assertEqual(rc, 0, out)
        self.assertIn("Unit Tests: PASSED (3 tests passed)", out)
        self.assertIn("Checks only", out)
        for action in ("push", "restart", "status"):
            rc, out = run(action)
            self.assertEqual(rc, 1, out)
            self.assertIn(f"Tour isn't set up for this project, so there's nothing to {action}", out)
        self.assertFalse(os.path.exists(os.path.join(folder, "ssh-calls")))   # (no NAS was asked anything)
        # a Tour named in the file is bin/callboard's own settings, held to what they may be
        with open(toml, "a", encoding="utf-8") as fh:
            fh.write('\n[tour]\nhost = "nas.example"\napp = "myapp"\ndest = "/"\npaths = ["app"]\n')
        rc, out = run()
        self.assertEqual(rc, 1, out)
        self.assertIn("TN_DEST must be an absolute path without spaces: '/'", out)
        with open(toml, "a", encoding="utf-8") as fh:
            fh.write('speed = "fast"\n')
        rc, out = run()
        self.assertEqual(rc, 1, out)
        self.assertIn("[tour] speed: not a setting of the Tour", out)
        # the local file alone: set up on this computer only
        os.remove(toml)
        os.replace(_toml(project, unit="echo 2 tests passed"), os.path.join(project, "callboard.local.toml"))
        rc, out = run()
        self.assertEqual(rc, 0, out)
        self.assertIn("Unit Tests: PASSED (2 tests passed)", out)
        rc, out = run("--gate", "push")
        self.assertEqual(rc, 1, out)
        self.assertIn("this project has no callboard.toml", out)
        got = subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), "gate", "push"], cwd=project, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(got.returncode, 2, got.stdout + got.stderr)
        self.assertIn("no callboard.toml here or above", got.stdout + got.stderr)


class UITests(unittest.TestCase):
    """callboard's records, the board's letters and state, and the callboard UI (callboard/devui.py) that shows them."""

    def test_the_ui_wears_classic_until_another_theme_is_picked(self):
        """The UI's default theme is Classic (the app's own default is Dionysus): the page is drawn in it before its
        script runs, and the script picks it when nothing was chosen on the page."""
        js = _read(os.path.join(DEVLIB, "ui", "theme.js"), encoding="utf-8")
        self.assertIn('SEL={"theme":"classic"', js)
        self.assertIn('data-theme="classic"', _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8").split("\n", 3)[1])
        self.assertIn('SEL={"theme":"classic"', _read(os.path.join(DEVLIB, "ui", "refresh.py"), encoding="utf-8"))   # (kept so when the copy is taken again)

    def toy(self):
        """A small project callboard can run on: a NAS that's a folder here (a fake ssh, which notes each call), checks
        that only echo. Returns (folder, run) — run(*args, **env) runs callboard local there."""
        import subprocess
        folder = tempfile.mkdtemp(dir=TMP)
        project, nas, fake = (os.path.join(folder, d) for d in ("project", "nas", "bin"))
        for d in (os.path.join(project, "app"), nas, fake):
            os.makedirs(d)
        with open(os.path.join(fake, "ssh"), "w", encoding="utf-8") as fh:
            fh.write(f'#!/bin/bash\necho "$*" >> {folder}/ssh-calls\n'
                     'while [ $# -gt 0 ]; do case "$1" in -o|-p|-l) shift 2 ;; -O) exit 0 ;; -*) shift ;; *) break ;; esac; done\n'
                     'shift; [ $# -eq 0 ] && exit 0; exec bash -c "$*"\n')
        with open(os.path.join(fake, "midclt"), "w", encoding="utf-8") as fh:
            fh.write(f'#!/bin/bash\necho "$*" >> {folder}/restarts\n')
        for name in ("ssh", "midclt"):
            os.chmod(os.path.join(fake, name), 0o755)
        with open(os.path.join(project, "app", "code.py"), "w", encoding="utf-8") as fh:
            fh.write("one\n")
        with open(os.path.join(folder, "config"), "w", encoding="utf-8") as fh:
            fh.write("TN_HOST=nas.example\nTN_USER=me\n")
        with open(os.path.join(project, ".callboard"), "w", encoding="utf-8") as fh:
            fh.write(f"TN_APP=myapp\nTN_DEST={nas}\nTN_PATHS=app\n")
        status = lambda note: f"printf '\\036{{\"status\": \"{note}\"}}\\n'"
        _toml(project, unit="echo 3 tests passed", types="echo 0 errors", build="echo 2 ShellCheck findings; exit 1",
              coverage=f"echo 1 fresh function no test reaches; {status('tests to add')}; exit 4",
              upkeep="echo current; echo DEPENDENCIES  -  ALL UP TO DATE", audit=f"echo 3 lines no audit has seen; {status('code to audit')}; exit 4",
              i18n=f"echo 32% translated; {status('in progress')}; exit 3", release=f"echo 3 of 8 ready; {status('in progress')}; exit 3")
        env = dict(os.environ, PATH=fake + os.pathsep + os.environ.get("PATH", ""), CALLBOARD_CONFIG=os.path.join(folder, "config"),
                   XDG_STATE_HOME=os.path.join(folder, "state"), TMPDIR=folder)
        for k in ("PLEXCACHE_PROGRESS", "CALLBOARD_STEP", "CALLBOARD_RUNS"):
            env.pop(k, None)

        def run(*args, **more):
            got = subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), *args], cwd=project, env=dict(env, **more), capture_output=True,
                                 text=True, timeout=120, stdin=subprocess.DEVNULL)
            return got.returncode, got.stdout + got.stderr
        return folder, run

    @staticmethod
    def records(folder: str) -> list[str]:
        runs = os.path.join(folder, "state", "callboard", "runs")
        return sorted(n for n in os.listdir(runs) if n[:1].isdigit()) if os.path.isdir(runs) else []

    def test_each_run_is_kept_as_a_record(self):
        """Every run of callboard leaves a record (its STATE_DIR's runs/<when>-<n>/, in the order started): the plan it wrote — what the run
        is (mode, kind), the UI the board's keys open, each block's letter — the board's state as it ended (state.json),
        each block's output. --checks-only runs the checks alone (nothing copied, the NAS not asked, no result recorded
        for it), --only one block alone, push --sync-only the push alone (no dependencies); the oldest records beyond
        CALLBOARD_KEEP_RUNS go. A project's .tnsync, and tnsync's state folder, are read where it still has them."""
        folder, run = self.toy()
        rc, out = run("local", "--checks-only")
        self.assertEqual(rc, 1, out)   # (the build check fails: said, as on any run)
        self.assertIn("Local Copy · feature · Checks only", out)   # (the branch has no role set in callboard.toml: "*", feature)
        self.assertNotIn("Tour: ", out)
        self.assertFalse(os.path.exists(os.path.join(folder, "ssh-calls")))   # (the NAS wasn't asked)
        self.assertEqual([n for n in os.listdir(os.path.join(folder, "state", "callboard")) if n not in ("runs", "ssh")], [])   # (no result for the NAS)
        names = self.records(folder)
        self.assertEqual(len(names), 1)
        self.assertRegex(names[0], r"^\d{8}-\d{6}-\d+$")
        record = os.path.join(folder, "state", "callboard", "runs", names[0])
        self.assertEqual(sorted(os.listdir(record)), ["logs", "plan.json", "request.json", "results", "state.json"])   # (the request: what callboard asked callboard/plan.py for)
        with open(os.path.join(record, "plan.json"), encoding="utf-8") as fh:
            plan = json.load(fh)
        self.assertEqual((plan["mode"], plan["kind"], plan["only"], plan["role"], plan["phase"], plan["gate"], plan["diff"]),
                         ("local", "checks", "", "feature", "", "", False))
        self.assertEqual(plan["config"], os.path.realpath(os.path.join(folder, "project", "callboard.toml")))
        self.assertEqual(plan["project"], os.path.realpath(os.path.join(folder, "project")))   # (the folder as it really is: on a Mac, /var is /private/var)
        self.assertEqual(plan["ui"]["cmd"], f"python3 {shlex.quote(os.path.join(DEVLIB, 'devui.py'))}")   # (the install's UI, not a file of the project's)
        pages = {s["id"]: s.get("page") for s in plan["sections"]}
        self.assertEqual(pages, {"unit": "u", "types": "v", "build": "b", "audit": None, "coverage": "c", "i18n": "t",
                                 "release": "l", "upkeep": "d"})   # (the letters follow the menu, Hub and Sync first; the audit's key is a: the audits page)
        self.assertEqual((plan["hub_key"], plan["letters"]["audit"]), ("h", "e"))
        self.assertEqual(next(s for s in plan["sections"] if s["id"] == "audit")["key"]["key"], "a")
        with open(os.path.join(record, "state.json"), encoding="utf-8") as fh:
            state = json.load(fh)
        self.assertTrue(state["done"])
        self.assertEqual({s["id"]: s["state"] for s in state["sections"]},
                         {"unit": "pass", "types": "pass", "build": "fail", "audit": "warn", "coverage": "warn", "i18n": "info",
                          "release": "info", "upkeep": "pass"})
        build = next(s for s in state["sections"] if s["id"] == "build")
        self.assertEqual((build["status"], build["last"], build["page"], build["rc"]), ("FAILED", "2 ShellCheck findings", "b", 1))
        self.assertEqual(build["issues"], [{"level": "error", "text": "2 ShellCheck findings", "fix": ""}])   # (the board's Issues)
        self.assertEqual(_read(build["log"], encoding="utf-8"), "2 ShellCheck findings\n")
        self.assertTrue(build["log"].startswith(record))
        # one block alone, and the copy alone
        rc, out = run("local", "--only", "build")
        self.assertEqual(rc, 1, out)
        self.assertIn("Local Copy · feature · One block again", out)
        self.assertNotIn("Unit Tests", out)
        with open(os.path.join(folder, "state", "callboard", "runs", self.records(folder)[-1], "plan.json"), encoding="utf-8") as fh:
            plan = json.load(fh)
        self.assertEqual(([s["id"] for s in plan["sections"]], plan["kind"], plan["only"]), (["build"], "only", "build"))
        rc, out = run("local", "--sync-only")   # (a push's: callboard local only checks)
        self.assertEqual(rc, 1, out)
        self.assertIn("--sync-only goes with push", out)
        rc, out = run("push", "local", "--sync-only")
        self.assertEqual(rc, 0, out)
        self.assertIn("Local Copy · feature · Push only", out)
        self.assertIn("Tour: nas.example: PASSED", out)
        self.assertNotIn("Dependencies", out)
        self.assertNotIn("Tests and checks", out)
        self.assertEqual(_read(os.path.join(folder, "nas", "app", "code.py"), encoding="utf-8"), "one\n")
        with open(os.path.join(folder, "state", "callboard", "runs", self.records(folder)[-1], "plan.json"), encoding="utf-8") as fh:
            plan = json.load(fh)
        self.assertEqual(([s["id"] for s in plan["sections"]], plan["kind"]), (["sync"], "sync"))
        self.assertEqual(plan["sections"][0]["page"], "s")
        with open(os.path.join(folder, "state", "callboard", "runs", self.records(folder)[-1], "detail", "sync.json"), encoding="utf-8") as fh:
            sync = json.load(fh)   # (the copy's page: what went where, each file as rsync listed it)
        self.assertEqual((sync["kind"], sync["result"], sync["host"], sync["user"], sync["app"], sync["mode"], sync["dry_run"], sync["restart"], sync["restarted"]),
                         ("sync", "copied and restarted", "nas.example", "me", "myapp", "local", False, True, True))
        self.assertEqual((sync["source"], sync["dest"], sync["paths"], sync["changed"]), (os.path.realpath(os.path.join(folder, "project")), os.path.join(folder, "nas"), ["app"], 1))
        self.assertEqual(sync["files"], ["code.py"])   # (as rsync lists them: within the path)
        rc, out = run("local", "--only", "nope")
        self.assertEqual(rc, 1)
        self.assertIn("--only nope: not an integration", out)
        rc, out = run("push", "local", "--sync-only", "--checks-only")
        self.assertEqual(rc, 1)
        # the oldest records go
        self.assertEqual(len(self.records(folder)), 3)
        rc, out = run("local", "--only", "types", CALLBOARD_KEEP_RUNS="2")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.records(folder)), 2)
        # tnsync's names, still read: a project's .tnsync, and the state folder it kept
        os.rename(os.path.join(folder, "project", ".callboard"), os.path.join(folder, "project", ".tnsync"))
        os.rename(os.path.join(folder, "state", "callboard"), os.path.join(folder, "state", "tnsync"))
        rc, out = run("local", "--only", "types")
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(os.path.join(folder, "state", "tnsync")))
        self.assertEqual(len(self.records(folder)), 3)
        rc, out = run("local", "--only", "types", CALLBOARD_CONFIG=os.path.join(folder, "none"))   # (no config at all: as before)
        self.assertEqual(rc, 1)
        self.assertIn("TN_HOST isn't set", out)
        self.assertIn("callboard ui", _read(os.path.join(CALLBOARD, "bin", "callboard"), encoding="utf-8").split("\n\n")[0] or "x")
        rc, out = run("--help")
        self.assertIn("callboard ui", out)
        self.assertIn("--only <id>", out)

    def test_the_board_writes_its_state_and_underlines_the_letters(self):
        """callboard/board.py: each section's letter (page) is underlined in its title while the board runs, pressed it opens
        the UI (the plan's ui) at its page, u at the hub — told to the UI already open by "wanted"; and how the board
        stands is written beside the results as it goes (state.json), the record the UI reads."""
        from callboard import board
        self.assertEqual(board.underlined("Current Tests", "c"), 0)
        self.assertEqual(board.underlined("Coverage", "o"), 1)        # (not at a word's start: its first)
        self.assertEqual(board.underlined("Security Audit", "a"), 9)   # (a word's start first)
        self.assertEqual(board.underlined("Style Approval", "r"), 9)
        self.assertEqual(board.underlined("Release checks", "e"), 1)
        self.assertEqual(board.underlined("Sync", "z"), -1)
        folder = tempfile.mkdtemp(dir=TMP)
        logs = os.path.join(folder, "logs")
        os.makedirs(logs)
        plan = {"header": ["Local Copy · Checks only"], "commit": "a1b2c3d", "ui": {"cmd": "echo ui", "cwd": folder},
                "sections": [{"id": "current", "title": "Current Tests", "cmd": "echo 3 tests passed; echo $CALLBOARD_DETAIL > $(dirname $(dirname $CALLBOARD_DETAIL))/logs/where", "page": "c"},
                             {"id": "build", "title": "Build Validation", "cmd": "echo 2 findings; exit 1", "page": "b"},
                             {"id": "style", "title": "Style Approval", "cmd": "echo waiting; exit 1", "warn": {"rc": 1, "note": "looks waiting"},
                              "key": {"key": "r", "cmd": "true", "does": "Review"}}]}
        s = board.Section(plan["sections"][0], logs)
        self.addCleanup(s.out.close)
        self.assertNotIn("\033[4m", s.lines(80)[0])   # (the board not reading keys: nothing underlined)
        s.live = True
        head = s.lines(80)[0]
        self.assertIn("\033[4mC\033[24murrent Tests", head)
        self.assertEqual(len(board.ANSI.sub("", head)), 80)   # (the padding counts the letters, not the codes)
        st = board.Section(plan["sections"][2], logs)
        self.addCleanup(st.out.close)
        st.live = True
        self.assertIn("Style App\033[4mr\033[24moval", st.lines(80)[0])   # (its key's letter)
        b = board.Board(plan, logs, tty=False)
        with contextlib.redirect_stdout(io.StringIO()):   # (its report too: the suite's output is the tests', not a board's)
            b.run()
            b.report()
        for sec in b.sections:
            sec.out.close()
        with open(os.path.join(folder, "state.json"), encoding="utf-8") as fh:
            state = json.load(fh)
        self.assertEqual((state["header"], state["commit"], state["done"], state["aborted"]), (["Local Copy · Checks only"], "a1b2c3d", True, False))
        self.assertEqual([(x["id"], x["state"], x["page"], x["key"], x["status"], x["last"]) for x in state["sections"]],
                         [("current", "pass", "c", "", "PASSED", "3 tests passed"), ("build", "fail", "b", "", "FAILED", "2 findings"),
                          ("style", "warn", "", "r", "LOOKS WAITING", "waiting")])
        self.assertEqual(state["sections"][2]["issues"], [{"level": "warning", "text": "waiting", "fix": ""}])
        self.assertEqual(_read(os.path.join(logs, "where"), encoding="utf-8").strip(), os.path.join(folder, "detail", "current.json"))   # (where its tool's detail goes)
        self.assertIsNotNone(state["started"])
        self.assertGreaterEqual(state["ended"], state["started"])
        # the keys: u the hub, a section's letter its page; the UI open already is told which
        b.ui_proc = cast(Any, types.SimpleNamespace(poll=lambda: None))
        b.keys("u")
        self.assertEqual(_read(os.path.join(folder, "wanted"), encoding="utf-8"), "")
        b.sections[1].live = True
        b.keys("b")
        self.assertEqual(_read(os.path.join(folder, "wanted"), encoding="utf-8"), "build")
        b.keys("c")   # (not live: nothing)
        self.assertEqual(_read(os.path.join(folder, "wanted"), encoding="utf-8"), "build")
        b.ui_proc = None
        with mock.patch.object(board.subprocess, "Popen") as popen, mock.patch.object(board.sys, "stdin", io.StringIO()):
            popen.return_value.poll.return_value = None
            with mock.patch.object(board.sys.stdin, "fileno", lambda: 0), mock.patch.object(board.sys.stdout, "fileno", lambda: 1):
                b.keys("b")
        cmd = popen.call_args[0][0][2]
        self.assertEqual(cmd, f"echo ui --record {shlex.quote(folder)} --from-board --open build")
        self.assertTrue(popen.call_args[1]["start_new_session"])
        self.assertNotIn("PLEXCACHE_PROGRESS", popen.call_args[1]["env"])

    def test_the_board_pushes_on_p_while_the_checks_run(self):
        """A section that only told, with a "go" (a check's Sync block: how the NAS stands): once it has told, its key runs
        it again as the go command (callboard push), a section like any other from then on — once, and only while the board
        reads keys. The board then waits for it to end."""
        from callboard import board
        folder = tempfile.mkdtemp(dir=TMP)
        logs = os.path.join(folder, "logs")
        os.makedirs(logs)
        pushed = os.path.join(folder, "pushed")
        plan = {"sections": [
            {"id": "current", "title": "Current Tests", "cmd": "echo test_one ok; sleep 0.5; echo 3 tests passed"},
            {"id": "sync", "title": "Sync to nas", "cmd": "echo 1 file to push", "info": "out of sync",
             "go": {"key": "p", "does": "Push and restart", "doing": "pushing", "cmd": f"echo $WHAT >> {pushed}; echo Copied 1 file · restarted myapp",
                    "env": {"WHAT": "local"}, "after": []}}]}
        b = board.Board(plan, logs, tty=False)
        sync = b.by_id["sync"]
        with contextlib.redirect_stdout(io.StringIO()):
            b.keys("p")   # (not reading keys: nothing)
            for x in b.sections:
                x.live = True
            b.keys("p")   # (still telling: nothing yet)
            self.assertFalse(sync.gone)
            end = time.time() + 10
            while not sync.done and time.time() < end:
                b.step()
                b.read(0.05)
            self.assertEqual((sync.state, sync.note, sync.last), ("info", "out of sync", "1 file to push"))
            self.assertTrue(sync.goes)
            # a section's output is in its log as it comes (the callboard UI reads it while the block runs; a run stopped
            # short keeps what was printed), not once it ends
            current = b.by_id["current"]
            self.assertFalse(current.done)
            self.assertEqual(_read(current.log, encoding="utf-8"), "test_one ok\n")
            b.keys("p")
            self.assertEqual((sync.state, sync.goes), ("waiting", False))
            b.keys("p")   # (once)
            while not all(x.done for x in b.sections) and time.time() < end:
                b.step()
                b.read(0.05)
        for x in b.sections:
            x.out.close()
        self.assertEqual((sync.state, sync.last), ("pass", "Copied 1 file · restarted myapp"))
        self.assertEqual(_read(pushed, encoding="utf-8"), "local\n")
        self.assertEqual(b.by_id["current"].state, "pass")
        self.assertIn("pushing", board.status(sync.go["doing"]).lower())
        self.assertIn("==> Push and restart:", _read(sync.log, encoding="utf-8"))

    def record(self, runs: str, name: str, plan: dict, state: dict | None, detail: dict | None = None) -> str:
        folder = os.path.join(runs, name)
        os.makedirs(os.path.join(folder, "logs"), exist_ok=True)
        with open(os.path.join(folder, "plan.json"), "w", encoding="utf-8") as fh:
            json.dump(plan, fh)
        if state is not None:
            with open(os.path.join(folder, "state.json"), "w", encoding="utf-8") as fh:
                json.dump(state, fh)
        for s in (state or {}).get("sections", []):
            with open(os.path.join(folder, "logs", f"{s['id']}.log"), "w", encoding="utf-8") as fh:
                fh.write(f"{s['last']}\n")
        if detail:
            os.makedirs(os.path.join(folder, "detail"))
            for sid, d in detail.items():
                with open(os.path.join(folder, "detail", f"{sid}.json"), "w", encoding="utf-8") as fh:
                    json.dump(d, fh)
        return folder

    @staticmethod
    def section(sid: str, title: str, state: str, last: str, page: str = "") -> dict:
        return {"id": sid, "title": title, "page": page, "key": "", "state": state, "shown": state, "status": state.upper(), "note": "",
                "last": last, "rc": 0, "log": "", "started": 1.0, "ended": 2.0, "bar": None, "issues": [], "warned": 0}

    def test_what_the_project_hasnt_got_isnt_shown(self):
        """Each box of the UI belongs to a module — an integration, or the Tour — and is shown only where the project has it
        (policy.modules, which the view hands the page). A block from an older record whose integration has since gone, or
        the Tour's copy where there's no Tour, isn't on the hub, in the menu or in the tally; the page draws nothing of a
        box marked for a module it hasn't got (devui.html's h(…, {module})). Connected to, Push and Restart are the Tour's."""
        from callboard import devui, policy
        project = tempfile.mkdtemp(dir=TMP)
        toml = _toml(project, unit="echo 1 test passed", build="echo 0 findings")
        runs = tempfile.mkdtemp(dir=TMP)
        done = {"header": ["Local Copy"], "commit": "aaa", "started": 1.0, "ended": 9.0, "done": True, "aborted": False}
        self.record(runs, "20260101-100000-1", {"kind": "run", "mode": "local", "header": ["Local Copy"], "sections": []},
                    dict(done, sections=[self.section("sync", "Tour: nas", "pass", "Copied 1 file", "s"), self.section("unit", "Unit Tests", "pass", "1 test passed", "u"),
                                         self.section("types", "Python Validation", "fail", "pyright didn't run", "p"), self.section("build", "Build Validation", "pass", "0 findings", "b")]))
        data = devui.Data(runs=runs, root=project)
        view = data.view()
        self.assertEqual(view["modules"], ["unit", "build"])
        self.assertEqual([b["id"] for b in view["blocks"]], ["unit", "build"])   # (no Tour; Python Validation since taken out)
        self.assertEqual(policy.modules(policy.Config(toml)), ["unit", "build"])
        with open(toml, "a", encoding="utf-8") as fh:
            fh.write('\n[tour]\nhost = "nas"\napp = "myapp"\ndest = "/mnt/tank/myapp"\n')
        self.assertEqual([b["id"] for b in data.view()["blocks"]], ["sync", "unit", "build"])
        self.assertEqual(data.view()["modules"], ["unit", "build", "tour"])
        # the .callboard from before [tour] is a Tour too
        old = tempfile.mkdtemp(dir=TMP)
        _toml(old, unit="echo 1 test passed")
        with open(os.path.join(old, ".callboard"), "w", encoding="utf-8") as fh:
            fh.write("TN_APP=myapp\nTN_DEST=/mnt/tank/myapp  # where\n")
        self.assertEqual(policy.modules(policy.Config(os.path.join(old, "callboard.toml"))), ["unit", "tour"])
        page = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        self.assertIn('if (attrs && attrs.module !== undefined && !installed(attrs.module)) return null;', page)
        self.assertIn('if (!installed("tour")) return null;', page)   # (Connected to, and Push and Restart in it)
        self.assertEqual(page.count('h("section", {class: "card conn", module: "tour"'), 3)

    def test_the_hub_shows_the_newest_word_on_each_block(self):
        """callboard/devui.py's view: the last full run's blocks (a run, or the checks alone), each from the newest record that has
        it — a block run again on its own, the copy alone, over it — with what it said the time before; the run under way
        (its state written just now, not done); the history."""
        from callboard import devui
        runs = tempfile.mkdtemp(dir=TMP)
        data = devui.Data(runs=runs, root=tempfile.mkdtemp(dir=TMP))   # (a project with no callboard.toml to say what it has: nothing hidden)
        self.assertEqual(data.view()["blocks"], [])
        self.assertEqual(data.view()["mode"], "local")
        done = {"header": ["Local Copy"], "commit": "aaa", "started": 1.0, "ended": 9.0, "done": True, "aborted": False}
        self.record(runs, "20260101-100000-1", {"kind": "run", "mode": "dev", "header": ["Committed Copy on Dev"], "sections": []},
                    dict(done, sections=[self.section("sync", "Sync to nas", "pass", "Copied 1 file", "s"), self.section("current", "Current Tests", "fail", "1 failed", "c"),
                                         self.section("build", "Build Validation", "pass", "0 findings", "b")]))
        self.record(runs, "20260101-110000-1", {"kind": "run", "mode": "local", "release": 1, "header": ["Local Copy"], "sections": []},
                    dict(done, sections=[self.section("sync", "Sync to nas", "pass", "Copied 2 files", "s"), self.section("current", "Current Tests", "pass", "3 tests passed", "c"),
                                         self.section("build", "Build Validation", "fail", "2 findings", "b")]), detail={"build": {"findings": 2}})
        self.record(runs, "20260101-120000-1", {"kind": "only", "only": "build", "mode": "local", "header": ["Local Copy · One block again"], "sections": []},
                    dict(done, sections=[self.section("build", "Build Validation", "pass", "0 findings", "b")]))
        self.record(runs, "20260101-130000-1", {"kind": "sync", "mode": "local", "header": ["Local Copy · Sync only"], "sections": []},
                    dict(done, sections=[self.section("sync", "Sync to nas", "fail", "rsync stopped partway", "s")]))
        view = data.view()
        self.assertEqual((view["header"], view["commit"], view["mode"], view["run"]), (["Local Copy"], "aaa", "local", "20260101-110000-1"))
        self.assertEqual([(b["id"], b["state"], b["last"], b["run"]) for b in view["blocks"]],
                         [("sync", "fail", "rsync stopped partway", "20260101-130000-1"), ("current", "pass", "3 tests passed", "20260101-110000-1"),
                          ("build", "pass", "0 findings", "20260101-120000-1")])
        self.assertEqual([(b["before"] or {}).get("last") for b in view["blocks"]], ["Copied 2 files", "1 failed", "2 findings"])
        self.assertEqual([b["detail"] for b in view["blocks"]], [False, False, False])   # (the detail is the 11:00 run's; the block the 12:00's)
        self.assertIsNone(view["live"])
        self.assertEqual([(r["run"], r["kind"], r["blocks"].get("build")) for r in view["history"]],
                         [("20260101-130000-1", "sync", None), ("20260101-120000-1", "only", "pass"), ("20260101-110000-1", "run", "fail"), ("20260101-100000-1", "run", "pass")])
        # a run under way: its blocks as the board has them now, and the plan's for the ones not written yet
        self.record(runs, "20260101-140000-1", {"kind": "checks", "mode": "local", "header": ["Local Copy · Checks only"],
                                                "sections": [{"id": "current", "title": "Current Tests", "page": "c"}, {"id": "build", "title": "Build Validation", "page": "b"}]},
                    {"header": ["Local Copy · Checks only"], "commit": "", "started": 5.0, "ended": None, "done": False, "aborted": False,
                     "sections": [dict(self.section("current", "Current Tests", "running", "", "c"), bar={"name": "tests", "done": 4, "total": 9, "bad": 0, "warned": 0, "label": "test_x", "unit": "", "workers": 2, "tests": True, "ticking": False}),
                                  self.section("build", "Build Validation", "waiting", "", "b")]})
        view = data.view()
        self.assertEqual(view["live"]["run"], "20260101-140000-1")
        self.assertEqual([(b["id"], b["state"], b["live"]) for b in view["blocks"]], [("current", "running", True), ("build", "waiting", True)])
        self.assertEqual(view["blocks"][0]["bar"]["done"], 4)
        self.assertEqual(view["blocks"][0]["before"]["last"], "3 tests passed")
        self.assertEqual(data.log({"id": "current"})["text"], "\n")
        self.assertEqual(data.detail({"id": "build"})["detail"], None)
        old = time.time() - 60   # (left, not under way: the board hasn't written for a while)
        os.utime(os.path.join(runs, "20260101-140000-1", "state.json"), (old, old))
        self.assertIsNone(data.view()["live"])
        with self.assertRaises(ValueError):
            data.log({"id": "nope"})
        # a record with a plan alone (the board not started yet): its blocks waiting
        self.record(runs, "20260101-150000-1", {"kind": "only", "only": "build", "mode": "local", "sections": [{"id": "build", "title": "Build Validation", "page": "b"}]}, None)
        view = data.view()
        self.assertEqual([(b["id"], b["state"]) for b in view["blocks"]], [("current", "running"), ("build", "waiting")])
        self.assertEqual(view["blocks"][1]["run"], "20260101-150000-1")


class PolicyTests(unittest.TestCase):
    """callboard.toml, read through callboard/policy.py: the one place every rule lives — each kind of integration's schema, the branches' roles and the tags' phases, what a role inherits and its cap, full and diff mode, the gates, the exit codes every check shares, the menu letters, and callboard/plan.py's board from it."""

    def starter(self, **data):
        """callboard/starter.toml as a Config, with ``data`` laid over its top-level tables."""
        import tomllib

        from callboard import policy
        with open(os.path.join(DEVLIB, "starter.toml"), "rb") as fh:
            got = tomllib.load(fh)
        for k, v in data.items():
            got[k] = v
        return policy.Config(os.path.join(ROOT, "callboard.toml"), got)

    def test_every_kind_of_integration_has_a_schema_and_the_files_check_clean(self):
        from callboard import policy
        for kind in policy.KIND_FILES:
            sch = policy.schema(kind)
            self.assertEqual(sch.kind, kind)
            self.assertTrue(sch.settings, kind)
            for name, s in sch.settings.items():
                self.assertIn(s.kind, policy.KINDS, (kind, name))
                self.assertTrue(s.doc, (kind, name))
                self.assertNotIn(name, (*policy.BUILTIN_ROLES, "diff", "level"), (kind, name))   # (a setting can't be named like a role's table)
        for path in (os.path.join(ROOT, "callboard.toml"), os.path.join(DEVLIB, "starter.toml")):
            self.assertEqual(policy.Config(path).check(), [], path)
        with self.assertRaises(policy.ConfigError):
            self.starter(unit={"failures": "loud"}).check()
        with self.assertRaises(policy.ConfigError):
            self.starter(unit={"nothing": "fail"}).check()
        with self.assertRaises(policy.ConfigError):
            self.starter(coverage={"settled": "high"}).check()
        with self.assertRaises(policy.ConfigError):
            self.starter(branches={"main": {"role": "boss"}}).check()
        import subprocess
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "policy.py"), "check", "--repo", ROOT], capture_output=True, text=True, timeout=60)
        self.assertEqual((got.returncode, got.stdout.strip()), (0, f"{os.path.join(ROOT, 'callboard.toml')}: ok"), got.stderr)

    def test_branches_have_roles_and_tags_have_phases(self):
        from callboard import policy
        cfg = self.starter()
        self.assertEqual([cfg.branch_role(b) for b in ("main", "master", "dev", "hotfix/x", "feature/x", "topic")],
                         ["release", "release", "development", "hotfix", "feature", "feature"])
        self.assertEqual(cfg.branch_role(""), "feature")   # (not a checkout, no branch: "*")
        cfg = self.starter(branches={"preset": "dev-main", "main": {"role": "release"}, "release/*": {"role": "release-line"},
                                     "release/2.*": {"role": "freeze"}, "*": {"role": "development"}})
        self.assertEqual([cfg.branch_role(b) for b in ("release/1.0", "release/2.1", "anything")], ["release-line", "freeze", "development"])   # (the most specific wins)
        cfg = self.starter()
        self.assertEqual([cfg.tag_phase(t) for t in ("v1.2.0", "v1.2.0-rc.3", "v1.2.0-beta.1", "v1.2.0-alpha.2", "nightly")],
                         [("release", "1.2.0"), ("freeze", "1.2.0"), ("preview", "1.2.0"), ("alpha", "1.2.0"), ("", "")])
        self.assertEqual([cfg.phase_role(p) for p in ("preview", "freeze", "alpha")], ["preview", "freeze", ""])   # (an alpha changes nothing)
        self.assertEqual(cfg.branches_of("development"), ["dev"])
        self.assertEqual(cfg.role_chain("preview"), ["release", "preview"])
        self.assertEqual(cfg.role_chain("feature"), ["development", "feature"])
        self.assertEqual((cfg.role_cap("preview"), cfg.role_cap("release")), ("warn", ""))
        self.assertEqual((cfg.gate("push")["diff"], cfg.gate("release")["diff"], cfg.gate("merge")["github"]), (True, False, True))
        with self.assertRaises(policy.ConfigError):
            cfg.gate("deploy")
        # a pre-release tag holds its phase only while it's the code's version ([config] version_file): a beta of 0.16.0
        # says nothing about 0.16.22, however new it is among the tags
        import subprocess
        repo = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        os.makedirs(os.path.join(repo, "plexcache"))
        with open(os.path.join(repo, "plexcache", "__init__.py"), "w", encoding="utf-8") as fh:
            fh.write('__version__ = "0.16.0"\n')
        g = lambda *a: subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True, text=True)
        g("init", "-q", "-b", "dev")
        g("-c", "user.name=t", "-c", "user.email=t@x", "commit", "-q", "--allow-empty", "-m", "one")
        g("tag", "v0.16.0-beta.2")
        cfg = policy.Config(os.path.join(repo, "callboard.toml"), {**self.starter().data, "config": {"version": 1, "version_file": "plexcache/__init__.py"}})
        self.assertEqual(cfg.version(), "0.16.0")
        self.assertEqual(policy.phase_tag(repo, cfg, "HEAD"), "v0.16.0-beta.2")   # (the beta of this very version: its preview)
        with open(os.path.join(repo, "plexcache", "__init__.py"), "w", encoding="utf-8") as fh:
            fh.write('__version__ = "0.16.22"\n')
        self.assertEqual(policy.phase_tag(repo, cfg, "HEAD"), "")   # (dev has moved on: no phase)
        self.assertEqual(policy.context(cfg=cfg, repo=repo).phase, "")
        no_file = policy.Config(os.path.join(repo, "callboard.toml"), {**self.starter().data, "config": {"version": 1}})
        self.assertEqual((no_file.version(), policy.phase_tag(repo, no_file, "HEAD")), ("", "v0.16.0-beta.2"))   # (no version named: the tag as it stands)

    def test_a_roles_rules_are_laid_over_the_ones_it_inherits(self):
        from callboard import policy
        cfg = self.starter()
        ctx = lambda role, diff=False: policy.Context(role=role, diff=diff, base="HEAD~1" if diff else "")
        self.assertEqual([cfg.rules("unit", ctx(r)).level("warnings") for r in ("development", "feature", "release", "hotfix", "preview")],
                         ["info", "info", "fail", "fail", "warn"])   # (hotfix inherits release's; a preview is capped at a warning)
        self.assertEqual([cfg.rules("future", ctx(r)).level("failures") for r in ("development", "release")], ["fail", "off"])
        r = cfg.rules("coverage", ctx("release"))
        self.assertEqual((r.value("settled"), r.value_level("settled"), r.value("every_line"), r.value_level("every_line"), r.value("each_file")),
                         (98, "warn", 98, "fail", 90))   # (a number's level: the integration's, or its own {value, level})
        self.assertEqual((r.value("changed"), r.skipped("every_line")), (None, False))
        d = cfg.rules("coverage", ctx("release", diff=True))
        self.assertEqual((d.value("changed"), d.skipped("every_line"), d.skipped("each_file"), d.value("settled")), (90, True, True, 98))   # (full-only rules are skipped in diff mode, and said so)
        self.assertIn("every_line: skipped in diff mode", d.said())
        i = cfg.rules("i18n", ctx("release"))
        self.assertEqual((i.target_for("targets", "fr"), i.targets_level("targets"), i.level("unused")), (100, "fail", "fail"))
        self.assertEqual((cfg.rules("i18n", ctx("development")).target_for("targets", "fr"), cfg.rules("i18n", ctx("preview")).targets_level("targets")), (0, "warn"))
        self.assertEqual([cfg.rules("upkeep", ctx(r)).text("move") for r in ("development", "release", "feature", "hotfix")], ["all", "minor", "none", "minor"])
        self.assertEqual(cfg.rules("release", ctx("development")).items("manual_items"), ["Read the release notes through", "Check the README's screenshots still match"])
        self.assertEqual((cfg.rules("audit", ctx("release", diff=True)).level("changed"), cfg.rules("audit", ctx("development", diff=True)).level("changed")), ("fail", "warn"))
        with self.assertRaises(KeyError):   # (a tool asking for a setting its schema hasn't got: the tool's mistake, not the file's)
            cfg.rules("unit", ctx("development")).level("nothing")

    def test_the_context_is_what_every_check_is_told(self):
        from callboard import policy
        cfg = self.starter()
        ctx = policy.context(cfg=cfg, env={"CALLBOARD_ROLE": "release", "CALLBOARD_BRANCH": "main", "CALLBOARD_PHASE": "freeze", "CALLBOARD_TAG": "v1.0.0-rc.1",
                                           "CALLBOARD_DIFF": "1", "CALLBOARD_GATE": "push", "CALLBOARD_BASE": "origin/main", "CALLBOARD_CODE": "local"})
        self.assertEqual((ctx.role, ctx.branch, ctx.phase, ctx.tag, ctx.diff, ctx.gate, ctx.base, ctx.mode), ("release", "main", "freeze", "v1.0.0-rc.1", True, "push", "origin/main", "diff"))
        env = ctx.env()
        self.assertEqual(sorted(env), ["CALLBOARD_BASE", "CALLBOARD_BRANCH", "CALLBOARD_CODE", "CALLBOARD_CONFIG", "CALLBOARD_DIFF", "CALLBOARD_GATE", "CALLBOARD_PHASE", "CALLBOARD_ROLE", "CALLBOARD_TAG"])
        self.assertEqual(policy.context(cfg=cfg, env=env).__dict__ | {"root": "", "config": ""}, ctx.__dict__ | {"root": "", "config": ""})   # (round trip: nothing asked of git)
        with self.assertRaises(policy.ConfigError):
            policy.context(cfg=cfg, env={"CALLBOARD_ROLE": "boss"})

    def test_exit_codes_and_the_worst_level(self):
        from callboard import policy
        self.assertEqual((policy.PASS, policy.FAIL, policy.BROKEN, policy.INFO, policy.WARN, policy.NOTRUN), (0, 1, 2, 3, 4, 5))
        self.assertEqual([policy.exit_code(lv) for lv in ([], ["info"], ["info", "warn"], ["warn", "fail", "info"], ["off"])], [0, 3, 4, 1, 0])
        self.assertEqual(policy.exit_code(["fail"], broken=True), 2)
        self.assertEqual([policy.worst(lv) for lv in ([], ["info", "warn"], ["fail", "info"])], ["off", "warn", "fail"])
        self.assertEqual([policy.state_of(rc) for rc in range(7)], ["pass", "fail", "fail", "info", "warn", "notrun", "fail"])

    def test_the_letters_follow_the_menu(self):
        from callboard import policy
        self.assertEqual(policy.letters(["Hub", "Sync", "Python Validation", "Security Audit", "Style Approval", "Translations", "Tests"]),
                         ["h", "s", "v", "e", "t", "n", ""])   # (p, a and r are the board's, never a page's; a title whose letters are all taken: no key)
        self.assertEqual(policy.letters(["Hub", "Sync", "Translations", "Style Approval"]), ["h", "s", "t", "y"])   # (menu order: the first takes the letter)
        self.assertEqual(policy.letters(["Hub", "Sync", "Unit Tests"], ["", "", "x"]), ["h", "s", "x"])   # (a letter asked for, when free)
        self.assertEqual(policy.letters(["Hub", "Sync", "Unit Tests"], ["", "", "p"]), ["h", "s", "u"])
        self.assertEqual(policy.letters(["Hi", "Hi", "Hi"]), ["h", "i", ""])   # (none left: no key)

    def test_the_integrations_on_the_board_are_the_ones_set_up(self):
        from callboard import policy
        folder = tempfile.mkdtemp(dir=TMP)
        path = _toml(folder, unit="echo 1 test passed", types="echo 0 errors", audit="echo 0 findings", style="echo looks approved")
        cfg = policy.Config(path)
        self.assertEqual([i["id"] for i in cfg.integrations()], ["unit", "types", "audit", "style"])
        cfg.data["integrations"]["audit"]["needs"] = ["dev/audit.toml"]   # (a file it needs that isn't here: not set up, hidden)
        self.assertEqual([i["id"] for i in cfg.integrations()], ["unit", "types", "style"])
        self.assertEqual([(i["id"], i["enabled"], i["ready"]) for i in cfg.integrations(all_=True) if i["id"] == "audit"], [("audit", True, False)])
        cfg.data["integrations"]["types"]["enabled"] = False
        cfg.data["integrations"]["more"] = {"title": "More Checks", "kind": "checks", "cmd": "echo more", "after": ["unit"], "letter": "m"}
        self.assertEqual([(i["id"], i["letter"]) for i in cfg.integrations()], [("unit", "u"), ("style", "w"), ("more", "m")])   # (letters follow the menu; ``letter`` asks for one)
        self.assertEqual((cfg.integration("types")["enabled"], cfg.integration("types")["letter"]), (False, ""))   # (hidden: no key; the Integrations page still lists it)
        with self.assertRaises(policy.ConfigError):
            cfg.integration("nothing")
        cfg.data["integrations"]["more"]["kind"] = "magic"
        with self.assertRaises(policy.ConfigError):
            cfg.integrations()

    def test_the_plan_is_the_board(self):
        from callboard import plan, policy
        folder = tempfile.mkdtemp(dir=TMP)
        path = _toml(folder, unit="echo 3 tests passed", future="echo future", types="echo 0 errors", coverage="echo covered",
                     i18n="echo translated", upkeep="echo current", style="python3 dev/style.py check")
        cfg = policy.Config(path)
        req = {"want": "check", "code": "local", "src": folder, "root": folder, "config": path, "self": "/x/callboard", "orig_args": ["local"],
               "env": _policy_env("development", CALLBOARD_CONFIG=path), "tty": True, "label": "Local Copy", "commit": "abc", "action": "check",
               "sync": {"id": "sync", "title": "Sync to nas", "cmd": "echo synced", "after": "__AFTER__", "page": "s"}}
        got, ids = plan.build(req, cfg)
        self.assertEqual(ids, ["unit", "future", "types", "coverage", "i18n"])   # (the checks whose result the run's is: not the dependencies, nor the looks)
        self.assertEqual([s["id"] for s in got["sections"]], ["sync", "unit", "future", "types", "coverage", "i18n", "upkeep", "style"])
        self.assertEqual((got["header"], got["role"], got["kind"], got["hub_key"], got["letters"]), (["Local Copy · development"], "development", "run", "h",
                         {"unit": "u", "future": "e", "types": "v", "coverage": "c", "i18n": "t", "upkeep": "d", "style": "w"}))
        unit = got["sections"][1]
        self.assertEqual((unit["cmd"], unit["cwd"], unit["env"]["CALLBOARD_INTEGRATION"], unit["env"]["CALLBOARD_ROLE"], unit["warn"], unit["tell"], unit["not_run_rc"], unit["page"]),
                         ("echo 3 tests passed", folder, "unit", "development", {"rc": 4}, {"rc": 3}, 5, "u"))
        self.assertEqual((got["sections"][2]["stop_with"], got["sections"][4]["after"], got["sections"][0]["after"]), (["unit"], ["unit"], []))
        upkeep = got["sections"][6]
        self.assertEqual((upkeep["cmd"], upkeep["then"]["after"], upkeep["env"]["CALLBOARD_COPY"]), ("export CALLBOARD_UPKEEP=look; echo current", ids, folder))
        self.assertEqual((got["sections"][7]["key"]["key"], got["sections"][7]["then"]["cmd"], got["sections"][7]["finale"]["cmd"]),
                         ("r", "python3 dev/style.py sample", "python3 dev/style.py review --step"))
        # --tests-first: the copy waits for the checks; a passed run: the tests' and checks' blocks only tell, the rest run again
        got, _ = plan.build(req | {"tests_first": True}, cfg)
        self.assertEqual((got["sections"][0]["after"], got["header"]), (ids, ["Local Copy · development · Tests first"]))
        got, ids = plan.build(req | {"want": "passed", "passed": {"when": "just now", "last": {"unit": "3 tests passed"}}, "future_passed": True}, cfg)
        self.assertEqual(ids, ["coverage", "i18n"])
        self.assertEqual([(s["id"], s.get("info", "")) for s in got["sections"]],
                         [("sync", ""), ("unit", "already passed"), ("future", "already passed"), ("types", "already passed"), ("coverage", ""), ("i18n", ""), ("upkeep", ""), ("style", "")])
        self.assertEqual(got["sections"][1]["cmd"], "printf '%s\\n' 'Passed just now · 3 tests passed'")
        self.assertEqual(got["sections"][4]["after"], [])   # (coverage: from what the tests saved, quick)
        got, ids = plan.build(req | {"want": "passed", "passed": {"when": "just now", "last": {}}, "future_passed": False}, cfg)
        self.assertNotIn("future", [s["id"] for s in got["sections"]])   # (the future tests didn't pass: run again)
        # --only one block, --skip-tests, --skip-future, --no-sample, a release's code, a gate in diff mode
        got, ids = plan.build(req | {"only": "types", "sync": None}, cfg)
        self.assertEqual(([s["id"] for s in got["sections"]], ids, got["kind"], got["header"]), (["types"], ["types"], "only", ["Local Copy · development · One block again"]))
        got, ids = plan.build(req | {"skip_tests": True, "sync": None}, cfg)
        self.assertEqual(([s["id"] for s in got["sections"]], ids), (["checks", "upkeep"], []))
        got, ids = plan.build(req | {"skip_future": True, "no_sample": True, "sync": None}, cfg)
        self.assertEqual((got["sections"][1]["info"], ids, got["sections"][-1]["env"]["CALLBOARD_SAMPLE"], "then" in got["sections"][-1]), ("skipped", ["unit", "types", "coverage", "i18n"], "0", False))
        got, _ = plan.build(req | {"env": _policy_env("release", CALLBOARD_CONFIG=path, CALLBOARD_PHASE="freeze", CALLBOARD_TAG="v1.0.0-rc.1"), "sync": None}, cfg)
        self.assertEqual(got["header"], ["Local Copy · freeze (v1.0.0-rc.1)"])   # (a phase names its role: said once)
        got, _ = plan.build(req | {"env": _policy_env("development", diff=True, gate="push", base="origin/dev", CALLBOARD_CONFIG=path), "sync": None, "checks_only": True}, cfg)
        self.assertEqual((got["header"], got["gate"], got["diff"], got["kind"]), (["Local Copy · development · push gate · Diff · Checks only"], "push", True, "checks"))

    def test_the_file_is_written_as_it_is_read(self):
        """dumps (the UI's save) writes a file tomllib reads back the same: tables for the top level and each integration's
        role and diff tables, inline tables for a number with a level and the targets."""
        import tomllib

        from callboard import policy
        with open(os.path.join(DEVLIB, "starter.toml"), "rb") as fh:
            data = tomllib.load(fh)
        text = policy.dumps(data)
        self.assertEqual(tomllib.loads(text), data)
        self.assertIn("\n[coverage.release]\nevery_line = {value = 98, level = \"fail\"}", text)
        self.assertIn("\n[i18n.release]\ntargets = {\"*\" = 100}", text)
        self.assertIn("\n[integrations.unit]\ntitle = \"Unit Tests\"", text)
        self.assertIn('\n[branches."hotfix/*"]\nrole = "hotfix"', text)


    def test_a_project_with_its_own_environment_runs_its_checks_in_it(self):
        """A project with a .venv (or venv) runs its checks as in that environment activated: its bin first on PATH (then
        callboard's, for callboard tool …), VIRTUAL_ENV said — so callboard.toml names python3 and pytest plainly, the same
        on every computer and on GitHub, which has none."""
        import subprocess

        from callboard import plan, policy
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        cfg = policy.Config(_toml(folder, unit="python3 -c 'import sys; print(sys.prefix)'"))
        req = {"want": "checks", "code": "local", "src": folder, "root": folder, "config": cfg.path, "self": "/x/callboard", "orig_args": [],
               "env": _policy_env("development", CALLBOARD_CONFIG=cfg.path), "tty": False, "label": "Local Copy", "commit": "", "action": "check",
               "checks_only": True, "sync": None}
        self.assertNotIn("VIRTUAL_ENV", plan.build(req, cfg)[0]["sections"][0]["env"])   # (none: the Python on the PATH)
        self.assertEqual(plan.venv(folder), "")
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", os.path.join(folder, ".venv")], check=True, timeout=120)
        self.assertEqual(plan.venv(folder), os.path.join(folder, ".venv"))
        env = plan.build(req, cfg)[0]["sections"][0]["env"]
        self.assertEqual(env["VIRTUAL_ENV"], os.path.join(folder, ".venv"))
        parts = env["PATH"].split(os.pathsep)
        self.assertEqual(parts[:2], [os.path.join(folder, ".venv", "bin"), os.path.join(CALLBOARD, "bin")])
        got = subprocess.run(["bash", "-c", "python3 -c 'import sys; print(sys.prefix)'"], env=dict(os.environ, **env), capture_output=True, text=True, timeout=60)
        self.assertEqual(os.path.realpath(got.stdout.strip()), os.path.join(folder, ".venv"))
        # an environment whose Python has gone (made from a Python since uninstalled): said, with how to make it again
        broken = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        os.makedirs(os.path.join(broken, ".venv", "bin"))
        with open(os.path.join(broken, ".venv", "pyvenv.cfg"), "w", encoding="utf-8") as fh:
            fh.write("home = /opt/homebrew/opt/python@3.13/bin\nversion = 3.13.16\n")
        os.symlink("/opt/homebrew/opt/python@3.13/bin/python3.13-gone", os.path.join(broken, ".venv", "bin", "python"))
        bcfg = policy.Config(_toml(broken, unit="python3 -m pytest -q", build="echo 0 findings"))
        secs = {x["id"]: x for x in plan.build(dict(req, src=broken, root=broken, config=bcfg.path), bcfg)[0]["sections"]}
        got = subprocess.run(["sh", "-c", secs["unit"]["cmd"]], capture_output=True, text=True, timeout=20)
        self.assertEqual(got.returncode, policy.BROKEN)
        self.assertEqual(got.stdout.strip(), ".venv can't run: the Python it was made from (/opt/homebrew/opt/python@3.13/bin) isn't there any more. "
                                             "Make it again: python3 -m venv --clear .venv, then install the project's packages into it")
        self.assertEqual(secs["build"]["cmd"], "echo 0 findings")   # (what isn't Python runs as it is)
        # and on the board itself: the block's PATH laid over the install's (never two of one name)
        subprocess.run(["git", "init", "-q", folder], check=True)
        got = subprocess.run([os.path.join(CALLBOARD, "bin", "callboard")], cwd=folder, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL,
                             env=dict(os.environ, CALLBOARD_CONFIG=os.path.join(folder, "none"), XDG_STATE_HOME=os.path.join(folder, "state")))
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertIn(f"Unit Tests: PASSED ({os.path.join(folder, '.venv')})", got.stdout + got.stderr)

    def test_a_command_an_integration_requires_and_isnt_installed_is_said(self):
        """[integrations.<id>] requires: the commands its cmd runs (go, npm, pytest…). One that isn't on this computer is
        said by name in the block, which fails as one that couldn't run, rather than as whatever the shell made of it."""
        import subprocess

        from callboard import plan, policy
        folder = tempfile.mkdtemp(dir=TMP)
        cfg = policy.Config(_toml(folder, unit="echo 1 test passed", types="echo 0 errors"))
        cfg.data["integrations"]["unit"]["requires"] = ["sh"]
        cfg.data["integrations"]["types"]["requires"] = ["sh", "no-such-tool-here", "nor-this-one"]
        self.assertEqual([(i["id"], i["missing"]) for i in cfg.integrations()], [("unit", []), ("types", ["no-such-tool-here", "nor-this-one"])])
        req = {"want": "checks", "code": "local", "src": folder, "root": folder, "config": cfg.path, "self": "/x/callboard", "orig_args": [],
               "env": _policy_env("development", CALLBOARD_CONFIG=cfg.path), "tty": False, "label": "Local Copy", "commit": "", "action": "check",
               "checks_only": True, "sync": None}
        the_plan, _ids = plan.build(req, cfg)
        by = {sec["id"]: sec for sec in the_plan["sections"]}
        self.assertEqual(by["unit"]["cmd"], "echo 1 test passed")
        got = subprocess.run(["sh", "-c", by["types"]["cmd"]], capture_output=True, text=True, timeout=20)
        self.assertEqual((got.returncode, got.stdout.strip()), (policy.BROKEN, "Python Validation needs no-such-tool-here and nor-this-one, which "
                                                                "aren't installed on this computer (callboard.toml: [integrations.types] requires)"))
        cfg.data["integrations"]["unit"]["requires"] = ["rm -rf"]
        with self.assertRaises(policy.ConfigError):
            cfg.integrations()

    def test_the_local_file_is_laid_over_and_no_gate_reads_it(self):
        """callboard.local.toml, this computer's own beside callboard.toml: its tables laid over the committed file's (more
        integrations, other rules), for the board and the UI here. A gate reads callboard.toml alone (CALLBOARD_GATE, GitHub,
        CALLBOARD_LOCAL=0), so what's pushed is held to what's committed. A project with the local file alone is set up
        on this computer only: its checks run, it has no gate."""
        from callboard import policy
        self.assertEqual(policy.laid({"a": {"x": 1, "y": 2}, "b": 1}, {"a": {"y": 3}, "c": 4}), {"a": {"x": 1, "y": 3}, "b": 1, "c": 4})
        folder = tempfile.mkdtemp(dir=TMP)
        path = _toml(folder, unit="echo 1 test passed", types="echo 0 errors")
        with open(os.path.join(folder, policy.LOCAL), "w", encoding="utf-8") as fh:
            fh.write('[integrations.audit]\ntitle = "Security Audit"\nkind = "audit"\ncmd = "echo 0 findings"\n\n'
                     '[audit]\nfindings = "warn"\n\n[unit]\nskipped = "fail"\n')
        with mock.patch.dict(os.environ, {"CALLBOARD_GATE": "", "GITHUB_ACTIONS": "", "CALLBOARD_LOCAL": ""}):
            cfg = policy.Config(path)
            self.assertEqual([(i["id"], i["local"]) for i in cfg.integrations()], [("unit", False), ("types", False), ("audit", True)])
            self.assertEqual(cfg.rules("unit", policy.Context(role="development")).level("skipped"), "fail")
            self.assertEqual(cfg.check(), [])
            self.assertNotIn("audit", cfg.own["integrations"])   # (the file as it is: what the UI edits and saves)
            self.assertEqual(policy.save(cfg, cfg.own), _read(path, encoding="utf-8"))   # (saved: nothing of the local file in it)
            self.assertEqual(policy.find_file(folder), os.path.realpath(path))
            for env in ({"CALLBOARD_GATE": "push"}, {"GITHUB_ACTIONS": "true"}, {"CALLBOARD_LOCAL": "0"}):
                with mock.patch.dict(os.environ, env):
                    held = policy.Config(path)
                    self.assertEqual([i["id"] for i in held.integrations()], ["unit", "types"], env)
                    self.assertEqual(held.rules("unit", policy.Context(role="development")).level("skipped"), "info", env)
            # the local file alone: a project set up on this computer only
            alone = tempfile.mkdtemp(dir=TMP)
            os.replace(_toml(alone, unit="echo 1 test passed"), os.path.join(alone, policy.LOCAL))
            found = policy.find_file(alone)
            self.assertEqual(os.path.basename(found), policy.LOCAL)
            only = policy.Config(found)
            self.assertTrue(only.local_only)
            self.assertEqual([(i["id"], i["local"]) for i in only.integrations()], [("unit", True)])
            self.assertEqual(policy.find_file(alone, local=False), "")   # (nothing committed: no gate has anything to read)
            with mock.patch.dict(os.environ, {"CALLBOARD_GATE": "push"}):
                self.assertEqual(policy.find_file(alone), "")


class InstallTests(unittest.TestCase):
    """callboard in a project (callboard/install.py): set up only where someone runs callboard init — to ship (callboard.toml,
    the hook), on this computer alone (callboard.local.toml, nothing in git, no hook), in a project that came with it
    (the hook), made yours (the local file over it) — and taken out again."""

    def repo(self, **files: str) -> str:
        import subprocess
        folder = tempfile.mkdtemp(dir=TMP)
        subprocess.run(["git", "init", "-q", "-b", "main", folder], check=True)
        for rel, text in files.items():
            rel = rel.replace("__", "/")
            os.makedirs(os.path.dirname(os.path.join(folder, rel)) or folder, exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        return os.path.realpath(folder)

    def run_in(self, folder: str, *args: str) -> tuple[int, str]:
        import subprocess
        got = subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), *args], cwd=folder, capture_output=True, text=True, timeout=60,
                             stdin=subprocess.DEVNULL)
        return got.returncode, got.stdout + got.stderr

    def test_what_a_project_has_is_found(self):
        from callboard import install
        py = self.repo(**{"pyproject.toml": "[tool.pytest.ini_options]\n", "pkg__a.py": "", "tests__test_a.py": "", ".github__workflows__ci.yml": "on: push\n"})
        self.assertEqual([(i["id"], i["cmd"], i["requires"]) for i in install.detect(py)],
                         [("unit", "python3 -m pytest -q", ["python3"]), ("types", "callboard tool typecheck", ["python3", "npx"]),
                          ("build", "callboard tool buildcheck", [])])
        plain = self.repo(**{"tests__test_a.py": ""})
        self.assertEqual([(i["id"], i["cmd"]) for i in install.detect(plain)], [("unit", "python3 -m unittest discover -s tests"), ("types", "callboard tool typecheck")])
        go = self.repo(**{"go.mod": "module x\n", "main.go": "package main\n", "package.json": '{"scripts": {"test": "node --test"}}'})
        self.assertEqual([(i["id"], i["kind"], i["cmd"], i["requires"]) for i in install.detect(go)],
                         [("unit", "tests", "go test ./...", ["go"]), ("vet", "checks", "go vet ./...", ["go"]), ("node", "tests", "npm test", ["npm"])])
        self.assertEqual(install.detect(self.repo(**{"README.md": "hi\n", "package.json": '{"scripts": {"test": "echo \\"Error: no test specified\\" && exit 1"}}'})), [])
        self.assertEqual(install.branches(py), {"preset": "github-flow", "main": {"role": "development"}, "*": {"role": "feature"}})

    def test_set_up_to_ship_or_here_only_and_taken_out(self):
        from callboard import policy
        # to ship: callboard.toml (what was found, each rule the starter's), and the hook
        ship = self.repo(**{"tests__test_a.py": "", "run.sh": "echo hi\n"})
        rc, out = self.run_in(ship, "init", "--yes")
        self.assertEqual(rc, 0, out)
        cfg = policy.Config(os.path.join(ship, "callboard.toml"), local=False)
        self.assertEqual(cfg.check(), [])
        self.assertEqual([i["id"] for i in cfg.integrations()], ["unit", "types", "build"])
        self.assertEqual(cfg.rules("unit", policy.Context(role="development")).level("failures"), "fail")
        hook = os.path.join(ship, ".git", "hooks", "pre-push")
        self.assertIn("exec callboard gate push", _read(hook, encoding="utf-8"))
        self.assertTrue(os.access(hook, os.X_OK))
        self.assertFalse(os.path.exists(os.path.join(ship, "callboard.local.toml")))
        # it came with it: nothing written again, the hook alone (asked: without a terminal, the default)
        text = _read(os.path.join(ship, "callboard.toml"), encoding="utf-8")
        os.remove(hook)
        rc, out = self.run_in(ship, "init")
        self.assertEqual(rc, 0, out)
        self.assertIn("this project comes with callboard", out)
        self.assertEqual(_read(os.path.join(ship, "callboard.toml"), encoding="utf-8"), text)
        self.assertTrue(os.path.exists(hook))
        # made yours: the local file over it, empty, out of git's sight
        rc, out = self.run_in(ship, "init", "--local")
        self.assertEqual(rc, 0, out)
        self.assertIn("/callboard.local.toml", _read(os.path.join(ship, ".git", "info", "exclude"), encoding="utf-8").split("\n"))
        self.assertEqual(policy.Config(os.path.join(ship, "callboard.toml"), local=True).local, {})
        import subprocess
        self.assertNotIn("callboard.local.toml", subprocess.run(["git", "status", "--short"], cwd=ship, capture_output=True, text=True).stdout)
        # a hook of the project's own is never written over
        with open(hook, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\necho mine\n")
        rc, out = self.run_in(ship, "hook", "install")
        self.assertIn("a hook of your own: left as it is", out)
        rc, out = self.run_in(ship, "remove", "--yes")
        self.assertIn("isn't callboard's: left as it is", out)
        self.assertTrue(os.path.exists(hook))
        self.assertTrue(os.path.exists(os.path.join(ship, "callboard.toml")))   # (the project's, committed: never removed here)
        # here only: the local file is the whole setup; no callboard.toml, no hook, nothing git sees
        here = self.repo(**{"go.mod": "module x\n", "main.go": "package main\n"})
        rc, out = self.run_in(here, "init", "--local", "--yes")
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(n for n in os.listdir(here) if n.startswith("callboard")), ["callboard.local.toml"])
        self.assertFalse(os.path.exists(os.path.join(here, ".git", "hooks", "pre-push")))
        self.assertNotIn("callboard", subprocess.run(["git", "status", "--short"], cwd=here, capture_output=True, text=True).stdout)
        only = policy.Config(os.path.join(here, "callboard.local.toml"))
        self.assertEqual((only.check(), [i["id"] for i in only.integrations()]), ([], ["unit", "vet"]))
        rc, out = self.run_in(here, "remove", "--yes")   # (--yes: each answer's default — the local file isn't in git, so it's kept unless you say)
        self.assertIn("callboard.local.toml kept", out)
        self.assertEqual(self.run_in(here, "init", "--everything")[0], 2)


class GateTests(unittest.TestCase):
    """callboard/gate.py: the checks run as a moment in the code's life holds them (push, merge, release), by hand, from the pre-push hook and on GitHub alike, and what GitHub's workflows ask of callboard.toml."""

    def project(self, **cmds):
        """A project in git on dev, with a callboard.toml of the integrations given: (folder, git, env for a run there)."""
        import subprocess
        folder = tempfile.mkdtemp(dir=TMP)
        git = lambda *a: subprocess.run(["git", "-C", folder, *a], check=True, capture_output=True, text=True,
                                        env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")).stdout
        git("init", "-q", "-b", "dev")
        _toml(folder, **cmds)
        git("add", "-A")
        git("commit", "-qm", "one")
        env = dict(os.environ, XDG_STATE_HOME=os.path.join(folder, "state"), CALLBOARD_CONFIG="")
        for k in ("PLEXCACHE_PROGRESS", "CALLBOARD_RUNS", "GITHUB_ACTIONS", "GITHUB_EVENT_NAME", "GITHUB_REF", "GITHUB_REF_TYPE", "GITHUB_REF_NAME"):
            env.pop(k, None)
        return folder, git, env

    def test_what_github_asks(self):
        """callboard/gate.py --outputs: the config job's outputs — whether GitHub runs the gates ([github] enabled), which gate
        this event is (a pull request the merge gate, a tag the release gate, else the push gate), and whether it runs:
        true, false, or warn (reported, never blocking)."""
        import tomllib

        from callboard import gate, policy
        with open(os.path.join(DEVLIB, "starter.toml"), "rb") as fh:
            data = tomllib.load(fh)
        cfg = policy.Config(os.path.join(ROOT, "callboard.toml"), data)
        self.assertEqual(gate.github_config(cfg), {"enabled": False, "push": False, "merge": True, "release": True})   # (the starter: off until switched on)
        self.assertEqual([gate.event_gate(e) for e in ({}, {"GITHUB_EVENT_NAME": "pull_request"}, {"GITHUB_EVENT_NAME": "pull_request_target"},
                                                       {"GITHUB_EVENT_NAME": "push", "GITHUB_REF_TYPE": "tag"}, {"GITHUB_REF": "refs/tags/v1.0.0"}, {"GITHUB_EVENT_NAME": "workflow_dispatch"})],
                         ["push", "merge", "merge", "release", "release", "push"])
        self.assertEqual(gate.outputs(cfg, {"GITHUB_EVENT_NAME": "pull_request"}), {"enabled": "false", "gate": "merge", "run": "false"})
        data["github"]["enabled"] = True
        data["gates"]["push"]["github"] = "warn"
        self.assertEqual(gate.outputs(cfg, {}), {"enabled": "true", "gate": "push", "run": "warn"})
        self.assertEqual(gate.outputs(cfg, {"GITHUB_EVENT_NAME": "pull_request"}), {"enabled": "true", "gate": "merge", "run": "true"})
        data["gates"]["release"]["github"] = False
        self.assertEqual(gate.outputs(cfg, {"GITHUB_REF_TYPE": "tag"}), {"enabled": "true", "gate": "release", "run": "false"})

    @unittest.skipUnless(shutil.which("git"), "no git here")
    def test_a_gate_runs_the_board_as_the_moment_holds_it(self):
        """python3 callboard/gate.py push: the blocks callboard.toml turns on, as the board runs them, in the gate's context (its
        role, diff mode when [gates.push] says so); the verdict the exit code — a warning passes, a failure doesn't.
        --ci: skipped when [github] says so; a "warn" gate reports and exits 0."""
        import subprocess
        folder, git, env = self.project(unit="echo 2 tests passed", types="echo 1 warning; exit 4", build="echo 1 error; exit 1")
        run = lambda *args, **more: subprocess.run([sys.executable, os.path.join(DEVLIB, "gate.py"), *args], cwd=folder, env=dict(env, **more),
                                                   capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        got = run("push")
        self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
        self.assertIn("Dev · development · push gate · Diff · Checks only", got.stdout)
        self.assertIn("push gate (diff mode, development): FAILED: build", got.stdout)
        self.assertIn("Python Validation: CHECK ABOVE (1 warning)", got.stdout)
        got = run("push", "--ci")   # ([github] enabled = false: skipped, blocking nothing)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertIn("the push gate is skipped on GitHub (callboard.toml: [github] enabled = false)", got.stdout)
        toml = _read(os.path.join(folder, "callboard.toml"), encoding="utf-8")
        with open(os.path.join(folder, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write(toml.replace("enabled = false", "enabled = true").replace('github = false', 'github = "warn"'))
        got = run("push", "--ci")
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertIn("(reported only: [gates.push] github = \"warn\")", got.stdout)
        got = run("merge", "--ci")   # (a merge gate: the code judged as the branch it's going to — main, a release's)
        self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
        self.assertIn("merge gate (diff mode, release): FAILED: build", got.stdout)
        git("checkout", "-q", "-b", "main")
        git("tag", "-a", "-m", "rc", "v1.0.0-rc.1")
        got = run("release", "--ci")   # (a release candidate: the freeze, the whole codebase)
        self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
        self.assertIn("release gate (full mode, freeze, freeze v1.0.0-rc.1): FAILED: build", got.stdout)
        got = run("deploy")
        self.assertEqual(got.returncode, 2)
        records = sorted(os.listdir(os.path.join(folder, "state", "callboard", "runs")))
        self.assertEqual(len(records), 4)   # (each run a record, like callboard's own)
        with open(os.path.join(folder, "state", "callboard", "runs", records[-1], "plan.json"), encoding="utf-8") as fh:
            plan = json.load(fh)
        self.assertEqual((plan["gate"], plan["diff"], plan["phase"], plan["tag"], [s["id"] for s in plan["sections"]]), ("release", False, "freeze", "v1.0.0-rc.1", ["unit", "types", "build"]))


    def test_a_board_taller_than_the_terminal_still_draws_over_itself(self):
        """The board is drawn again over itself by going back up the lines it took, and a terminal goes back up no further
        than its top line: a board taller than the screen left a copy of itself in the scrollback at every frame (hundreds
        of them, a run's output unreadable). So it never takes more than the screen's height less a line — the blank lines
        between blocks given up first, then the lines under the blocks that are done and passed, then under every block
        but the running and failed ones, then under all of them, and at last the blocks that don't fit, counted."""
        from callboard import board
        folder = tempfile.mkdtemp(dir=TMP)
        logs = os.path.join(folder, "logs")
        os.makedirs(logs)
        plan = {"header": ["Local Copy on Dev"], "sections": [{"id": f"s{i}", "title": f"Block {i}", "cmd": "true"} for i in range(12)]}
        b = board.Board(plan, logs, tty=True)
        for sec in b.sections:
            self.addCleanup(sec.out.close)
        b.sections[0].state = "running"
        b.sections[1].state = "fail"
        for sec in b.sections[2:]:
            sec.state = "pass"
        plain = lambda text: board.ANSI.sub("", text)
        for rows, ok in ((60, 2 + 12 * 4), (50, 2 + 12 * 3), (30, 2 + 3 + 3 + 10), (14, 14 - 1)):
            with mock.patch.object(board.shutil, "get_terminal_size", return_value=os.terminal_size((80, rows))), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                b.drawn = 0
                b.frame()
            self.assertLessEqual(b.drawn, rows - 1, rows)
            self.assertEqual(b.drawn, ok, rows)
            drawn = [plain(x) for x in out.getvalue().split("\n") if plain(x).strip()]
            self.assertTrue(any("Block 11" in x for x in drawn) or rows == 14, rows)   # (every block, while each can have a line)
        self.assertIn("more below: a taller terminal shows them", out.getvalue())
        # the next frame goes back up just the lines this one took
        with mock.patch.object(board.shutil, "get_terminal_size", return_value=os.terminal_size((80, 14))), contextlib.redirect_stdout(io.StringIO()) as out:
            b.frame()
        self.assertTrue(out.getvalue().startswith("\033[13F"), out.getvalue()[:10])
        # the header's tally (done / blocks) stays however many keys there are: the keys are cut short beside it
        b.offered = [{"key": k, "does": "Something with a long name"} for k in "abcdefg"]
        with mock.patch.object(board.shutil, "get_terminal_size", return_value=os.terminal_size((80, 60))), contextlib.redirect_stdout(io.StringIO()) as out:
            b.drawn = 0
            b.frame()
        keys = next(plain(x) for x in out.getvalue().split("\n") if "[a]" in plain(x))
        self.assertIn("10 / 12", keys)
        self.assertIn("…", keys)

    def test_a_failed_block_that_said_nothing_under_its_bar_says_what_it_printed_last(self):
        """A tool that sent an empty line for under its bar and then failed: its block and its line in the Issues say what
        it printed last ("The image doesn't build…"), not a bare "failed"; one that printed nothing at all says so, with
        its exit code and command."""
        from callboard import board
        from callboard.progress import FEED
        folder = tempfile.mkdtemp(dir=TMP)
        s = board.Section({"id": "future", "title": "Previews", "cmd": "dev/future.py"}, folder)
        self.addCleanup(s.out.close)
        s.state = "running"
        s.line(FEED + json.dumps({"bar": "main", "done": 0, "total": 3, "bad": 0, "label": "the image", "ticking": False}))
        s.line(FEED + json.dumps({"said": ""}))
        s.line("The image doesn't build on python:3.16.0a2-slim-trixie")
        s.state, s.rc = "fail", 1
        b = board.Board({"sections": []}, folder, tty=False)
        self.assertEqual(b.found(s)[0]["text"], "The image doesn't build on python:3.16.0a2-slim-trixie")
        self.assertIn("The image doesn't build", board.ANSI.sub("", s.lines(100)[2]))
        quiet = board.Section({"id": "q", "title": "Quiet", "cmd": "exit 7"}, folder)
        self.addCleanup(quiet.out.close)
        quiet.state, quiet.rc = "fail", 7
        self.assertEqual(b.found(quiet)[0]["text"], "failed and printed nothing (exit 7: exit 7)")


class CheckToolTests(unittest.TestCase):
    """The check tools' shared code (callboard/checks.py): every check tool at its version in tools.toml, fetched by it, its findings said one way, the board's bar and the result line its."""

    WRAPPERS = ("typecheck.py", "buildcheck.py")   # (each check tool's section on callboard's board, run through callboard/checks.py)

    def test_result_line_and_exit_code(self):
        from callboard import checks
        from callboard.checks import Check, Finding, Outcome
        clean = Check("A", lambda: Outcome("A", "1.0", []))
        found = Check("B", lambda: Outcome("B", "2.0", [Finding("B", "x.sh", 1, 2, "warning", "m", "SC1")]))
        broken = Check("C", lambda: Outcome("C", "3.0", None, "C couldn't be fetched: no network"))
        def run(*cs, github=False):   # (where it runs pinned: on GitHub's runners a finding is annotated on its line too)
            out = io.StringIO()
            with mock.patch.dict(os.environ, {"PLEXCACHE_PROGRESS": ""}), mock.patch.object(checks, "ON_GITHUB", github):
                return checks.run(list(cs), stream=out), out.getvalue().splitlines()
        self.assertEqual(run(clean), (0, ["0 A findings"]))
        self.assertEqual(run(clean, found), (4, ["  x.sh:1:2 - warning: m (B SC1)", "0 A findings · 1 B finding"]))   # (a warning: held as one, exit 4)
        self.assertEqual(run(clean, found, github=True), (4, ["  x.sh:1:2 - warning: m (B SC1)", "::warning file=x.sh,line=1,col=2,title=B SC1::m",
                                                               "0 A findings · 1 B finding"]))
        self.assertEqual(run(found, broken), (2, ["  x.sh:1:2 - warning: m (B SC1)", "  C couldn't be fetched: no network",
                                                   "1 B finding · C didn't run"]))
        # one that counts its findings as they're held (pyright): its line says what's printed above it — a warning the
        # rules fail is an error there, and counted as one, never "0 errors · 1 warning" under a line that says error
        held = Check("E", lambda: Outcome("E", "5.0", [Finding("E", "z.py", 2, 3, "warning", "w", "reportX", level="fail")], by_level=True))
        self.assertEqual(run(held), (1, ["  z.py:2:3 - error: w (E reportX)", "1 error · 0 warnings"]))
        # a tool whose findings don't fail it (pyright's information notes) says its own facts
        notes = Check("D", lambda: Outcome("D", "4.0", [Finding("D", "y.py", 1, 1, "information", "n")], facts=["0 errors"], failed=False))
        self.assertEqual(run(notes), (3, ["  y.py:1:1 - information: n (D)", "0 errors"]))   # (a note: exit 3, told on the board, nothing failed)

    def test_two_checks_wanting_one_tool_fetch_it_once(self):
        """Build Validation's ShellCheck and actionlint (which hands ShellCheck each step's script) both want ShellCheck, in
        threads of one run: the first fetches it, the second waits and finds it there; neither's download is the other's."""
        from callboard import checks
        tool = {"name": "T", "version": "1.0", "get": "release", "url": "https://example.invalid/{asset}",
                "assets": {checks.platform(): "t"}, "sha256": {checks.platform(): hashlib.sha256(b"#!/bin/sh\n").hexdigest()}}
        gate, fetched = threading.Event(), []

        def fetch(url):
            fetched.append(url)
            gate.wait(10)
            return b"#!/bin/sh\n"
        with tempfile.TemporaryDirectory() as d, mock.patch.object(checks, "CACHE", d), \
                mock.patch.object(checks, "tools", return_value={"t": tool}), mock.patch.object(checks, "fetch", fetch):
            got = []
            threads = [threading.Thread(target=lambda: got.append(checks.command("t"))) for _ in range(3)]
            for t in threads:
                t.start()
            threading.Timer(0.3, gate.set).start()
            for t in threads:
                t.join(20)
            exe = os.path.join(d, f"t-1.0-{checks.platform()}", "t")
            self.assertEqual(got, [([exe], "")] * 3)
            self.assertEqual(len(fetched), 1)
            self.assertEqual(os.listdir(d), [os.path.basename(os.path.dirname(exe))])   # (no download left half made)

    def test_a_tool_just_fetched_and_still_busy_is_waited_for(self):
        """'Text file busy': another check's subprocess, started while the download was written, holds it open a moment."""
        import errno
        import subprocess

        from callboard import checks
        done = subprocess.CompletedProcess(["t"], 0, "[]", "")
        busy = OSError(errno.ETXTBSY, "Text file busy")
        with mock.patch("subprocess.run", side_effect=[busy, busy, done]) as run, mock.patch("time.sleep"):
            self.assertEqual(checks.json_out(["t"]), ([], done))
        self.assertEqual(run.call_count, 3)
        with mock.patch("subprocess.run", side_effect=FileNotFoundError(errno.ENOENT, "gone")), mock.patch("time.sleep"):
            self.assertRaises(FileNotFoundError, checks.call, ["t"])   # (any other failure is said as it is)

    def test_the_bar_counts_the_files_checked(self):
        """On callboard's board a check tool's bar is the files its checks read, each counted once every check that reads it is
        done (a file two tools read: when the second ends); a check that doesn't say what it reads: the checks done."""
        from callboard import checks
        from callboard.checks import Check, Outcome
        self.assertEqual(checks.project_files("tools.toml", under=("callboard",)), ["callboard/tools.toml"])
        self.assertIn("callboard/checks.py", checks.project_files("*.py", under=("callboard",)))
        self.assertNotIn("callboard/checks.py", checks.project_files("*.py", skip=("callboard",)))
        gate = threading.Event()

        def slow():
            gate.wait(10)
            return Outcome("B", "2.0", [])
        a = Check("A", lambda: Outcome("A", "1.0", []), lambda: ["x.py", "y.py"])
        b = Check("B", slow, lambda: ["y.py", "z.sh"])
        out = io.StringIO()
        sent = []

        def run(cs):
            with mock.patch.dict(os.environ, {"PLEXCACHE_PROGRESS": "feed"}):
                return checks.run(cs, stream=out)
        with mock.patch("callboard.progress.Progress._feed", lambda self: sent.append((self.done, self.total, self.unit))):
            threading.Timer(0.3, gate.set).start()
            self.assertEqual(run([a, b]), 0)
            self.assertEqual(sent[0], (0, 3, "files checked"))
            self.assertIn((1, 3, "files checked"), sent)    # (A done: x.py; y.py waits for B too)
            self.assertEqual(sent[-1][:2], (3, 3))
            sent.clear()
            gate.set()
            self.assertEqual(run([Check("A", lambda: Outcome("A", "1.0", [])), b]), 0)
            self.assertEqual((sent[0], sent[-1][:2]), ((0, 2, "checks done"), (2, 2)))

    def test_a_release_binary_is_the_one_named(self):
        from callboard import checks
        data = b"#!/bin/sh\necho hi\n"
        good = {"name": "T", "version": "1.0", "get": "release", "url": "https://example.invalid/{version}/{asset}", "binary": "",
                "assets": {checks.platform(): "t"}, "sha256": {checks.platform(): hashlib.sha256(data).hexdigest()}}
        bar = mock.Mock()   # (the bar of a run under way: a first run's wait is said on it)
        with tempfile.TemporaryDirectory() as cache, mock.patch.object(checks, "CACHE", cache), \
                mock.patch.object(checks, "fetch", return_value=data) as fetched, mock.patch.object(checks, "_BAR", [bar]):
            with mock.patch.object(checks, "tools", return_value={"t": good}):
                cmd, why = checks.command("t")
                bar.show.assert_called_once_with("fetching T 1.0 (the first run only)", ticking=True)
                assert cmd is not None
                with open(cmd[0], "rb") as fh:
                    self.assertEqual((why, fh.read()), ("", data))
                assert cmd is not None
                self.assertTrue(os.access(cmd[0], os.X_OK))
                self.assertEqual(fetched.call_args[0][0], "https://example.invalid/1.0/t")
                self.assertEqual(checks.command("t")[0], cmd)   # (the second time: the cached copy)
                self.assertEqual((fetched.call_count, bar.show.call_count), (1, 1))
            bad = {**good, "version": "2.0", "sha256": {checks.platform(): "0" * 64}}
            with mock.patch.object(checks, "tools", return_value={"t": bad}):
                cmd, why = checks.command("t")
                self.assertIsNone(cmd)
                self.assertIn("isn't the one dev/tools.toml names", why)
                self.assertFalse(os.path.exists(os.path.join(cache, f"t-2.0-{checks.platform()}")))


class CoverageTests(unittest.TestCase):
    """callboard/coverage.py, the Coverage block: what counts as code, what's fresh (git blame) and settled, the rules for each, and the release bar."""

    SOURCE = ('"""A module."""\n'                       # 1 docstring: not code
              "import os\n"                             # 2
              "\n"
              "@staticmethod\n"                         # 4 decorator: not code
              "def one(a,\n"                            # 5 def: not code
              "        b):\n"                           # 6
              '    """Its docstring."""\n'              # 7
              "    return a + b\n"                      # 8
              "\n"
              "class Thing:\n"                          # 10 class: not code
              "    def go(self, path):\n"               # 11
              '        if path == "/api/x":\n'          # 12
              "            return 1\n"                  # 13
              '        if path.startswith("/static/"):\n'   # 14
              "            return 2\n"                  # 15
              "        return 3\n"                      # 16
              "\n"
              'if __name__ == "__main__":\n'            # 18 the script's tail: not code
              "    one(1, 2)\n")

    def write(self):
        folder = tempfile.mkdtemp(dir=TMP)
        path = os.path.join(folder, "m.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(self.SOURCE)
        return path

    def test_what_counts_as_code(self):
        from callboard import coverage
        path = self.write()
        self.assertEqual(coverage.code_lines(path), {2, 8, 12, 13, 14, 15, 16})
        got = [(u.kind, u.name, u.line, sorted(u.lines)) for u in coverage.units(path, coverage.code_lines(path))]
        self.assertEqual(got, [("function", "one", 5, [8]), ("function", "Thing.go", 11, [12, 13, 14, 15, 16]),
                               ("route", "/api/x", 12, [13]), ("route", "/static/…", 14, [15])])

    def file(self, code, ran, fresh=(), units=()):
        from callboard import coverage
        return coverage.File("plexcache/m.py", set(code), set(ran), set(fresh), list(units))

    def test_fresh_code_needs_a_test_to_reach_each_function_and_route(self):
        from callboard import coverage
        units = [coverage.Unit("function", "one", 5, {8}), coverage.Unit("function", "two", 10, {11, 12}),
                 coverage.Unit("route", "/api/x", 12, {13})]
        got = coverage.fresh_check([self.file({8, 11, 12, 13}, {11}, fresh={8, 12, 13}, units=units)])
        self.assertEqual([(f.line, f.message) for f in some(got.findings)], [(5, "no test reaches the fresh function one"),
                                                                       (12, "no test reaches the fresh route /api/x")])
        self.assertEqual(got.said(), ["2 fresh functions no test reaches"])   # (two: reached by one line of its, no line target)
        self.assertEqual(coverage.fresh_check([self.file({8}, {8}, fresh={8}, units=units[:1])]).said(), ["1 fresh function reached"])

    def test_settled_code_is_held_at_98_percent(self):
        from callboard import coverage
        code = set(range(1, 101))
        ok = coverage.settled_check([self.file(code, code - {5, 6})], 98)   # (the bar: callboard.toml's [coverage] settled)
        self.assertEqual((ok.findings, ok.said()), ([], ["settled 98.0% (of 98%)"]))
        fresh_gaps = coverage.settled_check([self.file(code, code - set(range(1, 30)), fresh=set(range(1, 30)))], 98)
        self.assertEqual(fresh_gaps.findings, [])   # (what fresh code lacks isn't settled code's)
        short = coverage.settled_check([self.file(code, code - {5, 6, 7})], 98, "fail")
        self.assertEqual([(f.message, f.level) for f in some(short.findings)], [("3 settled lines no test runs: 5-7", "fail")])
        self.assertTrue(short.bad())
        self.assertFalse(coverage.settled_check([self.file(code, code - {5, 6, 7})], 98, "warn").bad())   # (held as a warning: not failed)
        self.assertEqual(coverage.settled_check([self.file(code, code - {5, 6, 7})], 90).findings, [])      # (a lower bar)

    def test_the_release_bar(self):
        from callboard import coverage
        code = set(range(1, 101))
        self.assertEqual(coverage.release_check([self.file(code, code - {1, 2})], 98, 90).findings, [])   # (the bars: [coverage.release] every_line, each_file)
        got = coverage.release_check([self.file(code, set(range(1, 90)))], 98, 90)
        self.assertEqual([f.message for f in some(got.findings)], ["89.0% of every line run, under the bar's 98%",
                                                             "89.0% of its lines run, under the bar's 90% for each file"])
        self.assertEqual((some(got.findings)[0].severity, some(got.findings)[0].level), ("error", "fail"))
        self.assertEqual(coverage.release_check([self.file(code, set(range(1, 90)))], None, None).findings, [])   # (no bar set: nothing asked)
        self.assertEqual([f.code for f in some(coverage.release_check([self.file(code, set(range(1, 90)))], 98, None).findings)], ["every_line"])

    @unittest.skipUnless(shutil.which("git"), "no git here")
    def test_fresh_and_settled_from_git(self):
        import subprocess

        from callboard import coverage
        repo = tempfile.mkdtemp(dir=TMP)
        run = lambda *a, **env: subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True,
                                               env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                                                        GIT_COMMITTER_EMAIL="t@t", **env))
        run("init", "-q")
        with open(os.path.join(repo, "f.py"), "w") as fh:
            fh.write("a = 1\nb = 2\nc = 3\n")
        run("add", "f.py")
        run("commit", "-qm", "old", GIT_COMMITTER_DATE="2001-01-01T00:00:00Z", GIT_AUTHOR_DATE="2001-01-01T00:00:00Z")
        with open(os.path.join(repo, "f.py"), "w") as fh:
            fh.write("a = 1\nb = 22\nc = 3\nd = 4\n")
        run("commit", "-qam", "new")
        with open(os.path.join(repo, "f.py"), "a") as fh:
            fh.write("e = 5\n")
        got = coverage.blame("f.py", (repo, ""))
        self.assertEqual(got[1], 978307200.0)   # (settled: 2001)
        self.assertGreater(some(got[2]), time.time() - 3600)   # (committed just now: fresh)
        self.assertIsNone(got[5])   # (not committed: fresh)
        head = run("rev-parse", "HEAD").stdout.decode().strip()
        self.assertEqual(set(coverage.blame("f.py", (repo, head))), {1, 2, 3, 4})   # (a copy callboard made: the commit it is)

    def test_what_the_tests_ran_is_saved_for_this_code_only(self):
        from callboard import coverage
        folder = tempfile.mkdtemp(dir=TMP)
        with mock.patch.object(coverage, "SAVED", os.path.join(folder, "coverage.json")):
            self.assertIn("no coverage saved yet", coverage.load()[1])
            coverage.save(coverage.merge([{"plexcache/a.py": [1, 2]}, {"plexcache/a.py": [2, 3], "plexcache/b.py": [1]}]), "passed")
            got, why = coverage.load()
            assert got is not None
            self.assertEqual((got["hit"], why), ({"plexcache/a.py": [1, 2, 3], "plexcache/b.py": [1]}, ""))
            with mock.patch.object(coverage, "code_signature", return_value="other code"):
                self.assertIn("has changed since", coverage.load()[1])

    def test_a_tracer_sees_every_thread(self):
        import importlib.util

        from callboard import coverage
        root = tempfile.mkdtemp(dir=TMP)
        pkg = os.path.join(root, "pkg")
        os.makedirs(pkg)
        with open(os.path.join(pkg, "m.py"), "w", encoding="utf-8") as fh:
            fh.write("x = 1\ny = x + 1\n")
        spec = some(importlib.util.spec_from_file_location("pkg_m", os.path.join(pkg, "m.py")))
        mod = importlib.util.module_from_spec(spec)
        with mock.patch.object(coverage, "PKG", pkg), mock.patch.object(coverage, "ROOT", root):
            t = coverage.Tracer(tool=3).start()   # (not the run's own: --coverage may be watching this run)
            try:
                th = threading.Thread(target=some(spec.loader).exec_module, args=(mod,))   # (the module's lines run in a thread of its own)
                th.start()
                th.join()
            finally:
                got = t.stop()
        self.assertEqual(got, {os.path.join("pkg", "m.py"): [1, 2]})

    def test_the_board_block(self):
        from callboard import board, coverage
        folder = tempfile.mkdtemp(dir=TMP)
        out = io.StringIO()
        from callboard.progress import record
        with mock.patch.object(coverage, "SAVED", os.path.join(folder, "none.json")), contextlib.redirect_stdout(out), \
                mock.patch.dict(os.environ, _policy_env(PLEXCACHE_PROGRESS="feed")):
            self.assertEqual(coverage.main(["--callboard"]), 4)   # (nothing saved: "not measured", a warning ([coverage] not_measured), not a test to add)
        self.assertIn("Coverage not measured · no coverage saved yet: the tests save it with --coverage (", out.getvalue())
        self.assertIn({"status": "not measured"}, [r for r in map(record, out.getvalue().split("\n")) if r])   # (the note beside its title)
        # (on the board: exit 4 a warning with the tool's own note, 3 a note, 5 not run; anything else red)
        for rc, state, header in ((4, "warn", "TESTS TO ADD"), (3, "info", "NOT MEASURED"), (5, "notrun", "NOT RUN"), (1, "fail", "FAILED"), (2, "fail", "")):
            s = board.Section({"id": "coverage", "title": "Coverage", "cmd": "true", "warn": {"rc": 4}, "tell": {"rc": 3}, "not_run_rc": 5}, folder)
            self.addCleanup(s.out.close)
            s.status_note = {4: "tests to add", 3: "not measured"}.get(rc, "")
            s.finished(rc)
            self.assertEqual(s.state, state, rc)
            self.assertIn(header, s.lines(80)[0])
        with mock.patch.object(coverage, "SAVED", os.path.join(folder, "none.json")), contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.dict(os.environ, _policy_env("release")):
            self.assertEqual(coverage.main(["--callboard"]), 4)   # (a release's code: the same rule, until the toml says otherwise)
        with mock.patch.object(coverage, "SAVED", os.path.join(folder, "none.json")), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(coverage.main(["--saved"]), 2)   # (by hand: an error, as before)


class TypeCheckTests(unittest.TestCase):
    """Python Validation (callboard/typecheck.py): pyright's and Ruff's findings, said through the check tools' shared code."""

    def test_a_project_without_the_tools_own_files_is_checked_all_the_same(self):
        """A project with no pyrightconfig.json or ruff.toml (its settings in pyproject.toml, or none): the files each tool
        reads are the project's Python, as the tool reads them then — never a crash on the file that isn't there."""
        from callboard import typecheck
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        for rel in ("pkg/a.py", "tests/test_a.py", "build/gen.py"):
            os.makedirs(os.path.join(folder, os.path.dirname(rel)), exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write("x = 1\n")
        from callboard import checks
        with mock.patch.object(typecheck, "ROOT", folder), mock.patch.object(checks, "ROOT", folder):
            self.assertEqual(sorted(typecheck.pyright_files()), ["build/gen.py", "pkg/a.py", "tests/test_a.py"])
            self.assertEqual(sorted(typecheck.ruff_files()), ["build/gen.py", "pkg/a.py", "tests/test_a.py"])
            with open(os.path.join(folder, "pyproject.toml"), "w", encoding="utf-8") as fh:
                fh.write('[tool.pyright]\ninclude = ["pkg"]\n\n[tool.ruff]\nextend-exclude = ["build"]\n')
            self.assertEqual(typecheck.pyright_files(), ["pkg/a.py"])
            self.assertEqual(sorted(typecheck.ruff_files()), ["pkg/a.py", "tests/test_a.py"])

    def test_ruffs_findings_as_every_check_says_them(self):
        from callboard import checks, typecheck
        def f(code, safe=False):
            return {"code": code, "message": "m", "filename": os.path.join(ROOT, "a.py"), "location": {"row": 3, "column": 1},
                    "fix": {"applicability": "safe"} if safe else None}
        self.assertEqual([checks.say(x) for x in typecheck.ruff_findings([f("F401", True), f("B023")])],
                         ["  a.py:3:1 - error: m (Ruff F401) [*]", "  a.py:3:1 - error: m (Ruff B023)"])
        got = {"generalDiagnostics": [{"file": os.path.join(ROOT, "b.py"), "severity": "warning", "message": "w", "rule": "reportX",
                                       "range": {"start": {"line": 4, "character": 2}}}]}
        self.assertEqual([checks.say(x) for x in typecheck.pyright_findings(got)], ["  b.py:5:3 - warning: w (pyright reportX)"])


if __name__ == "__main__":
    unittest.main()
