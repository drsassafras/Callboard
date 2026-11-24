#!/usr/bin/env python3
"""callboard's own tests: the board, the rules (callboard.toml), the gates, the check tools' shared code, Coverage and the UI.

Run from the checkout: ``python3 -m unittest discover -s tests`` (or ``callboard tool unittests``, the Unit Tests block). They need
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
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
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
from callboard.needs import needs  # noqa: E402 — what a test needs from this computer: skipped as missing it, never quietly

# The tests' temp folder, reached through a symlink on every system, as a Mac's own is (/var is /private/var): a path
# said as given where one as it really is was meant (or the other way round) fails here, on Linux and GitHub too, and
# not only on a Mac. Every temp folder the tests make (tempfile's, and a program's TMPDIR) is in it.
_TMP_BASE = tempfile.mkdtemp(prefix="callboard-test-")
os.mkdir(os.path.join(_TMP_BASE, "real"))
os.symlink(os.path.join(_TMP_BASE, "real"), os.path.join(_TMP_BASE, "link"))
TMP = os.path.join(_TMP_BASE, "link")
tempfile.tempdir = TMP
os.environ["TMPDIR"] = TMP
os.environ["CALLBOARD_STANDARD"] = os.path.join(TMP, "no-standard.toml")   # (never the person's own standard: a test sets its own)
os.environ["CALLBOARD_MYSTANDARDS"] = ""   # (nor their MyStandards checkout's templates)
os.environ["CALLBOARD_CONFIG"] = os.path.join(TMP, "no-computer-config")   # (nor this computer's KEY=value file: TN_HOST…)


def bare_env() -> dict[str, str]:
    """This environment as a fresh run of callboard gets it, none of callboard's or the app's own settings (CALLBOARD_*,
    PLEXCACHE_*), but still never the person's own standard nor their MyStandards checkout (beside the install, it's
    found without a setting: its [everywhere] tables would add integrations and requirements to every test project)."""
    return {k: v for k, v in os.environ.items() if not k.startswith(("CALLBOARD_", "PLEXCACHE_"))} | {
        "CALLBOARD_STANDARD": os.environ["CALLBOARD_STANDARD"], "CALLBOARD_MYSTANDARDS": ""}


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
    data["integrations"] = {i: {k: v for k, v in spec.items() if k != "needs" and not (i == "audit" and k == "requires")} | {"cmd": cmds[i]} for i, spec in data["integrations"].items() if i in cmds}
    for k in list(data):
        if k not in ("config", "branches", "tags", "github", "gates", "integrations") and k not in cmds:
            del data[k]
    path = os.path.join(project, "callboard.toml")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(policy.dumps(data))
    return path

def _policy_env(rules: str = "", diff: bool = False, gate: str = "", base: str = "", **more: str) -> dict[str, str]:
    """The context callboard gives each check (callboard/policy.py), for a test that runs a tool as the board would: that
    gate's rules ("": by hand, each integration's nearest gate), whatever branch this checkout is on."""
    return {"CALLBOARD_CONTEXT": "1", "CALLBOARD_CONFIG": os.path.join(ROOT, "callboard.toml"), "CALLBOARD_CODE": "local", "CALLBOARD_BRANCH": "dev",
            "CALLBOARD_RULES": rules, "CALLBOARD_CAP": "", "CALLBOARD_INTO": "", "CALLBOARD_GITHUB": "0", "CALLBOARD_PHASE": "", "CALLBOARD_TAG": "",
            "CALLBOARD_DIFF": "1" if diff else "0", "CALLBOARD_GATE": gate, "CALLBOARD_BASE": base, **more}


# The standard shape of a block on the board: what every board tool's output has to come to, through the shared code
# (callboard/checks.py's run, or progress.Progress for a runner): a bar with its counts ("0 │ 2 │ 0 │ 0 / 2") and a
# result line under it. A tool that reports its own way (a result line printed, no bar) draws a block with neither.
CAPSULE_COUNTS = re.compile(r"\d+ │ +\d+ │ +\d+ / +(\d+|-)")


def _on_board(out: str, rc: int, title: str = "Tool") -> tuple[Any, list[str]]:
    """A tool's output (CALLBOARD_PROGRESS=feed) and exit code as the board takes them: its Section, and its block's
    three lines as drawn (header, bar, result line), the colours left off."""
    from callboard import board, policy
    s = board.Section({"id": "tool", "title": title, "cmd": "true", "warn": {"rc": policy.WARN}, "tell": {"rc": policy.INFO}}, tempfile.mkdtemp(dir=TMP))
    s.state, s.started = "running", time.time()
    for line in out.split("\n"):   # (never splitlines(): the feed's record separator, \x1e, is a line break to it)
        s.line(line)
    s.finished(rc)
    s.out.close()
    return s, [board.ANSI.sub("", x).rstrip() for x in s.lines(120)]


def _assert_standard_block(test: unittest.TestCase, out: str, rc: int, total: int | None = None, title: str = "Tool") -> list[str]:
    """That a tool's output draws the standard block: a bar (the shared code's) with its counts, ``total`` of them where
    given, and a result line under it said through the shared code (progress.said). Fails loudly, naming what's
    missing, for a tool that reports its own way. Returns the block's lines."""
    s, lines = _on_board(out, rc, title)
    test.assertTrue(lines[1].strip(), f"{title}: no progress bar — it reports outside the shared code (callboard/checks.py's run)\n{out}")
    test.assertRegex(lines[1], CAPSULE_COUNTS, f"{title}: its bar has no counts\n" + "\n".join(lines))
    if total is not None:
        test.assertRegex(lines[1], rf"/ +{total}\b", f"{title}: its bar doesn't count {total}\n" + "\n".join(lines))
    test.assertTrue(s.said, f"{title}: no result line said through the shared code (progress.said)\n{out}")
    test.assertTrue(lines[2].strip(), f"{title}: nothing under its bar\n" + "\n".join(lines))
    return lines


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

    def test_a_running_block_that_counts_nothing_still_has_a_bar(self):
        """A check whose tool sends no count (or none yet) is never a blank row while it runs: its bar fills by the time
        its last run took, saying about how long is left, and once past that time (or with no earlier run) it sweeps.
        Waiting, or with real counts, it's as it was."""
        from callboard import board, progress
        from callboard.progress import FEED
        plain = lambda line: re.sub(r"\033\[[0-9;]*m", "", line)
        s = board.Section({"id": "x", "title": "DHTML", "cmd": "true"}, tempfile.mkdtemp(dir=TMP))
        self.addCleanup(lambda: s.out.close())
        self.assertEqual(plain(s.lines(100)[1]).strip(), "")   # (waiting: no bar)
        s.state, s.started, s.expected = "running", time.time() - 30, 60.0
        bar = plain(s.lines(100)[1])
        self.assertRegex(bar, r"about 0:3[01] left · the last run took 1:00")
        self.assertEqual(bar.count("█"), progress.BAR // 2)   # (half its last run's time: half full)
        self.assertNotIn("│", bar)   # (nothing counted: no counts)
        self.assertEqual(len(bar), 100)
        s.started = time.time() - 90   # (past its last run's time: a sweep)
        bar = plain(s.lines(100)[1])
        self.assertIn("longer than the last run's 1:00", bar)
        self.assertEqual(bar.count("█"), progress.SWEEP)
        s.expected = None   # (no earlier run)
        self.assertIn("working: no earlier run to time it by", plain(s.lines(100)[1]))
        self.assertEqual([progress.swept(t / progress.SPEED) for t in (0, 3, progress.BAR - progress.SWEEP, progress.BAR - progress.SWEEP + 2)],
                         [0, 3, progress.BAR - progress.SWEEP, progress.BAR - progress.SWEEP - 2])   # (across and back)
        s.line("still going")
        self.assertIn("still going", plain(s.lines(100)[2]))   # (its last line under the bar, as ever)
        s.line(FEED + json.dumps({"bar": "main", "done": 0, "total": 0, "tests": True, "label": "collecting"}))
        self.assertIn("collecting", plain(s.lines(100)[1]))   # (a run of tests not counted yet: its own label, swept)
        self.assertEqual(plain(s.lines(100)[1]).count("█"), progress.SWEEP)
        s.line(FEED + json.dumps({"bar": "main", "done": 3, "total": 10, "tests": True, "label": "A.test_a"}))
        self.assertIn("3 / 10", plain(s.lines(100)[1]))   # (real counts: the real bar)
        s.finished(0)
        self.assertNotIn("left", plain(s.lines(100)[1]))

    def test_a_blocks_last_time_comes_from_the_records_before_it(self):
        """Board.last_times: how long each block took the last time it ended well, from the newest earlier record; a run
        stopped with Enter, a block stopped or failed, and this run itself left out."""
        from callboard import board
        runs = tempfile.mkdtemp(dir=TMP)
        def record(name, sections, aborted=False):
            os.makedirs(os.path.join(runs, name, "logs"))
            with open(os.path.join(runs, name, "state.json"), "w", encoding="utf-8") as fh:
                json.dump({"aborted": aborted, "sections": sections}, fh)
        record("20261101-1", [{"id": "a", "state": "pass", "started": 100, "ended": 150}, {"id": "b", "state": "pass", "started": 100, "ended": 200}])
        record("20261102-1", [{"id": "a", "state": "fail", "started": 100, "ended": 101}, {"id": "b", "state": "warn", "started": 100, "ended": 170}])
        record("20261103-1", [{"id": "a", "state": "pass", "started": 100, "ended": 105}], aborted=True)
        os.makedirs(os.path.join(runs, "20261104-1", "logs"))
        b = board.Board([{"id": "a", "title": "A", "cmd": "true"}, {"id": "b", "title": "B", "cmd": "true"}, {"id": "c", "title": "C", "cmd": "true"}],
                        os.path.join(runs, "20261104-1", "logs"), False)
        for s in b.sections:
            self.addCleanup(s.out.close)
        self.assertEqual({s.id: s.expected for s in b.sections}, {"a": 50.0, "b": 70.0, "c": None})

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
                                 "    Dependencies · warning\n      stylelint 17.16.0 → 18.0.0 (major)\n        npm i x@18\n    Dependencies · notice\n      moved Node\n"
                                 "    Current Tests · error\n      3/550 tests failed\n")
        with open(os.path.join(folder, "plan.json"), "w", encoding="utf-8") as fh:
            json.dump([plan[2]], fh)
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "board.py"), os.path.join(folder, "plan.json"), os.path.join(folder, "res")],
                             capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        self.assertNotIn("Issues", got.stdout)   # (none: nothing said)

    def test_a_failure_says_whose_it_is_and_where_it_ran(self):
        """A failure told above the board is headed with its section's title, and with what it ran on when the tool said
        (progress.tell's ``where``); its issue says that too, under its section in the Issues. A tool passing on another
        run's output (a suite in a container: progress.placed) says where that ran, and makes each fix the command that
        runs it again there; what that run said of itself is kept, and any other line goes through as it was."""
        import io
        import subprocess

        from callboard import progress
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"CALLBOARD_PROGRESS": "feed"}):
            progress.tell("FAIL: t.A.test_x", stream=out, where="Python 3.16.0a1 image (img:next)")
            progress.issue("error", "FAIL: t.A.test_x", "python3 -m unittest t.A.test_x", stream=out, where="Python 3.16.0a1 image (img:next)")
            progress.tell("FAIL: t.A.test_y", stream=out)
        told, found, plain = (progress.record(x) for x in out.getvalue().rstrip("\n").split("\n"))   # (never splitlines(): \x1e is a break to it)
        self.assertEqual(told, {"tell": "FAIL: t.A.test_x", "level": "error", "where": "Python 3.16.0a1 image (img:next)"})
        self.assertEqual(found, {"issue": {"level": "error", "text": "FAIL: t.A.test_x", "fix": "python3 -m unittest t.A.test_x", "where": "Python 3.16.0a1 image (img:next)"}})
        self.assertEqual(plain, {"tell": "FAIL: t.A.test_y", "level": "error"})   # (no where: this machine's, nothing more said)
        # passed on from a run elsewhere
        rerun = lambda fix: fix.replace("python3 -m unittest ", "run-there ")
        inner = progress.FEED + json.dumps({"issue": {"level": "error", "text": "FAIL: t.A.test_x", "fix": "python3 -m unittest t.A.test_x"}}) + "\n"
        self.assertEqual(progress.record(progress.placed(inner, "the image", rerun)),
                         {"issue": {"level": "error", "text": "FAIL: t.A.test_x", "fix": "run-there t.A.test_x", "where": "the image"}})
        self.assertTrue(progress.placed(inner, "the image", rerun).endswith("\n"))
        told_there = progress.FEED + json.dumps({"tell": "FAIL: t.A.test_x", "where": "its own"})
        self.assertEqual(progress.record(progress.placed(told_there, "the image")), {"tell": "FAIL: t.A.test_x", "where": "its own"})
        for line in ("Ran 3 tests\n", progress.FEED + json.dumps({"bar": "tests", "done": 1}) + "\n"):
            self.assertEqual(progress.placed(line, "the image", rerun), line)
        # on the board: the heading above the failure, the issue under its section
        s, _ = _on_board(out.getvalue().rstrip("\n"), 1, title="Previews")
        with open(s.log, encoding="utf-8") as fh:   # (its output, the callboard UI's: the same as above the board)
            self.assertEqual(fh.read(), "Previews · error · Python 3.16.0a1 image (img:next)\nFAIL: t.A.test_x\nPreviews · error\nFAIL: t.A.test_y\n")
        self.assertEqual(s.issues, [{"level": "error", "text": "FAIL: t.A.test_x", "fix": "python3 -m unittest t.A.test_x", "where": "Python 3.16.0a1 image (img:next)"}])
        folder = tempfile.mkdtemp(dir=TMP)
        line = lambda rec: "printf '%s\\n' " + shlex.quote(progress.FEED + json.dumps(rec))
        plan = [{"id": "future", "title": "Previews", "cmd": f"{line(found)}; {line(told)}; echo 1/9 tests failed; exit 1"}]
        with open(os.path.join(folder, "plan.json"), "w", encoding="utf-8") as fh:
            json.dump(plan, fh)
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "board.py"), os.path.join(folder, "plan.json"), os.path.join(folder, "res")],
                             capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        self.assertIn("\nPreviews · error · Python 3.16.0a1 image (img:next)\nFAIL: t.A.test_x\n", got.stdout)
        self.assertEqual(got.stdout[got.stdout.index("  Issues: "):],
                         "  Issues: 1 error\n    Previews · error\n      FAIL: t.A.test_x · Python 3.16.0a1 image (img:next)\n"
                         "        python3 -m unittest t.A.test_x\n")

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
        self.assertEqual(counts(571, 571, 3, 2, 13), "13 skipped · 555 passed · 3 failed · 2 warnings · 571 total")   # (what's skipped: said first, never as passed)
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

    def test_the_capsules_counts_read_worst_first(self):
        """callboard/progress.py: every bar's counts, and the board's header's, in one order — failed, warnings,
        skipped or not run, then passed / total: the most severe first, each in its own colour and a 0 grey."""
        from callboard import board, progress

        drawn, plain = progress.capsule(571, 571, 3, 1, skipped=13)
        self.assertEqual(plain, "  3 │  1 │ 13 │ 555 / 571 ")   # (what was skipped is never in the passed count)
        at = [drawn.index(colour) for colour in (progress.FAILED, progress.WARNED, progress.SKIPPED, progress.PASSED)]
        self.assertEqual(at, sorted(at))   # (red, orange, light grey, green: in that order)
        self.assertEqual(progress.capsule(4, 4, 0, 0)[1], " 0 │ 0 │ 0 │ 4 / 4 ")
        self.assertEqual(re.sub(r"\033\[[0-9;]*m", "", progress.capsule(4, 4, 0, 0)[0]), " 0 │ 0 │ 0 │ 4 / 4 ")   # (drawn as its plain says)
        logs = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, logs, True)
        b = board.Board([{"id": x, "title": x, "cmd": "true"} for x in "abcd"], logs, False)
        for s, state in zip(b.sections, ("fail", "warn", "notrun", "pass"), strict=True):
            s.state = state
        self.assertEqual(b.tally()[1], " 1 │ 1 │ 1 │ 2 / 4 ")   # (a block that warned still passed: as a run of tests with warnings)
        b.sections[0].state = "pass"
        self.assertEqual(b.tally()[1], " 0 │ 1 │ 1 │ 3 / 4 ")   # (the failed count first, the one not run third)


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
        self.assertIn(" 0 │ 0 │ 0 │ 2 / 7 ", plain(drawn[1]))   # (the bar moved last; every bar's counts in one capsule, no space kept)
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
        # warnings, orange, its result a pass; the counts in their capsule (failed │ warnings │ skipped │ passed / total)
        for bad, warned, colour in ((0, 0, board.BLUE), (1, 0, board.BAD), (0, 2, board.MEH), (1, 2, board.BAD)):
            s = section()
            s.state = "running"
            s.line(FEED + json.dumps({"bar": "tests", "done": 30, "total": 571, "bad": bad, "warned": warned, "tests": True, "label": "A.test_1"}))
            drawn = s.lines(100)
            self.assertTrue(drawn[0].startswith(colour), (bad, warned))
            self.assertIn(f" {bad} │ {warned} │ 0 │ {30 - bad:>3} / 571 ", re.sub(r"\033\[[0-9;]*m", "", drawn[1]))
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

    @needs(command="rsync")   # (callboard copies with it)
    @needs(command="bash")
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

    @needs(command="rsync")   # (callboard copies with it)
    @needs(command="bash")
    @needs(command="git")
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
        env["XDG_CACHE_HOME"] = os.path.join(folder, "cache")   # (defaults mode's file: this computer's cache, never the project)
        rc, out = run(None, "-n", cwd=other)
        self.assertEqual(rc, 0, out)
        self.assertIn("No callboard.toml here: running on the defaults callboard found (no tests or checks)", out)
        self.assertFalse(os.path.exists(os.path.join(other, "pwned")))
        self.assertEqual(os.listdir(other), [".git"])
        # (and outside any repository, nothing at all)
        bare = os.path.join(folder, "bare")
        os.makedirs(bare)
        rc, out = run(None, "-n", cwd=bare)
        self.assertEqual(rc, 1, out)
        self.assertIn("this isn't a git repository", out)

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
        for said in ("Unit Tests: PASSED (12 tests passed)", "DHTML: PASSED (checked)", "Code Validation: PASSED (0 errors)",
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
        self.assertRegex(out, r"Code Validation: ALREADY PASSED \(Passed just now \(\d{4}-\d\d-\d\d \d\d:\d\d\) · 0 errors\)")
        self.assertIn("Security Audit: CODE TO AUDIT (3 lines no audit has seen)", out)   # (the audits, read again)
        self.assertNotIn("passed on this code", out)
        self.assertIn("Build Validation: ALREADY PASSED", out)
        self.assertIn("Coverage: TESTS TO ADD (2 fresh functions no test reaches)", out)   # (said again: from what the tests saved)
        self.assertNotIn("ALREADY IN SYNC  -", out)   # (no box of its own: its block says it)
        if shutil.which("git"):   # a change outside what's copied (the tests, the dev tools) is a change to the code too: tested again
            subprocess.run(["git", "init", "-q", "-b", "topic", project], check=True)   # (a branch: its rules as they were)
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
        got = subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), "status", "local", "--json"], cwd=project, env=dict(env, SSH_LOG=log), capture_output=True,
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
        st = json.loads(subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), "status", "--json"], cwd=project, env=env, capture_output=True,
                                       text=True, timeout=120, stdin=subprocess.DEVNULL).stdout)
        self.assertEqual((st["mode"], st["changes"]["total"], st["changes"]["new"], st["changes"]["changed"]), ("local", 1, 1, 0))
        st = json.loads(subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), "status", "--json"], cwd=project, env=dict(env, NAS_DOWN="1"),
                                       capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL).stdout)
        self.assertEqual((st["reachable"], st["changes"]["known"]), (False, False))
        self.assertIn("timed out", st["error"])
        # without --json it says the same for a person (the answer alone on stdout); --json goes with status only, and a
        # command line callboard can't read exits 2
        got = subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), "status"], cwd=project, env=env, capture_output=True, text=True,
                             timeout=120, stdin=subprocess.DEVNULL)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertIn("Connected to: ", got.stdout)
        self.assertIn("myapp on ", got.stdout)
        self.assertIn("nas.example", got.stdout)
        self.assertIn("1 file to push · 1 new", got.stdout)
        self.assertIn("Last push: ", got.stdout)
        self.assertFalse(got.stdout.lstrip().startswith("{"))
        for args in (["--json"], ["push", "local", "--json"], ["--frobnicate"], ["frobnicate"]):
            got = subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), *args], cwd=project, env=env, capture_output=True, text=True,
                                 timeout=120, stdin=subprocess.DEVNULL)
            self.assertEqual((got.returncode, got.stdout), (2, ""), args)
            self.assertIn("callboard:", got.stderr)
        for args in (["help"], ["--help"], ["-h"]):
            got = subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), *args], cwd=project, env=env, capture_output=True, text=True,
                                 timeout=120, stdin=subprocess.DEVNULL)
            self.assertEqual((got.returncode, got.stderr), (0, ""), args)
            self.assertIn("callboard status [<code>]", got.stdout)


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
        self.assertNotIn("Copy to the NAS", out)   # (the checks alone: nothing copied, and nothing said of a copy)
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
        """The UI's default theme is Classic, and its mode Auto, the device's own light or dark (the app's own defaults are
        Dionysus and light): the page is drawn in Classic before its script runs, and the script picks Classic and Auto when
        nothing was chosen on the page — the theme kit's defaults (callboard/themekit.py), so when the kit is taken again."""
        from callboard import themekit
        js = _read(os.path.join(DEVLIB, "ui", "theme", "theme.js"), encoding="utf-8")
        self.assertIn('SEL={"theme":"classic","mode":"auto"}', js)
        self.assertIn('data-theme="classic"', _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8").split("\n", 3)[1])
        self.assertEqual(themekit.DEFAULT, {"theme": "classic", "mode": "auto"})

    def test_the_menu_shows_the_logo_not_the_bare_name(self):
        """The menu's top is the logo: the tab icon's tile (the stage, as icon-128.svg draws it) beside the name on its
        stage edge with the footlights, the subtitle under them. The name stays text ("callboard", read and copied as
        that); the tile and the edge are pictures only, hidden from screen readers. The page's CSP takes no style="",
        so the logo's looks are in devui.css and the tile's size is set by fitLogo, from the font the name is shown in."""
        page = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        css = _read(os.path.join(DEVLIB, "devui.css"), encoding="utf-8")
        brand = page[page.index('<div class="brand">'):page.index("</aside>")]
        for want in ('<svg class="mark" id="logotile"', 'aria-hidden="true"', '<span class="name" id="logoname">call<span class="b">board</span></span>',
                     '<span class="edge" aria-hidden="true">', '<small id="brandsub">'):
            self.assertIn(want, brand)
        self.assertNotIn('style="', brand)
        self.assertNotIn('<div class="brand">callboard<', page)
        icon = _read(os.path.join(DEVLIB, "icon-128.svg"), encoding="utf-8")
        for part in re.findall(r'<(?:path|circle|rect) [^>]*/>', icon):
            if 'id="r"' not in part and 'rx="3"' not in part:
                self.assertIn(part, brand)   # (the tile is the tab icon, drawn the same)
        self.assertIn("function fitLogo()", page)
        self.assertIn("* 1.15", page)   # (the tile: 15% taller than the name and its edge, its bottom on the edge)
        for want in (".logo{", ".logo .name{", ':root[data-theme="dionysus"] .logo .name{', ".logo .edge{", ".logo .edge .g{"):
            self.assertIn(want, css)

    def test_the_menu_and_the_tab_say_which_project_the_page_is_for(self):
        """Each project has a callboard of its own open, told apart by the project: its name ([config] name, else its folder's)
        and its icon ([config] icon, inside the project, else its own favicon: an SVG before a PNG before an ICO, the
        nearest its top, never in a hidden folder or one of what's built or installed; else an app's icon, the Dock's) under the logo, the logo as it
        always is. The page has them put in (data:, as its CSP takes pictures), its tab's title starts with the name, and
        the tab icon, callboard's own, gets the project's icon as a badge on its corner."""
        from callboard import devui, policy
        d = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        root = os.path.join(d, "Ghostlight")
        for rel in ("web/favicon.ico", "internal/page/icon/favicon.svg", "node_modules/x/favicon.svg", ".cache/favicon.svg", "a/b/c/d/e/f/favicon.svg"):
            os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
            with open(os.path.join(root, rel), "w", encoding="utf-8") as fh:
                fh.write("<svg/>")
        self.assertEqual(devui.find_icon(root), os.path.join(root, "internal", "page", "icon", "favicon.svg"))   # (an SVG first, wherever it is)
        got = devui.project(root)
        self.assertEqual(got["name"], "Ghostlight")
        self.assertEqual(got["icon"], "data:image/svg+xml;base64,PHN2Zy8+")
        os.remove(os.path.join(root, "internal", "page", "icon", "favicon.svg"))
        self.assertTrue(devui.project(root)["icon"].startswith("data:image/x-icon;base64,"))
        with open(os.path.join(root, policy.FILE), "w", encoding="utf-8") as fh:   # (named: the file's word stands)
            fh.write('[config]\nversion = 2\nname = "Ghostlight (Go)"\nicon = "web/logo.png"\n')
        with open(os.path.join(root, "web", "logo.png"), "wb") as fh:
            fh.write(b"png")
        self.assertEqual(devui.project(root), {"name": "Ghostlight (Go)", "icon": "data:image/png;base64,cG5n"})
        with open(os.path.join(d, "secret.png"), "wb") as fh:
            fh.write(b"x")
        for named in ("../secret.png", os.path.join(d, "secret.png"), "web/missing.svg"):   # (never a file outside the project; none there, no icon)
            with open(os.path.join(root, policy.FILE), "w", encoding="utf-8") as fh:
                fh.write(f'[config]\nversion = 2\nicon = "{named}"\n')
            self.assertEqual(devui.project(root), {"name": "Ghostlight", "icon": ""})
        with open(os.path.join(root, "web", "logo.png"), "wb") as fh:   # (too big for a tab icon)
            fh.write(b"x" * (devui.ICON_MAX + 1))
        with open(os.path.join(root, policy.FILE), "w", encoding="utf-8") as fh:
            fh.write('[config]\nversion = 2\nicon = "web/logo.png"\n')
        self.assertEqual(devui.project(root)["icon"], "")
        empty = os.path.join(d, "Pentoniq")
        os.makedirs(empty)
        self.assertEqual(devui.project(empty), {"name": "Pentoniq", "icon": ""})   # (the page draws its first letter)
        # an app's icon where there's no favicon: a Mac app's Dock icon (its asset catalogue's sizes: the smallest of at
        # least ICON_PX pixels), an Android app's launcher icon
        def png(path: str, px: int) -> None:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + px.to_bytes(4, "big") + px.to_bytes(4, "big"))
        app = os.path.join(d, "MacApp")
        icons = os.path.join(app, "MacApp", "MacApp", "Assets.xcassets", "AppIcon.appiconset")
        for name, px in (("A_16.png", 16), ("A_32@2x.png", 64), ("A_128.png", 128), ("A_512@2x.png", 1024)):
            png(os.path.join(icons, name), px)
        self.assertEqual(devui.find_icon(app), os.path.join(icons, "A_32@2x.png"))
        self.assertEqual(devui.app_icon(icons, ["A_16.png"]), os.path.join(icons, "A_16.png"))   # (none big enough: the biggest)
        png(os.path.join(app, "web", "favicon.png"), 32)
        self.assertEqual(devui.find_icon(app), os.path.join(app, "web", "favicon.png"))   # (a favicon first)
        droid = os.path.join(d, "Droid")
        png(os.path.join(droid, "app", "src", "main", "res", "mipmap-hdpi", "ic_launcher.png"), 72)
        self.assertEqual(devui.find_icon(droid), os.path.join(droid, "app", "src", "main", "res", "mipmap-hdpi", "ic_launcher.png"))
        # more of where icons are kept, best first: a Home Assistant integration's brand/icon.png (the smaller of its
        # sizes), a Tauri app's src-tauri/icons, an Electron app's build/icon.png (in build/, though what's built isn't
        # looked in); an icon by its name (an SVG before a PNG at one depth), never a test's own; a logo, a square one
        # only; a web app manifest's icons (a maskable one last), a browser extension's; an Apple touch icon
        ha = os.path.join(d, "Harman")
        brand = os.path.join(ha, "custom_components", "harman", "brand")
        png(os.path.join(brand, "icon.png"), 256)
        png(os.path.join(brand, "icon@2x.png"), 512)
        png(os.path.join(brand, "logo.png"), 128)
        with open(os.path.join(ha, "custom_components", "harman", "manifest.json"), "w", encoding="utf-8") as fh:
            fh.write('{"domain": "harman", "name": "Harman"}')   # (no icons: not a web app's)
        self.assertEqual(devui.find_icon(ha), os.path.join(brand, "icon.png"))
        self.assertEqual(devui.project(ha)["icon"][:22], "data:image/png;base64,")
        tauri = os.path.join(d, "Tauri")
        for name, px in (("32x32.png", 32), ("128x128.png", 128), ("icon.png", 512)):
            png(os.path.join(tauri, "src-tauri", "icons", name), px)
        self.assertEqual(devui.find_icon(tauri), os.path.join(tauri, "src-tauri", "icons", "128x128.png"))
        electron = os.path.join(d, "Electron")
        png(os.path.join(electron, "build", "icon.png"), 512)
        png(os.path.join(electron, "build", "out", "favicon.png"), 32)   # (what's built: never looked in)
        self.assertEqual(devui.find_icon(electron), os.path.join(electron, "build", "icon.png"))
        os.remove(os.path.join(electron, "build", "icon.png"))
        png(os.path.join(electron, "build", "icons", "16x16.png"), 16)
        png(os.path.join(electron, "build", "icons", "256x256.png"), 256)
        self.assertEqual(devui.find_icon(electron), os.path.join(electron, "build", "icons", "256x256.png"))
        named = os.path.join(d, "Named")
        png(os.path.join(named, "tests", "fixtures", "icon.png"), 64)   # (a test's own: never)
        png(os.path.join(named, "docs", "logo.png"), 64)
        self.assertEqual(devui.find_icon(named), os.path.join(named, "docs", "logo.png"))
        png(os.path.join(named, "assets", "images", "icon.png"), 64)
        with open(os.path.join(named, "assets", "images", "icon.svg"), "w", encoding="utf-8") as fh:
            fh.write("<svg/>")
        self.assertEqual(devui.find_icon(named), os.path.join(named, "assets", "images", "icon.svg"))   # (an icon before a logo)
        logos = os.path.join(d, "Logos")
        png(os.path.join(logos, "logo.png"), 0)   # (not a picture)
        os.makedirs(os.path.join(logos, ".github"))
        with open(os.path.join(logos, ".github", "logo.svg"), "w", encoding="utf-8") as fh:
            fh.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 100"/>')   # (a wordmark: not)
        self.assertEqual(devui.find_icon(logos), "")
        with open(os.path.join(logos, ".github", "logo.svg"), "w", encoding="utf-8") as fh:
            fh.write('<svg xmlns="http://www.w3.org/2000/svg" width="48px" height="48px"/>')
        self.assertEqual(devui.find_icon(logos), os.path.join(logos, ".github", "logo.svg"))   # (.github: looked in)
        for svg, sq in (("<svg/>", True), ('<svg viewBox="0 0 1.2.3 4"/>', True), ('<svg viewBox="0 0 100 105"/>', True), ('<svg viewBox="0 0 0 0"/>', False)):
            with open(os.path.join(logos, "x.svg"), "w", encoding="utf-8") as fh:
                fh.write(svg)
            self.assertEqual(devui.square(os.path.join(logos, "x.svg")), sq, svg)
        self.assertTrue(devui.square(os.path.join(logos, "x.ico")))
        self.assertFalse(devui.square(os.path.join(logos, "missing.svg")))
        web = os.path.join(d, "WebApp")
        public = os.path.join(web, "public")
        png(os.path.join(public, "icons", "icon-192.png"), 192)
        png(os.path.join(public, "icons", "icon-512.png"), 512)
        png(os.path.join(public, "icons", "mask.png"), 96)
        png(os.path.join(web, "src", "assets", "logo.png"), 64)
        with open(os.path.join(public, "manifest.webmanifest"), "w", encoding="utf-8") as fh:
            json.dump({"icons": [{"src": "https://x/icon.png"}, {"src": "/icons/mask.png", "purpose": "maskable"}, {"src": "missing.png"},
                                 {"src": "/icons/icon-512.png?v=2", "sizes": "512x512"}, {"src": "icons/icon-192.png"}, "x"]}, fh)
        self.assertEqual(devui.find_icon(web), os.path.join(public, "icons", "icon-192.png"))   # (a manifest's before a logo)
        png(os.path.join(public, "apple-touch-icon.png"), 180)
        self.assertEqual(devui.find_icon(web), os.path.join(public, "apple-touch-icon.png"))   # (a touch icon before a manifest's)
        for bad in ("[]", "{", '{"icons": "x"}'):
            with open(os.path.join(public, "manifest.webmanifest"), "w", encoding="utf-8") as fh:
                fh.write(bad)
            self.assertEqual(devui.manifest_icon(os.path.join(public, "manifest.webmanifest")), "")
        self.assertEqual(devui.manifest_icon(os.path.join(public, "missing.json")), "")
        ext = os.path.join(d, "Extension")
        png(os.path.join(ext, "images", "icon16.png"), 16)
        png(os.path.join(ext, "images", "icon128.png"), 128)
        with open(os.path.join(ext, "manifest.json"), "w", encoding="utf-8") as fh:
            json.dump({"manifest_version": 3, "icons": {"16": "images/icon16.png", "128": "images/icon128.png"}}, fh)
        self.assertEqual(devui.find_icon(ext), os.path.join(ext, "images", "icon128.png"))
        for n in ("icon16.png", "icon128.png"):   # (by their names, they'd be found too)
            os.remove(os.path.join(ext, "images", n))
        with open(os.path.join(ext, "manifest.json"), "w", encoding="utf-8") as fh:   # (too big to be read: none)
            fh.write(" " * (devui.ICON_MAX + 1))
        self.assertEqual(devui.find_icon(ext), "")
        big = os.path.join(d, "Big")
        png(os.path.join(big, "favicon.png"), 32)
        with open(os.path.join(big, "favicon.png"), "ab") as fh:   # (too big for a tab icon: the next one stands)
            fh.write(b"x" * devui.ICON_MAX)
        png(os.path.join(big, "icon.png"), 64)
        self.assertEqual(devui.find_icon(big), os.path.join(big, "icon.png"))
        self.assertEqual(devui.png_size(os.path.join(big, "missing.png")), (0, 0))
        # the icons a page or a project's settings name: an index.html's icon link (the site's top: public/), an app's
        # package.json, app.json, pubspec.yaml or .desktop file, a docs site's MkDocs, Sphinx or Docusaurus settings,
        # the README's first picture (a logo: square); more names: a favicon generator's, sized ones, a picture named
        # for the project, a Linux app's icon theme, an Android app's round launcher icon
        def write(path: str, text: str) -> None:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
        vite = os.path.join(d, "Vite")
        png(os.path.join(vite, "public", "brand", "mark-64.png"), 64)
        png(os.path.join(vite, "public", "icon.png"), 64)
        write(os.path.join(vite, "index.html"), '<link rel="apple-touch-icon" href="/icon.png"><link href="https://x/y.png" rel="icon">'
                                                '<link type="image/png" rel="shortcut icon" href="/brand/mark-64.png?v=1">')
        self.assertEqual(devui.find_icon(vite), os.path.join(vite, "public", "brand", "mark-64.png"))   # (linked: before an icon by its name)
        gen = os.path.join(d, "Generated")
        png(os.path.join(gen, "static", "mstile-150x150.png"), 150)
        png(os.path.join(gen, "static", "android-chrome-512x512.png"), 512)
        png(os.path.join(gen, "static", "android-chrome-192x192.png"), 192)
        png(os.path.join(gen, "assets", "icon.png"), 64)
        self.assertEqual(devui.find_icon(gen), os.path.join(gen, "static", "mstile-150x150.png"))   # (the smallest big enough)
        apps = os.path.join(d, "Apps")
        png(os.path.join(apps, "images", "ext.png"), 128)
        write(os.path.join(apps, "package.json"), json.dumps({"icon": "images/ext.png", "build": {"icon": "res/app.icns"}}))
        png(os.path.join(apps, "res", "logo-512.png"), 512)
        self.assertEqual(devui.find_icon(apps), os.path.join(apps, "images", "ext.png"))   # (an app's: before a logo)
        write(os.path.join(apps, "package.json"), json.dumps({"build": {"icon": "res/app.icns"}}))
        png(os.path.join(apps, "res", "app.png"), 256)   # (the .icns a page can't show: its PNG beside it)
        self.assertEqual(devui.find_icon(apps), os.path.join(apps, "res", "app.png"))
        write(os.path.join(apps, "package.json"), json.dumps({"build": {"icon": "icon"}}))   # (electron-builder's: in build/, no extension)
        png(os.path.join(apps, "build", "icon.svg"), 0)
        self.assertEqual(devui.find_icon(apps), os.path.join(apps, "build", "icon.svg"))
        expo = os.path.join(d, "Expo")
        png(os.path.join(expo, "assets", "adaptive.png"), 1024)
        write(os.path.join(expo, "app.json"), json.dumps({"expo": {"icon": "./assets/adaptive.png"}}))
        self.assertEqual(devui.find_icon(expo), os.path.join(expo, "assets", "adaptive.png"))
        write(os.path.join(expo, "app.json"), "[]")
        self.assertEqual(devui.find_icon(expo), "")
        flutter = os.path.join(d, "Flutter")
        png(os.path.join(flutter, "assets", "launcher", "app.png"), 512)
        write(os.path.join(flutter, "pubspec.yaml"), 'flutter_launcher_icons:\n  android: true\n  image_path: "assets/launcher/app.png" # the icon\n')
        self.assertEqual(devui.find_icon(flutter), os.path.join(flutter, "assets", "launcher", "app.png"))
        linux = os.path.join(d, "Linux")
        png(os.path.join(linux, "data", "org.example.Tool.png"), 128)
        write(os.path.join(linux, "data", "org.example.Tool.desktop"), "[Desktop Entry]\nName=Tool\nIcon=org.example.Tool\n")
        self.assertEqual(devui.find_icon(linux), os.path.join(linux, "data", "org.example.Tool.png"))   # (by its theme name)
        png(os.path.join(linux, "share", "icons", "hicolor", "48x48", "apps", "tool.png"), 48)
        png(os.path.join(linux, "share", "icons", "hicolor", "128x128", "apps", "tool.png"), 128)
        write(os.path.join(linux, "share", "icons", "hicolor", "scalable", "apps", "tool.svg"), "<svg/>")
        self.assertEqual(devui.find_icon(linux), os.path.join(linux, "data", "org.example.Tool.png"))   # (nearer the top)
        write(os.path.join(linux, "data", "org.example.Tool.desktop"), "[Desktop Entry]\nIcon=../art/tool.svg\n")
        write(os.path.join(linux, "art", "tool.svg"), "<svg/>")
        self.assertEqual(devui.find_icon(linux), os.path.join(linux, "art", "tool.svg"))   # (a file it names)
        os.remove(os.path.join(linux, "data", "org.example.Tool.desktop"))
        self.assertEqual(devui.find_icon(linux), os.path.join(linux, "share", "icons", "hicolor", "scalable", "apps", "tool.svg"))
        docs = os.path.join(d, "Docs")
        write(os.path.join(docs, "site", "pages", "img", "fav.svg"), "<svg/>")
        write(os.path.join(docs, "mkdocs.yml"), "site_name: Docs\ndocs_dir: site/pages\ntheme:\n  name: material\n  favicon: img/fav.svg\n  logo: material/library\n")
        self.assertEqual(devui.find_icon(docs), os.path.join(docs, "site", "pages", "img", "fav.svg"))
        sphinx = os.path.join(d, "Sphinx")
        write(os.path.join(sphinx, "docs", "_static", "mark.svg"), '<svg viewBox="0 0 400 100"/>')   # (a wordmark: never)
        png(os.path.join(sphinx, "docs", "_static", "sq.png"), 96)
        write(os.path.join(sphinx, "docs", "conf.py"), 'project = "S"\nhtml_logo = "sq.png"\n')
        self.assertEqual(devui.find_icon(sphinx), os.path.join(sphinx, "docs", "_static", "sq.png"))
        write(os.path.join(sphinx, "docs", "conf.py"), 'html_logo = "_static/mark.svg"\n')
        self.assertEqual(devui.find_icon(sphinx), "")
        write(os.path.join(sphinx, "docs", "conf.py"), "html_favicon = '_static/sq.png'\n")
        self.assertEqual(devui.find_icon(sphinx), os.path.join(sphinx, "docs", "_static", "sq.png"))
        saurus = os.path.join(d, "Saurus")
        write(os.path.join(saurus, "website", "static", "img", "logo.svg"), "<svg/>")
        write(os.path.join(saurus, "website", "docusaurus.config.ts"), "export default {\n  favicon: 'img/none.ico',\n  navbar: {logo: {alt: 'S', src: `img/logo.svg`}},\n};\n")
        self.assertEqual(devui.find_icon(saurus), os.path.join(saurus, "website", "static", "img", "logo.svg"))
        readme = os.path.join(d, "Readme")
        write(os.path.join(readme, "README.md"), '<p align="center"><img src="art/wide.png" width="400"></p>\n\n# Readme\n')
        png(os.path.join(readme, "art", "wide.png"), 0)   # (not square: not a logo)
        write(os.path.join(readme, "docs", "README.md"), "# Docs\n\n![](shot.png)\n")
        png(os.path.join(readme, "docs", "shot.png"), 0)
        self.assertEqual(devui.find_icon(readme), "")
        write(os.path.join(readme, ".github", "README.md"), "![Readme](<../art/square.png>)\n")
        png(os.path.join(readme, "art", "square.png"), 200)
        self.assertEqual(devui.find_icon(readme), os.path.join(readme, "art", "square.png"))
        write(os.path.join(readme, "deep", "README.md"), "![x](../art/deep.png)\n")   # (only the project's own README: its top, .github, docs)
        named = os.path.join(d, "Harman-EASY-Touch-Resolver")
        png(os.path.join(named, "assets", "harman_easytouch_resolver.png"), 128)
        png(os.path.join(named, "tests", "harman-easy-touch-resolver.png"), 128)   # (a test's own: never)
        png(os.path.join(named, "assets", "avatar.png"), 128)
        self.assertEqual(devui.find_icon(named), os.path.join(named, "assets", "harman_easytouch_resolver.png"))   # (named for it: before a logo)
        self.assertEqual(devui.find_icon(named, "Other"), os.path.join(named, "assets", "avatar.png"))   # (the project's name, as callboard.toml says it)
        os.remove(os.path.join(named, "assets", "harman_easytouch_resolver.png"))
        png(os.path.join(named, "res", "icon_192x192.png"), 192)
        png(os.path.join(named, "res", "app.ico"), 0)
        self.assertEqual(devui.find_icon(named), os.path.join(named, "res", "icon_192x192.png"))   # (an ICO after a PNG)
        droid = os.path.join(d, "Droid2")
        png(os.path.join(droid, "res", "mipmap-hdpi", "ic_launcher_round.png"), 72)
        png(os.path.join(droid, "src", "ic_launcher-playstore.png"), 512)
        self.assertEqual(devui.find_icon(droid), os.path.join(droid, "src", "ic_launcher-playstore.png"))
        os.remove(os.path.join(droid, "src", "ic_launcher-playstore.png"))
        self.assertEqual(devui.find_icon(droid), os.path.join(droid, "res", "mipmap-hdpi", "ic_launcher_round.png"))
        outside = os.path.join(d, "Outside")   # (a setting never names a file outside the project, nor an address)
        write(os.path.join(outside, "index.html"), '<link rel="icon" href="../secret.png"><link rel="icon" href="data:image/png;base64,x">')
        write(os.path.join(outside, "app.json"), json.dumps({"icon": 7}))
        self.assertEqual(devui.find_icon(outside), "")
        self.assertEqual(devui.size_sub(os.path.join(outside, "app.json")), 2 ** 20)
        self.assertEqual(devui._settings(os.path.join(outside, "missing.json")), {})
        self.assertEqual(devui._settings_text(os.path.join(outside, "missing.json")), "")
        os.symlink(os.path.join(outside, "gone.png"), os.path.join(outside, "icon.png"))   # (what can't be read: none)
        self.assertEqual(devui.find_icon(outside), "")
        with open(os.path.join(empty, "favicon.svg"), "w", encoding="utf-8") as fh:
            fh.write("<svg></script>")
        page = devui.page(empty)
        self.assertIn('const PROJECT = {"name": "Pentoniq", "icon": "data:image/svg+xml;base64,', page)
        self.assertNotIn("/*PROJECT*/", page)
        with open(os.path.join(empty, "favicon.svg"), "w", encoding="utf-8") as fh:
            fh.write("x")
        with open(os.path.join(empty, policy.FILE), "w", encoding="utf-8") as fh:
            fh.write('[config]\nversion = 2\nname = "</script><b>"\n')
        self.assertIn('"name": "<\\/script><b>"', devui.page(empty))   # (the name can't end the page's script)
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        brand = html[html.index('<div class="brand">'):html.index("</aside>")]
        self.assertIn('<div class="proj" id="proj"><span class="pico" id="projicon" aria-hidden="true"></span><span class="pn" id="projname"></span></div><small id="brandsub">', brand)
        self.assertIn('[PROJECT.name, named[WHERE]', html)   # (the tab's title: the project first)
        for want in ("async function showProject()", "showProject();", 'document.querySelectorAll(\'link[rel="icon"]\')', "const BADGE = 0.522;"):
            self.assertIn(want, html)
        css = _read(os.path.join(DEVLIB, "devui.css"), encoding="utf-8")
        for want in (".proj{", ".proj .pico{", ".proj .pico.mono{", ".proj .pn{"):
            self.assertIn(want, css)

    def test_the_ui_wears_the_theme_kit_as_sync_wrote_it(self):
        """The UI's themes are the theme kit, never edited by hand: every file as its manifest has it, none added or gone
        (callboard tool themekit check). Taking it again (ui/refresh.py) is the one way it changes."""
        from callboard import themekit
        self.assertEqual(themekit.edited(os.path.join(DEVLIB, "ui", "theme")), [])

    def test_the_theme_kit_is_made_from_dionysus_as_committed(self):
        """sync makes the kit from a Dionysus checkout's committed code (work not yet committed there stays out), with the
        defaults it's given in its script and its data; check finds a file edited by hand, and says when Dionysus has moved on."""
        import subprocess

        from callboard import themekit
        src = tempfile.mkdtemp(dir=TMP)
        os.makedirs(os.path.join(src, "plexcache", "web", "fonts"))
        # a stand-in Dionysus: what sync asks of its themes.py
        files = {"plexcache/__init__.py": "", "plexcache/i18n.py": "def M(s, **k):\n    return s\n",
                 "plexcache/themes.py": ('BUILT_IN_IDS = ("classic", "dionysus")\nBUILT_IN = [{"id": i, "name": i.title(), "fonts": {}, "decor": {}, '
                                         '"light": {"colors": {"bg": "#FFFFFF"}}, "dark": {"colors": {"bg": "#000000"}}} for i in BUILT_IN_IDS]\n'
                                         'COLORS, FONTS, DECOR = {"bg": "the page"}, ("System",), {}\n'
                                         'def css(s):\n    return ":root{--bg:#FFFFFF}\\n"\n'
                                         'def script(s):\n    return \'let SEL={"theme":"dionysus","mode":"light"},ASSETS={"decor.js":["vines"]};\\n\'\n'),
                 "plexcache/web/app.css": '@font-face{font-family:"A";src:url(/static/fonts/a.woff2)}\nbody{}\n', "plexcache/web/decor.js": "//\n", "plexcache/web/fonts/a.woff2": "f",
                 "plexcache/web/fonts/OFL.txt": "licence"}
        for rel, text in files.items():
            with open(os.path.join(src, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        def git(*a):
            subprocess.run(["git", "-C", src, *a], check=True, capture_output=True)
        git("init", "-q")
        git("add", ".")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "one")
        with open(os.path.join(src, "plexcache", "web", "app.css"), "w", encoding="utf-8") as fh:
            fh.write('@font-face{font-family:"A";src:url(/static/fonts/a.woff2)}\nbody{color:red}\n')   # (not committed: not in the kit)
        kit = os.path.join(tempfile.mkdtemp(dir=TMP), "theme")
        themekit.sync(kit, src)
        self.assertIn('SEL={"theme":"classic","mode":"auto"}', _read(os.path.join(kit, "theme.js"), encoding="utf-8"))
        self.assertTrue(_read(os.path.join(kit, "static", "app.css"), encoding="utf-8").endswith("body{}\n"))
        self.assertEqual(_read(os.path.join(kit, "fonts.css"), encoding="utf-8"), '@font-face{font-family:"A";src:url(/static/fonts/a.woff2)}\n')
        self.assertEqual(sorted(os.listdir(os.path.join(kit, "static", "fonts"))), ["OFL.txt", "a.woff2"])
        self.assertEqual(json.loads(_read(os.path.join(kit, "themes.json"), encoding="utf-8"))["default"], {"theme": "classic", "mode": "auto"})
        self.assertEqual((themekit.edited(kit), themekit.behind(kit, src)), ([], []))
        self.assertEqual(themekit.kits(os.path.dirname(kit)), [kit])   # (check with no folder: every kit in the project)
        with open(os.path.join(kit, "themes.css"), "a", encoding="utf-8") as fh:
            fh.write("/* by hand */\n")
        self.assertEqual(themekit.edited(kit), ["themes.css: changed"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(themekit.main(["check", kit, "--from", src]), 1)
        themekit.sync(kit, src)
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "two")   # (Dionysus moves on: its stylesheet)
        self.assertEqual(themekit.behind(kit, src), ["static/app.css"])
        # a page that doesn't wear the app's stylesheet: its theme.js loads nothing to draw the decorations
        bare = os.path.join(tempfile.mkdtemp(dir=TMP), "theme")
        themekit.sync(bare, src, decor=False)
        self.assertNotIn("decor.js", _read(os.path.join(bare, "theme.js"), encoding="utf-8"))
        self.assertIn('"decorations": false', _read(os.path.join(bare, "manifest.json"), encoding="utf-8"))
        self.assertEqual(themekit.behind(bare, src), [])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(themekit.main(["check", kit, "--from", src]), 4)
        self.assertIn("1 file behind Dionysus", out.getvalue())
        # on the board, its block is every check's (callboard/checks.py's run): a bar counting the kits and how many are
        # current, and the result line under it
        with mock.patch.dict(os.environ, {"CALLBOARD_PROGRESS": "feed", "CALLBOARD_DETAIL": ""}), contextlib.redirect_stdout(io.StringIO()) as out:
            rc = themekit.check([kit, bare], src)
        self.assertEqual(rc, 4)
        lines = _assert_standard_block(self, out.getvalue(), rc, total=2, title="Theme Kit")
        self.assertRegex(lines[1], r"0 │ +1 │ +0 │ +1 / +2\b")   # (one behind: a warning; the other current)
        self.assertIn("KIT BEHIND DIONYSUS", lines[0])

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
        CALLBOARD_KEEP_RUNS go."""
        folder, run = self.toy()
        rc, out = run("local", "--checks-only")
        self.assertEqual(rc, 1, out)   # (the build check fails: said, as on any run)
        self.assertIn("Local Copy · Dev Gate · Not a Git Checkout", out)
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
        self.assertEqual((plan["mode"], plan["kind"], plan["only"], plan["rules"], plan["phase"], plan["gate"], plan["diff"]),
                         ("local", "checks", "", "", "", "", False))   # (by hand: no gate, each integration's nearest gate's rules)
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
        self.assertIn("Local Copy · Dev Gate · Not a Git Checkout · One block again", out)
        self.assertNotIn("Unit Tests", out)
        with open(os.path.join(folder, "state", "callboard", "runs", self.records(folder)[-1], "plan.json"), encoding="utf-8") as fh:
            plan = json.load(fh)
        self.assertEqual(([s["id"] for s in plan["sections"]], plan["kind"], plan["only"]), (["build"], "only", "build"))
        rc, out = run("local", "--sync-only")   # (a push's: callboard local only checks)
        self.assertEqual(rc, 1, out)
        self.assertIn("--sync-only goes with push", out)
        rc, out = run("push", "local", "--sync-only")
        self.assertEqual(rc, 0, out)
        self.assertIn("Local Copy · Push only", out)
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
             "go": {"key": "p", "does": "Tour Push", "title": "Tour Push: nas", "doing": "pushing", "cmd": f"echo $WHAT >> {pushed}; echo Copied 1 file · restarted myapp",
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
            self.assertIn("  Tour \033[4mP\033[24mush: nas", sync.lines(100)[0])   # (its key's name for it, p underlined, while p works)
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
        self.assertIn("==> Tour Push:", _read(sync.log, encoding="utf-8"))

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

    def test_connected_to_isnt_shown_where_no_file_says_theres_a_tour(self):
        """A project with no callboard.toml (nor callboard.local.toml) has no Tour: the view hides nothing of its checks (there's
        no file to say what it has), but the Tour's copy isn't on the hub, and the page draws no Connected to, tabs, Push or
        Restart (installed("tour") is false where the view has no modules), nor asks the NAS how it stands."""
        from callboard import devui
        project = tempfile.mkdtemp(dir=TMP)   # (no callboard.toml here or above it)
        runs = tempfile.mkdtemp(dir=TMP)
        done = {"header": ["Local Copy"], "commit": "aaa", "started": 1.0, "ended": 9.0, "done": True, "aborted": False}
        self.record(runs, "20260101-100000-1", {"kind": "checks", "mode": "local", "header": ["Local Copy"], "sections": []},
                    dict(done, sections=[self.section("sync", "Tour: nas", "pass", "Copied 1 file", "s"), self.section("unit", "Unit Tests", "pass", "1 test passed", "u")]))
        with mock.patch.dict(os.environ, {"CALLBOARD_CONFIG": ""}):
            view = devui.Data(runs=runs, root=project).view()
        self.assertIsNone(view["modules"])
        self.assertEqual([b["id"] for b in view["blocks"]], ["unit"])
        page = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        found = re.search(r"^function installed\(m\) \{.*\}$", page, re.M)
        assert found is not None
        self.assertIn('!Array.isArray(VIEW.modules) ? m !== "tour" : VIEW.modules.includes(m)', found.group(0))
        conn = page[page.index("function connected() {"):]
        self.assertLess(conn.index('if (!installed("tour")) return null;'), conn.index("askStatus(false);"))   # (before the NAS is asked)

    def test_the_hub_shows_the_newest_word_on_each_block(self):
        """callboard/devui.py's view: the last full run's blocks (a run, or the checks alone), each from the newest record that has
        it — a block run again on its own, the copy alone, over it — with what it said the time before; the run under way
        (its state written just now, not done); the history."""
        from callboard import devui
        runs = tempfile.mkdtemp(dir=TMP)
        data = devui.Data(runs=runs, root=tempfile.mkdtemp(dir=TMP))
        mock.patch.object(data, "modules", return_value=["current", "build", "tour"]).start()   # (a Tour and both checks: nothing hidden)
        self.addCleanup(mock.patch.stopall)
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


    @needs(command="node")
    def test_what_couldnt_be_read_is_said_as_an_error_with_a_retry(self):
        """A block's output or detail the page couldn't get is an error, in the error banner's look, saying why, with Try
        again (devui.html's readFailed, the one form for every tool's page): never a grey line. A request with no answer
        at all (the server stopped, or started again elsewhere: "Failed to fetch") says so at the top of every page
        (lostBanner) until it answers again: once the poll has had no answer LOST_AFTER times in a row, never for one
        request or one beat that failed while the server's there (a run working hard, a tab woken from the background). And the server isn't stopped under a tab that's open but out of sight (its
        beats held back to one a minute)."""
        from callboard import devui
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        self.assertNotIn("Couldn't be read", html)
        out = html[html.index("function block(id)"):html.index("function generic(detail)")]
        self.assertIn('readFailed("the output", log, () => { delete LOGS[id]; render(); })', out)
        self.assertIn('readFailed("this page\'s detail", detail, () => { delete DETAILS[id]; render(); })', out)
        self.assertIn("readFailed(", html[html.index("function failedOutput()"):html.index("function card(b)")])
        self.assertIn("const lost = lostBanner();", html[html.index("function render()"):html.index("function renderNav()")])
        script = html[html.index("async function api("):html.index("function toast(text, err)")] + html[html.index("async function poll()"):html.index("function pickers()")]
        js = r"""
global.window = global;
const h = (tag, attrs, ...kids) => ({tag, attrs: attrs || {}, kids: kids.flat().filter(k => k !== null && k !== undefined)});
const text = (n) => typeof n === "string" ? n : n.kids.map(text).join("");
let LOST = false, MISSES = 0, renders = 0, VIEW = null, SHOWN = null, LOGS = {}, DETAILS = {}, WAS_BUSY = false;
const LOST_AFTER = 3, render = () => { renders++; }, TOKEN = "t", busy = () => false, editing = () => false, go = () => {};
global.setTimeout = (fn) => fn();
""" + script + html[html.index("window.pageLost = "):].split("\n", 1)[0] + r"""
(async () => {
  const out = {};
  const bad = readFailed("the output", {error: "no such block", gone: false}, () => { out.retried = true; });
  out.cls = bad.attrs.class; out.role = bad.attrs.role; out.bad = text(bad.kids[1]);
  const btn = bad.kids[bad.kids.length - 1]; out.btn = text(btn); btn.attrs.onclick();
  out.gone = text(readFailed("the output", {error: "Failed to fetch", gone: true}, () => {}));
  out.none = lostBanner();
  let asked = 0;
  global.fetch = () => { asked++; return Promise.reject(new TypeError("Failed to fetch")); };
  try { await api("/api/log?id=x"); } catch (e) { out.err = [e.message, e.gone]; }
  out.one = [LOST, MISSES];   // (one request with no answer: not lost)
  await poll(); await poll(); out.two = [LOST, MISSES];
  global.fetch = () => Promise.resolve({ok: false, status: 400, json: () => Promise.resolve({error: "no such block"})});
  await poll(); out.answered = [LOST, MISSES];   // (an error is an answer: the count starts again)
  global.fetch = () => { asked++; return Promise.reject(new TypeError("Failed to fetch")); };
  await poll(); await poll(); window.pageLost(); await new Promise(r => setImmediate(r));
  out.lost = [LOST, MISSES];   // (the third in a row, the beat's: lost)
  const top = lostBanner(); out.topCls = top.attrs.class; out.top = text(top);
  const before = asked; top.kids[top.kids.length - 1].attrs.onclick(); out.retry = asked - before; await new Promise(r => setImmediate(r));
  global.fetch = () => Promise.resolve({ok: true, json: () => Promise.resolve({run: "r"})});
  out.got = await api("/api/log?id=x"); out.back = [LOST, MISSES];
  console.log(JSON.stringify(out));
})();
"""
        got = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60)
        self.assertEqual(got.returncode, 0, got.stderr)
        r = json.loads(got.stdout)
        self.assertEqual((r["cls"], r["role"], r["btn"], r.get("retried")), ("banner bn-fail unsetup", "alert", "Try again", True))
        self.assertEqual(r["bad"], "Couldn't load the output. no such block")
        self.assertIn("callboard isn't answering", r["gone"])
        self.assertNotIn("Failed to fetch", r["gone"])
        self.assertIsNone(r["none"])   # (the server answering: no banner)
        self.assertEqual(r["err"], ["Failed to fetch", True])
        self.assertEqual((r["one"], r["two"], r["answered"], r["lost"]), ([False, 0], [False, 2], [False, 0], [True, 3]))
        self.assertEqual(r["topCls"], "banner bn-fail unsetup")
        self.assertIn("This page has lost touch with callboard.", r["top"])
        self.assertIn("callboard ui", r["top"])
        self.assertIn("A run started from here keeps going", r["top"])
        self.assertEqual(r["retry"], 1)   # (Try again: the poll asks at once)
        self.assertEqual((r["got"], r["back"]), ({"run": "r"}, [False, 0]))
        self.assertIn("window.pageLost = ", html)   # (the beat not answered: callboard/devpage.py's beat calls it)
        self.assertGreaterEqual(devui.BEAT_GONE, 120)
        self.assertIn("gone=(3.0, BEAT_GONE)", _read(os.path.join(DEVLIB, "devui.py"), encoding="utf-8"))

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

    def moved(self, **data):
        """tests/before-gates.toml (a file as callboard had it when a branch's role chose the rules: every kind of
        integration, a dev and a main branch) as it is now — ``callboard config migrate`` — as a Config."""
        import tomllib

        from callboard import policy
        with open(os.path.join(ROOT, "tests", "before-gates.toml"), "rb") as fh:
            got, _notes = policy.migrate(tomllib.load(fh))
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
                self.assertNotIn(name, policy.RESERVED, (kind, name))   # (a setting can't be named like a gate's table, or its own words)
        with self.assertRaises(ValueError):
            policy.Schema("tests", "T", {"merge": policy.Setting("level", "x")})
        for path in (os.path.join(ROOT, "callboard.toml"), os.path.join(DEVLIB, "starter.toml")):
            if os.path.isfile(path):   # (callboard's own file, where it has one: run as a guest, on the defaults, it hasn't)
                self.assertEqual(policy.Config(path).check(), [], path)
        self.assertEqual(self.moved().check(), [])
        bad = [{"unit": {"push": {"failures": "loud"}}}, {"unit": {"push": {"nothing": "fail"}}}, {"coverage": {"merge": {"settled": "high"}}},
               {"coverage": {"merge": {"settled": {"value": 98, "level": "fail"}}}},   # (the old way of saying a number's level)
               {"coverage": {"merge": {"settled": {"loud": 98}}}}, {"coverage": {"merge": {"settled": {"fail": 98, "github": ["warn"]}}}},
               {"unit": {"failures": "fail"}},                                         # (a rule outside any gate)
               {"unit": {"push": {"github": "yes"}}}, {"unit": {"release": {"into": {"main": {"failures": "warn"}}}}},
               {"branches": {"main": {"role": "boss"}}}, {"branches": {"feature": "x"}}, {"gates": {"deploy": {}}}, {"gates": {"push": {"github": True}}},
               {"github": {"enabled": "yes"}}, {"roles": {"boss": {}}}]
        for data in bad:
            with self.assertRaises(policy.ConfigError, msg=data):
                self.starter(**data).check()
        with self.assertRaisesRegex(policy.ConfigError, r"\[unit\] failures: a rule is a gate's — say it under \[unit.dev\], \[unit.push\], \[unit.merge\], \[unit.release\]"):
            self.starter(unit={"failures": "fail"}).check()
        import subprocess
        repo = ROOT   # (callboard's own file; run as a guest, with none, a project whose file is the starter)
        if not os.path.isfile(os.path.join(ROOT, "callboard.toml")):
            repo = os.path.realpath(tempfile.mkdtemp(dir=TMP))
            shutil.copy(os.path.join(DEVLIB, "starter.toml"), os.path.join(repo, "callboard.toml"))
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "policy.py"), "check", "--repo", repo], capture_output=True, text=True, timeout=60)
        self.assertEqual((got.returncode, got.stdout.strip()), (0, f"{os.path.join(repo, 'callboard.toml')}: ok"), got.stderr)

    def test_a_tools_option_is_only_where_that_tool_runs(self):
        """A check tool's option (mypy, Python Validation's: a checks setting with its tool) is a toggle a project ticks in
        that integration's table; off when it isn't set. Only an integration that runs the tool has it: Build Validation,
        of the same kind, says nothing of mypy, and a file that sets it there is refused, saying whose option it is."""
        from callboard import checks, policy
        self.assertEqual([policy.runs_tool(c, "typecheck") for c in ("callboard tool typecheck", "callboard tool typecheck --fix",
                          "cd x && callboard tool typecheck", "callboard tool typecheck2", "callboard tool buildcheck", "python3 -m mypy")],
                         [True, True, True, False, False, False])
        cfg = self.starter()
        ctx = policy.Context()
        gates = {g: cfg.table("types", g) for g in policy.GATES}
        self.assertFalse(checks.ticked(cfg.rules("types", ctx), "mypy"))   # (not set: off)
        self.assertIn("mypy: off", cfg.rules("types", ctx).said())
        cfg = self.starter(types={"mypy": True, **gates})   # (a setting: the integration's own, whatever the gate)
        self.assertTrue(all(checks.ticked(cfg.rules("types", policy.Context(rules=g)), "mypy") for g in ("", *policy.GATES)))
        self.assertIn("mypy: on", cfg.rules("types", ctx).said())
        self.assertEqual(cfg.rules("types", ctx).level("errors"), "fail")
        self.assertNotIn("mypy", cfg.rules("build", ctx).schema.settings)
        self.assertFalse([x for x in cfg.rules("build", ctx).said() if x.startswith("mypy")])
        self.assertFalse(checks.ticked(cfg.rules("build", ctx), "mypy"))
        self.assertEqual(cfg.check(), cfg.check())   # (read clean)
        with self.assertRaisesRegex(policy.ConfigError, r"\[build\] mypy: an option of callboard tool typecheck, which \[integrations.build\] doesn't run"):
            self.starter(build={"mypy": True}).check()
        with self.assertRaises(policy.ConfigError):
            self.starter(types={"mypy": "yes please"}).check()

    def test_branches_gates_and_tags(self):
        """[branches] names where releases are cut and where the work is merged (a pull request's base, by hand); each
        gate looks at what changed or at everything; a version tag is a release, a release candidate, a beta or an
        alpha ([tags]), and the release gate holds each to its own: PHASE_RULES."""
        from callboard import policy
        cfg = self.moved()
        self.assertEqual((cfg.release_branch(), cfg.development_branch()), ("main", "dev"))
        one = self.starter(branches={"release": "trunk"})
        self.assertEqual((one.release_branch(), one.development_branch()), ("trunk", "trunk"))   # (one branch is both)
        none = self.starter(branches={})
        self.assertEqual((none.release_branch(), none.development_branch()), ("", ""))           # (the repository's default branch)
        self.assertEqual([cfg.tag_phase(t) for t in ("v1.2.0", "v1.2.0-rc.3", "v1.2.0-beta.1", "v1.2.0-alpha.2", "nightly")],
                         [("release", "1.2.0"), ("freeze", "1.2.0"), ("preview", "1.2.0"), ("alpha", "1.2.0"), ("", "")])
        self.assertEqual(policy.PHASE_RULES, {"alpha": ("merge", ""), "preview": ("release", "warn"), "freeze": ("release", ""), "release": ("release", "")})
        self.assertEqual([cfg.gate(g) for g in policy.GATES], [{"diff": True, "base": ""}, {"diff": True, "base": ""}, {"diff": False, "base": ""}])
        self.assertEqual(self.starter(gates={"push": {"diff": False, "base": "origin/next"}}).gate("push"), {"diff": False, "base": "origin/next"})
        with self.assertRaises(policy.ConfigError):
            cfg.gate("deploy")
        # an integration runs at the gates it has a table for, and only for the branches it names
        self.assertEqual((cfg.gates_of("unit"), cfg.gates_of("future"), self.starter().gates_of("coverage")), (["push", "merge", "release"], ["push", "merge"], ["merge", "release"]))
        at = lambda gate, **more: policy.Context(rules=gate, **more)
        self.assertEqual([cfg.runs("future", at(g)) for g in ("", "push", "merge", "release")], [True, True, True, False])   # (by hand: everything that's on)
        php = self.starter(integrations={"old": {"kind": "tests", "cmd": "echo 7.4", "branches": ["release/1.*", "legacy"]},
                                         "new": {"kind": "tests", "cmd": "echo 8.3", "branches": ["main"]}, "any": {"kind": "tests", "cmd": "echo any"}},
                           old={"push": {}, "merge": {}}, new={"push": {}, "merge": {}}, any={"push": {}})
        on = lambda branch, **more: [i for i in ("old", "new", "any") if php.runs(i, at("push", branch=branch, **more))]
        self.assertEqual([on(b) for b in ("main", "release/1.4", "legacy", "topic", "")], [["new", "any"], ["old", "any"], ["old", "any"], ["any"], ["old", "new", "any"]])
        self.assertEqual([i for i in ("old", "new", "any") if php.runs(i, at("merge", branch="main", into="release/1.x"))], ["old"])   # (a pull request: the branch it's going into)
        self.assertEqual([i["branches"] for i in php.integrations()], [["release/1.*", "legacy"], ["main"], []])
        with self.assertRaises(policy.ConfigError):
            self.starter(integrations={"old": {"kind": "tests", "cmd": "x", "branches": "main"}}).check()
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
        cfg = policy.Config(os.path.join(repo, "callboard.toml"), {**self.moved().data, "config": {"version": 2, "version_file": "plexcache/__init__.py"}})
        self.assertEqual(cfg.version(), "0.16.0")
        self.assertEqual(policy.phase_tag(repo, cfg, "HEAD"), "v0.16.0-beta.2")   # (the beta of this very version: its preview)
        clean = {k: "" for k in os.environ if k.startswith(("CALLBOARD_", "GITHUB_"))}
        # the gates, by hand in that checkout: push and merge are their own; the release gate reads the tag this commit has
        push, merge, release = (policy.context(gate=gate, cfg=cfg, repo=repo, env=clean) for gate in policy.GATES)
        self.assertEqual((push.rules, push.cap, push.diff, push.branch, push.into, push.phase), ("push", "", True, "dev", "", "preview"))
        self.assertEqual((merge.rules, merge.diff, merge.branch, merge.into), ("merge", True, "main", "main"))   # (dev's pull request goes into main)
        self.assertEqual((release.rules, release.cap, release.diff, release.tag, release.phase), ("release", "warn", False, "v0.16.0-beta.2", "preview"))   # (a beta: the release's rules, as warnings)
        by_hand = policy.context(cfg=cfg, repo=repo, env=clean)
        self.assertEqual((by_hand.rules, by_hand.cap, by_hand.gate, by_hand.diff, by_hand.github), ("", "", "", False, False))
        self.assertTrue(policy.context(gate="push", cfg=cfg, repo=repo, env=clean | {"GITHUB_ACTIONS": "true"}).github)
        for tag, held in (("v0.16.0-alpha.1", ("merge", "", True, "alpha")), ("v0.16.0-rc.1", ("release", "", False, "freeze")), ("v0.16.0", ("release", "", False, ""))):
            g("-c", "user.name=t", "-c", "user.email=t@x", "commit", "-q", "--allow-empty", "-m", tag)
            g("tag", tag)
            ctx = policy.context(gate="release", cfg=cfg, repo=repo, env=clean)
            self.assertEqual((ctx.rules, ctx.cap, ctx.diff, ctx.phase, ctx.tag), (*held, tag), tag)   # (an alpha: the merge gate's rules, and its mode)
        g("-c", "user.name=t", "-c", "user.email=t@x", "commit", "-q", "--allow-empty", "-m", "on")
        ctx = policy.context(gate="release", cfg=cfg, repo=repo, env=clean)
        self.assertEqual((ctx.rules, ctx.cap, ctx.tag, ctx.base), ("release", "", "", "v0.16.0"))   # (no tag yet: the release it would be, against the last one)
        gh = policy.context(gate="release", cfg=cfg, repo=repo, env=clean | {"GITHUB_ACTIONS": "true", "GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": "v0.17.0-beta.1"})
        self.assertEqual((gh.rules, gh.cap, gh.tag, gh.github), ("release", "warn", "v0.17.0-beta.1", True))
        pr = policy.context(gate="merge", cfg=cfg, repo=repo, env=clean | {"GITHUB_ACTIONS": "true", "GITHUB_BASE_REF": "dev", "GITHUB_HEAD_REF": "topic"})
        self.assertEqual((pr.rules, pr.into, pr.branch), ("merge", "dev", "dev"))
        g("tag", "-d", "v0.16.0", "v0.16.0-rc.1", "v0.16.0-alpha.1")
        with open(os.path.join(repo, "plexcache", "__init__.py"), "w", encoding="utf-8") as fh:
            fh.write('__version__ = "0.16.22"\n')
        self.assertEqual(policy.phase_tag(repo, cfg, "HEAD"), "")   # (dev has moved on: no phase)
        self.assertEqual(policy.context(cfg=cfg, repo=repo, env=clean).phase, "")
        no_file = policy.Config(os.path.join(repo, "callboard.toml"), {**self.moved().data, "config": {"version": 2}})
        self.assertEqual((no_file.version(), policy.phase_tag(repo, no_file, "HEAD")), ("", "v0.16.0-beta.2"))   # (no version named: the tag as it stands)

    def test_a_gates_rules_are_the_integrations_own_there(self):
        """Each integration's rules are its gate's table: a level, a number with what missing it is (a failure's bar, a
        warning's, or both), targets. By hand (no gate) its nearest gate's. A pull request into a branch may differ
        ([<id>.merge.into."main"]); a cap (a beta's) holds nothing above a warning; on GitHub only what's ticked holds."""
        from callboard import policy
        cfg = self.moved()
        at = lambda gate, diff=False, **more: policy.Context(rules=gate, diff=diff, base="HEAD~1" if diff else "", **more)
        self.assertEqual([cfg.rules("unit", at(g)).level("warnings") for g in ("", "push", "merge", "release")], ["info", "info", "info", "fail"])
        self.assertEqual((cfg.rules("unit", at("")).gate, cfg.rules("coverage", at("")).gate, self.starter().rules("coverage", at("")).gate), ("push", "push", "merge"))   # (by hand: the nearest gate it has)
        self.assertEqual([cfg.rules("unit", at("merge", into=b)).level("warnings") for b in ("dev", "main", "")], ["info", "fail", "info"])   # (a pull request into main: the release's)
        self.assertEqual(cfg.rules("unit", at("release", cap="warn")).level("warnings"), "warn")   # (a beta: nothing above a warning)
        self.assertEqual([cfg.rules("future", at(g)).level("failures") for g in ("push", "release")], ["fail", "off"])   # (not the release gate's at all)
        self.assertEqual((cfg.rules("future", at("merge", into="main")).level("failures"), cfg.rules("future", at("merge", into="main")).held), ("fail", ["failures"]))   # ("off" in the branch's table, but a failing test is the baseline's: never less than a failure)
        r = cfg.rules("coverage", at("release"))
        self.assertEqual((r.value("settled"), r.value_level("settled"), r.value("every_line"), r.value_level("every_line"), r.value("each_file"), r.value("fresh_days")),
                         (98, "warn", 98, "fail", 90, 14))   # (a number, and what missing it is; a window of days is a setting)
        self.assertEqual((r.bars("every_line"), r.judge("every_line", 97.9), r.judge("every_line", 98), r.judge("settled", 50)), ({"fail": 98}, "fail", "off", "warn"))
        self.assertEqual((r.value("changed"), r.skipped("every_line"), r.held), (None, False, ["fresh", "settled", "not_measured", "every_line", "each_file"]))
        d = cfg.rules("coverage", at("merge", diff=True))
        self.assertEqual((d.value("changed"), d.value("settled"), d.value("every_line")), (90, 98, None))
        d = self.moved(coverage={"fresh_days": 14, "merge": {"every_line": {"fail": 98}, "settled": {"warn": 98}}}).rules("coverage", at("merge", diff=True))
        self.assertEqual((d.skipped("every_line"), d.value("every_line"), d.held), (True, None, ["settled"]))   # (full-only rules are skipped in diff mode, and said so)
        self.assertIn("every_line: skipped in diff mode", d.said())
        # a number with a failure's bar and a warning's
        two = self.moved(coverage={"fresh_days": 14, "merge": {"github": True, "changed": {"fail": 90, "warn": 95, "github": ["fail"]}, "fresh": {"level": "warn", "github": False},
                                                              "settled": 97, "not_measured": "info"}})
        t = two.rules("coverage", at("merge", diff=True))
        self.assertEqual((t.bars("changed"), [t.judge("changed", n) for n in (89, 90, 94.9, 95)], t.value("changed"), t.value_level("changed")),
                         ({"fail": 90, "warn": 95}, ["fail", "warn", "warn", "off"], 95, "warn"))
        self.assertEqual((t.bars("settled"), t.github("changed"), t.github("fresh"), t.github("settled"), t.github("not_measured")),
                         ({"fail": 97}, ["fail"], [], ["fail"], ["info"]))   # (a bare number is a failure's bar; the table's github, unless the rule says)
        self.assertIn("changed: fail under 90%, warn under 95%", t.said())
        capped = two.rules("coverage", at("merge", diff=True, cap="warn"))
        self.assertEqual((capped.bars("changed"), capped.judge("changed", 50)), ({"warn": 95}, "warn"))   # (a beta: both warnings, the outermost bar stands)
        hub = two.rules("coverage", at("merge", diff=True, github=True))   # (as GitHub runs it: only what's ticked for it)
        self.assertEqual((hub.bars("changed"), hub.level("fresh"), hub.level("not_measured"), hub.held), ({"fail": 90}, "off", "info", ["changed", "settled", "not_measured"]))
        self.assertEqual([two.runs("coverage", at(g, github=True)) for g in ("push", "merge", "release")], [False, True, False])
        quiet = self.moved(coverage={"merge": {"fresh": "warn"}, "push": {"github": True}})
        self.assertEqual([quiet.runs("coverage", at(g, github=gh)) for g, gh in (("merge", False), ("merge", True), ("push", True))], [True, False, True])   # (nothing ticked: not GitHub's; no rule to tick: its gate's table)
        i = cfg.rules("i18n", at("release"))
        self.assertEqual((i.target_for("targets", "fr"), i.targets_level("targets"), i.level("unused")), (100, "fail", "fail"))
        self.assertEqual((cfg.rules("i18n", at("push")).target_for("targets", "fr"), cfg.rules("i18n", at("release", cap="warn")).targets_level("targets")), (0, "warn"))
        self.assertEqual([cfg.rules("upkeep", at(g, into=b)).text("move") for g, b in (("push", ""), ("release", ""), ("merge", "dev"), ("merge", "main"))], ["all", "minor", "all", "minor"])   # (a setting a gate may say its own)
        self.assertEqual(cfg.rules("release", at("push")).items("manual_items"), ["Read the release notes through", "Check the README's screenshots still match"])
        self.assertEqual((cfg.rules("audit", at("merge", diff=True, into="main")).level("changed"), cfg.rules("audit", at("merge", diff=True)).level("changed")), ("fail", "warn"))
        with self.assertRaises(KeyError):   # (a tool asking for a setting its schema hasn't got: the tool's mistake, not the file's)
            cfg.rules("unit", at("push")).level("nothing")

    def test_a_file_from_before_the_gates_is_moved(self):
        """A callboard.toml from when a branch's role chose the rules is refused, saying how to move it; ``callboard config
        migrate`` shows it as it is now (--write saves it, the old file kept beside it), and the result checks clean."""
        import subprocess
        import tomllib

        from callboard import policy
        with open(os.path.join(ROOT, "tests", "before-gates.toml"), "rb") as fh:
            old = tomllib.load(fh)
        self.assertTrue(policy.legacy(old))
        with self.assertRaisesRegex(policy.ConfigError, "callboard config migrate"):
            policy.Config("", old)
        new, notes = policy.migrate(old)
        self.assertFalse(policy.legacy(new))
        self.assertEqual((new["config"]["version"], new["branches"], new["github"]), (2, {"release": "main", "development": "dev"}, {"enabled": False}))
        self.assertTrue(all(k not in new for k in ("roles", "phases", "gates")))
        self.assertEqual(new["unit"], {"push": {"failures": "fail", "warnings": "info", "skipped": "info"},
                                       "merge": {"github": True, "failures": "fail", "warnings": "info", "skipped": "info", "into": {"main": {"warnings": "fail"}}},
                                       "release": {"github": True, "failures": "fail", "warnings": "fail", "skipped": "info"}})
        self.assertEqual((new["coverage"]["fresh_days"], new["coverage"]["merge"]["changed"], new["coverage"]["release"]["every_line"], new["coverage"]["release"]["settled"]),
                         (14, {"warn": 90}, {"fail": 98}, {"warn": 98}))   # (a number's level was the integration's, or its own)
        self.assertNotIn("release", new["future"])   # (everything of it off for a release: not that gate's)
        self.assertTrue(any("roles are gone" in n for n in notes))
        folder = tempfile.mkdtemp(dir=TMP)
        path = os.path.join(folder, "callboard.toml")
        shutil.copyfile(os.path.join(ROOT, "tests", "before-gates.toml"), path)
        run = lambda *a: subprocess.run([sys.executable, os.path.join(DEVLIB, "policy.py"), *a, "--repo", folder], capture_output=True, text=True, timeout=60)
        refused = run("check")
        self.assertEqual(refused.returncode, 2)
        self.assertIn("callboard config migrate", refused.stderr)
        shown = run("migrate")
        self.assertEqual((shown.returncode, tomllib.loads(shown.stdout)), (0, new), shown.stderr)
        self.assertIn("nothing written", shown.stderr)
        self.assertTrue(policy.legacy(tomllib.loads(_read(path, encoding="utf-8"))))
        self.assertEqual(run("migrate", "--write").returncode, 0)
        self.assertEqual((tomllib.loads(_read(path, encoding="utf-8")), policy.legacy(tomllib.loads(_read(path + ".before-gates", encoding="utf-8")))), (new, True))
        self.assertEqual((run("check").returncode, run("migrate").stdout.strip()), (0, f"{os.path.realpath(path)}: nothing to move (the gates hold its rules already)"))

    def test_the_context_is_what_every_check_is_told(self):
        from callboard import policy
        cfg = self.starter()
        ctx = policy.context(cfg=cfg, env={"CALLBOARD_CONTEXT": "1", "CALLBOARD_RULES": "release", "CALLBOARD_CAP": "warn", "CALLBOARD_BRANCH": "main", "CALLBOARD_PHASE": "preview",
                                           "CALLBOARD_TAG": "v1.0.0-beta.1", "CALLBOARD_INTO": "", "CALLBOARD_GITHUB": "1",
                                           "CALLBOARD_DIFF": "1", "CALLBOARD_GATE": "release", "CALLBOARD_BASE": "v0.9.0", "CALLBOARD_CODE": "local"})
        self.assertEqual((ctx.rules, ctx.cap, ctx.github, ctx.branch, ctx.phase, ctx.tag, ctx.diff, ctx.gate, ctx.base, ctx.mode),
                         ("release", "warn", True, "main", "preview", "v1.0.0-beta.1", True, "release", "v0.9.0", "diff"))
        env = ctx.env()
        self.assertEqual(sorted(env), ["CALLBOARD_BASE", "CALLBOARD_BRANCH", "CALLBOARD_CAP", "CALLBOARD_CODE", "CALLBOARD_CONFIG", "CALLBOARD_CONTEXT", "CALLBOARD_DIFF", "CALLBOARD_FOCUS", "CALLBOARD_FOCUS_WHY", "CALLBOARD_GATE",
                                       "CALLBOARD_GITHUB", "CALLBOARD_INTO", "CALLBOARD_PHASE", "CALLBOARD_RULES", "CALLBOARD_TAG"])
        self.assertEqual(policy.context(cfg=cfg, env=env).__dict__ | {"root": "", "config": ""}, ctx.__dict__ | {"root": "", "config": ""})   # (round trip: nothing asked of git)
        with self.assertRaises(policy.ConfigError):
            policy.context(cfg=cfg, env={"CALLBOARD_CONTEXT": "1", "CALLBOARD_RULES": "boss"})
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
        self.assertEqual(policy.letters(["Ho", "Ho", "Ho"]), ["h", "o", ""])   # (none left: no key)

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

    def test_a_block_that_waits_sits_under_what_it_waits_for(self):
        from callboard import plan
        ints = [{"id": "a"}, {"id": "b"}, {"id": "c", "after": ["a"]}, {"id": "d", "after": ["a", "b"]}, {"id": "e", "after": ["c"]},
                {"id": "f", "after": ["gone"]}, {"id": "x", "after": ["y"]}, {"id": "y", "after": ["x"]}]
        self.assertEqual([i["id"] for i in plan.beneath(ints)], ["a", "c", "e", "b", "d", "f", "x", "y"])

    def test_the_plan_is_the_board(self):
        from callboard import plan, policy
        folder = tempfile.mkdtemp(dir=TMP)
        path = _toml(folder, unit="echo 3 tests passed", future="echo future", types="echo 0 errors", coverage="echo covered",
                     i18n="echo translated", upkeep="echo current", style="python3 dev/style.py check")
        cfg = policy.Config(path)
        req = {"want": "check", "code": "local", "src": folder, "root": folder, "config": path, "self": "/x/callboard", "orig_args": ["local"],
               "env": _policy_env(CALLBOARD_CONFIG=path), "tty": True, "label": "Local Copy", "commit": "abc", "action": "check",
               "sync": {"id": "sync", "title": "Sync to nas", "cmd": "echo synced", "after": "__AFTER__", "page": "s"}}
        got, ids = plan.build(req, cfg)
        self.assertEqual(ids, ["unit", "coverage", "future", "types", "i18n"])   # (the checks whose result the run's is: not the dependencies, nor the looks)
        # (a block that waits for another, Coverage for the Unit Tests, sits directly under it: the file has it after Code Validation)
        self.assertEqual([s["id"] for s in got["sections"]], ["sync", "unit", "coverage", "future", "types", "i18n", "upkeep", "style"])
        self.assertEqual((got["header"], got["rules"], got["kind"], got["hub_key"], got["letters"]), (["Local Copy"], "", "run", "h",
                         {"unit": "u", "future": "e", "types": "v", "coverage": "c", "i18n": "t", "upkeep": "d", "style": "w"}))
        unit = got["sections"][1]
        self.assertEqual((unit["cmd"], unit["cwd"], unit["env"]["CALLBOARD_INTEGRATION"], unit["env"]["CALLBOARD_RULES"], unit["warn"], unit["tell"], unit["not_run_rc"], unit["page"]),
                         ("echo 3 tests passed", folder, "unit", "", {"rc": 4}, {"rc": 3}, 5, "u"))
        self.assertEqual((got["sections"][3]["stop_with"], got["sections"][2]["after"], got["sections"][0]["after"]), (["unit"], ["unit"], []))
        upkeep = got["sections"][6]
        self.assertEqual((upkeep["cmd"], upkeep["then"]["after"], upkeep["env"]["CALLBOARD_COPY"]), ("export CALLBOARD_UPKEEP=look; echo current", ids, folder))
        self.assertEqual((got["sections"][7]["key"]["key"], got["sections"][7]["then"]["cmd"], got["sections"][7]["finale"]["cmd"]),
                         ("r", "python3 dev/style.py sample", "python3 dev/style.py review --step"))
        # --tests-first: the copy waits for the checks; a passed run: the tests' and checks' blocks only tell, the rest run again
        got, _ = plan.build(req | {"tests_first": True}, cfg)
        self.assertEqual((got["sections"][0]["after"], got["header"]), (ids, ["Local Copy · Tests first"]))
        got, ids = plan.build(req | {"want": "passed", "passed": {"when": "just now", "last": {"unit": "3 tests passed"}}, "future_passed": True}, cfg)
        self.assertEqual(ids, ["coverage", "i18n"])
        self.assertEqual([(s["id"], s.get("info", "")) for s in got["sections"]],
                         [("sync", ""), ("unit", "already passed"), ("coverage", ""), ("future", "already passed"), ("types", "already passed"), ("i18n", ""), ("upkeep", ""), ("style", "")])
        self.assertEqual(got["sections"][1]["cmd"], "printf '%s\\n' 'Passed just now · 3 tests passed'")
        self.assertEqual(got["sections"][2]["after"], [])   # (coverage: from what the tests saved, quick)
        got, ids = plan.build(req | {"want": "passed", "passed": {"when": "just now", "last": {}}, "future_passed": False}, cfg)
        self.assertNotIn("future", [s["id"] for s in got["sections"]])   # (the future tests didn't pass: run again)
        # --only one block, --skip-tests, --skip-future, --no-sample, a release's code, a gate in diff mode
        got, ids = plan.build(req | {"only": "types", "sync": None}, cfg)
        self.assertEqual(([s["id"] for s in got["sections"]], ids, got["kind"], got["header"]), (["types"], ["types"], "only", ["Local Copy · One block again"]))
        got, ids = plan.build(req | {"skip_tests": True, "sync": None}, cfg)
        self.assertEqual(([s["id"] for s in got["sections"]], ids), (["checks", "upkeep"], []))
        got, ids = plan.build(req | {"skip_future": True, "no_sample": True, "sync": None}, cfg)
        self.assertEqual((got["sections"][2]["info"], ids, got["sections"][-1]["env"]["CALLBOARD_SAMPLE"], "then" in got["sections"][-1]), ("skipped", ["unit", "coverage", "types", "i18n"], "0", False))
        got, _ = plan.build(req | {"env": _policy_env("", CALLBOARD_CONFIG=path, CALLBOARD_PHASE="freeze", CALLBOARD_TAG="v1.0.0-rc.1"), "sync": None}, cfg)
        self.assertEqual(got["header"], ["Local Copy · freeze (v1.0.0-rc.1)"])
        got, _ = plan.build(req | {"env": _policy_env("push", diff=True, gate="push", base="origin/dev", CALLBOARD_CONFIG=path), "sync": None, "checks_only": True}, cfg)
        self.assertEqual((got["header"], got["gate"], got["diff"], got["kind"]), (["Local Copy · push gate · Diff"], "push", True, "checks"))
        # a gate's run: the integrations with a table for it (Coverage and Translations aren't the push gate's); on GitHub, the ones with a rule ticked for it there
        _, ids = plan.build(req | {"env": _policy_env("push", diff=True, gate="push", base="origin/dev", CALLBOARD_CONFIG=path), "sync": None, "checks_only": True}, cfg)
        self.assertEqual(ids, ["unit", "future", "types"])
        _, ids = plan.build(req | {"env": _policy_env("merge", diff=True, gate="merge", base="origin/dev", CALLBOARD_CONFIG=path), "sync": None, "checks_only": True}, cfg)
        self.assertEqual(ids, ["unit", "coverage", "future", "types", "i18n"])
        _, ids = plan.build(req | {"env": _policy_env("push", diff=True, gate="push", base="origin/dev", CALLBOARD_CONFIG=path, CALLBOARD_GITHUB="1"), "sync": None, "checks_only": True}, cfg)
        self.assertEqual(ids, [])   # (the starter ticks nothing of the push gate for GitHub)
        got, ids = plan.build(req | {"env": _policy_env("release", gate="release", CALLBOARD_CONFIG=path, CALLBOARD_CAP="warn", CALLBOARD_PHASE="preview", CALLBOARD_TAG="v1.0.0-beta.1", CALLBOARD_GITHUB="1"), "sync": None, "checks_only": True}, cfg)
        self.assertEqual((ids, got["header"], got["cap"]), (["unit", "coverage", "types", "i18n"], ["Local Copy · preview (v1.0.0-beta.1) · release gate, warnings only"], "warn"))

    def test_the_file_is_written_as_it_is_read(self):
        """dumps (the UI's save) writes a file tomllib reads back the same: tables for the top level, each integration,
        each gate's rules under an integration and each branch a merge goes into; inline tables for a number with what
        missing it is and the targets."""
        import tomllib

        from callboard import policy
        data = self.moved(gates={"push": {"diff": False}}).data
        data["coverage"]["merge"]["changed"] = {"fail": 90, "warn": 95, "github": ["fail"]}
        data["integrations"]["unit"]["branches"] = ["main", "release/*"]
        text = policy.dumps(data)
        self.assertEqual(tomllib.loads(text), data)
        self.assertIn('\n[coverage.release]\ngithub = true\nfresh = "warn"\nsettled = {warn = 98}', text)
        self.assertIn('\nchanged = {fail = 90, warn = 95, github = ["fail"]}\n', text)
        self.assertIn('\n[i18n.release]\ngithub = true\ntargets = {"*" = 100}', text)
        self.assertIn('\n[integrations.unit]\ntitle = "Unit Tests"', text)
        self.assertIn('\n[unit.merge.into.main]\nwarnings = "fail"', text)
        self.assertIn('\n[branches]\nrelease = "main"\ndevelopment = "dev"', text)
        self.assertIn('\n[gates.push]\ndiff = false', text)
        with open(os.path.join(DEVLIB, "starter.toml"), "rb") as fh:
            starter = tomllib.load(fh)
        self.assertEqual(tomllib.loads(policy.dumps(starter)), starter)

    def test_a_project_with_its_own_environment_runs_its_checks_in_it(self):
        """A project with a .venv (or venv) runs its checks as in that environment activated: its bin first on PATH (then
        callboard's, for callboard tool …), VIRTUAL_ENV said — so callboard.toml names python3 and pytest plainly, the same
        on every computer and on GitHub, which has none."""
        import subprocess

        from callboard import plan, policy
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        cfg = policy.Config(_toml(folder, unit="python3 -c 'import sys; print(sys.prefix)'"))
        req = {"want": "checks", "code": "local", "src": folder, "root": folder, "config": cfg.path, "self": "/x/callboard", "orig_args": [],
               "env": _policy_env(CALLBOARD_CONFIG=cfg.path), "tty": False, "label": "Local Copy", "commit": "", "action": "check",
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
               "env": _policy_env(CALLBOARD_CONFIG=cfg.path), "tty": False, "label": "Local Copy", "commit": "", "action": "check",
               "checks_only": True, "sync": None}
        the_plan, _ids = plan.build(req, cfg)
        by = {sec["id"]: sec for sec in the_plan["sections"]}
        self.assertEqual(by["unit"]["cmd"], "echo 1 test passed")
        got = subprocess.run(["sh", "-c", by["types"]["cmd"]], capture_output=True, text=True, timeout=20)
        self.assertEqual((got.returncode, got.stdout.strip()), (policy.BROKEN, "Code Validation needs no-such-tool-here and nor-this-one, which "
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
                     '[audit.push]\nfindings = "warn"\n\n[unit.push]\nskipped = "fail"\n')
        with mock.patch.dict(os.environ, {"CALLBOARD_GATE": "", "GITHUB_ACTIONS": "", "CALLBOARD_LOCAL": ""}):
            cfg = policy.Config(path)
            self.assertEqual([(i["id"], i["local"]) for i in cfg.integrations()], [("unit", False), ("types", False), ("audit", True)])
            self.assertEqual(cfg.rules("unit", policy.Context()).level("skipped"), "fail")
            self.assertEqual(cfg.check(), [])
            self.assertNotIn("audit", cfg.own["integrations"])   # (the file as it is: what the UI edits and saves)
            self.assertEqual(policy.save(cfg, cfg.own), _read(path, encoding="utf-8"))   # (saved: nothing of the local file in it)
            self.assertEqual(policy.find_file(folder), os.path.realpath(path))
            for env in ({"CALLBOARD_GATE": "push"}, {"GITHUB_ACTIONS": "true"}, {"CALLBOARD_LOCAL": "0"}):
                with mock.patch.dict(os.environ, env):
                    held = policy.Config(path)
                    self.assertEqual([i["id"] for i in held.integrations()], ["unit", "types"], env)
                    self.assertEqual(held.rules("unit", policy.Context()).level("skipped"), "info", env)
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


def _call_args(text: str, at: int) -> list[str]:
    """The top-level arguments of the call in ``text`` whose "(" is at ``at``, however many lines it runs over (what's
    in a string or a comment isn't read as code)."""
    out, depth, start, i, quote = [], 0, at + 1, at, ""
    while True:
        c = text[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = ""
        elif c in "\"'`":
            quote = c
        elif text.startswith("//", i):   # (a comment: to its line's end)
            i = text.index("\n", i) - 1
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                out.append(text[start:i].strip())
                return out
        elif c == "," and depth == 1:
            out.append(re.sub(r"^(//[^\n]*\n\s*)+", "", text[start:i].strip()))
            start = i + 1
        i += 1


def _bare_option_rows(html: str) -> list[str]:
    """The rows a page's code draws with a field in them (an input, a select, a textarea, or one handed in as ``field``)
    and no info button: each row not made by withInfo, read to the end of its call — over as many lines as it's
    written on, so a field on the row's next line is found as one on its first is. [] where every option has one."""
    bare = []
    for m in re.finditer(r'(?<!withInfo\()h\("\w+", \{class: "(?:[^"]* )?(?:row|brow|rule)(?: [^"]*)?"', html):
        call = ", ".join(_call_args(html, html.index("(", m.start())))
        if re.search(r'h\("(input|select|textarea)"|,\s*field\s*(,|$)', call):
            bare.append(f"line {html.count(chr(10), 0, m.start()) + 1}: {call[:120]}")
    return bare


def _hit(m: re.Match[str] | None) -> re.Match[str]:
    """A match that has to be there (the test fails where it isn't)."""
    assert m is not None
    return m


class FailedTestIssueTests(unittest.TestCase):
    def test_a_failed_test_is_an_issue_by_its_name(self):
        """callboard's own test runner: a test that fails is one of the board's Issues by its name, with the command
        that runs it again where the runner gives one — so the Issues never show the run's last line (its versions) for it."""
        from callboard import unittests
        t = unittests.Tally.__new__(unittests.Tally)
        t.failed = t.skipped = t.warned = 0
        t.skips, t.missing, t.failures, t.progress = [], {}, [], None
        with mock.patch.object(unittests, "issue") as issue, mock.patch.object(unittests, "tell"):
            t.end("pkg.TestA", True, False, "boom", fix="go test pkg -run '^TestA$'")
            t.end("pkg.TestB", False, False)
        issue.assert_called_once_with("error", "FAIL: pkg.TestA", fix="go test pkg -run '^TestA$'")


class OwnPackagesTests(unittest.TestCase):
    def test_a_projects_own_npm_package_is_found_in_its_root_or_dev(self):
        """checks.own_packages: the project's folder (its root, else dev) whose package.json names the package and has it
        installed — what the page checks run on before callboard's own Playwright; "" when it's only named, or not there."""
        from callboard import checks
        root = tempfile.mkdtemp()
        self.assertEqual(checks.own_packages("playwright", root), "")
        dev = os.path.join(root, "dev")
        os.makedirs(dev)
        with open(os.path.join(dev, "package.json"), "w", encoding="utf-8") as fh:
            json.dump({"devDependencies": {"playwright": "1.0.0"}}, fh)
        self.assertEqual(checks.own_packages("playwright", root), "")   # (named, not installed)
        os.makedirs(os.path.join(dev, "node_modules", "playwright"))
        with open(os.path.join(dev, "node_modules", "playwright", "package.json"), "w", encoding="utf-8") as fh:
            fh.write("{}")
        self.assertEqual(checks.own_packages("playwright", root), dev)
        self.assertEqual(checks.own_packages("eslint", root), "")


class SkipFoldTests(unittest.TestCase):
    def test_tests_skipped_for_one_reason_are_one_issue(self):
        """Tests skipped for the same reason are one issue — how many, why, and which (their class said once) — in the
        Issues and above the board, where a reason said once isn't said again as more of them come; any other issue as it is."""
        from callboard import board
        why = "needs pages (tool), which isn't fetched here"
        found = [{"level": "notice", "text": f"PageChecks.test_{x} skipped: {why}", "fix": "", "where": ""} for x in "abc"]
        other = {"level": "warning", "text": "something else", "fix": "", "where": ""}
        alone = {"level": "notice", "text": "T.test_x skipped: by hand only", "fix": "", "where": ""}
        got = board.folded([found[0], other, *found[1:], alone])
        self.assertEqual([(i["text"], i.get("more", "")) for i in got],
                         [(f"3 tests skipped: {why}", "PageChecks: test_a, test_b, test_c"), ("something else", ""), ("T.test_x skipped: by hand only", "")])
        self.assertEqual(board.issue_lines("Unit Tests", got[:1]), ["    Unit Tests · notice", f"      3 tests skipped: {why}", "        PageChecks: test_a, test_b, test_c"])
        b = board.Board({"header": ["x"], "sections": [{"id": "unit", "title": "Unit Tests", "cmd": "true"}]}, tempfile.mkdtemp(), tty=True)
        s = b.by_id["unit"]
        s.fresh = [found[0]]
        self.assertIn("PageChecks.test_a skipped", b.telling(s))
        s.fresh = [found[1], found[2], other]
        said = b.telling(s)
        self.assertNotIn("skipped", said)
        self.assertIn("something else", said)


class LiveFindingTests(unittest.TestCase):
    """Every warning and error, from every integration, the one way: a tool reports a finding through the shared code
    (callboard/progress.py's issue: a check's through callboard/checks.py's run, which says each one so), and the board
    says it as it comes — above itself while the run goes on, under its integration's title and with its level — and
    again in its Issues at the end. No integration is left out: the lists are what callboard sets up, not ones typed here."""

    LEVELS = ("error", "warning", "notice")

    @staticmethod
    def integrations() -> dict[str, str]:
        """Every integration callboard knows (the catalogue's, and My standard): its id and title."""
        from callboard import standard
        with open(os.path.join(DEVLIB, "catalog.toml"), "rb") as fh:
            got = {k: str(e["title"]) for k, e in tomllib.load(fh).items() if isinstance(e, dict) and e.get("cmd")}
        got[str(standard.CHECK.get("id") or "standard")] = str(standard.CHECK.get("title") or "My standard")
        return got

    @staticmethod
    def tools() -> set[str]:
        """Every tool module callboard puts on the board: the catalogue's, the starter's, what ``callboard init`` finds,
        and My standard's."""
        from callboard import install, standard
        cmds = [str(standard.CHECK["cmd"])]
        with open(os.path.join(DEVLIB, "catalog.toml"), "rb") as fh:
            cmds += [str(e.get("cmd") or "") for e in tomllib.load(fh).values() if isinstance(e, dict)]
        with open(os.path.join(DEVLIB, "starter.toml"), "rb") as fh:
            cmds += [str(i.get("cmd") or "") for i in tomllib.load(fh)["integrations"].values()]
        folder = tempfile.mkdtemp(dir=TMP)
        for rel, text in {"pyproject.toml": "[tool.mypy]\n", "a.py": "", "tests/test_a.py": "", "run.sh": "#!/bin/sh\n", ".github/workflows/ci.yml": "on: push\n",
                          "Dockerfile": "FROM scratch\n", "web/app.css": "", "web/index.html": ""}.items():
            os.makedirs(os.path.dirname(os.path.join(folder, rel)) or folder, exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        cmds += [str(i["cmd"]) for i in install.detect(folder)]
        return {f"{m.group(1)}.py" for c in cmds if (m := re.search(r"\bcallboard tool ([a-z][a-z0-9_]*)\b", c))}

    def test_every_integration_reports_its_findings_through_the_shared_code(self):
        """Every tool callboard puts on the board reports what it finds through the shared code: a check through
        callboard/checks.py's run (which says every finding as an issue), any other through progress.issue itself (or
        by passing on a run that does: progress.placed). None writes the board a finding its own way, and what's told in
        full (progress.tell) is never in a finding's place. A tool added tomorrow is held to this the day it's added."""
        tools = self.tools()
        self.assertGreaterEqual(tools, {"envcheck.py", "themekit.py", "unittests.py", "typecheck.py", "coverage.py", "style.py", "upkeep.py", "standard.py"})
        for name in sorted(tools):
            text = _read(os.path.join(DEVLIB, name), encoding="utf-8")
            # (or a run of tests on the tests' own tally, unittests.Tally: each failure and warning an issue as it ends)
            through = "checks.run(" in text or re.search(r"(?<![\w.])issue\(", text) or "placed(" in text or "unittests.Tally(" in text
            self.assertTrue(through, f"callboard/{name} reports no finding through the shared code (checks.run, or progress.issue): "
                                     "its warnings and errors would be said only at the end, or not at all")
        for name in sorted(x for x in os.listdir(DEVLIB) if x.endswith(".py")):
            text = _read(os.path.join(DEVLIB, name), encoding="utf-8")
            if name not in ("progress.py", "board.py"):   # (the shared code itself: what writes a record, and what reads it)
                self.assertIsNone(re.search(r'''json\.dumps\(\s*\{\s*["'](?:issue|tell)["']''', text), f"callboard/{name} writes the board a finding its own way: progress.issue is the one way")
            if re.search(r"^from callboard\.progress import [^\n]*\btell\b", text, re.M):
                self.assertTrue(re.search(r"(?<![\w.])issue\(", text), f"callboard/{name} tells a finding in full (progress.tell) without reporting it (progress.issue)")
        shared = _read(os.path.join(DEVLIB, "checks.py"), encoding="utf-8")
        self.assertIn("told[i] = report(got)", shared, "checks.run no longer says every check's findings as it ends")
        self.assertIsNone(re.search(r"(?<![\w.])tell\(", shared), "checks.run says a finding outside progress.issue")

    def test_a_check_says_every_finding_as_it_ends(self):
        """callboard/checks.py's run — every check tool's — says each finding of a check as that check ends, whatever its
        level (a warning and a note as an error), and one that couldn't run as an error: not once the slowest check is
        done, and never only what fails."""
        from callboard import checks
        from callboard.checks import Check, Finding, Outcome
        from callboard.progress import FEED, record
        out = io.StringIO()
        seen: list[list[dict]] = []

        def quick() -> Outcome:
            return Outcome("Commands", "", [Finding("Commands", "callboard.toml", 12, 0, "warning", "mvn isn't on this computer", "missing", level="warn"),
                                            Finding("Commands", "", 0, 0, "error", "python3 isn't on this computer", "missing", level="fail"),
                                            Finding("Commands", "", 0, 0, "information", "ruby is older than the newest", "old", level="info")])

        def broken() -> Outcome:
            return Outcome("Ruff", "0.17.5", None, "Ruff didn't run: no such option")

        def slow() -> Outcome:   # (still running: what the others found is said already)
            wait_for(lambda: sum(FEED + '{"issue"' in x for x in out.getvalue().split("\n")) >= 4)
            seen.append([r["issue"] for r in (record(x) for x in out.getvalue().split("\n")) if r and "issue" in r])
            return Outcome("Slow", "", [])
        with mock.patch.dict(os.environ, {"CALLBOARD_PROGRESS": "feed", "CALLBOARD_DETAIL": "", "CALLBOARD_ONLY_TOOL": "", "GITHUB_ACTIONS": ""}):
            rc = checks.run([Check("Commands", quick), Check("Ruff", broken), Check("Slow", slow)], bar="env", stream=out)
        self.assertEqual(rc, 2, out.getvalue())
        self.assertEqual(len(seen), 1)
        said = {(i["level"], i["text"]) for i in seen[0]}   # (each of them, while the slowest check still ran)
        self.assertLessEqual({("warning", "callboard.toml:12:0 - mvn isn't on this computer (Commands missing)"),
                              ("error", "python3 isn't on this computer (Commands missing)"),
                              ("notice", "ruby is older than the newest (Commands old)")}, said)
        self.assertEqual(len(said), 4)
        self.assertTrue([t for lv, t in said if lv == "error" and t.startswith("Ruff") and "no such option" in t], "a check that couldn't run, said as an error")
        every = [r["issue"] for r in (record(x) for x in out.getvalue().split("\n")) if r and "issue" in r]
        self.assertEqual(len(every), 4, "each finding said once")
        self.assertEqual([i["log"] for i in every if i["level"] == "warning"], ["  callboard.toml:12:0 - warning: mvn isn't on this computer (Commands missing)"])
        # off the board (run by hand): printed, as ever
        out2 = io.StringIO()
        with mock.patch.dict(os.environ, {"CALLBOARD_PROGRESS": "", "CALLBOARD_DETAIL": "", "CALLBOARD_ONLY_TOOL": "", "GITHUB_ACTIONS": ""}):
            checks.run([Check("Commands", quick)], bar="env", stream=out2)
        self.assertIn("  callboard.toml:12:0 - warning: mvn isn't on this computer (Commands missing)\n", out2.getvalue())
        self.assertNotIn(FEED, out2.getvalue())

    def test_the_board_says_every_integrations_findings_with_their_level_and_whose(self):
        """Whatever the integration and whatever the level, a finding (progress.issue) is said by the board at once —
        on a terminal and without one — under its integration's title and with its level, and listed so again in the
        Issues at the end; what's told in full (progress.tell) is headed with its integration and its level; and what a
        tool printed of it is in its log once."""
        from callboard import board, progress
        every = self.integrations()
        self.assertGreaterEqual(set(every), {"env", "themekit", "unit", "types", "coverage", "style", "upkeep"})
        for tty in (True, False):
            for id_, title in every.items():
                for level in self.LEVELS:
                    with self.subTest(integration=id_, level=level, tty=tty):
                        b = board.Board({"sections": [{"id": id_, "title": title, "cmd": "true", "warn": {"rc": 4}}]}, tempfile.mkdtemp(dir=TMP), tty=tty)
                        s = b.by_id[id_]
                        s.state = "running"
                        out = io.StringIO()
                        self.assertTrue(progress.issue(level, "something it found", "fix-it", stream=out, feed=True, log="  as it printed it"))
                        self.assertTrue(progress.tell("all of it\nline two", stream=out, feed=True, level=level))
                        for line in out.getvalue().rstrip("\n").split("\n"):
                            s.line(line)
                        said = b.telling(s)   # (while it still runs: nothing waits for its end)
                        self.assertIn(f"\n{title} · {level}\nall of it\nline two\n", said)
                        self.assertIn(f"\n    {title} · {level}\n      something it found\n        fix-it\n", said)
                        self.assertEqual(b.telling(s), "", "said once")
                        s.finished({"error": 1, "warning": 4, "notice": 0}[level])
                        self.assertIn(f"    {title} · {level}\n      something it found\n        fix-it\n", b.issues())
                        self.assertNotIn("as it printed it", b.told(s))   # (said as it came: not again when it ends)
                        s.out.close()
                        with open(s.log, encoding="utf-8") as fh:
                            self.assertEqual(fh.read(), f"  as it printed it\n{title} · {level}\nall of it\nline two\n")

    def test_no_integration_ends_red_or_orange_with_nothing_said(self):
        """An integration that ends in an error or a warning having reported no finding at that level (a tool outside the
        shared code, or one that only counts) is still said by the board the moment it ends, as every finding is: its
        result, under its title and with its level — and so in the Issues. No block is red or orange with nothing said."""
        from callboard import board, policy
        for id_, title in self.integrations().items():
            for rc, level in ((1, "error"), (policy.WARN, "warning")):
                with self.subTest(integration=id_, level=level):
                    b = board.Board({"sections": [{"id": id_, "title": title, "cmd": "true", "warn": {"rc": policy.WARN}},
                                                  {"id": "other", "title": "Still Running", "cmd": "true"}]}, tempfile.mkdtemp(dir=TMP), tty=True)
                    s = b.by_id[id_]
                    s.state = b.by_id["other"].state = "running"
                    s.line("7 things, and no word of which")
                    self.assertEqual(b.telling(s), "")
                    s.finished(rc)
                    said = b.telling(s)   # (the rest of the board still running)
                    self.assertIn(f"\n    {title} · {level}\n      7 things, and no word of which\n", said)
                    self.assertEqual(b.telling(s), "", "said once")
                    self.assertIn(f"    {title} · {level}\n      7 things, and no word of which\n", b.issues())
                    for x in b.sections:
                        x.out.close()

    def test_the_board_says_a_finding_while_the_run_goes_on(self):
        """The whole way, a board run for real: a warning one section reports is printed while that section (and the rest
        of the run) is still going, under its title and with its level — not held for the end."""
        folder = tempfile.mkdtemp(dir=TMP)
        gate = os.path.join(folder, "go-on")
        rec = "\x1e" + json.dumps({"issue": {"level": "warning", "text": "mvn isn't on this computer", "fix": ""}})
        plan = [{"id": "env", "title": "Environment", "warn": {"rc": 4},
                 "cmd": f"printf '%s\\n' {shlex.quote(rec)}; while [ ! -e {shlex.quote(gate)} ]; do sleep 0.1; done; echo 0 errors · 1 warning; exit 4"},
                {"id": "unit", "title": "Unit Tests", "cmd": f"while [ ! -e {shlex.quote(gate)} ]; do sleep 0.1; done; echo 3 tests passed"}]
        with open(os.path.join(folder, "plan.json"), "w", encoding="utf-8") as fh:
            json.dump(plan, fh)
        proc = subprocess.Popen([sys.executable, os.path.join(DEVLIB, "board.py"), os.path.join(folder, "plan.json"), os.path.join(folder, "res")],
                                stdout=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL)
        late = threading.Timer(30, lambda: open(gate, "w").close())   # (never hung: a board that holds it back fails below)
        late.start()
        lines: list[str] = []
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                lines.append(line)
                if line == "      mvn isn't on this computer\n" and not os.path.exists(gate):
                    self.assertEqual(lines[-2], "    Environment · warning\n")
                    lines.append("<said while both still ran>\n")
                    open(gate, "w").close()
            proc.wait(timeout=60)
        finally:
            late.cancel()
            proc.kill()
        text = "".join(lines)
        self.assertIn("<said while both still ran>", text, "the warning was held back until the run was over")
        self.assertLess(text.index("<said while both still ran>"), text.index("Unit Tests: PASSED"))
        self.assertEqual(text[text.index("  Issues: "):], "  Issues: 1 warning\n    Environment · warning\n      mvn isn't on this computer\n")


class FocusTests(unittest.TestCase):
    """The development gate, a run by hand's focus, and every gate's light on one run (callboard/policy.py's dev tables,
    focus and lights; callboard/plan.py's blocks aside; callboard/board.py's record of them)."""

    CHECK = '''import os, sys, time
sys.path.insert(0, os.environ["CALLBOARD_HOME"])
from callboard import checks, unittests
from callboard.checks import Check, Finding, Outcome
from callboard.progress import Progress, feeding
which = sys.argv[1]
if which == "unit":   # (a run of tests that ended with one warning, said the way every run of tests is)
    t = unittests.Tally()
    t.progress = Progress(3, bar="main", tests=True)
    t.progress.at(3, 3, "done")
    t.warned = 1
    sys.exit(unittests.conclude(t, unittests.rules(), time.monotonic(), feeding()))
found = {"types": [Finding("T", "code.py", 3, 1, "warning", "on a line that changed", "W1")],
         "build": [Finding("B", "code.py", 8, 1, "warning", "on a line that didn't", "W2")]}[which]
sys.exit(checks.run([Check(which, lambda: Outcome(which, "1.0", found))]))
'''

    def project(self, local: str = ""):
        """A project in git on dev, two commits ahead of main (code.py's line 3 changed since), a file not committed
        yet, and checks that find the same thing every run: a warning on the changed line (types), one on a line that
        didn't change (build), a run of tests with a warning (unit), and one that only echoes (coverage: a check that
        doesn't say how other gates hold it). The rules differ gate by gate. (folder, git, env, callboard, gate)."""
        import subprocess
        import tomllib

        from callboard import policy
        folder = tempfile.mkdtemp(dir=TMP)
        git = lambda *a: subprocess.run(["git", "-C", folder, *a], check=True, capture_output=True, text=True,
                                        env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")).stdout
        git("init", "-q", "-b", "main")
        with open(os.path.join(folder, "chk.py"), "w", encoding="utf-8") as fh:
            fh.write(self.CHECK)
        with open(os.path.join(folder, "code.py"), "w", encoding="utf-8") as fh:
            fh.write("".join(f"line {n}\n" for n in range(1, 11)))
        path = _toml(folder, unit=f"{sys.executable} chk.py unit", types=f"{sys.executable} chk.py types", build=f"{sys.executable} chk.py build", coverage="echo covered")
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
        data["integrations"]["coverage"]["after"] = []   # (run whatever the tests come to: a check of its own here)
        data["types"] = {"dev": {"errors": "fail", "warnings": "info"}, "push": {"errors": "fail", "warnings": "warn"},
                         "merge": {"errors": "fail", "warnings": "fail"}, "release": {"errors": "fail", "warnings": "fail"}}
        data["build"] = {"dev": {"errors": "fail", "warnings": "warn"}, "push": {"errors": "fail", "warnings": "fail"},
                         "merge": {"errors": "fail", "warnings": "fail"}, "release": {"errors": "fail", "warnings": "fail"}}
        data["unit"] = {"dev": {"failures": "fail", "warnings": "info"}, "push": {"failures": "fail", "warnings": "warn"},
                        "release": {"failures": "fail", "warnings": "fail"}}
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(policy.dumps(data))
        if local:
            with open(os.path.join(folder, policy.LOCAL), "w", encoding="utf-8") as fh:
                fh.write(local)
            with open(os.path.join(folder, ".gitignore"), "w", encoding="utf-8") as fh:
                fh.write(policy.LOCAL + "\n")
        git("add", "-A")
        git("commit", "-qm", "one")
        git("checkout", "-q", "-b", "dev")
        with open(os.path.join(folder, "code.py"), "w", encoding="utf-8") as fh:
            fh.write("".join(f"line {n}{' changed' if n == 3 else ''}\n" for n in range(1, 11)))
        git("commit", "-qam", "two")
        with open(os.path.join(folder, "empty"), "w", encoding="utf-8"):
            pass
        git("add", "empty")
        git("commit", "-qm", "three")
        env = dict(os.environ, XDG_STATE_HOME=os.path.join(folder, "state"), CALLBOARD_CONFIG=os.path.join(folder, "empty"), TMPDIR=TMP)
        for k in ("PLEXCACHE_PROGRESS", "CALLBOARD_PROGRESS", "CALLBOARD_STEP", "CALLBOARD_RUNS", "CALLBOARD_CONTEXT", "CALLBOARD_GATE", "CALLBOARD_INTEGRATION", "GITHUB_ACTIONS",
                  "GITHUB_EVENT_NAME", "GITHUB_REF", "GITHUB_REF_TYPE", "GITHUB_REF_NAME"):
            env.pop(k, None)

        def callboard(*args):
            got = subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), *args], cwd=folder, env=env, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
            return got.returncode, got.stdout + got.stderr

        def gate(name: str):
            got = subprocess.run([sys.executable, os.path.join(DEVLIB, "gate.py"), name], cwd=folder, env=env, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
            return got.returncode, got.stdout + got.stderr
        return folder, git, env, callboard, gate

    @staticmethod
    def last_run(folder: str) -> tuple[dict, dict]:
        """The newest run's record there: its board as it ended (state.json), and its results (id: state)."""
        runs = os.path.join(folder, "state", "callboard", "runs")
        where = os.path.join(runs, sorted(n for n in os.listdir(runs) if n[:1].isdigit())[-1])
        state = json.loads(_read(os.path.join(where, "state.json"), encoding="utf-8"))
        results = dict(line.split("=", 1) for line in _read(os.path.join(where, "results"), encoding="utf-8").splitlines() if "=" in line)
        return state, results

    def test_the_development_gate_is_a_run_by_hands_own(self):
        """[<id>.dev]: what a run by hand holds an integration to, where it has one — else its nearest gate's, as ever.
        It's no checkpoint: never a gate's run, never GitHub's. This computer's callboard.local.toml may give a project's
        integration one (the one gate it may add), and only make stricter the one a project has; a gate never reads it."""
        import tomllib

        from callboard import policy
        with open(os.path.join(DEVLIB, "starter.toml"), "rb") as fh:
            data = tomllib.load(fh)
        data["unit"]["dev"] = {"failures": "fail", "warnings": "off"}
        cfg = policy.Config(os.path.join(ROOT, "callboard.toml"), data)
        cfg.check()
        by_hand, push = cfg.rules("unit", policy.Context()), cfg.rules("unit", policy.Context(rules="push"))
        self.assertEqual((by_hand.gate, by_hand.level("warnings"), push.gate, push.level("warnings")), ("dev", "off", "push", "info"))
        self.assertEqual(cfg.rules("types", policy.Context()).gate, "push")   # (no [types.dev]: its nearest gate's, as before)
        self.assertEqual((cfg.gates_of("unit"), cfg.at_dev("unit"), cfg.at_dev("types")), (["push", "merge", "release"], True, False))   # (not a checkpoint)
        self.assertTrue(cfg.runs("coverage", policy.Context(rules="dev")))   # (by hand: every integration, whatever gates it has)
        with self.assertRaisesRegex(policy.ConfigError, "'dev' isn't a gate"):
            cfg.gate("dev")
        data["unit"]["dev"]["github"] = True
        with self.assertRaisesRegex(policy.ConfigError, r"\[unit.dev\] github: the development gate is never GitHub's"):
            policy.Config(os.path.join(ROOT, "callboard.toml"), data).check()
        del data["unit"]["dev"]
        # this computer's file: a development gate for a project's integration that has none; the project's own, only made stricter
        both, notes = policy.stricter(data, {"unit": {"dev": {"failures": "fail", "warnings": "off"}}})
        self.assertEqual((both["unit"]["dev"], notes), ({"failures": "fail", "warnings": "off"}, []))
        _, notes = policy.stricter(data, {"unit": {"merge": {"warnings": "off"}}, "coverage": {"push": {"fresh": "warn"}}})
        self.assertEqual(len(notes), 2, notes)   # (a checkpoint's rule loosened, a checkpoint added: neither, as ever)
        data["unit"]["dev"] = {"failures": "fail", "warnings": "warn"}
        both, notes = policy.stricter(data, {"unit": {"dev": {"warnings": "info", "skipped": "warn"}}})
        self.assertEqual(both["unit"]["dev"], {"failures": "fail", "warnings": "warn", "skipped": "warn"})
        self.assertIn("[unit.dev] warnings: looser than the project's", notes[0])
        self.assertIn("[unit.dev]", policy.dumps(both))   # (written as a gate's table)

    @needs(command="git")
    def test_a_run_by_hand_has_a_focus(self):
        """policy.focus: the gate a run by hand is coloured by, and why — the one asked for, else the one pinned ([gates]
        focus, this computer's), else worked out: the development gate while the folder has uncommitted changes (or
        isn't a checkout), the project's first checkpoint once it's clean (push, else merge, else release), the
        release's in a freeze or a preview. ``callboard focus`` says it; with a gate, pins it."""
        import subprocess

        from callboard import policy
        folder, git, env, _callboard, _gate = self.project()
        cfg = lambda: policy.Config(os.path.join(folder, "callboard.toml"), local=True)
        self.assertEqual(policy.focus(cfg()), ("push", "auto: nothing uncommitted"))
        with open(os.path.join(folder, "code.py"), "a", encoding="utf-8") as fh:
            fh.write("more\n")
        self.assertEqual(policy.focus(cfg()), ("dev", "auto: uncommitted changes"))
        self.assertEqual(policy.focus(cfg(), "merge"), ("merge", "--focus"))
        self.assertEqual(policy.focus(cfg(), "auto"), ("dev", "auto: uncommitted changes"))
        with self.assertRaisesRegex(policy.ConfigError, "'later' isn't a focus"):
            policy.focus(cfg(), "later")
        git("commit", "-qam", "four")
        git("tag", "-a", "-m", "rc", "v1.0.0-rc.1")
        self.assertEqual(policy.focus(cfg()), ("release", "auto: freeze v1.0.0-rc.1"))   # (a freeze: the release's, changes or none)
        git("tag", "-d", "v1.0.0-rc.1")
        git("tag", "-a", "-m", "alpha", "v1.0.0-alpha.1")
        self.assertEqual(policy.focus(cfg()), ("push", "auto: nothing uncommitted"))   # (an alpha is still development)
        # a project with no push gate: the merge gate, then the release's; with none, the development gate
        import tomllib
        with open(os.path.join(folder, "callboard.toml"), "rb") as fh:
            data = tomllib.load(fh)
        for id_ in ("unit", "types", "build"):
            del data[id_]["push"]
        self.assertEqual(policy.focus(policy.Config(os.path.join(folder, "callboard.toml"), data))[0], "merge")
        for id_ in ("types", "build", "coverage"):
            data[id_].pop("merge", None)
        self.assertEqual(policy.focus(policy.Config(os.path.join(folder, "callboard.toml"), data))[0], "release")
        with self.assertRaisesRegex(policy.ConfigError, "focus push: nothing in callboard.toml runs at the push gate"):
            policy.focus(policy.Config(os.path.join(folder, "callboard.toml"), data), "push")
        # callboard focus: said, pinned in this computer's file (which git never sees), unpinned
        run = lambda *a: subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), "focus", *a], cwd=folder, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(run().stdout.strip(), "push (auto: nothing uncommitted)")
        got = run("release")
        self.assertEqual(got.stdout.splitlines()[-1], "release (pinned)", got.stdout + got.stderr)
        self.assertIn('[gates]\nfocus = "release"', _read(os.path.join(folder, policy.LOCAL), encoding="utf-8"))
        self.assertEqual(git("status", "--porcelain"), "")   # (listed in .git/info/exclude: the pin itself is no uncommitted change)
        self.assertEqual(policy.focus(cfg()), ("release", "pinned"))
        self.assertEqual(policy.focus(cfg(), "dev"), ("dev", "--focus"))   # (asked for: over the pin)
        policy.Config(os.path.join(folder, "callboard.toml"), local=True).check()
        self.assertEqual(run("auto").stdout.splitlines()[-1], "push (auto: nothing uncommitted)")
        self.assertEqual(run("soon").returncode, 2)
        plain = tempfile.mkdtemp(dir=TMP)   # (not a checkout: nothing to push, merge or tag)
        _toml(plain, unit="echo ok")
        self.assertEqual(policy.focus(policy.Config(os.path.join(plain, "callboard.toml"), local=True)), ("dev", "auto: not a git checkout"))

    @needs(command="git")
    def test_every_gates_light_is_that_gates_own_verdict(self):
        """One run by hand says how every gate holds what it found — each check's lights, kept in the run's record — and
        each light is what that gate's own run comes to on the same code (``callboard gate <name>``): the one judgment,
        made with each gate's rules. "-" where the check isn't that gate's; nothing where a check doesn't say (a command
        of the project's own that only exits). With a checkpoint as the focus the board is that gate's own run, the
        checks that aren't its kept aside (grey, never part of the outcome), and the development gate one of the lights."""
        folder, _git, _env, callboard, gate = self.project()
        with open(os.path.join(folder, "notes.txt"), "w", encoding="utf-8") as fh:   # (work under way: the development gate's the focus)
            fh.write("not committed\n")
        rc, out = callboard("local", "--checks-only")
        self.assertIn("Local Copy on Dev · Dev Gate · Uncommitted Changes", out)
        self.assertEqual(rc, 0, out)   # (the development gate holds nothing here above a warning)
        dev, _ = self.last_run(folder)
        self.assertEqual(dev["focus"], "dev")
        by = {s["id"]: s for s in dev["sections"]}
        self.assertEqual({i: by[i]["state"] for i in ("unit", "types", "build", "coverage")}, {"unit": "info", "types": "info", "build": "warn", "coverage": "pass"})
        self.assertEqual(by["coverage"]["lights"], {"dev": "pass", "push": "-"})   # (it only echoes: that it isn't the push gate's is the rules'; how the others would hold it isn't known, and isn't guessed)
        self.assertEqual(by["types"]["lights"], {"dev": "info", "push": "warn", "merge": "pass", "release": "fail"})   # (the merge gate's diff here: what dev has that main hasn't, read from main)
        self.assertEqual(by["build"]["lights"], {"dev": "warn", "push": "pass", "merge": "pass", "release": "fail"})   # (a line that didn't change: only the gate that reads the whole code)
        self.assertEqual(by["unit"]["lights"], {"dev": "info", "push": "warn", "merge": "-", "release": "fail"})
        self.assertEqual(dev["lights"], {"dev": "warn", "push": "warn", "merge": "?", "release": "fail"})   # (the whole board's: a failure is one whatever isn't known)
        verdicts = {}
        for name in ("push", "merge", "release"):   # (each gate's own run, on the same code)
            code, said = gate(name)
            _, results = self.last_run(folder)
            verdicts[name] = code
            for id_ in ("unit", "types", "build"):
                with self.subTest(gate=name, check=id_):
                    self.assertEqual(by[id_]["lights"][name], results.get(id_, "-"), said)
        self.assertEqual(verdicts, {"push": 0, "merge": 0, "release": 1})
        # the push gate as the focus: its own run on the board, the rest aside, the development gate a light
        rc, out = callboard("local", "--checks-only", "--focus", "push")
        self.assertIn("Local Copy on Dev · Push Gate · Chosen · Diff", out)
        self.assertEqual(rc, verdicts["push"], out)
        push, results = self.last_run(folder)
        at = {s["id"]: s for s in push["sections"]}
        self.assertEqual((push["focus"], results["coverage"]), ("push", "info"))   # (the check aside: said, never held)
        self.assertEqual({i: at[i]["state"] for i in at}, {"unit": "warn", "types": "warn", "build": "pass", "coverage": "info"})
        self.assertEqual((at["coverage"]["status"], at["coverage"]["aside"]), ("NOT AT PUSH", "not at push"))
        for id_ in ("unit", "types", "build"):
            self.assertEqual(at[id_]["lights"], by[id_]["lights"])   # (the same lights whichever gate is the focus)
            self.assertEqual(at[id_]["lights"]["dev"], by[id_]["state"])
        self.assertIn("Coverage: NOT AT PUSH", out)

    @needs(command="git")
    def test_the_page_has_the_development_gate_and_the_lights(self):
        """callboard/devui.py: the page lists the development gate after the checkpoints (an integration's Gates section
        offers it; the Gates page has its column), this computer's file may give a project's integration one, and the
        hub has the run's focus, why, and every check's lights (what its dots are, and what a click on one shows)."""
        from callboard import devui, policy
        folder, _git, env, callboard, _gate = self.project()
        with open(os.path.join(folder, "notes.txt"), "w", encoding="utf-8") as fh:
            fh.write("not committed\n")
        self.assertEqual(callboard("local", "--checks-only")[0], 0)
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": env["XDG_STATE_HOME"], "CALLBOARD_CONFIG": "", "CALLBOARD_LOCAL": ""}):
            page = devui.Data(runs=os.path.join(folder, "state", "callboard", "runs"), root=folder)
            view = page.view()
            self.assertEqual((view["focus"], view["why"], view["lights"]["release"]), ("dev", "auto: uncommitted changes", "fail"))
            self.assertEqual({b["id"]: b["lights"].get("push") for b in view["blocks"]}, {"unit": "warn", "types": "warn", "build": "pass", "coverage": "-"})
            with mock.patch.object(page, "start", side_effect=lambda args, what: {"args": args, "what": what}):   # (Confirm results: the checks at that gate)
                self.assertEqual(page.scan({"focus": "push"})["args"][-3:], ["--checks-only", "--focus", "push"])
                self.assertEqual(page.scan({})["args"][-1], "--checks-only")
                self.assertRaises(ValueError, page.scan, {"focus": "nope"})
            got = page.config({})
            self.assertEqual([g["id"] for g in got["gates"]], ["push", "merge", "release", "dev"])
            self.assertEqual({i["id"]: i["dev"] for i in got["integrations"]}, {"unit": True, "types": True, "build": True, "coverage": False})
            grid = {r["id"]: r["gates"] for r in page.gates({"layer": "project"})["grid"]}
            self.assertEqual(([r["level"] for r in grid["types"]["dev"]], grid["coverage"]["dev"]), (["fail", "info"], None))
            local = {"coverage": {"dev": {"not_measured": "info"}}}   # (Local: a development gate for a project's integration that has none)
            saved = page.save_config({"data": local, "file": "local"})
            self.assertEqual(os.path.realpath(saved["path"]), os.path.realpath(os.path.join(folder, policy.LOCAL)))
            cfg = policy.Config(os.path.join(folder, "callboard.toml"), local=True)
            self.assertEqual((cfg.notes, cfg.at_dev("coverage"), cfg.rules("coverage", policy.Context()).gate), ([], True, "dev"))
            self.assertFalse(policy.Config(os.path.join(folder, "callboard.toml"), local=False).at_dev("coverage"))   # (a gate never reads it)

    def test_the_board_draws_the_other_gates_lights(self):
        """callboard/board.py: at the end of a check's title row, the other gates' letters in a capsule, each in the
        colour of its verdict (a grey letter where it isn't known yet, a grey dot where the check isn't that gate's);
        the header's the same for the whole board. Only on a run with a focus, only on a check's block."""
        from callboard import board
        from callboard.progress import FAILED, PASSED, WARNED, ZERO
        box, wide = board.gate_box(("push", "merge", "release"), {"push": "pass", "merge": "warn", "release": "fail"}, "")
        self.assertEqual((box, wide), (f" {PASSED}P {WARNED}M {FAILED}R ", 7))
        self.assertEqual(board.gate_box(("dev", "merge"), {"merge": "-"}, "")[0], f" {ZERO}D {ZERO}– ")
        self.assertEqual(board.gate_box(("dev", "merge"), {"merge": "-"}, "", busy=True)[0], f" {board.BUSY}D {ZERO}– ")   # (while it runs: blue, its verdict still to come)
        self.assertEqual(board.gate_box((), {"push": "pass"}, ""), ("", 0))
        logs = tempfile.mkdtemp(dir=TMP)
        s = board.Section({"id": "types", "title": "Code Validation", "cmd": "true", "lights": True}, logs)
        s.gates, s.own = board.GATE_ORDER, "dev"
        s.line('\x1e{"lights": {"dev": "pass", "push": "warn", "merge": "fail", "release": "-"}}')
        self.assertEqual(s.lights, {"dev": "pass", "push": "warn", "merge": "fail", "release": "-"})
        head = board.ANSI.sub("", s.lines(100)[0])
        self.assertRegex(head, r"^  Code Validation +WAITING +  D P M – $")   # (the capsule last: against the right edge, every gate a letter)
        self.assertEqual(len(head), 100)
        self.assertNotIn(" P M ", board.ANSI.sub("", s.lines(40)[0]))   # (too narrow for both: the status stays)
        # g: the board looked at as another gate holds it — each check's block in its light there, nothing run again
        b = board.Board({"header": ["Local Copy · dev gate (--focus)"], "focus": "dev", "sections": [
            {"id": "types", "title": "Code Validation", "cmd": "true", "lights": True, "not_at": ["release"]},
            {"id": "sync", "title": "Tour", "cmd": "true"}]}, logs, tty=False)
        t = b.by_id["types"]
        t.line('\x1e{"lights": {"dev": "pass", "push": "warn", "merge": "fail"}}')
        t.state, t.ended = "pass", time.time()
        self.assertEqual((b.gates, t.shown, t.held, b.lights()), (board.GATE_ORDER, "pass", "pass", {"dev": "pass", "push": "warn", "merge": "fail", "release": "-"}))
        b.keys("g")
        self.assertEqual((b.view, b.gates, t.shown, b.by_id["sync"].shown), ("push", board.GATE_ORDER, "warn", "waiting"))
        self.assertRegex(board.ANSI.sub("", t.lines(100)[0]), r"^  Code Validation +CHECK ABOVE .* D P M – $")   # (the gate looked at as: a letter like the rest)
        b.keys("gg")
        self.assertEqual((b.view, t.shown), ("release", "info"))
        self.assertRegex(board.ANSI.sub("", t.lines(100)[0]), r"^  Code Validation +NOT AT RELEASE .* D P M – $")
        b.keys("g")
        self.assertEqual((b.view, t.view, t.shown), ("dev", "", "pass"))   # (round to the focus: as it ran)
        plain = board.Section({"id": "sync", "title": "Tour", "cmd": "true"}, logs)   # (not a check: no lights)
        plain.gates = s.gates
        self.assertNotIn(" P M ", board.ANSI.sub("", plain.lines(100)[0]))


class ModeTests(unittest.TestCase):
    """The three modes: defaults (no file: what's found, the starter's rules, kept in this computer's cache, no gate, and
    the offer to set it up after the run), project (callboard.toml) and contributor (callboard.local.toml beside it: add
    only — its own integrations and the project's rules made stricter, never looser)."""

    def test_the_local_file_only_adds_to_the_project(self):
        from callboard import policy
        folder = tempfile.mkdtemp(dir=TMP)
        path = _toml(folder, unit="echo 1 test passed", coverage="echo 90%")
        shared = policy.Config(path, local=False)
        push, merge = policy.Context(rules="push"), policy.Context(rules="merge")
        self.assertEqual((shared.rules("unit", push).level("warnings"), shared.rules("coverage", merge).bars("changed")), ("info", {"fail": 90}))
        local = {
            "integrations": {"audit": {"title": "Security Audit", "kind": "audit", "cmd": "echo 0 findings"},
                             "unit": {"cmd": "echo 99 tests passed", "enabled": True}},
            "audit": {"merge": {"findings": "fail"}},
            "unit": {"push": {"warnings": "fail", "skipped": "warn", "failures": "fail"}},
            "coverage": {"fresh_days": 30, "merge": {"changed": {"fail": 95, "warn": 99}}, "push": {"fresh": "fail"}},
            "branches": {"release": "elsewhere"},
            "tour": {"app": "mine", "dest": "/mnt/x"},
        }
        data, notes = policy.stricter(shared.own, local)
        self.assertEqual(data["integrations"]["audit"]["kind"], "audit")              # (its own integration: whole)
        self.assertEqual(data["integrations"]["unit"]["cmd"], "echo 1 test passed")   # (the project's command stands)
        self.assertEqual((data["branches"], data["coverage"]["fresh_days"]), (shared.own["branches"], 14))
        self.assertEqual(data["tour"], {"app": "mine", "dest": "/mnt/x"})             # (this computer's)
        self.assertNotIn("push", data["coverage"])   # (no gate added to a project's integration: by hand its nearest gate would change)
        said = "\n".join(notes)
        for line in ("[integrations.unit] cmd: the project's (callboard.toml) stands", "[branches]: the project's (callboard.toml) stands",
                     "[coverage] fresh_days: the project's (callboard.toml) stands", "[coverage.push]: the project doesn't run coverage at the push gate"):
            self.assertIn(line, said)
        self.assertNotIn("unit.push", said)   # (stricter, or the same: nothing to say)
        with open(os.path.join(folder, policy.LOCAL), "w", encoding="utf-8") as fh:
            fh.write(policy.dumps(local))
        with mock.patch.dict(os.environ, {"CALLBOARD_GATE": "", "GITHUB_ACTIONS": "", "CALLBOARD_LOCAL": ""}):
            cfg = policy.Config(path)
            self.assertEqual(cfg.check(), [])
            r = cfg.rules("unit", push)
            self.assertEqual((r.level("failures"), r.level("warnings"), r.level("skipped")), ("fail", "fail", "warn"))
            self.assertEqual(cfg.rules("coverage", merge).bars("changed"), {"fail": 95, "warn": 99})
            self.assertEqual(cfg.rules("audit", merge).level("findings"), "fail")
            self.assertEqual(cfg.own, shared.own)   # (what the UI edits and saves: the project's file as it is)
            # looser: never — a level lowered or turned off, a bar moved the easy way, a bar left out; the project's stands, said
            with open(os.path.join(folder, policy.LOCAL), "w", encoding="utf-8") as fh:
                fh.write(policy.dumps({"unit": {"push": {"failures": "warn", "warnings": "off"}}, "coverage": {"merge": {"changed": {"fail": 50}}}}))
            cfg = policy.Config(path)
            r = cfg.rules("unit", push)
            self.assertEqual((r.level("failures"), r.level("warnings")), ("fail", "info"))
            self.assertEqual(cfg.rules("coverage", merge).bars("changed"), {"fail": 90})
            for name in ("[unit.push] failures", "[unit.push] warnings", "[coverage.merge] changed"):
                self.assertTrue(any(n.startswith(f"{name}: looser than the project's") for n in cfg.notes), (name, cfg.notes))
            # and said: callboard config check and show tell what was left out
            got = subprocess.run([sys.executable, os.path.join(DEVLIB, "policy.py"), "check", "--repo", folder], capture_output=True, text=True,
                                 env=dict(os.environ, CALLBOARD_PROJECT=folder))
            self.assertEqual(got.returncode, 0, got.stderr)
            self.assertIn("callboard.local.toml: [unit.push] failures: looser than the project's", got.stderr)
        # a count's bar: lower is stricter; a target: higher
        count = policy.Setting("count", "")
        self.assertEqual(policy._stricter_rule(count, {"fail": 5}, None, {"bars": {"fail": 5}}, {"bars": {"fail": 2, "warn": 1}}), ({"fail": 2, "warn": 1}, False))
        self.assertEqual(policy._stricter_rule(count, {"fail": 5}, None, {"bars": {"fail": 5}}, {"bars": {"fail": 9}})[1], True)
        targets = policy.Setting("targets", "")
        got, looser = policy._stricter_rule(targets, {"*": 80}, None, {"targets": {"*": 80.0}, "level": "warn"}, {"targets": {"*": 90.0, "go": 70.0}, "level": "fail"})
        self.assertEqual((got, looser), ({"*": 90.0, "go": 70.0, "level": "fail"}, False))

    def test_no_file_runs_on_the_defaults_and_says_how_to_set_it_up(self):
        import subprocess

        from callboard import install, policy
        folder = tempfile.mkdtemp(dir=TMP)
        project = os.path.join(folder, "project")
        subprocess.run(["git", "init", "-q", "-b", "main", project], check=True)
        os.makedirs(os.path.join(project, "tests"))
        with open(os.path.join(project, "tests", "test_a.py"), "w", encoding="utf-8") as fh:
            fh.write("import unittest\n\nclass A(unittest.TestCase):\n    def test_a(self):\n        pass\n")
        env = dict(os.environ, XDG_CACHE_HOME=os.path.join(folder, "cache"), XDG_STATE_HOME=os.path.join(folder, "state"), TMPDIR=folder,
                   CALLBOARD_CONFIG=os.path.join(folder, "none"))

        def run(*args, cwd=project):
            got = subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), *args], cwd=cwd, env=env, capture_output=True, text=True,
                                 timeout=120, stdin=subprocess.DEVNULL)
            return got.returncode, got.stdout + got.stderr
        rc, out = run("--only", "unit")
        self.assertEqual(rc, 0, out)
        self.assertIn("running on the defaults callboard found (Environment, Unit Tests, Code Validation)", out)
        self.assertIn("Unit Tests: PASSED", out)
        self.assertEqual(sorted(os.listdir(project)), [".git", "tests"])   # (nothing written in the project)
        self.assertEqual(subprocess.run(["git", "status", "--porcelain", "--ignored"], cwd=project, capture_output=True, text=True).stdout.strip(), "?? tests/")
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": env["XDG_CACHE_HOME"]}):
            made = policy.defaults_file(project)
        self.assertTrue(made.startswith(env["XDG_CACHE_HOME"]))
        cfg = policy.Config(made)
        self.assertEqual((cfg.defaults, cfg.root, [i["id"] for i in cfg.integrations()]), (True, os.path.realpath(project), ["env", "unit", "types"]))
        # no gate in defaults mode: --gate says so, and a gate never reads the defaults
        rc, out = run("--gate", "push")
        self.assertEqual(rc, 1, out)
        self.assertIn("this project has no callboard.toml, so no gate", out)
        rc, out = run("gate", "push")
        self.assertEqual(rc, 2, out)
        self.assertIn("no callboard.toml here or above", out)
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": env["XDG_CACHE_HOME"], "CALLBOARD_DEFAULTS": "1", "CALLBOARD_GATE": "", "GITHUB_ACTIONS": "", "CALLBOARD_LOCAL": ""}):
            self.assertEqual(policy.find_file(project), made)
            self.assertEqual(policy.find_file(project, local=False), "")
            with mock.patch.dict(os.environ, {"CALLBOARD_GATE": "push"}):
                self.assertEqual(policy.find_file(project), "")
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": env["XDG_CACHE_HOME"], "CALLBOARD_DEFAULTS": ""}):
            self.assertEqual(policy.find_file(project), "")   # (only a run in defaults mode reads it)
        # the offer: the two commands that set it up, said with nothing asked (guest mode: no question, no key waited for)
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": env["XDG_STATE_HOME"]}), \
                mock.patch("builtins.input", side_effect=AssertionError("asked")), mock.patch("sys.stdin") as stdin, \
                mock.patch.object(install, "init", side_effect=AssertionError("set up")), contextlib.redirect_stdout(io.StringIO()) as said:
            stdin.read.side_effect = AssertionError("waited for a key")
            self.assertEqual(install.offer(project), 0)
            self.assertEqual(said.getvalue(), "\nThis project has no callboard.toml: that run used the defaults callboard found here. To set it up:\n"
                             "  1. Local only:           callboard init --local\n"
                             "     callboard.local.toml, never committed, to add your own checks\n"
                             "  2. Project integration:  callboard init\n"
                             "     callboard.toml, to commit, with its gates\n")
            # a project whose offer was declined here before: nothing said
            os.makedirs(os.path.dirname(install.declined_file()), exist_ok=True)
            with open(install.declined_file(), "a", encoding="utf-8") as fh:
                fh.write(os.path.realpath(project) + "\n")
            said.seek(0)
            said.truncate()
            self.assertEqual(install.offer(project), 0)
            self.assertEqual(said.getvalue(), "")
        self.assertEqual(sorted(os.listdir(project)), [".git", "tests"])   # (nothing set up: the commands only said)
        with contextlib.redirect_stdout(io.StringIO()):   # (callboard init --local, as the offer says: the local file, the whole setup)
            self.assertEqual(install.init(project, local=True, yes=True), 0)
        self.assertTrue(os.path.isfile(os.path.join(project, policy.LOCAL)))
        self.assertFalse(os.path.exists(os.path.join(project, policy.FILE)))
        rc, out = run("--only", "unit")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("running on the defaults", out)


class MyStandardTests(unittest.TestCase):
    """My standard (callboard/standard.py): the person's own rules, in their home folder; [everywhere] in any project,
    [mine] only in the projects that are theirs (a git remote under one of [standard] owners, or marked so), [others] only
    in the rest. In one that isn't theirs it's laid over the project's add only, a bump on what judges the changes (the
    merge gate's); in their own it's laid over too, every gate's rules (the cascade: the stricter holds), and the My
    standard block checks only what can't be laid over: that the integrations it asks for are there."""

    def _project(self, remote: str) -> str:
        folder = tempfile.mkdtemp(dir=TMP)
        _toml(folder, unit="echo 1 test passed", coverage="echo 90%")
        subprocess.run(["git", "init", "-q", folder], check=True)
        if remote:
            subprocess.run(["git", "-C", folder, "remote", "add", "origin", remote], check=True)
        return folder

    def _standard(self, data: dict) -> str:
        from callboard import standard
        where = os.path.join(tempfile.mkdtemp(dir=TMP), "standard.toml")
        standard.save(data, where)
        return where

    def test_whose_project_it_is(self):
        from callboard import standard
        std = {"standard": {"owners": ["DrSass", "gitlab.com/team"]}}
        for remote, want in (("git@github.com:drsass/app.git", True), ("https://github.com/DrSass/app", True),
                             ("https://gitlab.com/team/x.git", True), ("https://github.com/someone/app.git", False), ("", False)):
            got, why = standard.mine(self._project(remote), std)
            self.assertEqual(got, want, (remote, why))
        theirs = self._project("https://github.com/someone/app.git")
        self.assertIn("not under drsass, gitlab.com/team", standard.mine(theirs, std)[1])
        self.assertEqual(standard.mine(theirs, {})[1], "no owners are set in your standard yet")
        where = self._standard(std)
        standard.set_mine(theirs, True, where)   # (marked: wins over the remote)
        self.assertEqual(standard.mine(theirs, standard.load(where)), (True, "you marked it yours"))
        standard.set_mine(theirs, None, where)
        self.assertFalse(standard.mine(theirs, standard.load(where))[0])

    def test_it_holds_by_whose_project_it_is(self):
        from callboard import policy
        where = self._standard({
            "standard": {"owners": ["drsass"]},
            "everywhere": {"coverage": {"merge": {"changed": {"fail": 98}}, "release": {"changed": {"fail": 98}}}},
            "mine": {"unit": {"push": {"warnings": "fail"}}},
            "others": {"unit": {"merge": {"skipped": "fail"}, "push": {"skipped": "fail"}}},
        })
        with open(where, encoding="utf-8") as fh:
            self.assertIn("[everywhere.coverage.merge]", fh.read())
        merge, push = policy.Context(rules="merge"), policy.Context(rules="push")
        with mock.patch.dict(os.environ, {"CALLBOARD_STANDARD": where, "CALLBOARD_GATE": "", "GITHUB_ACTIONS": "", "CALLBOARD_LOCAL": ""}):
            own = policy.Config(os.path.join(self._project("git@github.com:drsass/app.git"), "callboard.toml"))
            other = policy.Config(os.path.join(self._project("git@github.com:someone/app.git"), "callboard.toml"))
            gated = policy.Config(own.path, local=False)
        self.assertEqual(own.rules("coverage", merge).bars("changed"), {"fail": 98})     # (their own: laid over, the stricter holds…)
        self.assertEqual(own.rules("coverage", policy.Context(rules="release")).bars("changed"), {"fail": 98})   # (…at every gate…)
        self.assertEqual(own.rules("unit", push).level("warnings"), "fail")              # (…[mine] too)
        self.assertEqual((own.short, own.missing), ([], []))   # (nothing of its rules left to check: they hold)
        self.assertTrue(own.is_local("mystandard") and not other.is_local("mystandard"))   # (the My standard block, theirs alone)
        self.assertEqual(other.rules("coverage", merge).bars("changed"), {"fail": 98})   # (everywhere: what judges the changes)
        self.assertEqual(other.rules("unit", push).level("warnings"), "info")            # (not theirs: [mine] doesn't hold)
        self.assertNotIn("release", other.standard.get("coverage", {}))                  # (nor what judges the whole code)
        self.assertEqual((other.standard["unit"], own.standard.get("unit")), ({"merge": {"skipped": "fail"}}, {"push": {"warnings": "fail"}}))   # (others': theirs alone, and only the changes)
        self.assertEqual(gated.rules("coverage", merge).bars("changed"), {"fail": 90})  # (a gate reads what's committed alone)

    def test_the_integrations_page_loads_where_the_projects_own_runner_has_fewer_rules(self):
        """A project whose own test runner (its tests/run.py's SCHEMA) knows fewer rules than callboard's: what my standard
        says of the rest ([unit.push] missing) waits in my standard, said in a note, and the Integrations page loads."""
        from callboard import devui, policy
        where = self._standard({"standard": {"owners": ["drsass"]},
                                "everywhere": {"unit": {"push": {"missing": "warn", "warnings": "fail"},
                                                        "merge": {"missing": "warn", "into": {"main": {"missing": "fail"}}}}}})
        folder = self._project("git@github.com:drsass/app.git")
        self.assertIn("[unit.push]", _read(os.path.join(folder, "callboard.toml"), encoding="utf-8"))
        own = policy.Schema("tests", "Tests", {k: policy.Setting("level", k) for k in ("failures", "warnings", "skipped")}, "A run of the test suite.")
        with mock.patch.dict(os.environ, {"CALLBOARD_STANDARD": where, "CALLBOARD_GATE": "", "GITHUB_ACTIONS": "", "CALLBOARD_LOCAL": "", "CALLBOARD_CONFIG": ""}), \
                mock.patch.dict(policy._SCHEMAS, {"tests": own}):   # (the project's own runner's schema: Dionysus's tests/run.py's)
            got = devui.Data(runs=tempfile.mkdtemp(dir=TMP), root=folder).config({})
            cfg = policy.Config(os.path.join(folder, "callboard.toml"))
        self.assertIn("unit", [i["id"] for i in got["integrations"]])
        for g in ("[unit.push]", "[unit.merge]", '[unit.merge.into."main"]'):
            self.assertIn(f"my standard's {g} missing: not a setting of [integrations.unit] as it runs here (failures, warnings, skipped): left out", got["notes"])
        self.assertEqual(cfg.rules("unit", policy.Context(rules="push")).level("warnings"), "fail")   # (the rest of it holds)

    def test_the_board_warns_where_my_project_falls_short(self):
        where = self._standard({"standard": {"owners": ["drsass"]}, "mine": {"unit": {"push": {"warnings": "fail"}},
                                "integrations": {"pages": {"title": "Page checks", "kind": "checks", "cmd": "callboard tool webcheck pages"}}}})
        folder = self._project("git@github.com:drsass/app.git")
        env = {**os.environ, "CALLBOARD_STANDARD": where, "CALLBOARD_GATE": "", "GITHUB_ACTIONS": "", "CALLBOARD_LOCAL": ""}
        got = subprocess.run([sys.executable, os.path.join(ROOT, "callboard", "standard.py")], cwd=folder, env=env, capture_output=True, text=True)
        self.assertEqual(got.returncode, 4, got.stdout + got.stderr)   # (a warning: never a failure)
        self.assertIn("Page checks (pages): your standard asks for it, and the project hasn't got it", got.stdout)
        self.assertIn("Page checks (pagechecks): tests/callboard_pagechecks: not in the project: callboard tool standard sync writes it", got.stdout)   # (a shared test: in every project of mine)
        self.assertNotIn("[unit.push] warnings", got.stdout)   # (a rule isn't checked: it holds, laid over the project's)
        with open(os.path.join(folder, "callboard.toml"), "a", encoding="utf-8") as fh:   # (set in the project: met)
            fh.write('\n[integrations.pages]\ntitle = "Page checks"\nkind = "checks"\ncmd = "callboard tool webcheck pages"\n')
        with open(os.path.join(folder, "callboard.toml"), encoding="utf-8") as fh:
            text = fh.read().replace('warnings = "info"', 'warnings = "fail"')
        with open(os.path.join(folder, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)
        wrote = subprocess.run([sys.executable, os.path.join(ROOT, "callboard", "standard.py"), "sync"], cwd=folder, env=env, capture_output=True, text=True)
        self.assertEqual(wrote.returncode, 0, wrote.stdout + wrote.stderr)
        self.assertIn("Page checks (tests/callboard_pagechecks): missing, written", wrote.stdout)
        got = subprocess.run([sys.executable, os.path.join(ROOT, "callboard", "standard.py")], cwd=folder, env=env, capture_output=True, text=True)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertIn("1 integration your standard asks for is here, and 1 shared test current", got.stdout)

    def test_its_block_is_every_checks_block(self):
        """The My standard block is drawn as every check's is, through the same shared code (callboard/checks.py's run):
        a bar counting the integrations my standard asks for and how many the project has ("0 │ 1 │ 0 │ 0 / 1": one missing, a warning), the
        result line under it — never a status and a line of its own with no bar or counts. However it comes out: short
        of my standard, meeting it, a project of mine with no callboard.toml, a project that isn't mine."""
        where = self._standard({"standard": {"owners": ["drsass"]}, "mine": {"unit": {"push": {"warnings": "fail"}},
                                "integrations": {"pages": {"title": "Page checks", "kind": "checks", "cmd": "callboard tool webcheck pages"}}}})
        env = {**os.environ, "CALLBOARD_STANDARD": where, "CALLBOARD_GATE": "", "GITHUB_ACTIONS": "", "CALLBOARD_LOCAL": "", "CALLBOARD_PROGRESS": "feed", "CALLBOARD_DETAIL": ""}

        def run(folder: str, **more: str) -> tuple[str, int]:
            got = subprocess.run([sys.executable, os.path.join(ROOT, "callboard", "standard.py")], cwd=folder, env={**env, **more}, capture_output=True, text=True)
            self.assertEqual(got.stderr, "")
            return got.stdout, got.returncode

        mine = self._project("git@github.com:drsass/app.git")
        out, rc = run(mine, CALLBOARD_INTEGRATION="mystandard")
        self.assertEqual(rc, 4, out)
        lines = _assert_standard_block(self, out, rc, total=2, title="My standard")
        self.assertRegex(lines[1], r"0 │ +2 │ +0 │ +0 / +2\b")   # (the integration it asks for and its shared test, neither here: warnings)
        self.assertIn("requirements of my standard", lines[1])
        self.assertIn("SHORT OF MY STANDARD", lines[0])
        self.assertIn("1 integration missing, 1 shared test not as your standard keeps it", lines[2])
        with open(os.path.join(mine, "callboard.toml"), encoding="utf-8") as fh:   # (set in the project: met)
            text = fh.read().replace('warnings = "info"', 'warnings = "fail"')
        with open(os.path.join(mine, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write(text + '\n[integrations.pages]\ntitle = "Page checks"\nkind = "checks"\ncmd = "callboard tool webcheck pages"\n')
        from callboard import templates
        templates.sync(mine, "pagechecks")
        out, rc = run(mine, CALLBOARD_INTEGRATION="mystandard")
        self.assertEqual(rc, 0, out)
        self.assertRegex(_assert_standard_block(self, out, rc, total=2, title="My standard")[1], r"0 │ +0 │ +0 │ +2 / +2\b")
        bare = tempfile.mkdtemp(dir=TMP)   # (a project of mine with no callboard.toml: no rule of the check's, nothing to count)
        subprocess.run(["git", "init", "-q", bare], check=True)
        subprocess.run(["git", "-C", bare, "remote", "add", "origin", "git@github.com:drsass/new.git"], check=True)
        out, rc = run(bare)
        self.assertEqual(rc, 0, out)
        self.assertIn("No callboard.toml here or above", _assert_standard_block(self, out, rc, title="My standard")[2])
        out, rc = run(self._project("git@github.com:someone/app.git"))   # (not mine: nothing to count, the bar all the same)
        self.assertEqual(rc, 0, out)
        self.assertIn("Not your project", _assert_standard_block(self, out, rc, title="My standard")[2])

    def test_its_page_says_what_my_standard_holds_the_project_to(self):
        """Under the block's tiles (the checks' own, as every check tool's page draws them: devui.html's KINDS.checks), its
        page says what my standard is, as Translations' says each language: each requirement it holds the project to — an
        integration it asks for (what it is, the rules it lays over it, where it holds, whether it's here) or a shared test
        (what it checks, each of its checks, the state of the copy) — the rules it lays over the tools it doesn't ask for,
        and where it's kept and whose projects are mine."""
        where = self._standard({"standard": {"owners": ["drsass"]}, "everywhere": {"coverage": {"merge": {"changed": {"fail": 95}, "github": True}}},
                                "mine": {"unit": {"push": {"warnings": "fail"}}, "pages": {"push": {"error": "fail"}},
                                         "integrations": {"pages": {"title": "Page checks", "kind": "checks", "cmd": "callboard tool webcheck pages"}}}})
        mine = self._project("git@github.com:drsass/app.git")
        detail = os.path.join(tempfile.mkdtemp(dir=TMP), "detail.json")
        env = {**os.environ, "CALLBOARD_STANDARD": where, "CALLBOARD_GATE": "", "GITHUB_ACTIONS": "", "CALLBOARD_LOCAL": "", "CALLBOARD_DETAIL": detail}
        got = subprocess.run([sys.executable, os.path.join(ROOT, "callboard", "standard.py")], cwd=mine, env=env, capture_output=True, text=True)
        self.assertEqual(got.returncode, 4, got.stdout + got.stderr)
        with open(detail, encoding="utf-8") as fh:
            page = json.load(fh)
        self.assertEqual(page["kind"], "mystandard")
        self.assertEqual(len(page["tools"]), len(page["requirements"]))   # (a tile for each requirement, as every check's page has)
        self.assertEqual((page["path"], page["owners"]), (where, ["github.com/drsass"]))
        self.assertIn("drsass", page["why"])
        pages = next(r for r in page["requirements"] if r["id"] == "pages")
        self.assertEqual((pages["type"], pages["title"], pages["where"], pages["state"]), ("integration", "Page checks", "mine", "missing"))
        self.assertEqual(pages["asks"], ["push: error fail"])
        test = next(r for r in page["requirements"] if r["id"] == "pagechecks")
        self.assertEqual((test["type"], test["state"], test["folder"]), ("test", "missing", "tests/callboard_pagechecks"))
        self.assertTrue(test["about"] and test["asks"] and all(": " in a for a in test["asks"]))   # (each of its checks, with what it checks)
        laid = {x["id"]: x["asks"] for x in page["laid"]}
        self.assertEqual(laid["unit"], ["push: warnings fail"])
        self.assertEqual(laid["coverage"], ["merge: changed fail 95 · on GitHub too"])
        with open(os.path.join(mine, "callboard.toml"), "a", encoding="utf-8") as fh:   # (the project has it: here)
            fh.write('\n[integrations.pages]\ntitle = "Page checks"\nkind = "checks"\ncmd = "callboard tool webcheck pages"\n')
        subprocess.run([sys.executable, os.path.join(ROOT, "callboard", "standard.py")], cwd=mine, env=env, capture_output=True, text=True)
        with open(detail, encoding="utf-8") as fh:
            self.assertEqual(next(r for r in json.load(fh)["requirements"] if r["id"] == "pages")["state"], "here")
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")   # (its page: the checks' own tiles first, then this, in the shared table's look)
        drawn = html[html.index("  mystandard(d) {"):html.index("  tests(d) {")]
        self.assertIn("out = KINDS.checks(d)", drawn)
        self.assertIn('h("table", {class: "tbl"}', drawn)

    def test_it_never_loosens_the_project(self):
        from callboard import policy
        where = self._standard({"everywhere": {"coverage": {"merge": {"changed": {"fail": 50}}}}})
        with mock.patch.dict(os.environ, {"CALLBOARD_STANDARD": where, "CALLBOARD_GATE": "", "GITHUB_ACTIONS": "", "CALLBOARD_LOCAL": ""}):
            cfg = policy.Config(os.path.join(self._project(""), "callboard.toml"))
        self.assertEqual(cfg.rules("coverage", policy.Context(rules="merge")).bars("changed"), {"fail": 90})
        self.assertEqual(cfg.notes, [])   # (a project already above my standard: met, nothing to say)

    def test_it_comes_last_and_only_pushes_up(self):
        from callboard import policy
        where = self._standard({"everywhere": {"coverage": {"merge": {"changed": {"fail": 95}}}}})
        folder = self._project("")
        merge = policy.Context(rules="merge")
        env = {"CALLBOARD_STANDARD": where, "CALLBOARD_GATE": "", "GITHUB_ACTIONS": "", "CALLBOARD_LOCAL": ""}
        for mine, want in ((92, 95), (99, 99)):   # (mine under my standard: pushed up to it; over it: mine holds)
            with open(os.path.join(folder, policy.LOCAL), "w", encoding="utf-8") as fh:
                fh.write(f"[coverage.merge]\nchanged = {{fail = {mine}}}\n")
            with mock.patch.dict(os.environ, env):
                cfg = policy.Config(os.path.join(folder, "callboard.toml"))
            self.assertEqual(cfg.rules("coverage", merge).bars("changed"), {"fail": want}, cfg.notes)


class TemplateTests(unittest.TestCase):
    """The test templates (callboard/templates.py): a copy of one written into a project, as the theme kits are
    (callboard/copies.py), and said as it stands: missing, edited by hand, behind the template, or current. The template
    is the person's own in their MyStandards checkout where they keep one, else callboard's."""

    def test_a_copy_is_written_and_kept_in_step(self):
        from callboard import templates
        root = tempfile.mkdtemp(dir=TMP)
        self.assertEqual(templates.state(root, "pagechecks")["state"], "missing")
        changed = templates.sync(root, "pagechecks")
        self.assertIn("tests/pagechecks.json", changed)   # (the project's own settings, made where it has none)
        self.assertEqual(templates.state(root, "pagechecks")["state"], "current")
        copy = os.path.join(root, "tests", "callboard_pagechecks")
        self.assertEqual(sorted(os.listdir(copy)), ["__init__.py", "manifest.json", "pagechecks.js", "template.toml", "test_pagechecks.py"])
        with open(os.path.join(copy, "pagechecks.js"), "a", encoding="utf-8") as fh:
            fh.write("// mine\n")
        st = templates.state(root, "pagechecks")
        self.assertEqual((st["state"], st["lines"]), ("edited", ["tests/callboard_pagechecks/pagechecks.js: changed"]))
        with open(os.path.join(root, "tests", "pagechecks.json"), "w", encoding="utf-8") as fh:
            fh.write('{"pages": [{"url": "x"}]}')
        templates.sync(root, "pagechecks")   # (written back as the template has it; the project's settings stay its own)
        self.assertEqual(templates.state(root, "pagechecks")["state"], "current")
        with open(os.path.join(root, "tests", "pagechecks.json"), encoding="utf-8") as fh:
            self.assertIn('"x"', fh.read())

    def test_the_persons_own_template_and_a_copy_behind_it(self):
        from callboard import templates
        mine = tempfile.mkdtemp(dir=TMP)
        shutil.copytree(os.path.join(templates.SHIPPED, "pagechecks"), os.path.join(mine, "templates", "pagechecks"))
        root = tempfile.mkdtemp(dir=TMP)
        with mock.patch.dict(os.environ, {"CALLBOARD_MYSTANDARDS": mine}):
            self.assertEqual(templates.source("pagechecks")[1]["repo"], "MyStandards")
            templates.sync(root, "pagechecks")
            with open(os.path.join(mine, "templates", "pagechecks", "pagechecks.js"), "a", encoding="utf-8") as fh:
                fh.write("// a new check\n")
            st = templates.state(root, "pagechecks")
        self.assertEqual((st["state"], st["lines"]), ("behind", ["tests/callboard_pagechecks/pagechecks.js: your MyStandards has moved on"]))

    def test_a_theme_kits_manifest_isnt_a_templates(self):
        from callboard import templates, themekit
        root = tempfile.mkdtemp(dir=TMP)
        templates.sync(root, "pagechecks")
        self.assertEqual(themekit.kits(root), [])   # (each kind of copy finds its own)

    def test_the_page_checks_say_the_copy_as_it_stands(self):
        from callboard import templates, webcheck
        root = tempfile.mkdtemp(dir=TMP)
        missing = templates.state(root, "pagechecks")
        self.assertEqual(webcheck.page_copy(missing, False).findings, [])   # (not theirs: run here instead)
        self.assertEqual([f.severity for f in webcheck.page_copy(missing, True).findings or []], ["warning"])
        templates.sync(root, "pagechecks")
        with open(os.path.join(root, "tests", "callboard_pagechecks", "test_pagechecks.py"), "a", encoding="utf-8") as fh:
            fh.write("# x\n")
        got = webcheck.page_copy(templates.state(root, "pagechecks"), True).findings or []
        self.assertEqual([(f.severity, f.path) for f in got], [("error", "tests/callboard_pagechecks/test_pagechecks.py")])


    def _mine(self, **templates_: dict[str, str]) -> str:
        """A MyStandards checkout of the test's own: templates/<name>/ each with the files given (template.toml among them)."""
        mine = tempfile.mkdtemp(dir=TMP)
        for name, files in templates_.items():
            os.makedirs(os.path.join(mine, "templates", name))
            for rel, text in files.items():
                with open(os.path.join(mine, "templates", name, rel), "w", encoding="utf-8") as fh:
                    fh.write(text)
        return mine

    def test_every_folder_with_a_template_toml_is_a_shared_test(self):
        """A shared test is a folder of the person's MyStandards templates/ with a template.toml: found, with nothing to
        register in callboard, beside the ones callboard ships; one whose template.toml can't be read is said, never dropped."""
        from callboard import standard, templates
        mine = self._mine(tmplink={"template.toml": 'title = "Temp folders"\nfolder = "tests/callboard_tmplink"\nfiles = ["tmplink.py", "template.toml"]\nempty = ["__init__.py"]\n',
                                   "tmplink.py": "import tempfile\n"},
                          notes={"README.md": "no template.toml: not a template\n"},
                          broken={"template.toml": 'title = "Broken"\nfolder = "/etc"\nfiles = ["x"]\n'})
        root = tempfile.mkdtemp(dir=TMP)
        with mock.patch.dict(os.environ, {"CALLBOARD_MYSTANDARDS": mine}):
            got = templates.registry()
            self.assertEqual(sorted(got), ["broken", "pagechecks", "tmplink"])
            self.assertEqual((got["tmplink"]["from"], got["pagechecks"]["from"]), ("MyStandards", "callboard"))
            self.assertIn("a folder in the project", got["broken"]["error"])
            self.assertEqual(templates.state(root, "tmplink")["state"], "missing")
            self.assertEqual(sorted(templates.sync(root, "tmplink")), ["__init__.py", "template.toml", "tmplink.py"])
            self.assertEqual(templates.state(root, "tmplink")["state"], "current")
            tests = dict(standard.shared_tests(root))
        self.assertEqual(tests["Temp folders (tmplink)"], [])
        self.assertIn("a folder in the project", tests["broken (broken)"][0][0])
        self.assertEqual(tests["Page checks (pagechecks)"][0][1], "test_missing")

    def test_a_shared_test_is_left_out_only_with_a_reason(self):
        """A project leaves a shared test out, or one of its checks, only in its callboard.toml with the reason: one with
        no reason is refused there, and a check its settings file leaves out with no reason recorded is said."""
        from callboard import policy, standard, templates
        root = tempfile.mkdtemp(dir=TMP)
        with open(os.path.join(root, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write('[config]\nversion = 2\n\n[templates.pagechecks]\nopt_out = "a command-line tool: it has no pages"\n')
        st = templates.state(root, "pagechecks")
        self.assertEqual((st["state"], st["opt_out"], st["unexplained"]), ("opted_out", "a command-line tool: it has no pages", []))
        self.assertEqual(policy.Config(os.path.join(root, "callboard.toml"), local=False).check(), [])
        self.assertEqual(standard.shared_tests(root), [("Page checks (pagechecks)", [])])   # (met: left out, and why)
        for bad, said in (('opt_out = ""', "the reason it's left out"), ('opt_out = true', "the reason it's left out"),
                          ('ignore = "x"', 'opt_out = "<why'), ('checks = {steady_clicks = ""}', "the reason that check is left out")):
            with open(os.path.join(root, "callboard.toml"), "w", encoding="utf-8") as fh:
                fh.write(f"[config]\nversion = 2\n\n[templates.pagechecks]\n{bad}\n")
            with self.assertRaises(policy.ConfigError) as e:
                policy.Config(os.path.join(root, "callboard.toml"), local=False).check()
            self.assertIn(said, str(e.exception), bad)
        templates.sync(root, "pagechecks")
        with open(os.path.join(root, "tests", "pagechecks.json"), "w", encoding="utf-8") as fh:
            json.dump({"pages": [{"url": "x"}], "probes": ["info_buttons", "info_popovers", "info_paragraphs"], "skip": ["info_popovers"]}, fh)
        with open(os.path.join(root, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write('[config]\nversion = 2\n\n[templates.pagechecks.checks]\nsteady_clicks = "nothing on the page opens or closes"\nnot_a_check = "x"\n')
        st = templates.state(root, "pagechecks")
        self.assertEqual(st["state"], "current")
        self.assertEqual(len(st["unexplained"]), 12)   # (10 left out by its probes, info_popovers by its skip — steady_clicks has its reason — and a check it hasn't got)
        self.assertIn("tests/pagechecks.json leaves info_popovers out (skip) with no reason: say why in callboard.toml [templates.pagechecks.checks]", st["unexplained"])
        self.assertNotIn("steady_clicks", " ".join(st["unexplained"][:-1]))
        self.assertIn("[templates.pagechecks.checks] not_a_check: Page checks has no such check", st["unexplained"][-1])
        self.assertEqual({k for _, k in dict(standard.shared_tests(root))["Page checks (pagechecks)"]}, {"no_reason"})
        self.assertEqual([c["opt_out"] for c in st["checks"] if c["opt_out"]], ["nothing on the page opens or closes"])
        data = {"config": {"version": 2}, "templates": {"pagechecks": {"opt_out": "no pages", "checks": {"steady_clicks": "none"}}}}
        self.assertIn('[templates.pagechecks]\nopt_out = "no pages"\n\n[templates.pagechecks.checks]\nsteady_clicks = "none"', policy.dumps(data))

    def test_the_page_checks_pass_over_only_what_has_a_reason(self):
        """What the page checks pass over on every page (a field that empties itself once its key is saved, say) is said
        only in callboard.toml, each CSS selector with the reason ([templates.pagechecks.leave_out]): one with no reason is
        refused there and said by the My standard check, another template can't have one, and pagechecks.js takes each as
        --leave-out=<selector>, passing over what it matches as if it weren't on the page."""
        from callboard import policy, templates
        root = tempfile.mkdtemp(dir=TMP)
        path = os.path.join(root, "callboard.toml")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write('[config]\nversion = 2\n\n[templates.pagechecks.leave_out]\n"[data-secret]" = "a key field: emptied once saved, so no password manager stores it"\n')
        self.assertEqual(policy.Config(path, local=False).check(), [])
        self.assertEqual(templates.opt_outs(root)["pagechecks"]["leave_out"], {"[data-secret]": "a key field: emptied once saved, so no password manager stores it"})
        self.assertEqual(templates.unexplained(root, "pagechecks"), [])
        data = {"config": {"version": 2}, "templates": {"pagechecks": {"leave_out": {"[data-secret]": "why"}}}}
        self.assertIn('[templates.pagechecks.leave_out]\n"[data-secret]" = "why"', policy.dumps(data))
        for name, bad, said in (("pagechecks", '"[data-secret]" = ""', "the reason the checks pass over it"),
                                ("tmplink", '"x" = "why"', "[templates.tmplink]: opt_out")):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(f"[config]\nversion = 2\n\n[templates.{name}.leave_out]\n{bad}\n")
            with self.assertRaises(policy.ConfigError) as e:
                policy.Config(path, local=False).check()
            self.assertIn(said, str(e.exception), bad)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write('[config]\nversion = 2\n\n[templates.pagechecks.leave_out]\n"[data-secret]" = ""\n')
        self.assertEqual(templates.unexplained(root, "pagechecks"), ["[templates.pagechecks.leave_out] [data-secret]: no reason recorded"])
        js = os.path.join(templates.spec("pagechecks")["source"], "pagechecks.js")
        got = subprocess.run(["node", js, "--leave-out=[data-secret]", "--help"], capture_output=True, text=True, timeout=60)
        self.assertEqual((got.returncode, "--leave-out=<CSS selector>" in got.stdout), (0, True), got.stderr)
        page = os.path.join(root, "page.html")
        with open(page, "w", encoding="utf-8") as fh:
            fh.write('<!doctype html><title>t</title><main><h1>t</h1><input id="k" data-secret="x" type="text"></main>'
                     '<script>document.getElementById("k").addEventListener("change", (e) => { e.target.value = ""; });</script>')
        plan = os.path.join(root, "plan.json")
        with open(plan, "w", encoding="utf-8") as fh:
            json.dump({"pages": [{"url": "file://" + page, "label": "page"}], "probes": ["keeps_typing"], "live_wait": 200}, fh)
        from callboard import checks
        env, folder = dict(os.environ), checks.packages("pages")[0]
        if folder:   # (callboard's pinned Playwright; else NODE_PATH's)
            env["NODE_PATH"] = os.pathsep.join(p for p in (os.path.join(folder, "node_modules"), env.get("NODE_PATH", "")) if p)
        runs = [subprocess.run(["node", js, plan, "--json", *more], capture_output=True, text=True, timeout=300, env=env, cwd=root) for more in ([], ["--leave-out=[data-secret]"])]
        said = [json.loads(r.stdout) for r in runs]
        if any("error" in x for x in said):
            self.skipTest(f"the page checks couldn't run here: {said}")
        self.assertEqual([[f["code"] for f in x["findings"]] for x in said], [["keeps_typing"], []])

    def test_the_page_checks_are_a_test_each(self):
        """Each check of the page checks is a test of its own in the project's suite (test_<check>, from the template's
        own list, the same as pagechecks.js's): one left out with its reason in callboard.toml is skipped with it; one
        left out any other way, or with no pages named, fails, so nothing is left out without a word."""
        from callboard import templates
        t = templates.spec("pagechecks")
        js = subprocess.run(["node", "-e", f"console.log(JSON.stringify(Object.keys(require({json.dumps(os.path.join(t['source'], 'pagechecks.js'))}).PROBE_SAYS)))"],
                            capture_output=True, text=True, timeout=60)
        self.assertEqual(json.loads(js.stdout), list(t["checks"]), js.stderr)
        root = tempfile.mkdtemp(dir=TMP)
        templates.sync(root, "pagechecks")
        with open(os.path.join(root, "tests", "__init__.py"), "w", encoding="utf-8") as fh:
            fh.write("")

        def run() -> dict[str, str]:
            env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
            got = subprocess.run([sys.executable, "-m", "unittest", "-v", "tests.callboard_pagechecks.test_pagechecks"], cwd=root, env=env, capture_output=True, text=True, timeout=300)
            out = {}
            for m in re.finditer(r"^test_(\w+) \(.*?\)(?:\n.*?)? \.\.\. (ok|FAIL|ERROR|skipped.*)$", got.stderr, re.M):
                out[m.group(1)] = m.group(2)
            return out

        import re
        said = run()   # (no pages named: every check fails, never passes or skips by itself)
        self.assertEqual(sorted(said), sorted(t["checks"]))
        self.assertEqual(set(said.values()), {"FAIL"})
        with open(os.path.join(root, "tests", "pagechecks.json"), "w", encoding="utf-8") as fh:
            json.dump({"pages": [{"url": "x"}], "probes": ["info_buttons"]}, fh)
        with open(os.path.join(root, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write('[config]\nversion = 2\n\n[templates.pagechecks.checks]\nsteady_clicks = "nothing opens or closes"\n')
        said = run()
        self.assertEqual(said["steady_clicks"], "skipped 'opted out in callboard.toml: nothing opens or closes'")
        self.assertEqual(said["stays_open"], "FAIL")   # (left out by its probes, with no reason)
        with open(os.path.join(root, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write('[config]\nversion = 2\n\n[templates.pagechecks]\nopt_out = "a command-line tool"\n')
        self.assertEqual(set(run().values()), {"skipped 'opted out in callboard.toml: a command-line tool'"})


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

    def test_guest_mode_holds_a_project_to_its_own_requirements_alone(self):
        # no callboard.toml: callboard never sets a bar of its own — what the project's tools hold stays (a failing test,
        # a check tool's error, coverage's fail_under, pytest's filterwarnings = error), the rest is information, and
        # Coverage is there, with the package it reads, where the Python tests run one package's code
        from callboard import install, policy
        def inits(root: str, *packages: str) -> str:
            for p in packages:
                os.makedirs(os.path.join(root, p), exist_ok=True)
                open(os.path.join(root, p, "__init__.py"), "w", encoding="utf-8").close()
            return root
        root = inits(self.repo(**{"pyproject.toml": "[project]\nname = 'pkg'\n", "pkg__a.py": "", "tests__test_a.py": "", "run.sh": "#!/bin/sh\n"}), "pkg")
        self.assertEqual(install.python_package(root), "pkg")
        data, found = install.config_for(root, guest=True)
        self.assertEqual([i["id"] for i in found], ["env", "unit", "types", "build", "coverage"])
        self.assertEqual((data["config"]["package"], data["integrations"]["coverage"]["after"]), ("pkg", ["unit"]))
        tables = [(i, g, data[i][g]) for i in data["integrations"] for g in policy.GATES if g in data.get(i, {})]
        self.assertTrue(tables)
        for i, g, table in tables:
            self.assertFalse([k for k, v in table.items() if isinstance(v, dict)], (i, g))   # (no number of callboard's)
        # no rule of callboard's own: a rule is a config's to set, and what the project itself holds is its baseline's
        for i, g, table in tables:
            self.assertEqual([k for k in table if k != "github"], [], (i, g))
        cfg = policy.Config(os.path.join(root, "x.toml"), dict(data, config=dict(data["config"], defaults=root)), local=False)
        self.assertEqual(cfg.baseline("unit"), {"failures": "fail"})   # (its tests are set up: they have to pass)
        # (it keeps no checker's settings: nothing holds — what the tools find is said as information, measured from the code)
        self.assertEqual(cfg.baseline("types"), {"errors": "info", "warnings": "info", "information": "info"})
        self.assertTrue(all(r.get("unset") for r in cfg.baseline_rows("types")))
        self.assertEqual(cfg.baseline("env"), {"errors": "fail", "warnings": "warn"})   # (pyproject.toml says what it needs)
        self.assertEqual(cfg.baseline("coverage"), {"unedited_every_line": "warn", "unedited_each_file": "warn"})   # (edits held to the unedited code's shares: measured)
        # the project's own: pytest's filterwarnings = error holds warnings; fail_under is the floor under no rule of ours
        with open(os.path.join(root, "pyproject.toml"), "a", encoding="utf-8") as fh:
            fh.write("[tool.pytest.ini_options]\nfilterwarnings = ['error']\n[tool.coverage.report]\nfail_under = 80\n")
        data, _ = install.config_for(root, guest=True)
        # one gate, the first (All code, Changed code once the hook is in): Merge and Release are a config's to add
        self.assertEqual({i: [g for g in policy.GATES if g in data[i]] for i in data["integrations"]}, {i: ["push"] for i in data["integrations"]})
        self.assertEqual([k for k in data["unit"]["push"] if k != "github"], [])
        self.assertEqual(policy.Config(os.path.join(root, "x.toml"), data, local=False).baseline("unit"), {"failures": "fail", "warnings": "fail"})
        cfg = policy.Config(os.path.join(root, "x.toml"), data, local=False)
        self.assertEqual(cfg.baseline("coverage"), {"every_line": {"fail": 80.0}})   # (a project's own file: its coverage rules are the bar)
        data["config"]["defaults"] = root
        self.assertEqual(policy.Config(os.path.join(root, "x.toml"), data, local=False).baseline("coverage"), {"unedited_every_line": "warn", "unedited_each_file": "warn", "every_line": {"fail": 80.0}})
        # init's own file still starts from the starter's rules, its bars with it
        data, found = install.config_for(root)
        self.assertIn("coverage", [i["id"] for i in found])   # (Coverage by default wherever there are Python tests of one package)
        self.assertEqual(data["types"]["push"]["warnings"], "fail")
        self.assertEqual(data["coverage"]["merge"]["settled"], {"warn": 98})
        # where the package can't be told (none, or two), no Coverage
        self.assertEqual(install.python_package(self.repo(**{"a.py": ""})), "")
        self.assertEqual(install.python_package(inits(self.repo(), "a", "b")), "")
        self.assertEqual(install.python_package(inits(self.repo(), "a", "tests")), "a")
        self.assertEqual(install.python_package(self.repo(**{"src__x__m.py": ""})), "src")
        self.assertEqual(install.python_package(inits(self.repo(), "custom_components/thing", "custom_components/thing/sub", "tests")),
                         "custom_components/thing")   # (a Home Assistant integration's)

    def test_the_ui_shows_a_project_with_no_setup_and_sets_it_up_when_asked(self):
        # no file at all: the page reads the defaults callboard finds (the baseline, guest mode's rules); the first change
        # is saved as this computer's own (callboard.local.toml, the whole setup); the project's file only when asked
        from callboard import devui, policy
        root = self.repo(**{"pyproject.toml": "[project]\nname = 'p'\n", "tests__test_a.py": ""})
        cache = tempfile.mkdtemp(dir=TMP)
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": cache, "CALLBOARD_CONFIG": "", "CALLBOARD_LOCAL": "", "CALLBOARD_GATE": ""}):
            page = devui.Data(runs=tempfile.mkdtemp(dir=TMP), root=root)
            got = page.config({})
            self.assertEqual((got["defaults"], got["local_only"], got["has_project"]), (True, True, False))
            self.assertEqual([r["name"] for r in got["baseline"]["unit"]], ["failures"])
            self.assertEqual(sorted(os.listdir(root)), [".git", "pyproject.toml", "tests"])   # (nothing written in the project)
            data = got["data"]
            data["unit"]["push"]["skipped"] = "warn"
            saved = page.save_config({"data": data})
            self.assertEqual(saved["path"], os.path.join(root, policy.LOCAL))
            self.assertNotIn("defaults =", _read(saved["path"], encoding="utf-8"))
            got = page.config({})
            self.assertEqual((got["defaults"], got["local_only"], got["data"]["unit"]["push"]["skipped"]), (False, True, "warn"))
            made = page.make_project({})
            self.assertEqual(made["path"], os.path.join(root, policy.FILE))
            got = page.config({})
            self.assertEqual((got["local_only"], got["has_project"], got["data"]["unit"]["push"]["skipped"]), (False, True, "warn"))
            with self.assertRaises(ValueError):
                page.make_project({})   # (never over one that's there)
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        for said in ("function makeProject(", '"/api/project-file"', "everyone who clones the project gets these checks"):
            self.assertIn(said, html)

    def test_defaults_mode_keeps_its_settings_and_saved_results_beside_its_defaults(self):
        from callboard import home
        root = self.repo(**{"tests__test_a.py": ""})
        cache = tempfile.mkdtemp(dir=TMP)
        made = os.path.join(cache, "callboard", "defaults", "p-1", "callboard.toml")
        os.makedirs(os.path.dirname(made))
        with open(made, "w", encoding="utf-8") as fh:
            fh.write(f'[config]\npackage = "pkg"\ndefaults = "{root}"\n')
        with mock.patch.dict(os.environ, {"CALLBOARD_CONFIG": made, "CALLBOARD_CACHE": "", "XDG_CACHE_HOME": cache}):
            self.assertEqual((home.setting("package", root), home.cache(root)), ("pkg", os.path.dirname(made)))
            self.assertEqual(home.cache(root, own=False), os.path.join(cache, "callboard"))   # (the tools: fetched once)
            other = self.repo(**{"tests__test_b.py": ""})
            self.assertEqual((home.setting("package", other), home.cache(other)), ("", os.path.join(cache, "callboard")))   # (another project's)

    def test_what_a_project_has_is_found(self):
        from callboard import install
        py = self.repo(**{"pyproject.toml": "[tool.pytest.ini_options]\n", "pkg__a.py": "", "tests__test_a.py": "", ".github__workflows__ci.yml": "on: push\n"})
        self.assertEqual([(i["id"], i["cmd"], i["requires"]) for i in install.detect(py)],
                         [("env", "callboard tool envcheck", []),   # (first, where there's Python: what its tests and checks need, here)
                          ("unit", "callboard tool unittests", ["python3"]), ("types", "callboard tool typecheck", ["python3", "npx"]),
                          ("build", "callboard tool buildcheck", [])])
        # mypy's settings kept by the project: init ticks it in Python Validation's table (and nowhere else); without them, not
        from callboard import install as inst
        for files, ticked in (({"pyproject.toml": "[tool.mypy]\nstrict = true\n"}, True), ({"mypy.ini": "[mypy]\n", "setup.py": ""}, True),
                              ({"pyproject.toml": "[tool.pytest.ini_options]\n"}, False)):
            data, _ = inst.config_for(self.repo(**files, **{"pkg__a.py": "", "run.sh": "#!/bin/sh\n"}))
            self.assertEqual((data["types"].get("mypy"), "mypy" in data["build"]), (True if ticked else None, False), files)
        plain = self.repo(**{"tests__test_a.py": ""})
        self.assertEqual([(i["id"], i["cmd"]) for i in install.detect(plain)],
                         [("env", "callboard tool envcheck"), ("unit", "callboard tool unittests"), ("types", "callboard tool typecheck")])
        self.assertEqual((install.uses_pytest(py), install.uses_pytest(plain)), (True, False))
        go = self.repo(**{"go.mod": "module x\n", "main.go": "package main\n", "main_test.go": "package main\n", "package.json": '{"scripts": {"test": "node --test"}}'})
        self.assertEqual([(i["id"], i["kind"], i["cmd"], i["requires"], i.get("options")) for i in install.detect(go)],
                         [("unit", "tests", "callboard tool unittests", ["go", "npm"], None),   # (one bar: each language's tests in it)
                          ("types", "checks", "callboard tool typecheck", ["go"], {"pyright": False, "ruff": False})])   # (go vet: on with a go.mod)
        self.assertEqual(install.detect(self.repo(**{"README.md": "hi\n", "package.json": '{"scripts": {"test": "echo \\"Error: no test specified\\" && exit 1"}}'})), [])
        self.assertEqual(install.branches(py), {"release": "main"})   # (one branch: where the work is merged and releases are cut)
        both = self.repo(**{"tests__test_a.py": ""})
        import subprocess
        subprocess.run(["git", "-C", both, "-c", "user.name=t", "-c", "user.email=t@x", "commit", "-q", "--allow-empty", "-m", "one"], check=True, capture_output=True)
        subprocess.run(["git", "-C", both, "branch", "dev"], check=True, capture_output=True)
        self.assertEqual(install.branches(both), {"release": "main", "development": "dev"})

    def test_set_up_to_ship_or_here_only_and_taken_out(self):
        from callboard import policy
        # to ship: callboard.toml (what was found, each rule the starter's), and the hook
        ship = self.repo(**{"tests__test_a.py": "", "run.sh": "echo hi\n"})
        rc, out = self.run_in(ship, "init", "--yes")
        self.assertEqual(rc, 0, out)
        cfg = policy.Config(os.path.join(ship, "callboard.toml"), local=False)
        self.assertEqual(cfg.check(), [])
        self.assertEqual([i["id"] for i in cfg.integrations()], ["env", "unit", "types", "build"])
        self.assertEqual(cfg.rules("unit", policy.Context()).level("failures"), "fail")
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
        here = self.repo(**{"go.mod": "module x\n", "main.go": "package main\n", "main_test.go": "package main\n"})
        rc, out = self.run_in(here, "init", "--local", "--yes")
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(n for n in os.listdir(here) if n.startswith("callboard")), ["callboard.local.toml"])
        self.assertFalse(os.path.exists(os.path.join(here, ".git", "hooks", "pre-push")))
        self.assertNotIn("callboard", subprocess.run(["git", "status", "--short"], cwd=here, capture_output=True, text=True).stdout)
        only = policy.Config(os.path.join(here, "callboard.local.toml"))
        self.assertEqual((only.check(), [i["id"] for i in only.integrations()]), ([], ["unit", "types"]))
        rc, out = self.run_in(here, "remove", "--yes")   # (--yes: each answer's default — the local file isn't in git, so it's kept unless you say)
        self.assertIn("callboard.local.toml kept", out)
        self.assertEqual(self.run_in(here, "init", "--everything")[0], 2)


class GuestModeTests(unittest.TestCase):
    """Guest mode (a project with no callboard.toml, run on the defaults callboard finds: callboard/install.py's
    config_for(guest=True)) asks nothing of the code on callboard's own account. Every check found for its files runs, and
    what a tool finds is said, never failed: information, beside what the tool's own settings were measured to meet as the
    code stands (callboard/measure.py: its Measured baseline, as the target browsers have theirs). What does hold is what
    the project itself set up: its own tests, and a check tool whose settings it keeps. The one exception is my standard:
    in a project that isn't mine, what it asks for (its [others] and [everywhere] tables) is laid over the defaults, and
    holds only at the gate that judges the changes (merge), so only my edits are held to it, never the project's own code."""

    repo = InstallTests.repo

    def runs(self, root: str) -> set[str]:
        """What a guest-mode run of that project runs: each integration with no tools of its own to tick by its id
        ("env", "build", "coverage"), and each tool of one that has them as "<id>:<tool>" ("unit:python",
        "types:ruff", "dhtml:stylelint"): the ones ticked on, where the tool has something to read."""
        from callboard import install, policy
        data, _ = install.config_for(root, guest=True)
        data["config"]["defaults"] = root   # (as write_defaults marks the file it writes)
        cfg = policy.Config(os.path.join(root, "x.toml"), data, local=False)
        files = set(install.tracked(root))
        out: set[str] = set()
        for spec in cfg.integrations():
            rules = cfg.rules(spec["id"], policy.Context())
            tools = [n for n, s in rules.schema.settings.items() if s.kind == "toggle" and n != "changed_only"]
            if not tools:
                out.add(spec["id"])
                continue
            for name in tools:
                if name == "typescript" and not files & {"jsconfig.json", "tsconfig.json"}:
                    continue   # (callboard/webcheck.py runs TypeScript only where the project keeps one of those)
                if rules.on(name, root):
                    out.add(f"{spec['id']}:{name}")
        return out

    def levels(self, root: str) -> dict[str, dict[str, str]]:
        """What a guest-mode run of that project holds each of its integrations to, by hand (the push gate): {id: {rule:
        level}} for every rule its baseline sets — and whether each was measured ("measured": the rules no config of the
        project's says, read from the code as it stands) or is the project's own ("configured")."""
        from callboard import install, policy
        data, _ = install.config_for(root, guest=True)
        data["config"]["defaults"] = root
        cfg = policy.Config(os.path.join(root, "x.toml"), data, local=False)
        out: dict[str, dict[str, str]] = {}
        for spec in cfg.integrations():
            rules = cfg.rules(spec["id"], policy.Context())
            rows = cfg.baseline_rows(spec["id"])
            out[spec["id"]] = {r["name"]: rules.level(r["name"]) for r in rows if rules.schema.settings[r["name"]].kind == "level"}
            out[spec["id"]] |= {"measured": ",".join(sorted(r["name"] for r in rows if r.get("unset"))), "configured": ",".join(sorted(r["name"] for r in rows if not r.get("unset")))}
        return out

    # every kind of file callboard has a check for, and none of the settings that would make a check the project's own
    UNCONFIGURED = {"index.html": "<!doctype html><title>x</title><p>hi\n", "style.css": "p { colr: red }\n", "app.js": "var x = 1\n",
                    "pyproject.toml": "[project]\nname = 'p'\n", "pkg__a.py": "import os\n", "pkg__b.py": "x = 1\n",
                    "run.sh": "#!/bin/sh\necho $1\n", ".github__workflows__ci.yml": "on: push\njobs: {}\n", "Dockerfile": "FROM debian\n",
                    "go.mod": "module x\n", "main.go": "package main\n"}

    FOUND = {"errors": "info", "warnings": "info", "information": "info", "measured": "errors,information,warnings", "configured": ""}

    def test_a_project_that_configures_nothing_is_measured_and_held_to_nothing(self):
        # CSS, HTML, scripts, Python, Go, shell, a workflow, a Dockerfile: code to check, but no tests and no tool's settings
        # in it. Every check found for those files runs, each tool as it comes (its own defaults)…
        root = self.repo(**self.UNCONFIGURED)
        self.assertLessEqual({"dhtml:stylelint", "dhtml:eslint", "dhtml:htmlvalidate", "types:ruff", "types:pyright", "types:govet", "build"}, self.runs(root))
        # …and none of them holds the code to anything: what a tool finds is information, the rules measured from the code
        # as it stands (Baseline's "Measured"), none configured — a finding there never fails a run, nor warns
        got = self.levels(root)
        for id_ in ("types", "dhtml", "build"):
            with self.subTest(integration=id_):
                self.assertEqual(got[id_], self.FOUND)
        self.assertNotIn("unit", got)   # (no tests of the project's: none run)
        # the same in a project that isn't guest (its own callboard.toml): nothing is measured, its file says what holds
        from callboard import policy
        cfg = policy.Config(_toml(tempfile.mkdtemp(dir=TMP), dhtml="callboard tool webcheck"), local=False)
        self.assertEqual([r for r in cfg.baseline_rows("dhtml") if r.get("unset")], [])

    def test_a_project_runs_its_own_tests(self):
        # tests the project has are its own: run, each language's (and the Environment check that says whether this
        # computer can run them), and held — a failure of theirs fails. The checks found beside them hold nothing
        for files, tests in (({"pyproject.toml": "[project]\nname = 'p'\n", "tests__test_a.py": "import unittest\n"}, {"env", "unit:python"}),
                             ({"go.mod": "module x\n", "main.go": "package main\n", "main_test.go": "package main\n"}, {"unit:go"}),
                             ({"package.json": '{"scripts": {"test": "node --test"}}', "a.js": ""}, {"unit:node"})):
            with self.subTest(tests=sorted(tests)):
                root = self.repo(**(self.UNCONFIGURED | files))
                got = self.runs(root)
                self.assertLessEqual(tests, got)
                self.assertEqual({x for x in got if x.startswith("unit")}, {x for x in tests if x.startswith("unit")})   # (that language's alone)
                # a failing test of the project's own fails: its tests are its rule, configured, never measured
                held = self.levels(root)
                self.assertEqual((held["unit"]["failures"], held["unit"]["measured"]), ("fail", ""))
                for id_ in ("types", "dhtml", "build"):   # (the checks beside them: still held to nothing)
                    self.assertEqual(held[id_], self.FOUND, id_)
        # a go.mod with no test in it has no tests to run
        self.assertNotIn("unit:go", self.runs(self.repo(**{"go.mod": "module x\n", "main.go": "package main\n"})))

    def test_each_languages_tests_run_only_where_the_project_set_them_up(self):
        # every language Ghostlight reads tests in: its tests run where the project keeps its runner's (or its build's)
        # settings and tests where that runner looks — and never for the code alone, or a build file with no tests
        own = {"jvm": {"pom.xml": "<project/>\n", "src__test__java__ATest.java": "class ATest {}\n"},
               "dotnet": {"tests__A.Tests.csproj": '<Project><ItemGroup><PackageReference Include="Microsoft.NET.Test.Sdk"/></ItemGroup></Project>\n',
                          "tests__ATests.cs": ""},
               "ruby": {"Gemfile": "gem 'rspec'\n", "spec__a_spec.rb": ""},
               "php": {"phpunit.xml.dist": "<phpunit/>\n", "tests__ATest.php": ""},
               "rust": {"Cargo.toml": "[package]\nname = 'a'\n", "src__lib.rs": "#[cfg(test)]\nmod t {\n    #[test]\n    fn a() {}\n}\n"},
               "swift": {"Package.swift": "// swift-tools-version:5.9\n", "Tests__ATests__ATests.swift": ""},
               "c": {"CMakeLists.txt": "enable_testing()\nadd_test(NAME a COMMAND a)\n", "a.c": ""},
               "perl": {"Makefile.PL": "", "t__a.t": ""},
               "lua": {".busted": "return {}\n", "spec__a_spec.lua": ""},
               "shell": {"test__a.bats": "@test 'a' { true; }\n"}}
        for key, files in own.items():
            with self.subTest(runner=key):
                self.assertEqual({x for x in self.runs(self.repo(**(self.UNCONFIGURED | files))) if x.startswith("unit")}, {f"unit:{key}"})
        # the code, or its build, without tests: nothing runs
        for files in ({"pom.xml": "<project/>\n", "src__main__java__A.java": ""}, {"A.csproj": "<Project/>\n", "A.cs": ""},
                      {"Gemfile": "gem 'rails'\n", "a.rb": ""}, {"composer.json": "{}\n", "tests__ATest.php": ""},
                      {"Cargo.toml": "[package]\nname = 'a'\n", "src__lib.rs": "pub fn a() {}\n"}, {"Package.swift": "", "Sources__A__a.swift": ""},
                      {"CMakeLists.txt": "add_executable(a a.c)\n", "a.c": ""}, {"Makefile": "all:\n\tcc a.c\n", "a.c": ""},
                      {"t__a.t": "", "a.pl": ""}, {"spec__a_spec.lua": ""}, {"test__test_a.sh": "#!/bin/sh\n", "a.sh": ""}):
            with self.subTest(files=sorted(files)):
                self.assertEqual({x for x in self.runs(self.repo(**files)) if x.startswith("unit")}, set())

    def test_a_check_is_held_only_where_the_project_keeps_its_tools_settings(self):
        # a tool's own settings in the project are what make it the project's: what that tool calls an error fails (the
        # project's own rule: configured), its warnings and notes still only said. Every other check runs all the same,
        # and holds nothing
        for files, id_, tool in (
                ({"mypy.ini": "[mypy]\nwarn_unused_ignores = True\n"}, "types", ""),
                ({"pyproject.toml": "[project]\nname = 'p'\n[tool.mypy]\nwarn_unused_ignores = true\n"}, "types", ""),
                ({"ruff.toml": "line-length = 100\n"}, "types", "types:ruff"),
                ({"pyproject.toml": "[project]\nname = 'p'\n[tool.ruff]\nline-length = 100\n"}, "types", "types:ruff"),
                ({"pyrightconfig.json": '{"typeCheckingMode": "basic"}'}, "types", "types:pyright"),
                ({"pyproject.toml": "[project]\nname = 'p'\n[tool.pyright]\ntypeCheckingMode = 'basic'\n"}, "types", "types:pyright"),
                ({".flake8": "[flake8]\nmax-line-length = 100\n"}, "types", ""),
                ({".stylelintrc.json": '{"rules": {}}'}, "dhtml", "dhtml:stylelint"),
                ({"package.json": '{"stylelint": {"rules": {}}}'}, "dhtml", "dhtml:stylelint"),
                ({"eslint.config.js": "export default [];\n"}, "dhtml", "dhtml:eslint"),
                ({"package.json": '{"eslintConfig": {"rules": {}}}'}, "dhtml", "dhtml:eslint"),
                ({".htmlvalidate.json": '{"rules": {}}'}, "dhtml", "dhtml:htmlvalidate"),
                ({"package.json": '{"htmlvalidate": {"rules": {}}}'}, "dhtml", "dhtml:htmlvalidate"),
                ({"jsconfig.json": '{"compilerOptions": {"checkJs": true}}'}, "dhtml", "dhtml:typescript"),
                ({".shellcheckrc": "disable=SC2086\n"}, "build", "build"),
                ({".hadolint.yaml": "ignored: []\n"}, "build", "build"),
                ({".github__actionlint.yaml": "self-hosted-runner:\n  labels: []\n"}, "build", "build")):
            with self.subTest(files=sorted(files)):
                root = self.repo(**(self.UNCONFIGURED | files))
                if tool:
                    self.assertIn(tool, self.runs(root), "the project's own tool doesn't run")
                got = self.levels(root)
                self.assertEqual(got[id_], self.FOUND | {"errors": "fail", "measured": "information,warnings", "configured": "errors"})
                for other in {"types", "dhtml", "build"} - {id_}:
                    self.assertEqual(got[other], self.FOUND, f"{other}: a check the project hasn't set up holds its code")

    def test_my_standard_holds_only_my_edits_in_someone_elses_project(self):
        # my standard asks for DHTML everywhere I work: in a guest project that isn't mine it's brought, its tools on as
        # my standard has them, and it judges what I change (the merge gate, diff mode) — never the project's own code
        # (the push and release gates hold none of it)
        from callboard import install, policy, standard
        where = os.path.join(tempfile.mkdtemp(dir=TMP), "standard.toml")
        rules = {"errors": "fail", "warnings": "warn"}
        standard.save({"standard": {"owners": ["drsass"]},
                       "others": {"integrations": {"dhtml": {"title": "DHTML", "kind": "checks", "cmd": "callboard tool webcheck"}},
                                  "dhtml": {"push": rules, "merge": rules, "release": rules}}}, where)
        root = self.repo(**self.UNCONFIGURED)
        subprocess.run(["git", "-C", root, "remote", "add", "origin", "https://github.com/someone/app.git"], check=True)
        cache = tempfile.mkdtemp(dir=TMP)
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": cache, "CALLBOARD_STANDARD": where, "CALLBOARD_GATE": "", "GITHUB_ACTIONS": "",
                                          "CALLBOARD_LOCAL": "", "CALLBOARD_CONFIG": ""}):
            path, _ = install.write_defaults(root)
            cfg = policy.Config(path)
            self.assertFalse(cfg.is_mine)
            self.assertIn("dhtml", [i["id"] for i in cfg.integrations()])   # (brought by my standard)
            merge = cfg.rules("dhtml", policy.Context(rules="merge"))
            self.assertEqual(merge.level("errors"), "fail")
            self.assertTrue(merge.on("stylelint", root) and merge.on("eslint", root) and merge.on("htmlvalidate", root))   # (my standard's tools, on)
            self.assertTrue(policy.GATE_DIFF["merge"])   # (the merge gate looks at the changes alone)
            for gate in policy.GATES:   # (a gate that looks at the whole code, release, holds none of it)
                ctx = policy.Context(rules=gate)
                if not policy.GATE_DIFF[gate]:
                    self.assertFalse(cfg.runs("dhtml", ctx) and cfg.rules("dhtml", ctx).level("errors") == "fail", gate)
            self.assertEqual([n for n in cfg.notes if "dhtml" in n], [])   # (none of it left out: DHTML there was callboard's own find, not the project's)
        # without my standard, the same project's DHTML is found, run by hand and at the push gate alone, and holds nothing
        self.assertEqual(self.levels(root)["dhtml"], self.FOUND)
        data, _ = install.config_for(root, guest=True)
        data["config"]["defaults"] = root
        alone = policy.Config(os.path.join(root, "x.toml"), data, local=False)
        self.assertEqual(alone.gates_of("dhtml"), ["push"])
        # and in a project with a callboard.toml, my standard still can't add a gate to an integration the project lists
        said = policy.stricter({"integrations": {"dhtml": {"title": "DHTML", "kind": "checks", "cmd": "callboard tool webcheck"}}, "dhtml": {"push": {}}},
                               {"dhtml": {"merge": rules}})
        self.assertNotIn("merge", said[0]["dhtml"])
        self.assertIn("can't add a gate to a project's integration", said[1][0])

    def test_a_trial_run_lays_its_settings_over_every_layer(self):
        # a run that tries a tool with other settings (CALLBOARD_TRIAL: callboard/measure.py's) has them as a layer of
        # its own over the project's: the stricter holds, as any layer's; what isn't a value the option takes is left out
        from callboard import install, policy, toolsettings
        root = self.repo(**(self.UNCONFIGURED | {"ruff.toml": "line-length = 100\n"}))
        data, _ = install.config_for(root, guest=True)
        data["config"]["defaults"] = root
        cfg = policy.Config(os.path.join(root, "x.toml"), data, local=False)

        def effect() -> dict:
            got = toolsettings.in_effect(toolsettings.layers(cfg, "types", toolsettings.files(root)))
            return {k: v["value"] for k, v in got.items()}

        self.assertEqual(effect(), {"ruff_line": 100})
        with mock.patch.dict(os.environ, {"CALLBOARD_TRIAL": json.dumps({"ruff_line": 79, "ruff_preview": True, "pyright_mode": "nonsense", "no_such": 1})}):
            self.assertEqual(toolsettings.trial(), {"ruff_line": 79, "ruff_preview": True})
            self.assertEqual(effect(), {"ruff_line": 79, "ruff_preview": True})
        with mock.patch.dict(os.environ, {"CALLBOARD_TRIAL": json.dumps({"ruff_line": 120})}):
            self.assertEqual(effect(), {"ruff_line": 100})   # (looser than the project's own: the project's stands)
        with mock.patch.dict(os.environ, {"CALLBOARD_TRIAL": "not json"}):
            self.assertEqual((toolsettings.trial(), effect()), ({}, {"ruff_line": 100}))

    def test_the_strictest_setting_the_code_meets_is_what_is_measured(self):
        # each setting with a stricter way is tried from its strictest down, to the first that costs the code nothing: no
        # error and no finding more than it has as it stands. A list, or a fact about the code, has nothing to try
        from callboard import measure, toolsettings
        by = toolsettings.BY_NAME
        self.assertEqual(measure.rungs(by["ruff_line"][1], 88), [79])
        self.assertEqual(measure.rungs(by["ruff_line"][1], 120), [79, 88, 100])
        self.assertEqual(measure.rungs(by["pyright_mode"][1], "standard"), ["strict"])
        self.assertEqual(measure.rungs(by["pyright_mode"][1], "strict"), [])
        self.assertEqual(measure.rungs(by["flake8_complexity"][1], None), [7, 10, 15, 20])   # (nothing set: every stop is stricter)
        self.assertEqual(measure.rungs(by["ruff_preview"][1], False), [True])
        self.assertEqual(measure.rungs(by["typescript_strict"][1], True), [])
        for name in ("ruff_rules", "ruff_skip", "ruff_target"):
            self.assertEqual(measure.rungs(by[name][1], None), [], name)
        base = {"errors": 1, "findings": 3}
        asked: list = []

        def trial(found: dict):
            def run(values: dict):
                asked.append(values)
                return found.get(next(iter(values.values())))
            return run

        # 7 and 10 each find more, 15 no more than the code has today: 15 is met, and 20 is never tried
        got = measure.option(by["flake8_complexity"][1], None, base, trial({7: {"errors": 4, "findings": 6}, 10: {"errors": 1, "findings": 4}, 15: {"errors": 1, "findings": 3}}))
        self.assertEqual((got["value"], got["from"], [t[0] for t in got["tried"]]), (15, None, [7, 10, 15]))
        self.assertEqual(asked, [{"flake8_complexity": 7}, {"flake8_complexity": 10}, {"flake8_complexity": 15}])
        # nothing stricter is met (more findings, or the tool couldn't run with it): it stays where it stood
        got = measure.option(by["pyright_mode"][1], "standard", base, trial({"strict": {"errors": 9, "findings": 9}}))
        self.assertEqual((got["value"], got["tried"]), ("standard", [["strict", {"errors": 9, "findings": 9}]]))
        got = measure.option(by["ruff_preview"][1], False, base, trial({}))
        self.assertEqual((got["value"], got["tried"]), (False, [[True, None]]))
        # the same findings held as errors where they were warnings isn't met: more errors than the code has
        self.assertFalse(measure.meets(base, {"errors": 2, "findings": 3}))
        # every tool with settings of its own is measured by the one code, its check tool's run: none is left out
        self.assertEqual({r for r in toolsettings.RUNNER.values() if r != "unittests"}, set(measure.RUNNERS))

    @needs(command="node")   # (the page's own h, swap and keepOpen, on a stand-in DOM)
    def test_a_box_opened_stays_open_while_the_page_draws_itself_again(self):
        """Every page of the UI draws itself again each second (poll → render → swap). A box a person opened (a tool
        page's "7 files checked", any <details>) stays open through it, and one they shut stays shut, though the page
        draws it as it does by default; its count changing ("8 files checked") doesn't make it another box. It shut
        within the second before (swap put the default back): the page checks' stays_open, held here without a browser.
        Each page's boxes are kept by page (BOXES, which a reload keeps: survives_reload): another page drawn in the same
        place leaves them be, and they're as they were on coming back, and on the page drawn afresh after a reload."""
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        part = lambda start, end: html[html.index(start):html.index(end, html.index(start))]
        code = (part("function installed(m)", "\nfunction lettered(") + part("function swap(el, made)", "\n// the logo's tile"))
        js = r"""
// a stand-in DOM: enough of one for h(), swap() and keepOpen() (elements, attributes, innerHTML as markup, <details> open)
class Node0 { constructor(tag) { this.tagName = tag.toUpperCase(); this.attrs = new Map(); this.childNodes = []; } }
class El extends Node0 {
  get nodeType() { return 1; }
  set className(v) { this.attrs.set("class", v); }
  setAttribute(k, v) { this.attrs.set(k, String(v)); } getAttribute(k) { return this.attrs.has(k) ? this.attrs.get(k) : null; }
  removeAttribute(k) { this.attrs.delete(k); } addEventListener() {}
  get open() { return this.attrs.has("open"); } set open(v) { if (v) this.attrs.set("open", ""); else this.attrs.delete("open"); }
  append(...kids) { for (const k of kids) this.childNodes.push(typeof k === "string" ? {nodeType: 3, textContent: k} : k); }
  replaceChildren(...kids) { this.childNodes = []; this.append(...kids); }
  get textContent() { return this.childNodes.map(k => k.textContent).join(""); }
  get innerHTML() { return this.childNodes.map(k => k.nodeType === 3 ? k.textContent : k.outerHTML).join(""); }
  get outerHTML() { const t = this.tagName.toLowerCase(); return "<" + t + [...this.attrs].map(([k, v]) => " " + k + '="' + v + '"').join("") + ">" + this.innerHTML + "</" + t + ">"; }
  querySelectorAll(tag) { const out = []; const walk = (e) => { for (const k of e.childNodes) if (k.nodeType === 1) { if (k.tagName === tag.toUpperCase()) out.push(k); walk(k); } }; walk(this); return out; }
  querySelector(tag) { return this.querySelectorAll(tag)[0] || null; }
}
const document = {createElement: (t) => new El(t)};
let VIEW = null, WHERE = "dhtml";
""" + code + r"""
// a tool page as the page draws it: a box of what was checked (shut, as it's drawn), and one open by default
const page = (n) => h("div", {}, h("div", {class: "card"}, h("details", {}, h("summary", {}, n + " files checked"), h("div", {class: "log"}, "a.html"))),
  h("details", {open: true}, h("summary", {}, "1 failure"), "why"));
const main = new El("main");
swap(main, page(7));
const [box, failure] = main.querySelectorAll("details");
const out = {first: [box.open, failure.open]};
box.open = true; failure.open = false;   // (the person opens the one and shuts the other)
swap(main, page(7));                     // (the next poll)
const [box2, failure2] = main.querySelectorAll("details");
out.redrawn = [box2.open, failure2.open, box2 === box];
swap(main, page(8));                     // (a new count: the same box)
const [box3, failure3] = main.querySelectorAll("details");
out.counted = [box3.open, failure3.open, box3.textContent.startsWith("8 files checked")];
WHERE = "types"; swap(main, page(3));    // (another page: its own boxes, as drawn)
out.other = main.querySelectorAll("details").map(d => d.open);
WHERE = "dhtml"; swap(main, page(8));    // (and back)
out.back = main.querySelectorAll("details").map(d => d.open);
const kept = JSON.parse(JSON.stringify(BOXES)), fresh = new El("main");   // (a reload: the page drawn afresh, what was kept put back)
BOXES = kept; swap(fresh, page(8));
out.reloaded = fresh.querySelectorAll("details").map(d => d.open);
console.log(JSON.stringify(out));
"""
        got = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60)
        self.assertEqual(got.returncode, 0, got.stderr)
        said = json.loads(got.stdout)
        self.assertEqual(said["first"], [False, True])
        self.assertEqual(said["redrawn"], [True, False, True])   # (as the person left them; nothing else changed, so the very same box)
        self.assertEqual(said["counted"], [True, False, True])
        self.assertEqual(said["other"], [False, True])
        self.assertEqual(said["back"], [True, False])
        self.assertEqual(said["reloaded"], [True, False])

    @needs(command="node")   # (the cell is built as the page builds it)
    def test_a_findings_table_reads_from_the_project_root(self):
        """Every check tool's findings table (devui.html's KINDS.checks) shows each finding's path from the project's
        root, the full one on hover, its folders and line:col dimmed and free to wrap after a slash; its message has room
        to read (not a word to a line), and one the tool's --fix makes says "fixable" in a badge, not a bare [*]."""
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        css = _read(os.path.join(DEVLIB, "devui.css"), encoding="utf-8")
        body = html[html.index("  checks(d) {"):html.index("  tests(d) {")]
        for said in ("whereCell(f)", 'h("td", {class: "fwhat"}, f.message', '"fixable")'):
            self.assertIn(said, body)
        for gone in ('" [*]"', 'f.path + ":" + f.line'):
            self.assertNotIn(gone, body)
        for rule in (".tbl td.fwhere{", ".tbl td.fwhere .dir,.tbl td.fwhere .at{color:var(--muted)}", ".tbl td.fwhat{min-width:18em}"):
            self.assertIn(rule, css)
        # the cell itself, as the page builds it (a stand-in h: each element as [tag, attrs, ...kids])
        cell = html[html.index("function whereCell("):html.index("\nfunction tile(")]
        js = ("const h = (tag, attrs, ...kids) => [tag, attrs || {}, ...kids.filter(k => k !== null)];\n" + cell +
              "\nconsole.log(JSON.stringify([{path: '/home/me/p/tests/t.py', where: 'tests/t.py', line: 8040, col: 9},"
              " {path: 'a.py', line: 1, col: 2}, {path: '', where: '', line: 0, col: 0}].map(whereCell)));")
        got = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60, check=True).stdout)
        self.assertEqual(got[0], ["td", {"class": "fwhere", "title": "/home/me/p/tests/t.py:8040:9"}, ["span", {"class": "dir"}, "tests/", ["wbr", {}]], "t.py", ["span", {"class": "at"}, ":8040:9"]])
        self.assertEqual(got[1], ["td", {"class": "fwhere", "title": "a.py:1:2"}, "a.py", ["span", {"class": "at"}, ":1:2"]])   # (no where: the tool's own path)
        self.assertEqual(got[2], ["td", {"class": "fwhere", "title": None}, ""])   # (a finding of no file: nothing to say)

    def test_a_guest_run_measures_each_tool_and_says_what_the_code_meets(self):
        # a guest run of a check tool: what it finds is said as information (never a failure), each of its settings is
        # measured against the code as it stands, the run says what the code meets, and the measure is kept as the
        # tool's baseline — tried again only once the code, the tool or what it finds has changed
        from callboard import baseline, checks, install, measure, policy
        from callboard.checks import Check, Finding, Outcome
        root = self.repo(**{"pyproject.toml": "[project]\nname = 'p'\n", "pkg__a.py": "import os\n"})
        cache = tempfile.mkdtemp(dir=TMP)
        found = [Finding("Ruff", os.path.join(root, "pkg/a.py"), 1, 8, "error", "`os` imported but unused", "F401"),
                 Finding("Ruff", os.path.join(root, "pkg/a.py"), 1, 1, "warning", "a warning", "W000")]
        tried: list = []

        def trial(tool: str, id_: str, where: str, values: dict):
            tried.append((tool, id_, values))
            return {"errors": 1, "findings": 2 if values == {"ruff_line": 79} else 5}   # (line length 79 costs nothing; preview rules would)

        def run(cfg):
            out = io.StringIO()
            todo = [Check("Ruff", lambda: Outcome("Ruff", "0.9.0", [Finding(**f.__dict__) for f in found]), lambda: ["pkg/a.py"])]
            rc = checks.run(todo, stream=out, rules=cfg.rules("types", policy.Context()))
            return rc, out.getvalue()

        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": cache, "CALLBOARD_STANDARD": os.path.join(cache, "none.toml"), "CALLBOARD_GATE": "", "GITHUB_ACTIONS": "",
                                          "CALLBOARD_LOCAL": "", "PLEXCACHE_PROGRESS": "", "CALLBOARD_PROGRESS": "", "CALLBOARD_DETAIL": os.path.join(cache, "detail.json"), "CALLBOARD_ONLY_TOOL": "", "CALLBOARD_TRIAL": ""}), \
                mock.patch.object(checks, "ROOT", root), mock.patch.object(measure, "tried", trial):
            os.environ.pop("CALLBOARD_CACHE", None)
            path, _ = install.write_defaults(root)
            os.environ["CALLBOARD_CONFIG"] = path
            self.assertEqual(baseline.rows(root)["checks"][-1]["source"], "measured on the first run")
            rc, said = run(policy.Config(path))
            self.assertEqual(rc, policy.INFO, said)   # (said, never failed)
            self.assertIn("pkg/a.py:1:8 - information: `os` imported but unused (Ruff F401)", said)
            self.assertIn("  measured: Ruff: 2 findings as the code stands, and it meets Line length: 79\n", said)
            self.assertEqual(tried, [("ruff", "types", {"ruff_line": 79}), ("ruff", "types", {"ruff_preview": True})])
            # the run's page is told the tool's measure (its detail: CALLBOARD_DETAIL), beside what it has always said
            plain = {"name", "tool", "version", "ran", "why", "fix", "facts", "failed", "level", "findings"}

            def told() -> dict:
                with open(os.environ["CALLBOARD_DETAIL"], encoding="utf-8") as fh:
                    return json.load(fh)["tools"][0]

            self.assertEqual(set(told()), plain | {"measured"})
            self.assertEqual(told()["measured"]["options"]["ruff_line"]["value"], 79)
            # each finding's page row is told its path from the project's root (where), beside the tool's own (path)
            self.assertEqual([(f["path"], f["where"]) for f in told()["findings"]], [(os.path.join(root, "pkg/a.py"), "pkg/a.py")] * 2)
            kept = measure.read(root, "typecheck")["ruff"]
            self.assertEqual((kept["errors"], kept["findings"], kept["version"]), (1, 2, "0.9.0"))
            self.assertEqual(kept["options"]["ruff_line"], {"value": 79, "from": 88, "tried": [[79, {"errors": 1, "findings": 2}]]})
            self.assertEqual(kept["options"]["ruff_preview"]["value"], False)
            self.assertTrue(measure.file(root, "typecheck").startswith(os.path.dirname(path)))   # (in this computer's cache: nothing written in the project)
            # Baseline says where its measured rows are from
            rows = [r for r in policy.Config(path).baseline_rows("types") if r.get("unset")]
            self.assertEqual({(r["name"], r["level"], r["source"]) for r in rows},
                             {(n, "info", "as the code stands · Ruff 2 findings") for n in ("errors", "warnings", "information")})
            # nothing changed: the next run says the same and tries nothing
            del tried[:]
            rc, again = run(policy.Config(path))
            self.assertEqual((tried, rc), ([], policy.INFO))
            self.assertIn("measured: Ruff: 2 findings as the code stands, and it meets Line length: 79", again)
            # the code changed (one finding fewer): measured again
            found.pop()
            run(policy.Config(path))
            self.assertEqual(len(tried), 2)
            self.assertEqual(measure.read(root, "typecheck")["ruff"]["findings"], 1)
            # a trial run itself measures nothing, and neither does one tool run alone
            del tried[:]
            for name in ("CALLBOARD_TRIAL", "CALLBOARD_ONLY_TOOL"):
                with mock.patch.dict(os.environ, {name: '{"ruff_preview": true}' if name == "CALLBOARD_TRIAL" else "ruff"}):
                    found.append(Finding("Ruff", os.path.join(root, "pkg/a.py"), 2, 1, "error", "another", "E000"))
                    self.assertNotIn("measured:", run(policy.Config(path))[1])
                    # (a trial's detail says its whole count, what measure.tried reads; one tool run alone says nothing more)
                    self.assertEqual(set(told()), plain | ({"counts"} if name == "CALLBOARD_TRIAL" else set()))
            self.assertEqual(tried, [])
            # a project with a callboard.toml: held to what its file says, nothing measured
            project = _toml(tempfile.mkdtemp(dir=TMP), types="callboard tool typecheck")
            os.environ["CALLBOARD_CONFIG"] = project
            rc, said = run(policy.Config(project, local=False))
            self.assertEqual(tried, [])
            self.assertNotIn("measured:", said)
            self.assertEqual(set(told()), plain)   # (a run that measures nothing: its detail is as it always was, no key more)

    def test_a_setting_is_tried_by_running_its_tool_again_alone(self):
        # measure.tried: the check tool run again in the project as its integration's own run goes, that one tool alone
        # (CALLBOARD_ONLY_TOOL), the value laid over its settings (CALLBOARD_TRIAL), and what it found counted whole —
        # every finding, whatever the rules hold it as. Here a stand-in for callboard/typecheck.py, through the real
        # shared run (callboard/checks.py)
        from callboard import home, install, measure
        root = self.repo(**{"pyproject.toml": "[project]\nname = 'p'\n", "pkg__a.py": "import os\n"})
        cache, lib = tempfile.mkdtemp(dir=TMP), tempfile.mkdtemp(dir=TMP)
        with open(os.path.join(lib, "typecheck.py"), "w", encoding="utf-8") as fh:
            fh.write("import sys\n"
                     "from callboard import checks, toolsettings\n"
                     "from callboard.checks import Check, Finding, Outcome\n"
                     "rules = checks.tool_rules('typecheck')\n"
                     "effect = toolsettings.in_effect(toolsettings.run_layers(rules, checks.ROOT))\n"
                     "n = 4 if (effect.get('ruff_preview') or {}).get('value') else 1\n"
                     "def ruff():\n"
                     "    return Outcome('Ruff', '0.9.0', [Finding('Ruff', 'pkg/a.py', 1, 1, 'error', 'x', 'E1')] + [Finding('Ruff', 'pkg/a.py', 1, 1, 'warning', 'y', 'W1') for _ in range(n)])\n"
                     "def pyright():\n"
                     "    return Outcome('pyright', '1.0', None, 'pyright did not run')\n"
                     "sys.exit(checks.run([Check('Ruff', ruff), Check('pyright', pyright)], rules=rules))\n")
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": cache, "CALLBOARD_STANDARD": os.path.join(cache, "none.toml"), "CALLBOARD_GATE": "", "GITHUB_ACTIONS": "",
                                          "CALLBOARD_LOCAL": "", "CALLBOARD_PROJECT": root, "CALLBOARD_ONLY_TOOL": "", "CALLBOARD_TRIAL": ""}):
            os.environ.pop("CALLBOARD_CACHE", None)
            os.environ["CALLBOARD_CONFIG"] = install.write_defaults(root)[0]
            with mock.patch.object(home, "LIB", lib):   # (the stand-in, where the check tools are)
                self.assertEqual(measure.tried("ruff", "types", root, {"ruff_line": 79}), {"errors": 1, "findings": 2})
                self.assertEqual(measure.tried("ruff", "types", root, {"ruff_preview": True}), {"errors": 1, "findings": 5})
                self.assertIsNone(measure.tried("pyright", "types", root, {"pyright_mode": "strict"}))   # (it couldn't run: nothing to say of the setting)
            self.assertEqual(measure.read(root, "typecheck"), {})   # (a trial keeps no measure of its own)

    def test_a_tool_that_cant_run_is_a_notice_in_guest_mode_and_a_failure_otherwise(self):
        # guest mode (neither callboard.toml nor callboard.local.toml): a check tool that can't run here isn't the
        # project's failure — nothing of the project's asked for it. It's a notice that this part of the status isn't
        # known, with how to fix that. A project's file, or this computer's own, asked for it: there it fails as before
        from callboard import checks, install, policy
        from callboard.checks import Check, Outcome
        root = self.repo(**{"index.html": "<p>hi\n", "style.css": "p {}\n"})
        data, _ = install.config_for(root, guest=True)
        data["config"]["defaults"] = root
        guest = policy.Config(os.path.join(TMP, "defaults.toml"), data, local=False)
        project = policy.Config(_toml(tempfile.mkdtemp(dir=TMP), dhtml="callboard tool webcheck"), local=False)
        alone = os.path.join(tempfile.mkdtemp(dir=TMP), policy.LOCAL)
        with open(alone, "w", encoding="utf-8") as fh:
            fh.write('[integrations.dhtml]\ntitle = "DHTML"\nkind = "checks"\ncmd = "callboard tool webcheck"\n\n[dhtml.push]\n')
        local = policy.Config(alone)
        self.assertTrue(guest.defaults and not project.defaults and local.local_only and not local.defaults)

        def run(cfg, why):
            out = io.StringIO()
            with mock.patch.dict(os.environ, {"PLEXCACHE_PROGRESS": "", "CALLBOARD_PROGRESS": ""}):
                rc = checks.run([Check("Stylelint", lambda: Outcome("Stylelint", "", None, why))], stream=out, rules=cfg.rules("dhtml", policy.Context()))
            return rc, out.getvalue()

        node = "Stylelint needs Node, which isn't installed"
        rc, said = run(guest, node)
        self.assertEqual(rc, policy.INFO, said)   # (a notice: grey on the board, never red)
        self.assertIn("  information: not checked: Stylelint needs Node, which isn't installed, so this part of the project's status isn't known. "
                      "To check it: install node on this computer (macOS: brew install node), then run the checks again (Stylelint not-checked)", said)
        self.assertIn("Stylelint not checked", said.splitlines()[-1])   # (the result line says so too)
        rc, said = run(guest, "Stylelint couldn't be fetched: no network")
        self.assertEqual(rc, policy.INFO, said)
        self.assertIn("To check it: check this computer can reach the internet, then run the checks again", said)
        for cfg in (project, local):   # (a config asked for the tool: it couldn't run, and that fails)
            rc, said = run(cfg, node)
            self.assertEqual(rc, policy.BROKEN, said)
            self.assertNotIn("not checked", said)
        self.assertEqual(policy.fix_for("Go vet needs go, which isn't installed"),
                         "install go on this computer (macOS: brew install go), then run the checks again")

    def test_a_command_guest_mode_needs_and_hasnt_got_is_a_notice(self):
        # an integration's requires (node, npm, go…) missing here: in guest mode the block says it wasn't checked and how
        # to fix that (exit INFO); with a callboard.toml it fails, as it always has
        import subprocess

        from callboard import install, plan, policy
        root = self.repo(**{"index.html": "<p>hi\n", "style.css": "p {}\n"})
        data, _ = install.config_for(root, guest=True)
        data["config"]["defaults"] = root
        data["integrations"]["dhtml"]["requires"] = ["no-such-tool-here"]
        cfg = policy.Config(os.path.join(TMP, "defaults.toml"), data, local=False)
        req = {"want": "checks", "code": "local", "src": root, "root": root, "config": cfg.path, "self": "/x/callboard", "orig_args": [],
               "env": _policy_env(CALLBOARD_CONFIG=cfg.path), "tty": False, "label": "Local Copy", "commit": "", "action": "check",
               "checks_only": True, "sync": None}
        by = {sec["id"]: sec for sec in plan.build(req, cfg)[0]["sections"]}
        got = subprocess.run(["sh", "-c", by["dhtml"]["cmd"]], capture_output=True, text=True, timeout=20)
        self.assertEqual((got.returncode, got.stdout.strip()), (policy.INFO, "DHTML not checked: it needs no-such-tool-here, which isn't installed on this "
                         "computer, so this part of the project's status isn't known. To check it: check this computer can reach the internet, "
                         "then run the checks again (the tool is fetched at its pin)"))
        data["integrations"]["dhtml"]["requires"] = ["npm"]
        with mock.patch("shutil.which", lambda name, *a, **k: None if name == "npm" else "/usr/bin/" + name):
            by = {sec["id"]: sec for sec in plan.build(req, policy.Config(os.path.join(TMP, "defaults.toml"), data, local=False))[0]["sections"]}
        self.assertIn("To check it: install npm on this computer (macOS: brew install node)", by["dhtml"]["cmd"])
        data["integrations"]["dhtml"]["requires"] = ["no-such-tool-here"]
        del data["config"]["defaults"]   # (the same, as a project's own file: a failure)
        by = {sec["id"]: sec for sec in plan.build(req, policy.Config(os.path.join(TMP, "defaults.toml"), dict(data, dhtml={"push": {}}), local=False))[0]["sections"]}
        self.assertIn(f"exit {policy.BROKEN}", by["dhtml"]["cmd"])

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
        whether an integration has a rule at that gate ticked for GitHub."""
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
        self.assertEqual(gate.outputs(cfg, {}), {"enabled": "true", "gate": "push", "run": "false"})   # (nothing of the push gate ticked for GitHub)
        data["types"]["push"]["warnings"] = {"level": "warn", "github": True}   # (one rule ticked: the push gate is GitHub's too)
        self.assertEqual(gate.outputs(cfg, {}), {"enabled": "true", "gate": "push", "run": "true"})
        self.assertEqual(gate.outputs(cfg, {"GITHUB_EVENT_NAME": "pull_request"}), {"enabled": "true", "gate": "merge", "run": "true"})
        for id_ in data["integrations"]:
            data.get(id_, {}).get("release", {}).pop("github", None)
        self.assertEqual(gate.outputs(cfg, {"GITHUB_REF_TYPE": "tag"}), {"enabled": "true", "gate": "release", "run": "false"})

    @needs(command="git")
    def test_a_gate_runs_the_board_as_the_moment_holds_it(self):
        """python3 callboard/gate.py push: the integrations that have a table for the gate, as the board runs them, in the
        gate's context (its rules, its mode); the verdict the exit code — a warning passes, a failure doesn't.
        --ci: skipped when [github] says so or nothing of the gate is ticked for GitHub; else only what's ticked runs,
        each warning and failure an annotation on the run, the table in the job's summary."""
        import subprocess
        folder, git, env = self.project(unit="echo 2 tests passed", types="echo 1 warning; exit 4", build="echo 1 error; exit 1", coverage="echo covered")
        run = lambda *args, **more: subprocess.run([sys.executable, os.path.join(DEVLIB, "gate.py"), *args], cwd=folder, env=dict(env, **more),
                                                   capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        got = run("push")
        self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
        self.assertIn("Dev · push gate · Diff", got.stdout)
        self.assertIn("push gate (diff mode, push rules): FAILED: build", got.stdout)
        self.assertIn("Code Validation: CHECK ABOVE (1 warning)", got.stdout)
        self.assertNotIn("Coverage", got.stdout)   # (the starter's Coverage: a merge's and a release's, not a push's)
        got = run("push", "--ci")   # ([github] enabled = false: skipped, blocking nothing)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertIn("the push gate is skipped on GitHub (callboard.toml: [github] enabled = false)", got.stdout)
        toml = _read(os.path.join(folder, "callboard.toml"), encoding="utf-8")
        with open(os.path.join(folder, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write(toml.replace("enabled = false", "enabled = true"))
        got = run("push", "--ci")
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertIn("the push gate is skipped on GitHub (callboard.toml: no rule at the push gate is ticked for GitHub)", got.stdout)
        summary = os.path.join(folder, "summary.md")
        got = run("merge", "--ci", GITHUB_STEP_SUMMARY=summary)   # (a merge gate: the code judged as the branch it's going to; Coverage is its too)
        self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
        self.assertIn("merge gate (diff mode, merge rules): FAILED: build", got.stdout)
        self.assertIn("Coverage: PASSED (covered)", got.stdout)
        self.assertIn("::warning title=callboard merge gate: Code Validation::Code Validation warned at the merge gate", got.stdout)   # (a warning: shown on the pull request, never blocking)
        self.assertIn("::error title=callboard merge gate: Build Validation::Build Validation failed at the merge gate", got.stdout)
        self.assertEqual(_read(summary, encoding="utf-8").splitlines()[:7], ["### callboard: the merge gate", "", "| Check | Result |", "|---|---|", "| Unit Tests | passed |",
                                                                              "| Coverage | passed |", "| Code Validation | warning |"])   # (Coverage under the tests it reads)
        with open(os.path.join(folder, "callboard.toml"), "w", encoding="utf-8") as fh:   # (Build Validation's merge rules no longer GitHub's: not run there, the gate passes)
            fh.write(toml.replace("enabled = false", "enabled = true").replace("[build.merge]\ngithub = true", "[build.merge]\ngithub = false"))
        got = run("merge", "--ci")
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertIn("merge gate (diff mode, merge rules): passed (warnings: types)", got.stdout)
        self.assertNotIn("Build Validation", got.stdout)
        self.assertEqual(run("merge").returncode, 1)   # (by hand: every rule of the gate, GitHub's or not)
        git("checkout", "-q", "-b", "main")
        git("tag", "-a", "-m", "beta", "v1.0.0-beta.1")
        got = run("release")   # (a beta: the release's rules as warnings, the whole codebase)
        self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
        self.assertIn("release gate (full mode, release rules, warnings only, preview v1.0.0-beta.1): FAILED: build", got.stdout)   # (the command's own exit code: nothing callboard can cap)
        self.assertIn("Main · preview (v1.0.0-beta.1) · release gate, warnings only", got.stdout)
        got = run("deploy")
        self.assertEqual(got.returncode, 2)
        records = sorted(os.listdir(os.path.join(folder, "state", "callboard", "runs")))
        self.assertEqual(len(records), 5)   # (each run a record, like callboard's own)
        with open(os.path.join(folder, "state", "callboard", "runs", records[-1], "plan.json"), encoding="utf-8") as fh:
            plan = json.load(fh)
        self.assertEqual((plan["gate"], plan["rules"], plan["cap"], plan["diff"], plan["phase"], plan["tag"], [s["id"] for s in plan["sections"]]),
                         ("release", "release", "warn", False, "preview", "v1.0.0-beta.1", ["unit", "coverage", "types", "build"]))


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
        self.assertTrue(out.getvalue().startswith("\033[?2026h\033[13F"), out.getvalue()[:20])   # (the frame one update: begun, then back up its lines)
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

    WRAPPERS = ("typecheck.py", "buildcheck.py", "webcheck.py", "envcheck.py")   # (each check tool's section on callboard's board, run through callboard/checks.py)
    # (pinned in tools.toml for a project's own tool, which fetches it through callboard/checks.py too: Plex Cache's dev/cves.py,
    # held to that by its own tests)
    PROJECTS_OWN = ("trivy",)

    # (the board tools that aren't checks, each by its kind: a runner whose bar is its own work, drawn by the shared bar
    # (progress.Progress) and its result line said by the shared code (progress.said). Every other kind is a check)
    RUNNERS = {"tests": "a run of tests: its bar the tests", "previews": "a build: its bar the steps",
               "upkeep": "the day's look at what's new: its bar the dependencies asked about",
               "style": "the looks against the guide: its bar the looks compared, or sampled"}

    def test_every_board_tool_draws_the_standard_block(self):
        """Every tool callboard puts on the board — whatever its kind: a checks integration, My standard, the Theme Kit,
        Coverage, one in the catalogue, the starter, or found by ``callboard init`` — reports through the shared code, so
        its block is every block's: a bar with its counts and the result line under it. A check reports through
        callboard/checks.py's run (``met``: requirements, counted as they're met); a runner (RUNNERS) through the shared
        bar and result line. The list is what callboard sets up, not one typed here, so a tool added tomorrow is held to
        this the day it's added, and one that prints its own result with no bar fails here, naming itself."""
        import tomllib

        from callboard import install, standard
        found: dict[str, str] = {}   # (tool module: its kind)

        def add(cmd: object, kind: object):
            m = re.search(r"\bcallboard tool ([a-z][a-z0-9_]*)\b", str(cmd or ""))
            if m:
                found.setdefault(f"{m.group(1)}.py", str(kind or ""))
        with open(os.path.join(DEVLIB, "catalog.toml"), "rb") as fh:
            for e in tomllib.load(fh).values():
                if isinstance(e, dict):
                    add(e.get("cmd"), e.get("kind"))
        with open(os.path.join(DEVLIB, "starter.toml"), "rb") as fh:
            for i in tomllib.load(fh)["integrations"].values():
                add(i.get("cmd"), i.get("kind"))
        folder = tempfile.mkdtemp(dir=TMP)
        for rel, text in {"pyproject.toml": "[tool.mypy]\n", "a.py": "", "tests/test_a.py": "", "run.sh": "#!/bin/sh\n", ".github/workflows/ci.yml": "on: push\n",
                          "Dockerfile": "FROM scratch\n", "web/app.css": "", "web/index.html": ""}.items():
            os.makedirs(os.path.dirname(os.path.join(folder, rel)) or folder, exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        for i in install.detect(folder):
            add(i["cmd"], i["kind"])
        add(standard.CHECK["cmd"], standard.CHECK["kind"])   # (callboard brings it to my own projects: no file's)
        self.assertIn("standard.py", found)
        self.assertIn("themekit.py", found)
        for name, kind in sorted(found.items()):
            text = _read(os.path.join(DEVLIB, name), encoding="utf-8")
            if kind in self.RUNNERS:
                for call in ("Progress(", "said("):
                    self.assertTrue(call in text, f"callboard/{name} ({kind}, {self.RUNNERS[kind]}) doesn't report through the shared code ({call})")
                continue
            self.assertTrue("checks.run(" in text, f"callboard/{name} ({kind}) doesn't report through callboard/checks.py's run: its block would have no bar or counts")
            self.assertNotRegex(text, r"(?<![\w.])said\(", f"callboard/{name} ({kind}) says its own result line: checks.run says it")

    def test_every_check_tool_runs_through_the_shared_code(self):
        """Every check tool callboard sets up (a checks integration that runs ``callboard tool <name>``, in the starter or
        as ``callboard init`` finds one) is on callboard/checks.py: fetched by it at its version in tools.toml, its findings
        said and its bar drawn by it, never its own way. The list is what's set up, not a list typed here: a new check tool
        is held to this the day it's added. Each tool in tools.toml is run by one of them, and only those."""
        import tomllib

        from callboard import checks, install
        with open(os.path.join(DEVLIB, "starter.toml"), "rb") as fh:
            starter = tomllib.load(fh)
        cmds = [str(i.get("cmd") or "") for i in starter["integrations"].values() if i.get("kind") == "checks"]
        folder = tempfile.mkdtemp(dir=TMP)
        for rel, text in {"pyproject.toml": "[tool.mypy]\n", "a.py": "", "tests/test_a.py": "", "run.sh": "#!/bin/sh\n", ".github/workflows/ci.yml": "on: push\n",
                          "Dockerfile": "FROM scratch\n", "web/app.css": "", "web/index.html": ""}.items():
            os.makedirs(os.path.dirname(os.path.join(folder, rel)) or folder, exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        cmds += [i["cmd"] for i in install.detect(folder) if i["kind"] == "checks"]
        tools = {f"{m.group(1)}.py" for c in cmds if (m := re.search(r"\bcallboard tool ([a-z][a-z0-9_]*)\b", c))}
        self.assertEqual(tools, set(self.WRAPPERS), "a check tool set up that this test doesn't hold to the shared code (or one held that isn't set up)")
        used = set()
        for name in sorted(tools):
            text = _read(os.path.join(DEVLIB, name), encoding="utf-8")
            self.assertIn("from callboard import checks", text, f"callboard/{name} isn't on callboard/checks.py")
            self.assertIn("checks.run(", text, f"callboard/{name} doesn't report through checks.run")
            self.assertNotRegex(text, r'"npx"|"pip"|urlopen\(|Progress\(', f"callboard/{name} fetches or reports a tool its own way")
            used |= set(re.findall(r'checks\.(?:command|packages)\("([\w-]+)"[,)]', text))   # (packages: a tool Node loads, DHTML's)
        # (a toolchain's own tool, go vet with Go: run through checks.command as the rest are, its only difference no pin
        # in tools.toml, its version the project's toolchain — and each one is run by a check tool)
        self.assertLessEqual(set(checks.TOOLCHAIN), used, "a toolchain tool that no check tool runs")
        self.assertLessEqual((used - set(checks.TOOLCHAIN)) | set(self.PROJECTS_OWN), {k for k, t in checks.tools().items() if t.get("get") != "beside"},   # (beside: data installed with the tools that read it, not run)
                         "a check tool runs a tool tools.toml doesn't pin")
        # and the test runners callboard sets up (a tests integration that runs ``callboard tool <name>``): on the bar every
        # run of tests has (progress.Progress, tests=True), each failure told as it comes and the result line said, as
        # the shared code says them — never a runner's own last line in their place
        runners = {f"{m.group(1)}.py" for c in [str(i.get("cmd") or "") for i in starter["integrations"].values() if i.get("kind") == "tests"]
                   + [i["cmd"] for i in install.detect(folder) if i["kind"] == "tests"] if (m := re.search(r"\bcallboard tool ([a-z][a-z0-9_]*)\b", c))}
        self.assertEqual(runners, {"unittests.py"})
        for name in sorted(runners):   # (and the tools it measures each language's coverage with: fetched the shared way)
            used |= set(re.findall(r'checks\.(?:command|version)\("([\w-]+)"[,)]', _read(os.path.join(DEVLIB, name), encoding="utf-8")))
        self.assertEqual((used - set(checks.TOOLCHAIN)) | set(self.PROJECTS_OWN), {k for k, t in checks.tools().items() if t.get("get") != "beside"},
                         "every tool in tools.toml is run by a check tool or the test runner, and only those")
        for name in sorted(runners):
            text = _read(os.path.join(DEVLIB, name), encoding="utf-8")
            self.assertIn("from callboard.progress import", text, name)
            for call in ("tests=True", "tell(", "said(", "tested(", "result(", "detail("):
                self.assertIn(call, text, f"callboard/{name} doesn't report a run of tests through the shared code ({call})")
        # each tool's options (a checks setting with its tool): a tool that's set up, which reads the option through the
        # shared code (checks.ticked), and a toggle — a check a project ticks on, off when it isn't set
        from callboard import standards
        held = standards.catalog()
        for opt, s in checks.SCHEMA.settings.items():
            if s.tool and opt in held:   # (a standard: not a tool but a toggle of the PEPs the code's held to, read the shared way, and checked by a tool)
                self.assertEqual(s.kind, "toggle", opt)
                self.assertIn("for k in standards.catalog() if checks.ticked(rules, k)", _read(os.path.join(DEVLIB, f"{s.tool}.py"), encoding="utf-8"), opt)
                self.assertTrue(bool(held[opt].get("ruff")) != bool(held[opt].get("check")), f"{opt}: held by Ruff's rules or by a check, one of them")
                continue
            if s.of:   # (an outside tool's own setting: read layer by layer, and laid over the tool's config for its run — callboard/toolsettings.py)
                from callboard import toolsettings
                self.assertEqual(toolsettings.BY_NAME[toolsettings.DROPS.get(opt, opt)][0], s.of, opt)
                self.assertEqual(s.tool, toolsettings.RUNNER[s.of], opt)
                tool = _read(os.path.join(DEVLIB, f"{s.tool}.py"), encoding="utf-8")
                name = toolsettings.DROPS.get(opt, opt)   # (a skips list's take-aways: read with the list they're taken from)
                flagged = f'toolsettings.flags("{s.of}", tool_layers)' in tool or ("toolsettings.flags(t, tool_layers) for t in LINTERS" in tool and f'LAID.get("{s.of}", [])' in tool)
                # (a file of the run's own, where the tool's flags could only add to its file: made by the shared code, handed over, taken away)
                filed = s.of in toolsettings.LAID_FILE and (f'toolsettings.laid_file(ROOT, t, tool_layers) for t in (*(["{s.of}"]' in tool or "toolsettings.laid_file(ROOT, t, tool_layers) for t in" in tool
                                                             or ("toolsettings.laid_file(ROOT, t, tool_layers)" in tool and "for t in LINTERS" in tool))
                ways = [flagged if toolsettings.BY_NAME[name][1].get("flag") or toolsettings.BY_NAME[name][1].get("flag_off") else False, filed,
                        f'effect.get("{name}")' in tool and "effect = toolsettings.in_effect(tool_layers)" in tool, f'toolsettings.in_effect(tool_layers).get("{name}")' in tool,
                        s.of in toolsettings.PACKAGE_KEY and "toolsettings.settings(k, package.get(k), tool_layers)" in tool, f'toolsettings.overrides("{s.of}", tool_layers)' in tool]
                self.assertTrue(any(ways), f"{opt}: {s.tool}.py doesn't read it through callboard/toolsettings.py's layers")
                continue
            if s.tool and s.kind in ("text", "list"):   # (a tool's own setting that isn't a tick box: where DHTML's files are — read through the shared code too)
                self.assertIn(f"{s.tool}.py", tools, opt)
                self.assertIn(f'checks.{"listed" if s.kind == "list" else "setting"}(rules, "{opt}")', _read(os.path.join(DEVLIB, f"{s.tool}.py"), encoding="utf-8"), opt)
                continue
            if s.tool:
                self.assertIn(f"{s.tool}.py", tools, opt)
                self.assertEqual(s.kind, "toggle", opt)
                self.assertIn(f'checks.ticked(rules, "{opt}")', _read(os.path.join(DEVLIB, f"{s.tool}.py"), encoding="utf-8"), opt)
                if opt in checks.TOOLCHAIN:   # (the one exemption: a toolchain's tool has no pin, only what it needs)
                    self.assertTrue(checks.TOOLCHAIN[opt]["name"] and checks.TOOLCHAIN[opt]["requires"] and checks.TOOLCHAIN[opt]["cmd"], opt)
                    self.assertNotIn(opt, checks.tools(), opt)
                else:
                    self.assertIn(opt, checks.tools(), f"{opt}: an option that runs a tool has its version in tools.toml")
        for key, tool in checks.tools().items():
            self.assertIn(tool["get"], ("npx", "pip", "release", "npm", "beside", "maven", "gem", "luarocks"), key)   # (beside: with other tools, the browser data; maven: the build tool's)
            self.assertTrue(tool.get("name") and tool.get("version") and tool.get("upstream"), key)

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

    def test_a_tool_written_in_python_runs_as_its_venvs_module(self):
        """A pip tool written in Python (``module``: mypy) runs as its venv's python -m, never through the script pip wrote,
        which names the scratch folder the venv was built in before it was moved into place; a native one (Ruff) as its binary."""
        from callboard import checks
        cache = tempfile.mkdtemp(dir=TMP)
        for path in ("m-1.0/bin/python", "r-2.0/bin/ruff"):
            os.makedirs(os.path.dirname(os.path.join(cache, path)), exist_ok=True)
            open(os.path.join(cache, path), "w").close()   # (there: no install needed)
        table = {"m": {"name": "M", "version": "1.0", "get": "pip", "package": "m", "module": "m"},
                 "r": {"name": "R", "version": "2.0", "get": "pip", "package": "ruff"}}
        with mock.patch.object(checks, "CACHE", cache), mock.patch.object(checks, "tools", lambda: table):
            self.assertEqual(checks.command("m"), ([os.path.join(cache, "m-1.0", "bin", "python"), "-m", "m"], ""))
            self.assertEqual(checks.command("r"), ([os.path.join(cache, "r-2.0", "bin", "ruff")], ""))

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

    def test_the_bar_fills_as_each_tool_reads_not_only_once_the_slowest_ends(self):
        """Tools at once over the same files: the count is still the files every tool is done with, but the bar fills by
        the work done — each tool's share of what it reads, as it says it's done with a file (checks.seen) or a step of
        its own (checks.part), and all of it once it ends — so a block moves while its slowest tool is at work."""
        from callboard import checks
        from callboard.checks import Check, Outcome
        go, said = threading.Event(), threading.Event()

        def reader():   # (says each file as it reads it, then waits)
            checks.seen("x.py")
            time.sleep(0.25)   # (past the bar's few-times-a-second: each mark sent)
            checks.seen("y.py")
            said.set()
            go.wait(10)
            return Outcome("B", "2.0", [])

        def stepper():
            checks.part(1, 4)
            time.sleep(0.25)
            go.wait(10)
            return Outcome("C", "1.0", [])
        a = Check("A", lambda: Outcome("A", "1.0", []), lambda: ["x.py", "y.py"])
        b = Check("B", reader, lambda: ["x.py", "y.py", "z.py", "w.py"])
        sent = []
        with mock.patch.dict(os.environ, {"CALLBOARD_PROGRESS": "feed"}), \
                mock.patch("callboard.progress.Progress._feed", lambda self: sent.append((self.done, self.total, self.share))):
            threading.Timer(1.0, go.set).start()
            self.assertEqual(checks.run([a, b], stream=io.StringIO()), 0)
        self.assertIn((2, 4, 4 / 6), sent)   # (A ended, B read x.py and y.py: those two counted; 4 of 6 file reads done)
        self.assertTrue(any(d < t and s and d / t < s < 1 for d, t, s in sent))   # (the bar further on than the count)
        self.assertEqual(sent[-1][:2], (4, 4))
        sent.clear()
        go.clear()
        with mock.patch.dict(os.environ, {"CALLBOARD_PROGRESS": "feed"}), \
                mock.patch("callboard.progress.Progress._feed", lambda self: sent.append((self.done, self.total, self.share))):
            threading.Timer(1.0, go.set).start()
            self.assertEqual(checks.run([Check("A", lambda: Outcome("A", "1.0", [])), Check("C", stepper)], stream=io.StringIO()), 0)
        self.assertIn((1, 2, (1 + 0.25) / 2), sent)   # (checks counted: A done, C a quarter through its own steps)
        self.assertEqual(sent[-1][:2], (2, 2))

    def test_a_tool_opens_its_bar_before_its_checks_and_a_commands_progress_moves_it(self):
        """checks.getting_ready: a check tool's bar at once on the board (its steps before its checks: the board sweeps
        while there's no count), the checks carrying on on it; and a command's progress records on stderr (checks.streamed:
        Ghostlight's steps, callboard/webcheck.js's files) moving the bar while it runs, the rest of its stderr kept."""
        from callboard import checks
        from callboard.progress import FEED, record
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"CALLBOARD_PROGRESS": "feed"}), mock.patch("sys.stdout", out):
            checks.getting_ready("audit", "reading the audits")
            got = checks.streamed([sys.executable, "-c", "import sys, json\n"
                                   f"sys.stderr.write({FEED!r} + json.dumps({{'step': 'placing each audit', 'done': 1, 'of': 3}}) + '\\n')\n"
                                   "sys.stderr.write('a warning\\n'); print('{}')"], 30, bar="audit")
        recs = [r for r in (record(x) for x in out.getvalue().split("\n")) if r]
        self.assertEqual([(r["bar"], r["label"], r["done"], r["total"]) for r in recs],
                         [("audit", "reading the audits", 0, 0), ("audit", "placing each audit", 1, 3)])
        self.assertEqual((got.returncode, got.stdout.strip(), got.stderr), (0, "{}", "a warning\n"))   # (the record not kept as an error)
        with mock.patch.dict(os.environ, {"CALLBOARD_PROGRESS": ""}), mock.patch("sys.stdout", io.StringIO()) as quiet:
            checks.getting_ready("x", "anything")
        self.assertEqual(quiet.getvalue(), "")   # (off the board: nothing)
        with self.assertRaises(subprocess.TimeoutExpired):
            checks.streamed([sys.executable, "-c", "import time; time.sleep(30)"], 0.5)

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

    def test_with_no_bar_the_shares_are_information(self):
        # a project that sets no bar of its own is never held to one: the shares told, nothing failed or warned
        from callboard import coverage
        files = [self.file({1, 2, 3, 4}, {1, 2}, fresh={3, 4})]
        got = coverage.shares(files)
        self.assertEqual((got.findings, got.facts), ([], ["every line 50.0%", "settled 100.0%", "no bar set"]))
        with mock.patch.object(coverage.policy, "changed_lines", return_value={"plexcache/m.py": {3, 4}}):
            got = coverage.changed_check(files, "main", None)
        self.assertEqual([f.level for f in got.findings or []], ["info"])
        self.assertEqual(got.facts, ["changed 0.0% (of 2 lines since main)"])

    def test_edits_are_held_to_what_the_unedited_code_reached(self):
        # with no bar of the project's own, the code before the edits is the bar: every line's share, and each file's
        # (a new file: the unedited code's lowest), a warning under either
        from callboard import coverage
        before = {"every_line": 80.0, "files": {"plexcache/m.py": 75.0, "plexcache/b.py": 90.0}}
        kept = [self.file({1, 2, 3, 4}, {1, 2, 3}), coverage.File("plexcache/b.py", set(range(10)), set(range(9)))]
        same = (coverage.unedited_every_line(kept, "abcdef123", {**before, "every_line": 85.7}), coverage.unedited_each_file(kept, "abcdef123", before))
        self.assertEqual([(o.findings, o.facts) for o in same], [([], ["every line 85.7% → 85.7% (before: abcdef1)"]), ([], ["lowest file 75.0% → 75.0%"])])
        # two checks, each its own rule and level: every line's share, and each file's
        edited = [self.file({1, 2, 3, 4}, {1, 2}), coverage.File("plexcache/new.py", {1, 2}, {1})]
        lines, each = coverage.unedited_every_line(edited, "abcdef123", before, "warn"), coverage.unedited_each_file(edited, "abcdef123", before, "fail")
        self.assertEqual([(f.path, f.line, f.level, f.code, f.message) for f in lines.findings or []],
                         [("", 0, "warn", "unedited_every_line", "every line 50.0%: the unedited code's was 80.0%")])
        self.assertEqual([(f.path, f.line, f.level, f.code, f.message) for f in each.findings or []], [
            ("plexcache/m.py", 3, "fail", "unedited_each_file", "50.0% of its lines run: it had 75.0% (not run: 3-4)"),
            ("plexcache/new.py", 2, "fail", "unedited_each_file", "50.0% of its lines run: the unedited code's lowest file had 75.0% (not run: 2)")])
        self.assertEqual((lines.facts, each.facts), (["every line 80.0% → 50.0% (before: abcdef1)"], ["lowest file 75.0% → 50.0%", "2 files under their own"]))

    def test_the_unedited_code_is_kept_once_and_found_from_the_edits(self):
        import subprocess

        from callboard import coverage
        root = os.path.realpath(tempfile.mkdtemp(dir=TMP))

        def git(*args):
            return subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@x", *args], check=True, capture_output=True, text=True).stdout.strip()
        git("init", "-q", "-b", "main")
        with open(os.path.join(root, "a.py"), "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        git("add", "-A")
        git("commit", "-qm", "one")
        first = git("rev-parse", "HEAD")
        files = [self.file({1, 2}, {1, 2})]
        with mock.patch.object(coverage, "ROOT", root), mock.patch.object(coverage, "UNEDITED", os.path.join(root, "..", os.path.basename(root) + "-unedited.json")):
            self.assertEqual(coverage.unedited_commit(), first)
            coverage.keep_unedited(files)
            self.assertIsNone(coverage.unedited_before())   # (this is the unedited code)
            from callboard import baseline, unedited
            with mock.patch.object(unedited, "path", return_value=coverage.UNEDITED):   # (the Baseline page says the numbers held)
                self.assertEqual(baseline.unedited_said(root), ("100.0%", "100.0%"))
            with open(os.path.join(root, "a.py"), "a", encoding="utf-8") as fh:
                fh.write("y = 2\n")
            self.assertEqual(coverage.unedited_commit(), "")
            self.assertEqual(coverage.unedited_before(), (first, mock.ANY))   # (edited: held to it)
            git("commit", "-qam", "two")   # (the edits committed and run clean: the bar doesn't move up to them)
            coverage.keep_unedited([self.file({1, 2}, {1})])
            commit, got = coverage.unedited_before() or ("", {})
            self.assertEqual((commit, got["every_line"]), (first, 100.0))
            self.assertEqual(coverage.unedited_base(""), git("rev-parse", "HEAD"))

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

    @needs(command="git")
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
        with open(os.path.join(repo, "g.py"), "w") as fh:
            fh.write("x = 1\ny = 2\n")
        self.assertEqual(coverage.blame("g.py", (repo, "")), {1: None, 2: None})   # (a file git hasn't got yet: every line fresh, never a failed blame)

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

    def test_the_unedited_codes_tests_are_on_coverages_bar(self):
        """While the unedited code's tests run (on a copy), on the board their bar is Coverage's own: what the run feeds,
        passed on with the shared code (progress.relay) under Coverage's bar; nothing else of theirs (a failure told, nor its
        count of failures: the copy's old code failing isn't Coverage failing)."""
        from callboard.progress import FEED, record, relay
        out = io.StringIO()
        fed = FEED + json.dumps({"bar": "unit", "done": 3, "total": 9, "bad": 2, "warned": 1, "tests": True, "label": "T.test_a"})
        with mock.patch.dict(os.environ, {"CALLBOARD_PROGRESS": "feed"}):
            self.assertTrue(relay(fed, "coverage", out))
            self.assertFalse(relay(FEED + json.dumps({"tell": "T.test_b failed"}), "coverage", out))
            self.assertFalse(relay("plain output", "coverage", out))
        self.assertEqual([record(x) for x in out.getvalue().rstrip("\n").split("\n")],   # (never splitlines: the board's mark is a line break to it)
                         [{"bar": "coverage", "done": 3, "total": 9, "tests": True, "label": "T.test_a"}])
        with mock.patch.dict(os.environ, {"CALLBOARD_PROGRESS": ""}):   # (off the board: nothing)
            self.assertFalse(relay(fed, "coverage", io.StringIO()))

    def test_the_board_block(self):
        from callboard import board, coverage
        folder = tempfile.mkdtemp(dir=TMP)
        out = io.StringIO()
        from callboard.progress import record
        with mock.patch.object(coverage, "SAVED", os.path.join(folder, "none.json")), contextlib.redirect_stdout(out), \
                mock.patch.dict(os.environ, _policy_env(PLEXCACHE_PROGRESS="feed")):
            self.assertEqual(coverage.main(["--callboard"]), 4)   # (nothing saved: "not measured", a warning ([coverage] not_measured), not a test to add)
        self.assertIn("Coverage not measured · no coverage saved yet: the unit tests save it as they run (callboard tool unittests): run them once",
                      out.getvalue())
        self.assertIn({"status": "not measured"}, [r for r in map(record, out.getvalue().split("\n")) if r])   # (the note beside its title)
        # (its bar from the start, as every block's, the shared one: what it's doing, then stopped once it's said why)
        bars = [r for r in map(record, out.getvalue().split("\n")) if r and r.get("bar") == "coverage"]
        self.assertEqual((bars[0]["label"], bars[0]["ticking"], bars[0]["tests"]), ("reading the coverage the tests saved", True, True), bars)
        self.assertFalse(bars[-1]["ticking"])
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


class UnitTestsToolTests(unittest.TestCase):
    """Unit Tests for a project with no runner of its own (callboard/unittests.py): its suite run with the shared bar."""

    def project(self, tests: str, failures: str = "fail", skipped: str = "") -> str:
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        os.makedirs(os.path.join(folder, "tests"))
        for rel, text in {"tests/__init__.py": "", "tests/test_x.py": tests,
                          "callboard.toml": '[integrations.unit]\ntitle = "Unit Tests"\nkind = "tests"\ncmd = "callboard tool unittests"\n\n[unit.push]\n'
                                            'failures = "' + failures + '"\n' + (f'skipped = "{skipped}"\n' if skipped else "")}.items():
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        return folder

    def run_tool(self, folder: str, feed: bool, config: str = "") -> tuple[int, list[str]]:
        import subprocess
        env = bare_env() | ({"CALLBOARD_CONFIG": config} if config else {})   # (``config``: the file it runs on, where it isn't the folder's)
        env.update({"CALLBOARD_PROGRESS": "feed"} if feed else {})
        env["XDG_CACHE_HOME"] = os.path.join(folder, "cache")   # (what a whole run keeps, its own: never the cache of the run these tests are in)
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "unittests.py")], cwd=folder, env=env, capture_output=True, text=True, timeout=120)
        return got.returncode, got.stdout.rstrip("\n").split("\n")   # (never splitlines: the board's mark, \x1e, is a line break to it)

    def test_a_suite_runs_on_the_shared_bar(self):
        """unittest's suite (no pytest in the project): on the board, the bar's records (the four counts), each failure told
        as it comes with its whole id, the result line what it ran on; by hand, the counts in words and the failure. Its
        exit code the rules': a failure held as fail is 1."""
        from callboard.progress import FEED, record
        folder = self.project("import unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n\n"
                              "    def test_b(self):\n        self.assertEqual(1, 2)\n\n    @unittest.skip('later')\n    def test_c(self):\n        pass\n")
        rc, lines = self.run_tool(folder, feed=True)
        recs = [record(x) for x in lines if x.startswith(FEED)]
        bars = [r for r in recs if r and "bar" in r]
        self.assertEqual(rc, 1, lines)
        self.assertEqual((bars[-1]["bar"], bars[-1]["tests"], bars[-1]["done"], bars[-1]["total"], bars[-1]["bad"]), ("unit", True, 3, 3, 1))
        told = [r["tell"] for r in recs if r and "tell" in r]
        self.assertEqual(len(told), 1)
        self.assertRegex(told[0], r"^(tests\.)?test_x\.T\.test_b\n", told)
        self.assertRegex([r["said"] for r in recs if r and "said" in r][-1], r"^Python \d+\.\d+")
        rc, lines = self.run_tool(folder, feed=False)
        self.assertEqual(rc, 1)
        self.assertRegex(lines[-1], r"^1 skipped · 1 passed · 1 failed · 0 warnings · 3 total · Python \d")
        self.assertTrue(any(x.endswith("test_x.T.test_b") for x in lines), lines)
        self.assertTrue(any(x.startswith("skipped: ") and x.endswith("test_c (later)") for x in lines), lines)   # (each skip named, and why)

    def test_each_skip_and_why_is_in_the_boards_issues(self):
        """On the board, each skipped test, and why, is in its Issues, at the level [unit] skipped holds it (info: a
        notice); held as off, it isn't."""
        from callboard.progress import FEED, record
        tests = "import unittest\n\nclass T(unittest.TestCase):\n    @unittest.skip('later')\n    def test_c(self):\n        pass\n"
        _, lines = self.run_tool(self.project(tests, skipped="info"), feed=True)
        found = [r["issue"] for r in (record(x) for x in lines if x.startswith(FEED)) if r and "issue" in r]
        self.assertEqual([i["level"] for i in found], ["notice"], lines)
        self.assertTrue(found[0]["text"].startswith("skipped: ") and found[0]["text"].endswith("test_c (later)"), found)
        _, lines = self.run_tool(self.project(tests, skipped="off"), feed=True)
        self.assertFalse([x for x in lines if x.startswith(FEED) and "issue" in (record(x) or {})], lines)

    def test_what_a_run_is_held_to_is_the_rules(self):
        """A failing test is never held to less than a failure: it's the baseline (what the test runner itself holds,
        callboard/baseline.py), so [unit.push] failures = "warn" still fails the run."""
        folder = self.project("import unittest\n\nclass T(unittest.TestCase):\n    def test_b(self):\n        self.fail('no')\n", failures="warn")
        rc, lines = self.run_tool(folder, feed=True)
        self.assertEqual(rc, 1, lines)

    def test_the_tests_temp_folder_is_reached_through_a_symlink(self):
        """The tests' temp folder (TMPDIR, and tempfile's) is reached through a symlink, as a Mac's is (/var is
        /private/var), on every system: a path said as given where one as it really is was meant fails everywhere. It's
        gone when the run ends."""
        folder = self.project("import os\nimport tempfile\nimport unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n"
                              "        d = tempfile.mkdtemp()\n        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tmp.txt'), 'w') as fh:\n"
                              "            fh.write(os.environ['TMPDIR'])\n"
                              "        self.assertTrue(d.startswith(os.environ['TMPDIR'] + os.sep), d)\n"
                              "        self.assertNotEqual(os.path.realpath(d), d)\n")
        rc, lines = self.run_tool(folder, feed=False)
        self.assertEqual(rc, 0, lines)
        with open(os.path.join(folder, "tmp.txt"), encoding="utf-8") as fh:
            linked = fh.read()
        self.assertFalse(os.path.exists(os.path.dirname(linked)), linked)

    def test_a_suite_that_cant_run_says_why(self):
        """Tests that won't import: exit 2 (it couldn't run), and the line says why, never a pass of nothing."""
        folder = self.project("import nothing_by_this_name\n")
        rc, lines = self.run_tool(folder, feed=False)
        self.assertEqual(rc, 1 if lines and "failed" in lines[-1] else 2, lines)   # (unittest says an import error as a failed test)
        self.assertNotIn("0 total", lines[-1])

    def test_the_suite_saves_its_coverage_for_the_coverage_block(self):
        """With a Coverage block in callboard.toml, the whole suite's run saves what of the package it ran, for the block
        after it to read (callboard/coverage.py's load); without one, or for a part of the suite, nothing unless asked."""
        import subprocess
        folder = self.project("import unittest\n\nfrom pkg import m\n\nclass T(unittest.TestCase):\n    def test_a(self):\n"
                              "        self.assertEqual(m.used(), 1)\n")
        os.makedirs(os.path.join(folder, "pkg"))
        with open(os.path.join(folder, "pkg", "m.py"), "w", encoding="utf-8") as fh:
            fh.write("def used():\n    return 1\n\n\ndef unused():\n    return 2\n")
        cache = os.path.join(folder, "cache")
        saved = os.path.join(cache, "callboard", "coverage.json")
        env = bare_env()
        env["XDG_CACHE_HOME"] = cache

        def run(*args: str) -> None:
            got = subprocess.run([sys.executable, os.path.join(DEVLIB, "unittests.py"), *args], cwd=folder, env=env,
                                 capture_output=True, text=True, timeout=120)
            self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        run()
        self.assertFalse(os.path.exists(saved))   # (no Coverage block: nothing measured)
        with open(os.path.join(folder, "callboard.toml"), "a", encoding="utf-8") as fh:
            fh.write('\n[config]\npackage = "pkg"\n\n[integrations.coverage]\ntitle = "Coverage"\nkind = "coverage"\n'
                     'cmd = "callboard tool coverage --callboard"\nafter = ["unit"]\n')
        run("tests")
        self.assertFalse(os.path.exists(saved))   # (a part of the suite: not the whole one's coverage)
        run()
        with open(saved, encoding="utf-8") as fh:
            got = json.load(fh)
        self.assertEqual((got["tests"], got["hit"]), ("passed", {os.path.join("pkg", "m.py"): [1, 2, 5]}))   # (the import ran the defs; unused's body never)
        os.remove(saved)
        run("tests", "--coverage")   # (asked: a part of the suite saves it too)
        self.assertTrue(os.path.exists(saved))

    def test_a_test_missing_what_it_needs_is_a_warning_not_a_skip(self):
        """A test skipped because something it needs isn't here (callboard/needs.py) is held to [unit] missing, a warning
        where the file doesn't say, and said with what it needs; a whole run keeps what was missing for callboard setup."""
        import subprocess
        folder = self.project("import unittest\n\nfrom callboard.needs import needs\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n\n"
                              "    @needs(package='no_such_package_here')\n    def test_b(self):\n        pass\n\n"
                              "    @unittest.skip('later')\n    def test_c(self):\n        pass\n")
        cache = os.path.join(folder, "cache")
        env = bare_env() | {"XDG_CACHE_HOME": cache}
        with open(os.path.join(folder, "callboard.toml"), encoding="utf-8") as fh:
            unset = fh.read()
        with open(os.path.join(folder, "callboard.toml"), "a", encoding="utf-8") as fh:
            fh.write('missing = "warn"\n')   # (as callboard init writes it)
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "unittests.py")], cwd=folder, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(got.returncode, 4, got.stdout + got.stderr)
        self.assertIn("1 test not run: no_such_package_here not on this computer (callboard setup puts it here)", got.stdout)
        self.assertRegex(got.stdout.rstrip().splitlines()[-1], r"^2 skipped · 1 passed · 0 failed · 0 warnings · 3 total · Python \S+ · 1 test needs no_such_package_here")   # (a skip ends as run, counted as skipped: never as passed)
        from callboard.needs import saved_name
        with open(os.path.join(cache, "callboard", "needs", saved_name(folder)), encoding="utf-8") as fh:   # (the project's own record)
            self.assertEqual(json.load(fh)["missing"], [{"what": "no_such_package_here", "kind": "package", "tests": ["T.test_b"]}])
        with open(os.path.join(folder, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write(unset)   # (not set: no config says so, and nothing in the project does — it holds nothing)
        from callboard import unittests
        held = cast(Any, types.SimpleNamespace(level=lambda k: {"failures": "fail", "missing": "warn"}.get(k, "info")))
        self.assertEqual(unittests.verdict(held, 0, 0, 0, 2), (4, "2 tests not run: missing what they need"))   # (the note beside the title)
        self.assertEqual(unittests.verdict(held, 0, 0, 0, 1)[1], "1 test not run: missing what it needs")
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "unittests.py")], cwd=folder, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)

    def test_workers_split_the_suite_by_class(self):
        """--workers (or [unit] workers): that many processes, each a share of the classes, into the one bar; every test
        run once, the coverage of all of them merged. No flag and no setting: one, the safe default."""
        import subprocess

        from callboard import testfeed, unittests
        self.assertEqual(unittests.workers(None, ["-k", "x"]), (1, ["-k", "x"]))   # (no file, no flag: one)
        self.assertEqual(unittests.workers(None, ["--workers", "3", "tests"]), (3, ["tests"]))
        self.assertEqual(unittests.workers(None, ["--workers=auto"])[0], os.cpu_count() or 1)
        self.assertEqual(unittests.workers(None, ["--workers", "lots"])[0], 1)   # (not a number: the safe default)
        with mock.patch.object(testfeed, "_SHARD", "1/2"):
            self.assertEqual(testfeed.share(["A", "A", "B", "C", "D"]), {"B", "D"})   # (each class whole, every other one)
        classes = "".join(f"class T{c}(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(m.used(), 1)\n\n    def test_b(self):\n        pass\n\n" for c in "ABC")
        folder = self.project("import unittest\n\nfrom pkg import m\n\n" + classes)
        os.makedirs(os.path.join(folder, "pkg"))
        with open(os.path.join(folder, "pkg", "m.py"), "w", encoding="utf-8") as fh:
            fh.write("def used():\n    return 1\n")
        with open(os.path.join(folder, "callboard.toml"), "a", encoding="utf-8") as fh:
            fh.write('\n[unit]\nworkers = 3\n\n[config]\npackage = "pkg"\n\n[integrations.coverage]\ntitle = "Coverage"\nkind = "coverage"\n'
                     'cmd = "callboard tool coverage --callboard"\nafter = ["unit"]\n')
        cache = os.path.join(folder, "cache")
        env = bare_env() | {"XDG_CACHE_HOME": cache}
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "unittests.py")], cwd=folder, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertRegex(got.stdout.rstrip().splitlines()[-1], r"^6 passed · 0 failed · 0 warnings · 6 total · Python \S+ \(\d+ s, 3 workers\)$")
        with open(os.path.join(cache, "callboard", "coverage.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["hit"], {os.path.join("pkg", "m.py"): [1, 2]})   # (every worker's, merged)
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "unittests.py"), "--workers", "1"], cwd=folder, env=env, capture_output=True, text=True, timeout=120)
        self.assertRegex(got.stdout.rstrip().splitlines()[-1], r"^6 passed · .* \(\d+ s\)$")   # (the flag over the file)

    @needs(package="pytest")   # (callboard needs nothing from PyPI: its tests do, pyproject.toml's dev group)
    def test_a_pytest_suite_runs_on_the_shared_bar_too(self):
        from callboard.progress import FEED, record
        folder = self.project("import warnings\n\ndef test_ok():\n    warnings.warn('careful')\n\ndef test_bad():\n    assert 1 == 2\n")
        with open(os.path.join(folder, "pyproject.toml"), "w", encoding="utf-8") as fh:
            fh.write("[tool.pytest.ini_options]\n")
        rc, lines = self.run_tool(folder, feed=True)
        recs = [record(x) for x in lines if x.startswith(FEED)]
        bars = [r for r in recs if r and "bar" in r]
        self.assertEqual((rc, bars[-1]["done"], bars[-1]["total"], bars[-1]["bad"], bars[-1]["warned"]), (1, 2, 2, 1, 1))
        self.assertTrue([r["tell"] for r in recs if r and "tell" in r][0].startswith("tests/test_x.py::test_bad\n"))
        self.assertRegex([r["said"] for r in recs if r and "said" in r][-1], r"^Python \S+ · pytest \d")


    def test_go_vet_runs_beside_the_others(self):
        """go vet ([types] govet, on where there's a go.mod): through checks.command, at the project's Go (no pin), its
        lines findings (errors, their paths from the root), on the one Code Validation bar; no Go, said, not a pass."""
        from callboard import checks, typecheck
        out = "# x\n./main.go:5:2: fmt.Printf format %d has arg s of wrong type string\nvet: ./b.go:1:1: unreachable code\nnot a finding\n"
        self.assertEqual([(f.tool, f.path, f.line, f.col, f.severity, f.message) for f in typecheck.govet_findings(out)],
                         [("go vet", "main.go", 5, 2, "error", "fmt.Printf format %d has arg s of wrong type string"), ("go vet", "b.go", 1, 1, "error", "unreachable code")])
        with mock.patch.object(shutil, "which", lambda n: None):
            self.assertEqual(checks.command("govet"), (None, "go vet needs go, which isn't installed"))
            self.assertIsNone(typecheck.govet().findings)
        with mock.patch.object(shutil, "which", lambda n: "/bin/" + n):
            self.assertEqual(checks.command("govet"), (["go", "vet"], ""))
        ran = subprocess.CompletedProcess([], 1, "", out)
        with mock.patch.object(shutil, "which", lambda n: "/bin/" + n), mock.patch.object(checks, "version", lambda k: "go1.99"), \
                mock.patch.object(checks, "call", lambda *a, **k: ran):
            got = typecheck.govet()
        self.assertEqual((got.tool, got.version, len(got.findings or [])), ("go vet", "go1.99", 2))
        broke = subprocess.CompletedProcess([], 1, "", "go: cannot find main module\n")
        with mock.patch.object(shutil, "which", lambda n: "/bin/" + n), mock.patch.object(checks, "version", lambda k: "go1.99"), \
                mock.patch.object(checks, "call", lambda *a, **k: broke):
            self.assertEqual(typecheck.govet().why, "go vet didn't run: go: cannot find main module")

    def test_each_language_runs_into_the_one_bar(self):
        """A project with Python tests and Go's (a go.mod): both runners run into the one Unit Tests bar, each test one more
        of it and a Go test's failure told with its package; [unit] go = false leaves Go's out (a toggle each, on where the
        project has tests in that language: install.test_languages)."""
        from callboard import install
        from callboard.progress import FEED, record
        folder = self.project("import unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n")
        bindir = tempfile.mkdtemp(dir=TMP)
        events = [{"Action": "run", "Package": "x", "Test": "TestOk"}, {"Action": "pass", "Package": "x", "Test": "TestOk"},
                  {"Action": "run", "Package": "x", "Test": "TestBad"},
                  {"Action": "output", "Package": "x", "Test": "TestBad", "Output": "bad_test.go:3: want 1, got 2\n"},
                  {"Action": "fail", "Package": "x", "Test": "TestBad"}, {"Action": "fail", "Package": "x"}]
        with open(os.path.join(bindir, "go"), "w", encoding="utf-8") as fh:   # (a go that says what go test -json would)
            fh.write("#!/bin/sh\nif [ \"$1\" = env ]; then echo go1.99; exit 0; fi\ncat <<'EOF'\n"
                     + "\n".join(json.dumps(e) for e in events) + "\nEOF\nexit 1\n")
        os.chmod(os.path.join(bindir, "go"), 0o755)
        for rel, text in (("go.mod", "module x\n"), ("bad_test.go", "package x\n")):   # (go test runs where there are Go tests)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        self.assertEqual({k for k, v in install.test_languages(folder).items() if v}, {"python", "go", "gomod"})
        with mock.patch.dict(os.environ, {"PATH": bindir + os.pathsep + os.environ.get("PATH", "")}):
            rc, lines = self.run_tool(folder, feed=True)
            recs = [record(x) for x in lines if x.startswith(FEED)]
            bars = [r for r in recs if r and "bar" in r]
            self.assertEqual((rc, bars[-1]["bar"], bars[-1]["done"], bars[-1]["total"], bars[-1]["bad"]), (1, "unit", 3, 3, 1), lines)
            self.assertEqual([r["tell"] for r in recs if r and "tell" in r], ["x.TestBad\nbad_test.go:3: want 1, got 2"])
            self.assertIn("go1.99", [r["said"] for r in recs if r and "said" in r][-1])
            with open(os.path.join(folder, "callboard.toml"), "a", encoding="utf-8") as fh:
                fh.write("\n[unit]\ngo = false\n")
            rc, lines = self.run_tool(folder, feed=True)
            bars = [r for r in (record(x) for x in lines if x.startswith(FEED)) if r and "bar" in r]
            self.assertEqual((rc, bars[-1]["total"], bars[-1]["bad"]), (0, 1, 0), lines)

    def test_every_ghostlight_language_with_tests_has_a_runner(self):
        """Each language Ghostlight reads tests in (its languages/*.toml with a [tests] table) has a Unit Tests runner,
        and each runner is held the same way as the rest: its [unit] toggle in the schema (on where the project has
        those tests set up: install.test_languages), its row in the catalogue, and a function that runs it."""
        from callboard import catalog, install, schemas, unittests
        langs = {"c": "c", "csharp": "dotnet", "go": "go", "java": "jvm", "javascript": "node", "kotlin": "jvm", "lua": "lua", "perl": "perl",
                 "php": "php", "python": "python", "ruby": "ruby", "rust": "rust", "shell": "shell", "swift": "swift"}
        self.assertEqual(set(langs.values()), set(install.UNIT_RUNNERS))
        unit = catalog.catalog()["unit"]
        self.assertEqual(unit["tools"], list(install.UNIT_RUNNERS))
        for key in install.UNIT_RUNNERS:
            with self.subTest(runner=key):
                s = schemas.TESTS.settings[key]
                self.assertEqual((s.kind, s.tool, s.lang), ("toggle", "unittests", key))
                self.assertIn(key, unit["runners"])
                self.assertTrue(key in ("python", "go", "node") or callable(unittests.OTHERS[key]))
        self.assertEqual(set(install.test_languages(tempfile.mkdtemp(dir=TMP))), {*install.UNIT_RUNNERS, "gomod", "swiftcode"})   # (and two linters' own: go vet's, swift-format's)

    def test_each_runners_results_are_read_as_it_gives_them(self):
        """The reports the other runners write (JUnit XML: Maven, Gradle, PHPUnit, swift test, CTest; dotnet test's TRX;
        RSpec's JSON) and what they say as they go (TAP: prove, busted, Bats; cargo test's lines): each test, passed,
        failed with why, or skipped."""
        from callboard import unittests
        folder = tempfile.mkdtemp(dir=TMP)

        def write(name: str, text: str) -> str:
            with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
                fh.write(text)
            return os.path.join(folder, name)
        self.assertEqual(unittests.junit(write("j.xml", '<testsuites><testsuite><testcase classname="a.B" name="ok"/>'
                                                        '<testcase classname="a.B" name="bad"><failure message="want 1">at B.java:3</failure></testcase>'
                                                        '<testcase classname="a.B" name="err"><error message="boom"/></testcase>'
                                                        '<testcase name="later"><skipped/></testcase></testsuite></testsuites>')),
                         [("a.B.ok", "passed", ""), ("a.B.bad", "failed", "want 1\nat B.java:3"), ("a.B.err", "failed", "boom"), ("later", "skipped", "")])
        ns = "http://microsoft.com/schemas/VisualStudio/TeamTest/2010"
        self.assertEqual(unittests.trx(write("r.trx", f'<TestRun xmlns="{ns}"><Results><UnitTestResult testName="T.Ok" outcome="Passed"/>'
                                                      '<UnitTestResult testName="T.Bad" outcome="Failed"><Output><ErrorInfo><Message>Assert.Equal() Failure</Message>'
                                                      '</ErrorInfo></Output></UnitTestResult><UnitTestResult testName="T.Skip" outcome="NotExecuted"/></Results></TestRun>')),
                         [("T.Ok", "passed", ""), ("T.Bad", "failed", "Assert.Equal() Failure"), ("T.Skip", "skipped", "")])
        self.assertEqual(unittests.rspec(write("r.json", json.dumps({"examples": [
            {"full_description": "A adds", "status": "passed"}, {"full_description": "A breaks", "status": "failed",
                                                                 "exception": {"class": "RSpec::Expectations::ExpectationNotMetError", "message": "expected 2", "backtrace": ["a_spec.rb:4"]}},
            {"full_description": "A later", "status": "pending"}]}))),
            [("A adds", "passed", ""), ("A breaks", "failed", "RSpec::Expectations::ExpectationNotMetError: expected 2\na_spec.rb:4"), ("A later", "skipped", "")])
        self.assertEqual(unittests.junit(write("broken.xml", "<testsuite")), [])

        t = unittests.Tally()
        c = unittests.Counted(t)
        tap = unittests.Tap(c, files=True)
        for line in ("t/a.t .. ", "1..4", "ok 1 - adds", "not ok 2 - breaks", "#   Failed test 'breaks'", "ok 3 # skip no net",
                     "not ok 4 - later # TODO not yet", "t/b.t .. ", "ok 1 - b one", "ok 2 - b \\# not a directive", "1..2", "ok", "All tests successful."):
            tap.line(line)
        tap.close()
        self.assertEqual((t.progress.total if t.progress else 0, c.ended, t.failed, t.skipped), (6, 6, 1, 1))
        self.assertEqual(t.failures, [{"test": "t/a.t breaks", "text": "Failed test 'breaks'"}])

        t = unittests.Tally()
        c = unittests.Counted(t)
        line, close = unittests.libtest(c)
        for s in ("running 3 tests", "test a::adds ... ok", "test a::breaks ... FAILED", "test a::later ... ignored", "", "failures:", "",
                  "---- a::breaks stdout ----", "thread 'a::breaks' panicked at src/a.rs:9:5:", "want 1", "", "failures:", "    a::breaks"):
            line(s)
        close()
        self.assertEqual((t.progress.total if t.progress else 0, c.ended, t.failed, t.skipped), (3, 3, 1, 1))
        self.assertEqual(t.failures, [{"test": "a::breaks", "text": "thread 'a::breaks' panicked at src/a.rs:9:5:\nwant 1"}])

    def test_a_runner_that_stops_outside_its_tests_is_a_failure_and_one_not_here_is_said(self):
        """A runner that fails with no failed test of its own to say why (a build that broke) is one failed test, its
        output the failure; one that passes counting nothing (rake test, make test) one passed test; a runner that isn't
        on this computer is said by name, never a pass."""
        from callboard import unittests
        t = unittests.Tally()
        c = unittests.Counted(t)
        c.settle("cargo test", 101, "error[E0425]: cannot find value `x`\n")
        self.assertEqual((t.progress.total if t.progress else 0, t.failed, t.failures[0]["test"]), (1, 1, "cargo test"))
        self.assertIn("E0425", t.failures[0]["text"])
        t = unittests.Tally()
        unittests.Counted(t).settle("rake test", 0, "")
        self.assertEqual((t.progress.done if t.progress else 0, t.failed), (1, 0))
        t = unittests.Tally()
        with mock.patch.object(shutil, "which", lambda n: None):
            self.assertIsNone(unittests.stream(t, "Rust", ["cargo", "test"]))
        self.assertEqual(t.broken, ["the Rust tests didn't run: cargo isn't installed"])

    def test_a_tap_runner_runs_into_the_one_bar(self):
        """A Perl distribution's tests (prove, TAP) run with the rest into the one Unit Tests bar: each test one more
        of it, a failure told with its file and what it said; [unit] perl = false leaves them out."""
        from callboard import install
        from callboard.progress import FEED, record
        folder = self.project("import unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n")
        os.makedirs(os.path.join(folder, "t"))
        for rel in ("Makefile.PL", "t/a.t"):
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write("")
        bindir = tempfile.mkdtemp(dir=TMP)
        with open(os.path.join(bindir, "prove"), "w", encoding="utf-8") as fh:   # (a prove that says what prove -v --merge would)
            fh.write("#!/bin/sh\ncat <<'EOF'\nt/a.t .. \n1..2\nok 1 - adds\nnot ok 2 - breaks\n#   Failed test 'breaks'\nEOF\nexit 1\n")
        os.chmod(os.path.join(bindir, "prove"), 0o755)
        self.assertTrue(install.test_languages(folder)["perl"])
        with mock.patch.dict(os.environ, {"PATH": bindir + os.pathsep + os.environ.get("PATH", "")}):
            rc, lines = self.run_tool(folder, feed=True)
            recs = [record(x) for x in lines if x.startswith(FEED)]
            bars = [r for r in recs if r and "bar" in r]
            self.assertEqual((rc, bars[-1]["bar"], bars[-1]["done"], bars[-1]["total"], bars[-1]["bad"]), (1, "unit", 3, 3, 1), lines)
            self.assertEqual([r["tell"] for r in recs if r and "tell" in r], ["t/a.t breaks\nFailed test 'breaks'"])
            self.assertIn("prove", [r["said"] for r in recs if r and "said" in r][-1])
            with open(os.path.join(folder, "callboard.toml"), "a", encoding="utf-8") as fh:
                fh.write("\n[unit]\nperl = false\n")
            rc, lines = self.run_tool(folder, feed=True)
            bars = [r for r in (record(x) for x in lines if x.startswith(FEED)) if r and "bar" in r]
            self.assertEqual((rc, bars[-1]["total"], bars[-1]["bad"]), (0, 1, 0), lines)

    def test_the_total_is_what_the_whole_run_expects(self):
        """The bar's total is the whole run's from the start, not only what's been counted: a runner still to come or
        under way counts as many tests as it had the last whole run (or as it has said, if more); one that's done, or
        has said its own total, as just what it said."""
        from callboard import unittests
        t = unittests.Tally({"python": 5, "go": 3})
        with contextlib.redirect_stdout(io.StringIO()):
            t.begin("python")
            t.grow(4)   # (its collection: 4, not the 5 it had)
            self.assertEqual(some(t.progress).total, 5 + 3)   # (not every worker's said yet: as many as it had; go's 3 to come)
            t.settle()   # (every worker's share said: its own total)
            self.assertEqual(some(t.progress).total, 4 + 3)
            t.begin("go")
            t.grow(1)
            self.assertEqual(some(t.progress).total, 4 + 3)   # (go under way: as many as it had, while it's said fewer)
            t.grow(3)
            self.assertEqual(some(t.progress).total, 4 + 4)   # (more than it had: as many as it's said)
            t.settle("go")
            self.assertEqual(some(t.progress).total, 8)
        t = unittests.Tally({"go": 10})
        with contextlib.redirect_stdout(io.StringIO()):
            t.begin("go")
            t.grow(2)
            t.settle("go")   # (fewer than last time: just what it said, once it's done)
        self.assertEqual(some(t.progress).total, 2)

    def test_each_runners_count_is_kept_for_the_next_run(self):
        """A whole run keeps each runner's count in the project's cache, what the next run expects; go test, run for the
        first time, is expected to run each func TestX(t *testing.T) it has."""
        from callboard import unittests
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        os.makedirs(os.path.join(folder, "pkg"))
        os.makedirs(os.path.join(folder, "vendor", "x"))
        for rel in ("pkg/a_test.go", "vendor/x/b_test.go"):   # (a vendored package's tests aren't the project's)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write("package a\n\nimport \"testing\"\n\nfunc TestOne(t *testing.T) {}\n\nfunc TestTwo(tt *testing.T) {\n\ttt.Run(\"x\", nil)\n}\n\n"
                         "func helper(t *testing.T) {}\n\nfunc BenchmarkX(b *testing.B) {}\n")
        with mock.patch.object(unittests, "ROOT", folder), mock.patch.object(unittests, "counts_path", lambda: os.path.join(folder, "c", "counts.json")):
            self.assertEqual(unittests.estimate_go(), 2)
            self.assertEqual(unittests.expect(["python", "go"]), {"go": 2})   # (Python's total said as its tests are found)
            unittests.keep_counts({"python": 40, "go": 5, "node": 0})
            self.assertEqual(unittests.expect(["python", "go", "node"]), {"python": 40, "go": 5})
            unittests.keep_counts({"python": 41})   # (go off this run: what it had kept)
            self.assertEqual(unittests.expect(["python", "go"]), {"python": 41, "go": 5})
        folder = self.project("import unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n")
        self.run_tool(folder, feed=True)
        found = [os.path.join(d, f) for d, _, fs in os.walk(os.path.join(folder, "cache")) for f in fs if f == "test-counts.json"]
        self.assertEqual(len(found), 1, found)
        with open(found[0], encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["counts"], {"python": 1})

    def test_no_tests_in_any_language_is_broken(self):
        """Every runner off: no tests to run, said, and exit 2, never a pass of nothing."""
        folder = self.project("")
        with open(os.path.join(folder, "callboard.toml"), "a", encoding="utf-8") as fh:
            fh.write("\n[unit]\npython = false\n")
        rc, lines = self.run_tool(folder, feed=False)
        self.assertEqual(rc, 2, lines)
        self.assertIn("No tests to run", "\n".join(lines))

    def test_no_tests_in_a_guest_project_is_a_warning(self):
        """Guest mode (no callboard.toml: callboard runs on the defaults it found): a project with no tests is the guest's
        own codebase, respected as it is. It's said as a warning (exit 4, in the board's Issues), never a failure."""
        from callboard import install, policy
        from callboard.progress import FEED, record
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        with open(os.path.join(folder, "App.swift"), "w", encoding="utf-8") as fh:   # (code, and no tests of any kind)
            fh.write("let x = 1\n")
        data, _ = install.config_for(folder, guest=True)
        data["config"]["defaults"] = folder
        data.setdefault("integrations", {}).setdefault("unit", {"title": "Unit Tests", "kind": "tests", "cmd": "callboard tool unittests"})
        defaults = os.path.join(tempfile.mkdtemp(dir=TMP), policy.FILE)
        with open(defaults, "w", encoding="utf-8") as fh:
            fh.write(policy.dumps(data))
        rc, lines = self.run_tool(folder, feed=True, config=defaults)
        self.assertEqual(rc, policy.WARN, lines)
        recs = [record(x) for x in lines if x.startswith(FEED)]
        self.assertIn({"level": "warning", "text": "no tests to run: none set up here. This project has no callboard.toml, so that's a warning, "
                                                   "not a failure", "fix": ""}, [r["issue"] for r in recs if r and "issue" in r])
        self.assertIn({"status": "no tests"}, recs)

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

    def test_mypys_findings_as_every_check_says_them(self):
        """mypy (an option of Python Validation's): its JSON lines as findings — its columns from 0 said from 1, a hint
        beside the message, a note as information; the files it reads its settings' ``files``, else the project's."""
        from callboard import checks, typecheck
        out = "\n".join(json.dumps(d) for d in (
            {"file": "pkg/a.py", "line": 2, "column": 11, "message": "Incompatible return value type", "hint": None, "code": "return-value", "severity": "error"},
            {"file": "pkg/a.py", "line": 5, "column": 0, "message": "Cannot find module \"x\"", "hint": "See https://mypy.readthedocs.io/", "code": "import-not-found", "severity": "error"},
            {"file": "pkg/a.py", "line": 4, "column": 12, "message": "Revealed type", "hint": None, "code": "misc", "severity": "note"})) + "\nnot json\n"
        self.assertEqual([checks.say(x) for x in typecheck.mypy_findings(out)],
                         ["  pkg/a.py:2:12 - error: Incompatible return value type (mypy return-value)",
                          '  pkg/a.py:5:1 - error: Cannot find module "x" (See https://mypy.readthedocs.io/) (mypy import-not-found)',
                          "  pkg/a.py:4:13 - information: Revealed type (mypy misc)"])
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        for rel in ("pkg/a.py", "tests/test_a.py"):
            os.makedirs(os.path.join(folder, os.path.dirname(rel)), exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write("x = 1\n")
        with mock.patch.object(typecheck, "ROOT", folder), mock.patch.object(checks, "ROOT", folder):
            self.assertEqual((typecheck.mypy_targets(), sorted(typecheck.mypy_files())), ([], ["pkg/a.py", "tests/test_a.py"]))
            with open(os.path.join(folder, "pyproject.toml"), "w", encoding="utf-8") as fh:
                fh.write('[tool.mypy]\nfiles = ["pkg"]\n')
            self.assertEqual((typecheck.mypy_targets(), typecheck.mypy_files()), (["pkg"], ["pkg/a.py"]))
            with open(os.path.join(folder, "mypy.ini"), "w", encoding="utf-8") as fh:   # (mypy.ini first, as mypy reads it)
                fh.write("[mypy]\nfiles = tests, pkg\n")
            self.assertEqual(typecheck.mypy_targets(), ["tests", "pkg"])

    def test_mypy_runs_only_where_its_ticked(self):
        """Python Validation runs mypy beside pyright and Ruff only where [types] mypy is on: through checks.run, its bar and
        result line the shared ones ("· 1 mypy error"); and a project whose own tools.toml has no mypy is told so, not crashed."""
        from callboard import checks, typecheck
        from callboard.checks import Outcome
        def clean() -> Outcome:
            return Outcome("x", "1.0", [])
        ran = []
        def go(ticked):
            ran.clear()
            out = io.StringIO()
            with mock.patch.object(typecheck, "pyright", clean), mock.patch.object(typecheck, "ruff", lambda fix, extra=None: clean()), \
                    mock.patch.object(typecheck, "mypy", lambda: ran.append("mypy") or Outcome("mypy", "2.4.1", [checks.Finding("mypy", "a.py", 1, 1, "error", "m", "misc")])), \
                    mock.patch.object(checks, "tool_rules", lambda tool: "rules"), mock.patch.object(checks, "ticked", lambda r, o: o in ("pyright", "ruff") or (o == "mypy" and ticked)), \
                    mock.patch.object(checks, "levels", lambda integration="", rules=None: None), mock.patch.object(sys, "argv", ["typecheck"]), \
                    mock.patch.object(sys, "stdout", out), mock.patch.dict(os.environ, {"PLEXCACHE_PROGRESS": "", "CALLBOARD_PROGRESS": ""}):
                rc = typecheck.main()
            return rc, ran[:], out.getvalue().splitlines()[-1]
        self.assertEqual(go(False), (0, [], "0 x findings · 0 x findings"))
        self.assertEqual(go(True), (1, ["mypy"], "0 x findings · 0 x findings · 1 mypy finding"))
        with mock.patch.object(checks, "tools", lambda: {}):
            got = typecheck.mypy()
        self.assertIsNone(got.findings)
        self.assertIn("mypy has no version in", got.why)

    def test_pyright_checks_against_the_projects_python(self):
        """pyright is told the project's Python (the one running Python Validation: its .venv's on the board), as mypy is,
        so the packages the code imports are found; unless the project's own settings name a venv or pythonPath."""
        from callboard import checks, typecheck
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        ran = []
        def json_out(cmd, **kw):
            ran.append(cmd)
            return {"generalDiagnostics": [], "version": "1.0"}, mock.Mock(returncode=0)
        with mock.patch.object(typecheck, "ROOT", folder), mock.patch.object(checks, "command", lambda key: (["pyright"], "")), \
                mock.patch.object(checks, "version", lambda key: "1.0"), mock.patch.object(checks, "json_out", json_out):
            typecheck.pyright()
            with open(os.path.join(folder, "pyrightconfig.json"), "w", encoding="utf-8") as fh:
                fh.write('{\n  // its own\n  "venv": ".venv", "venvPath": "."\n}\n')
            typecheck.pyright()
        self.assertEqual(ran[0][-2:], ["--pythonpath", sys.executable])
        self.assertNotIn("--pythonpath", ran[1])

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


class WebCheckTests(unittest.TestCase):
    """DHTML (callboard/webcheck.py, callboard/webcheck.js): the web's files found, the project's own settings and
    install read, each tool's findings said through the check tools' shared code."""

    def project(self, **files: str) -> str:
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        for rel, text in files.items():
            rel = rel.replace("__", "/")
            os.makedirs(os.path.dirname(os.path.join(folder, rel)) or folder, exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        return folder

    def test_the_webs_files_are_the_pages_and_the_scripts_beside_them(self):
        """With no folders named: every .css and .html the project has, and the scripts in a folder that holds one (a
        script elsewhere is Node's or a tool's, not a browser's); never a minified copy. With folders: theirs alone."""
        from callboard import checks, webcheck
        folder = self.project(**{"web__app.css": "", "web__app.js": "", "web__index.html": "", "web__lib.min.js": "", "tools__build.js": "",
                                 "docs__guide.html": "", "docs__more__x.js": ""})
        with mock.patch.object(webcheck, "ROOT", folder), mock.patch.object(checks, "ROOT", folder):
            self.assertEqual(webcheck.web_files([]), ["docs/guide.html", "web/app.css", "web/app.js", "web/index.html"])
            self.assertEqual(webcheck.web_files(["web/"]), ["web/app.css", "web/app.js", "web/index.html"])
            self.assertEqual(webcheck.web_files(["tools"]), ["tools/build.js"])

    def test_the_projects_package_json_is_its_settings_and_its_own_install(self):
        """The package.json the checks read: [dhtml] package's folder, else the root's, else dev's. Its browserslist is the
        targets (the key CALLBOARD_WEB_TARGETS names in its place; Browserslist's defaults with none). A tool it names is
        the project's own install — said with what to run when it isn't installed — and one it doesn't is callboard's pin."""
        from callboard import checks, webcheck
        folder = self.project(**{"dev__package.json": json.dumps({"browserslist": ["last 5 years"], "futureBrowserslist": ["last 4 years"],
                                                                  "devDependencies": {"stylelint": "18.0.0"}}),
                                 "dev__jsconfig.json": "{}"})
        with mock.patch.object(webcheck, "ROOT", folder), mock.patch.object(checks, "ROOT", folder):
            self.assertEqual(webcheck.package_folder(None), "dev")
            package = webcheck.package_json("dev")
            self.assertEqual(webcheck.targets(package), ["last 5 years"])
            with mock.patch.dict(os.environ, {"CALLBOARD_WEB_TARGETS": "futureBrowserslist"}):
                self.assertEqual(webcheck.targets(package), ["last 4 years"])
            self.assertEqual((webcheck.targets({}), webcheck.targets({"browserslist": "defaults"})), (["defaults"], ["defaults"]))
            self.assertEqual(webcheck.tsconfig("dev"), os.path.join(folder, "dev", "jsconfig.json"))
            pinned = mock.Mock(return_value=("/cache/eslint", ""))
            self.assertEqual(webcheck.own_install("stylelint", package, "dev", pinned), (None, "stylelint isn't installed: npm ci --prefix dev"))
            os.makedirs(os.path.join(folder, "dev", "node_modules", "stylelint"))
            with open(os.path.join(folder, "dev", "node_modules", "stylelint", "package.json"), "w", encoding="utf-8") as fh:
                fh.write("{}")
            self.assertEqual(webcheck.own_install("stylelint", package, "dev", pinned), (os.path.join(folder, "dev"), ""))
            pinned.assert_not_called()
            self.assertEqual(webcheck.own_install("eslint", package, "dev", pinned), ("/cache/eslint", ""))   # (not the project's: callboard's pin)
            with open(os.path.join(folder, "package.json"), "w", encoding="utf-8") as fh:
                fh.write("{}")
            self.assertEqual(webcheck.package_folder(None), ".")   # (the root's own first)
        self.assertEqual(webcheck.package_json(""), {})

    def test_findings_are_said_as_every_check_says_them(self):
        """What callboard/webcheck.js prints, as findings: a file's by its line, one with no file (a page as the app draws
        it, an accessibility finding) by its message; a severity it doesn't know is an error."""
        from callboard import checks, webcheck
        got = webcheck.findings("Stylelint", [
            {"path": "web/app.css", "line": 2, "col": 6, "severity": "error", "message": "Unexpected vendor-prefixed property", "code": "property-no-vendor-prefix"},
            {"path": "", "line": 0, "col": 0, "severity": "warning", "message": "drawn/health.html:3:1: <dialog> isn't in Safari 15.2", "code": "web-compat/compat"},
            {"path": "web/a.css", "line": 1, "col": 1, "severity": "odd", "message": "m", "code": ""}, "not a finding"])
        self.assertEqual([checks.say(f) for f in got],
                         ["  web/app.css:2:6 - error: Unexpected vendor-prefixed property (Stylelint property-no-vendor-prefix)",
                          "  warning: drawn/health.html:3:1: <dialog> isn't in Safari 15.2 (Stylelint web-compat/compat)",
                          "  web/a.css:1:1 - error: m (Stylelint)"])

    def test_the_plan_is_the_projects_command(self):
        """[dhtml] plan: the project's command, run in the project with the folder to make its files in, its JSON read; one
        that stops, or prints something else, is said (and the run says it as a check that couldn't run)."""
        from callboard import webcheck
        folder = self.project(**{"plan.py": "import json, os\nprint(json.dumps({'files': [{'path': os.environ['CALLBOARD_WEB_OUT'] + '/x.html', 'as': 'drawn/x.html'}]}))\n",
                                 "bad.py": "print('hello')\n", "stops.py": "import sys\nsys.exit('no pages today')\n"})
        with mock.patch.object(webcheck, "ROOT", folder):
            self.assertEqual(webcheck.planned(f"{sys.executable} plan.py", "/out"), ({"files": [{"path": "/out/x.html", "as": "drawn/x.html"}]}, ""))
            self.assertEqual(webcheck.planned(f"{sys.executable} bad.py", "/out"), ({}, f"the plan ({sys.executable} bad.py) didn't print JSON"))
            self.assertEqual(webcheck.planned(f"{sys.executable} stops.py", "/out"), ({}, f"the plan ({sys.executable} stops.py) stopped: no pages today"))
            self.assertIn("couldn't run", webcheck.planned("no-such-command-here", "/out")[1])

    def test_a_tool_that_cant_run_says_why(self):
        """No Node, a tool not installed, a run that prints no JSON or says an error: each an outcome that couldn't say
        (never a pass), by the tool's name."""
        from callboard import checks, webcheck
        job = {"package": {}, "folder": "", "scratch": tempfile.mkdtemp(dir=TMP), "files": []}
        with mock.patch.object(webcheck.shutil, "which", return_value=None):
            got = webcheck.tool_run("eslint", job, lambda: ("/cache", ""))
        self.assertEqual((got.findings, got.why), (None, "ESLint needs Node, which isn't installed"))
        with mock.patch.object(webcheck.shutil, "which", return_value="/usr/bin/node"):
            got = webcheck.tool_run("eslint", job, lambda: (None, "ESLint 10.15.0 couldn't be installed: no network"))
            self.assertEqual((got.findings, got.why), (None, "ESLint 10.15.0 couldn't be installed: no network"))
            run = mock.Mock(stdout="", stderr="boom", returncode=2)
            with mock.patch.object(checks, "json_out", return_value=(None, run)):
                got = webcheck.tool_run("eslint", job, lambda: ("/cache", ""))
            self.assertEqual((got.findings, got.why), (None, "ESLint didn't run: boom"))
            with mock.patch.object(checks, "json_out", return_value=({"error": "eslint isn't installed in /cache"}, run)):
                got = webcheck.tool_run("eslint", job, lambda: ("/cache", ""))
            self.assertEqual((got.findings, got.why), (None, "ESLint didn't run: eslint isn't installed in /cache"))
            with mock.patch.object(checks, "json_out", return_value=({"version": "10.15.0", "findings": []}, run)) as ran:
                got = webcheck.tool_run("eslint", job, lambda: ("/cache", ""))
            self.assertEqual((got.findings, got.version), ([], "10.15.0"))
            sent = json.loads(_read(ran.call_args[0][0][3], encoding="utf-8"))   # (the job Node reads: where the packages are, never this tool's own keys)
            self.assertEqual((sent["packages"], sorted(sent)), ("/cache", ["files", "packages"]))

    def test_browsers_are_said_as_years_back_and_measured_where_none_is_named(self):
        """The plain way to name the target browsers: how many years back, and whether the limited browsers count — a
        list of Browserslist queries all the same. A layer may say not to check (it adds none; another layer's still
        hold). Where no config names any, a run measures how far back the code works and keeps that as the baseline:
        what the browsers lack is the measure's, never a finding."""
        from callboard import browsers
        for n in browsers.YEARS:
            for limited in (False, True):
                q = browsers.years(n, limited)
                self.assertEqual(q[0], f"last {n} years")
                got = browsers.said(q)
                self.assertEqual((got["preset"], got["years"], got["limited"]), ("years", n, limited))
        self.assertEqual(browsers.said(["last 5 years"])["preset"], "custom")   # (not the whole of it: its own words)
        self.assertEqual(browsers.said(["defaults"])["preset"], "defaults")
        cfg = types.SimpleNamespace(own={"dhtml": {"browsers": ["off"]}}, local={"dhtml": {"browsers": ["last 2 years"]}}, standard={}, local_only=False, is_mine=True)
        found = browsers.layers(cfg, "dhtml", {})
        self.assertEqual([(x["layer"], x.get("off", False)) for x in found], [("project", True), ("mine", False)])
        self.assertEqual(browsers.in_effect(found), [["last 2 years"]])   # (the layer that asks still holds)
        self.assertEqual(browsers.in_effect(found[:1]), [])   # (every layer that speaks says no: nothing checked)
        self.assertEqual(browsers.in_effect([]), [["defaults"]])
        # what a finding says the browsers lack, by each tool's words
        self.assertEqual(browsers.lacking('Unexpected browser feature "flexbox-gap" is not supported by Opera Mini all, Safari 13.1,14 (as the targets get it, line 3)'),
                         [("op_mini", "all"), ("safari", "14")])
        self.assertEqual(browsers.lacking("Promise.all() is not supported in op_mini all"), [("op_mini", "all")])
        self.assertEqual(browsers.lacking("<dialog> isn't in Firefox 97, iOS Safari 15.3 (html.elements.dialog)"), [("firefox", "97"), ("ios_saf", "15.3")])
        self.assertEqual(browsers.lacking("Unexpected var, use let or const instead"), [])
        # the measure: the most years with no browser released since lacking anything; the limited ones said apart
        year, now = 365.25 * 86400, 2_000_000_000.0
        with mock.patch.object(browsers, "worked", return_value={"dates:": {"safari 14": now - 5.5 * year, "firefox 97": now - 7 * year}}):
            got = browsers.measure(["x is not supported in safari 14", "<dialog> isn't in Firefox 97 (html.elements.dialog)", "y is not supported in op_mini all"], "/nowhere", now)
        self.assertEqual({k: got[k] for k in ("years", "held_by", "every", "limited", "findings")}, {"years": 5, "held_by": "safari", "every": False, "limited": False, "findings": 3})
        # its share is of the exact list it works in: the widest, without each version found lacking (under a year too)
        self.assertEqual(got["queries"], [*browsers.years(15, True), "not firefox <= 97", "not op_mini all", "not safari <= 14"])
        bare = browsers.measure([], "/nowhere", now)
        self.assertEqual((bare["years"], bare["held_by"], bare["limited"], bare["queries"]), (15, "", True, browsers.years(15, True)))
        with mock.patch.object(browsers, "worked", return_value={"dates:": {}}):
            got = browsers.measure(["q is not supported in firefox all"], "/nowhere", now)
        self.assertEqual((got["years"], got["held_by"], got["every"], got["queries"][-1]), (0, "firefox", True, "not firefox all"))
        with mock.patch.object(browsers, "worked", return_value={"dates:": {"chrome 150": now - 0.2 * year}}):
            self.assertEqual(browsers.measure(["z is not supported in chrome 150"], "/nowhere", now)["years"], 0)
        check, harness = _read(os.path.join(DEVLIB, "webcheck.py"), encoding="utf-8"), _read(os.path.join(DEVLIB, "webcheck.js"), encoding="utf-8")
        for said in ('browsers.years(browsers.YEARS[0], True) if measuring else targets(package)', 'found = [f for f in found if f.code not in COMPAT]', '"nocompat": (bool(found) and not said) or (unnamed and configured)',
                     # a project with a callboard.toml is held to what its configs choose: nothing is measured there
                     "measuring = unnamed and not configured", "configured = cfg is not None and not (cfg.defaults or cfg.local_only)"):
            self.assertIn(said, check)
        for said in ("for (const file of JOB.nocompat ? [] : files)", 'if (JOB.nocompat) own.extends = own.extends.filter('):
            self.assertIn(said, harness)
        page = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        for said in ('"How far back"', '"Limited browsers"', 'v === "off" ? ["off"]', '"Don\'t check"', 'h("select", {"aria-label": "How far back"', 'h("option", {value: "", selected: cur === "" ? true : null}, "Not set")', 'const holds = (e) =>', "if (!rows.length) continue;"):
            self.assertIn(said, page)
        self.assertNotIn('"Callboard defaults"', page)
        for said in ('CONFIG.has_project ? null : h("span", {}, h("i", {class: "baseline"}), "Measured")', "(web && !!got && !named && !CONFIG.has_project)"):
            self.assertIn(said, page)   # (Baseline in a project with a callboard.toml: Configured alone)
        self.assertIn("and (cfg is None or cfg.defaults or cfg.local_only) else None", _read(os.path.join(DEVLIB, "browsers.py"), encoding="utf-8"))
        # the first gate is named by what it checks: the whole code, until callboard's pre-push hook makes it what changed
        self.assertIn('hooked() && pushDiff() ? "Changed code" : "All code"', page)
        self.assertIn('mode === "baseline" ? g.id === CONFIG.gates[0].id', page)
        self.assertIn('if (folds.length === 1 && !(id in opened))', page)   # (a panel's only section opens by itself)
        # the year choices are a drop-down; a choice not saved yet is laid over the share as saved; Baseline always has its bar
        self.assertIn('const far = h("select", {"aria-label": "How far back"', page)   # (a drop-down of the years: the app's own select)
        self.assertIn('changed ? wasFill : null, bfill', page)
        self.assertIn('viewing() === "baseline" ? e.tools.filter(t => t.own)', page)   # (Baseline: the tools the project sets up itself)
        self.assertIn('  if (got.ready) box.append(h("div", {class: "bshare"}', page[page.index("function browserBase("):page.index("function browserTargets(")])

    def test_the_checks_hold_the_code_to_the_targets(self):
        """What callboard/webcheck.js holds every project to, whatever its settings: the scripts' language features checked
        against the targets too (not only the DOM's), the pages' elements and attributes against MDN's data, the CSS
        against caniuse's in what postcss-preset-env makes of it — the same list of browsers for all three."""
        tool = _read(os.path.join(DEVLIB, "webcheck.js"), encoding="utf-8")
        self.assertIn("lintAllEsApis: true", tool)
        self.assertIn("process.env.BROWSERSLIST = JOB.targets.join", tool)
        self.assertIn('"web-compat/compat": JOB.nocompat ? "off" : "error"', tool)
        self.assertIn('"plugin/no-unsupported-browser-features": [true, { ignorePartialSupport: true, ignore: graceful }]', tool)
        self.assertIn("preserve: false", tool)

    def test_the_tools_run_on_a_project(self):
        """The whole of it, where the tools are on this computer already (fetched by a run of DHTML: this test never asks
        the internet): a prefix-free stylesheet with a feature the targets lack, a script with an undefined name and a
        page with an element out of place, each found by its tool at its line and said as every check says it."""
        from callboard import checks
        needs(command="node")()
        folder = self.project(**{"callboard.toml": '[config]\nversion = 2\n\n[integrations.dhtml]\ntitle = "DHTML"\nkind = "checks"\ncmd = "callboard tool webcheck"\n\n'
                                                   '[dhtml.push]\nerrors = "fail"\nwarnings = "warn"\ninformation = "info"\n',
                                 "package.json": json.dumps({"browserslist": ["last 5 years", "not and_qq >= 1"]}),
                                 "web__a.css": ".a { color: oklch(60% 0.15 30); }\n\n@container (min-width: 400px) {\n  .c { color: red; }\n}\n",
                                 "web__a.js": "const x = 1;\nif (x === 2) { console.log(y); }\n",
                                 "web__index.html": '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>T</title></head>\n<body><ul><p>hi</p></ul></body></html>\n'})
        cache = os.path.join(checks.home.cache(folder), "tools")
        needs(tool="stylelint,eslint,htmlvalidate", cache=cache)()   # (fetched by a run of DHTML, or callboard setup)
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "webcheck.py")], cwd=folder, capture_output=True, text=True, timeout=300,
                             env={k: v for k, v in os.environ.items() if not k.startswith("CALLBOARD_")} | {"CALLBOARD_CONFIG": os.path.join(folder, "callboard.toml")})
        self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
        self.assertRegex(got.stdout, r"web/a\.css:3:1 - error: .*css-container-queries.*\(Stylelint plugin/no-unsupported-browser-features\)")
        self.assertNotIn("a.css:1", got.stdout)   # (oklch: rewritten for the targets, so the CSS can use it)
        self.assertRegex(got.stdout, r"web/a\.js:2:28 - error: 'y' is not defined\. \(ESLint no-undef\)")
        self.assertRegex(got.stdout, r"web/index\.html:3:\d+ - error: .*\(html-validate element-permitted-content\)")
        self.assertIn("1 Stylelint finding · 1 ESLint finding · 1 html-validate finding", got.stdout)


    def test_browser_targets_each_layer_adds_and_none_drops(self):
        """The target browsers (callboard/browsers.py): each layer names its own Browserslist queries (the package.json's
        browserslist, the baseline; [<id>] browsers in callboard.toml, the local file, my standard) and the targets are
        every layer's together, Browserslist's defaults where none names any. A list reads as the page's controls and
        back, and a setting graded as a union isn't held to the project's value: a layer's own list stands beside it."""
        from callboard import browsers
        cfg = types.SimpleNamespace(own={"dhtml": {"browsers": ["defaults", "not op_mini all"]}}, local={"dhtml": {"browsers": ["ie 11"]}},
                                    standard={"dhtml": {"browsers": ["last 2 years"]}}, local_only=False, is_mine=False)
        found = browsers.layers(cfg, "dhtml", {"browserslist": "> 1%"})
        self.assertEqual([(x["layer"], x["queries"]) for x in found], [("baseline", ["> 1%"]), ("project", ["defaults", "not op_mini all"]),
                                                                       ("mine", ["ie 11"]), ("standard", ["last 2 years"])])
        self.assertEqual(browsers.in_effect(found), [["> 1%"], ["defaults", "not op_mini all"], ["ie 11"], ["last 2 years"]])
        self.assertEqual(browsers.in_effect([]), [["defaults"]])
        cfg.local_only, cfg.is_mine = True, True   # (set up on this computer only, a project of mine: the file is Local's, my standard over it all the same)
        self.assertEqual([x["layer"] for x in browsers.layers(cfg, "dhtml", {})], ["mine", "standard"])
        self.assertEqual(browsers.layers(None, "dhtml", {"browserslist": ["a", "b"]}), [{"layer": "baseline", "queries": ["a", "b"]}])
        for queries, shape in ((["defaults", "not op_mini all"], {"preset": "defaults", "leave": ["op_mini"], "also": []}),
                               (["last 2 years", "Firefox ESR", "ie 11", "not ie > 0"], {"preset": "modern", "leave": ["ie"], "also": ["ie 11"]}),
                               (["chrome 100"], {"preset": "custom", "leave": [], "also": ["chrome 100"]})):
            self.assertEqual(browsers.said(queries), shape)
            self.assertEqual(browsers.written(**shape), queries)
        from callboard import policy
        self.assertEqual(policy.schema("checks").settings["browsers"].grade, "union")
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        panel = html[html.index("function browserTargets("):html.index("function toolsSec(")]
        for said in ('"Browser targets"', "got.regions.map", '"Leave out"', '"Also support"', '"Comes to"', '"Make it pass"', "bfill.style.width", "kept by "):
            self.assertIn(said, panel)
        self.assertNotIn("style:", panel)   # (the page's Content-Security-Policy: no style in markup)
        self.assertIn('"/api/browsers": data.browsers', _read(os.path.join(DEVLIB, "devui.py"), encoding="utf-8"))

    def test_browser_findings_say_what_leaving_a_browser_out_clears(self):
        """What a run found a target browser lacks (Stylelint's browser features, ESLint's compat), by feature with the
        browsers that lack it and the query that leaves each out — the page's Make it pass."""
        from callboard import browsers
        text = ('web/a.css:1:9 - error: Unexpected browser feature "css-variables" is not supported by IE 11, Opera Mini all (Stylelint plugin/no-unsupported-browser-features)\n'
                'web/b.css:2:1 - error: Unexpected browser feature "css-variables" is not supported by IE 11, Opera Mini all (Stylelint plugin/no-unsupported-browser-features)\n'
                'web/a.css:3:1 - warning: Unexpected browser feature "css-grid" is only partially supported by Safari 10,10.1 (Stylelint plugin/no-unsupported-browser-features)\n'
                "web/a.js:2:1 - error: Promise.all() is not supported in op_mini all, IE 11 (ESLint compat/compat)\n"
                "web/a.js:3:1 - error: 'y' is not defined. (ESLint no-undef)\n")
        got = browsers.misses(text)
        self.assertEqual([(g["feature"], g["count"], g["partly"], g["files"]) for g in got],
                         [("css-variables", 2, False, ["web/a.css", "web/b.css"]), ("css-grid", 1, True, ["web/a.css"]), ("Promise.all()", 1, False, ["web/a.js"])])
        self.assertEqual([(b["id"], b["query"]) for b in got[0]["browsers"]], [("ie", "not ie <= 11"), ("op_mini", "not op_mini all")])
        self.assertEqual([(b["id"], b["query"]) for b in got[1]["browsers"]], [("safari", "not safari <= 10.1")])
        self.assertEqual([(b["id"], b["query"]) for b in got[2]["browsers"]], [("op_mini", "not op_mini all"), ("ie", "not ie <= 11")])

    def test_the_browser_data_is_pinned_beside_the_tools_that_read_it(self):
        """caniuse-lite, the browser data (which browsers have a feature, how many people use each), has one pin
        (callboard/tools.toml's [caniuse]): installed beside each tool that reads it, at that version, so they agree and
        it moves with the pin like any tool's — listed with DHTML's tools, asked of npm."""
        from callboard import checks
        known = checks.tools()
        pin = known["caniuse"]
        self.assertEqual((pin["get"], pin["package"], pin["upstream"]), ("beside", "caniuse-lite", "npm"))
        for key in pin["beside"]:
            self.assertEqual(known[key]["with"]["caniuse-lite"], pin["version"], key)
        self.assertNotIn("caniuse-lite", known["typescript"].get("with") or {})
        moved = checks.beside({"a": {"get": "npm", "version": "1", "package": "a", "with": {"x": "1"}},
                               "d": {"get": "beside", "package": "data", "version": "2", "beside": ["a", "gone"]}})
        self.assertEqual(moved["a"]["with"], {"x": "1", "data": "2"})
        self.assertNotEqual(checks._npm_folder("a", moved["a"], "/c")[0], checks._npm_folder("a", {"version": "1", "package": "a", "with": {"x": "1"}}, "/c")[0])
        with open(os.path.join(DEVLIB, "catalog.toml"), "rb") as fh:
            self.assertIn("caniuse", tomllib.load(fh)["dhtml"]["tools"])
        from callboard import pins
        self.assertEqual(pins.step(pin["version"], "1.0.39999999"), "patch")   # (a newer data release: Update moves it, unasked)


class EnvironmentTests(unittest.TestCase):
    """What a test needs from this computer (callboard/needs.py), the Environment block that says what's missing
    (callboard/envcheck.py), and callboard setup, which puts it here (callboard/setup.py)."""

    def test_a_need_not_met_skips_the_test_as_missing_it(self):
        from callboard import needs as nd
        self.assertEqual(nd.missing(nd.met(package="no_such_package_here")), ("no_such_package_here", "package"))
        self.assertEqual(nd.missing("Skipped: " + nd.met(command="no-such-command-here")), ("no-such-command-here", "command"))   # (as pytest says it)
        self.assertIsNone(nd.missing("later"))   # (a skip of the test's own)
        self.assertEqual(nd.met(package="json", command="sh"), "")

        @needs(package="no_such_package_here")
        def gone():
            return "ran"
        with self.assertRaises(unittest.SkipTest):
            gone()
        self.assertEqual(needs(package="json")(lambda: "ran")(), "ran")

    def test_a_requirement_says_which_versions_it_takes(self):
        from callboard import envcheck
        for version, spec, ok in (("9.0.1", ">=9", True), ("8.4", ">=9", False), ("3.15.0", ">=3.15", True), ("3.14.2", ">=3.15", False),
                                  ("3.15.2", "==3.15.*", True), ("3.16.0", "==3.15.*", False), ("1.4.5", "~=1.4", True), ("2.0", "~=1.4", False),
                                  ("2.0", "!=2.0", False), ("1.2", ">=1,<2", True), ("2.1", ">=1,<2", False), ("5", "", True)):
            self.assertEqual(envcheck.satisfies(version, spec), ok, (version, spec))

    def project(self, pyproject: str) -> tuple[str, dict]:
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        from callboard.needs import saved_name
        cache = os.path.join(folder, "cache")
        os.makedirs(os.path.join(cache, "callboard", "needs"))
        files = {"pyproject.toml": pyproject,
                 "callboard.toml": '[config]\nversion = 2\n\n[integrations.env]\ntitle = "Environment"\nkind = "checks"\ncmd = "callboard tool envcheck"\n\n'
                                   '[integrations.web]\ntitle = "Web"\nkind = "checks"\ncmd = "true"\nrequires = ["no-such-command-here"]\n\n'
                                   '[env.push]\nerrors = "fail"\nwarnings = "warn"\ninformation = "info"\n',
                 os.path.join("cache", "callboard", "needs", saved_name(folder)): json.dumps({"missing": [{"what": "json", "kind": "package", "tests": ["T.test_here"]},
                                                                                         {"what": "no_such_package_here", "kind": "package", "tests": ["T.test_a", "T.test_b"]}]})}
        for rel, text in files.items():
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        return folder, bare_env() | {"XDG_CACHE_HOME": cache}

    def test_the_environment_block_says_what_is_missing_and_what_fixes_it(self):
        import subprocess
        folder, env = self.project('[dependency-groups]\ndev = ["no-such-dist-here>=1", {include-group = "more"}]\nmore = ["pip>=1"]\n')
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "envcheck.py")], cwd=folder, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(got.returncode, 4, got.stdout + got.stderr)
        self.assertIn("pyproject.toml:2:0 - warning: no-such-dist-here isn't installed in this Python: callboard setup installs it into a .venv of the project's", got.stdout)
        self.assertNotIn("pip isn't", got.stdout)   # (in the included group, and here)
        self.assertIn("callboard.toml:9:0 - warning: Web needs no-such-command-here, which isn't installed on this computer (Commands requires)", got.stdout)
        self.assertIn("warning: 2 tests didn't run: they need no_such_package_here (package): callboard setup installs it", got.stdout)
        self.assertNotIn("need json", got.stdout)   # (here since: the next run of the tests says so for itself)
        self.assertIn("1 of 2 development packages here · 0 of 1 command here · 1 test need missing", got.stdout)
        # a Python older than the project supports: an error, held as fail
        with open(os.path.join(folder, "pyproject.toml"), "a", encoding="utf-8") as fh:
            fh.write('\n[project]\nname = "x"\nrequires-python = ">=99"\n')
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "envcheck.py")], cwd=folder, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
        self.assertRegex(got.stdout, r"pyproject\.toml:7:0 - error: Python \S+ runs the project here .*but it supports >=99: install a Python that does, then callboard setup")

    def test_setup_says_what_it_will_put_here(self):
        """A dry run says, in plain words, each thing it would do and where it puts it, what it can't do (the person's to
        install), and what's worth knowing; nothing is changed."""
        import subprocess
        folder, env = self.project('[dependency-groups]\ndev = ["no-such-dist-here>=1"]\n')
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "setup.py"), "--dry-run"], cwd=folder, env=env | {"PATH": "/usr/bin:/bin"},
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        lines = got.stdout.splitlines()
        self.assertEqual(lines[1], "What it would do:")
        self.assertIn(f"  - make a Python environment for this project in {os.path.basename(folder)}/.venv, from ", got.stdout)
        self.assertIn("  - install these Python packages into .venv using its pip: no-such-dist-here>=1 no_such_package_here", got.stdout)   # (json: here already)
        self.assertIn("What it can't do for you (install these yourself):\n  - install no-such-command-here (Web needs it): ", got.stdout)   # (then how, here: setup.install_hint)
        self.assertIn("Worth knowing:\n  - a test needs no_such_package_here, but pyproject.toml's [dependency-groups] dev doesn't list it: add it there", got.stdout)
        self.assertFalse(os.path.exists(os.path.join(folder, ".venv")))   # (a dry run: nothing made)

    def test_setup_with_nothing_to_do_says_so_and_why(self):
        """Nothing it would do: a dry run says so (and why no .venv), exit 3 where nothing's missing, 4 where only what the
        person installs is; another project's record, in the same cache, is never read as this one's."""
        import subprocess

        from callboard.needs import saved_name
        folder, env = self.project("")
        with open(os.path.join(folder, "callboard.toml"), encoding="utf-8") as fh:
            toml = fh.read()
        with open(os.path.join(folder, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write(toml.replace('requires = ["no-such-command-here"]\n', ""))
        needs_dir = os.path.join(folder, "cache", "callboard", "needs")
        os.replace(os.path.join(needs_dir, saved_name(folder)), os.path.join(needs_dir, saved_name(folder + "-other")))   # (another project's)
        run = [sys.executable, os.path.join(DEVLIB, "setup.py"), "--dry-run"]
        got = subprocess.run(run, cwd=folder, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(got.returncode, 3, got.stdout + got.stderr)
        self.assertEqual(got.stdout.splitlines()[1:],
                         [f"Nothing for it to install here: {os.path.basename(folder)} lists no Python development packages, so it needs no .venv."])
        with open(os.path.join(folder, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write(toml)
        got = subprocess.run(run, cwd=folder, env=env | {"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=120)
        self.assertEqual(got.returncode, 4, got.stdout + got.stderr)
        self.assertIn("What it can't do for you (install these yourself):\n  - install no-such-command-here (Web needs it)", got.stdout)

    def test_setup_makes_a_broken_venv_again_with_nothing_to_install(self):
        """A .venv whose Python is gone is the Environment block's error: setup makes it again even where there are no
        packages to install."""
        import subprocess
        folder, env = self.project("")
        os.makedirs(os.path.join(folder, ".venv", "bin"))
        with open(os.path.join(folder, ".venv", "pyvenv.cfg"), "w", encoding="utf-8") as fh:
            fh.write("home = /no/such/python\n")
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "setup.py"), "--dry-run"], cwd=folder, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertIn(f"  - make {os.path.basename(folder)}/.venv again, from ", got.stdout)
        self.assertIn("(the Python it was made from is gone)", got.stdout)

    def test_setup_installs_a_missing_command_with_homebrew_on_a_mac(self):
        """A command the tests need is installed with Homebrew where it's there, on a Mac or Linux: docker as Colima, docker
        and Compose, so it runs with no app; cargo with Rust, mvn as Maven. With no Homebrew, or on another system, it's only
        said: on Linux as its package manager installs it (with sudo, the person's to run), else as Homebrew does."""
        from callboard import setup
        self.assertEqual(setup.brew_install("docker", "darwin", "/opt/homebrew/bin/brew"), ["/opt/homebrew/bin/brew", "install", "colima", "docker", "docker-compose"])
        self.assertEqual(setup.brew_install("node", "darwin", "/opt/homebrew/bin/brew"), ["/opt/homebrew/bin/brew", "install", "node"])
        self.assertEqual(setup.brew_install("cargo", "darwin", "/opt/homebrew/bin/brew"), ["/opt/homebrew/bin/brew", "install", "rust"])
        self.assertEqual(setup.brew_install("mvn", "linux", "/home/linuxbrew/.linuxbrew/bin/brew"), ["/home/linuxbrew/.linuxbrew/bin/brew", "install", "maven"])
        self.assertIsNone(setup.brew_install("docker", "darwin", ""))
        self.assertIsNone(setup.brew_install("docker", "win32", "C:/brew"))
        only = lambda name: (lambda cmd: "/usr/bin/" + cmd if cmd == name else None)
        self.assertEqual(setup.install_hint("ruby", "linux", only("apt-get")), "sudo apt-get install ruby-full")
        self.assertEqual(setup.install_hint("mvn", "linux", only("dnf")), "sudo dnf install maven")
        self.assertEqual(setup.install_hint("cargo", "linux", only("pacman")), "sudo pacman -S rust")
        self.assertEqual(setup.install_hint("cargo", "darwin", only("apt-get")), "brew install rust")
        self.assertEqual(setup.install_hint("luarocks", "linux", only("zypper")), "brew install luarocks")   # (a manager it doesn't know: Homebrew's words)

    def test_a_tool_is_here_where_npx_and_its_installer_find_it(self):
        """A tool npx runs is here where npx takes it from npm's global tree at its pin, as from npm's own cache; and what
        a tool needs first is said by the command it is: node, luarocks, Maven, and a Ruby that's not macOS's own 2.6."""
        from callboard import checks
        tool = checks.tools()["pyright"]
        root, empty = tempfile.mkdtemp(dir=TMP), tempfile.mkdtemp(dir=TMP)
        os.makedirs(os.path.join(root, "pyright"))
        for version, here in ((tool["version"], True), ("0.0.1", False)):
            with open(os.path.join(root, "pyright", "package.json"), "w", encoding="utf-8") as fh:
                json.dump({"name": "pyright", "version": version}, fh)
            with mock.patch.object(checks, "npm_global", lambda: root), mock.patch.dict(os.environ, {"npm_config_cache": empty}):
                self.assertEqual(checks.fetched("pyright", tool), here, version)
        mac_only = {"gem": "/usr/bin/gem", "ruby": "/usr/bin/ruby", "npx": "/opt/homebrew/bin/npx"}
        with mock.patch.object(checks.shutil, "which", mac_only.get), mock.patch.object(checks.sys, "platform", "darwin"), \
                mock.patch.object(checks, "RUBIES", ()):
            self.assertEqual([checks.prerequisite(k) for k in ("rubocop", "luacheck", "pmd", "pyright")], ["ruby", "luarocks", "mvn", ""])

    def test_setup_installs_what_a_tool_needs_first_and_never_asks_twice_for_what_didnt_work(self):
        """A tool the tests were missing that needs a command first (luacheck: luarocks) has that installed before it, by
        Homebrew. A step that didn't work is remembered with why: the next dry run (the board's question) doesn't offer it
        again while nothing it depends on has changed (exit 4: nothing to ask), and says it was tried and why; once
        something has (here, luarocks put on the PATH), or with --retry, it's offered again."""
        import subprocess

        from callboard.needs import saved_name
        folder, env = self.project("")
        with open(os.path.join(folder, "cache", "callboard", "needs", saved_name(folder)), "w", encoding="utf-8") as fh:
            json.dump({"missing": [{"what": "luacheck", "kind": "tool", "tests": ["T.test_lua"]}]}, fh)
        bin_ = os.path.join(folder, "bin")
        os.makedirs(bin_)
        with open(os.path.join(bin_, "brew"), "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\necho 'Error: no bottle for this here' >&2\nexit 1\n")
        os.chmod(os.path.join(bin_, "brew"), 0o755)
        env = env | {"PATH": bin_ + os.pathsep + "/usr/bin:/bin"}
        run = [sys.executable, os.path.join(DEVLIB, "setup.py")]
        if shutil.which("luarocks", path=env["PATH"]):
            self.skipTest("luarocks is installed here: nothing for luacheck to need first")
        got = subprocess.run([*run, "--dry-run"], cwd=folder, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        steps = [ln for ln in got.stdout.splitlines() if ln.startswith("  - ")]
        self.assertEqual(steps[:2], ["  - install luarocks with Homebrew (brew install luarocks): luacheck needs it",
                                     "  - install no-such-command-here with Homebrew (brew install no-such-command-here): Web needs it"])
        self.assertTrue(steps[2].startswith("  - download luacheck (the version pinned in "), steps)   # (after what it needs)
        got = subprocess.run(run, cwd=folder, env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
        self.assertIn("didn't work: brew couldn't install it: Error: no bottle for this here", got.stdout)
        self.assertIn("didn't work: luacheck needs luarocks (Lua), which isn't installed", got.stdout)
        got = subprocess.run([*run, "--dry-run"], cwd=folder, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(got.returncode, 4, got.stdout + got.stderr)   # (nothing to ask: the board says it and asks nothing)
        self.assertNotIn("What it would do:", got.stdout)
        self.assertIn("Tried before and didn't work, and nothing it needs has changed since (callboard setup --retry tries again):\n"
                      "  - install luarocks with Homebrew (brew install luarocks): luacheck needs it\n"
                      "    brew couldn't install it: Error: no bottle for this here\n", got.stdout)
        got = subprocess.run([*run, "--dry-run", "--retry"], cwd=folder, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual((got.returncode, "What it would do:" in got.stdout), (0, True), got.stdout + got.stderr)
        with open(os.path.join(bin_, "luarocks"), "w", encoding="utf-8") as fh:   # (something changed: luarocks is here now)
            fh.write("#!/bin/sh\nexit 1\n")
        os.chmod(os.path.join(bin_, "luarocks"), 0o755)
        got = subprocess.run([*run, "--dry-run"], cwd=folder, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertIn("  - download luacheck (the version pinned in ", got.stdout)
        self.assertNotIn("Tried before", got.stdout)

    def test_the_board_offers_setup_on_the_environment_block(self):
        from callboard import plan, policy
        folder, _ = self.project("")
        path = os.path.join(folder, "callboard.toml")
        req = {"want": "check", "code": "local", "src": folder, "root": folder, "config": path, "self": "/x/callboard", "orig_args": ["local"],
               "env": _policy_env(CALLBOARD_CONFIG=path), "tty": True, "label": "Local Copy", "commit": "abc", "action": "check", "sync": None}
        got, _ = plan.build(req, policy.Config(path))
        key = next(s for s in got["sections"] if s["id"] == "env")["key"]
        self.assertEqual((key["key"], key["cmd"], key["line"]), ("i", "callboard setup", "press i to install what's missing"))
        self.assertNotIn("i", got["letters"].values())   # (no page takes the board's own key)

    def test_after_a_run_on_a_terminal_it_asks_to_install(self):
        """The board done, its Environment block warned: what setup would do (its dry run), what y and N each do, then
        "Install now? [y/N]" — only where setup has something to do, and on a terminal only; a gate, CI, a hook or a pipe
        only warn."""
        from callboard import board, setup
        self.assertEqual(board.SETUP_NOTHING, (setup.NOTHING_MISSING, setup.YOURS_ONLY))
        env_block = types.SimpleNamespace(key={"key": "i", "cmd": "callboard setup", "cwd": "/p"}, cwd="/p", state="warn")
        fake = types.SimpleNamespace(sections=[env_block], stdin_tty=True, tty=True)
        quiet = {"CI": "", "GITHUB_ACTIONS": "", "CALLBOARD_GATE": "", "CALLBOARD_CACHE": tempfile.mkdtemp(dir=TMP)}   # (an N kept in a cache of the test's own)
        plan = "Setting up p (dry run: nothing changed)\nWhat it would do:\n  - install cargo with Homebrew (brew install cargo): the tests need it\n"

        def dry(rc: int, out: str) -> Any:
            return lambda *a, **k: types.SimpleNamespace(returncode=rc if k.get("capture_output") else 0, stdout=out if k.get("capture_output") else "", stderr="")
        for answer, ran in (("y", ["callboard setup --dry-run", "callboard setup"]), ("", ["callboard setup --dry-run"])):
            out = io.StringIO()
            with mock.patch.object(board.subprocess, "run", side_effect=dry(0, plan)) as run, mock.patch("builtins.input", return_value=answer) as asked, \
                    mock.patch.dict(os.environ, quiet), contextlib.redirect_stdout(out):
                board.offer_setup(cast(Any, fake))
            self.assertEqual([c.args[0][2] for c in run.call_args_list], ran)
            self.assertEqual(asked.call_args.args[0], "Install now? [y/N] ")
            said = out.getvalue()
            self.assertNotIn("Setting up p", said)
            self.assertIn("What it would do:\n  - install cargo with Homebrew (brew install cargo): the tests need it\n", said)
            self.assertIn('y: it does each thing under "What it would do", and nothing else.', said)
            self.assertIn("N: nothing changes. Tests that need these are skipped, and the Environment block keeps warning.", said)
        # said N to: the same list isn't asked about again, one line says so; something new to install asks again
        out = io.StringIO()
        with mock.patch.object(board.subprocess, "run", side_effect=dry(0, plan)), mock.patch("builtins.input") as asked, \
                mock.patch.dict(os.environ, quiet), contextlib.redirect_stdout(out):
            board.offer_setup(cast(Any, fake))
        self.assertEqual(asked.call_count, 0)
        self.assertIn("callboard setup can install 1 thing the tests need, which you said no to before", out.getvalue())
        more = plan + "  - install ruby with Homebrew (brew install ruby): rubocop needs it\n"
        with mock.patch.object(board.subprocess, "run", side_effect=dry(0, more)), mock.patch("builtins.input", return_value="") as asked, \
                mock.patch.dict(os.environ, quiet), contextlib.redirect_stdout(io.StringIO()):
            board.offer_setup(cast(Any, fake))
        self.assertEqual(asked.call_count, 1)
        self.assertEqual(board.offered("What it would do:\n  - a\n    why\n  - b\nWhat it can't do for you (install these yourself):\n  - c\n"), ["a", "b"])
        # setup has nothing it would do: what it said, and no question
        for rc, stale in ((setup.NOTHING_MISSING, True), (setup.YOURS_ONLY, False)):
            out = io.StringIO()
            with mock.patch.object(board.subprocess, "run", side_effect=dry(rc, "Setting up p\nNothing for it to install here.\n")) as run, \
                    mock.patch("builtins.input") as asked, mock.patch.dict(os.environ, quiet), contextlib.redirect_stdout(out):
                board.offer_setup(cast(Any, fake))
            self.assertEqual((run.call_count, asked.call_count), (1, 0))
            self.assertIn("Nothing for it to install here.", out.getvalue())
            self.assertEqual("the block looked before this run's tests had finished" in out.getvalue(), stale)
        for fake2, env in ((types.SimpleNamespace(sections=[env_block], stdin_tty=False, tty=True), quiet),   # (a hook, a pipe: no terminal)
                           (fake, quiet | {"CI": "true"}), (fake, quiet | {"CALLBOARD_GATE": "push"}),
                           (types.SimpleNamespace(sections=[types.SimpleNamespace(key=env_block.key, cwd="/p", state="pass")], stdin_tty=True, tty=True), quiet)):
            with mock.patch.object(board.subprocess, "run") as run, mock.patch("builtins.input") as asked, mock.patch.dict(os.environ, env):
                board.offer_setup(cast(Any, fake2))
            self.assertEqual((run.call_count, asked.call_count), (0, 0))


class StandardsTests(unittest.TestCase):
    """The standards (callboard/standards.py, standards.toml): the PEPs Code Validation holds the Python to, what a project's
    own settings say it keeps (its linters, found and run as they are), and the Standards check's findings."""

    def project(self, **files: str) -> str:
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        subprocess.run(["git", "init", "-q", "-b", "main", folder], check=True)
        for rel, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(folder, rel)) or folder, exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        return folder

    def test_every_standard_is_one_toggle_held_by_ruff_or_a_check(self):
        """Each standard has its title, PEPs, what it checks and why; it's held by Ruff's rules (real ones) or by a check
        the Standards check has, and it's a toggle of Code Validation's on where it's recommended. Each linter callboard
        runs as a project keeps it is a toggle on where it's found, pinned in tools.toml."""
        from callboard import checks, standards
        cat = standards.catalog()
        self.assertIn("pep257", cat)
        for key, st in cat.items():
            self.assertTrue(st["title"] and st["pep"] and st["about"] and st["why"], key)
            self.assertTrue(bool(st.get("ruff")) != bool(st.get("check")), key)
            if st.get("check"):
                self.assertTrue(st["check"] == "pep561" or callable(getattr(standards, st["check"], None)), key)
            s = checks.SCHEMA.settings[key]
            self.assertEqual((s.kind, s.tool, s.on), ("toggle", "typecheck", bool(st.get("on"))), key)
        self.assertEqual([k for k, st in cat.items() if st.get("on")], ["pep8", "pep257", "pep585", "pep621", "pep440", "pep508", "pep723"])
        for key in standards.LINTERS:
            s = checks.SCHEMA.settings[key]
            self.assertEqual((s.kind, s.tool, s.found), ("toggle", "typecheck", key), key)
            self.assertEqual(checks.tools()[key]["get"], "pip", key)
        self.assertEqual(set(checks.tools()["flake8"]["plugins"]), set(standards.FLAKE8_PLUGINS))

    def test_ruff_is_told_the_standards_rules_beside_the_projects_own(self):
        from callboard import standards
        bare = self.project(**{"a.py": ""})
        self.assertEqual(standards.ruff_args([], bare), [])
        self.assertEqual(standards.ruff_args(["pep8", "pep257"], bare), ["--extend-select", "E4,E7,E9,W6,D1,D419"])
        self.assertEqual(standards.ruff_args(["pep257"], bare, only=True), ["--select", "D1,D419"])
        # the layout: pep257's convention where the project names none; the annotations: ANN401 left out unless selected
        self.assertEqual(standards.ruff_args(["pep257_wording", "pep484"], bare),
                         ["--extend-select", "D2,D3,D4,ANN", "--extend-ignore", "ANN401", "--config", 'lint.pydocstyle.convention = "pep257"'])
        own = self.project(**{"ruff.toml": '[lint]\nselect = ["ANN401"]\n[lint.pydocstyle]\nconvention = "google"\n'})
        self.assertEqual(standards.ruff_args(["pep257_wording", "pep484"], own), ["--extend-select", "D2,D3,D4,ANN"])
        # a preview rule (PEP 8's layout): preview on, but only the rules named outright
        self.assertEqual(standards.ruff_args(["pep8_strict"], bare)[-3:], ["--preview", "--config", "lint.explicit-preview-rules = true"])

    def test_what_a_projects_own_settings_say_it_keeps(self):
        from callboard import standards
        hooks = ("repos:\n  - repo: https://github.com/PyCQA/flake8\n    rev: 7.1.0\n    hooks:\n      - id: flake8\n"
                 "        additional_dependencies: [flake8-docstrings==1.7.0, flake8-comprehensions]\n"
                 "  - repo: https://github.com/psf/black-pre-commit-mirror\n    rev: v24.8.0\n    hooks:\n      - id: black\n")
        repo = self.project(**{".pre-commit-config.yaml": hooks, "setup.cfg": "[isort]\nprofile = black\n",
                               "pyproject.toml": '[tool.mypy]\nstrict = true\n\n[tool.bandit]\nskips = ["B101"]\n',
                               "requirements-dev.txt": "pylint==3.2.0\npep8-naming\n", ".pylintrc": "[MAIN]\n", "pkg/py.typed": "", "pkg/__init__.py": ""})
        got = standards.found(repo)
        self.assertEqual({k: got[k] for k in standards.LINTERS if k in got},
                         {"flake8": ".pre-commit-config.yaml", "pylint": ".pylintrc", "black": ".pre-commit-config.yaml", "isort": "setup.cfg [isort]",
                          "bandit": "pyproject.toml [tool.bandit]"})
        self.assertEqual((got["pep257_wording"], got["pep8_naming"], got["pep484"], got["pep561"], got["pep8_strict"]),
                         (".pre-commit-config.yaml (flake8-docstrings)", ".pre-commit-config.yaml (pep8-naming)", "mypy strict", "pkg/py.typed", ".pre-commit-config.yaml"))
        # the version each is run at: the project's own pin (its hook's rev, its requirements), else none (tools.toml's)
        self.assertEqual([standards.their_version(repo, k) for k in ("flake8", "black", "pylint", "isort")], ["7.1.0", "24.8.0", "3.2.0", ""])
        # flake8's plugins: those callboard pins run, the rest said
        self.assertEqual(standards.flake8_plugins(repo), (["flake8-docstrings", "pep8-naming"], ["flake8-comprehensions"]))
        # nothing kept: nothing found, and the linters' toggles off where the file doesn't say
        from callboard import checks, policy
        bare = self.project(**{"a.py": ""})
        self.assertEqual(standards.found(bare), {})
        self.assertEqual([policy.toggle_default(checks.SCHEMA.settings[k], bare) for k in ("flake8", "black")], [False, False])
        self.assertEqual([policy.toggle_default(checks.SCHEMA.settings[k], repo) for k in ("flake8", "black", "pydocstyle")], [True, True, False])
        # Ruff's own settings: a prefix that covers the rules counts, one rule of them doesn't
        rf = self.project(**{"pyproject.toml": '[tool.ruff.lint]\nselect = ["D", "N802", "E1"]\n'})
        self.assertEqual(sorted(standards.found(rf)), ["pep257_wording", "pep8_strict"])

    def test_pep_440_versions(self):
        from callboard import standards
        for good in ("1.2.3", "v1.2.3", "1.2.3-beta.1", "1.2.3rc1", "1.2.3-rc.2", "1.2.3-alpha.1", "2!1.0.post1.dev2+local.7", "1.0.dev0"):
            self.assertTrue(standards.is_version(good), good)
        for bad in ("1.2.3-final", "one", "1.2.3.gamma", "1..2", ""):
            self.assertFalse(standards.is_version(bad), bad)
        repo = self.project(**{"callboard.toml": '[tags]\nrelease = "v{version}"\npreview = "v{version}-beta.{n}"\nnightly = "v{version}-nightly{n}"\n',
                               "pkg/__init__.py": '__version__ = "1.2.x"\n', "pyproject.toml": '[project]\nname = "x"\nversion = "1.0-final"\n'})
        got = standards.pep440(repo, "1.2.x", "pkg/__init__.py", {"release": "v{version}", "preview": "v{version}-beta.{n}", "nightly": "v{version}-nightly{n}"})
        self.assertEqual([(p, ln, code) for p, ln, _c, _m, code in got], [("pkg/__init__.py", 1, "PEP440"), ("callboard.toml", 4, "PEP440"), ("pyproject.toml", 3, "PEP440")])
        self.assertIn("'1.2.3-nightly1'", got[1][3])
        self.assertEqual(len(standards.pep440(repo, "1.2.3", "pkg/__init__.py", {"release": "v{version}"}, pyproject=False)), 0)

    def test_pep_508_requirements(self):
        from callboard import standards
        for good in ("requests", "requests[socks, security]>=2.31,<3", "numpy>=1.2; python_version < '3.13'", "flask==3.*", "pkg @ https://x/y.whl",
                     "a~=1.2", "b===weird", "c (>=1.0)"):
            self.assertEqual(standards.requirement_problem(good), "", good)
        for bad in ("requests>>2", "x[", "x==1.*.2", "y>=1.*", "z~=1", "w ===", "w; "):
            self.assertTrue(standards.requirement_problem(bad), bad)
        repo = self.project(**{"requirements.txt": "# deps\nrequests>=2.31  # http\n-r other.txt\n-e .\n./local\nbad>>1\nsplit>=1,\\\n  <2\nok==1.0 --hash=sha256:ab\n",
                               "docs/requirements.txt": "sphinx>=7\n", "src/a.txt": "x>>1\n"})
        self.assertEqual(standards.requirement_files(repo), ["docs/requirements.txt", "requirements.txt"])
        self.assertEqual([(p, ln) for p, ln, *_ in standards.pep508(repo)], [("requirements.txt", 6)])

    def test_pep_723_script_metadata(self):
        from callboard import standards
        good = '# /// script\n# requires-python = ">=3.12"\n# dependencies = [\n#   "requests<3",\n# ]\n# [tool.uv]\n# x = 1\n# ///\nprint(1)\n'
        repo = self.project(**{"good.py": good, "open.py": "# /// script\n# dependencies = []\nprint(1)\n",
                               "bad.py": '# /// script\n# requires-python = "3.12"\n# dependencies = ["ok", "no!"]\n# extra = 1\n# ///\n',
                               "toml.py": "# /// script\n# dependencies = [\n# ///\n", "plain.py": "x = 1\n"})
        got = standards.pep723(repo, ["good.py", "open.py", "bad.py", "toml.py", "plain.py"])
        self.assertEqual([(p, m.split(" ")[0]) for p, _ln, _c, m, _code in got],
                         [("open.py", "a"), ("bad.py", "'extra'"), ("bad.py", "requires-python"), ("bad.py", "dependency"), ("toml.py", "the")])

    def test_pep_621_complete_and_561_packages(self):
        from callboard import standards
        repo = self.project(**{"pyproject.toml": '[build-system]\nrequires = ["x"]\n\n[project]\nname = "x"\ndynamic = ["version"]\nlicense-files = ["L"]\n',
                               "src/pkg/__init__.py": "", "src/pkg/py.typed": "", "other/__init__.py": ""})
        self.assertEqual([(p, ln, m.split(" ")[3]) for p, ln, _c, m, _code in standards.pep621_complete(repo)], [("pyproject.toml", 4, "requires-python"), ("pyproject.toml", 4, "readme")])
        self.assertEqual(standards.pep621_complete(self.project(**{"pyproject.toml": "[tool.black]\n"})), [])
        self.assertEqual(standards.typed_packages(repo), ["pkg"])

    def test_the_linters_findings_as_every_check_says_them(self):
        from callboard import checks, typecheck
        say = lambda found: [checks.say(f) for f in found]
        self.assertEqual(say(typecheck.flake8_findings(f"{os.path.join(ROOT, 'a.py')}:3:1:E302:expected 2 blank lines, found 1\nnoise\n")),
                         ["  a.py:3:1 - error: expected 2 blank lines, found 1 (flake8 E302)"])
        got = {"messages": [{"type": "convention", "path": "a.py", "line": 2, "column": 0, "message": "Missing docstring", "messageId": "C0116", "symbol": "missing-function-docstring"},
                            {"type": "error", "path": "b.py", "line": 1, "column": 4, "message": "Unable to import 'x'", "messageId": "E0401", "symbol": "import-error"}]}
        self.assertEqual(say(typecheck.pylint_findings(got)), ["  a.py:2:1 - warning: Missing docstring (pylint C0116 missing-function-docstring)",
                                                               "  b.py:1:5 - error: Unable to import 'x' (pylint E0401 import-error)"])
        black = "--- a.py\t2026-11-13 10:00:00\n+++ a.py\t2026-11-13 10:00:01\n@@ -4,3 +4,3 @@\n-x=1\n+x = 1\n@@ -9 +9 @@\n"
        self.assertEqual(say(typecheck.diff_findings(black, "black")), ["  a.py:4:1 - error: black would change this file (from this line: black . to see it) (black format)"])
        isort = f"--- {os.path.join(ROOT, 'b.py')}:before\n+++ {os.path.join(ROOT, 'b.py')}:after\n@@ -1,2 +1,2 @@\n"
        self.assertEqual(say(typecheck.diff_findings(isort, "isort", ":after")), ["  b.py:1:1 - error: isort would reorder these imports (isort format)"])
        out = "a.py:1 at module level:\n        D100: Missing docstring in public module\nb.py:7 in public function `f`:\n        D103: Missing docstring in public function\n"
        self.assertEqual(say(typecheck.pydocstyle_findings(out)), ["  a.py:1:1 - error: Missing docstring in public module (pydocstyle D100)",
                                                                   "  b.py:7:1 - error: Missing docstring in public function (pydocstyle D103)"])
        got = {"results": [{"filename": "./c.py", "line_number": 5, "col_offset": 4, "issue_severity": "MEDIUM", "issue_text": "Use of exec", "test_id": "B102"}]}
        self.assertEqual(say(typecheck.bandit_findings(got)), ["  ./c.py:5:5 - warning: Use of exec (bandit B102)"])

    def test_a_tool_at_the_projects_own_version_and_its_plugins(self):
        """A pip tool at the version a project pins: a venv of its own beside tools.toml's; with its plugins, those tools.toml
        pins, installed beside it; one it doesn't pin, or a version pip couldn't read, refused before anything's fetched."""
        from callboard import checks
        pins = {"flake8": {"name": "flake8", "version": "7.5.0", "get": "pip", "package": "flake8", "module": "flake8", "plugins": {"pep8-naming": "0.15.1"}}}
        cache = tempfile.mkdtemp(dir=TMP)
        installed = []
        def run(cmd, **kw):
            if cmd[1:3] == ["-m", "venv"]:
                os.makedirs(os.path.join(cmd[3], "bin"))
                open(os.path.join(cmd[3], "bin", "python"), "w").close()
            elif "install" in cmd:
                installed.append(cmd[cmd.index("--disable-pip-version-check") + 1:])
            return mock.Mock(returncode=0)
        with mock.patch.object(checks, "tools", lambda: pins), mock.patch.object(checks, "CACHE", cache), mock.patch.object(checks.subprocess, "run", run):
            got, why = checks.command("flake8", "6.1.0", ("pep8-naming",))
            cmd = some(got)
            self.assertEqual((os.path.basename(os.path.dirname(os.path.dirname(cmd[0]))), cmd[1:], why), ("flake8-6.1.0+pep8-naming==0.15.1", ["-m", "flake8"], ""))
            self.assertEqual(installed, [["flake8==6.1.0", "pep8-naming==0.15.1"]])
            self.assertIn("aren't pinned", checks.command("flake8", "", ("flake8-evil",))[1])
            self.assertIn("isn't a version", checks.command("flake8", "1.0; rm -rf /")[1])
            self.assertIn("has no version in", checks.command("nosuch")[1])

    def test_changed_lines_only_by_hand(self):
        """With changed_only on, a check run by hand holds only the lines changed since the push gate's base, as a gate's
        diff mode does; a gate's own run is held to its own mode."""
        from callboard import checks, policy
        from callboard.checks import Check, Finding, Outcome
        cfg = policy.Config(os.path.join(TMP, "callboard.toml"), {"config": {"version": 2}, "integrations": {"types": {"kind": "checks", "cmd": "callboard tool typecheck"}},
                                                                  "types": {"changed_only": True, "push": {"errors": "fail"}}})
        found = Check("A", lambda: Outcome("A", "1", [Finding("A", "a.py", 2, 1, "error", "old"), Finding("A", "a.py", 9, 1, "error", "new")]))
        def go(ctx):
            out = io.StringIO()
            with mock.patch.object(policy, "changed_lines", lambda base, root="", paths=None: {"a.py": {9}}), mock.patch.object(checks, "changed_base", lambda: "origin/main"), \
                    mock.patch.dict(os.environ, {"PLEXCACHE_PROGRESS": "", "CALLBOARD_PROGRESS": ""}):
                rc = checks.run([found], stream=out, rules=cfg.rules("types", ctx))
            return rc, out.getvalue().splitlines()
        self.assertEqual(go(policy.Context()), (1, ["  a.py:9:1 - error: new (A)", "1 outside the change"]))
        rc, said = go(policy.Context(gate="push", rules="push"))
        self.assertEqual(len([ln for ln in said if ln.startswith("  a.py")]), 2)


class CatalogTests(unittest.TestCase):
    """The Integrations page's list (callboard/catalog.py, callboard/catalog.toml): every integration callboard knows and
    the project's own, one each, with what its tags are made of; ticking one on or off writes callboard.toml (a catalogue
    entry added with its starter rules, one taken off kept with enabled = false), as the page's checkbox does."""

    def project(self, toml: str = "", **files: str) -> str:
        import subprocess
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        subprocess.run(["git", "init", "-q", "-b", "main", folder], check=True)
        for rel, text in {**files, "callboard.toml": toml}.items():
            rel = rel.replace("__", "/")
            os.makedirs(os.path.dirname(os.path.join(folder, rel)) or folder, exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        return folder

    BASE = ('[config]\nversion = 2\n\n[integrations.unit]\ntitle = "Unit Tests"\nkind = "tests"\ncmd = "callboard tool unittests"\n\n'
            '[integrations.types]\ntitle = "Python Validation"\nkind = "checks"\ncmd = "callboard tool typecheck"\n\n'
            '[integrations.lint]\ntitle = "My Lint"\nkind = "checks"\ncmd = "make lint"\n\n'
            '[unit.push]\nfailures = "fail"\n\n[types.push]\nerrors = "fail"\n')

    def test_the_catalogue_is_whole(self):
        """Every entry is a kind callboard has, in a group the page lists, its rules a starter.toml table and its tools
        pinned in tools.toml; every integration callboard init finds is one of its entries."""
        import tomllib

        from callboard import catalog, install, policy
        cat = catalog.catalog()
        with open(policy.STARTER, "rb") as fh:
            starter = tomllib.load(fh)
        pins = catalog.tool_pins(tempfile.mkdtemp(dir=TMP))
        for cid, e in cat.items():
            self.assertIn(e["kind"], policy.KIND_FILES, cid)
            self.assertIn(e["group"], catalog.GROUPS[:-1], cid)
            self.assertIn(e.get("rules") or cid, starter, cid)
            self.assertTrue(e["about"] and e["why"], cid)
            for t in e.get("tools") or []:   # (a pinned check tool, or a runner: a language's own toolchain, said with its need)
                if t in (e.get("runners") or {}):
                    self.assertTrue(e["runners"][t]["name"] and e["runners"][t]["how"], (cid, t))
                else:
                    self.assertIn(t, pins, (cid, t))
            for a in e.get("after") or []:
                self.assertIn(a, cat, (cid, a))
        repo = self.project(**{"tests__test_a.py": "", "run.sh": "echo\n", "go.mod": "module x\n", "package.json": '{"scripts": {"test": "node --test"}}'})
        got = install.detect(repo)
        self.assertEqual({d["catalog"] for d in got}, {"env", "unit", "types", "build"})   # (Go's and Node's tests: in Unit Tests, not bars of their own)
        self.assertEqual(catalog.found(repo), {"unit", "types", "build", "coverage"})

    def test_dhtml_is_found_where_the_project_has_pages_and_said_with_its_own_packages(self):
        """A project with stylesheets and pages: callboard init finds DHTML (its scripts the ones beside a page). Its
        tools on the Integrations page are callboard's pins, but for one the project's own package.json names: that one
        at the project's pin, its own install (there or not yet), its newest release asked of npm like every tool's."""
        from callboard import catalog, install, policy
        repo = self.project(self.BASE, **{"web__app.css": "", "web__app.js": "", "web__index.html": "", "tools__x.js": "", "web__lib.min.css": "",
                               "dev__package.json": json.dumps({"devDependencies": {"stylelint": "^17.1.0"}})})
        ev = install.evidence(repo)["dhtml"]
        self.assertEqual([(x["what"], x["from"], x["option"]) for x in ev],
                         [("CSS", "1 stylesheet", "stylelint"), ("JavaScript", "1 script beside the pages", "eslint"), ("HTML", "1 page", "htmlvalidate")])
        found = next(d for d in install.detect(repo) if d["catalog"] == "dhtml")
        self.assertEqual((found["id"], found["kind"], found["cmd"], found["requires"]), ("dhtml", "checks", "callboard tool webcheck", ["node", "npm"]))
        pins = catalog.tool_pins(repo)
        self.assertEqual((pins["stylelint"]["version"], pins["stylelint"]["own"], pins["stylelint"]["config"], pins["stylelint"]["fetched"], pins["stylelint"]["upstream"]),
                         ("17.1.0", "dev", "dev/package.json", False, "npm"))
        self.assertEqual((pins["eslint"]["get"], pins["eslint"].get("own"), bool(pins["eslint"]["upstream"])), ("npm", None, True))
        os.makedirs(os.path.join(repo, "dev", "node_modules", "stylelint"))
        with open(os.path.join(repo, "dev", "node_modules", "stylelint", "package.json"), "w", encoding="utf-8") as fh:
            fh.write("{}")
        self.assertTrue(catalog.tool_pins(repo)["stylelint"]["fetched"])
        entry = next(e for e in catalog.entries(policy.Config(os.path.join(repo, "callboard.toml"), local=False), repo) if e["catalog"] == "dhtml")
        self.assertEqual([t["id"] for t in entry["tools"]], ["stylelint", "eslint", "typescript", "htmlvalidate", "axe", "pages", "caniuse"])
        self.assertEqual({t["id"]: (t["option"], t["default"]) for t in entry["tools"]},
                         {"stylelint": ("stylelint", True), "eslint": ("eslint", True), "typescript": ("typescript", True), "htmlvalidate": ("htmlvalidate", True), "axe": ("axe", False), "pages": ("pages", False),
                          "caniuse": ("", True)})   # (the browser data: no tick box of its own, installed beside the tools that read it)

    def test_one_list_of_the_catalogue_and_the_projects_own(self):
        from callboard import catalog, policy
        repo = self.project(self.BASE, **{"tests__test_a.py": ""})
        cfg = policy.Config(os.path.join(repo, "callboard.toml"), local=False)
        got = {e["key"]: e for e in catalog.entries(cfg, repo)}
        # the file's own: by id, the catalogue entry each is (by command, else by id and kind); one of its own under "own", last
        self.assertEqual((got["unit"]["catalog"], got["types"]["catalog"], got["lint"]["catalog"], got["lint"]["group"]), ("unit", "types", "", "own"))
        self.assertEqual(list(got)[-1], "lint")
        self.assertTrue(got["unit"]["enabled"] and got["unit"]["found"] and got["unit"]["in_file"])
        # the catalogue's the file hasn't got: unticked, by "catalog:<id>"; Coverage found with the Python tests
        self.assertEqual((got["catalog:coverage"]["in_file"], got["catalog:coverage"]["found"], got["catalog:style"]["found"]), (False, True, False))
        # every tool is callboard's own: none needs a script of the project's (Wardrobe's is callboard/style.py)
        self.assertEqual((got["catalog:style"]["needs"], got["catalog:style"]["can"]), ("", True))
        self.assertTrue(all(e["kind"] == "tests" or f.startswith("callboard/") for e in got.values() for f in [policy.KIND_FILES.get(e["kind"], "callboard/")]))
        # the Security Audit runs Ghostlight, which isn't on every computer: where it isn't, not listed at all
        with mock.patch.object(shutil, "which", lambda n: None if n == "ghostlight" else "/bin/" + n):
            self.assertNotIn("catalog:audit", {e["key"] for e in catalog.entries(cfg, repo)})
        with mock.patch.object(shutil, "which", lambda n: "/bin/" + n):
            audit = {e["key"]: e for e in catalog.entries(cfg, repo)}["catalog:audit"]
        self.assertEqual((audit["cmd"], audit["can"], audit["needs"], audit["group"]), ("callboard tool audit", True, "", "security"))
        # the tools Python Validation runs: their pins, and each one's toggle (pyright and Ruff on unless set, mypy off)
        self.assertEqual([(t["id"], t["option"], t["default"]) for t in got["types"]["tools"]],
                         [("pyright", "pyright", True), ("ruff", "ruff", True), ("mypy", "mypy", False), ("govet", "govet", False),
                      *[(t, t, False) for t in ("flake8", "pylint", "black", "isort", "pydocstyle", "bandit", "pmd", "ktlint", "dotnetformat", "rubocop", "phplint", "clippy", "swiftformat", "clangtidy", "perlwarn", "luacheck")]])   # (go vet: on with a go.mod; the linters where kept; each language's where its tests are)
        self.assertEqual([t["option"] for t in got["catalog:build"]["tools"]], ["", "", ""])   # (always run: no toggle)
        # Unit Tests' runners: a toggle each, on where the project has tests in that language; one whose toolchain isn't here, said
        with mock.patch.object(shutil, "which", lambda n: None if n == "go" else "/bin/" + n):
            unit = {e["key"]: e for e in catalog.entries(cfg, repo)}["unit"]
        self.assertEqual([(t["id"], t["option"], t["default"], t["missing"]) for t in unit["tools"]],
                         [("python", "python", True, ""), ("go", "go", False, "go"), ("node", "node", False, ""),
                          *[(t, t, False, "") for t in ("jvm", "dotnet", "ruby", "php", "rust", "swift", "c", "perl", "lua", "shell")]])   # (each Ghostlight language's)

    def test_the_integrations_list_reads_down_in_the_boards_order(self):
        """The Integrations page lists what callboard sets up in the order the board draws it (callboard/plan.py's
        beneath): the Environment first, and one that's part of what it waits for (Coverage, found with the Unit Tests)
        directly under it, in that one's group — so the settings and the board read the same way down. One that only waits
        for another (Release checks) stays in its own group, by what it checks."""
        from callboard import catalog, install, plan, policy
        repo = self.project("", **{"pyproject.toml": '[project]\nname = "pkg"\nversion = "1.0"\n', "tests__test_a.py": "def test_a():\n    pass\n",
                            "web__a.css": "a{color:red}\n", "run.sh": "#!/bin/sh\n"})
        os.remove(os.path.join(repo, "callboard.toml"))
        os.makedirs(os.path.join(repo, "pkg"))
        with open(os.path.join(repo, "pkg", "__init__.py"), "w", encoding="utf-8"):
            pass
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)   # (what's found is what git tracks)
        install.write_project(repo, install.config_for(repo)[0])   # (as callboard init sets one up, from what's found here)
        cfg = policy.Config(os.path.join(repo, "callboard.toml"), local=False)
        listed = catalog.entries(cfg, repo)
        board = [i["id"] for i in plan.beneath(cfg.integrations(all_=True))]
        self.assertEqual(board[:3], ["env", "unit", "coverage"])
        self.assertEqual([e["id"] for e in listed if e["in_file"]], board)
        self.assertEqual([e["id"] for e in plan.beneath([e for e in listed if e["group"] != "care"])], [e["id"] for e in listed if e["group"] != "care"])   # (already in the board's order)
        at = {e["id"]: n for n, e in enumerate(listed)}
        self.assertEqual(at["coverage"], at["unit"] + 1)
        self.assertEqual(listed[at["coverage"]]["group"], listed[at["unit"]]["group"])
        # one that only waits for another (Release checks, after the Unit Tests) stays in its own group: Release and delivery
        self.assertEqual((listed[at["release"]]["group"], listed[at["release"]]["after"]), ("care", ["unit"]))
        self.assertEqual([e["group"] for e in listed], sorted((e["group"] for e in listed), key=catalog.GROUPS.index))   # (one heading each)

    def test_tools_not_fetched_yet_are_said_until_their_first_run(self):
        """A check tool's first run fetches it (callboard/checks.py): until then, the Integrations page says its tools will
        install (yellow), each tool's row too; once they're here, nothing. Here is where that first run puts them: pip's
        venv and a release's binary in the project's tools cache, npx's package in npm's own cache (or npm's global tree:
        none here, whatever this computer has). Only the tools it will run count: one turned off (mypy, unless ticked)
        isn't fetched, so it's never said."""
        from callboard import catalog, checks, policy
        cache, npm, no_global = tempfile.mkdtemp(dir=TMP), tempfile.mkdtemp(dir=TMP), tempfile.mkdtemp(dir=TMP)
        pins = checks.tools()

        def _write(path, text):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
        repo = self.project(self.BASE, **{"tests__test_a.py": ""})
        with mock.patch.dict(os.environ, {"CALLBOARD_CACHE": cache, "npm_config_cache": npm}), mock.patch.object(checks, "npm_global", lambda: no_global):
            tools = os.path.join(cache, "tools")
            cfg = policy.Config(os.path.join(repo, "callboard.toml"), local=False)
            got = {e["key"]: e for e in catalog.entries(cfg, repo)}
            self.assertEqual(got["types"]["to_fetch"], ["pyright", "Ruff"])   # (mypy off: not fetched, not said; go vet comes with Go)
            self.assertEqual([(t["id"], t["fetched"]) for t in got["types"]["tools"]], [("pyright", False), ("ruff", False), ("mypy", False), ("govet", True),
                          *[(t, False) for t in ("flake8", "pylint", "black", "isort", "pydocstyle", "bandit")],
                          *[(t, t in checks.TOOLCHAIN) for t in ("pmd", "ktlint", "dotnetformat", "rubocop", "phplint", "clippy", "swiftformat", "clangtidy", "perlwarn", "luacheck")]])   # (a toolchain's own: always here)
            # (only a tool with something here to run on: no shell script, workflow or Dockerfile, nothing waits; with a
            # script, ShellCheck alone — not ticked yet, said all the same — and the others' rows say they're not needed here)
            self.assertEqual(got["catalog:build"]["to_fetch"], [])
            scripted = self.project(self.BASE, **{"tests__test_a.py": "", "run.sh": "#!/bin/sh\n"})
            build = next(e for e in catalog.entries(policy.Config(os.path.join(scripted, "callboard.toml"), local=False), scripted) if e["catalog"] == "build")
            self.assertEqual((build["to_fetch"], build["to_fetch_ids"]), (["ShellCheck"], ["shellcheck"]))
            self.assertEqual([(t["id"], t["used"]) for t in build["tools"]], [("shellcheck", True), ("actionlint", False), ("hadolint", False)])
            self.assertEqual(got["unit"]["to_fetch"], [])   # (a language's own toolchain: nothing to fetch)
            # Ruff's venv where _pip puts it: fetched, and _pip runs it as it is (no install)
            ruff = pins["ruff"]
            os.makedirs(os.path.join(tools, f"ruff-{ruff['version']}", "bin"))
            _write(os.path.join(tools, f"ruff-{ruff['version']}", "bin", "ruff"), "")
            self.assertTrue(checks.fetched("ruff", ruff, tools))
            with mock.patch.object(checks, "CACHE", tools), mock.patch.object(subprocess, "run", side_effect=AssertionError("installed again")):
                self.assertEqual(checks._pip("ruff", ruff), ([os.path.join(tools, f"ruff-{ruff['version']}", "bin", "ruff")], ""))
            # pyright where npx keeps it: at another version, not the pin; at the pin, fetched
            pkg = os.path.join(npm, "_npx", "0a1b2c", "node_modules", "pyright")
            os.makedirs(pkg)
            _write(os.path.join(pkg, "package.json"), json.dumps({"name": "pyright", "version": "0.0.1"}))
            self.assertFalse(checks.fetched("pyright", pins["pyright"], tools))
            _write(os.path.join(pkg, "package.json"), json.dumps({"name": "pyright", "version": pins["pyright"]["version"]}))
            self.assertTrue(checks.fetched("pyright", pins["pyright"], tools))
            # ShellCheck's binary where _release puts it, for this computer: fetched, and _release runs it (no download)
            sc, plat = pins["shellcheck"], checks.platform()
            if plat in sc.get("assets", {}):
                folder = os.path.join(tools, f"shellcheck-{sc['version']}-{plat}")
                os.makedirs(folder)
                _write(os.path.join(folder, "shellcheck"), "")
                self.assertTrue(checks.fetched("shellcheck", sc, tools))
                with mock.patch.object(checks, "CACHE", tools), mock.patch.object(checks, "fetch", side_effect=AssertionError("fetched again")):
                    self.assertEqual(checks._release("shellcheck", sc), ([os.path.join(folder, "shellcheck")], ""))
            self.assertFalse(checks.fetched("shellcheck", dict(sc, assets={}), tools))   # (no release for this computer: never here)
            got = {e["key"]: e for e in catalog.entries(cfg, repo)}
            self.assertEqual(got["types"]["to_fetch"], [])   # (both here: nothing said)
        page = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        self.assertIn('"tools will install"', page)
        self.assertIn("e.to_fetch.length", page)
        for said in ('"Install now"', '"/api/fetch-tools"', '"not needed here"'):   # (fetched from the row, as the first run would)
            self.assertIn(said, page)
        self.assertIn('"/api/fetch-tools": data.fetch_tools', _read(os.path.join(DEVLIB, "devui.py"), encoding="utf-8"))
        # my standard's tick is whether my standard brings it: mine to change whatever this project has on already
        self.assertIn('checked: (std ? has : e.enabled)', page)
        self.assertIn('key: ev.target.checked ? "catalog:" + sid', page)
        # the Baseline tab says the browsers the project's own package.json names
        base = page[page.index("function browserBase("):page.index("function browserTargets(")]
        self.assertIn('x.layer === "baseline"', base)
        # On GitHub: only for a rule the project's committed file carries
        self.assertIn('!!r.gh && CONFIG.has_project && !["mine", "standard", "defaults"].includes(r.from)', page)
        self.assertNotIn("downloads its tools once", page)

    def test_what_was_found_is_said_and_how_it_stands(self):
        """Each thing found here, by the language it is and the files it was found from (install.evidence); an entry found
        with another (Coverage with Unit Tests) only in the languages it reads. On the page, each part's state: off (the
        integration, or that part's toggle), missing (its command isn't installed), broken (its last run couldn't run it)."""
        from callboard import catalog, devui, install, policy
        go = self.project(**{"go.mod": "module x\n", "a.go": "", "a_test.go": "", "b_test.go": "", ".github__workflows__ci.yml": "on: push\n", "run.sh": ""})
        ev = install.evidence(go)
        self.assertEqual({k: [(x["what"], x["from"]) for x in v] for k, v in ev.items()},
                         {"unit": [("Go", "go.mod · 2 _test.go files")], "types": [("Go", "go.mod · 3 .go files")],
                          "build": [("shell", "1 shell script"), ("workflows", "1 workflow in .github/workflows")]})
        self.assertNotIn("coverage", catalog.evidence(go))   # (Coverage reads Python: not found with Go's tests)
        both = self.project(**{"go.mod": "module x\n", "tests__test_a.py": ""})
        self.assertEqual([(x["what"], x["from"]) for x in catalog.evidence(both)["coverage"]], [("Python", "1 test file")])
        repo = self.project(self.BASE, **{"go.mod": "module x\n", "a_test.go": ""})
        cfg = policy.Config(os.path.join(repo, "callboard.toml"), local=False)
        with mock.patch.object(shutil, "which", lambda n: None if n == "go" else "/bin/" + n):
            got = {e["key"]: e for e in catalog.entries(cfg, repo)}
        self.assertEqual([(x["what"], x["missing"], x["off"]) for x in got["unit"]["evidence"]], [("Go", "go", False)])
        self.assertTrue(got["unit"]["found"])
        with open(os.path.join(repo, "callboard.toml"), "a", encoding="utf-8") as fh:
            fh.write("\n[unit]\ngo = false\n")
        cfg = policy.Config(os.path.join(repo, "callboard.toml"), local=False)
        got = {e["key"]: e for e in catalog.entries(cfg, repo)}
        self.assertTrue(got["unit"]["evidence"][0]["off"])   # (its toggle off: grey)
        self.assertTrue(got["catalog:build"]["evidence"] == [] and not got["catalog:build"]["found"])
        # the last run couldn't run it (exit 2): the part its last line names, broken
        data = devui.Data(runs=tempfile.mkdtemp(dir=TMP), root=repo)
        listed = [dict(got["unit"], evidence=[dict(x, off=False) for x in got["unit"]["evidence"]])]
        with mock.patch.object(data, "view", lambda: {"blocks": [{"id": "unit", "rc": policy.BROKEN, "last": "the Go tests didn't run: go isn't installed"}]}):
            data.broken(listed)
        self.assertEqual(listed[0]["evidence"][0]["broken"], "the Go tests didn't run: go isn't installed")

    def test_ticked_on_and_off(self):
        from callboard import catalog, policy
        repo = self.project(self.BASE)
        cfg = policy.Config(os.path.join(repo, "callboard.toml"), local=False)
        # a catalogue entry added: its spec, and its rules from starter.toml (Coverage's, at each gate)
        data = catalog.switch(cfg, cfg.own, "catalog:coverage", True)
        self.assertEqual(data["integrations"]["coverage"], {"title": "Coverage", "kind": "coverage", "cmd": "callboard tool coverage --callboard", "after": ["unit"]})
        self.assertEqual((data["coverage"]["merge"]["changed"], data["coverage"]["release"]["every_line"], data["coverage"]["merge"]["github"]), ({"fail": 90}, {"fail": 98}, True))
        self.assertNotIn("coverage", cfg.own["integrations"])   # (the file's own tables, not changed in place)
        self.assertEqual(policy.Config(cfg.path, data).check(), [])   # (the file it makes reads clean)
        # off: kept, enabled = false, its rules too; on again: as it was
        off = catalog.switch(cfg, cfg.own, "types", False)
        self.assertEqual((off["integrations"]["types"]["enabled"], off["types"]), (False, {"push": {"errors": "fail"}}))
        self.assertNotIn("enabled", catalog.switch(cfg, off, "types", True)["integrations"]["types"])
        # a catalogue entry the file has under its own id: that one switched, not another added
        self.assertEqual(catalog.switch(cfg, cfg.own, "catalog:types", False)["integrations"]["types"]["enabled"], False)
        self.assertEqual(catalog.switch(cfg, cfg.own, "catalog:coverage", False), cfg.own)
        # its id taken by another: the next free one
        taken = dict(cfg.own, integrations=dict(cfg.own["integrations"], coverage={"kind": "checks", "cmd": "make cov"}))
        self.assertIn("coverage2", catalog.switch(cfg, taken, "catalog:coverage", True)["integrations"])
        with self.assertRaises(policy.ConfigError):
            catalog.switch(cfg, cfg.own, "nothing", True)
        with self.assertRaises(policy.ConfigError):
            catalog.switch(cfg, cfg.own, "catalog:nothing", True)

    def test_one_ticked_since_the_last_run_is_in_the_menu(self):
        """An integration on the board that no run has a block of yet (ticked on the Integrations page since): a block of
        its own, not run yet, its letter the file's, so the menu and the hub have every one that's on; one ticked off
        goes from them."""
        from callboard import catalog, devui, policy
        repo = self.project(self.BASE)
        data = devui.Data(runs=tempfile.mkdtemp(dir=TMP), root=repo)
        cfg = policy.Config(os.path.join(repo, "callboard.toml"), local=False)
        policy.save(cfg, catalog.switch(cfg, cfg.own, "catalog:coverage", True))
        got = {b["id"]: b for b in data.view()["blocks"]}
        self.assertEqual(list(got), ["unit", "types", "lint", "coverage"])
        self.assertEqual((got["coverage"]["state"], got["coverage"]["title"], bool(got["coverage"]["page"])), ("notrun", "Coverage", True))
        cfg = policy.Config(os.path.join(repo, "callboard.toml"), local=False)
        policy.save(cfg, catalog.switch(cfg, cfg.own, "coverage", False))
        self.assertNotIn("coverage", [b["id"] for b in data.view()["blocks"]])

    def test_the_page_ticks_one_and_the_file_is_written(self):
        from callboard import devui, policy
        repo = self.project(self.BASE, **{"tests__test_a.py": ""})
        data = devui.Data(runs=tempfile.mkdtemp(dir=TMP), root=repo)
        got = data.config({})
        self.assertIn("catalog:coverage", [e["key"] for e in got["catalog"]])
        self.assertEqual([t["id"] for t in got["tools"]][:3], ["pyright", "ruff", "mypy"])
        self.assertTrue(data.switch({"key": "catalog:coverage", "on": True})["ok"])
        cfg = policy.Config(os.path.join(repo, "callboard.toml"), local=False)
        self.assertEqual((cfg.integration("coverage")["after"], cfg.rules("coverage", policy.Context()).value("settled")), (["unit"], 98))
        data.switch({"key": "lint", "on": False})
        self.assertFalse(policy.Config(cfg.path, local=False).integration("lint")["enabled"])
        with self.assertRaises(ValueError):
            data.switch({"key": "", "on": True})
        ro = self.project(self.BASE.replace("version = 2\n", "version = 2\nread_only = true\n"))
        with self.assertRaises(ValueError):
            devui.Data(runs=tempfile.mkdtemp(dir=TMP), root=ro).switch({"key": "lint", "on": False})
        page = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        for said in ('api("/api/integration"', "function catPanel(", "function catTool(", 'class: "multi"'):
            self.assertIn(said, page)

    def test_the_gates_page_shows_each_integrations_rules_and_sets_the_project_up(self):
        """The Gates page's picture: each integration's rules at each gate as rows (None where it isn't that gate's),
        the hook installed from it, GitHub switched on with callboard's workflow written (never over the project's own);
        an integration's panel has its Gates section."""
        from callboard import devui, policy
        repo = self.project(self.BASE, **{"tests__test_a.py": ""})   # (tests of its own: they have to pass)
        subprocess.run(["git", "init", "-q", repo], check=True)
        with open(os.path.join(repo, "callboard.toml"), "rb") as fh:
            data = tomllib.load(fh)
        first = next(iter(data["integrations"]))
        kind = policy.schema(data["integrations"][first]["kind"])
        rule = [n for n, s in kind.settings.items() if s.kind == "level" and n not in ("failures", "errors")][-1]   # (one the baseline doesn't hold)
        data[first] = {"push": {rule: "warn"}, "merge": {"github": True, rule: {"level": "fail", "github": False}, "into": {"main": {rule: "off"}}}}
        page = devui.Data(runs=tempfile.mkdtemp(dir=TMP), root=repo)
        self.assertTrue(page.save_config({"data": data})["ok"])
        got = page.gates({})
        row = next(r for r in got["grid"] if r["id"] == first)
        self.assertEqual(([(x["level"], x["github"]) for x in row["gates"]["push"]], [(x["level"], x["github"]) for x in row["gates"]["merge"]], row["gates"]["release"]),
                         ([("fail", False), ("warn", False)], [("fail", False), ("fail", True)], None))   # (the baseline's own first: a failing test, on GitHub as the gate is)
        self.assertEqual(row["gates"]["push"][1]["text"], kind.settings[rule].label)
        self.assertEqual([x["level"] for x in next(r for r in page.gates({"layer": "baseline"})["grid"] if r["id"] == first)["gates"]["push"]], ["fail"])   # (a failing test)
        self.assertEqual(devui.rule_rows(policy.Config(os.path.join(repo, "callboard.toml"), local=False), first, "merge")[0]["level"], "fail")
        self.assertEqual((got["hook"], got["workflow"]), ("none", False))
        self.assertEqual(page.hook({"on": True})["hook"], "callboard")
        self.assertEqual(page.hook({"on": False})["hook"], "none")
        said = page.github({"on": True})["said"]
        self.assertIn("gates.yml", said)
        flow = os.path.join(repo, ".github", "workflows", "gates.yml")
        self.assertIn("tags:", _read(flow, encoding="utf-8"))
        with open(flow, "w", encoding="utf-8") as fh:
            fh.write("# the project's own\n")
        page.github({"on": False})
        page.github({"on": True})
        self.assertEqual(_read(flow, encoding="utf-8"), "# the project's own\n")
        self.assertTrue(page.gates({})["github"]["enabled"])
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        for said in ("function gatesSec(", "function ruleList(", '"More " + e.title + " " + gate + " rules"', 'api("/api/config"', '"/api/hook"', '"/api/github"', "Edit in Integrations"):
            self.assertIn(said, html)
        for gone in ("configTab", "CONFIG.roles", "this role"):
            self.assertNotIn(gone, html)

    def test_a_gate_rule_is_shown_and_opened_to_change(self):
        """A gate's rules (devui.html's ruleList, shared by every integration's gates and each branch's table under them)
        are shown as they are — the level's colour, the words, the number — with ✎ beside the × to open one row at a
        time: its name over one line of level, number, GitHub tick and Cancel, kept when it's left (a click or Tab off
        it, or Enter), dropped by Esc or Cancel. A level another row of the rule has isn't offered, nor one or a number
        looser than its floor, nor a failure's bar a warning's would never come before; a new rule opens to change."""
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        css = _read(os.path.join(DEVLIB, "devui.css"), encoding="utf-8")
        body = html[html.index("function ruleList("):html.index("function gateCard(")]
        for said in ('class: "rx pen"', '"aria-label": "Change: " + ruleWords(r)', 'class: "rule editing", onfocusout: left', 'ev.key === "Escape"', 'ev.key === "Enter"',
                     '" (set on another row)"', "stricterRow(now, r.floor)", "barsClash(now, m, s.kind)", 'h("div", {class: "ehead"}, words)', 'h("b", {class: "val"}',
                     "DRAFT._edit = {at: key, row,", "if (!keep()) return;"):
            self.assertIn(said, body)
        self.assertNotIn('"Save"', body)   # (kept as it's left: the page's own Save writes the file)
        for rule in (".racts{", ".rule .val{", ".rule.editing{", ".eline{", ".efoot{", ".cfg .rule select.lv-fail{", ".cfg .rule select.lv-warn{"):
            self.assertIn(rule, css)
        clash = html[html.index("function barsClash("):html.index("function ruleList(")]
        # a threshold's failure bar at or under its warning's, a count's at or over: both read in one order
        self.assertIn('return kind === "threshold" ? fail.n > warn.n : fail.n < warn.n;', clash)

    def test_tools_and_layers_show_what_is_here_and_offer_the_rest(self):
        """An integration's tools are shown as the gate rules are (devui.html's toolList): a row for each on, × to turn
        one off, and "+ More … tools" with what the project has a use for first ("Found here", counted as configurable)
        and the rest dimmed but still there to turn on. The Viewing tabs show a layer only once it has a file here (or
        it's asked for); the others are a "Start … Config" card above them, each saying what it's for."""
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        css = _read(os.path.join(DEVLIB, "devui.css"), encoding="utf-8")
        tools = html[html.index("function toolList("):html.index("function toolsSec(")]
        for said in ('"Found here"', '" available"', '" not recommended"', '"Turn off " + t.name', "set(t, true)", "t.option ?"):
            self.assertIn(said, tools)
        pick = html[html.index("function layerPick("):html.index("function whoseBar(")]
        for said in ("STARTED.has(k)", '"Start Local Config"', '"Start My Standards Config"', 'h("div", {class: "starts"}'):
            self.assertIn(said, pick)
        self.assertLess(pick.index('class: "starts"'), pick.index('class: "pick"'))   # (the cards above the tabs)
        for rule in (".starts{", ".start{", ".starthead>*{white-space:nowrap}", ".toollist .tline{"):
            self.assertIn(rule, css)

    def test_each_layer_has_its_colour_and_in_effect_shows_what_holds(self):
        """Each layer wears a colour of its own, never a pass, warning or failure's (the selected tab, the line under it,
        the legend, each rule's button). A layer's tab lists only what its file sets, each rule's button saying it's in
        effect (a tie too) or showing the value that wins over it, in the winning file's colour. In effect, every layer
        combined, is laid out like the others with nothing to change: each rule's button names the file it comes from."""
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        css = _read(os.path.join(DEVLIB, "devui.css"), encoding="utf-8")
        for colour in ("#5B3B86", "#0B6F8E", "#2C4A7C", "#A3336F"):
            self.assertIn(colour, css)
        for rule in (".lyr{", ".lyrkey{position:sticky", ".catrow.haslyr{"):
            self.assertIn(rule, css)
        pick = html[html.index("function layerPick("):html.index("function whoseBar(")]
        for said in ('["effect", "In effect", "all layers combined"]', 'class: "lyrkey"', 'x[0] !== "effect"', "has.effect ="):
            self.assertIn(said, pick)
        pill = html[html.index("function lyrPill("):]
        self.assertIn('"In effect"', pill[:600])
        self.assertIn('" sets: " + ruleValue(won)', pill[:600])
        rules = html[html.index("function ruleList("):html.index("function gateCard(")]
        for said in ("if (r.ghost && !editing) continue;", "lyrPill(now, r, eff)", "openEdit(under)"):
            self.assertIn(said, rules)
        # In effect and Baseline go through the file tabs' own layout (catRow, catPanel, gatesSec, ruleList), read only:
        # their rules are a draft built from what holds (viewDraft), and no list of their own is kept beside it
        for gone in ("function effectList(", "function effectPanel(", "function baselineList("):
            self.assertNotIn(gone, html)
        self.assertIn("function RO() { return CONFIG.read_only || !!viewing(); }", html)
        eff = html[html.index("function viewDraft("):html.index("function ruleKey(")]
        self.assertIn("effective(e.id, g, sch)", eff)
        self.assertIn("CONFIG.baseline[e.id]", eff)
        self.assertIn('"Measured"', html[html.index("function basePill("):html.index("function viewDraft(")])
        # Baseline's key says how each thing came to be, and each integration and tool there is tagged with it
        pill = html[html.index("function basePill("):html.index("function baseHow(")]
        self.assertIn('"Configured"', pill)
        self.assertNotIn("Set by the project", html)
        self.assertIn('now === "baseline" ? h("div", {class: "lyrkey", "aria-label": "How each came to be"}, CONFIG.has_project ? null : h("span", {}, h("i", {class: "baseline"}), "Measured"), h("span", {}, h("i", {class: "setby"}), "Configured"))', html)
        self.assertIn('view === "baseline" ? (baseHow(e).length ? h("span", {class: "lyrs"}, ...baseHow(e)) : null)', html)
        self.assertIn('viewing() === "baseline" ? basePill({}) : null', html)
        self.assertIn(".lyrkey i.setby{", css)
        # In effect lists the tools that run here alone (catalog.entries says which: "runs"); and every Baseline row is
        # read from the project or measured from it — none holds on callboard's own say
        self.assertNotIn("r.builtin", html)
        self.assertIn('viewing() === "effect" ? e.tools.filter(t => t.runs) : viewing() === "baseline" ? e.tools.filter(t => t.own) : e.tools', html)
        from callboard import baseline, catalog, policy
        bare = baseline.rows(tempfile.mkdtemp(dir=TMP))
        self.assertEqual((bare["tests"], [r for r in bare["checks"] if not r.get("unset")], bare["previews"]), ([], [], []))
        # (a check tool's findings where no callboard.toml says: measured from the code as it stands, said and never failed)
        self.assertEqual({(r["tool"], r["level"], r["source"]) for r in bare["checks"]}, {(t, "info", "measured on the first run") for t in ("webcheck", "typecheck", "buildcheck")})
        kept = self.project(self.BASE, **{"tests__test_a.py": "", "ruff.toml": "", "mypy.ini": "[mypy]\n"})
        rows = baseline.rows(kept)
        self.assertEqual([(r["name"], r["source"]) for r in rows["tests"]], [("failures", "the project's tests · Python")])
        self.assertIn(("errors", "typecheck", "ruff.toml (Ruff) · mypy.ini (mypy)"), [(r["name"], r["tool"], r["source"]) for r in rows["checks"]])
        self.assertFalse(any("always" in r["source"] for kind in rows.values() for r in kind))
        repo = self.project(self.BASE, **{"tests__test_a.py": ""})
        unit = next(e for e in catalog.entries(policy.Config(os.path.join(repo, "callboard.toml"), local=False), repo) if e["key"] == "unit")
        self.assertEqual([t["id"] for t in unit["tools"] if t["runs"]], ["python"])
        # Baseline lists the tools the project sets up itself: a settings file of its own (here Stylelint's)
        web = self.project(self.BASE, **{"web__a.css": "a{}", "web__a.html": "<!doctype html>", ".stylelintrc.json": "{}"})
        dhtml = next(e for e in catalog.entries(policy.Config(os.path.join(web, "callboard.toml"), local=False), web) if e["catalog"] == "dhtml")
        self.assertEqual([t["id"] for t in dhtml["tools"] if t["own"]], ["stylelint"])
        # a tool not ticked never runs, so it's never fetched: never said to be waiting to install
        self.assertFalse(next(t for t in dhtml["tools"] if t["id"] == "axe")["on"])
        self.assertIn("t.get && !t.fetched && !t.missing && (draft && t.option ? on : t.on !== false)", html)
        # each tool is Available (something here for it to check) or Not recommended, with why: this project has CSS and
        # HTML and no JavaScript; a Not recommended one is still the person's to add
        by = {t["id"]: t for t in dhtml["tools"]}
        self.assertEqual((by["stylelint"]["applies"], by["stylelint"]["why_not"], by["eslint"]["applies"]), (True, "", False))
        self.assertIn("for JavaScript: this project has none", by["eslint"]["why_not"])
        self.assertIn("jsconfig.json or tsconfig.json", by["typescript"]["why_not"])
        types = next(e for e in catalog.entries(policy.Config(os.path.join(web, "callboard.toml"), local=False), web) if e["key"] == "types")
        self.assertFalse(any(t["applies"] for t in types["tools"] if t["id"] in ("mypy", "govet")))
        # one that's on all the same (the person's call, or a file's) says so on its row: never on without a word; the
        # tools are listed the project's own first and those with nothing here last, and on My standard the
        # integrations this project has no use for come under the ones it has
        self.assertIn("const rank = (t) => t.applies === false ? 2 : t.own ? 0 : 1;", html)
        self.assertIn("const rows = toolOrder(e.tools.filter(isOn)).map(t => {", html)
        self.assertIn('if (!view && layer(CONFIG.local_only) === "standard") shown = [...shown.filter(e => onBoard(e) || e.found), ...shown.filter(e => !(onBoard(e) || e.found))];', html)
        for said in ('group("Available")', 'group("Not recommended")', 't.why_not + ". Add it anyway"', '"nothing to check here"', '"Not recommended: " + t.why_not + ". Turn it off with ×, or keep it."'):
            self.assertIn(said, html)
        self.assertIn(".picker .mi.pickhead{", css)

    def test_every_configuration_option_has_an_info_button(self):
        """Each option of an integration (a gate's rule, a setting, a browser target, its name, key and command on the
        board) has an info button, the first thing in its row, that says what the option is in a popover of the
        browser's own (the popover attribute: the top layer; the page's own bubble where a browser has none) — and the
        page checks' template holds every project's pages to the same (info_popovers)."""
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        import re
        css = _read(os.path.join(DEVLIB, "devui.css"), encoding="utf-8")
        made = html[html.index("const INFO = new Map()"):html.index("const LEVEL_SAYS")]
        for said in ("row.prepend(h(\"button\"", 'class: "info"', '"aria-label": "About " + name', '"aria-controls": "infopop"', 'POP.setAttribute("popover", "manual")',
                     'if (typeof POP.showPopover === "function")', "pop.showPopover()", "POP.hidePopover()", 'if (ev.key === "Escape" && POPFOR) hideInfo();'):
            self.assertIn(said, made)
        self.assertNotIn("DRAFT._info", html)   # (no bubble drawn into the row: nothing in it moves)
        self.assertIn("reattachInfo();", html[html.index("function render()"):html.index("const ICONS")])
        self.assertIn(".infopop[popover]{", _read(os.path.join(DEVLIB, "ui", "theme", "static", "app.css"), encoding="utf-8"))
        probes = _read(os.path.join(DEVLIB, "templates", "pagechecks", "pagechecks.js"), encoding="utf-8")
        for said in ('info_popovers: "has an info button that doesn\'t open a browser popover (the popover attribute)"', 'const SETTING_CHECKS = ["info_buttons", "info_popovers", "info_paragraphs", "revert_buttons", "no_default_words"];',
                     'x.matches(":popover-open")', 'if (want.has("info_popovers") && opened === false) say("info_popovers"'):
            self.assertIn(said, probes)
        # every builder of an option's row goes through it: none draws a row with a field and no info button
        for row in ('const row = (what, sub, body, pill) => withInfo(h("div", {class: "brow"}', 'const srow = (what, det, field) => withInfo(h("div", {class: "row"}',
                    'rows.push(withInfo(h("div", {class: "row"}', 'out.push(withInfo(h("div", {class: "rule"}'):
            self.assertIn(row, html)
        self.assertEqual(html.count('h("div", {class: "brow"}'), html.count('withInfo(h("div", {class: "brow"}'))
        # (a row that only shows something, with no field in it, has nothing to explain: every other is made by withInfo,
        # whichever integration's panel draws it and however many lines its code runs over — the Tour's once had none,
        # its field written on the line after its row's, where a look at the row's own line didn't see it)
        self.assertEqual(_bare_option_rows(html), [])
        tour = html[html.index("function tourPanel("):html.index("const save = async", html.index("function tourPanel("))]
        self.assertEqual(tour.count('withInfo(h("div", {class: "row"}'), tour.count('h("div", {class: "row"}') - tour.count('class: "det mono"'))   # (all but what a push runs: shown, not set)
        for said in ('"t:" + F.id + ":" + s.name, s.name.replace(/_/g, " "), ["Content", sentence(s.info)]', '"t:formula", "formula", ["Content", sentence(TOUR_FORMULA_INFO)]'):
            self.assertIn(said, tour)
        for name in re.findall(r'\brow\("([^"]+)"', html[html.index("function browserBase("):html.index("function toolsSec(")]):
            self.assertIn('"' + name + '": "', html[html.index("const BROW_INFO"):html.index("const SPEC_INFO")], name)
        for rule in (".info{", ".rule.ib{", ".brow.ib{"):
            self.assertIn(rule, css)

    def test_a_row_with_a_field_and_no_info_button_is_found(self):
        """The rule's own reading of the page's code (_bare_option_rows): a row with a field and no info button is
        found whether the field is on the row's line, the line after it, or handed in; one made by withInfo, and one
        that only shows something, are not."""
        field = 'h("input", {type: "text", "aria-label": "host"})'
        row = 'h("div", {class: "row"}, h("div", {class: "grow"}, h("div", {class: "what"}, "host")),'
        for code in (f"{row} {field});", f"{row}\n      {field});", f"{row}\n  // where it is (a comment, with a paren\n  h(\"select\", {{}}, ...opts));",
                     'h("div", {class: "row"}, h("div", {class: "grow"}, what), field);', f'h("div", {{class: "brow"}}, what,\n {field});',
                     f'h("div", {{class: "row wide"}}, what,\n\n {field});', f'out.push(h("div", {{class: "rule"}}, what,\n {field}));'):
            with self.subTest(code=code):
                self.assertEqual(len(_bare_option_rows("const x = " + code)), 1)
        for code in (f'withInfo({row}\n      {field}), "t:host", "host", ["Content", sentence(s.info)]);', 'h("div", {class: "row"}, h("div", {class: "grow"}, what),\n  h("div", {class: "det mono"}, "an input, said"));',
                     f'h("div", {{class: "arrow"}}, {field});'):
            with self.subTest(code=code):
                self.assertEqual(_bare_option_rows("const x = " + code), [])

    def test_every_setting_of_a_formula_says_what_it_is_and_where_to_find_it(self):
        """A Tour formula's settings are options of the Integrations page like any other: each has its info button's
        words (``info``: what it is and where to find it), the shipped ones and one of this computer's own alike — a
        formula with a setting that has none can't be used (callboard tool tour check says so), and the page is given
        each setting's."""
        import copy

        from callboard import tour

        for name in sorted(os.listdir(os.path.join(DEVLIB, "formulas"))):
            with open(os.path.join(DEVLIB, "formulas", name), "rb") as fh:
                good = tomllib.load(fh)
            self.assertEqual(tour.check(good, name[:-5]), [], name)
            for k, s in good["settings"].items():
                with self.subTest(formula=name, setting=k):
                    self.assertRegex(s["info"], r"^[A-Z].{60,}\.$")   # (a sentence or more: what it is, and where it's found)
                    for change in (lambda d, k=k: d["settings"][k].pop("info"), lambda d, k=k: d["settings"][k].update(info=" "), lambda d, k=k: d["settings"][k].update(info=7)):
                        data = copy.deepcopy(good)
                        change(data)
                        self.assertIn(f"[settings] {k}: needs info", "\n".join(tour.check(data, name[:-5])))
        got = tour.facts({}, {}, ROOT)
        self.assertEqual(sorted(f["id"] for f in got["formulas"]), sorted(n[:-5] for n in os.listdir(os.path.join(DEVLIB, "formulas"))))
        for f in got["formulas"]:
            self.assertTrue(f["settings"] and all(s["info"].strip() for s in f["settings"]), f["id"])

    def test_every_info_bubble_says_its_parts_in_labeled_paragraphs(self):
        """Every info bubble the page makes (withInfo, its one maker) says each of its parts in a paragraph of its own,
        led by its label in bold with a colon after it: Content first (what the option is), then, where they apply,
        what a rule's finding counts as (Failure, Warning, Note or Off), which way is stricter (Strictness) and where
        it's kept (Saved as). No bubble runs its parts together, and no option's own words carry a part of another
        (a label of their own); the page checks' template holds every project's bubbles to the same (info_paragraphs)."""
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        css = _read(os.path.join(DEVLIB, "devui.css"), encoding="utf-8")
        labels = ["Content", "Failure", "Warning", "Note", "Off", "Strictness", "Saved as"]
        self.assertIn("const INFO_LABELS = " + json.dumps(labels) + ";", html)
        self.assertIn('h("p", {class: "ipara"}, h("b", {class: "ilabel"}, label + ":"), " ", ...words.filter(has))', html)
        self.assertIn("INFO.set(key, infoParas(parts));", html)
        # each option's words said as a sentence: a capital first, a full stop last (where the words have neither)
        self.assertIn('return s ? s[0].toUpperCase() + s.slice(1) + (/[.!?]$/.test(s) ? "" : ".") : s;', html)
        for at in [m.start() for m in re.finditer(r'\["Content", (?!")', html)]:   # (each bubble's Content part; not INFO_LABELS)
            said = html[at:html.index("]", at + 12) + 1]
            self.assertRegex(said, r'^\["Content", (sentence\(|SPEC_INFO\[)', said)   # (made a sentence, or one already: SPEC_INFO's)
        for k, v in re.findall(r'^\s+"([^"]+)": "((?:[^"\\]|\\.)*)",$', html[html.index("const SPEC_INFO = {"):html.index("\n};", html.index("const SPEC_INFO = {"))], re.M):
            self.assertRegex(v, r"^[A-Z].*\.$", k)
        self.assertIn(".infopop .ipara{margin:0}.infopop .ipara+.ipara{margin-top:", css)

        def args(at):   # the top-level arguments of the call whose "(" is at ``at``
            return _call_args(html, at)

        part = re.compile(rf'^\[\s*"({"|".join(labels)})",')
        calls = [m.end() - 1 for m in re.finditer(r"(?<!function )\bwithInfo\(", html)]
        self.assertGreaterEqual(len(calls), 10)
        for at in calls:
            parts = args(at)[3:]
            said = html[at - 40:at + 60]
            self.assertTrue(parts, said)   # (a bubble that says something)
            self.assertRegex(parts[0], r'^\[\s*"Content",', said)   # (what the option is, first)
            for p in parts:
                self.assertTrue(part.match(p) or re.fullmatch(r"LEVEL_SAYS\[[^\]]+\]", p), f"{p[:80]}: not a labeled part ({said})")
        # a rule's: its content, what its finding counts as, and where it's saved, in that order
        rule = [args(at) for at in calls if args(at)[1].startswith('"r:" + key')]
        self.assertEqual(len(rule), 1)
        self.assertEqual([_hit(re.match(r'^\[\s*"([^"]+)"|^(LEVEL_SAYS)', p)).group(1) or "LEVEL_SAYS" for p in rule[0][3:]], ["Content", "LEVEL_SAYS", "Saved as"])
        # what a finding counts as: its own label, then its words alone (none says its label again, or runs on)
        says = html[html.index("const LEVEL_SAYS = {"):]
        says = json.loads(re.sub(r"(\w+): \[", r'"\1": [', says[len("const LEVEL_SAYS = "):says.index("};") + 1]))
        self.assertEqual(says["fail"], ["Failure", "Shown in red, and the gate stops it."])
        self.assertEqual(says["warn"], ["Warning", "Shown in yellow, and the gate lets it through."])
        self.assertEqual(sorted(says), ["fail", "info", "off", "warn"])
        run_on = re.compile(rf"\b({'|'.join(labels)})\s*:|\bsaved as\b|shown in (red|yellow)|the gate (stops|lets)", re.I)
        for label, words in says.values():
            self.assertIn(label, labels)
            self.assertRegex(words, r"^[A-Z][^:]*\.$")   # (a sentence: its capital and its full stop)
        # the options' own words (each bubble's Content): none empty, none carrying another part with it
        from callboard import policy, toolsettings
        docs = [(f"{k}.{n}", s.doc) for k in policy.KIND_FILES for n, s in policy.schema(k).settings.items()]
        docs += [(f"{t}.{o['name']}", o.get("info", "")) for t, opts in toolsettings.OPTIONS.items() for o in opts]
        from callboard import tour
        docs += [(f"tour.{f['id']}.{s['name']}", s["info"]) for f in tour.facts({}, {}, ROOT)["formulas"] for s in f["settings"]]
        docs.append(("TOUR_FORMULA_INFO", _hit(re.search(r'^const TOUR_FORMULA_INFO = "((?:[^"\\]|\\.)*)";$', html, re.M)).group(1)))
        for table in ("BROW_INFO", "SPEC_INFO"):
            block = html[html.index(f"const {table} = {{"):]
            docs += [(f"{table}.{k}", v) for k, v in re.findall(r'^\s+"([^"]+)": "((?:[^"\\]|\\.)*)",$', block[:block.index("\n};")], re.M)]
        self.assertGreater(len(docs), 100)
        for name, doc in docs:
            self.assertTrue((doc or "").strip(), f"{name}: says nothing")
            self.assertNotRegex(doc, run_on, f"{name}: runs another part on in its own words")
        probes = _read(os.path.join(DEVLIB, "templates", "pagechecks", "pagechecks.js"), encoding="utf-8")
        for said in ('info_paragraphs: "has an info bubble that doesn\'t say each part in a paragraph of its own, led by its label and a colon"',
                     "if (want.has(\"info_paragraphs\") && parts) say(\"info_paragraphs\"", "if (look) await look();"):
            self.assertIn(said, probes)
        self.assertNotIn("info_paragraphs", _hit(re.search(r"const PROBE_SEVERITY = \{[^}]*\}", probes)).group(0))   # (an error: a test fails on it)

    def test_the_page_checks_find_a_bubble_that_runs_its_parts_together(self):
        """info_paragraphs, on a page drawn in Chromium: a bubble whose parts are each a labeled paragraph passes; one
        that runs them together, has a paragraph with no label, a label with no colon, or a sentence with no capital
        first, is found."""
        import html
        needs(command="node")()
        needs(tool="pages")()
        from callboard import checks
        folder, why = checks.packages("pages")
        if folder is None:
            self.fail(f"the page checks didn't run: {why}")
        good = '<p><b>Content:</b> The share of lines run.</p><p><b>Warning:</b> Shown in yellow, and the gate lets it through.</p><p><b>Saved as:</b> <span>[coverage.merge] x</span></p>'
        bubbles = {"Good": good, "Together": "<p><b>Content:</b> the share of lines run. Warning: shown in yellow. Saved as: x</p>",
                   "Loose": "the share of lines run.", "Unlabeled": "<p>the share of lines run.</p>", "Colonless": "<p><b>Content</b> the share.</p>",
                   "Twice": "<p><b>Content:</b> The share. <b>Saved as:</b> x</p>", "Small": "<p><b>Content:</b> the share of lines run.</p>"}
        rows = "".join(f'<div class="row"><button class="info" aria-label="About {n}" onclick="show(this, {html.escape(json.dumps(b))})">i</button>'
                       f'<label>{n} <input type="text" aria-label="{n}"></label><button aria-label="Revert {n}">↺</button></div>' for n, b in bubbles.items())
        with tempfile.TemporaryDirectory() as tmp:
            page = os.path.join(tmp, "page.html")
            with open(page, "w", encoding="utf-8") as fh:
                fh.write('<!doctype html><html lang="en"><body><div id="pop" popover="manual"></div>' + rows
                         + '<script>function show(b, t) { const p = document.getElementById("pop"); if (p.matches(":popover-open")) { p.hidePopover(); return; } p.innerHTML = t; p.showPopover(); }'
                         + 'document.addEventListener("keydown", (e) => { const p = document.getElementById("pop"); if (e.key === "Escape" && p.matches(":popover-open")) p.hidePopover(); });</script></body></html>')
            plan = os.path.join(tmp, "plan.json")
            with open(plan, "w", encoding="utf-8") as fh:
                json.dump({"pages": [{"url": "file://" + page, "label": "page"}], "probes": ["info_paragraphs"]}, fh)
            env = dict(os.environ, NODE_PATH=os.pathsep.join(p for p in (os.path.join(folder, "node_modules"), os.environ.get("NODE_PATH", "")) if p))
            got = subprocess.run(["node", os.path.join(DEVLIB, "templates", "pagechecks", "pagechecks.js"), plan, "--json"], capture_output=True, text=True, timeout=300, env=env)
            left = subprocess.run(["node", os.path.join(DEVLIB, "templates", "pagechecks", "pagechecks.js"), plan, "--json", "--skip=info_paragraphs"], capture_output=True, text=True, timeout=300, env=env)
            with open(plan, "w", encoding="utf-8") as fh:   # (and the plan's own "skip": callboard's Checks to leave out, as webcheck hands it)
                json.dump({"pages": [{"url": "file://" + page, "label": "page"}], "skip": ["info_paragraphs"]}, fh)
            skipped = subprocess.run(["node", os.path.join(DEVLIB, "templates", "pagechecks", "pagechecks.js"), plan, "--json"], capture_output=True, text=True, timeout=300, env=env)
        self.assertEqual([f["code"] for f in json.loads(left.stdout)["findings"] if f["code"] == "info_paragraphs"], [], left.stdout)
        self.assertEqual([f["code"] for f in json.loads(skipped.stdout)["findings"] if f["code"] == "info_paragraphs"], [], skipped.stdout)
        said = json.loads(got.stdout)
        self.assertNotIn("error", said, said)
        found = {_hit(re.match(r'"(\w+)', f["message"])).group(1): f for f in said["findings"]}
        self.assertEqual(sorted(found), ["Colonless", "Loose", "Small", "Together", "Twice", "Unlabeled"], said)
        self.assertTrue(all(f["severity"] == "error" and f["code"] == "info_paragraphs" for f in found.values()))
        self.assertIn("runs a second part on", found["Together"]["message"])
        self.assertIn("isn't in paragraphs", found["Loose"]["message"])
        self.assertIn("no bold label first", found["Unlabeled"]["message"])
        self.assertIn('the label "Content" with no colon', found["Colonless"]["message"])
        self.assertIn("runs a second part on", found["Twice"]["message"])
        self.assertIn('starts the "Content:" sentence with a small letter', found["Small"]["message"])

    def test_a_tools_own_settings_are_set_layer_by_layer(self):
        """A tool's own settings (callboard/toolsettings.py): each one of the tool's real settings. The project's are
        written into the file the tool reads (the package.json's key for it); Local's and my standard's are in
        callboard's files and laid over the project's when callboard runs the tool, Local over my standard."""
        import json
        import types

        from callboard import checks, schemas, toolsettings
        repo = self.project(self.BASE, **{"package.json": '{\n\t"name": "x"\n}\n'})
        self.assertEqual(toolsettings.write(repo, "", "stylelint_rules", "stylelint-config-standard"), "package.json")
        toolsettings.write(repo, "", "stylelint_skip", ["web/vendor/**", " "])
        text = _read(os.path.join(repo, "package.json"), encoding="utf-8")
        package = json.loads(text)
        self.assertEqual(package, {"name": "x", "stylelint": {"extends": ["stylelint-config-standard"], "ignoreFiles": ["web/vendor/**"]}})
        self.assertIn('\n\t"stylelint"', text)   # (written as the file is: its own indent kept)
        with self.assertRaises(ValueError):
            toolsettings.write(repo, "", "stylelint_rules", "something-else")
        cfg = types.SimpleNamespace(is_mine=False, local_only=False, own={}, standard={"dhtml": {"stylelint_rules": "stylelint-config-recommended", "eslint_scripts": "module"}},
                                    local={"dhtml": {"eslint_scripts": "script", "stylelint_rules": "not-one"}})
        own_files = toolsettings.files(repo, ("", package))
        self.assertEqual(own_files["stylelint"], (package["stylelint"], "package.json \u203a stylelint"))
        found = toolsettings.layers(cfg, "dhtml", own_files)
        self.assertEqual([x["layer"] for x in found], ["baseline", "mine", "standard"])   # (lowest first: the stricter of each holds, a tie the later's)
        eff = toolsettings.in_effect(found)
        # the project's Standard is stricter than my standard's Recommended, so it stands (mine's "not-one" is no value at
        # all); a fact about the code the project doesn't say is the first page's that says one
        self.assertEqual([(eff[k]["value"], eff[k]["from"], eff[k]["overruled"]) for k in ("stylelint_rules", "eslint_scripts")],
                         [("stylelint-config-standard", "baseline", ["standard"]), ("script", "mine", ["standard"])])
        self.assertEqual(eff["stylelint_skip"]["from"], "baseline")
        # what the run hands the tool: the project's own config with the layers over it; nothing made up where none speaks
        self.assertEqual(toolsettings.settings("stylelint", package["stylelint"], found), package["stylelint"])
        self.assertEqual(toolsettings.settings("eslint", None, found), {"sourceType": "script"})
        stricter = types.SimpleNamespace(is_mine=False, local_only=False, own={}, local={"dhtml": {"stylelint_skip_drop": ["web/vendor/**"], "stylelint_needless": True}},
                                         standard={"dhtml": {"stylelint_skip": ["more/**"]}})   # (a skips list of a page's own is no say: a page only takes away)
        over = toolsettings.layers(stricter, "dhtml", own_files)
        self.assertEqual(toolsettings.settings("stylelint", package["stylelint"], over), {"extends": ["stylelint-config-standard"], "ignoreFiles": [], "reportNeedlessDisables": True})
        self.assertEqual(toolsettings.in_effect(over)["stylelint_skip"]["removed"], {"web/vendor/**": "mine"})
        self.assertIsNone(toolsettings.settings("htmlvalidate", None, found))
        self.assertEqual(toolsettings.settings("stylelint", package["stylelint"], found[:1]), package["stylelint"])
        mine = types.SimpleNamespace(is_mine=True, local_only=False, own={}, standard=cfg.standard, local={})
        self.assertEqual([x["layer"] for x in toolsettings.layers(mine, "dhtml", own_files)], ["baseline", "standard"])   # (a project of mine: my standard laid over it, as over anyone's)
        # taken out again: the tool's table goes with its last setting
        toolsettings.write(repo, "", "stylelint_rules", None)
        toolsettings.write(repo, "", "stylelint_skip", [])
        self.assertEqual(json.loads(_read(os.path.join(repo, "package.json"), encoding="utf-8")), {"name": "x"})
        # each is a setting of the schema's (so every file may say it), shown under its tool and never in Settings
        for tool, options in toolsettings.OPTIONS.items():
            for o in options:
                held = schemas.TESTS if toolsettings.RUNNER[tool] == "unittests" else checks.SCHEMA   # (the test runners' are the unit tests' own)
                s = held.settings[o["name"]]
                self.assertEqual((s.of, s.tool, s.grade), (tool, toolsettings.RUNNER[tool], "union"))
                self.assertTrue(o["info"] and o["label"] and o["key"])
        self.assertIn('"stylelint-config-standard" = "41.0.0"', _read(os.path.join(DEVLIB, "tools.toml"), encoding="utf-8"))
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        sets = html[html.index("function toolArrow("):html.index("function toolList(")]
        for said in ('"aria-label": t.name + " settings"', 'api("/api/tool-setting"', "put(o.name, none ? \"\" : v)", '"Advanced"', "t.settings_file", "withInfo(", 'class: "revert"', 'role: "slider"', 'put(o.name + "_drop"'):
            self.assertIn(said, sets)
        self.assertIn("if (isRule(s) || s.of ||", html)

    def test_ruffs_and_pyrights_own_settings_are_written_where_each_reads_them(self):
        """Ruff's and pyright's own settings (callboard/toolsettings.py): the project's are written into the file each
        reads, as the project keeps it (ruff.toml, pyproject.toml's [tool.ruff], pyrightconfig.json), its comments and
        everything else left as they were; Local's and my standard's are laid over for a run (Ruff's --config, a
        settings file of the run's that extends the project's for pyright)."""
        import json
        import tomllib
        import types

        from callboard import toolsettings
        # one key of a TOML file set: nothing else moves
        text = '# mine\nline-length = 100   # wide\n\n[lint]\n# the rules\nselect = [\n    "E",  # errors\n    "F",\n]\nignore = ["E501"]\n'
        new = toolsettings.set_toml(text, "lint", "select", ["E", "W"])
        self.assertEqual(new, '# mine\nline-length = 100   # wide\n\n[lint]\n# the rules\nselect = ["E", "W"]\nignore = ["E501"]\n')
        self.assertEqual(toolsettings.set_toml(new, "", "line-length", 120).split("\n")[1], "line-length = 120")
        self.assertEqual(tomllib.loads(toolsettings.set_toml(new, "lint", "select", None)), {"line-length": 100, "lint": {"ignore": ["E501"]}})
        self.assertEqual(tomllib.loads(toolsettings.set_toml("[tool.black]\nx = 1\n", "tool.ruff", "line-length", 90)), {"tool": {"black": {"x": 1}, "ruff": {"line-length": 90}}})
        self.assertEqual(tomllib.loads(toolsettings.set_toml("[lint]\nselect = [\"E\"]\n", "", "line-length", 90)), {"line-length": 90, "lint": {"select": ["E"]}})
        # ruff.toml where the project keeps one (made where it keeps none)
        repo = self.project(self.BASE)
        self.assertEqual(toolsettings.files(repo)["ruff"], (None, "ruff.toml"))
        self.assertEqual(toolsettings.write(repo, "", "ruff_line", 100), "ruff.toml")
        toolsettings.write(repo, "", "ruff_rules", ["E", "F", "I"])
        toolsettings.write(repo, "", "ruff_skip", ["vendor"])
        self.assertEqual(tomllib.loads(_read(os.path.join(repo, "ruff.toml"), encoding="utf-8")), {"line-length": 100, "extend-exclude": ["vendor"], "lint": {"extend-select": ["E", "F", "I"]}})
        with self.assertRaises(ValueError):
            toolsettings.write(repo, "", "ruff_line", "wide")
        toolsettings.write(repo, "", "ruff_line", None)
        self.assertNotIn("line-length", _read(os.path.join(repo, "ruff.toml"), encoding="utf-8"))
        # pyproject.toml's [tool.ruff] where it keeps them there; rules said the older way (at the top) stay where they are
        py = self.project(self.BASE, **{"pyproject.toml": '[project]\nname = "x"\n\n[tool.ruff]\nextend-select = ["E"]   # old\n'})
        self.assertEqual(toolsettings.write(py, "", "ruff_rules", ["E", "B"]), "pyproject.toml")
        toolsettings.write(py, "", "ruff_line", 99)
        self.assertEqual(tomllib.loads(_read(os.path.join(py, "pyproject.toml"), encoding="utf-8")), {"project": {"name": "x"}, "tool": {"ruff": {"extend-select": ["E", "B"], "line-length": 99}}})
        # pyright's: pyrightconfig.json (made where there's none), and one with comments is never rewritten
        self.assertEqual(toolsettings.write(repo, "", "pyright_mode", "strict"), "pyrightconfig.json")
        toolsettings.write(repo, "", "pyright_skip", ["build"])
        self.assertEqual(json.loads(_read(os.path.join(repo, "pyrightconfig.json"), encoding="utf-8")), {"typeCheckingMode": "strict", "ignore": ["build"]})
        with open(os.path.join(py, "pyrightconfig.json"), "w", encoding="utf-8") as fh:
            fh.write('{\n  // mine\n  "typeCheckingMode": "basic"\n}\n')
        with self.assertRaises(ValueError):
            toolsettings.write(py, "", "pyright_mode", "strict")
        self.assertEqual(toolsettings.files(py)["pyright"], ({"typeCheckingMode": "basic"}, "pyrightconfig.json"))
        # the layers: the project's files, this computer's, my standard's; the stricter of each holds, and what callboard's
        # two change is laid over for a run. Rules add up; a longer line and a looser mode than the project's are saved and
        # don't hold (overruled); a skip is only ever taken away
        cfg = types.SimpleNamespace(is_mine=False, local_only=False, own={}, standard={"types": {"ruff_line": 120, "pyright_mode": "basic", "ruff_rules": ["B"]}},
                                    local={"types": {"ruff_rules": ["E", "W"], "ruff_line": "wide", "ruff_skip_drop": ["vendor"]}})
        found = toolsettings.layers(cfg, "types", toolsettings.files(repo))
        eff = toolsettings.in_effect(found)
        self.assertEqual((eff["ruff_rules"]["value"], eff["ruff_rules"]["sources"]), (["E", "F", "I", "W", "B"], {"E": "baseline", "F": "baseline", "I": "baseline", "W": "mine", "B": "standard"}))
        self.assertEqual([(eff[k]["value"], eff[k]["from"], eff[k]["overruled"]) for k in ("ruff_line", "pyright_mode")], [(88, "default", ["standard"]), ("strict", "baseline", ["standard"])])   # (88: Ruff's own, with the file saying none)
        self.assertEqual((eff["ruff_skip"]["value"], eff["ruff_skip"]["removed"]), ([], {"vendor": "mine"}))
        self.assertEqual(toolsettings.overrides("ruff", found), {"lint.extend-select": ["E", "F", "I", "W", "B"], "extend-exclude": []})
        self.assertEqual(toolsettings.overrides("pyright", found), {})
        shorter = types.SimpleNamespace(is_mine=False, local_only=False, own={"types": {"ruff_line": 60}}, standard={"types": {"ruff_line": 79}}, local={})
        # (callboard.toml's own say of a tool that has a file of its own is no layer: the project's is the tool's file)
        self.assertEqual(toolsettings.overrides("ruff", toolsettings.layers(shorter, "types", toolsettings.files(repo))), {"line-length": 79})
        self.assertEqual([toolsettings.toml_value(v) for v in (120, "a", ["E", "W"])], ["120", '"a"', '["E", "W"]'])
        tool = _read(os.path.join(DEVLIB, "typecheck.py"), encoding="utf-8")
        for said in ('extra += ["--config", f"{k} = {toolsettings.toml_value(v)}"]', '{"extends": "./" + base}', '["--project", laid]', "os.unlink(laid)"):
            self.assertIn(said, tool)
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        self.assertIn('o.kind === "number" ? h("input", {type: "number"', html)   # (a fact that's a number: typed)
        # ShellCheck's: .shellcheckrc, a line for each key (every other line left as it was); laid over as its own flags
        with open(os.path.join(repo, ".shellcheckrc"), "w", encoding="utf-8") as fh:
            fh.write("# ours\ndisable=SC1091\nsource-path=SCRIPTDIR\ndisable=SC2034 # two\n")
        self.assertEqual(toolsettings.files(repo)["shellcheck"], ({"disable": ["SC1091", "SC2034"], "source-path": "SCRIPTDIR"}, ".shellcheckrc"))
        self.assertEqual(toolsettings.write(repo, "", "shellcheck_disable", ["SC2086"]), ".shellcheckrc")
        toolsettings.write(repo, "", "shellcheck_shell", "sh")
        self.assertEqual(_read(os.path.join(repo, ".shellcheckrc"), encoding="utf-8"), "# ours\ndisable=SC2086\nsource-path=SCRIPTDIR\nshell=sh\n")
        toolsettings.write(repo, "", "shellcheck_disable", None)
        self.assertEqual(_read(os.path.join(repo, ".shellcheckrc"), encoding="utf-8"), "# ours\nsource-path=SCRIPTDIR\nshell=sh\n")
        cfg = types.SimpleNamespace(is_mine=False, local_only=False, own={}, standard={}, local={"build": {"shellcheck_shell": "bash", "shellcheck_enable": ["require-variable-braces"]}})
        # (the shell is a fact, and the project's stands; a check turned on is added)
        self.assertEqual(toolsettings.overrides("shellcheck", toolsettings.layers(cfg, "build", toolsettings.files(repo))), {"enable": ["require-variable-braces"]})
        # actionlint's: .github/actionlint.yaml, by an editor that changes the one list and leaves every other line; a
        # shape it isn't sure of is never rewritten. Callboard's layers are added to the project's lists for a run
        src = "# ours\nself-hosted-runner:\n  # mine\n  labels:\n    - linux.big   # the big one\n    - \"gpu\"\n\npaths:\n  a/**:\n    ignore:\n      - 'x.+'\n"
        self.assertEqual((toolsettings.yaml_list(src, ["self-hosted-runner", "labels"]), toolsettings.yaml_list(src, ["config-variables"])), (["linux.big", "gpu"], None))
        new = toolsettings.set_yaml_list(src, ["self-hosted-runner", "labels"], ["a", "b c"])
        self.assertEqual(new, "# ours\nself-hosted-runner:\n  # mine\n  labels:\n    - \"a\"\n    - \"b c\"\n\npaths:\n  a/**:\n    ignore:\n      - 'x.+'\n")
        self.assertEqual(toolsettings.set_yaml_list(new, ["self-hosted-runner", "labels"], None), "# ours\n\npaths:\n  a/**:\n    ignore:\n      - 'x.+'\n")
        self.assertEqual(toolsettings.set_yaml_list("", ["self-hosted-runner", "labels"], ["a"]), 'self-hosted-runner:\n  labels:\n    - "a"\n')
        self.assertEqual(toolsettings.set_yaml_list("config-variables: [A, 'B']\nx: 1\n", ["config-variables"], ["C"]), 'config-variables:\n  - "C"\nx: 1\n')
        for unsure in ("config-variables: &a [A]\n", "self-hosted-runner: {labels: [a]}\n", "config-variables:\n  - {a: 1}\n"):
            with self.assertRaises(ValueError, msg=unsure):
                toolsettings.set_yaml_list(unsure, ["config-variables"], ["X"])
                toolsettings.set_yaml_list(unsure, ["self-hosted-runner", "labels"], ["X"])
        self.assertEqual(toolsettings.write(repo, "", "actionlint_variables", ["OTHER"]), os.path.join(".github", "actionlint.yaml"))
        self.assertEqual(toolsettings.files(repo)["actionlint"], ({"config-variables": ["OTHER"]}, os.path.join(".github", "actionlint.yaml")))
        self.assertEqual(toolsettings.actionlint_laid(repo, {"config-variables": ["OTHER", "MORE"], "self-hosted-runner.labels": ["big"]}),
                         'config-variables:\n  - "OTHER"\n  - "MORE"\n\nself-hosted-runner:\n  labels:\n    - "big"\n')
        # go vet has no file of its own, only flags: its settings are callboard's files' at every layer (callboard.toml's
        # the Project tab's), and callboard.toml's own say of any tool's is a layer over the tool's file
        with self.assertRaises(ValueError):
            toolsettings.write(repo, "", "govet_skip", ["printf"])
        cfg = types.SimpleNamespace(is_mine=True, local_only=False, defaults=False, own={"types": {"govet_skip": ["printf", "copylocks"], "ruff_line": 90}}, standard={},
                                    local={"types": {"govet_tags": ["e2e"], "govet_skip_drop": ["printf"]}})
        found = toolsettings.layers(cfg, "types", toolsettings.files(repo))
        self.assertEqual([x["layer"] for x in found], ["baseline", "project", "mine"])
        self.assertEqual((toolsettings.overrides("govet", found), toolsettings.overrides("ruff", found)), ({"skip": ["copylocks"], "tags": ["e2e"]}, {}))
        for said in ('f"-tags={\',\'.join(over[\'tags\'])}"', 'f"-{name}=false" for name in over.get("skip") or []'):
            self.assertIn(said, tool)
        self.assertIn('const own = now === "project" && !o.held;', html)
        build = _read(os.path.join(DEVLIB, "buildcheck.py"), encoding="utf-8")
        # (ShellCheck's own flags only add to its file, so a layer is laid over as a file of the run's, taken away after)
        for said in ('["-config-file", laid] if laid else []', 'toolsettings.LAID_FILE["shellcheck"].format(files["shellcheck"])', 'toolsettings.flags("shellcheck", tool_layers)'):
            self.assertIn(said, build)

    def test_the_linters_own_settings_are_written_where_each_keeps_them(self):
        """The linters' own settings (flake8, pylint, black, isort, pydocstyle, bandit, mypy; hadolint): each written
        where the project keeps that tool's settings — the first of the tool's own places that has any, else the first
        it looks in — one line of an INI file or one key of pyproject.toml, the rest left as it was. Callboard's layers
        are laid over as the tool's own flags."""
        import tomllib
        import types

        from callboard import toolsettings
        repo = self.project(self.BASE, **{"setup.cfg": "[metadata]\nname = x\n\n[flake8]\n# ours\nmax-line-length = 100\nextend-ignore =\n    E203,\n    W503\n\n[isort]\nprofile = black\n",
                                          "pyproject.toml": '[project]\nname = "x"\n\n[tool.pylint.format]\nmax-line-length = 120\n\n[tool.pydocstyle]\nconvention = "google"\n'})
        own = toolsettings.files(repo)
        self.assertEqual((own["flake8"][1], own["isort"][1], own["pylint"][1], own["pydocstyle"][1], own["black"][1], own["mypy"], own["bandit"][1]),
                         ("setup.cfg [flake8]", "setup.cfg [isort]", "pyproject.toml [tool.pylint]", "pyproject.toml [tool.pydocstyle]", "pyproject.toml [tool.black]", (None, "mypy.ini [mypy]"), ".bandit [bandit]"))
        found = toolsettings.in_effect(toolsettings.layers(None, "types", own))
        self.assertEqual({k: v["value"] for k, v in found.items()}, {"flake8_line": 100, "flake8_ignore": ["E203", "W503"], "pylint_line": 120, "isort_profile": "black", "pydocstyle_convention": "google"})
        for name, value in (("flake8_line", 90), ("flake8_ignore", ["E501"]), ("pylint_disable", ["C0114", "R"]), ("pylint_line", 99), ("black_line", 100), ("isort_skip", ["mig/*"]),
                            ("pydocstyle_ignore", ["D100", "D107"]), ("bandit_skips", ["B101"]), ("mypy_strict", True), ("mypy_report_missing", False), ("hadolint_ignored", ["DL3008"]),
                            ("hadolint_fails", "info"), ("flake8_complexity", 10), ("pylint_score", 8)):
            toolsettings.write(repo, "", name, value)
        self.assertEqual(_read(os.path.join(repo, "setup.cfg"), encoding="utf-8"),
                         "[metadata]\nname = x\n\n[flake8]\n# ours\nmax-line-length = 90\nextend-ignore = E501\nmax-complexity = 10\n\n[isort]\nprofile = black\nextend_skip_glob = mig/*\n")
        self.assertEqual(tomllib.loads(_read(os.path.join(repo, "pyproject.toml"), encoding="utf-8"))["tool"],
                         {"pylint": {"format": {"max-line-length": 99}, "messages_control": {"disable": ["C0114", "R"]}, "main": {"fail-under": 8}}, "pydocstyle": {"convention": "google", "add-ignore": "D100,D107"}, "black": {"line-length": 100}})
        self.assertEqual((_read(os.path.join(repo, "mypy.ini"), encoding="utf-8"), _read(os.path.join(repo, ".bandit"), encoding="utf-8"), _read(os.path.join(repo, ".hadolint.yaml"), encoding="utf-8")),
                         ("[mypy]\nstrict = true\nignore_missing_imports = true\n", "[bandit]\nskips = B101\n", 'ignored:\n  - "DL3008"\nfailure-threshold: info\n'))
        toolsettings.write(repo, "", "mypy_strict", None)
        self.assertEqual(toolsettings.files(repo)["mypy"][0], {"ignore_missing_imports": "true"})
        with self.assertRaises(ValueError):
            toolsettings.write(repo, "", "isort_profile", "mine")
        # the layers over them: a flag where the tool's flag takes the file's place (flake8's, isort's: a list emptied is
        # the flag with nothing after it), a settings file of the run's own where its flags could only add (mypy, pylint,
        # hadolint). Local's longer pylint line is looser than the project's: saved, said, and not what holds
        cfg = types.SimpleNamespace(is_mine=True, local_only=False, defaults=False, own={"types": {"bandit_severity": "medium"}}, standard={},
                                    local={"types": {"flake8_line": 60, "flake8_ignore_drop": ["E501"], "isort_skip_drop": ["mig/*"], "mypy_strict": True, "mypy_report_missing": True,
                                                     "pylint_disable_drop": ["R"], "pylint_line": 130},
                                           "build": {"hadolint_ignored_drop": ["DL3008"], "hadolint_fails": "style"}})
        laid = toolsettings.layers(cfg, "types", toolsettings.files(repo))
        self.assertEqual({t: toolsettings.flags(t, laid) for t in toolsettings.HOMES if t != "python"},
                         {"mypy": [], "flake8": ["--max-line-length=60", "--extend-ignore="], "pylint": [], "black": [], "isort": ["--extend-skip-glob="], "pydocstyle": [], "bandit": ["--severity-level=medium"]})
        self.assertEqual(toolsettings.looser(cfg, "types", toolsettings.files(repo)), [("pylint_line", "it's looser than 99, which holds: a setting can only be made stricter")])
        made = {}
        for tool, layers_ in (("mypy", laid), ("pylint", laid), ("hadolint", toolsettings.layers(cfg, "build", toolsettings.files(repo)))):
            rel = toolsettings.laid_file(repo, tool, layers_)
            made[tool] = (rel, _read(os.path.join(repo, rel), encoding="utf-8"))
            os.unlink(os.path.join(repo, rel))
        self.assertEqual(made["mypy"], (f".callboard-mypy-{os.getpid()}.ini", "[mypy]\nignore_missing_imports = false\nstrict = true\n"))
        self.assertEqual(tomllib.loads(made["pylint"][1])["tool"]["pylint"], {"format": {"max-line-length": 99}, "messages_control": {"disable": ["C0114"]}, "main": {"fail-under": 8}})
        self.assertEqual(made["hadolint"], (f".callboard-hadolint-{os.getpid()}.yaml", "failure-threshold: style\n"))
        self.assertEqual(toolsettings.laid_file(repo, "mypy", laid[:1]), "")   # (no layer changes anything: the run goes as the project has it)

    def test_the_rest_of_the_tools_have_their_own_settings_too(self):
        """TypeScript's (the project's jsconfig.json or tsconfig.json, laid over as tsc's flags), axe-core's (no file of
        its own: callboard's files', handed to its run), the page checks' (tests/pagechecks.json) and the test
        runners' (pytest's in the file the project keeps them in, as pytest's own arguments; go test's flags)."""
        import json
        import types

        from callboard import checks, schemas, toolsettings
        repo = self.project(self.BASE, **{"jsconfig.json": '{\n  "include": ["web/*.js"]\n}\n', "pytest.ini": "[pytest]\ntestpaths = tests other\n"})
        self.assertEqual(toolsettings.write(repo, "", "typescript_strict", False), "jsconfig.json")   # (on, as TypeScript has it unset: the project's to turn off)
        self.assertEqual(json.loads(_read(os.path.join(repo, "jsconfig.json"), encoding="utf-8")), {"include": ["web/*.js"], "compilerOptions": {"strict": False}})
        toolsettings.write(repo, "", "typescript_strict", None)
        self.assertEqual(json.loads(_read(os.path.join(repo, "jsconfig.json"), encoding="utf-8")), {"include": ["web/*.js"]})
        with open(os.path.join(repo, "jsconfig.json"), "w", encoding="utf-8") as fh:
            fh.write('{\n  // ours\n  "include": ["web/*.js"]\n}\n')
        with self.assertRaises(ValueError):   # (a file with comments is never rewritten)
            toolsettings.write(repo, "", "typescript_strict", True)
        self.assertEqual(toolsettings.write(repo, "", "pages_skip", ["info_buttons", "info_popovers"]), os.path.join("tests", "pagechecks.json"))
        toolsettings.write(repo, "", "pages_wait", 6000)
        self.assertEqual(json.loads(_read(os.path.join(repo, "tests", "pagechecks.json"), encoding="utf-8")), {"skip": ["info_buttons", "info_popovers"], "live_wait": 6000})
        for held in ("axe_standard", "gotest_race"):   # (no file of their own)
            with self.assertRaises(ValueError):
                toolsettings.write(repo, "", held, None if held == "axe_standard" else True)
        self.assertEqual(toolsettings.HELD, {"govet", "axe", "go"})
        # a runner's settings are said as its own (pytest's, on the row named Python)
        self.assertEqual(toolsettings.NAMED, {"python": "pytest", "go": "go test"})
        self.assertIn("const whose = t.settings_of || t.name", _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8"))
        # pytest's: its lists as pytest splits them (folders by spaces, a filter a line)
        self.assertEqual(toolsettings.files(repo)["python"], ({"testpaths": "tests other"}, "pytest.ini [pytest]"))
        toolsettings.write(repo, "", "pytest_paths", ["tests"])
        toolsettings.write(repo, "", "pytest_warnings", "deprecations")   # (the warnings that fail a test: a rung; the ones let through: a list; one key of pytest's)
        toolsettings.write(repo, "", "pytest_ignores", ["ignore::UserWarning"])
        toolsettings.write(repo, "", "pytest_markers", True)
        self.assertEqual(_read(os.path.join(repo, "pytest.ini"), encoding="utf-8"), "[pytest]\ntestpaths = tests\nfilterwarnings =\n    error::DeprecationWarning\n    ignore::UserWarning\naddopts = --strict-markers\n")
        cfg = types.SimpleNamespace(is_mine=True, local_only=False, defaults=False, standard={},
                                    own={"dhtml": {"axe_standard": "wcag2aa", "axe_skip": ["region", "color-contrast"]}, "unit": {"gotest_long": False}},
                                    local={"unit": {"pytest_paths": ["other"], "pytest_warnings": "all", "pytest_ignores_drop": ["ignore::UserWarning"], "gotest_race": True, "gotest_tags": ["slow", "e2e"]},
                                           "dhtml": {"typescript_checkjs": True, "axe_skip_drop": ["region"], "axe_standard": "wcag2a", "pages_wait": 9000, "pages_skip_drop": ["info_popovers"]}})
        unit = toolsettings.layers(cfg, "unit", toolsettings.files(repo))
        # (where the tests are is a fact, the project's: Local's other folder doesn't hold; every warning fails, none let through)
        self.assertEqual((toolsettings.flags("python", unit), toolsettings.flags("go", unit)), (["-o", "filterwarnings=error"], ["-short", "-race", "-tags=slow,e2e"]))
        cfg.local["unit"]["gotest_long"] = True   # (the long tests run again: stricter than the project's quick path)
        self.assertEqual(toolsettings.flags("go", toolsettings.layers(cfg, "unit", toolsettings.files(repo))), ["-race", "-tags=slow,e2e"])
        web = toolsettings.layers(cfg, "dhtml", toolsettings.files(repo))
        eff = toolsettings.in_effect(web)
        self.assertEqual((toolsettings.flags("typescript", web), toolsettings.overrides("axe", web)), (["--checkJs"], {"standard": "wcag2aa", "skip": ["color-contrast"]}))
        self.assertEqual([(eff[k]["value"], eff[k]["from"], eff[k]["overruled"]) for k in ("pages_wait", "pages_skip", "axe_standard")],
                         [(9000, "mine", []), (["info_buttons"], "mine", []), ("wcag2aa", "project", ["mine"])])
        # the test runners' are the tests' schema's; every other tool's the checks'
        self.assertEqual(sorted(k for k, s in schemas.TESTS.settings.items() if s.of), ["gotest_fresh", "gotest_long", "gotest_race", "gotest_shuffle", "gotest_tags", "pytest_config", "pytest_ignores", "pytest_ignores_drop", "pytest_markers", "pytest_paths", "pytest_warnings"])
        self.assertFalse([k for k, s in checks.SCHEMA.settings.items() if s.of in ("python", "go")])
        harness = _read(os.path.join(DEVLIB, "webcheck.js"), encoding="utf-8")
        for said in ("...((JOB.flags || {}).typescript || [])", "globalThis.axe.run(globalThis.document, opts)", 'opts.runOnly = { type: "tag", values: AXE_TAGS[said.standard] }', "[id, { enabled: false }]"):
            self.assertIn(said, harness)
        runner = _read(os.path.join(DEVLIB, "unittests.py"), encoding="utf-8")
        for said in ('toolsettings.flags("python", tool_layers, positional=not args) if install.uses_pytest(ROOT) else []', 'toolsettings.flags("go", tool_layers)', "*laid, \"./...\"]"):
            self.assertIn(said, runner)

    def test_my_standard_says_how_hard_its_own_check_is_held(self):
        """The My standard check (callboard adds it in my own projects: no file's, never "this computer's own") is held
        as my standard says in its [mine.mystandard.<gate>], a warning where it says nothing; the tab sets its gates."""
        from callboard import catalog, policy, standard
        standard.check_rules({"mine": {"mystandard": {"push": {"short": "fail", "missing": "warn"}, "release": {"github": True, "missing": "fail"}}}})
        for bad in ({"mine": {"mystandard": {"push": {"other": "fail"}}}}, {"mine": {"mystandard": {"push": {"short": "loud"}}}},
                    {"mine": {"mystandard": {"sometime": {}}}}, {"others": {"mystandard": {"push": {"short": "fail"}}}}):
            with self.assertRaises(policy.ConfigError, msg=str(bad)):
                standard.check_rules(bad)
        # its own rules are how it's held: never something the project is said to fall short of
        short, _ = standard.shortfalls({"integrations": {"mystandard": dict(standard.CHECK)}, "mystandard": {"push": {"short": "warn"}}}, {"mystandard": {"push": {"short": "fail"}}})
        self.assertEqual(short, [])
        text = _read(os.path.join(DEVLIB, "policy.py"), encoding="utf-8")
        self.assertIn("standard.CHECK_ID: said or standard.CHECK_RULES", text)
        self.assertIn("standard.check_rules(data)", _read(os.path.join(DEVLIB, "devui.py"), encoding="utf-8"))
        entry = catalog._entry({}, "", {"id": "mystandard", "title": "My standard", "kind": "mystandard", "cmd": standard.CHECK["cmd"], "local": True, "standard": False,
                                        "enabled": True, "ready": True, "letter": "m", "after": [], "requires": []}, {}, {}, self.project(self.BASE), False)
        self.assertEqual((entry["local"], entry["mycheck"]), (False, True))
        self.assertNotIn("callboard.local.toml", entry["why_not"])
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        for said in ('function stdBrings(id) { if (id === MYCHECK) return true;', 'if (id === MYCHECK) return "mine";', "if (ownStd && spec && id !== MYCHECK)",
                     'disabled: (e.mycheck ? true : std', 'e.mycheck ? tag("t-info", "in your own projects")', '"none set: a warning"'):
            self.assertIn(said, html)

    def test_a_project_is_mine_only_once_it_has_a_callboard_toml(self):
        """A project I call mine (marked, or its remote) is held as mine only once it has a callboard.toml: until then it
        carries no settings to check against my standard, so it's held as anyone's (my standard on the lines I change).
        It's no rule of the My standard check's (there's none for a missing file): Start Project Config offers to fill
        the new file from my standard, with the test templates that have something to test."""
        from callboard import standard, templates
        bare = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        std = {"standard": {"projects": {bare: True}}}
        self.assertEqual((standard.claimed(bare, std)[0], standard.mine(bare, std)[0], standard.unset(bare, std)), (True, False, True))
        self.assertIn("no callboard.toml yet", standard.mine(bare, std)[1])
        with open(os.path.join(bare, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write("[config]\nversion = 2\n")
        self.assertEqual((standard.mine(bare, std)[0], standard.unset(bare, std)), (True, False))
        self.assertEqual(standard.unset(os.path.realpath(tempfile.mkdtemp(dir=TMP)), std), False)   # (not one I call mine: nothing to say)
        self.assertNotIn("unset", standard.CHECK_RULES["push"])
        self.assertNotIn("unset", standard.SCHEMA.settings)
        self.assertNotIn("unset_up", _read(os.path.join(DEVLIB, "policy.py"), encoding="utf-8"))
        # every shared test of my standard, in every project: none left out but in callboard.toml, with the reason
        self.assertNotIn("applies", dir(templates))
        ui = _read(os.path.join(DEVLIB, "devui.py"), encoding="utf-8")
        for said in ('if q.get("fill"):', "policy.stricter(data, {k: v for k, v in over.items() if k != standard.CHECK_ID})[0]", 'if not t.get("error") and templates.sync(self.root, name):',
                     '"unset": standard.unset(self.root, got)'):
            self.assertIn(said, ui)
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        for said in ("function unsetBanner()", '"This project is yours and has no callboard.toml."', '"Fill it from my standard"', 'api("/api/project-file", {fill: !!MAKING.fill})', "function makeCard()"):
            self.assertIn(said, html)
        # only what applies here is taken on, or asked: TypeScript, where the project keeps no jsconfig.json, is neither
        # written into the new file nor a shortfall of my standard (a tool that has something here to check still is)
        self.assertIn('if t.get("applies") is False:', ui)
        # (my standard's rules and its tools' settings aren't checked in my own projects: they hold, laid over the project's)
        self.assertIn("short, missing = ([], standard.shortfalls(self._under(cfg), standard.overlay(self.root, got))[1]) if mine else ([], [])", ui)
        made = html[html.index("function makeProject()"):html.index("function unsetBanner()")]
        self.assertNotIn("confirm(", made)   # (one step, on the page: no browser box, then another, to click through)
        for said in ("makeCard(),",):
            self.assertIn(said, html)

    def test_what_opens_and_closes_has_its_control_on_the_left(self):
        """The convention: whatever opens and closes (an integration's row, a gate, a folded section, the browser
        targets' More) has its arrow first, on the left — never a Show/Hide button or an arrow at the right end."""
        import re
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        css = _read(os.path.join(DEVLIB, "devui.css"), encoding="utf-8")
        # a folded section: its arrow is drawn before its heading; no summary draws one after, but a drop-down list's
        self.assertIn('.fold>summary::before{content:"›"', css)
        self.assertEqual(re.findall(r"([^{}\n]*)summary::after", css), [".multi "])
        # each arrow in the page is in a box whose arrow the stylesheet puts first, or is that box's first child
        left = {"catrow": ".catrow>.chev{order:-1", "gclosed": ".gclosed .chev{order:-1}", "bmore": None, "tset": None}
        arrows = [m.start() for m in re.finditer(r'class: "chev"', html)]
        self.assertGreaterEqual(len(arrows), 4)
        for at in arrows:
            box = re.findall(r'class: "(catrow|gclosed|bmore|tset)\b', html[:at])[-1]
            near = max(html.rfind('class: "' + name, 0, at) for name in left)
            self.assertLess(at - near, 2500, html[at - 80:at + 40])   # (the arrow is in one of them: none strays elsewhere)
            if left[box]:
                self.assertIn(left[box], css)
            else:
                self.assertRegex(html[near:at + 13], r'^class: "(bmore|tset)"(?:(?!h\("span")[\s\S])*h\("span", \{class: "chev"$')
        # nothing opens with a worded or right-hand toggle: no Show/Hide pair, no arrow written into a label
        self.assertNotRegex(html, r'\? "Hide" : "Show"|\? "Show" : "Hide"')
        self.assertNotRegex(html, r'"[^"\n]*[▸▾▴▶▼]"')
        # every other thing that opens (aria-expanded) leads with its sign too: a + before its words
        for m in re.finditer(r'class: "addr", "aria-expanded"[^\n]*\n\s*h\("span", \{class: "(\w+)"', html):
            self.assertEqual(m.group(1), "plus")

    def test_the_baseline_is_the_floor_and_mine_is_saved_beside_the_projects(self):
        """What the project's own tools hold (callboard/baseline.py: a failing test, coverage's fail_under, pytest's
        warnings as errors) is under the file's rules at every gate; the page shows it, and saves this computer's own
        to callboard.local.toml, add only."""
        from callboard import baseline, devui, policy
        repo = self.project(self.BASE, **{"tests__test_a.py": ""})
        with open(os.path.join(repo, ".coveragerc"), "w", encoding="utf-8") as fh:
            fh.write("[report]\nfail_under = 80\n")
        with open(os.path.join(repo, "pytest.ini"), "w", encoding="utf-8") as fh:
            fh.write("[pytest]\nfilterwarnings =\n    error\n    ignore::DeprecationWarning\n")
        found = baseline.rows(repo)
        self.assertEqual([(r["name"], r["level"], r.get("tool")) for r in found["tests"]],
                         [("failures", "fail", None), ("warnings", "fail", None)])
        self.assertEqual((found["coverage"][2]["n"], found["coverage"][2]["source"]), (80.0, ".coveragerc · fail_under = 80"))
        self.assertEqual(baseline.table(found["coverage"]), {"unedited_every_line": "warn", "unedited_each_file": "warn", "every_line": {"fail": 80.0}})
        self.assertEqual(baseline.table(baseline.rows(tempfile.mkdtemp(dir=TMP))["coverage"]), {"unedited_every_line": "warn", "unedited_each_file": "warn"})   # (its own tests, before the edits)
        with open(os.path.join(repo, "callboard.toml"), "rb") as fh:
            data = tomllib.load(fh)
        data["integrations"]["unit"] = {"kind": "tests", "cmd": "true"}
        data["integrations"]["cov"] = {"kind": "coverage", "cmd": "true"}
        data["unit"] = {"push": {"failures": "warn", "warnings": "info", "skipped": "info"}}
        data["cov"] = {"release": {"github": True, "every_line": {"fail": 70, "warn": 95}}, "merge": {"changed": {"fail": 90}}}
        page = devui.Data(runs=tempfile.mkdtemp(dir=TMP), root=repo)
        page.save_config({"data": data})
        cfg = policy.Config(os.path.join(repo, "callboard.toml"), local=False)
        r = cfg.rules("unit", policy.Context(rules="push"))
        self.assertEqual((r.level("failures"), r.level("warnings"), r.level("skipped")), ("fail", "fail", "info"))
        r = cfg.rules("cov", policy.Context(rules="release"))
        self.assertEqual((r.bars("every_line"), sorted(r.github("every_line"))), ({"fail": 80.0, "warn": 95}, ["fail", "warn"]))
        self.assertEqual(cfg.rules("cov", policy.Context(rules="merge")).bars("every_line"), {"fail": 80.0})   # (a gate that doesn't say it: the baseline's)
        got = page.config({})
        self.assertEqual(([r["name"] for r in got["baseline"]["unit"]], got["baseline"]["cov"][0]["n"], got["local_only"]), (["failures", "warnings"], 80.0, False))
        # what the page shows is what every run is held to: the same rows, by the same code, for every integration
        for i in cfg.integrations(all_=True):
            self.assertEqual(baseline.table(got["baseline"][i["id"]]), cfg.baseline(i["id"]), i["id"])
        # (unedited: a project with no callboard.toml's alone — one that has it holds coverage to its own rules)
        self.assertEqual([r["name"] for r in got["baseline"]["cov"]], ["every_line"])
        # mine: stricter is saved beside the project's and holds here; looser is refused, the file as it was
        saved = page.save_config({"data": {"cov": {"merge": {"changed": {"fail": 96}}}}, "file": "local"})
        self.assertEqual(os.path.basename(saved["path"]), "callboard.local.toml")
        self.assertEqual(policy.Config(cfg.path, local=True).rules("cov", policy.Context(rules="merge")).bars("changed"), {"fail": 96})
        self.assertEqual(policy.Config(cfg.path, local=False).rules("cov", policy.Context(rules="merge")).bars("changed"), {"fail": 90})
        with self.assertRaises(ValueError):
            page.save_config({"data": {"cov": {"merge": {"changed": {"fail": 50}}}}, "file": "local"})
        self.assertIn("96", _read(saved["path"], encoding="utf-8"))
        self.assertIn("96%", json.dumps(page.gates({"layer": "mine"})["grid"]))
        self.assertNotIn("96%", json.dumps(page.gates({})["grid"]))
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        for said in ("function layerPick(", "function floorsOf(", "function basePill(", 'file: "local"', '"/api/gates?layer="'):
            self.assertIn(said, html)

    def test_python_validations_tools_each_turned_on_or_off(self):
        """pyright and Ruff run unless [types] sets them false; mypy only where it's ticked; with all three off, nothing
        is checked and it says so."""
        from callboard import checks, policy, typecheck
        from callboard.checks import Outcome
        cfg = policy.Config(os.path.join(TMP, "callboard.toml"), {"config": {"version": 1}, "integrations": {"types": {"kind": "checks", "cmd": "callboard tool typecheck"}},
                                                                  "types": {"ruff": False}})
        rules = cfg.rules("types", policy.Context())
        self.assertEqual([checks.ticked(rules, t) for t in ("pyright", "ruff", "mypy")], [True, False, False])
        self.assertEqual([checks.ticked(None, t) for t in ("pyright", "ruff", "mypy")], [True, True, False])
        self.assertIn("pyright: on", rules.said())

        def go(on):
            ran = []
            def tool(name):
                return lambda *a: ran.append(name) or Outcome(name, "1", [])
            out = io.StringIO()
            with mock.patch.object(typecheck, "pyright", tool("pyright")), mock.patch.object(typecheck, "ruff", tool("ruff")), mock.patch.object(typecheck, "mypy", tool("mypy")), \
                    mock.patch.object(checks, "tool_rules", lambda tool: "rules"), mock.patch.object(checks, "ticked", lambda r, o: o in on), \
                    mock.patch.object(checks, "levels", lambda integration="", rules=None: None), mock.patch.object(sys, "argv", ["typecheck"]), \
                    mock.patch.object(sys, "stdout", out), mock.patch.dict(os.environ, {"PLEXCACHE_PROGRESS": "", "CALLBOARD_PROGRESS": ""}):
                rc = typecheck.main()
            return rc, sorted(ran), out.getvalue()
        self.assertEqual(go({"pyright", "ruff"})[:2], (0, ["pyright", "ruff"]))
        self.assertEqual(go({"pyright"})[:2], (0, ["pyright"]))
        rc, ran, said = go(set())
        self.assertEqual((rc, ran), (0, []))
        self.assertIn("every tool is turned off", said)


class AuditToolTests(unittest.TestCase):
    """The Security Audit block (callboard/audit.py): Ghostlight's report, said through the check tools' shared code and
    held to callboard.toml's [audit] rules; and what a run says where Ghostlight isn't on the computer."""

    REPORT = {"project": "p", "notes": ["2 files in no language"], "unread": [], "exit_code": 4, "outcomes": [
        {"name": "Findings", "facts": ["1 open finding"], "findings": [
            {"file": "app/login.py", "line": 12, "severity": "warning", "message": "F-1 high: the session never expires", "tag": "finding", "level": "warn"}]},
        {"name": "Coverage", "facts": ["40 lines no audit has seen"], "findings": [
            {"file": "app/new.py", "line": 0, "severity": "warning", "message": "40 lines no audit has seen", "tag": "unaudited", "level": "warn"}]},
        {"name": "Publishing", "facts": ["1 thing to publish or release"], "findings": [
            {"file": "security", "line": 0, "severity": "information", "message": "1 public half held back until a release", "tag": "advisory", "level": "info"}]}]}

    def project(self, rules: str, report: dict | None = None) -> tuple[str, dict[str, str], str]:
        """A project whose Security Audit runs callboard's tool, a ``ghostlight`` that prints ``report`` and notes how it
        was asked, and the environment a run there has: (folder, env, the file ghostlight's arguments go to)."""
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        fake = os.path.join(folder, "bin")
        os.makedirs(fake)
        with open(os.path.join(folder, "report.json"), "w", encoding="utf-8") as fh:
            json.dump(self.REPORT if report is None else report, fh)
        with open(os.path.join(fake, "ghostlight"), "w", encoding="utf-8") as fh:
            fh.write(f'#!/bin/sh\necho "$*" >> {folder}/asked\ncat {folder}/report.json\nexit 4\n')
        os.chmod(os.path.join(fake, "ghostlight"), 0o755)
        with open(os.path.join(folder, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write('[config]\nversion = 2\n\n[integrations.audit]\ntitle = "Security Audit"\nkind = "audit"\ncmd = "callboard tool audit"\n\n' + rules)
        env = dict(os.environ, PATH=fake + os.pathsep + os.environ.get("PATH", ""), CALLBOARD_INTEGRATION="audit", XDG_STATE_HOME=os.path.join(folder, "state"))
        for k in ("PLEXCACHE_PROGRESS", "CALLBOARD_RULES", "CALLBOARD_GATE", "CALLBOARD_DIFF", "CALLBOARD_BASE", "GITHUB_ACTIONS"):
            env.pop(k, None)
        return folder, env, os.path.join(folder, "asked")

    def run_tool(self, folder: str, env: dict[str, str], *args: str) -> tuple[int, str]:
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "audit.py"), *args], cwd=folder, env=env, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        return got.returncode, got.stdout + got.stderr

    def test_ghostlights_report_is_held_to_the_projects_audit_rules(self):
        """Each of Ghostlight's findings is held at the level callboard.toml gives its rule (an open finding a failure
        here, whatever Ghostlight held it as; one held off not said), one of no rule of callboard's at Ghostlight's own;
        the release rules are asked for where they're held."""
        folder, env, asked = self.project('[audit.push]\nfindings = "fail"\nunaudited = "off"\n')
        rc, out = self.run_tool(folder, dict(env, CALLBOARD_RULES="push"))
        self.assertEqual(rc, 1, out)
        self.assertIn("F-1 high: the session never expires", out)
        self.assertIn("app/login.py:12", out)
        self.assertNotIn("40 lines no audit has seen\n", out.replace("Coverage", ""))   # (held off: its finding isn't said)
        self.assertIn("(2 files in no language)", out)
        self.assertEqual(_read(asked, encoding="utf-8").split("\n")[0], "check --json")   # (no release rule held: not asked for)
        folder, env, asked = self.project('[audit.push]\nfindings = "warn"\nunaudited = "warn"\nrelease_rules = "fail"\n')
        rc, out = self.run_tool(folder, dict(env, CALLBOARD_RULES="push"))
        self.assertEqual(rc, 4, out)   # (warnings: orange)
        self.assertEqual(_read(asked, encoding="utf-8").split("\n")[0], "check --json --release")
        clean = {"project": "p", "notes": [], "unread": [], "exit_code": 0, "outcomes": [{"name": "Findings", "facts": ["no open findings"], "findings": []}]}
        folder, env, _ = self.project('[audit.push]\nfindings = "fail"\n', clean)
        self.assertEqual(self.run_tool(folder, dict(env, CALLBOARD_RULES="push"))[0], 0)

    def test_without_ghostlight_a_run_says_so_and_never_passes_a_rule_held_as_a_failure(self):
        """Ghostlight isn't on this computer: told and nothing more (grey) where no audit rule is a failure; where one
        is, the block couldn't run (2) — never a pass for want of the tool. What it prints that's no report is said too."""
        folder, env, _ = self.project('[audit.push]\nfindings = "warn"\n')
        bare = dict(env, PATH=os.pathsep.join(p for p in env["PATH"].split(os.pathsep) if p != os.path.join(folder, "bin") and not os.path.isfile(os.path.join(p, "ghostlight"))), CALLBOARD_RULES="push")
        rc, out = self.run_tool(folder, bare)
        self.assertEqual((rc, "Ghostlight isn't on this computer" in out), (3, True), out)
        folder, env, _ = self.project('[audit.push]\nfindings = "fail"\n')
        bare = dict(bare, PATH=bare["PATH"])
        rc, out = self.run_tool(folder, bare)
        self.assertEqual((rc, "holds an audit rule as a failure" in out), (2, True), out)
        with open(os.path.join(folder, "report.json"), "w", encoding="utf-8") as fh:
            fh.write("no ghostlight.toml here\n")
        rc, out = self.run_tool(folder, dict(env, CALLBOARD_RULES="push"))
        self.assertEqual((rc, "Ghostlight check: no ghostlight.toml here" in out), (2, True), out)


class ReleaseToolTests(unittest.TestCase):
    """The release checks (callboard/release.py): a general tool, the project's own details callboard.toml's — where the
    version is ([config] version_file), its own checks ([release] own_checks), and the checks that are another
    integration's only where the project has that integration."""

    def project(self, version: str = "0.3.0", own: str = "", extra: str = "", level: str = "fail") -> tuple[str, dict[str, str]]:
        """A project in git: main released at 0.2.0 (tag v0.2.0, origin/main), dev saying ``version``; (folder, env)."""
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        git = lambda *a: subprocess.run(["git", "-C", folder, *a], check=True, capture_output=True, text=True,
                                        env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")).stdout
        os.makedirs(os.path.join(folder, "pkg"))

        def write(rel: str, text: str) -> None:
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        write("pkg/__init__.py", '__version__ = "0.2.0"\n')
        write("callboard.toml", '[config]\nversion = 2\nversion_file = "pkg/__init__.py"\n\n[branches]\nrelease = "main"\n\n[tags]\nrelease = "v{version}"\n\n'
              '[integrations.release]\ntitle = "Release checks"\nkind = "release"\ncmd = "callboard tool release --callboard"\n\n' + extra +
              '[release]\nnotes_dir = "changes"\n' + own +
              f'\n[release.release]\nversion = "{level}"\nown = "{level}"\nlooks = "{level}"\nchange_notes = "{level}"\nmanual = "{level}"\n')
        git("init", "-q", "-b", "main")
        git("add", "-A")
        git("commit", "-qm", "one")
        git("tag", "v0.2.0")
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        git("checkout", "-q", "-b", "dev")
        write("pkg/__init__.py", f'__version__ = "{version}"\n')
        os.makedirs(os.path.join(folder, "changes"))
        write("changes/new-thing.md", "A new thing.\n")
        env = dict(os.environ, CALLBOARD_INTEGRATION="release", CALLBOARD_RULES="release", XDG_STATE_HOME=os.path.join(folder, "state"))
        for k in ("PLEXCACHE_PROGRESS", "CALLBOARD_CONTEXT", "CALLBOARD_GATE", "CALLBOARD_DIFF", "CALLBOARD_REPO", "GITHUB_ACTIONS", "CALLBOARD_DETAIL"):
            env.pop(k, None)
        return folder, env

    def run_tool(self, folder: str, env: dict[str, str], *args: str) -> tuple[int, str]:
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "release.py"), *args], cwd=folder, env=env, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        return got.returncode, got.stdout + got.stderr

    def test_the_version_and_notes_are_read_where_callboard_toml_says(self):
        """A new X.Y.0 above what's released, in the file [config] version_file names, with a change note written: ready.
        A version that isn't new fails, naming that file; bump moves it (and the files version_also names); a project
        with no Wardrobe or Translations hasn't those checks."""
        folder, env = self.project()
        rc, out = self.run_tool(folder, env)
        self.assertEqual(rc, 0, out)
        self.assertIn("✔ Version: 0.3.0, a new release (tag v0.2.0)", out)
        self.assertIn("✔ Change notes: 1 written since v0.2.0: new-thing.md", out)
        self.assertNotIn("Looks", out)   # (no Wardrobe here: not a check of this project's)
        self.assertNotIn("Translations", out)
        folder, env = self.project(version="0.2.5", own='version_also = ["tool.py"]\n')
        with open(os.path.join(folder, "tool.py"), "w", encoding="utf-8") as fh:
            fh.write('import sys\n__version__ = "0.2.5"\n')
        rc, out = self.run_tool(folder, env)
        self.assertEqual(rc, 1, out)
        self.assertIn("✘ Version: 0.2.5 isn't a new X.Y.0", out)
        self.assertIn("set the version in pkg/__init__.py to 0.3.0", out)
        self.assertEqual(self.run_tool(folder, env, "bump"), (0, "0.3.0\n"))
        self.assertIn('__version__ = "0.3.0"', _read(os.path.join(folder, "pkg", "__init__.py"), encoding="utf-8"))
        self.assertIn('__version__ = "0.3.0"', _read(os.path.join(folder, "tool.py"), encoding="utf-8"))
        self.assertEqual(self.run_tool(folder, env, "notes"), (0, "A new thing.\n"))

    def test_a_projects_own_checks_and_its_other_integrations_are_release_checks(self):
        """[release] own_checks: each "Name: command" is a requirement, met where the command exits 0, its last line
        what came of it. And an integration the project has (the Wardrobe) is one too: its own command, run as a release
        holds it — not met where it fails there."""
        own = 'own_checks = ["Docs in step: sh -c \'echo the table is missing a row; echo 1 topic not in the README; exit 1\'", "Schema: sh -c \'echo the schema is current\'"]\n'
        style = '[integrations.style]\ntitle = "Wardrobe"\nkind = "style"\ncmd = "sh -c \'echo 2 looks waiting for approval; exit 1\'"\n\n'
        folder, env = self.project(own=own, extra=style)
        rc, out = self.run_tool(folder, env)
        self.assertEqual(rc, 1, out)
        self.assertIn("✘ Docs in step: 1 topic not in the README", out)
        self.assertIn("    the table is missing a row", out)
        self.assertIn("✔ Schema: the schema is current", out)
        self.assertIn("✘ Looks: 2 looks waiting for approval", out)
        folder, env = self.project(own=own, extra=style, level="info")   # (between releases: told, never a failure)
        rc, out = self.run_tool(folder, env, "--callboard")
        self.assertEqual(rc, 3, out)
        self.assertIn("To go: looks, docs in step", out)


class TranslationsToolTests(unittest.TestCase):
    """Translations (callboard/i18n.py): a general tool — the catalogs found, or named in callboard.toml; the texts read
    from the project's scripts, pages and Python, through the calls it names; each language held to its target."""

    def project(self, settings: str = "", target: int = 100) -> tuple[str, dict[str, str]]:
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        files = {"app/web/app.js": 'el.textContent = T("Save");\nlabel(P(n, "{n} file", "{n} files"));\nconst later = N("Later");\nshow(tr("Cancel"));\n',
                 "app/web/index.html": '<button data-i18n>Open</button>\n',
                 "app/server.py": 'def f():\n    return M("Not found")\n',
                 "app/web/i18n/de.json": json.dumps({"Save": "Speichern", "{n} files": {"one": "{n} Datei", "other": "{n} Dateien"}, "Later": None, "Open": "Öffnen", "Not found": "Nicht gefunden"}),
                 "app/web/i18n/fr.json": json.dumps({"Save": "Enregistrer", "{n} files": {"one": "{n} fichier", "many": "{n} de fichiers", "other": "{n} fichiers"},
                                                     "Later": "Plus tard", "Open": "Ouvrir", "Not found": "Introuvable"}),
                 "app/web/i18n/en-GB.json": "{}",
                 "callboard.toml": '[config]\nversion = 2\n\n[integrations.i18n]\ntitle = "Translations"\nkind = "i18n"\ncmd = "callboard tool i18n --callboard"\n\n'
                                   f'[i18n]\n{settings}\n[i18n.push]\ntargets = {{"*" = {target}}}\n'}
        for rel, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(folder, rel)), exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        env = dict(os.environ, CALLBOARD_INTEGRATION="i18n", CALLBOARD_RULES="push", XDG_STATE_HOME=os.path.join(folder, "state"))
        for k in ("PLEXCACHE_PROGRESS", "CALLBOARD_CONTEXT", "CALLBOARD_GATE", "CALLBOARD_DIFF", "CALLBOARD_REPO", "GITHUB_ACTIONS", "CALLBOARD_DETAIL"):
            env.pop(k, None)
        return folder, env

    def run_tool(self, folder: str, env: dict[str, str], *args: str) -> tuple[int, str]:
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "i18n.py"), *args], cwd=folder, env=env, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        return got.returncode, got.stdout + got.stderr

    def test_the_catalogs_are_found_and_each_language_held_to_its_target(self):
        """With nothing said, the catalogs' folder is found (app/web/i18n), the texts read from the scripts and pages
        beside it and the Python around them, en-GB a spelling variant; German, one text short of its 100%, is a failure
        and French isn't. sync, status and missing work on that folder."""
        folder, env = self.project()
        self.assertEqual(self.run_tool(folder, env, "keys"), (0, "Save\n{n} files\nLater\nOpen\nNot found\n"))
        rc, out = self.run_tool(folder, env, "status")
        self.assertEqual((rc, out), (0, "5 texts\nde         4 translated   80%\nfr         5 translated  100%\n"))
        rc, out = self.run_tool(folder, env, "--callboard")
        self.assertEqual(rc, 1, out)
        self.assertIn("app/web/i18n/de.json", out)
        self.assertIn("80.0% translated, under its target of 100%", out)
        self.assertNotIn("fr.json", out)
        self.assertEqual(json.loads(self.run_tool(folder, env, "missing", "de")[1]), {"Later": "Later"})
        folder, env = self.project(target=50)   # (a lower bar: both languages at their target)
        self.assertEqual(self.run_tool(folder, env, "--callboard")[0], 0)

    def test_callboard_toml_says_where_the_catalogs_are_and_which_calls_carry_a_text(self):
        """[i18n] catalogs, sources and text_calls: another folder, the files named, another call (tr) — its text is one
        more to translate. A project with no catalogs says so, and how to name them."""
        folder, env = self.project('catalogs = "app/web/i18n"\nsources = ["app/web/*.js"]\ntext_calls = ["T", "tr"]\n')
        self.assertEqual(self.run_tool(folder, env, "keys"), (0, "Save\n{n} files\nLater\nCancel\n"))   # (the scripts alone, and tr()'s text)
        bare = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        with open(os.path.join(bare, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write('[config]\nversion = 2\n\n[integrations.i18n]\ntitle = "Translations"\nkind = "i18n"\ncmd = "callboard tool i18n --callboard"\n')
        rc, out = self.run_tool(bare, env, "--callboard")
        self.assertEqual((rc, "No translation catalogs found here" in out), (2, True), out)


class DependenciesToolTests(unittest.TestCase):
    """Dependencies (callboard/upkeep.py, and its CVEs: callboard/cves.py): a general tool — the npm and Python packages,
    the Dockerfile's base images and the project's own check tools found by themselves, the rest listed in
    callboard.toml ([upkeep] also). Upstream is a table here (nothing is asked over the network)."""

    DRIVER = r'''
import json, os, sys, urllib.error
sys.path.insert(0, sys.argv[1])
from callboard import cves, upkeep
FAKE = os.environ["FAKE_UPSTREAM"]
PAGES = json.load(open(FAKE, encoding="utf-8"))
def _get(url, accept="*/*"):
    if url not in PAGES:
        raise urllib.error.URLError(f"not in the test's table: {url}")
    return PAGES[url] if isinstance(PAGES[url], str) else json.dumps(PAGES[url])
def npm_install(folder, pins, prefix=""):
    with open(FAKE + ".npm", "a", encoding="utf-8") as fh:
        fh.write(json.dumps([os.path.basename(folder), pins, prefix]) + "\n")
def get_json(url, body=None, headers=None):
    if "querybatch" in url:
        return {"results": [{"vulns": [{"id": "GHSA-flask"}]} if q["package"]["name"] == "flask" and q["version"] == "3.0.0" else {} for q in body["queries"]]}
    if "/v1/vulns/" in url:
        return {"id": "GHSA-flask", "aliases": ["CVE-2026-0001"], "published": "2026-01-01T00:00:00Z", "summary": "a hole",
                "affected": [{"package": {"ecosystem": "PyPI", "name": "flask"}, "ranges": [{"events": [{"introduced": "0"}, {"fixed": "3.1.0"}]}]}]}
    if "nvd.nist.gov" in url:
        return {"vulnerabilities": []}
    raise OSError(f"not in the test's table: {url}")
upkeep._get, upkeep._exists, upkeep._sha256_of, upkeep.npm_install = _get, (lambda url: True), (lambda url: "ab" * 32), npm_install
cves.get_json = get_json
cves.build_local = lambda src, dockerfile, status=None: ("", "no docker here")
cves.scan = lambda image, local=False: [cves.Vuln("CVE-2026-0002", "libc6", "2.41-1", "debian", "2.41-2", 1.0, image=image, built=1.0, distro="debian")]
sys.exit(upkeep.main(["upkeep", *sys.argv[2:]]))
'''

    PAGES = {
        "https://endoflife.date/api/debian.json": [{"cycle": "13", "codename": "Trixie", "releaseDate": "2025-08-09"}, {"cycle": "12", "codename": "Bookworm", "releaseDate": "2023-06-10"}],
        "https://endoflife.date/api/nodejs.json": [{"cycle": "25", "releaseDate": "2025-10-15", "lts": False}, {"cycle": "24", "releaseDate": "2025-05-06", "lts": "2025-10-28"}],
        "https://endoflife.date/api/python.json": [{"cycle": "3.16", "releaseDate": "2999-10-01"}, {"cycle": "3.15", "releaseDate": "2026-10-01"}, {"cycle": "3.14", "releaseDate": "2025-10-07"}],
        "https://ffmpeg.org/releases/": "ffmpeg-7.1.2.tar.xz ffmpeg-8.0.tar.xz ffmpeg-8.1.tar.xz ffmpeg-8.1.tar.xz.asc",
        "https://pypi.org/pypi/homeassistant/json": {"info": {"version": "2026.3.0"}, "releases": {"2026.1.0": [{}], "2026.3.0": [{}], "2026.4.0b1": [{}]}},
        "https://pypi.org/pypi/requests/json": {"info": {"version": "2.32.5"}, "releases": {"2.31.0": [{}], "2.32.5": [{}]}},
        "https://pypi.org/pypi/flask/json": {"info": {"version": "3.1.0"}, "releases": {"3.0.0": [{}], "3.1.0": [{}], "3.2.0": [{"yanked": True}]}},
        "https://registry.npmjs.org/eslint/latest": {"version": "10.0.0"},
        "https://registry.npmjs.org/left-pad/latest": {"version": "1.3.1"},
        "https://hub.docker.com/v2/repositories/library/python/tags/3.14-slim-trixie": {"digest": "sha256:bbbb"},
    }

    def project(self, move: str = "all") -> tuple[str, dict[str, str]]:
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        files = {"Dockerfile": 'ARG PYTHON_TAG=3.14-slim-trixie@sha256:aaaa\nARG FFMPEG=8.0\nARG FFMPEG_SHA256=""\nFROM debian:trixie-slim AS build\n'
                               "FROM node:24-slim AS web\nFROM python:${PYTHON_TAG}\nCOPY --from=build /x /x\n",
                 "web/package.json": json.dumps({"devDependencies": {"eslint": "9.1.0", "left-pad": "^1.3.0", "mine": "file:../x"}}),
                 "requirements.txt": 'requests==2.31.0\nflask[async]==3.0.0 ; python_version > "3.8"\n# a note\nnumpy>=1.0\n',
                 "app/keys.py": 'CHECKED = "2026.1.0"\n',
                 "upstream.json": json.dumps(self.PAGES),
                 "callboard.toml": '[config]\nversion = 2\n\n[integrations.upkeep]\ntitle = "Dependencies"\nkind = "upkeep"\ncmd = "callboard tool upkeep --callboard"\n\n'
                                   f'[upkeep]\nmove = "{move}"\nstale_days = 90\ndebian_grace_days = 8\nalso = [\n'
                                   '  "ffmpeg: ARG FFMPEG from page:https://ffmpeg.org/releases/ /ffmpeg-(\\\\d+(?:\\\\.\\\\d+)+)\\\\.tar\\\\.xz/; cve=cpe:ffmpeg:ffmpeg; '
                                   'sum=FFMPEG_SHA256@https://ffmpeg.org/releases/ffmpeg-{version}.tar.xz",\n'
                                   '  "Keys: app/keys.py /CHECKED = \\"([^\\"]+)\\"/ from pypi:homeassistant; major=0; check=echo the keys need changing first; test {version} != 2026.3.0",\n'
                                   '  "not a line",\n]\nhold = ["requests: 2.99"]\n\n[upkeep.push]\nbehind = "warn"\ncves = "warn"\n'}
        for rel, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(folder, rel)), exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        subprocess.run(["git", "-C", folder, "init", "-q", "-b", "dev"], check=True, capture_output=True)
        subprocess.run(["git", "-C", folder, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "one"], check=True, capture_output=True)
        env = dict(os.environ, CALLBOARD_INTEGRATION="upkeep", CALLBOARD_RULES="push", XDG_STATE_HOME=os.path.join(folder, "state"),
                   CALLBOARD_CACHE=os.path.join(folder, "cache"), FAKE_UPSTREAM=os.path.join(folder, "upstream.json"))
        for k in ("PLEXCACHE_PROGRESS", "CALLBOARD_CONTEXT", "CALLBOARD_GATE", "CALLBOARD_DIFF", "CALLBOARD_REPO", "GITHUB_ACTIONS", "CALLBOARD_DETAIL",
                  "CALLBOARD_UPKEEP", "CALLBOARD_COPY", "CALLBOARD_BRANCH", "GITHUB_TOKEN", "GH_TOKEN"):
            env.pop(k, None)
        return folder, env

    def run_tool(self, folder: str, env: dict[str, str], *args: str) -> tuple[int, str]:
        got = subprocess.run([sys.executable, "-c", self.DRIVER, os.path.dirname(DEVLIB), *args], cwd=folder, env=env, capture_output=True, text=True,
                             timeout=120, stdin=subprocess.DEVNULL)
        return got.returncode, got.stdout + got.stderr

    def read(self, folder: str, rel: str) -> str:
        with open(os.path.join(folder, rel), encoding="utf-8") as fh:
            return fh.read()

    def test_the_dependencies_are_found_and_the_rest_read_from_callboard_toml(self):
        """A look that moves nothing (--report): the Dockerfile's base images (Debian by its code name, Node against its
        newest LTS, Python a cycle behind — a release not out yet isn't counted), the two listed ones, the Python
        packages pinned with == and the npm packages pinned at a version; a held one says so; a line of [upkeep] also
        that can't be read is said, and nothing else is lost to it."""
        folder, env = self.project()
        rc, out = self.run_tool(folder, env, "--report")
        self.assertEqual(rc, 1, out)   # (something is left to you: the prompts)
        for line in ("Debian 13: current", "Node 24: current", "Python 3.14: 3.15 is out — behind (ARG PYTHON_TAG in Dockerfile)",
                     "ffmpeg 8.0 → 8.1: to be moved", "Keys 2026.1.0 → 2026.3.0: to be moved", "requests 2.31.0: 2.32.5 is out, held by choice (its pin in requirements.txt)",
                     "flask 3.0.0 → 3.1.0: to be moved", "eslint 9.1.0: 10.0.0 is out — a major release behind (its pin in web/package.json)",
                     "left-pad 1.3.0 → 1.3.1: to be moved"):
            self.assertIn(line, out)
        self.assertNotIn("numpy", out)   # (a range: pip's to resolve, not a pin)
        self.assertNotIn("mine", out)
        self.assertIn("""[upkeep] also: 'not a line' isn't "<name>: <where its pin is> from <where its releases are>\"""", out)
        self.assertIn("this copy's image not built (no docker here)", out)
        self.assertEqual(self.read(folder, "requirements.txt").splitlines()[1], 'flask[async]==3.0.0 ; python_version > "3.8"')   # (nothing moved)

    def test_minor_releases_are_moved_where_the_pin_is_and_a_major_is_left_to_you(self):
        """A run that moves: each pin a minor or patch release behind is moved in its own file — the Dockerfile's ARG
        (and the download hash listed with it), the requirements line (its extras and marker kept), the package.json
        with npm (its ^ kept) — and the move that fixes a CVE says so; a listed one whose own check fails isn't moved,
        and says what the check said; a major, and a new base image, are prompts; a base image pinned by digest follows
        its tag. The box callboard shows holds it as [upkeep] says (behind: a warning)."""
        folder, env = self.project()
        rc, out = self.run_tool(folder, env, "--callboard")
        self.assertEqual(rc, 4, out)
        self.assertEqual(out.splitlines()[0], "behind")
        dockerfile = self.read(folder, "Dockerfile")
        self.assertIn("ARG FFMPEG=8.1\n", dockerfile)
        self.assertIn('ARG FFMPEG_SHA256="' + "ab" * 32 + '"\n', dockerfile)
        self.assertIn("ARG PYTHON_TAG=3.14-slim-trixie@sha256:bbbb\n", dockerfile)   # (the tag's digest now; the tag itself is yours to move)
        self.assertEqual(self.read(folder, "requirements.txt").splitlines()[:2], ["requests==2.31.0", 'flask[async]==3.1.0 ; python_version > "3.8"'])
        self.assertEqual(self.read(folder, "app/keys.py"), 'CHECKED = "2026.1.0"\n')
        self.assertEqual([json.loads(ln) for ln in self.read(folder, "upstream.json.npm").splitlines()], [["web", {"left-pad": "1.3.1"}, "^"]])
        flat = " ".join(out.split())
        self.assertIn("flask: requirements.txt: 3.0.0 → 3.1.0 (fixes CVE-2026-0001)", flat)
        self.assertIn("Moved here (dev): run the tests, then commit them.", flat)
        self.assertIn("ffmpeg: Dockerfile: 8.0 → 8.1; FFMPEG_SHA256 with it", flat)
        self.assertIn("Keys 2026.1.0 → 2026.3.0", flat)
        self.assertIn("the keys need changing first", flat)
        self.assertIn("eslint 9.1.0 → 10.0.0 (a major release)", flat)
        self.assertIn("Python 3.14 → 3.15", flat)
        self.assertNotIn("to act on", flat)   # (the one CVE is fixed by a move: nothing asked)

    def test_the_projects_own_check_tools_are_dependencies_and_githubs_look_only_warns(self):
        """A project that pins its check tools itself (dev/tools.toml) has each as a dependency, at its version there;
        one without has none (the install's pins are callboard's own to keep). And --cves, GitHub's look at the image
        it built: each CVE to act on a warning annotation, nothing moved, never a failure."""
        from callboard import upkeep
        folder, env = self.project()
        before = self.read(folder, "Dockerfile")
        rc, out = self.run_tool(folder, env, "--cves", "app:test")
        self.assertEqual(rc, 0, out)
        self.assertIn("::warning title=CVE to act on: CVE-2026-0002 in libc6 2.41-1 (Debian, in app:test)::Fixed in 2.41-2", out)
        self.assertEqual(before, self.read(folder, "Dockerfile"))
        self.assertEqual(upkeep.tool_deps(folder), [])
        os.makedirs(os.path.join(folder, "dev"))
        with open(os.path.join(DEVLIB, "tools.toml"), "rb") as fh:
            ours = tomllib.load(fh)
        shutil.copy(os.path.join(DEVLIB, "tools.toml"), os.path.join(folder, "dev", "tools.toml"))
        found = {d.name: d for d in upkeep.tool_deps(folder)}
        self.assertEqual(found["Ruff"].have(), ours["ruff"]["version"])
        self.assertEqual((found["Ruff"].kind, found["Ruff"].where, found["Ruff"].major), ("tool", "its version in dev/tools.toml", int(ours["ruff"].get("major") or 1)))

    def test_a_branch_that_moves_nothing_only_reports_and_a_current_project_is_green(self):
        """[upkeep] move = "none": reported, nothing touched. And a project with nothing to find is current: said, with
        where to list what isn't found by itself."""
        folder, env = self.project(move="none")
        before = {rel: self.read(folder, rel) for rel in ("Dockerfile", "requirements.txt", "web/package.json")}
        rc, out = self.run_tool(folder, env)
        self.assertIn("reported only; this branch moves nothing", out)
        self.assertEqual(before, {rel: self.read(folder, rel) for rel in before})
        self.assertFalse(os.path.exists(os.path.join(folder, "upstream.json.npm")))
        for rel in ("Dockerfile", "requirements.txt", "web/package.json", "app/keys.py"):
            os.remove(os.path.join(folder, rel))
        with open(os.path.join(folder, "callboard.toml"), encoding="utf-8") as fh:
            toml = fh.read()
        with open(os.path.join(folder, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write(toml[:toml.index("also = [")] + toml[toml.index("[upkeep.push]"):])
        rc, out = self.run_tool(folder, env, "--callboard")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.splitlines()[0], "current")
        self.assertIn("No dependencies found here", " ".join(out.split()))


class WardrobeToolTests(unittest.TestCase):
    """Wardrobe (callboard/style.py): a general tool — the app's web files found by themselves, its themes, its demo and
    the rest read from callboard.toml ([style]); no script of the project's own."""

    DRIVER = r'''
import json, os, sys
sys.path.insert(0, sys.argv[1])
from callboard import style
what = sys.argv[2]
if what == "tool":
    sys.exit(style.main(["style", *sys.argv[3:]]))
if what == "approve":   # (as the maintainer's approval writes it: every look as it is now)
    style.write_guide(style.looks(), {"date": "2026-01-01", "on": "test"})
if what == "settings":
    print(json.dumps({"web": style.WEB_REL, "stylesheets": style.STYLESHEETS, "scripts": style.SCRIPTS, "pages": style.PAGES, "looks": style.LOOKS,
                      "first": style.THEME_FIRST, "guide": style.GUIDE_REL, "sample": os.path.relpath(style.SAMPLE, style.ROOT), "demo": style.DEMO,
                      "env": [style.DEMO_ENV, style.BEFORE_ENV], "ready": style.READY, "static": style.STATIC, "data": style.DATA_AT, "tree": style.DEMO_TREE,
                      "fixed": style.FIXED_PAGES, "every": style.app_pages(), "opens": {k: [*style.OPEN_PARTS[k], v.pattern] for k, v in style.OPENS.items()},
                      "words": style.WORDS, "made_from": style.MADE_FROM, "store": style.THEME_STORE, "urls": style.THEME_URLS,
                      "judged": [style.judged_by(x, [style.WEB_REL + "/new.svg"]) for x in sys.argv[3:]],
                      "look_file": [style.look_file(x) for x in sys.argv[3:]], "find": style.finder("css #pop .x", "color:red")}))
if what == "looks":
    print(json.dumps(style.looks()))
if what == "before":
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        tree = style.before_tree(sys.argv[3], tmp, {})
        out = {}
        for base, _d, files in os.walk(tree):
            for f in files:
                with open(os.path.join(base, f), encoding="utf-8") as fh:
                    out[os.path.relpath(os.path.join(base, f), tree)] = fh.read()
        print(json.dumps(out))
'''

    TOML = '[config]\nversion = 2\n\n[integrations.style]\ntitle = "Wardrobe"\nkind = "style"\ncmd = "callboard tool style check"\n\n[style.push]\nwaiting = "warn"\n\n'
    SITE = {"site/main.css": "body{color:#111}\n.btn:hover{color:red}\n",
            "site/index.html": '<!doctype html><html><head><link rel="stylesheet" href="main.css"></head><body><p style="margin:0">hi</p></body></html>\n',
            "site/main.js": 'el.style.color = "red";\n'}

    def project(self, settings: str = "", **files: str) -> tuple[str, dict[str, str]]:
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        for rel, text in {**self.SITE, **{(k if "/" in k else k.replace("__", "/")): v for k, v in files.items()}, "callboard.toml": self.TOML + settings}.items():
            os.makedirs(os.path.dirname(os.path.join(folder, rel)), exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        subprocess.run(["git", "-C", folder, "init", "-q", "-b", "dev"], check=True, capture_output=True)
        env = dict(os.environ, CALLBOARD_INTEGRATION="style", CALLBOARD_RULES="push", XDG_STATE_HOME=os.path.join(folder, "state"), CALLBOARD_CACHE=os.path.join(folder, "cache"))
        for k in ("PLEXCACHE_PROGRESS", "CALLBOARD_CONTEXT", "CALLBOARD_GATE", "CALLBOARD_DIFF", "CALLBOARD_REPO", "GITHUB_ACTIONS", "CALLBOARD_DETAIL", "CALLBOARD_SAMPLE", "CALLBOARD_RECHECK"):
            env.pop(k, None)
        return folder, env

    def drive(self, folder: str, env: dict[str, str], *args: str) -> tuple[int, str]:
        got = subprocess.run([sys.executable, "-c", self.DRIVER, os.path.dirname(DEVLIB), *args], cwd=folder, env=env, capture_output=True, text=True,
                             timeout=120, stdin=subprocess.DEVNULL)
        return got.returncode, got.stdout + got.stderr

    def test_a_site_of_plain_files_is_checked_with_nothing_said(self):
        """A project that says nothing in [style]: its web folder is found (the folder with a stylesheet and a page), every
        stylesheet, script and page of it read, and its demo is the folder served as it is. With no guide yet every look
        is new; once approved the check is met, and a look that changes after is flagged, held as [style.push] says."""
        from callboard import policy
        folder, env = self.project()
        rc, out = self.drive(folder, env, "settings")
        got = json.loads(out)
        self.assertEqual((got["web"], got["stylesheets"], got["scripts"], got["pages"]), ("site", ["main.css"], ["main.js"], ["index.html"]))
        self.assertEqual((got["guide"], got["sample"], got["looks"]), ("style-guide.json", "style-sample", [["default", "light", "As it comes"]]))
        self.assertEqual((got["demo"], got["fixed"], got["every"], got["static"]), ("python3 -m http.server {port} --bind 127.0.0.1 --directory site", ["index.html"], ["index.html"], "/"))
        self.assertEqual((got["tree"], got["made_from"], got["words"]), (["site"], ["site"], ["document", "/main.js"]))
        rc, out = self.drive(folder, env, "tool", "check")
        self.assertEqual(rc, policy.WARN, out)
        for line in ("new: css .btn:hover", "new: css body", "new: inline margin:0", "new: scripted color", "4 looks not in the style guide", "callboard tool style review"):
            self.assertIn(line, out)
        self.assertNotIn("dev/style.py", out)
        self.assertEqual(self.drive(folder, env, "approve")[0], 0)
        rc, out = self.drive(folder, env, "tool", "check")
        self.assertEqual((rc, out.strip().splitlines()[0]), (0, "Every look is in the style guide."), out)
        with open(os.path.join(folder, "site", "main.css"), "a", encoding="utf-8") as fh:
            fh.write("body{color:#222}\n.new{margin:0}\n")
        rc, out = self.drive(folder, env, "tool", "check")
        self.assertEqual(rc, policy.WARN, out)
        self.assertIn("new: css .new", out)
        self.assertIn("changed: css body", out)
        # the guide edited by hand isn't the maintainer's approval
        with open(os.path.join(folder, "style-guide.json"), encoding="utf-8") as fh:
            guide = json.load(fh)
        guide["looks"]["css .new"] = "margin:0"
        with open(os.path.join(folder, "style-guide.json"), "w", encoding="utf-8") as fh:
            json.dump(guide, fh)
        self.assertIn("style-guide.json wasn't written by callboard/style.py approve", self.drive(folder, env, "tool", "check")[1])
        # a project with no web files at all: said, with the setting that says where they are
        empty = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        with open(os.path.join(empty, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write(self.TOML)
        rc, out = self.drive(empty, env, "tool", "check")
        self.assertEqual(rc, 2, out)
        self.assertIn("[style] web", out)

    def test_the_themes_and_the_rest_are_callboard_tomls(self):
        """[style] says what the app is: the themes it can wear (each photographed in turn, one first), the file they're
        written in (JSON here: each colour, font and decoration a look), the decoration script judged by what it draws
        (the project's command for it), the folders that aren't looks, the demo and where it serves things, every page
        read from a script, and a part of a page that has to be opened."""
        settings = ('[style]\nweb = "app/web"\nstylesheets = ["app.css", "extra.css"]\nscripts = ["app.js", "decor.js"]\nnot_looks = ["i18n"]\n'
                    'draws = ["decor.js: ' + sys.executable.replace("\\", "/") + ' draws.py {file}"]\nguide = "dev/guide.json"\n'
                    'themes = ["classic/light: Classic light", "classic/dark", "night/dark: Night"]\ntheme_first = "night/dark"\ntheme_file = "app/themes.json"\n'
                    'theme_store = "my-theme"\ntheme_urls = ["/theme.css"]\ndemo = "python3 demo.py {port}"\ndemo_env = ["SHOW=1"]\nbefore_env = ["OLD=1"]\n'
                    'demo_ready = "/api/state"\ndemo_static = "/static"\ndemo_data = "/data/"\ndemo_tree = ["app", "dev/cli.py"]\nsample_pages = ["home", "tools"]\n'
                    "page_names = 'app.js /PAGES = \\{(.*?)\\};/ /([a-z]+):/'\nopens = [\"info: #pop opened by .info[data-info] id data-info\"]\nmade_from = [\"demo.py\"]\n")
        files = {"app__web__app.css": "body{color:#111}\n", "app__web__extra.css": ".x{margin:0}\n", "app__web__index.html": "<!doctype html><html><body></body></html>\n",
                 "app__web__app.js": "const PAGES = { home: pageHome, tools: pageTools, about: pageAbout };\n", "app__web__decor.js": "// draws\nvar a = 1;\n",
                 "app__web__i18n__flag.svg": "<svg/>", "app__web__logo.svg": "<svg/>",
                 "app__themes.json": json.dumps({"themes": [{"id": "classic", "light": {"colors": {"bg": "#fff"}}, "dark": {"colors": {"bg": "#000"}}, "fonts": {"body": "Inter"}, "decor": {"vines": True}},
                                                              {"id": "night", "dark": {"colors": {"bg": "#012"}}}], "fonts": {"Inter": "Inter, sans-serif"}}),
                 "draws.py": "import json, sys\nprint(json.dumps({'body > main | reel at 0': open(sys.argv[1]).read().count('var')}))\n".replace("open(sys.argv[1]).read().count('var')", "'reel ' + str(open(sys.argv[1]).read().count('var'))")}
        folder, env = self.project(settings, **files)
        rc, out = self.drive(folder, env, "settings", "theme classic/dark bg", "file app/web/logo.svg", "css .x", "app/themes.json", "app/web/extra.css", "app/web/i18n/flag.svg", "app/x.py")
        got = json.loads(out)
        self.assertEqual(got["looks"], [["classic", "light", "Classic light"], ["classic", "dark", "Classic dark"], ["night", "dark", "Night"]])
        self.assertEqual((got["first"], got["store"], got["urls"], got["guide"], got["sample"]), ("night/dark", "my-theme", ["/theme.css"], "dev/guide.json", "dev/style-sample"))
        self.assertEqual((got["demo"], got["env"], got["ready"], got["static"], got["data"]), ("python3 demo.py {port}", [{"SHOW": "1"}, {"OLD": "1"}], "/api/state", "/static/", "/data/"))
        self.assertEqual((got["tree"], got["made_from"], got["fixed"], got["every"]), (["app", "dev/cli.py"], ["app", "demo.py"], ["home", "tools"], ["home", "tools", "about"]))
        self.assertEqual((got["opens"], got["find"].get("open")), ({"info": ["#pop", ".info[data-info]", "data-info", "[.#]pop\\b"]}, "info"))
        # words aren't a look: the Before takes the pages, the scripts that write them and the translations from today's app
        self.assertEqual(got["words"], ["document", "/static/app.js", "/static/i18n/"])
        # a theme's look is judged on the theme alone, a shipped image on itself, anything else on the whole Before
        self.assertEqual(got["judged"][:3], [{"only": ["/theme.css"]}, {"only": ["/static/logo.svg"]}, {"except": ["/static/new.svg", "document", "/static/app.js", "/static/i18n/"]}])
        self.assertEqual(got["look_file"][3:], [True, True, False, False])
        looks = json.loads(self.drive(folder, env, "looks")[1])
        for look, value in {"css body": "color:#111", "css extra.css | .x": None, "theme classic/light bg": "#fff", "theme classic/dark bg": "#000", "theme night/dark bg": "#012",
                            "theme classic font body": "Inter", "theme classic decor vines": "true", "theme font Inter": "Inter, sans-serif"}.items():
            self.assertIn(look, looks)
            if value is not None:
                self.assertEqual(looks[look], value, look)
        # the decoration script: a look for what it draws (by its hash), none for how it's written; a folder that isn't looks: none
        self.assertEqual([k for k in looks if "decor.js" in k], ["mark decor.js draws | body > main | reel at 0"])
        self.assertEqual(looks["mark decor.js draws | body > main | reel at 0"], hashlib.sha256(b"reel 1").hexdigest())
        self.assertEqual([k for k in looks if k.startswith("file ")], ["file app/web/logo.svg"])

    def test_the_before_is_the_demos_tree_with_the_approved_files_over_it(self):
        """The sample's Before: what the demo runs ([style] demo_tree: folders whole, a single file with an empty
        __init__.py standing in for its package's own), with the approved look files put over today's and a look file
        the approved app hadn't taken out."""
        settings = '[style]\nweb = "app/web"\ndemo = "python3 demo.py {port}"\ndemo_tree = ["app", "dev/cli.py"]\n'
        files = {"app__web__app.css": "body{color:#222}\n", "app__web__index.html": "<html></html>\n", "app__web__new.svg": "<svg/>", "app__server.py": "# today's\n",
                 "dev/__init__.py": "import callboard\n", "dev__cli.py": "# cli\n", "dev__other.py": "# not the demo's\n",
                 "approved__app__web__app.css": "body{color:#111}\n", "approved__app__web__index.html": "<html></html>\n"}
        folder, env = self.project(settings, **files)
        rc, out = self.drive(folder, env, "before", os.path.join(folder, "approved"))
        self.assertEqual(rc, 0, out)
        tree = json.loads(out)
        self.assertEqual(sorted(tree), ["app/server.py", "app/web/app.css", "app/web/index.html", "dev/__init__.py", "dev/cli.py"])
        self.assertEqual((tree["app/web/app.css"], tree["app/server.py"]), ("body{color:#111}\n", "# today's\n"))
        self.assertNotIn("import callboard", tree["dev/__init__.py"])

    def test_the_sample_is_the_installs_own_and_names_nothing_of_one_project(self):
        """The pictures are taken by callboard's own scripts (style-sample.js, still.js), told what the app is by the plan
        style.py writes — the themes, where the theme is kept, what's served where, the parts to open — so neither names
        a project's own files, and a change to either makes a sample out of date (MADE_WITH)."""
        js = _read(os.path.join(DEVLIB, "style-sample.js"), encoding="utf-8")
        still = _read(os.path.join(DEVLIB, "still.js"), encoding="utf-8")
        src = _read(os.path.join(DEVLIB, "style.py"), encoding="utf-8")
        for word in ("plexcache", "dionysus", "Dionysus", "pc-theme", "infopop", "decor.js", "tests/demo.py"):
            self.assertNotIn(word, js, word)
            self.assertNotIn(word, still, word)
        self.assertEqual([w for w in ("plexcache", "dionysus", "pc-theme", "infopop") if w in src.split('"""', 2)[2]], [])
        for key in ("plan.store", "plan.first", "plan.static", "plan.theme_urls", "plan.opens", "plan.packages", "plan.data"):
            self.assertIn(key, js, key)
        for key in ('"store": THEME_STORE', '"first": THEME_FIRST', '"static": STATIC', '"theme_urls"', '"opens"', '"packages": PACKAGES', '"data": DATA_AT'):
            self.assertIn(key, src, key)
        self.assertIn('MADE_WITH = (devpage.__file__, os.path.abspath(__file__), os.path.join(HERE, "style-sample.js"), os.path.join(HERE, "still.js"))', src)
        for name in ("style-sample.js", "still.js"):
            got = subprocess.run(["node", "--check", os.path.join(DEVLIB, name)], capture_output=True, text=True, timeout=60)
            self.assertEqual(got.returncode, 0, got.stderr)


class CVETests(unittest.TestCase):
    """callboard/cves.py, the dependency check's CVEs: each rule of what's shown (only what needs doing, always a warning)
    and what's left alone, from made-up answers of OSV, NVD and Trivy; never upstream."""

    WINDOWS = {"stale": 90.0, "dormant": 365.0, "debian_grace": 8.0, "review": 182.0}   # ([upkeep]'s *_days, as a project sets them)

    NOW = 2_000_000_000.0
    DAY = 24 * 3600

    def vuln(self, **kw):
        from callboard import cves
        base = {"id": "CVE-1", "package": "pkg", "version": "1.0.0", "kind": "npm", "dep": "pkg", "published": self.NOW - 5 * self.DAY}
        return cves.Vuln(**{**base, **kw})

    def judged(self, *vulns, plan=None, released=None, decided=None):
        from callboard import cves
        with mock.patch.object(cves, "windows", return_value=dict(self.WINDOWS)), mock.patch.object(cves, "decisions", return_value=decided or {}):
            return cves.judge(list(vulns), plan or {}, released, now=self.NOW)

    def test_a_fix_upkeep_moves_itself_is_only_noted(self):
        j = self.judged(self.vuln(fixed="1.0.1"), plan={"pkg": ("1.0.0", "1.0.2", "move")})
        self.assertEqual((j.act, j.handled), ([], {"pkg": ["CVE-1"]}))
        j = self.judged(self.vuln(fixed="1.0.1"), plan={"pkg": ("1.0.0", "1.0.2", "report")})   # (moves on dev by itself)
        self.assertEqual(j.handled, {"pkg": ["CVE-1"]})

    def test_a_fix_only_in_a_major_or_a_held_version_is_shown(self):
        j = self.judged(self.vuln(fixed="2.0.0"), plan={"pkg": ("1.0.0", "2.0.0", "behind")})
        self.assertEqual(len(j.act), 1)
        self.assertIn("a major release, yours to move", j.act[0][1])
        j = self.judged(self.vuln(fixed="1.1.0"), plan={"pkg": ("1.0.0", "1.1.0", "held")})
        self.assertIn("held at 1.0.0 by choice", j.act[0][1])

    def test_a_fix_a_parent_package_doesnt_take_is_quiet_then_shown(self):
        via = {"kind": "npm-via", "dep": "eslint", "fixed": "1.0.1"}
        self.assertEqual(self.judged(self.vuln(**via)).quiet, 1)
        j = self.judged(self.vuln(**via, published=self.NOW - 91 * self.DAY))
        self.assertIn("eslint still asks for 1.0.0", j.act[0][1])
        self.assertIn("overrides", j.act[0][1])

    def test_no_fix_is_quiet_until_none_is_coming(self):
        self.assertEqual(self.judged(self.vuln()).quiet, 1)   # (new: upstream is at it)
        j = self.judged(self.vuln(published=self.NOW - 90 * self.DAY))
        self.assertIn("No fix coming (no fix after 90 days)", j.act[0][1])
        self.assertIn("replace it, patch it ourselves, or move to a maintained fork", j.act[0][1])
        j = self.judged(self.vuln(), released={"pkg": self.NOW - 400 * self.DAY})   # (new, but upstream's gone quiet)
        self.assertIn("no release of pkg in 400 days", j.act[0][1])

    def test_a_debian_cve_with_no_fix_is_counted_not_shown(self):
        j = self.judged(self.vuln(kind="debian", image="img"), self.vuln(id="CVE-2", kind="debian", image="img"))
        self.assertEqual((j.act, j.debian, j.quiet), ([], 2, 0))

    def test_an_image_fix_is_shown_only_when_the_image_still_lacks_it_days_on(self):
        new = self.vuln(kind="debian", package="libc6", fixed="2.41-2", image="img", seen=self.NOW - 3 * self.DAY, built=self.NOW - self.DAY)
        self.assertEqual(self.judged(new).quiet, 1)
        old = self.vuln(kind="debian", package="libc6", fixed="2.41-2", image="img", seen=self.NOW - 9 * self.DAY, built=self.NOW - 20 * self.DAY)
        j = self.judged(old)
        self.assertIn("last built 20 days ago, so rebuild it", j.act[0][1])
        self.assertIn("apt-get install --only-upgrade libc6", j.act[0][1])

    def test_an_image_packages_cves_are_one_line(self):
        a = self.vuln(kind="base", package="urllib3", version="2.7.0", fixed="2.8.0", image="img", seen=self.NOW - 30 * self.DAY)
        b = self.vuln(id="CVE-2", kind="base", package="urllib3", version="2.7.0", fixed="2.8.1", image="img", seen=self.NOW - 30 * self.DAY)
        from callboard import cves
        with mock.patch.object(cves, "drops_pip", return_value=False):   # (a Dockerfile that keeps pip: to act on)
            j = self.judged(a, b)
        self.assertEqual((len(j.act), j.shown), (1, 2))
        self.assertTrue(j.act[0][0].startswith("CVE-1, CVE-2 in urllib3 2.7.0"))
        self.assertIn("Fixed in 2.8.1", j.act[0][1])

    def test_a_decision_quiets_a_cve_until_a_fix_or_the_review(self):
        from callboard import cves
        when = "2033-05-01"   # (NOW is 2033-05-18)
        patched = {"CVE-1": ("patch", when, "patched in our fork")}
        self.assertEqual(self.judged(self.vuln(published=self.NOW - 100 * self.DAY), decided=patched).decided, 1)
        self.assertEqual(len(self.judged(self.vuln(published=self.NOW - 100 * self.DAY, fixed="2.0.0"),
                                         plan={"pkg": ("1.0.0", "2.0.0", "behind")}, decided=patched).act), 1)   # (a fix since: shown)
        self.assertEqual(self.judged(self.vuln(kind="npm-via", fixed="1.0.1", published=self.NOW - 100 * self.DAY),
                                     decided={"CVE-1": ("not reachable", when, "only in a dev tool's tests")}).decided, 1)
        self.assertEqual(len(self.judged(self.vuln(published=self.NOW - 600 * self.DAY), decided={"CVE-1": ("patch", "2032-01-01", "old")}).act), 1)   # (past the review)
        with mock.patch("callboard.upkeep.rules_now", return_value=None):   # (no [upkeep] here: nothing decided)
            self.assertEqual(cves.decisions(), {})
        with mock.patch("callboard.upkeep.said", return_value=["CVE-1: not reachable, 2033-05-01, never given untrusted input, ever", "CVE-2: nonsense, 2033-05-01", "junk"]):
            self.assertEqual(cves.decisions(), {"CVE-1": ("not reachable", "2033-05-01", "never given untrusted input, ever")})   # (callboard.toml's lines; one that isn't a choice left out)

    def test_the_same_cve_twice_is_one(self):
        v = self.vuln(published=self.NOW - 100 * self.DAY)
        self.assertEqual(len(self.judged(v, v).act), 1)

    def test_what_pulls_a_package_in(self):
        from callboard import cves
        lock = {"packages": {"": {}, "node_modules/eslint": {"version": "9.0.0", "dependencies": {"esquery": "^1"}},
                             "node_modules/esquery": {"version": "1.5.0", "dependencies": {"estraverse": "^5"}},
                             "node_modules/estraverse": {"version": "5.3.0"}}}
        self.assertEqual(sorted(cves.lock_packages(lock, {"eslint"})),
                         [("eslint", "9.0.0", ""), ("esquery", "1.5.0", "eslint"), ("estraverse", "5.3.0", "eslint")])

    def test_osv_nvd_and_trivy_answers(self):
        from callboard import cves
        adv = {"id": "GHSA-x", "aliases": ["CVE-2026-1"], "published": "2026-10-01T00:00:00Z", "summary": "bad",
               "database_specific": {"severity": "high"},
               "affected": [{"package": {"ecosystem": "npm", "name": "esquery"}, "ranges": [{"events": [{"introduced": "0"}, {"fixed": "1.6.0"}]}]}]}

        def answer(url, body=None, headers=None):
            if url.endswith("querybatch"):
                assert body is not None
                return {"results": [{"vulns": [{"id": "GHSA-x"}]} if q["package"]["name"] == "esquery" else {} for q in body["queries"]]}
            return adv
        d = tempfile.mkdtemp(dir=TMP)
        with open(os.path.join(d, "lock.json"), "w") as fh:
            json.dump({"packages": {"node_modules/eslint": {"version": "9.0.0", "dependencies": {"esquery": "1"}},
                                    "node_modules/esquery": {"version": "1.5.0"}}}, fh)
        with open(os.path.join(d, "package.json"), "w") as fh:
            json.dump({"devDependencies": {"eslint": "9.0.0"}}, fh)
        with mock.patch.object(cves, "get_json", answer):
            got = cves.npm_vulns(os.path.join(d, "lock.json"), os.path.join(d, "package.json"))
        self.assertEqual([(v.id, v.package, v.kind, v.fixed, v.dep, v.severity) for v in got],
                         [("CVE-2026-1", "esquery", "npm-via", "1.6.0", "eslint", "HIGH")])
        nvd = {"vulnerabilities": [{"cve": {"id": "CVE-2026-2", "published": "2026-09-01T00:00:00.000",
                                            "descriptions": [{"lang": "en", "value": "overflow"}],
                                            "metrics": {"cvssMetricV31": [{"cvssData": {"baseSeverity": "CRITICAL"}}]},
                                            "configurations": [{"nodes": [{"cpeMatch": [{"vulnerable": True, "criteria": "cpe:2.3:a:ffmpeg:ffmpeg:*:*",
                                                                                         "versionEndExcluding": "8.0.1"}]}]}]}},
                                   {"cve": {"id": "CVE-2026-3", "vulnStatus": "Rejected"}}]}
        with mock.patch.object(cves, "get_json", return_value=nvd):
            got = cves.nvd_vulns([("ffmpeg", "ffmpeg", "ffmpeg", "8.0")], pause=0)
        self.assertEqual([(v.id, v.dep, v.fixed, v.severity) for v in got], [("CVE-2026-2", "ffmpeg", "8.0.1", "CRITICAL")])
        trivy = {"Metadata": {"ImageConfig": {"created": "2026-10-30T00:00:00Z"}},
                 "Results": [{"Class": "os-pkgs", "Vulnerabilities": [
                     {"VulnerabilityID": "CVE-2026-4", "PkgName": "libc6", "InstalledVersion": "2.41-1", "FixedVersion": "2.41-2, 2.42-1"},
                     {"VulnerabilityID": "CVE-2026-5", "PkgName": "libc6", "InstalledVersion": "2.41-1", "Status": "not_affected"}]},
                     {"Class": "lang-pkgs", "Vulnerabilities": [{"VulnerabilityID": "CVE-2026-6", "PkgName": "urllib3", "InstalledVersion": "2.7.0"}]}]}
        got = cves.trivy_vulns(trivy, "img")
        self.assertEqual([(v.id, v.kind, v.fixed) for v in got], [("CVE-2026-4", "debian", "2.41-2"), ("CVE-2026-6", "base", "")])
        self.assertTrue(got[0].built)

    def test_a_fix_nvd_dates_in_upstreams_git_is_checked_against_our_release(self):
        """NVD gives some fixes only as a date in upstream's git (git-master before a commit): a release made after it
        has the fix, so it's left out; one older, or that can't be dated, is shown as that, never as "no fix coming"."""
        from callboard import cves
        nvd = {"vulnerabilities": [{"cve": {"id": "CVE-2025-25468", "published": "2025-02-18T00:00:00.000",
                                            "configurations": [{"nodes": [{"cpeMatch": [{"vulnerable": True, "criteria": "cpe:2.3:a:ffmpeg:ffmpeg:*:*",
                                                                                         "versionEndExcluding": "2025-01-13"}]}]}]}}]}
        asked = []

        def answer(made):
            def get(url, body=None, headers=None):
                if "api.github.com" in url:
                    asked.append(url)
                    if made is None:
                        raise OSError("not reached")
                    return {"commit": {"committer": {"date": made}}}
                return nvd
            return get
        tags = {"ffmpeg": ("FFmpeg/FFmpeg", "n{version}")}   # (the listed dependency's repo= and tag=)
        with mock.patch.object(cves, "get_json", answer("2026-06-01T00:00:00Z")):
            self.assertEqual(cves.nvd_vulns([("ffmpeg", "ffmpeg", "ffmpeg", "9.0.2")], tags, pause=0), [])   # (made after the fix: it has it)
        self.assertEqual(asked, ["https://api.github.com/repos/FFmpeg/FFmpeg/commits/n9.0.2"])
        with mock.patch.object(cves, "get_json", answer("2024-12-01T00:00:00Z")):
            older = cves.nvd_vulns([("ffmpeg", "ffmpeg", "ffmpeg", "7.1")], tags, pause=0)
        with mock.patch.object(cves, "get_json", answer(None)):
            undated = cves.nvd_vulns([("ffmpeg", "ffmpeg", "ffmpeg", "9.0.2")], tags, pause=0)
        for got in (older, undated):
            self.assertEqual([(v.id, v.fixed) for v in got], [("CVE-2025-25468", "2025-01-13")])
            j = self.judged(*got, plan={"ffmpeg": (got[0].version, got[0].version, "current")})
            self.assertEqual(len(j.act), 1)
            self.assertIn("Fixed in ffmpeg's git on 2025-01-13 (NVD names no release)", j.act[0][1])
            self.assertNotIn("No fix coming", j.act[0][1])
        self.assertEqual(self.judged(*older, decided={"CVE-2025-25468": ("not reachable", "2033-05-01", "checked: has the fix")}).decided, 1)   # (a decision holds for one: there's no release to move to)

    def test_an_image_on_another_os_is_not_told_to_apt_get(self):
        """A published image built from an older Dockerfile (Alpine): its package's fix comes with the next build from this one."""
        from callboard import cves
        trivy = {"Metadata": {"OS": {"Family": "alpine"}, "ImageConfig": {"created": "2026-10-16T00:00:00Z"}},
                 "Results": [{"Class": "os-pkgs", "Vulnerabilities": [
                     {"VulnerabilityID": "CVE-2026-85091", "PkgName": "zlib", "InstalledVersion": "1.3.2-r0", "FixedVersion": "1.3.2-r1"}]}]}
        v = cves.trivy_vulns(trivy, "img")[0]
        self.assertEqual((v.kind, v.distro), ("debian", "alpine"))
        v.seen, v.built = self.NOW - 60 * self.DAY, self.NOW - 18 * self.DAY
        j = self.judged(v)
        self.assertEqual((j.act, j.shown, j.waited), ([], 0, 1))   # (fixed by the next build: waiting, not counted)
        self.assertEqual(j.waiting[0][0], "CVE-2026-85091 in zlib 1.3.2-r0 (Alpine, in img)")
        self.assertIn("built from an older Dockerfile", j.waiting[0][1])
        self.assertNotIn("apt-get", j.waiting[0][1])
        j = self.judged(self.vuln(kind="debian", package="libc6", fixed="2.41-2", image="img", distro="debian",
                                  seen=self.NOW - 9 * self.DAY, built=self.NOW - 20 * self.DAY))
        self.assertIn("apt-get install --only-upgrade libc6", j.act[0][1])   # (a Debian image: as before)

    def test_pips_own_packages_once_the_dockerfile_drops_pip(self):
        from callboard import cves
        v = self.vuln(kind="base", package="urllib3", version="2.7.0", fixed="2.8.0", image="img", seen=self.NOW - 30 * self.DAY)
        with mock.patch.object(cves, "drops_pip", return_value=True):
            j = self.judged(v)
            self.assertEqual((j.act, j.shown, j.waited), ([], 0, 1))
            self.assertIn("the Dockerfile now takes pip out", j.waiting[0][1])
        with mock.patch.object(cves, "drops_pip", return_value=False):
            j = self.judged(v)
            self.assertEqual((j.shown, j.waiting), (1, []))
            self.assertIn("remove pip from the Dockerfile's final stage", j.act[0][1])
        d = tempfile.mkdtemp(dir=TMP)
        with open(os.path.join(d, "Dockerfile"), "w", encoding="utf-8") as fh:
            fh.write("FROM python:3.15-slim\nRUN pip uninstall -y pip\n")
        with mock.patch.dict(os.environ, {"CALLBOARD_COPY": d}), mock.patch("callboard.upkeep.text_of", return_value=""):
            self.assertTrue(cves.drops_pip())   # (the copy's Dockerfile says so)

    def test_each_branch_looks_at_its_own_image(self):
        """[upkeep] images names what each branch publishes: a branch's look is of its own; one with none, all of them."""
        from callboard import cves
        named = ["main: ghcr.io/someone/app:latest", "dev: ghcr.io/someone/app:dev"]
        with mock.patch("callboard.upkeep.said", return_value=named):
            self.assertEqual(cves.images("dev"), ["ghcr.io/someone/app:dev"])
            self.assertEqual(cves.images("main"), ["ghcr.io/someone/app:latest"])
            self.assertEqual(cves.images(""), ["ghcr.io/someone/app:latest", "ghcr.io/someone/app:dev"])
        with mock.patch("callboard.upkeep.said", return_value=[]):
            self.assertEqual(cves.images("dev"), [])

    def test_the_days_look_is_kept_and_a_project_with_no_dockerfile_has_no_image_to_look_at(self):
        """What the copy pins is asked once a day: the Python packages and a listed one of OSV, a listed one's CPE of
        NVD; the same pins again ask nothing, a pin moved asks again. No Dockerfile: no build, no Trivy, no note."""
        from callboard import cves
        asked = []

        def answer(url, body=None, headers=None):
            asked.append(url)
            if url.endswith("querybatch"):
                return {"results": [{"vulns": [{"id": "GHSA-y"}]} if q["package"]["name"] == "flask" else {} for q in (body or {})["queries"]]}
            if "/v1/vulns/" in url:
                return {"id": "GHSA-y", "aliases": ["CVE-2026-9"], "published": "2026-10-01T00:00:00Z",
                        "affected": [{"package": {"ecosystem": "PyPI", "name": "flask"}, "ranges": [{"events": [{"fixed": "3.1.0"}]}]}]}
            return {"vulnerabilities": []}
        d = tempfile.mkdtemp(dir=TMP)
        inv = {"locks": [], "osv": [("Flask", "PyPI", "flask", "3.0.0"), ("oxipng", "crates.io", "oxipng", "10.0.0")], "cpe": [("ffmpeg", "ffmpeg", "ffmpeg", "8.0")],
               "repos": {}, "tags": {}, "pypi": ["flask"], "dockerfile": ""}
        steps = []
        with mock.patch.object(cves, "get_json", answer), mock.patch.object(cves, "_saved", lambda name: os.path.join(d, name)), \
                mock.patch.object(cves, "build_local", side_effect=AssertionError("no Dockerfile: nothing to build")), \
                mock.patch.object(cves, "scan", side_effect=AssertionError("no image to look at")), mock.patch.object(cves.time, "sleep"):
            vulns, released, notes = cves.look(inv, step=steps.append)
            self.assertEqual([(v.id, v.package, v.kind, v.fixed, v.dep) for v in vulns], [("CVE-2026-9", "Flask", "pin", "3.1.0", "Flask")])
            self.assertEqual((notes, len(steps), cves.parts(None, d)), ([], 3, 3))
            n = len(asked)
            self.assertEqual(cves.look(inv)[0], vulns)
            self.assertEqual(len(asked), n)   # (the day's answers: nothing asked)
            cves.look(dict(inv, cpe=[("ffmpeg", "ffmpeg", "ffmpeg", "8.1")]))
            self.assertGreater(len(asked), n)   # (a pin moved: asked again)


class PreviewsTests(unittest.TestCase):
    """Previews (callboard/previews.py): the project's tests on what comes next — the next Python, the pre-releases it
    names — in an environment of its own, run by the Unit Tests' runner, held to its integration's rules."""

    TEST = ("import unittest\nimport warnings\n\n\nclass T(unittest.TestCase):\n    def test_fine(self):\n        self.assertEqual(1, 1)\n\n"
            "    def test_old(self):\n        warnings.warn('going away', DeprecationWarning)\n")

    def project(self, test: str = TEST, settings: str = "", cmd: str = "callboard tool previews", **levels: str) -> str:
        """A project with a tests/test_x.py and a Previews integration (its settings as given), in a git repository."""
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        os.makedirs(os.path.join(folder, "tests"))
        with open(os.path.join(folder, "tests", "test_x.py"), "w", encoding="utf-8") as fh:
            fh.write(test)
        with open(os.path.join(folder, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write(f'[config]\nversion = 2\n\n[integrations.future]\ntitle = "Previews"\nkind = "previews"\ncmd = "{cmd}"\n\n[future]\n{settings}\n'
                     "[future.push]\n" + "".join(f'{k} = "{v}"\n' for k, v in {"failures": "fail", "warnings": "info", "skipped": "info", **levels}.items()))
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
        return folder

    def next_python(self, folder: str) -> tuple[str, str]:
        """A folder to put first on PATH, with the next Python in it (this one, by the name the next would have): (the
        folder, that name)."""
        fake = os.path.join(folder, "fakebin")
        os.makedirs(fake, exist_ok=True)
        name = f"python{sys.version_info[0]}.{sys.version_info[1] + 1}"
        with open(os.path.join(fake, name), "w", encoding="utf-8") as fh:
            fh.write(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
        os.chmod(os.path.join(fake, name), 0o755)
        return fake, name

    def run_tool(self, folder: str, *args: str, path: str = "", feed: bool = False) -> tuple[int, list[str]]:
        env = bare_env()
        env.update({"CALLBOARD_PROGRESS": "feed"} if feed else {})
        env["XDG_CACHE_HOME"] = os.path.join(folder, "cache")
        if path:
            env["PATH"] = path
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, "previews.py"), *args], cwd=folder, env=env, capture_output=True, text=True, timeout=300)
        return got.returncode, (got.stdout + got.stderr).rstrip("\n").split("\n")

    def test_the_tests_run_on_the_next_python_with_deprecations_as_errors(self):
        """The suite on the next Python, in an environment of its own in the project's cache: a deprecation the code
        meets is a failed test there (what the next release removes, said first), the result line says what it ran on,
        and the exit code is its rules'. strict = false lets the warning be a warning. The environment is kept: the next
        run doesn't make it again (--fresh does)."""
        folder = self.project()
        fake, _ = self.next_python(folder)
        path = fake + os.pathsep + os.environ.get("PATH", "")
        rc, lines = self.run_tool(folder, path=path)
        here = ".".join(map(str, sys.version_info[:2]))
        self.assertEqual(rc, 1, lines)
        self.assertRegex(lines[-1], rf"^1 passed · 1 failed · 0 warnings · 2 total · Python {re.escape(here)}")
        self.assertTrue(any("DeprecationWarning: going away" in x for x in lines), lines)
        made = os.path.join(folder, "cache", "callboard", "previews")
        (version,) = os.listdir(made)
        kept = os.path.join(made, version, "callboard-previews.json")
        stamp = os.path.getmtime(kept)
        self.assertFalse(os.path.exists(os.path.join(folder, ".venv")))   # (nothing of the project's own made or touched)
        rc, lines = self.run_tool(folder, path=path)
        self.assertEqual((rc, os.path.getmtime(kept)), (1, stamp), lines)
        rc, lines = self.run_tool(folder, "--fresh", path=path)
        self.assertEqual(rc, 1, lines)
        self.assertGreater(os.path.getmtime(kept), stamp)
        with open(os.path.join(folder, "callboard.toml"), encoding="utf-8") as fh:
            text = fh.read()
        with open(os.path.join(folder, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write(text.replace("[future]\n", "[future]\nstrict = false\n"))
        rc, lines = self.run_tool(folder, path=path)
        self.assertEqual(rc, 0, lines)
        self.assertRegex(lines[-1], r"^2 passed · 0 failed · \d+ warnings? · 2 total")
        # on the board: its own bar, the environment's steps then the tests
        from callboard.progress import FEED, record
        rc, lines = self.run_tool(folder, "--fresh", path=path, feed=True)
        bars = [r for r in (record(x) for x in lines if x.startswith(FEED)) if r and "bar" in r]
        self.assertEqual({b["bar"] for b in bars}, {"future"})
        self.assertTrue(any("making the environment on Python" in str(b.get("label")) for b in bars), bars)
        self.assertEqual((bars[-1]["tests"], bars[-1]["total"]), (True, 2))

    def test_an_interpreter_that_isnt_here_is_not_a_failure(self):
        """No next Python on this computer (and no uv to fetch it): the block isn't run and says what to install, exit 5
        (nothing known) — never red for the code. interpreter = "current" runs on the project's own; a value that's
        neither a version nor a word is said."""
        from callboard import policy
        folder = self.project(self.TEST.replace("warnings.warn('going away', DeprecationWarning)", "pass"))
        empty = os.path.join(folder, "empty")
        os.makedirs(empty)
        rc, lines = self.run_tool(folder, path=empty)
        nxt = f"{sys.version_info[0]}.{sys.version_info[1] + 1}"
        self.assertEqual(rc, policy.NOTRUN, lines)
        self.assertIn(f"Python {nxt} isn't on this computer", lines[-1])
        self.assertIn(f"brew install python@{nxt}", lines[-1])
        for value, want in (("current", 0), ("soon", policy.NOTRUN)):
            with open(os.path.join(folder, "callboard.toml"), encoding="utf-8") as fh:
                text = re.sub(r"\[future\]\n(interpreter = .*\n)?", f'[future]\ninterpreter = "{value}"\n', fh.read())
            with open(os.path.join(folder, "callboard.toml"), "w", encoding="utf-8") as fh:
                fh.write(text)
            rc, lines = self.run_tool(folder, path=empty)
            self.assertEqual(rc, want, lines)
        self.assertIn("next, current, or a version (3.16)", lines[-1])

    def test_the_environment_is_the_projects_requirements_then_the_prereleases(self):
        """The environment is made in order — the interpreter's venv, the project's development requirements, then the
        named packages at their newest pre-release over them — and what each pre-release came to is said with the run.
        One that can't be made (no build for the next Python yet) is said, taken away, and the block not run."""
        folder = self.project(settings='prereleases = ["homeassistant", "pytest-homeassistant-custom-component"]\n')
        with open(os.path.join(folder, "requirements_test.txt"), "w", encoding="utf-8") as fh:
            fh.write("pytest-homeassistant-custom-component\n")
        from callboard import previews, progress
        ran: list[list[str]] = []
        fail_on = ""

        real = subprocess.run

        def fake(cmd, **kw):
            if cmd[0] == "git":   # (how the project is read, not the environment's making)
                return real(cmd, **kw)
            ran.append(list(cmd))
            if cmd[1:3] == ["-m", "venv"]:
                os.makedirs(os.path.join(cmd[-1], "bin"), exist_ok=True)
                with open(os.path.join(cmd[-1], "bin", "python"), "w", encoding="utf-8") as fh:
                    fh.write("")
            if "list" in cmd:
                return subprocess.CompletedProcess(cmd, 0, json.dumps([{"name": "homeassistant", "version": "2026.12.0b3"},
                                                                       {"name": "pytest_homeassistant_custom_component", "version": "0.14.0b1"}]), "")
            bad = bool(fail_on) and fail_on in cmd
            return subprocess.CompletedProcess(cmd, 1 if bad else 0, "", "ERROR: No matching distribution found for homeassistant\n" if bad else "")
        bar = progress.Progress(1, tty=False, stream=io.StringIO(), bar="future")
        with mock.patch.object(previews, "ROOT", folder), mock.patch.object(previews.subprocess, "run", fake), \
                mock.patch.object(previews.home, "cache", lambda root=None, own=True: os.path.join(folder, "cache")), \
                mock.patch("callboard.envcheck.dev_requirements", lambda: []):
            self.assertEqual(previews.requirements(), ["-r", "requirements_test.txt"])
            python, said, why = previews.environment("/usr/bin/python3.16", "3.16.0a2", ["homeassistant", "pytest-homeassistant-custom-component"], False, bar)
            where = os.path.join(folder, "cache", "previews", "3.16.0a2")
            self.assertEqual((python, why), (os.path.join(where, "bin", "python"), ""))
            self.assertEqual(said, ["homeassistant 2026.12.0b3", "pytest-homeassistant-custom-component 0.14.0b1"])
            self.assertEqual(ran[0], ["/usr/bin/python3.16", "-m", "venv", "--clear", where])
            self.assertEqual(ran[1][3:], ["install", "--quiet", "--disable-pip-version-check", "-r", "requirements_test.txt"])
            self.assertEqual(ran[2][3:], ["install", "--quiet", "--disable-pip-version-check", "--upgrade", "--pre", "homeassistant", "pytest-homeassistant-custom-component"])
            # kept for the day while nothing it's made from changes: nothing run again; a requirement changed, made again
            n = len(ran)
            self.assertEqual(previews.environment("/usr/bin/python3.16", "3.16.0a2", ["homeassistant", "pytest-homeassistant-custom-component"], False, bar)[1], said)
            self.assertEqual(len(ran), n)
            with open(os.path.join(folder, "requirements_test.txt"), "a", encoding="utf-8") as fh:
                fh.write("freezegun\n")
            previews.environment("/usr/bin/python3.16", "3.16.0a2", ["homeassistant", "pytest-homeassistant-custom-component"], False, bar)
            self.assertGreater(len(ran), n)
            # a pre-release with no build for this Python: said as pip says it, the half-made environment taken away
            fail_on = "--pre"
            python, said, why = previews.environment("/usr/bin/python3.16", "3.16.0a2", ["homeassistant"], True, bar)
            self.assertEqual((python, said), ("", []))
            self.assertIn("installing the pre-releases of homeassistant failed: ERROR: No matching distribution found for homeassistant", why)
            self.assertFalse(os.path.exists(where))

    def test_a_project_with_a_route_of_its_own_runs_that(self):
        """callboard tool previews -- <command>: the project's own previews (an image built, say) run as they are, their
        arguments after them, and their exit code this block's."""
        folder = self.project(cmd="callboard tool previews -- sh -c 'echo own route $0; exit 4' said")
        rc, lines = self.run_tool(folder, "--", "sh", "-c", "echo own route $0; exit 4", "said")
        self.assertEqual((rc, lines), (4, ["own route said"]))
        rc, lines = self.run_tool(folder, "--")
        self.assertEqual(rc, 2, lines)

    def test_previews_is_a_kind_of_its_own_in_the_catalogue(self):
        """Previews is one of the catalogue's integrations, a kind of its own (its schema this tool's: the levels a run of
        tests has, and its interpreter, pre-releases and strictness), stopped when the Unit Tests fail, its pass kept for
        the code like any tests'. A setting of another kind's isn't one of its."""
        from callboard import catalog, plan, policy
        e = catalog.catalog()["future"]
        self.assertEqual((e["title"], e["kind"], e["cmd"], e["stop_with"], e["group"]), ("Previews", "previews", "callboard tool previews", ["unit"], "unit"))
        self.assertIn("previews", plan.RECORDED)
        self.assertIn("stop_with", catalog.FIELDS)
        folder = self.project(settings='interpreter = "3.16"\nprereleases = ["homeassistant"]\n')
        cfg = policy.Config(os.path.join(folder, "callboard.toml"))
        cfg.check()
        r = policy.rules("future", cfg=cfg)
        self.assertEqual((r.schema.kind, r.text("interpreter"), r.items("prereleases"), r.on("strict"), r.level("failures")),
                         ("previews", "3.16", ["homeassistant"], True, "fail"))
        own = self.project(cmd="python3 dev/future.py")   # (its own command: the catalogue's Previews all the same, by its id and kind)
        self.assertEqual(catalog.match(catalog.catalog(), policy.Config(os.path.join(own, "callboard.toml")).integration("future"), "future"), "future")
        bad = self.project(settings="workers = 4\n")
        with self.assertRaisesRegex(policy.ConfigError, "workers"):
            policy.rules("future", cfg=policy.Config(os.path.join(bad, "callboard.toml")))


class TourTests(unittest.TestCase):
    """The Tour's formulas (callboard/tour.py): what a kind of remote system is to the push, as data — a TrueNAS app, a
    Home Assistant box — each held to a closed format, a project's [tour] held to its formula, and bin/callboard running
    the steps the formula says, in order."""

    def ha_project(self, **tour: str) -> tuple[str, str, dict[str, str]]:
        """A Home Assistant integration's project, a folder standing for the box's config, and the environment a push to
        it runs in: ssh the box (this machine), and ``ha`` there writing what it's asked (HA_BAD: its check fails;
        the file ``down``: how many times ``ha core info`` says it isn't back yet)."""
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        project, box, fake = (os.path.join(folder, d) for d in ("project", "config", "bin"))
        os.makedirs(os.path.join(project, "custom_components", "my_thing"))
        os.makedirs(box)
        os.makedirs(fake)
        with open(os.path.join(project, "custom_components", "my_thing", "manifest.json"), "w", encoding="utf-8") as fh:
            json.dump({"domain": "my_thing", "name": "My Thing"}, fh)
        with open(os.path.join(project, "custom_components", "my_thing", "__init__.py"), "w", encoding="utf-8") as fh:
            fh.write("one\n")
        with open(os.path.join(project, "README.md"), "w", encoding="utf-8") as fh:   # (the project's, not the box's)
            fh.write("not copied\n")
        with open(os.path.join(fake, "ssh"), "w", encoding="utf-8") as fh:
            fh.write('#!/bin/bash\nwhile [ $# -gt 0 ]; do case "$1" in -o|-p|-l) shift 2 ;; -O) exit 0 ;; -*) shift ;; *) break ;; esac; done\n'
                     'shift; [ $# -eq 0 ] && exit 0; exec bash -c "$*"\n')
        with open(os.path.join(fake, "ha"), "w", encoding="utf-8") as fh:
            fh.write(f'#!/bin/bash\necho "$*" >> {folder}/ha-log\n'
                     '[ "$*" != "core check" ] || [ -z "$HA_BAD" ] || { echo "Invalid config for [my_thing]"; exit 1; }\n'
                     f'if [ "$*" = "core info" ] && [ -s {folder}/down ]; then n=$(cat {folder}/down); '
                     f'if [ "$n" -gt 0 ]; then echo $((n - 1)) > {folder}/down; echo "Home Assistant is not running"; exit 1; fi; fi\nexit 0\n')
        for name in ("ssh", "ha"):
            os.chmod(os.path.join(fake, name), 0o755)
        _toml(project, unit="echo 1 test passed")
        said = {"formula": "home-assistant", "host": "ha.example", "config": box, **tour}
        with open(os.path.join(project, "callboard.local.toml"), "w", encoding="utf-8") as fh:
            fh.write("[tour]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in said.items()))
        env = dict(os.environ, PATH=fake + os.pathsep + os.environ.get("PATH", ""), CALLBOARD_CONFIG=os.path.join(folder, "none"),
                   XDG_STATE_HOME=os.path.join(folder, "state"), XDG_CONFIG_HOME=os.path.join(folder, "xdg"), TMPDIR=folder, CALLBOARD_TOUR_NAP="0.1")
        env.pop("PLEXCACHE_PROGRESS", None)
        return project, folder, env

    def push(self, project: str, env: dict[str, str], *args: str) -> tuple[int, str]:
        got = subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), *(args or ("push", "local"))], cwd=project, env=env, capture_output=True,
                             text=True, timeout=120, stdin=subprocess.DEVNULL)
        return got.returncode, got.stdout + got.stderr

    def test_the_shipped_formulas_are_well_formed_and_say_what_they_were_run_on(self):
        """Every formula callboard ships reads clean; a TrueNAS app's is tested and says on what, Home Assistant's says it
        hasn't been run against a real box yet; and a [tour] with no formula is a TrueNAS app's, as it always was."""
        from callboard import tour
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tempfile.mkdtemp(dir=TMP)}):
            got = tour.formulas()
        self.assertEqual(sorted(got), ["home-assistant", "truenas-app"])
        self.assertEqual([f.get("error") for f in got.values()], [None, None])
        self.assertEqual((got["truenas-app"]["formula"]["status"], got["truenas-app"]["tested"]["on"]), ("tested", ["TrueNAS SCALE"]))
        self.assertEqual(got["home-assistant"]["formula"]["status"], "untested")
        t = tour.resolve({"app": "myapp", "dest": "/mnt/tank/apps//myapp/", "host": "nas.example"}, ROOT)
        self.assertEqual((t["formula"], t["name"], t["dest"], t["paths"], t["settings"]["user"]), ("truenas-app", "myapp", "/mnt/tank/apps/myapp", ["."], "truenas_admin"))
        self.assertEqual(t["steps"]["activate"]["run"], ["midclt", "call", "-j", "app.redeploy", "myapp"])
        self.assertEqual(t["steps"]["activate"]["fallback"][:3], ["sudo", "-n", "/usr/bin/midclt"])
        lines = dict(ln.split("=", 1) for ln in tour.shell_lines(t))
        self.assertEqual((lines["TN_APP"], lines["TN_PATHS"], lines["TOUR_ACTIVATE"]), ("myapp", ".", "midclt call -j app.redeploy myapp"))
        # (set up: a formula named, or the app and the folder a TrueNAS Tour needs — from [tour] or the files before it)
        self.assertEqual([tour.set_up(t_, b) for t_, b in (({}, {}), ({"host": "x"}, {}), ({"formula": "home-assistant"}, {}), ({"app": "a"}, {"dest": "/d"}))],
                         [False, False, True, True])

    def test_a_home_assistant_tour_is_worked_out_from_the_project(self):
        """A Home Assistant integration's Tour needs one line: the domain is its manifest.json's, the rest the formula's
        defaults. Only the integration's own folder is mirrored (never the box's config whole), and what a project gives
        is held to its type."""
        from callboard import tour
        project, _, _ = self.ha_project()
        t = tour.resolve({"formula": "home-assistant"}, project)
        self.assertEqual(t["settings"], {"host": "homeassistant.local", "user": "root", "port": "22", "web_port": "8123", "config": "/config", "domain": "my_thing"})
        self.assertEqual((t["dest"], t["paths"], t["name"], t["whole"]), ("/config", ["custom_components/my_thing"], "Home Assistant", False))
        self.assertEqual([(k, v["run"], v["login_shell"], v["wait"]) for k, v in t["steps"].items()],
                         [("check", ["ha", "core", "check"], True, 0), ("activate", ["ha", "core", "restart"], True, 0), ("verify", ["ha", "core", "info"], True, 300)])
        # (the shared KEY=value file's NAS — its host, its admin — is a TrueNAS Tour's alone: never where a Home Assistant push goes)
        before = {"host": "nas.example", "user": "truenas_admin", "port": "2222", "dest": "/mnt/tank/app"}
        self.assertEqual(tour.resolve({"formula": "home-assistant"}, project, before)["settings"], t["settings"])
        self.assertEqual(tour.resolve({"app": "myapp"}, project, before)["settings"]["host"], "nas.example")
        self.assertTrue(tour.fits(tour.formula("home-assistant"), project))
        self.assertFalse(tour.fits(tour.formula("home-assistant"), ROOT))
        os.makedirs(os.path.join(project, "custom_components", "other"))
        with open(os.path.join(project, "custom_components", "other", "manifest.json"), "w", encoding="utf-8") as fh:
            json.dump({"domain": "other"}, fh)
        with self.assertRaisesRegex(tour.FormulaError, "2 files here match .* so say which"):
            tour.resolve({"formula": "home-assistant"}, project)
        self.assertEqual(tour.resolve({"formula": "home-assistant", "domain": "other"}, project)["paths"], ["custom_components/other"])
        for table, why in (({"formula": "home-assistant", "domain": "../etc"}, "doesn't look like one word"),
                           ({"formula": "home-assistant", "domain": "x", "host": "-oProxyCommand=evil"}, "doesn't look like a host name"),
                           ({"formula": "home-assistant", "domain": "x", "config": "//"}, "can't be /"),
                           ({"formula": "home-assistant", "domain": "x", "config": "/config/../etc"}, "can't have . or .. in it"),
                           ({"formula": "home-assistant", "domain": "x", "app": "myapp"}, r"\[tour\] app: not a setting of the Tour"),
                           ({"formula": "nothing-here"}, "no such formula"), ({"formula": "../x"}, "a formula's id")):
            with self.subTest(table=table), self.assertRaisesRegex(tour.FormulaError, why):
                tour.resolve(table, project)
        with self.assertRaisesRegex(tour.FormulaError, "domain isn't set"):   # (no manifest to read it from: said, with where it's read)
            tour.resolve({"formula": "home-assistant"}, ROOT)

    def test_a_formula_is_data_held_to_a_closed_format(self):
        """A formula can only say what the engine knows: a key it doesn't is an error, a step's command is a list of plain
        words (never a shell line, never a word a shell would read as its own), and every {setting} it fills in is one of
        its own. One of this computer's own is "custom", and can't stand in for a shipped one."""
        from callboard import tour
        with open(os.path.join(DEVLIB, "formulas", "home-assistant.toml"), "rb") as fh:
            good = tomllib.load(fh)
        self.assertEqual(tour.check(good, "home-assistant"), [])
        import copy

        def broken(change) -> str:
            data = copy.deepcopy(good)
            change(data)
            return "\n".join(tour.check(data, "home-assistant"))
        for change, why in ((lambda d: d["steps"]["activate"].update(run="ha core restart"), "a list of words"),
                            (lambda d: d["steps"]["activate"].update(run=["sh", "-c", "ha core restart; rm -rf /"]), "has a letter a command's word can't"),
                            (lambda d: d["steps"]["activate"].update(run=["ha", "$(reboot)"]), "has a letter a command's word can't"),
                            (lambda d: d["steps"]["activate"].update(run=["ha", "{nothing}"]), "isn't one of the formula's settings"),
                            (lambda d: d["steps"]["activate"].update(shell="ha core restart"), "shell: not a key of this step"),
                            (lambda d: d["steps"].update(cleanup={"run": ["rm"]}), r"\[steps.cleanup\]: not a step"),
                            (lambda d: d["steps"].pop("activate"), r"\[steps.activate\]: missing"),
                            (lambda d: d["steps"]["check"].update(wait=5), "wait: not a key of this step"),
                            (lambda d: d.update(hooks={"before": "x"}), r"\[hooks\]: not a table of a formula"),
                            (lambda d: d["settings"]["domain"].update(type="anything"), "needs a type"),
                            (lambda d: d["settings"].pop("host"), "every formula has one"),
                            (lambda d: d["copy"].update(dest="{nowhere}"), "isn't one of the formula's settings"),
                            (lambda d: d["copy"].update(script="x"), "script: not a key of the copy"),
                            (lambda d: d["formula"].update(status="tested"), "says which systems it was run against"),
                            (lambda d: d["formula"].update(id="other"), "its file's name"),
                            (lambda d: d["formula"].update(name='x"; reboot #'), "one line of text")):
            with self.subTest(why=why):
                self.assertRegex(broken(change), why)
        # this computer's own formulas: read from its config folder, "custom" whatever they say, a shipped one's id not theirs to take
        xdg = tempfile.mkdtemp(dir=TMP)
        mine = os.path.join(xdg, "callboard", "formulas")
        os.makedirs(mine)
        from callboard import policy
        own = copy.deepcopy(good)
        own["formula"].update(id="my-box", title="My box", status="tested")
        own["tested"] = {"on": ["mine"]}
        own["steps"]["activate"]["run"] = ["systemctl", "restart", "{domain}"]
        evil = copy.deepcopy(good)
        evil["steps"]["activate"]["run"] = ["reboot"]
        for name, data in (("my-box", own), ("home-assistant", evil)):
            with open(os.path.join(mine, name + ".toml"), "w", encoding="utf-8") as fh:
                fh.write(policy.dumps(data))
        with open(os.path.join(mine, "broken.toml"), "w", encoding="utf-8") as fh:
            fh.write("[formula]\nid = \"broken\"\n")
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": xdg}):
            got = tour.formulas()
            self.assertEqual((got["my-box"]["formula"]["status"], got["my-box"]["custom"]), ("custom", True))
            self.assertEqual((got["home-assistant"]["custom"], got["home-assistant"]["steps"]["activate"]["run"]), (False, ["ha", "core", "restart"]))
            self.assertIn("[copy]: missing", got["broken"]["error"])
            project, _, _ = self.ha_project()
            self.assertEqual(tour.resolve({"formula": "my-box"}, project)["steps"]["activate"]["run"], ["systemctl", "restart", "my_thing"])
            with self.assertRaisesRegex(tour.FormulaError, "broken.toml"):
                tour.resolve({"formula": "broken"}, project)

    def test_the_tool_lists_shows_and_checks(self):
        """callboard tool tour: list (each formula, its status, whether it fits this project), show (this project's Tour
        as it resolves, every command a push would run, nothing run) and check (a formula's file held to the format)."""
        project, folder, env = self.ha_project()
        tool = [sys.executable, os.path.join(DEVLIB, "tour.py")]
        run = lambda *a: subprocess.run([*tool, *a], cwd=project, env=dict(env, CALLBOARD_PROJECT=project), capture_output=True, text=True, timeout=60)
        got = run("list")
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertRegex(got.stdout, r"home-assistant\s+untested\s+Home Assistant · fits this project")
        self.assertRegex(got.stdout, r"truenas-app\s+tested on TrueNAS SCALE\s+TrueNAS app\n")
        got = run("show")
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertIn("Home Assistant (home-assistant, untested) · root@ha.example port 22", got.stdout)
        self.assertIn(f"copy    custom_components/my_thing/  to  ha.example:{folder}/config/custom_components/my_thing/", got.stdout)
        self.assertIn("check   sh -l -c 'ha core check'", got.stdout)
        self.assertIn("activate sh -l -c 'ha core restart'", got.stdout)
        self.assertIn("verify  sh -l -c 'ha core info'  (asked for up to 300 s)", got.stdout)
        self.assertFalse(os.path.exists(os.path.join(folder, "ha-log")))   # (nothing was run)
        self.assertEqual(run("check", os.path.join(DEVLIB, "formulas", "truenas-app.toml")).stdout.strip(), os.path.join(DEVLIB, "formulas", "truenas-app.toml") + ": ok")
        bad = os.path.join(folder, "bad.toml")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write('[formula]\nid = "bad"\ntitle = "Bad"\nname = "Bad"\n[settings]\n[copy]\ndest = "/x"\npaths = ["a"]\n[steps.activate]\nrun = "reboot now"\n')
        got = run("check", bad)
        self.assertEqual(got.returncode, 2)
        self.assertIn("[steps.activate] run: a list of words", got.stderr)
        self.assertIn("[settings] host: every formula has one", got.stderr)
        os.remove(os.path.join(project, "callboard.local.toml"))
        self.assertEqual((run("show").returncode, "Tour isn't set up" in run("show").stdout), (5, True))

    @needs(command="rsync")   # (callboard copies with it)
    @needs(command="bash")
    def test_a_push_to_home_assistant_copies_checks_restarts_and_waits(self):
        """A push by the Home Assistant formula: the integration's folder alone mirrored into the box's config, the
        configuration checked there before anything restarts, Home Assistant restarted, and asked until it's back. A check
        that fails leaves Home Assistant running what it had (copied, not restarted: the push failed, the restart owed); one that never
        comes back is said with what to look at. callboard restart restarts and waits, copying nothing."""
        project, folder, env = self.ha_project()
        box = os.path.join(folder, "config", "custom_components", "my_thing")
        asked = lambda: _read(os.path.join(folder, "ha-log"), encoding="utf-8").split("\n")[:-1]
        with open(os.path.join(folder, "down"), "w", encoding="utf-8") as fh:
            fh.write("2\n")   # (not back the first two times it's asked)
        rc, out = self.push(project, env)
        self.assertEqual(rc, 0, out)
        self.assertIn("Copied 2 files · restarted Home Assistant", out)
        self.assertEqual(_read(os.path.join(box, "__init__.py"), encoding="utf-8"), "one\n")
        self.assertEqual(sorted(os.listdir(os.path.join(folder, "config"))), ["custom_components"])   # (the integration's folder, nothing else of the project)
        self.assertEqual(asked(), ["core check", "core restart", "core info", "core info", "core info"])
        # callboard status (the UI's Connected to): which formula, what it restarts, and in sync now — nothing run on the box
        got = subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), "status", "local", "--json"], cwd=project, env=env, capture_output=True, text=True,
                             timeout=120, stdin=subprocess.DEVNULL)
        st = json.loads(got.stdout)
        self.assertEqual((st["formula"], st["title"], st["app"], st["host"], st["web_port"], st["reachable"], st["changes"]["total"]),
                         ("home-assistant", "Home Assistant", "Home Assistant", "ha.example", 8123, True, 0))
        self.assertEqual(len(asked()), 5)
        # a file gone here is removed there (inside the integration's folder), and what's beside it on the box is left alone
        os.makedirs(os.path.join(folder, "config", "custom_components", "someone_elses"))
        with open(os.path.join(box, "stale.py"), "w", encoding="utf-8") as fh:
            fh.write("old\n")
        with open(os.path.join(project, "custom_components", "my_thing", "__init__.py"), "w", encoding="utf-8") as fh:
            fh.write("two\n")
        # the check fails: copied, Home Assistant not restarted, and said
        os.remove(os.path.join(folder, "ha-log"))
        rc, out = self.push(project, dict(env, HA_BAD="1"))
        self.assertEqual(rc, 1, out)   # (the Tour's block failed: the run did)
        self.assertIn("Invalid config for [my_thing]", out)
        self.assertIn("the check on ha.example failed (above), so Home Assistant wasn't restarted", out)
        self.assertEqual(asked(), ["core check"])
        self.assertEqual(_read(os.path.join(box, "__init__.py"), encoding="utf-8"), "two\n")
        self.assertFalse(os.path.exists(os.path.join(box, "stale.py")))
        self.assertTrue(os.path.isdir(os.path.join(folder, "config", "custom_components", "someone_elses")))
        # callboard restart: the restart owed since that copy, and the wait; nothing copied
        os.remove(os.path.join(folder, "ha-log"))
        rc, out = self.push(project, env, "restart")
        self.assertEqual(rc, 0, out)
        self.assertIn("Nothing copied · restarted Home Assistant", out)
        self.assertEqual(asked(), ["core restart", "core info"])
        # restarted, but it never answers: said with what to look at (a warning: the code is on it)
        os.remove(os.path.join(folder, "ha-log"))
        with open(os.path.join(folder, "down"), "w", encoding="utf-8") as fh:
            fh.write("9999\n")
        short = os.path.join(folder, "xdg", "callboard", "formulas")
        os.makedirs(short)
        with open(os.path.join(DEVLIB, "formulas", "home-assistant.toml"), encoding="utf-8") as fh:
            text = fh.read().replace('id = "home-assistant"', 'id = "ha-short"').replace("wait = 300", "wait = 1")
        with open(os.path.join(short, "ha-short.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)
        with open(os.path.join(project, "callboard.local.toml"), "w", encoding="utf-8") as fh:
            fh.write(f'[tour]\nformula = "ha-short"\nhost = "ha.example"\nconfig = "{folder}/config"\n')
        rc, out = self.push(project, env, "restart")
        self.assertEqual(rc, 4, out)
        self.assertIn("restarted Home Assistant, but it hasn't come back after 1 s: check that the SSH add-on is running", out)
        self.assertEqual(asked()[0], "core restart")


    def test_a_tour_host_may_be_several_addresses_each_held_and_the_first_its_own(self):
        """A remote at more than one address (its LAN name, its tailnet one): [tour] host a list, or one line with commas.
        Each is held to a host's letters; the first is the remote's own (its steps, its help), and bin/callboard is told
        them all (TOUR_HOSTS) to try in turn. The Integrations page's push says them too."""
        from callboard import tour
        project, _, _ = self.ha_project()
        for said in (["ha.local", "ha.tail1234.ts.net"], "ha.local, ha.tail1234.ts.net", "ha.local ha.tail1234.ts.net"):
            t = tour.resolve({"formula": "home-assistant", "host": said}, project)
            self.assertEqual((t["settings"]["host"], t["hosts"]), ("ha.local", ["ha.local", "ha.tail1234.ts.net"]))
            lines = dict(ln.split("=", 1) for ln in tour.shell_lines(t))
            self.assertEqual((lines["TN_HOST"], lines["TOUR_HOSTS"]), ("ha.local", "ha.local ha.tail1234.ts.net"))
        t = tour.resolve({"formula": "home-assistant", "host": "ha.local"}, project)
        self.assertEqual((t["hosts"], dict(ln.split("=", 1) for ln in tour.shell_lines(t))["TOUR_HOSTS"]), (["ha.local"], "ha.local"))
        for bad in (["ha.local", "-oProxyCommand=evil"], [], ["ha.local", 7]):
            with self.assertRaises(tour.FormulaError):
                tour.resolve({"formula": "home-assistant", "host": bad}, project)
        self.assertEqual(tour.facts({"formula": "home-assistant"}, {"host": ["a.local", "b.ts.net"]}, project)["push"]["hosts"], ["a.local", "b.ts.net"])

    @needs(command="rsync")   # (callboard copies with it)
    @needs(command="bash")
    def test_a_push_tries_each_of_the_remotes_addresses_and_goes_to_the_first_that_answers(self):
        """With several addresses, a push asks each in turn and goes to the first that answers, its copy and restart
        there too; none answering is said with every address tried."""
        project, folder, env = self.ha_project(host=cast(Any, ["dead.example", "ha.example"]))
        with open(os.path.join(folder, "bin", "ssh"), "w", encoding="utf-8") as fh:   # (dead.*: never answers)
            fh.write(f'#!/bin/bash\nwhile [ $# -gt 0 ]; do case "$1" in -o|-p|-l) shift 2 ;; -O) exit 0 ;; -*) shift ;; *) break ;; esac; done\n'
                     f'echo "$1" >> {folder}/ssh-log\n'
                     'case "$1" in *@dead*) echo "ssh: connect to host ${1#*@} port 22: Operation timed out" >&2; exit 255 ;; esac\n'
                     'shift; [ $# -eq 0 ] && exit 0; exec bash -c "$*"\n')
        rc, out = self.push(project, env)
        self.assertEqual(rc, 0, out)
        self.assertIn("Copied 2 files · restarted Home Assistant", out)
        tried = _read(os.path.join(folder, "ssh-log"), encoding="utf-8").split()
        self.assertEqual(tried[:2], ["root@dead.example", "root@ha.example"])
        self.assertEqual(tried.count("root@dead.example"), 1)   # (asked once: the copy and the restart went where it answered)
        with open(os.path.join(project, "callboard.local.toml"), "w", encoding="utf-8") as fh:
            fh.write(f'[tour]\nformula = "home-assistant"\nhost = ["dead.example", "dead2.example"]\nconfig = "{folder}/config"\n')
        rc, out = self.push(project, env)
        self.assertNotEqual(rc, 0, out)
        self.assertIn("can't connect", out.lower())
        self.assertIn("one of dead.example, dead2.example (each was tried)", out)

    def test_a_tour_names_its_remotes_each_with_what_it_shares_and_its_own(self):
        """A [tour] with remotes ([tour.remotes.<name>]): what [tour] says is every remote's whose formula has that
        setting, a remote's own says over it, and this computer's file lays its host on the remote of that name. The
        default is [tour] default (else the first one on); --to names one, several, or all that are on. A [tour] that
        names none is the one remote it always was, and the file is written back a table a remote."""
        from callboard import policy, tour
        shared = {"formula": "truenas-app", "paths": ["app"], "app": "myapp", "default": "nas2",
                  "remotes": {"nas": {"dest": "/mnt/tank/apps/myapp"}, "nas2": {"dest": "/mnt/pool/apps/myapp", "app": "other"},
                              "box": {"formula": "home-assistant", "domain": "my_thing", "enabled": False}}}
        local = {"remotes": {"nas": {"host": "10.0.0.1"}, "nas2": {"host": "10.0.0.2", "user": "admin"}, "box": {"host": "ha.example"}}}
        table = tour.laid(shared, local)
        tour.validate(table)
        each = tour.remotes(table)
        self.assertEqual(list(each), ["nas", "nas2", "box"])
        self.assertEqual(each["nas"], {"formula": "truenas-app", "paths": ["app"], "app": "myapp", "dest": "/mnt/tank/apps/myapp", "host": "10.0.0.1"})
        self.assertEqual((each["nas2"]["app"], each["nas2"]["user"]), ("other", "admin"))
        # (a Home Assistant box has no app, and its own paths: [tour]'s are the TrueNAS remotes' alone)
        self.assertEqual(each["box"], {"formula": "home-assistant", "domain": "my_thing", "enabled": False, "host": "ha.example"})
        self.assertEqual((tour.default_remote(table), tour.targets(table), tour.targets(table, "nas"), tour.targets(table, "nas2,nas,nas2"), tour.targets(table, "all")),
                         ("nas2", ["nas2"], ["nas"], ["nas2", "nas"], ["nas", "nas2"]))
        self.assertEqual(tour.default_remote({k: v for k, v in table.items() if k != "default"}), "nas")
        self.assertTrue(tour.set_up(table))
        self.assertFalse(tour.set_up({**table, "enabled": False}))
        self.assertEqual(tour.targets({**table, "remotes": {**table["remotes"], "nas": {**table["remotes"]["nas"], "enabled": False}}}, "all"), ["nas2"])
        t = tour.resolve(table, ROOT)
        self.assertEqual((t["remote"], t["others"], t["name"], t["dest"], t["settings"]["host"], t["settings"]["user"], t["paths"]),
                         ("nas2", ["nas"], "other", "/mnt/pool/apps/myapp", "10.0.0.2", "admin", ["app"]))
        t = tour.resolve(table, ROOT, {"host": "from.the.old.file", "app": "old"}, "nas")   # (the KEY=value files: never a named remote's)
        self.assertEqual((t["remote"], t["others"], t["name"], t["settings"]["host"], t["settings"]["user"]), ("nas", ["nas2"], "myapp", "10.0.0.1", "truenas_admin"))
        lines = dict(ln.split("=", 1) for ln in tour.shell_lines(t))
        self.assertEqual((lines["TOUR_REMOTE"], lines["TOUR_OTHERS"], lines["TN_HOST"]), ("nas", "nas2", "10.0.0.1"))
        # one remote, no name: as it always was
        flat = {"app": "myapp", "dest": "/mnt/tank/apps/myapp", "host": "nas.example"}
        t = tour.resolve(flat, ROOT)
        self.assertEqual((tour.remotes(flat), tour.default_remote(flat), tour.targets(flat), tour.targets(flat, "all"), t["remote"], t["others"]),
                         ({"": flat}, "", [""], [""], "", []))
        lines = dict(ln.split("=", 1) for ln in tour.shell_lines(t))
        self.assertEqual((lines["TOUR_REMOTE"], lines["TOUR_OTHERS"]), ("", ""))
        # what can't be: said
        for bad, to, why in ((table, "box", "that remote is off"), (table, "nope", "no such remote (this project's: nas, nas2, box)"),
                             (flat, "nas", "this project's Tour is one remote, with no name"),
                             ({**table, "remotes": {"nas": {"enabled": False}}, "default": "nas"}, "all", "none of this project's remotes is on")):
            with self.subTest(to=to), self.assertRaises(tour.FormulaError) as e:
                tour.targets(bad, to)
            self.assertIn(why, str(e.exception))
        table = {k: v for k, v in table.items() if k != "default"}
        for bad, why in (({**table, "default": "gone"}, "[tour] default = 'gone': not one of the remotes (nas, nas2, box)"),
                         ({**flat, "default": "nas"}, "[tour] default: the remote a push goes to"),
                         ({**table, "remotes": {"NAS": {}}}, "[tour.remotes.NAS]: a remote's name is lower-case letters, digits and -"),
                         ({**table, "remotes": {"all": {}}}, "[tour.remotes.all]: a remote's name"),
                         ({**table, "remotes": "nas"}, "[tour.remotes]: a table for each remote"),
                         ({**table, "remotes": {"nas": {"dest": "/d", "config": "/config"}}}, "[tour.remotes.nas] config: not a setting of the Tour"),
                         ({**table, "remotes": {"nas": {"dest": "relative"}}}, "TN_DEST must be an absolute path"),
                         ({**table, "nope": 1}, "[tour] nope: not a setting of any remote's formula here"),
                         ({**table, "app": "Not An App"}, "TN_APP 'Not An App' doesn't look like a TrueNAS app name"),
                         ({**table, "remotes": {"nas": {"formula": "nope"}}}, "no such formula")):
            with self.subTest(why=why), self.assertRaises(tour.FormulaError) as e:
                tour.validate(bad)
            self.assertIn(why, str(e.exception))
        with self.assertRaises(tour.FormulaError) as e:   # (a setting a remote needs, missing: said by that remote's table)
            tour.resolve({"remotes": {"nas": {"app": "a", "dest": "/d"}}}, ROOT)
        self.assertEqual(str(e.exception), "TN_HOST isn't set: [tour.remotes.nas] host in callboard.toml or callboard.local.toml")
        # the file, written back (the Integrations page's save): [tour], then a table a remote
        text = policy.dumps({"config": {"version": 2}, "tour": shared})
        self.assertIn('\n[tour]\nformula = "truenas-app"\npaths = ["app"]\napp = "myapp"\ndefault = "nas2"\n\n[tour.remotes.nas]\ndest = "/mnt/tank/apps/myapp"\n\n[tour.remotes.nas2]\n', text)
        self.assertEqual(tomllib.loads(text)["tour"], shared)
        # the Integrations page's facts: each remote as it resolves, the page's own push the default's
        got = tour.facts(shared, local, ROOT)
        self.assertEqual([(r["name"], r["default"], r["on"], bool(r["push"])) for r in got["remotes"]],
                         [("nas", False, True, True), ("nas2", True, True, True), ("box", False, False, True)])
        self.assertEqual((got["default_remote"], got["set_up"], got["push"]["remote"], got["push"]["host"], got["error"]), ("nas2", True, "nas2", "10.0.0.2", ""))
        self.assertEqual((tour.facts(flat, {}, ROOT)["remotes"], tour.facts(flat, {}, ROOT)["push"]["remote"]), ([], ""))

    def two_boxes(self) -> tuple[str, str, dict[str, str]]:
        """ha_project, its Tour two remotes: ``one`` (the default: the box's config) and ``dev`` (a second box's, config2 —
        named as a code is, which a remote may be), what they share said once in callboard.toml."""
        project, folder, env = self.ha_project()
        os.makedirs(os.path.join(folder, "config2"))
        with open(os.path.join(project, "callboard.toml"), "a", encoding="utf-8") as fh:
            fh.write('\n[tour]\nformula = "home-assistant"\n\n[tour.remotes.one]\n\n[tour.remotes.dev]\n')
        with open(os.path.join(project, "callboard.local.toml"), "w", encoding="utf-8") as fh:
            fh.write(f'[tour.remotes.one]\nhost = "one.example"\nconfig = "{folder}/config"\n\n[tour.remotes.dev]\nhost = "dev.example"\nconfig = "{folder}/config2"\n')
        return project, folder, env

    def test_a_push_goes_to_the_remote_named_and_a_check_shows_each(self):
        """A Tour of two remotes: a push goes to the default one, --to to the one named (a name that's a code's too), --to
        all to each in turn; callboard status answers for one (--json) or each; and a check's board has a block for the
        other remote, saying how it stands and how to push it — grey, failing nothing."""
        project, folder, env = self.two_boxes()
        one, dev = (os.path.join(folder, d, "custom_components", "my_thing", "__init__.py") for d in ("config", "config2"))
        status = lambda *args: subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), "status", "local", *args], cwd=project, env=env,
                                              capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        rc, out = self.push(project, env)   # (no remote named: the default, the first)
        self.assertEqual(rc, 0, out)
        self.assertIn("Tour: one", out)
        self.assertIn("Copied 2 files · restarted Home Assistant", out)
        self.assertTrue(os.path.isfile(one))
        self.assertFalse(os.path.exists(dev))
        st = json.loads(status("--json").stdout)
        self.assertEqual((st["remote"], st["others"], st["host"], st["changes"]["total"]), ("one", ["dev"], "one.example", 0))
        st = json.loads(status("--json", "--to", "dev").stdout)
        self.assertEqual((st["remote"], st["others"], st["host"], st["dest"], st["changes"]["total"]), ("dev", ["one"], "dev.example", f"{folder}/config2", 2))
        got = status("--to", "all")
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual([ln for ln in got.stdout.split("\n") if ln.startswith(("Remote:", "In sync", "2 files"))],
                         ["Remote: one", "In sync", "Remote: dev", "2 files to push · 2 new"])
        got = status("--json", "--to", "all")
        self.assertEqual((got.returncode, got.stdout), (1, ""))
        self.assertIn("callboard status --json answers for one remote at a time (--to one)", got.stderr)
        # a check: this run's remote in its Sync block, the other's a block of its own
        got = subprocess.run([os.path.join(CALLBOARD, "bin", "callboard"), "local"], cwd=project, env=env, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        out = got.stdout + got.stderr
        self.assertEqual(got.returncode, 0, out)
        self.assertIn("Tour: dev", out)
        self.assertIn("2 files to push · 2 new · to push it: callboard push local --to dev", out)
        self.assertFalse(os.path.exists(dev))   # (asked, nothing copied)
        # --to dev: that remote alone (dev the remote, local the code)
        rc, out = self.push(project, env, "push", "local", "--to", "dev")
        self.assertEqual(rc, 0, out)
        self.assertIn("Tour: dev", out)
        self.assertEqual(_read(dev, encoding="utf-8"), "one\n")
        # --to all: each in turn, the checks alongside the first
        with open(os.path.join(project, "custom_components", "my_thing", "__init__.py"), "w", encoding="utf-8") as fh:
            fh.write("two\n")
        os.remove(os.path.join(folder, "ha-log"))
        rc, out = self.push(project, env, "push", "local", "--to=all")
        self.assertEqual(rc, 0, out)
        self.assertEqual((_read(one, encoding="utf-8"), _read(dev, encoding="utf-8")), ("two\n", "two\n"))
        self.assertEqual(out.count("Copied 1 file · restarted Home Assistant"), 2, out)
        self.assertEqual(_read(os.path.join(folder, "ha-log"), encoding="utf-8").split("\n")[:-1], ["core check", "core restart", "core info"] * 2)
        self.assertEqual(out.count("Unit Tests: PASSED"), 1, out)   # (the unit tests: once, with the first)
        # a remote that isn't there, and several on a check: said, nothing run
        for args, why in ((("push", "local", "--to", "nope"), "--to nope: no such remote (this project's: one, dev)"),
                          (("local", "--to", "all"), "--to all: a check is one remote's push away"),
                          (("push", "local", "--to", "One"), "--to One: a remote's name is lower-case letters, digits and -")):
            with self.subTest(args=args):
                rc, out = self.push(project, env, *args)
                self.assertIn(rc, (1, 2), out)
                self.assertIn(why, out)

    def test_the_integrations_page_keeps_a_tours_remotes(self):
        """The Tour's panel saves what [tour] says for all its remotes: each remote's own table, in either file, and which
        is the default stay as they were; what a push runs is the default remote's, each remote listed as it resolves."""
        from callboard import catalog, devui, policy
        project, folder, _env = self.two_boxes()
        read = lambda name: tomllib.loads(_read(os.path.join(project, name), encoding="utf-8"))["tour"]
        e = next(x for x in catalog.entries(policy.Config(os.path.join(project, "callboard.toml")), project) if x["key"] == "tour")
        self.assertEqual((e["enabled"], e["ready"], e["tour"]["default_remote"], e["tour"]["push"]["host"]), (True, True, "one", "one.example"))
        self.assertEqual([(r["name"], r["default"], r["on"], r["push"]["host"], r["push"]["dest"]) for r in e["tour"]["remotes"]],
                         [("one", True, True, "one.example", f"{folder}/config"), ("dev", False, True, "dev.example", f"{folder}/config2")])
        data = devui.Data(runs=tempfile.mkdtemp(dir=TMP), root=project)
        data.tour({"shared": {"formula": "home-assistant", "domain": "my_thing"}, "local": {"user": "me"}})
        self.assertEqual(read("callboard.toml"), {"formula": "home-assistant", "domain": "my_thing", "remotes": {"one": {}, "dev": {}}})
        self.assertEqual(read("callboard.local.toml"), {"user": "me", "remotes": {"one": {"host": "one.example", "config": f"{folder}/config"},
                                                                                   "dev": {"host": "dev.example", "config": f"{folder}/config2"}}})
        t = policy.Config(os.path.join(project, "callboard.toml")).table("tour")
        from callboard import tour
        self.assertEqual([tour.resolve(t, project, None, n)["settings"]["user"] for n in ("one", "dev")], ["me", "me"])
        with self.assertRaisesRegex(ValueError, "not a setting of any remote's formula here"):   # (held to the remotes' formulas before anything is written)
            data.tour({"shared": {"formula": "home-assistant", "app": "x"}, "local": {}})
        data.tour({"on": False})   # (unticked: every remote off, each kept)
        self.assertFalse(policy.tour_set_up(policy.Config(os.path.join(project, "callboard.toml"))))
        self.assertEqual(sorted(read("callboard.toml")["remotes"]), ["dev", "one"])

    def test_the_tool_shows_each_remote(self):
        """callboard tool tour show: the default remote's Tour, --to another's, --to all each of them, by name."""
        project, folder, env = self.two_boxes()
        show = lambda *args: subprocess.run([sys.executable, os.path.join(DEVLIB, "tour.py"), "show", *args], cwd=project, env=env, capture_output=True, text=True, timeout=60)
        got = show()
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(got.stdout.split("\n")[0], "one: Home Assistant (home-assistant, untested) · root@one.example port 22")
        got = show("--to", "dev")
        self.assertIn(f"to  dev.example:{folder}/config2/custom_components/my_thing/", got.stdout)
        got = show("--to=all")
        self.assertEqual([ln.split(":")[0] for ln in got.stdout.split("\n") if ln.startswith(("one:", "dev:"))], ["one", "dev"])
        got = show("--to", "nope")
        self.assertEqual((got.returncode, got.stdout), (2, ""))
        self.assertIn("--to nope: no such remote", got.stderr)

    def test_the_tour_on_the_integrations_page_reads_this_computers_file_as_a_push_does(self):
        from callboard import catalog, policy, tour
        # The NAS's host, user and port in this computer's KEY=value file (bin/callboard's GLOBAL_CONF, every project's),
        # the app and its folder in the project's [tour]: the push reads both, so the page's Tour is ready, with them.
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        conf = os.path.join(folder, "config")
        with open(conf, "w", encoding="utf-8") as fh:
            fh.write("# this computer's\nTN_HOST=nas.local\nTN_USER='admin'\nTN_PORT=\"2222\"  # ssh\n")
        project = os.path.join(folder, "project")
        os.mkdir(project)
        path = _toml(project, unit="echo 1 test passed")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write('\n[tour]\napp = "my-app"\ndest = "/mnt/tank/apps/my-app"\npaths = ["src"]\n')
        with mock.patch.dict(os.environ, {"CALLBOARD_CONFIG": conf}):
            self.assertEqual(tour.computer_file(), conf)
            e = next(x for x in catalog.entries(policy.Config(path), project) if x["key"] == "tour")
            self.assertEqual((e["enabled"], e["ready"], e["tour"]["error"]), (True, True, ""))
            self.assertEqual((e["tour"]["push"]["host"], e["tour"]["push"]["user"], e["tour"]["push"]["port"]), ("nas.local", "admin", "2222"))
            self.assertEqual(e["tour"]["legacy"], {"host": "nas.local", "user": "admin", "port": "2222"})
            with open(os.path.join(project, ".callboard"), "w", encoding="utf-8") as fh:   # (the project's .callboard over it)
                fh.write("TN_HOST=other.local\n")
            self.assertEqual(policy._tour_legacy(project), {"host": "other.local", "user": "admin", "port": "2222"})
        with mock.patch.dict(os.environ, {"CALLBOARD_CONFIG": path}):   # (a check's run names the project's callboard.toml: never this file)
            self.assertNotEqual(tour.computer_file(), path)
        os.remove(conf)   # (no such file: not ready, and the page says where host goes)
        os.remove(os.path.join(project, ".callboard"))
        with mock.patch.dict(os.environ, {"CALLBOARD_CONFIG": conf}):
            e = next(x for x in catalog.entries(policy.Config(path), project) if x["key"] == "tour")
            self.assertFalse(e["ready"])
            self.assertIn(f"TN_HOST in {conf}", e["tour"]["error"])

    def test_a_home_assistant_tours_panel_shows_the_host_its_push_goes_to(self):
        """This computer's KEY=value file names the NAS (TN_HOST, TN_USER, TN_PORT): a TrueNAS Tour's, never a Home Assistant
        push's. The Integrations panel's fields are what that push reads, so they never hold the NAS's host as if it were
        the box's: blank, and the push the formula's default; the host saved there (callboard.local.toml) is the push's."""
        import tomllib

        from callboard import catalog, devui, policy, tour
        project, _box, _env = self.ha_project()
        os.remove(os.path.join(project, "callboard.local.toml"))
        conf = os.path.join(os.path.dirname(project), "computer-config")
        with open(conf, "w", encoding="utf-8") as fh:
            fh.write("# tnsync shared settings\nTN_HOST=192.168.50.222\nTN_USER=admin\nTN_PORT=22\n")
        path = os.path.join(project, "callboard.toml")
        with open(path, "a", encoding="utf-8") as fh:   # (the project names its formula; where the box is, this computer's)
            fh.write('\n[tour]\nformula = "home-assistant"\n')
        entry = lambda: next(x for x in catalog.entries(policy.Config(path), project) if x["key"] == "tour")
        with mock.patch.dict(os.environ, {"CALLBOARD_CONFIG": conf}):
            self.assertEqual(policy._tour_legacy(project)["host"], "192.168.50.222")   # (the file is read: a TrueNAS Tour's)
            e = entry()
            self.assertEqual(e["tour"]["legacy"], {})   # (none of it the panel's: its fields blank, as the push has them)
            self.assertEqual((e["tour"]["push"]["host"], e["tour"]["push"]["user"]), ("homeassistant.local", "root"))
            devui.Data(runs=tempfile.mkdtemp(dir=TMP), root=project).tour(
                {"shared": {"formula": "home-assistant"}, "local": {"host": "192.168.50.137", "user": "admin", "port": 22}})
            self.assertEqual(tomllib.loads(_read(os.path.join(project, "callboard.local.toml"), encoding="utf-8"))["tour"],
                             {"host": "192.168.50.137", "user": "admin", "port": 22})
            push = entry()["tour"]["push"]
            self.assertEqual((push["host"], push["user"], push["port"]), ("192.168.50.137", "admin", "22"))
            # (and bin/callboard's own read of it, with the KEY=value file's NAS in its environment as load_conf leaves it)
            got = subprocess.run([sys.executable, os.path.join(DEVLIB, "policy.py"), "tour", "--repo", project], cwd=project,
                                 env={**os.environ, "CALLBOARD_PROJECT": project, "CALLBOARD_TOUR_HOST": "192.168.50.222",
                                      "CALLBOARD_TOUR_USER": "admin", "CALLBOARD_TOUR_PORT": "22"},
                                 capture_output=True, text=True, check=False)
            self.assertEqual(got.returncode, 0, got.stderr)
            lines = dict(ln.split("=", 1) for ln in got.stdout.splitlines() if "=" in ln)
            self.assertEqual((lines["TN_HOST"], lines["TN_USER"], lines["TN_PORT"]), ("192.168.50.137", "admin", "22"))
        # (a TrueNAS Tour still takes the file's NAS, on the panel and in the push)
        self.assertEqual(tour.facts({"formula": "truenas-app", "app": "a", "dest": "/mnt/a"}, {}, project, {"host": "nas.local"})["legacy"], {"host": "nas.local"})
        self.assertEqual(tour.facts({"formula": "home-assistant"}, {}, project, {"host": "nas.local"})["legacy"], {})

    def test_the_tour_is_on_the_integrations_page_ticked_and_saved_there(self):
        """The Tour is listed on the Integrations page (callboard/catalog.py's tour_entry), last in Release and delivery:
        not there until ticked, which names the formula that fits; its settings saved from its panel, where the remote
        is and who signs in to this computer's callboard.local.toml and the rest to callboard.toml; what a push would run
        said from what's saved, nothing run; unticked, its settings are kept (enabled = false) and the project has no Tour."""
        import tomllib

        from callboard import catalog, devui, policy
        project = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        _toml(project, unit="echo 1 test passed")
        read = lambda name: tomllib.loads(_read(os.path.join(project, name), encoding="utf-8"))
        entry = lambda: next(x for x in catalog.entries(policy.Config(os.path.join(project, "callboard.toml")), project) if x["key"] == "tour")
        data = devui.Data(runs=tempfile.mkdtemp(dir=TMP), root=project)
        e = entry()
        self.assertEqual((e["key"], e["group"], e["in_file"], e["enabled"], e["can"]), ("tour", "care", False, False, True))
        self.assertEqual([f["id"] for f in e["tour"]["formulas"]][:2], ["home-assistant", "truenas-app"])
        self.assertEqual([s["name"] for s in e["tour"]["formulas"][1]["settings"] if s["computer"]], ["host", "user", "port"])
        self.assertIsNone(e["tour"]["push"])
        data.tour({"on": True})   # (ticked: the default formula, nothing of a Home Assistant integration here)
        self.assertEqual(read("callboard.toml")["tour"], {"formula": "truenas-app"})
        e = entry()
        self.assertEqual((e["enabled"], e["ready"]), (True, False))   # (a Tour, its settings still to give)
        self.assertIn("TN_HOST isn't set", e["tour"]["error"])
        data.tour({"shared": {"formula": "truenas-app", "app": "my-app", "dest": "/mnt/tank/apps/my-app/code", "paths": ["src"]},
                   "local": {"host": "192.168.4.104", "port": 2222}})
        self.assertEqual(read("callboard.toml")["tour"], {"formula": "truenas-app", "app": "my-app", "dest": "/mnt/tank/apps/my-app/code", "paths": ["src"]})
        self.assertEqual(read("callboard.local.toml")["tour"], {"host": "192.168.4.104", "port": 2222})
        e = entry()
        self.assertEqual((e["enabled"], e["ready"], e["tour"]["error"]), (True, True, ""))
        push = e["tour"]["push"]
        self.assertEqual((push["host"], push["user"], push["port"], push["dest"], push["paths"]), ("192.168.4.104", "truenas_admin", "2222", "/mnt/tank/apps/my-app/code", ["src"]))
        self.assertEqual([(s["step"], s["run"]) for s in push["steps"]], [("activate", "midclt call -j app.redeploy my-app")])
        self.assertIn("tour", policy.modules(policy.Config(os.path.join(project, "callboard.toml"))))
        with self.assertRaisesRegex(ValueError, "TN_DEST must be an absolute path"):   # (held to the formula before anything is written)
            data.tour({"shared": {"formula": "truenas-app", "app": "my-app", "dest": "apps/x"}, "local": {}})
        with self.assertRaisesRegex(ValueError, "not a setting of the Tour"):
            data.tour({"shared": {"formula": "home-assistant", "app": "my-app"}, "local": {}})
        self.assertEqual(read("callboard.toml")["tour"]["dest"], "/mnt/tank/apps/my-app/code")
        data.tour({"on": False})   # (unticked: kept, off — no Tour, nothing pushed or asked)
        self.assertIs(read("callboard.toml")["tour"]["enabled"], False)
        self.assertEqual(read("callboard.toml")["tour"]["app"], "my-app")
        cfg = policy.Config(os.path.join(project, "callboard.toml"))
        self.assertFalse(policy.tour_set_up(cfg))
        self.assertNotIn("tour", policy.modules(cfg))
        self.assertEqual((entry()["enabled"], entry()["in_file"]), (False, True))
        data.tour({"on": True})
        self.assertEqual(read("callboard.toml")["tour"], {"formula": "truenas-app", "app": "my-app", "dest": "/mnt/tank/apps/my-app/code", "paths": ["src"]})
        # a Home Assistant integration's project: ticking names its formula; and the settings from the .callboard of before are the panel's
        ha, _box, _env = self.ha_project()
        os.remove(os.path.join(ha, "callboard.toml"))
        os.remove(os.path.join(ha, "callboard.local.toml"))
        _toml(ha, unit="echo 1 test passed")
        devui.Data(runs=tempfile.mkdtemp(dir=TMP), root=ha).tour({"on": True})
        self.assertEqual(tomllib.loads(_read(os.path.join(ha, "callboard.toml"), encoding="utf-8"))["tour"], {"formula": "home-assistant"})
        old = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        _toml(old, unit="echo 1 test passed")
        with open(os.path.join(old, ".callboard"), "w", encoding="utf-8") as fh:
            fh.write("TN_APP=old-app\nTN_DEST=/mnt/tank/old\n")
        listed = catalog.entries(policy.Config(os.path.join(old, "callboard.toml")), old)
        self.assertEqual([x["id"] for x in listed if x["group"] == "care"][-1], "tour")   # (last in Release and delivery)
        e = next(x for x in listed if x["key"] == "tour")
        self.assertEqual((e["in_file"], e["enabled"], e["tour"]["legacy"]), (True, True, {"app": "old-app", "dest": "/mnt/tank/old"}))


class PinTests(unittest.TestCase):
    """The check tools' pins kept current (callboard/pins.py): each tool's newest release asked of its upstream (npm, PyPI,
    GitHub), the step to it named by the tool's ``major``, and a pin moved in its file in place — a release binary's
    sha256 for each platform taken from the new download — as `callboard tool pins` and the Integrations page's Update do."""

    PINS = ('# the pins\n[pyright]\nname = "pyright"\nversion = "1.1.414"\nget = "npx"\npackage = "pyright"\nupstream = "npm"\n\n'
            '# (its 0.x minors break)\n[ruff]\nname = "Ruff"\nversion = "0.17.4"\nget = "pip"\npackage = "ruff"\nupstream = "pypi"\nmajor = 2\n\n'
            '[lint]\nname = "lint"\nversion = "1.7.12"\nget = "release"\nupstream = "github:x/lint"\nurl = "https://example.com/{version}/{asset}"\n\n'
            '[lint.assets]\n"darwin-arm64" = "mac"\n"linux-x86_64" = "linux"\n\n[lint.sha256]\n"darwin-arm64" = "aa"\n"linux-x86_64" = "bb"\n')

    def project(self) -> str:
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        os.makedirs(os.path.join(folder, "dev"))
        with open(os.path.join(folder, "dev", "tools.toml"), "w", encoding="utf-8") as fh:
            fh.write(self.PINS)
        return folder

    def upstream(self, url):
        if "registry.npmjs.org/pyright/latest" in url:
            return {"version": "1.1.420"}
        if "pypi.org/pypi/ruff/json" in url:
            return {"info": {"version": "0.18.0"}, "releases": {"0.17.4": [{}], "0.18.0": [{}], "0.19.0b1": [{}], "0.20.0": [{"yanked": True}]}}
        if "api.github.com/repos/x/lint/releases/latest" in url:
            return {"tag_name": "v1.7.13"}
        raise OSError("no such upstream")

    def setUp(self):
        # (a pin's trial, which runs the tool at its new version, is ToolSettingsAtPinTests': these move pins to versions
        # made up for the test, so the trial's start alone is said to pass)
        from callboard import pins
        patcher = mock.patch.object(pins, "_start", lambda key, pinned: (pinned(tempfile.mkdtemp(dir=TMP)), "")[1])
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_step_to_the_newest_release(self):
        from callboard import pins
        self.assertEqual([pins.step("1.1.414", "1.1.420"), pins.step("1.1.414", "1.2.0"), pins.step("1.1.414", "2.0.0"),
                          pins.step("0.17.4", "0.18.0", 2), pins.step("0.17.4", "0.17.5", 2), pins.step("2.4.1", "2.4.1"),
                          pins.step("2.4.1", "2.4.0"), pins.step("2.4.1", "3.0.0rc1")],
                         ["patch", "minor", "major", "major", "minor", "", "", ""])   # (major = 2: the next number is the minor)

    def test_each_tool_beside_its_newest_and_moved(self):
        import hashlib
        import tomllib

        from callboard import pins
        repo = self.project()
        with mock.patch.object(pins, "_json", self.upstream):
            rows = {r["id"]: r for r in pins.look(repo)}
        self.assertEqual({k: (r["newest"], r["step"]) for k, r in rows.items()},
                         {"pyright": ("1.1.420", "patch"), "ruff": ("0.18.0", "major"), "lint": ("1.7.13", "patch")})
        got = []
        def fetch(url):
            got.append(url)
            return url.encode()
        pins.move(repo, "lint", "1.7.13", fetch=fetch)
        file = os.path.join(repo, "dev", "tools.toml")
        with open(file, "rb") as fh:
            lint = tomllib.load(fh)["lint"]
        self.assertEqual(got, ["https://example.com/1.7.13/mac", "https://example.com/1.7.13/linux"])
        self.assertEqual((lint["version"], lint["sha256"]["linux-x86_64"]), ("1.7.13", hashlib.sha256(b"https://example.com/1.7.13/linux").hexdigest()))
        text = _read(file, encoding="utf-8")
        self.assertIn("# (its 0.x minors break)", text)   # (the file's comments kept)
        self.assertIn('version = "0.17.4"', text)   # (the others as they were)
        with self.assertRaises(ValueError):
            pins.move(repo, "nothing", "1.0.0")
        with self.assertRaises(ValueError):
            pins.move(repo, "ruff", "latest")
        # by hand: the patch and minor steps moved, a major named and left; by name, a major too
        out = io.StringIO()
        with mock.patch.object(pins, "_json", self.upstream), mock.patch.object(pins.home, "on_path", lambda: repo), mock.patch.object(sys, "stdout", out):
            self.assertEqual(pins.main(["--move"]), 0)
            self.assertEqual(pins.main(["--move", "ruff"]), 0)
            self.assertEqual(pins.main(["--what"]), 2)
        with open(file, "rb") as fh:
            now = tomllib.load(fh)
        self.assertEqual((now["pyright"]["version"], now["ruff"]["version"]), ("1.1.420", "0.18.0"))
        self.assertIn("a major release is moved by name", out.getvalue())
        # an upstream that doesn't answer: said, not a crash
        with mock.patch.object(pins, "_json", lambda url: (_ for _ in ()).throw(OSError("offline"))):
            self.assertEqual({r["error"] for r in pins.look(repo)}, {"offline"})

    def test_a_projects_own_package_is_asked_and_moved_with_npm(self):
        """A package Node loads that the project pins in its own package.json (DHTML's, its own install): beside its newest
        release like every tool, whatever pins file is read, and moved where it's pinned, with npm (its lock moves too)."""
        from callboard import pins
        repo = self.project()
        with open(os.path.join(repo, "dev", "package.json"), "w", encoding="utf-8") as fh:
            json.dump({"devDependencies": {"stylelint": "18.0.0"}}, fh)
        def upstream(url):
            return {"version": "18.1.0"} if "registry.npmjs.org/stylelint/latest" in url else self.upstream(url)
        with mock.patch.object(pins, "_json", upstream):
            rows = {r["id"]: r for r in pins.look(repo)}
        self.assertEqual((rows["stylelint"]["version"], rows["stylelint"]["newest"], rows["stylelint"]["step"]), ("18.0.0", "18.1.0", "minor"))
        self.assertNotIn("eslint", rows)   # (not the project's, and not in its pins file: nothing runs it here)
        ran = []
        def run(cmd, **kw):
            ran.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")
        with mock.patch.object(pins.shutil, "which", lambda name: "/usr/bin/" + name):
            self.assertEqual(pins.move(repo, "stylelint", "18.1.0", run=run), os.path.join(repo, "dev", "package.json"))
            self.assertEqual(ran[-1:], [["npm", "install", "--prefix", os.path.join(repo, "dev"), "--save-exact", "--no-audit", "--no-fund", "stylelint@18.1.0"]])
            self.assertEqual(len(ran), 2)   # (tried first in a scratch folder: callboard/pins.py's try_pin, never moved untried)
            self.assertNotEqual(ran[0][3], os.path.join(repo, "dev"))
            with self.assertRaisesRegex(ValueError, "npm couldn't install stylelint@18.2.0: ETARGET no matching version"):
                pins.move(repo, "stylelint", "18.2.0", run=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "npm error ETARGET\nnpm error no matching version\n"))
        self.assertIn("[ruff]", _read(os.path.join(repo, "dev", "tools.toml"), encoding="utf-8"))   # (the pins file untouched)

    def test_the_page_updates_a_pin(self):
        from callboard import devui, pins
        repo = self.project()
        with open(os.path.join(repo, "callboard.toml"), "w", encoding="utf-8") as fh:
            fh.write("[config]\nversion = 1\n")
        data = devui.Data(runs=tempfile.mkdtemp(dir=TMP), root=repo)
        with mock.patch.object(pins, "_json", self.upstream):
            self.assertEqual({r["id"]: r["step"] for r in data.pins({"fresh": "1"})["pins"]}, {"pyright": "patch", "ruff": "major", "lint": "patch"})
            self.assertEqual(data.move_pin({"id": "pyright"})["version"], "1.1.420")
            with self.assertRaises(ValueError):
                data.move_pin({"id": "pyright"})   # (the newest already)
            with self.assertRaises(ValueError):
                data.move_pin({"id": "nothing"})
        page = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        self.assertIn('api("/api/pins", {id: t.id})', page)


# Each setting that can be made stricter, proven against its real tool at its pin: (setting, tool, the project's
# files, what the project's own settings say, what callboard.local.toml lays over them). The page over the project's
# makes the tool say something it didn't.
P_LONG = "X = '" + "a" * 95 + "'\n"
P_CPLX = "def f(a):\n" + "".join(f"    if a == {n}:\n        return {n}\n" for n in range(9)) + "    return 0\n"
P_PY = '"""M."""\n'
SETTING_PROOFS: list[tuple] = [
    ("ruff_rules", "ruff", {"a.py": P_PY + "print(1)\n"}, {}, {"ruff_rules": ["T20"]}),
    ("ruff_line", "ruff", {"a.py": P_PY + P_LONG}, {"ruff_rules": ["E501"], "ruff_line": 120}, {"ruff_line": 79}),
    ("ruff_skip", "ruff", {"a.py": P_PY, "gen/b.py": "import os\n"}, {"ruff_skip": ["gen"]}, {"ruff_skip_drop": ["gen"]}),
    ("pyright_mode", "pyright", {"a.py": P_PY + "def f(x):\n    return x\n"}, {"pyright_mode": "basic"}, {"pyright_mode": "strict"}),
    ("pyright_skip", "pyright", {"a.py": P_PY, "gen/b.py": "x: int = 'a'\n"}, {"pyright_skip": ["gen"]}, {"pyright_skip_drop": ["gen"]}),
    ("pyright_needless", "pyright", {"a.py": P_PY + "X: int = 1  # type: ignore\n"}, {}, {"pyright_needless": True}),
    ("mypy_strict", "mypy", {"a.py": P_PY + "def f(x):\n    return x\n"}, {}, {"mypy_strict": True}),
    ("mypy_report_missing", "mypy", {"a.py": P_PY + "import nosuchpkg_zz\n"}, {"mypy_report_missing": False}, {"mypy_report_missing": True}),
    ("mypy_unused_ignores", "mypy", {"a.py": P_PY + "X: int = 1  # type: ignore\n"}, {}, {"mypy_unused_ignores": True}),
    ("mypy_typed_defs", "mypy", {"a.py": P_PY + "def f(x):\n    return x\n"}, {}, {"mypy_typed_defs": True}),
    ("flake8_line", "flake8", {"a.py": P_PY + P_LONG}, {"flake8_line": 120}, {"flake8_line": 79}),
    ("flake8_ignore", "flake8", {"a.py": P_PY + "import os\n"}, {"flake8_ignore": ["F401"]}, {"flake8_ignore_drop": ["F401"]}),
    ("flake8_skip", "flake8", {"a.py": P_PY, "gen/b.py": "import os\n"}, {"flake8_skip": ["gen"]}, {"flake8_skip_drop": ["gen"]}),
    ("flake8_complexity", "flake8", {"a.py": P_PY + P_CPLX}, {}, {"flake8_complexity": 7}),
    ("pylint_disable", "pylint", {"a.py": P_PY + "import os\n"}, {"pylint_disable": ["unused-import"]}, {"pylint_disable_drop": ["unused-import"]}),
    ("pylint_line", "pylint", {"a.py": P_PY + P_LONG}, {"pylint_line": 120}, {"pylint_line": 79}),
    ("pylint_score", "pylint", {"a.py": P_PY + "import os\n"}, {}, {"pylint_score": 10}),
    ("pydocstyle_ignore", "pydocstyle", {"a.py": "X = 1\n"}, {"pydocstyle_ignore": ["D100"]}, {"pydocstyle_ignore_drop": ["D100"]}),
    ("bandit_skips", "bandit", {"a.py": P_PY + "assert True\n"}, {"bandit_skips": ["B101"]}, {"bandit_skips_drop": ["B101"]}),
    ("bandit_severity", "bandit", {"a.py": P_PY + "assert True\n"}, {"bandit_severity": "high"}, {"bandit_severity": "low"}),
    ("bandit_confidence", "bandit", {"a.py": P_PY + "import subprocess\nsubprocess.call('ls', shell=True)\nPASSWORD = 'hunter2'\n"}, {"bandit_confidence": "high"}, {"bandit_confidence": "low"}),
    ("isort_skip", "isort", {"a.py": P_PY, "gen/b.py": "import sys\nimport os\n"}, {"isort_skip": ["gen/*"]}, {"isort_skip_drop": ["gen/*"]}),
    ("shellcheck_disable", "shellcheck", {"run.sh": "#!/bin/sh\necho $1\n"}, {"shellcheck_disable": ["SC2086"]}, {"shellcheck_disable_drop": ["SC2086"]}),
    ("shellcheck_enable", "shellcheck", {"run.sh": "#!/bin/sh\necho \"$1\"\nx=1\necho \"$x\"\n"}, {}, {"shellcheck_enable": ["require-variable-braces"]}),
    ("shellcheck_severity", "shellcheck", {"run.sh": "#!/bin/sh\necho $1\n"}, {"shellcheck_severity": "error"}, {"shellcheck_severity": "style"}),
    ("hadolint_ignored", "hadolint", {"Dockerfile": "FROM debian:12\nRUN apt-get install -y foo\n"}, {"hadolint_ignored": ["DL3008"]}, {"hadolint_ignored_drop": ["DL3008"]}),
    ("hadolint_registries", "hadolint", {"Dockerfile": "FROM ghcr.io/x/y:1\nRUN echo hi\n"}, {"hadolint_registries": ["docker.io", "ghcr.io"]}, {"hadolint_registries_drop": ["ghcr.io"]}),
    ("hadolint_fails", "hadolint", {"Dockerfile": "FROM debian:12\nRUN apt-get install -y foo\n"}, {}, {"hadolint_fails": "style"}),
    ("stylelint_rules", "stylelint", {"a.css": "a { color: #FFFFFF; }\n"}, {"stylelint_rules": "stylelint-config-recommended"}, {"stylelint_rules": "stylelint-config-standard"}),
    ("stylelint_skip", "stylelint", {"a.css": "a { color: red; }\n", "vendor/b.css": "a { colr: red; }\n"}, {"stylelint_skip": ["vendor/**"]}, {"stylelint_skip_drop": ["vendor/**"]}),
    ("stylelint_needless", "stylelint", {"a.css": "/* stylelint-disable color-named */\na { color: #fff; }\n"}, {}, {"stylelint_needless": True}),
    ("eslint_unused_disables", "eslint", {"a.js": "// eslint-disable-next-line no-undef\nvar x = 1;\nx += 1;\n"}, {}, {"eslint_unused_disables": True}),
    ("htmlvalidate_rules", "htmlvalidate", {"index.html": '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>T</title></head><body><p style="color: red">hi</p><button>x</button></body></html>\n'}, {}, {"htmlvalidate_rules": "html-validate:recommended"}),
    ("htmlvalidate_document", "htmlvalidate", {"index.html": '<html lang="en"><head><meta charset="utf-8"><title>T</title></head><body><p>hi</p></body></html>\n'}, {}, {"htmlvalidate_document": True}),
    ("typescript_strict", "typescript", {"a.js": "/** @param {string|null} s */\nexport function f(s) { return s.length; }\n", "jsconfig.json": '{"include": ["*.js"], "compilerOptions": {"checkJs": true}}\n'}, {"typescript_strict": False}, {"typescript_strict": True}),
    ("typescript_checkjs", "typescript", {"a.js": "export const x = 1;\nx.nope();\n"}, {}, {"typescript_checkjs": True}),
    ("typescript_index", "typescript", {"a.js": "/** @type {string[]} */\nexport const a = [];\nexport const n = a[0].length;\n", "jsconfig.json": '{"include": ["*.js"], "compilerOptions": {"checkJs": true, "strict": true}}\n'}, {}, {"typescript_index": True}),
    ("typescript_override", "typescript", {"a.js": "export class A { f() { return 1; } }\nexport class B extends A { f() { return 2; } }\n", "jsconfig.json": '{"include": ["*.js"], "compilerOptions": {"checkJs": true}}\n'}, {}, {"typescript_override": True}),
    ("axe_standard", "axe", {"index.html": '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>T</title></head><body><h1>T</h1><p>hi</p></body></html>\n'}, {"axe_standard": "wcag2a"}, {"axe_standard": "all"}),
    ("axe_skip", "axe", {"index.html": '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>T</title></head><body><h1>T</h1><p>hi</p></body></html>\n'}, {"axe_skip": ["region"]}, {"axe_skip_drop": ["region"]}),
    ("pytest_warnings", "python", {"tests/test_a.py": "import warnings\n\n\ndef test_a():\n    warnings.warn('x', DeprecationWarning)\n"}, {}, {"pytest_warnings": "deprecations"}),
    ("pytest_ignores", "python", {"tests/test_a.py": "import warnings\n\n\ndef test_a():\n    warnings.warn('x', UserWarning)\n"}, {"pytest_warnings": "all", "pytest_ignores": ["ignore::UserWarning"]}, {"pytest_ignores_drop": ["ignore::UserWarning"]}),
    ("pytest_markers", "python", {"tests/test_a.py": "import pytest\n\n\n@pytest.mark.slwo\ndef test_a():\n    assert True\n"}, {}, {"pytest_markers": True}),
    ("pytest_config", "python", {"pytest.ini": "[pytest]\nnosuchkey = 1\n"}, {}, {"pytest_config": True}),
    ("gotest_long", "go", {"x_test.go": 'package x\n\nimport "testing"\n\nfunc TestA(t *testing.T) {\n\tif !testing.Short() {\n\t\tt.Fatal("long")\n\t}\n}\n'}, {"gotest_long": False}, {"gotest_long": True}),
]

P_FORM = '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>T</title></head><body><main><h1>T</h1><label>Name <input type="text" name="n"></label></main></body></html>\n'
P_SLOW = ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>T</title></head><body><main><h1>T</h1><details id="d"><summary>More</summary><p>hi</p></details>'
        '<script>setTimeout(function () { document.getElementById("d").open = false; }, 2500);</script></main></body></html>\n')
P_GOMOD = "module example.com/x\n\ngo 1.22\n"
P_RACY = 'package x\n\nimport (\n\t"sync"\n\t"testing"\n)\n\nfunc TestA(t *testing.T) {\n\tn := 0\n\tvar wg sync.WaitGroup\n\tfor i := 0; i < 50; i++ {\n\t\twg.Add(1)\n\t\tgo func() { n++; wg.Done() }()\n\t}\n\twg.Wait()\n\t_ = n\n}\n'
P_ORDERED = 'package x\n\nimport "testing"\n\nvar n int\n\n' + "".join(f"func Test{chr(65 + i)}(t *testing.T) {{\n\tif n != {i} {{\n\t\tt.Fatal(\"out of order\")\n\t}}\n\tn++\n}}\n\n" for i in range(8))
P_TAGGED = '//go:build integration\n\npackage x\n\nimport "testing"\n\nfunc TestB(t *testing.T) { t.Fatal("integration") }\n'
P_ONCE = 'package x\n\nimport (\n\t"os/exec"\n\t"testing"\n)\n\nfunc TestA(t *testing.T) {\n\tif exec.Command("sh", "-c", "test -e MARK").Run() == nil {\n\t\tt.Fatal("second run")\n\t}\n\t_ = exec.Command("sh", "-c", "touch MARK").Run()\n}\n'
P_VET = 'package x\n\nimport "fmt"\n\n// F prints.\nfunc F() { fmt.Printf("%d\\n", "x") }\n'
P_VETTAG = '//go:build integration\n\npackage x\n\nimport "fmt"\n\n// G prints.\nfunc G() { fmt.Printf("%d\\n", "x") }\n'
SETTING_PROOFS += [
    # (S404, an import of subprocess: a rule Ruff holds in preview at this pin — once it's settled, pick another that is)
    ("ruff_preview", "ruff", {"a.py": P_PY + "import subprocess\n\nsubprocess.run([\"ls\"], check=True)\n"}, {"ruff_rules": ["S404"]}, {"ruff_preview": True}),
    ("pages_skip", "pages", {"index.html": P_FORM}, {"pages_skip": ["info_buttons", "revert_buttons"]}, {"pages_skip_drop": ["info_buttons"]}),
    ("pages_wait", "pages", {"index.html": P_SLOW}, {"pages_wait": 1000}, {"pages_wait": 8000}),
    ("gotest_race", "go", {"go.mod": P_GOMOD, "x_test.go": P_RACY}, {}, {"gotest_race": True}),
    ("gotest_tags", "go", {"go.mod": P_GOMOD, "y_test.go": P_TAGGED}, {}, {"gotest_tags": ["integration"]}),
    ("gotest_shuffle", "go", {"go.mod": P_GOMOD, "x_test.go": P_ORDERED}, {}, {"gotest_shuffle": True}),
    ("gotest_fresh", "go", {"go.mod": P_GOMOD, "x_test.go": P_ONCE}, {}, {"gotest_fresh": True}),
    ("govet_skip", "govet", {"go.mod": P_GOMOD, "x.go": P_VET}, {"govet_skip": ["printf"]}, {"govet_skip_drop": ["printf"]}),
    ("govet_tags", "govet", {"go.mod": P_GOMOD, "x.go": "package x\n\n// X is one.\nconst X = 1\n", "y.go": P_VETTAG}, {}, {"govet_tags": ["integration"]}),
]

# Each key of a tool's own file that may undo what a stricter page sets (an option's "undo"): the same case as its
# proof, with the file saying that key too — the page's finding is gone again, and the page says "May be overridden".
P_HTMLP = '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>T</title></head><body><p style="color: red">hi</p><button>x</button></body></html>\n'
SETTING_UNDOS: list[tuple] = [
    ("stylelint_rules", "rules", "stylelint", {"a.css": "a { color: #FFFFFF; }\n", "package.json": '{"stylelint": {"rules": {"color-hex-length": null}}}\n'}, {"stylelint_rules": "stylelint-config-recommended"}, {"stylelint_rules": "stylelint-config-standard"}),
    ("htmlvalidate_rules", "rules", "htmlvalidate", {"index.html": P_HTMLP, "package.json": '{"htmlvalidate": {"rules": {"no-inline-style": "off", "no-implicit-button-type": "off"}}}\n'}, {}, {"htmlvalidate_rules": "html-validate:recommended"}),
    ("ruff_rules", "lint.per-file-ignores", "ruff", {"a.py": P_PY + "print(1)\n", "ruff.toml": '[lint.per-file-ignores]\n"a.py" = ["T201"]\n'}, {}, {"ruff_rules": ["T20"]}),
    ("pyright_skip", "exclude", "pyright", {"a.py": P_PY, "gen/b.py": "x: int = 'a'\n", "pyrightconfig.json": '{"exclude": ["gen"]}\n'}, {"pyright_skip": ["gen"]}, {"pyright_skip_drop": ["gen"]}),
    ("shellcheck_enable", "disable", "shellcheck", {"run.sh": "#!/bin/sh\necho \"$1\"\nx=1\necho \"$x\"\n", ".shellcheckrc": "disable=SC2250\n"}, {}, {"shellcheck_enable": ["require-variable-braces"]}),
    *[("mypy_strict", key, "mypy", {"a.py": P_PY + body, "mypy.ini": f"[mypy]\n{key} = {value}\n"}, {}, {"mypy_strict": True}) for key, value, body in (
        ("disable_error_code", "no-untyped-def", "def f(x):\n    return x\n"), ("allow_untyped_defs", "true", "def f(x):\n    return x\n"),
        ("allow_untyped_calls", "true", "def g(x):  # type: ignore[no-untyped-def]\n    return x\n\n\ndef f() -> None:\n    g(1)\n"),
        ("allow_any_generics", "true", "def f(x: list) -> None:\n    x.clear()\n"), ("ignore_errors", "true", "def f(x):\n    return x\n"))],
    ("flake8_ignore", "ignore", "flake8", {"a.py": P_PY + "import os\n", ".flake8": "[flake8]\nignore = F401\n"}, {"flake8_ignore": ["F401"]}, {"flake8_ignore_drop": ["F401"]}),
    ("flake8_ignore", "per-file-ignores", "flake8", {"a.py": P_PY + "import os\n", ".flake8": "[flake8]\nper-file-ignores = a.py:F401\n"}, {"flake8_ignore": ["F401"]}, {"flake8_ignore_drop": ["F401"]}),
    *[("isort_skip", key, "isort", {"a.py": P_PY, "gen/b.py": "import sys\nimport os\n", ".isort.cfg": f"[settings]\n{key} = {value}\n"}, {"isort_skip": ["gen/*"]}, {"isort_skip_drop": ["gen/*"]})
      for key, value in (("skip", "gen"), ("skip_glob", "gen/*"), ("extend_skip", "gen"))],
    ("pydocstyle_ignore", "ignore", "pydocstyle", {"a.py": "X = 1\n", ".pydocstyle": "[pydocstyle]\nignore = D100\n"}, {"pydocstyle_ignore": ["D100"]}, {"pydocstyle_ignore_drop": ["D100"]}),
    ("pydocstyle_ignore", "select", "pydocstyle", {"a.py": "X = 1\n", ".pydocstyle": "[pydocstyle]\nselect = D101\n"}, {"pydocstyle_ignore": ["D100"]}, {"pydocstyle_ignore_drop": ["D100"]}),
    ("bandit_skips", "tests", "bandit", {"a.py": P_PY + "assert True\n", ".bandit": "[bandit]\ntests = B102\n"}, {"bandit_skips": ["B101"]}, {"bandit_skips_drop": ["B101"]}),
]


class ToolSettingsAtPinTests(unittest.TestCase):
    """The tools' own settings against the tools themselves (callboard/settingcheck.py): every setting callboard offers
    run at each tool's pin, so a pin moved to a version that no longer takes one fails here; a saved setting a tool
    doesn't take said as that setting and its fix, never a crash; and a pin moved only once the new version has started
    with the project's settings (callboard/pins.py's try_pin)."""

    # A value each list and number setting is run with (a choice runs with each of its choices in turn, a switch on): a
    # setting with none here fails test_every_setting_has_a_sample, so a new one is run at its pin the day it's offered.
    SAMPLES: dict[str, object] = {
        "stylelint_skip": ["vendor/**"], "ruff_rules": ["E", "F", "I"], "ruff_line": 100, "ruff_skip": ["build"],
        "pyright_skip": ["build"], "shellcheck_disable": ["SC2086"], "shellcheck_enable": ["require-variable-braces"],
        "actionlint_runners": ["gpu"], "actionlint_variables": ["DEPLOY_ENV"], "govet_skip": ["composites"],
        "govet_tags": ["integration"], "flake8_line": 100, "flake8_ignore": ["E203"], "flake8_skip": ["build"], "flake8_complexity": 15,
        "pylint_disable": ["missing-module-docstring"], "pylint_line": 100, "pylint_score": 5, "black_line": 100, "isort_line": 100,
        "isort_skip": ["build/*"], "pydocstyle_ignore": ["D100"], "bandit_skips": ["B101"], "hadolint_ignored": ["DL3008"],
        "hadolint_registries": ["docker.io"], "axe_skip": ["region"], "pages_skip": ["info_popovers"], "pages_wait": 500,
        "pytest_paths": ["tests"], "pytest_ignores": ["ignore::DeprecationWarning"], "gotest_tags": ["integration"],
    }
    # A setting each tool is run with that it doesn't take, and what's said of it: "crash", where the tool itself stops on
    # it (said as the setting and its fix, not as the tool's last words), or "left out", where callboard's own reading
    # of it turns it away first (said beside what the tool found). A tool with none here fails
    # test_every_tool_has_a_bad_setting_said, so a new tool's own words for a bad setting are known the day it's added.
    BAD: dict[str, tuple[str, object, str]] = {
        "stylelint": ("stylelint_rules", "stylelint-config-nosuch", "left out"), "eslint": ("eslint_scripts", "nosuch", "left out"),
        "htmlvalidate": ("htmlvalidate_rules", "html-validate:nosuch", "left out"), "typescript": ("typescript_strict", "yes", "left out"),
        "axe": ("axe_standard", "wcag9", "left out"), "pages": ("pages_wait", "soon", "left out"),
        "python": ("pytest_ignores", ["ignore::NoSuchWarning"], "crash"), "go": ("gotest_race", "yes", "left out"),
        "ruff": ("ruff_rules", ["E", "NOPE999"], "crash"), "pyright": ("pyright_mode", "nosuch", "left out"),
        "shellcheck": ("shellcheck_shell", "nosuch", "left out"), "actionlint": ("actionlint_runners", "gpu", "left out"),
        "govet": ("govet_skip", ["nosuchanalyzer"], "crash"), "mypy": ("mypy_strict", "yes", "left out"),
        "flake8": ("flake8_line", "abc", "left out"), "pylint": ("pylint_line", "abc", "left out"), "black": ("black_line", "abc", "left out"),
        "isort": ("isort_profile", "nosuch", "left out"), "pydocstyle": ("pydocstyle_convention", "nosuch", "left out"),
        "bandit": ("bandit_skips", "B101", "left out"), "hadolint": ("hadolint_ignored", "DL3008", "left out"),
    }
    # What each runner's integration is, and a file each tool reads (so it reads its settings, not only starts)
    INTEGRATION = {"webcheck": "dhtml", "typecheck": "types", "buildcheck": "build", "unittests": "unit"}
    PAGE = '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>T</title></head><body><main><h1>T</h1><p>hi</p></main></body></html>\n'
    FILES = {"stylelint": {"a.css": "a { color: red; }\n"}, "eslint": {"a.js": "var x = 1;\nx += 1;\n", "index.html": '<!DOCTYPE html>\n<html lang="en"><head><title>T</title><script src="a.js"></script></head></html>\n'},
             "typescript": {"a.js": "export const x = 1;\n", "jsconfig.json": '{"include": ["*.js"]}\n'},
             "axe": {"index.html": PAGE}, "pages": {"index.html": PAGE},
             "htmlvalidate": {"index.html": '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>T</title></head><body><p>hi</p></body></html>\n'},
             "shellcheck": {"run.sh": "#!/bin/sh\necho \"$1\"\n"},
             "actionlint": {".github/workflows/ci.yml": "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"},
             "hadolint": {"Dockerfile": "FROM debian:12\nRUN echo hi\n"},
             "govet": {"go.mod": "module example.com/x\n\ngo 1.22\n", "x.go": "package x\n\n// X is one.\nconst X = 1\n"},
             "python": {"pytest.ini": "[pytest]\n", "tests/test_a.py": "def test_a():\n    assert True\n"},
             "go": {"go.mod": "module example.com/x\n\ngo 1.22\n", "x_test.go": "package x\n\nimport \"testing\"\n\nfunc TestA(t *testing.T) {}\n"}}
    PY = {"pkg/__init__.py": '"""A package."""\n\nX = 1\n'}
    NEEDS = {"pyright": "node", "stylelint": "node", "eslint": "node", "htmlvalidate": "node", "govet": "go", "typescript": "node", "axe": "node", "pages": "node", "go": "go"}

    def project(self, tool: str, values: dict[str, object] | None = None, own: dict[str, object] | None = None, local: dict[str, object] | None = None,
                files: dict[str, str] | None = None, rules: bool = False) -> str:
        """A project whose integration runs ``tool``, and a file it reads (``files``: more of them): ``values`` saved in
        its callboard.toml, ``own`` written into the tool's own settings file (the Project tab's; callboard.toml for
        what has no place in one), ``local`` in its callboard.local.toml (laid over the project's). ``rules``: its
        findings held (an error fails, a warning warns), so the run's detail lists each one."""
        from callboard import toolsettings
        runner = toolsettings.RUNNER[tool]
        id_ = self.INTEGRATION[runner]
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        held = {k: v for k, v in (own or {}).items() if toolsettings.is_held(*toolsettings.BY_NAME[k])}
        said = "".join(f"{k} = {toolsettings.toml_value(v)}\n" for k, v in {**(values or {}), **held}.items())
        on = f"{tool} = true\n" if (runner in ("typecheck", "unittests") and tool not in ("ruff", "pyright")) or tool in ("typescript", "axe", "pages") else ""
        kind = "tests" if runner == "unittests" else "checks"
        held_at = f'\n[{id_}.push]\nerrors = "fail"\nwarnings = "warn"\ninformation = "info"\n' if rules and kind == "checks" else ""
        made = {"callboard.toml": f'[config]\nversion = 2\n\n[integrations.{id_}]\ntitle = "T"\nkind = "{kind}"\ncmd = "callboard tool {runner}"\n\n[{id_}]\n{on}{said}{held_at}',
                **(self.FILES.get(tool) or self.PY), **(files or {})}
        if local:
            made["callboard.local.toml"] = f"[{id_}]\n" + "".join(f"{k} = {toolsettings.toml_value(v)}\n" for k, v in local.items())
        if runner == "webcheck":
            made.setdefault("package.json", "{}\n")
        for rel, text in made.items():
            os.makedirs(os.path.join(folder, os.path.dirname(rel)), exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        for name, v in (own or {}).items():
            if name not in held:
                toolsettings.write(folder, "", name, v)
        subprocess.run(["git", "init", "-q", folder], check=True)
        return folder

    def run_tool(self, folder: str, tool: str) -> dict:
        """The tool alone, run by its runner in ``folder`` as its integration runs it: its entry in the run's detail (a
        test runner, pytest or go test, said the same way: whether it ran, why not, a setting it left out)."""
        from callboard import settingcheck, toolsettings
        runner = toolsettings.RUNNER[tool]
        if runner == "unittests":
            env = {k: v for k, v in os.environ.items() if not k.startswith("CALLBOARD_")} | {
                "CALLBOARD_HOME": CALLBOARD, "CALLBOARD_CONFIG": os.path.join(folder, "callboard.toml"), "CALLBOARD_INTEGRATION": "unit",
                "CALLBOARD_STANDARD": os.environ["CALLBOARD_STANDARD"]}
            got = subprocess.run([sys.executable, os.path.join(DEVLIB, "unittests.py")], cwd=folder, capture_output=True, text=True, timeout=600, env=env)
            out = got.stdout + got.stderr
            line = next((x for x in reversed(out.splitlines()) if " passed · " in x), out.strip()[-500:])
            broken = "didn't run" in line or "couldn't start" in line or got.returncode not in (0, 1)
            return {"ran": not broken, "why": line if broken else "", "said": line, "findings": [{"code": "settings", "message": x} for x in out.splitlines() if " was left out of this run" in x]}
        detail = os.path.join(folder, ".detail.json")
        env = {k: v for k, v in os.environ.items() if not k.startswith("CALLBOARD_")} | {
            "CALLBOARD_HOME": CALLBOARD, "CALLBOARD_CONFIG": os.path.join(folder, "callboard.toml"), "CALLBOARD_DETAIL": detail,
            "CALLBOARD_INTEGRATION": self.INTEGRATION[runner], "CALLBOARD_ONLY_TOOL": tool, "CALLBOARD_STANDARD": os.environ["CALLBOARD_STANDARD"]}
        got = subprocess.run([sys.executable, os.path.join(DEVLIB, runner + ".py")], cwd=folder, capture_output=True, text=True, timeout=600, env=env)
        try:
            ran = json.loads(_read(detail, encoding="utf-8")).get("tools") or []
        except (OSError, ValueError):
            self.fail(f"{tool}: no detail\n{got.stdout}{got.stderr}")
        mine = [t for t in ran if t["tool"] == settingcheck.NAMES[tool] or t["name"] == settingcheck.NAMES[tool]]
        self.assertEqual(len(mine), 1, f"{tool}: {ran}\n{got.stdout}{got.stderr}")
        return mine[0]

    def needs_tool(self, tool: str) -> None:
        """Skipped, never quietly, where the tool isn't on this computer at its pin (fetched by a run, or callboard setup)."""
        from callboard import checks, home
        if tool in self.NEEDS:
            needs(command=self.NEEDS[tool])()
        if tool == "python":   # (the project's own pytest, in the Python running the tests: pyproject.toml's dev group)
            needs(package="pytest")()
        if tool in checks.tools():
            needs(tool=tool, cache=os.path.join(home.cache(TMP, own=False), "tools"))()

    def test_every_tool_with_settings_is_named_and_run_through_the_shared_code(self):
        """Every tool with settings is one settingcheck knows (none left out), and every check's outcome goes through
        settingcheck in checks.run, the code every check tool shares: no tool is held up any other way."""
        from callboard import checks, settingcheck, toolsettings
        self.assertEqual(set(settingcheck.NAMES), set(toolsettings.OPTIONS))
        for tool, name in settingcheck.NAMES.items():
            self.assertEqual((settingcheck.tool_of(name), checks.tool_key(name)), (tool, tool))
        shared = _read(os.path.join(DEVLIB, "checks.py"), encoding="utf-8")
        self.assertIn("held_up = settingcheck.context(rules)", shared)
        self.assertIn("got = settingcheck.review(got, held_up)", shared)
        self.assertIn("return settingcheck.told(text) or", shared)   # (every tool's last words: the line that says why)

    def test_a_new_tool_gets_every_safeguard(self):
        """What keeps the safeguards on every tool, the new ones too: each tool with settings is one settingcheck names
        and one its runner runs through the shared code (checks.run, or settingcheck.said_for for a test runner); each has
        a sample for every setting (test_every_setting_at_its_pin), a bad one said (test_every_tool_has_a_bad_setting_said)
        and an integration to run it in; and every pinned tool is tried before its pin moves (callboard/pins.py: by the
        check that runs it, else started alone) — none is ever taken untried."""
        from callboard import checks, pins, settingcheck, toolsettings
        self.assertEqual(set(settingcheck.NAMES), set(toolsettings.OPTIONS))
        self.assertEqual(set(self.BAD), set(toolsettings.OPTIONS), "a tool with no bad setting to say: add it to BAD")
        for tool, runner in toolsettings.RUNNER.items():
            self.assertIn(runner, self.INTEGRATION, f"{tool}: run by {runner}, which the tests don't know how to run")
            source = _read(os.path.join(DEVLIB, runner + ".py"), encoding="utf-8")
            self.assertTrue("checks.run(" in source or "settingcheck.said_for(" in source,
                            f"{tool}: {runner} runs it outside the shared code (checks.run), so its settings are never held up")
        for runner in pins.RUNS.values():
            self.assertIn("checks.run(", _read(os.path.join(DEVLIB, runner + ".py"), encoding="utf-8"), runner)
        pins_ = _read(os.path.join(DEVLIB, "pins.py"), encoding="utf-8")
        self.assertNotRegex(pins_.split("def try_pin", 1)[1].split("\ndef ", 1)[0], r"return \"\"\n",
                            "try_pin takes a pin untried somewhere: every way out tries it (its runner, else _start)")
        self.assertIn("trial = trial or try_pin", pins_)
        self.assertTrue(checks.tools())

    def test_every_pin_starts_alone(self):
        """Every pinned tool (callboard/tools.toml), started alone at its pin as a new pin with nothing of a project's to
        try it with is (pins._start): fetched as a run fetches it, its sha256 checked, asked its version. A tool added
        to the pins that _start can't start fails here."""
        from callboard import checks, pins
        text = _read(os.path.join(DEVLIB, "tools.toml"), encoding="utf-8")

        def pinned(scratch: str) -> None:
            os.makedirs(os.path.join(scratch, "dev"))
            with open(os.path.join(scratch, "dev", "tools.toml"), "w", encoding="utf-8") as fh:
                fh.write(text)
        for key, tool in checks.tools().items():
            with self.subTest(tool=key):
                for k in [str(b) for b in tool.get("beside") or []] or [key]:   # (the browser data: in the tools it's installed beside)
                    self.needs_tool(k)
                self.assertEqual(pins._start(key, pinned), "", key)

    def test_every_setting_has_a_sample(self):
        from callboard import toolsettings
        for tool, options in toolsettings.OPTIONS.items():
            for o in options:
                if o["kind"] in ("list", "number"):
                    self.assertIn(o["name"], self.SAMPLES, f"{tool}: {o['name']} has no sample value to run it with at its pin")
                    self.assertIsNotNone(toolsettings._value(o, self.SAMPLES[o["name"]]), o["name"])

    def test_a_setting_a_tool_doesnt_take_is_said_with_its_fix(self):
        """What each tool says of a setting it doesn't take (its own words, at its pin) read back as that setting: the
        option, its value and where it's saved, and the fix; a tool that stopped for any other reason is left as it said."""
        from callboard import settingcheck as sc
        layers = [{"layer": "baseline", "values": {"ruff_line": 100}}, {"layer": "project", "values": {"govet_skip": ["nosuchanalyzer"]}},
                  {"layer": "mine", "values": {"ruff_rules": ["E", "NOPE999"], "isort_profile": "black"}}]
        files = {"ruff": ({"line-length": 100, "lint": {"selectt": ["E"]}}, "ruff.toml"), "black": ({"line-length": "x"}, "pyproject.toml [tool.black]"),
                 "stylelint": ({"extends": ["stylelint-config-nosuch"]}, "package.json \u203a stylelint"), "pydocstyle": ({"convention": "nosuch"}, ".pydocstyle [pydocstyle]")}
        ruff = sc.explain("ruff", "Ruff didn't run:   Cause: Unknown rule selector `NOPE999` in `select` from the CLI", layers, files, "types")
        assert ruff is not None and ruff.option is not None
        self.assertEqual((ruff.option["name"], ruff.layer, ruff.where()), ("ruff_rules", "mine", "callboard.local.toml"))
        self.assertEqual(ruff.notice("0.17.5"), "Ruff 0.17.5 couldn't start with its setting Rules it checks (lint.extend-select = E, NOPE999, saved in callboard.local.toml): "
                         "Unknown rule selector `NOPE999` in `select` from the CLI. To fix: change or clear it on the Integrations page (Ruff \u203a Rules it checks), "
                         "or [types] ruff_rules in callboard.local.toml")
        govet = sc.explain("govet", "flag provided but not defined: -nosuchanalyzer\nusage: go vet [build flags]\nRun 'go tool vet -help' for an overview.", layers, files)
        self.assertEqual((govet and govet.option and govet.option["name"]), "govet_skip")
        black = sc.explain("black", "Error: Invalid value for '-l' / '--line-length': 'x' is not a valid integer.", layers, files)   # (a value its own file says, the page doesn't offer)
        assert black is not None and black.option is not None
        self.assertEqual((black.option["name"], black.layer, black.where()), ("black_line", "baseline", "pyproject.toml [tool.black]"))
        self.assertIn("To fix: change it on the Integrations page (black \u203a Line length), or line-length in pyproject.toml [tool.black]", black.notice())
        style = sc.explain("stylelint", 'Could not find "stylelint-config-nosuch". Do you need to install the package?', layers, files)
        self.assertEqual((style and style.option and style.option["name"]), "stylelint_rules")
        # a chain of causes: the nearest, last; something of its own file's that callboard doesn't offer: said as the file
        own = sc.explain("ruff", "ruff failed\n  Cause: Failed to load configuration `/p/ruff.toml`\n  Cause: Failed to parse /p/ruff.toml\n"
                                 "  Cause: TOML parse error at line 2\nunknown field `selectt`, expected one of `allowed-confusables`, `select`", layers, files)
        assert own is not None
        self.assertEqual((own.option, own.said, own.where()), (None, "unknown field `selectt`", "ruff.toml"))
        self.assertIn("To fix: correct it in ruff.toml", own.notice())
        # a value it names that isn't the list's own: its key is run with more than the list (the standards' rules), so
        # it isn't said as the list's
        other = sc.explain("ruff", "error: invalid value 'UP045' for '--extend-select <RULE_CODE>'", [{"layer": "mine", "values": {"ruff_rules": ["E"]}}], {})
        self.assertEqual((other and other.option, other and other.notice("0.1.0")), (None, "Ruff 0.1.0 couldn't start with the settings it was run with: invalid value 'UP045' for "
                         "'--extend-select <RULE_CODE>'. To fix: check what Ruff is run with (its settings files, and the standards it's held to): a newer Ruff may have renamed "
                         "or removed one of them, and its release notes say"))
        for why in ("npx: command not found", "no answer within 300 seconds", "Ruff didn't run: exit 2"):   # (not a setting's)
            self.assertIsNone(sc.explain("ruff", why, layers, files), why)
        self.assertEqual(sc.told("ERROR: Illegal convention 'nosuch'. Possible conventions: pep257, numpy, google\nERROR: in file: /p/.pydocstyle"),
                         "Illegal convention 'nosuch'. Possible conventions: pep257, numpy, google")

    def test_a_saved_setting_that_doesnt_fit_is_left_out_and_said(self):
        """A value saved in callboard.toml (or my standard, or callboard.local.toml) that isn't one its option takes: left
        out of the run (the tool never sees it) and said beside what the tool found, at warn whatever the rules hold
        warnings at; a tool that didn't start said as its setting, through checks.run."""
        from callboard import checks, policy, settingcheck
        folder = self.project("ruff", {"ruff_skip": ["build"], "govet_tags": "e2e"}, own={"ruff_line": 100},
                              local={"ruff_line": "abc", "ruff_rules": "E", "isort_profile": "nosuch", "ruff_skip": ["build"], "pyright_mode": "basic"})
        with open(os.path.join(folder, "pyrightconfig.json"), "w", encoding="utf-8") as fh:
            fh.write('{"typeCheckingMode": "strict"}\n')
        cfg = policy.Config(os.path.join(folder, "callboard.toml"))
        from callboard import toolsettings
        got = settingcheck.saved(cfg, "types", toolsettings.files(folder))   # (with the tools' own files: what a run reads)
        self.assertEqual([(p.option and p.option["name"], p.layer, p.said) for p in got],
                         # callboard.toml: the project's settings for a tool with a file of its own are that file's alone; go vet has none, so its are kept here
                         [("ruff_skip", "project", "Ruff has a settings file of its own, and the project's settings for it are that file's alone: set extend-exclude there"),
                          ("govet_tags", "project", "it isn't one go vet takes (a list is wanted, such as [\"a\", \"b\"])"),
                          # this computer's: a value that isn't one; a list of skips of its own (a page over the project's only takes away); a looser value than the project's
                          ("ruff_line", "mine", "it isn't one Ruff takes (a whole number above 0 is wanted)"),
                          ("ruff_rules", "mine", "it isn't one Ruff takes (a list is wanted, such as [\"a\", \"b\"])"),
                          ("isort_profile", "mine", "it isn't one isort takes (it's one of black, google, django, pycharm)"),
                          ("ruff_skip", "mine", got[5].said),
                          ("pyright_mode", "mine", "it's looser than Strict, which holds: a setting can only be made stricter")])
        self.assertIn("ruff_skip_drop", got[5].said)   # (said with the name that takes one away)
        self.assertEqual(got[2].left_out(), "The setting Line length (line-length = abc, saved in callboard.local.toml) was left out of this run: it isn't one Ruff "
                         "takes (a whole number above 0 is wanted). To fix: change or clear it on the Integrations page (Ruff \u203a Line length), or [types] ruff_line in callboard.local.toml")
        ctx = settingcheck.Context("types", [{"layer": "mine", "values": {"ruff_rules": ["NOPE999"]}}], {}, got)
        out = io.StringIO()
        with mock.patch.object(settingcheck, "context", lambda rules: ctx), mock.patch.dict(os.environ, {"CALLBOARD_PROGRESS": "", "CALLBOARD_DETAIL": "", "CALLBOARD_ONLY_TOOL": ""}):
            rc = checks.run([checks.Check("Ruff", lambda: checks.Outcome("Ruff", "0.17.5", [])),
                             checks.Check("isort", lambda: checks.Outcome("isort", "9.0.2", None, "isort didn't run: unrecognized arguments: --profile=x"))], stream=out)
            said = out.getvalue()
            self.assertEqual(rc, 2, said)
            self.assertIn("warning: The setting Line length (line-length = abc, saved in callboard.local.toml) was left out of this run", said)
            self.assertIn("isort 9.0.2 couldn't start with the settings it was run with: unrecognized arguments: --profile=x", said)
            out = io.StringIO()
            rc = checks.run([checks.Check("Ruff", lambda: checks.Outcome("Ruff", "0.17.5", None, "Ruff didn't run: Unknown rule selector `NOPE999`"))], stream=out)
            self.assertIn("Ruff 0.17.5 couldn't start with its setting Rules it checks (lint.extend-select = NOPE999, saved in callboard.local.toml)", out.getvalue())

    def test_a_test_runners_setting_is_said_as_a_checks_is(self):
        """The unit tests' runners (pytest, go test: the project's own, not checks) held up the same way: one stopped by a
        setting said as that setting and its fix (callboard/unittests.py, through settingcheck.said_for), its words read
        on to the next line where it names what it means there; a reason that isn't a setting's left as it was."""
        from callboard import settingcheck as sc
        ctx = sc.Context("unit", [{"layer": "baseline", "values": {"pytest_ignores": ["ignore::NoSuchWarning"]}}, {"layer": "mine", "values": {"gotest_tags": ["x"]}}],
                         {"python": ({"filterwarnings": "ignore::NoSuchWarning"}, "pytest.ini [pytest]")}, [])
        why = sc.told("ERROR: while parsing the following warning configuration:\n\n  ignore::NoSuchWarning\n\nThis error occurred:\n\nTraceback (most recent call last):\n"
                      "AttributeError: module 'builtins' has no attribute 'NoSuchWarning'")
        self.assertEqual(why, "while parsing the following warning configuration: ignore::NoSuchWarning")
        self.assertEqual(sc.said_for("python", f"the Python tests didn't run: {why}", ctx),
                         "pytest couldn't start with its setting Warnings to ignore (filterwarnings = ignore::NoSuchWarning, saved in pytest.ini [pytest]): while parsing the following "
                         "warning configuration: ignore::NoSuchWarning. To fix: change it on the Integrations page (pytest \u203a Warnings to ignore), or filterwarnings in pytest.ini [pytest]")
        self.assertEqual(sc.said_for("go", "the Go tests didn't run: go isn't installed", ctx), "the Go tests didn't run: go isn't installed")
        self.assertEqual(sc.said_for("node", "the Node tests didn't run: flag provided but not defined: -x", ctx), "the Node tests didn't run: flag provided but not defined: -x")
        runner = _read(os.path.join(DEVLIB, "unittests.py"), encoding="utf-8")
        self.assertIn("held_up = settingcheck.context(held)", runner)
        self.assertIn("settingcheck.said_for(lang, why, held_up)", runner)

    def test_one_tools_checks_alone(self):
        """CALLBOARD_ONLY_TOOL (a new pin's trial): only that tool's checks run, through the same shared code."""
        from callboard import checks
        ran = []
        def check(name):
            return checks.Check(name, lambda: ran.append(name) or checks.Outcome(name, "", []))
        with mock.patch.dict(os.environ, {"CALLBOARD_PROGRESS": "", "CALLBOARD_DETAIL": "", "CALLBOARD_ONLY_TOOL": "ruff,govet"}):
            checks.run([check("pyright"), check("Ruff"), check("Standards"), check("go vet")], stream=io.StringIO())
        self.assertEqual(sorted(ran), ["Ruff", "go vet"])

    PROOFS, UNDOS = SETTING_PROOFS, SETTING_UNDOS

    def pair(self, case: tuple, twice: bool = False) -> tuple[dict, dict]:
        """A proof's two runs: the project as it is, and with the stricter page laid over (``twice``: each run again in
        the same folder, the second kept — what a cached result would hide)."""
        _name, tool, files, own, local = case
        out = []
        for laid in (None, local):
            folder = self.project(tool, own=own, local=laid, files=files, rules=True)
            got = self.run_tool(folder, tool)
            out.append(self.run_tool(folder, tool) if twice else got)
        return out[0], out[1]

    @staticmethod
    def says(got: dict) -> set[str]:
        """What a run found, to tell one run from another: each finding's code and level; a test runner's failures."""
        if "said" in got:
            m = re.search(r"(\d+) failed", got["said"])
            return {f"{n} failed" for n in range(1, int(m[1]) + 1)} if m else {got["said"]}
        return {f"{f.get('code')}:{f.get('level')}" for f in got["findings"]}

    def test_a_stricter_page_makes_each_tool_say_more(self):
        """Every setting that can be made stricter (a switch, a ladder, a list that adds, a list that leaves out), at its
        tool's pin: the project as it is says nothing of the sample; with the stricter value laid over from
        callboard.local.toml, the real tool reports it. None is left out: a setting with no proof fails here."""
        import concurrent.futures

        from callboard import toolsettings
        from callboard.needs import reason
        proven = {c[0] for c in self.PROOFS}
        for tool, options in toolsettings.OPTIONS.items():
            for o in options:
                if o["rule"] != "fact":
                    self.assertIn(o["name"], proven, f"{tool}: {o['name']} has no proof that a stricter page holds")
        for name, tool, _files, own, local in self.PROOFS:   # (each goes from looser to stricter, as the option's own order has it)
            o = toolsettings.BY_NAME[name][1]
            self.assertEqual(toolsettings.BY_NAME[name][0], tool, name)
            if o["rule"] in ("toggle", "ladder"):
                self.assertGreater(toolsettings.rank(o, local[name]), toolsettings.rank(o, own.get(name, toolsettings.default(o))), name)
            else:
                self.assertIn(name + (toolsettings.DROP if o["rule"] == "skips" else ""), local, name)
        ready = []
        for case in self.PROOFS:
            try:
                self.needs_tool(case[1])
                ready.append(case)
            except unittest.SkipTest as e:
                with self.subTest(setting=case[0]):
                    raise e
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            for case, (was, now) in zip(ready, pool.map(lambda c: self.pair(c, twice=c[0] == "gotest_fresh"), ready), strict=True):
                with self.subTest(setting=case[0]):
                    for got in (was, now):
                        if not got["ran"] and "Chromium won't start" in (got["why"] or ""):
                            raise unittest.SkipTest(reason("chromium", "command"))
                    self.assertTrue(was["ran"], was["why"])
                    self.assertTrue(now["ran"] or toolsettings.RUNNER[case[1]] == "unittests", now["why"])
                    self.assertEqual([f for f in now["findings"] if f.get("code") == "settings"], [], case[0])   # (laid over, never left out)
                    self.assertTrue(self.says(now) - self.says(was), f"{case[0]}: the stricter page changed nothing ({sorted(self.says(was))} both times)")

    def test_a_key_that_may_undo_a_stricter_page_is_proven_and_said(self):
        """Each key of a tool's own file that the page says may undo a stricter page's setting (an option's "undo": "May
        be overridden"), at the tool's pin: with the key in the project's file, what the stricter page made the tool
        report is gone again, and the page's note names that key. Every such key has a case; each tool's list says the
        release it was tried against (toolsettings.UNDO_AT), and a pin moved to another major release fails here until
        the keys are tried again."""
        import concurrent.futures

        from callboard import checks, policy, toolsettings
        from callboard.needs import reason
        listed = {(o["name"], k) for options in toolsettings.OPTIONS.values() for o in options for k in o.get("undo") or ()}
        self.assertEqual({(c[0], c[1]) for c in self.UNDOS}, listed)
        tools = checks.tools()
        self.assertEqual(set(toolsettings.UNDO_AT), {toolsettings.BY_NAME[name][0] for name, _ in listed})
        for tool, at in toolsettings.UNDO_AT.items():
            width = int(tools[tool].get("major", 1))
            self.assertEqual(".".join(str(tools[tool]["version"]).split(".")[:width]), at,
                             f"{tool} is pinned at another major release than its undo keys were tried against: try them (this test's cases) and move toolsettings.UNDO_AT")
        proofs = {c[0]: c for c in self.PROOFS}
        ready = []
        for case in self.UNDOS:
            try:
                self.needs_tool(case[2])
                ready.append(case)
            except unittest.SkipTest as e:
                with self.subTest(setting=case[0], key=case[1]):
                    raise e

        def one(case):
            name, _key, tool, files, own, local = case
            folder = self.project(tool, own=own, local=local, files=files, rules=True)
            package = json.loads(_read(os.path.join(folder, "package.json"), encoding="utf-8")) if os.path.isfile(os.path.join(folder, "package.json")) else None
            own_files = toolsettings.files(folder, ("", package) if package is not None else None)
            found = toolsettings.layers(policy.Config(os.path.join(folder, "callboard.toml")), self.INTEGRATION[toolsettings.RUNNER[tool]], own_files)
            base = self.project(tool, own=own, files=files, rules=True)   # (the same without the page over it)
            return self.run_tool(base, tool), self.run_tool(folder, tool), toolsettings.undone(tool, own_files[tool][0], found)
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            for case, (was, now, noted) in zip(ready, pool.map(one, ready), strict=True):
                with self.subTest(setting=case[0], key=case[1]):
                    for got in (was, now):
                        if not got["ran"] and "Chromium won't start" in (got["why"] or ""):
                            raise unittest.SkipTest(reason("chromium", "command"))
                    self.assertTrue(was["ran"] and now["ran"], (was["why"], now["why"]))
                    self.assertFalse(self.says(now) - self.says(was), f"{case[1]} didn't undo it: it's no key for the note")
                    self.assertIn(case[1] if not case[1].endswith("*") else noted.get(case[0], [""])[0], noted.get(case[0], []), noted)
                    self.assertIn(case[0], proofs)   # (the setting it undoes is one that's proven to hold without the key)

    def test_the_stricter_of_each_setting_holds(self):
        """callboard/toolsettings.py's rule, each kind of setting: a switch and a ladder take the strictest any page
        picks (a tie is the later page's); a list that adds takes every page's; a list that leaves out is the project's,
        less what a page takes away (an allow list keeps its last); a fact is the project's, else the first page's.
        Ladders run looser to stricter: a number's stops in its own direction, and what the tool does unset is a rung."""
        from callboard import toolsettings as ts
        o = ts.BY_NAME
        t = ts.together(o["ruff_preview"][1], {"mine": True, "standard": False})
        self.assertEqual((t["value"], t["from"], t["overruled"]), (True, "mine", ["standard"]))
        t = ts.together(o["mypy_report_missing"][1], {"mine": False})   # (on unless the project turns it off: a page over it can't)
        self.assertEqual((t["value"], t["from"], t["overruled"]), (True, "default", ["mine"]))
        t = ts.together(o["mypy_report_missing"][1], {"baseline": False, "standard": True})
        self.assertEqual((t["value"], t["from"]), (True, "standard"))
        t = ts.together(o["ruff_line"][1], {"baseline": 100, "mine": 120, "standard": 88})
        self.assertEqual((t["value"], t["from"], t["overruled"]), (88, "standard", ["mine"]))
        t = ts.together(o["ruff_line"][1], {"baseline": 100, "mine": 100})
        self.assertEqual((t["from"], t["overruled"]), ("mine", []))   # (a tie: the later page's)
        t = ts.together(o["bandit_severity"][1], {"project": "high", "mine": "medium"})   # (callboard.toml's, of what has no file)
        self.assertEqual((t["value"], t["from"]), ("medium", "mine"))
        t = ts.together(o["ruff_rules"][1], {"baseline": ["E"], "mine": ["E", "B"], "standard": ["UP"]})
        self.assertEqual((t["value"], t["sources"]), (["E", "B", "UP"], {"E": "baseline", "B": "mine", "UP": "standard"}))
        t = ts.together(o["ruff_skip"][1], {"baseline": ["a", "b"], "mine": ["b", "never-skipped"]})
        self.assertEqual((t["value"], t["removed"]), (["a"], {"b": "mine"}))
        t = ts.together(o["hadolint_registries"][1], {"baseline": ["docker.io"], "mine": ["docker.io"]})
        self.assertEqual((t["value"], t["overruled"]), (["docker.io"], ["mine"]))   # (none left would allow anything)
        t = ts.together(o["ruff_target"][1], {"baseline": "py312", "mine": "py39"})
        self.assertEqual((t["value"], t["overruled"]), ("py312", ["mine"]))
        t = ts.together(o["ruff_target"][1], {"mine": "py39", "standard": "py311"})
        self.assertEqual((t["value"], t["from"], t["overruled"]), ("py39", "mine", ["standard"]))
        for options in ts.OPTIONS.values():
            for x in options:
                with self.subTest(setting=x["name"]):
                    self.assertIn(x["rule"], ("toggle", "ladder", "adds", "skips", "fact"))
                    self.assertEqual(x["kind"], {"toggle": "toggle", "adds": "list", "skips": "list"}.get(x["rule"], x["kind"]))
                    self.assertTrue(ts.caption(x))
                    if x["rule"] == "ladder" and x["kind"] == "number":
                        self.assertIn(x.get("stricter"), ("higher", "lower"))
                        ranks = [ts.rank(x, v) for v in x["stops"]]
                        self.assertEqual(ranks, sorted(ranks), "its stops run looser to stricter")
                        self.assertTrue(x.get("default") is None or x["default"] in x["stops"])
                    elif x["rule"] == "ladder":
                        self.assertIn(x.get("default"), [c[0] for c in x["choices"]], "what the tool does unset is one of its rungs")
        # the page draws them that way: the rungs in the option's order, stricter on the right, and Local never under what holds
        html = _read(os.path.join(DEVLIB, "devui.html"), encoding="utf-8")
        for said in ('o.kind === "toggle" ? [[false, "Off"], [true, "On"]]', 'const least = now === "mine" && !ground.mine ? fl : 0;', '"May be overridden: "', 'class: "band"'):
            self.assertIn(said, html)
        # and the page's save of this computer's file refuses a looser value
        self.assertIn("self._no_looser(cfg, data, q.get(\"file\") == \"local\")", _read(os.path.join(DEVLIB, "devui.py"), encoding="utf-8"))

    def over(self, o: dict) -> tuple[object, object]:
        """A setting as two pages say it, the second stricter than the first: (the project's own, None where it says
        nothing; what callboard.local.toml lays over it) — a switch turned on, a ladder's strictest rung, a list added
        to, an item taken away from what's left out, a fact the project doesn't state."""
        name, rule = o["name"], o["rule"]
        if o["kind"] == "toggle":
            return (False if o.get("default") else None), True
        if rule == "ladder":
            return None, (o["choices"][-1][0] if o["kind"] == "choice" else o["stops"][-1])
        if rule == "skips":   # (an allow list keeps its last: one of two taken away)
            return ([*cast(list, self.SAMPLES[name]), "ghcr.io"], ["ghcr.io"]) if o.get("open") else (self.SAMPLES[name], self.SAMPLES[name])
        return None, (o["choices"][0][0] if o["kind"] == "choice" else self.SAMPLES[name])

    def test_every_setting_at_its_pin(self):
        """Every setting callboard offers, run at its tool's pin: written into the tool's own file (the Project tab's;
        callboard.toml for what has no place in one), each choice in turn, and laid over the project's from
        callboard.local.toml (as the tool's flags, or a settings file of the run's), each one stricter than the
        project's. A pin moved to a version that no longer takes one fails here, said as that setting."""
        import concurrent.futures

        from callboard import toolsettings
        from callboard.needs import reason
        jobs = []
        for tool, options in toolsettings.OPTIONS.items():
            rounds = max([len(o["choices"]) for o in options if o["kind"] == "choice"] or [1])
            for n in range(rounds):
                values = {o["name"]: o["choices"][n % len(o["choices"])][0] if o["kind"] == "choice" else (n % 2 == 0) if o["kind"] == "toggle" else self.SAMPLES[o["name"]] for o in options}
                jobs.append((tool, n, "its own file", values, {}))
            both = {o["name"]: self.over(o) for o in options}
            jobs.append((tool, 0, "laid over", {k: v[0] for k, v in both.items() if v[0] is not None},
                         {k + (toolsettings.DROP if toolsettings.BY_NAME[k][1]["rule"] == "skips" else ""): v[1] for k, v in both.items()}))

        def one(job):
            tool, _n, _where, own, local = job
            return job, self.run_tool(self.project(tool, own=own, local=local), tool)
        ready = []
        for job in jobs:
            try:
                self.needs_tool(job[0])
                ready.append(job)
            except unittest.SkipTest as e:
                with self.subTest(tool=job[0], round=job[1], saved=job[2]):
                    raise e
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            for (tool, n, where, own, local), got in pool.map(one, ready):
                with self.subTest(tool=tool, round=n, saved=where):
                    if not got["ran"] and "Chromium won't start" in (got["why"] or ""):   # (axe-core and the page checks draw the page: no browser here)
                        raise unittest.SkipTest(reason("chromium", "command"))
                    self.assertTrue(got["ran"], f"{tool} with {own} in {where}, {local} laid over: {got['why']}")
                    self.assertEqual([f["message"] for f in got["findings"] if f["code"] == "settings"], [], (own, local))

    def test_every_tool_has_a_bad_setting_said(self):
        """Every tool, run with a setting it doesn't take (BAD): said as that setting and its fix — the tool's own words
        for it read back (a crash), or callboard's reading turning it away first (left out) — never the tool's crash."""
        import concurrent.futures

        from callboard import settingcheck, toolsettings
        ready = []
        for tool, (name, value, how) in self.BAD.items():
            with self.subTest(tool=tool):
                try:
                    self.needs_tool(tool)
                    ready.append((tool, name, value, how))
                except unittest.SkipTest as e:
                    raise e

        def one(job):
            tool, name, value, _how = job
            # (saved where a page's own say of it is kept: callboard.toml for a tool with no file of its own, the tool's
            # own file for pytest's list — a page over it only takes away from that —, else this computer's file)
            held = toolsettings.is_held(tool, toolsettings.BY_NAME[name][1])
            folder = self.project(tool, {name: value}) if held else self.project(tool, own={name: value}) if tool == "python" else self.project(tool, local={name: value})
            return job, self.run_tool(folder, tool)
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            for (tool, name, value, how), got in pool.map(one, ready):
                label = toolsettings.BY_NAME[name][1]["label"]
                with self.subTest(tool=tool, how=how):
                    if not got["ran"] and "Chromium won't start" in (got["why"] or ""):
                        from callboard.needs import reason
                        raise unittest.SkipTest(reason("chromium", "command"))
                    if how == "crash":
                        self.assertFalse(got["ran"], f"{tool} took {value!r}: pick a value it stops on")
                        self.assertIn(f"{settingcheck.NAMES[tool]}", got["why"])
                        self.assertIn(f"couldn't start with its setting {label} (", got["why"])
                        self.assertRegex(got["why"], "To fix: change (or clear )?it on the Integrations page")
                    else:
                        self.assertTrue(got["ran"], got["why"])
                        self.assertTrue([f for f in got["findings"] if f["code"] == "settings" and f"The setting {label} (" in f["message"]], got["findings"])

    def test_a_setting_its_pin_doesnt_take_is_named(self):
        """At Ruff's pin: a rule selector it doesn't know, saved in callboard.local.toml, is said as the setting it is and its
        fix, not as Ruff's crash; a line length that isn't a number is left out of the run and said."""
        self.needs_tool("ruff")
        got = self.run_tool(self.project("ruff", local={"ruff_rules": ["E", "NOPE999"]}), "ruff")
        self.assertFalse(got["ran"])
        self.assertRegex(got["why"], r"^Ruff [\d.]+ couldn't start with its setting Rules it checks \(lint\.extend-select = E, NOPE999, saved in callboard\.local\.toml\): "
                                     r".*NOPE999.*\. To fix: change or clear it on the Integrations page \(Ruff \u203a Rules it checks\), or \[types\] ruff_rules in callboard\.local\.toml$")
        got = self.run_tool(self.project("ruff", local={"ruff_line": "abc"}), "ruff")
        self.assertTrue(got["ran"], got["why"])
        self.assertEqual([(f["code"], f["level"]) for f in got["findings"]], [("settings", "warn")])

    def test_a_pin_is_moved_only_once_it_starts_with_the_projects_settings(self):
        """callboard/pins.py's move: the new version tried first, on a scratch copy of the project with its saved settings
        (try_pin); one that doesn't start is left, the pin as it was and why said (the page's Update, and tool pins
        --move, say it); one that does is taken. A tool nothing of the project's runs has nothing to try."""
        from callboard import pins
        folder = self.project("ruff", {"ruff_rules": ["E", "NOPE999"]})
        os.makedirs(os.path.join(folder, "dev"))
        shutil.copy(os.path.join(DEVLIB, "tools.toml"), os.path.join(folder, "dev", "tools.toml"))
        file = os.path.join(folder, "dev", "tools.toml")
        before = _read(file, encoding="utf-8")
        tried = []
        def trial(root, key, version, pinned):
            scratch = os.path.realpath(tempfile.mkdtemp(dir=TMP))
            pinned(scratch)
            tried.append((root, key, version, 'version = "0.99.0"' in _read(os.path.join(scratch, "dev", "tools.toml"), encoding="utf-8")))
            return "Ruff 0.99.0 couldn't start with its setting Rules it checks (lint.select = E, NOPE999, saved in callboard.toml): …"
        with self.assertRaisesRegex(ValueError, r"^tried first with the project's settings, it didn't start: Ruff 0\.99\.0 couldn't start with its setting Rules it checks"):
            pins.move(folder, "ruff", "0.99.0", trial=trial)
        self.assertEqual(tried, [(folder, "ruff", "0.99.0", True)])   # (the new pin where the scratch copy's checks read it)
        self.assertEqual(_read(file, encoding="utf-8"), before)   # (the pin left as it was)
        self.assertEqual(pins.move(folder, "ruff", "0.99.0", trial=lambda *a: ""), file)
        self.assertIn('version = "0.99.0"', _read(file, encoding="utf-8"))
        with open(file, "w", encoding="utf-8") as fh:
            fh.write(before)
        # by hand: said and left, the rest still moved
        out = io.StringIO()
        with mock.patch.object(pins, "look", lambda root, only="": [{"id": "ruff", "name": "Ruff", "version": "0.17.5", "newest": "0.17.6", "step": "patch", "error": ""}]), \
                mock.patch.object(pins, "try_pin", lambda *a: "Ruff 0.17.6 couldn't start"), mock.patch.object(pins.home, "on_path", lambda: folder), mock.patch.object(sys, "stdout", out):
            self.assertEqual(pins.main(["--move"]), 0)
        self.assertIn("not moved to 0.17.6: tried first with the project's settings, it didn't start: Ruff 0.17.6 couldn't start", out.getvalue())
        self.assertIn("0 moved", out.getvalue())
        # a tool nothing of the project's runs (its integrations run no Build Validation; no check runs Trivy): started
        # alone at the new pin all the same, never taken untried
        started = []
        with mock.patch.object(pins, "_start", lambda key, pinned: started.append(key) or "it didn't start: no such release"):
            self.assertEqual(pins.try_pin(folder, "shellcheck", "9.9.9", lambda scratch: None), "it didn't start: no such release")
            self.assertEqual(pins.try_pin(folder, "trivy", "9.9.9", lambda scratch: None), "it didn't start: no such release")
        self.assertEqual(started, ["shellcheck", "trivy"])

    def test_a_pin_is_tried_for_real(self):
        """try_pin itself, at Ruff's pin: the project's saved settings on a scratch copy, run by Code Validation with Ruff
        alone. A setting the version doesn't take stops it, said; with the setting fixed, it starts and is taken. The
        project itself is never touched."""
        from callboard import pins
        self.needs_tool("ruff")
        folder = self.project("ruff", own={"ruff_rules": ["E", "NOPE999"]})   # (the project's own file for Ruff)
        with open(os.path.join(folder, "callboard.local.toml"), "w", encoding="utf-8") as fh:   # (mine: copied with the project, read in the trial)
            fh.write("[types]\nruff_line = 79\n")
        before = {rel: _read(os.path.join(folder, rel), encoding="utf-8") for rel in ("callboard.toml", "callboard.local.toml", "ruff.toml")}
        version = pins.checks.version("ruff")
        got = pins.try_pin(folder, "ruff", version, lambda scratch: None)
        self.assertRegex(got, r"^Ruff [\d.]+ couldn't start with its setting Rules it checks \(lint\.extend-select = E, NOPE999, saved in ruff\.toml\)")
        self.assertEqual({rel: _read(os.path.join(folder, rel), encoding="utf-8") for rel in before}, before)
        self.assertFalse([n for n in os.listdir(folder) if n.startswith(".callboard-trial")])
        with open(os.path.join(folder, "ruff.toml"), "w", encoding="utf-8") as fh:
            fh.write(before["ruff.toml"].replace(', "NOPE999"', ""))
        self.assertEqual(pins.try_pin(folder, "ruff", version, lambda scratch: None), "")



class LanguageTests(unittest.TestCase):
    """The languages callboard supports (callboard/languages.toml): each has, for every aspect callboard checks (its tests,
    their coverage, the code read without running it, what it needs on this computer), the tool that does it or a gap said
    with why; and every tool named is one callboard runs. A language supported only in part says so here, or this fails."""

    def test_every_language_callboard_runs_tests_for_is_listed(self):
        from callboard import install, languages
        self.assertEqual(list(languages.languages()), list(install.UNIT_RUNNERS))

    def test_every_aspect_is_a_tool_or_a_gap_said(self):
        from callboard import languages
        for lang, e in languages.languages().items():
            self.assertTrue(e.get("name"), lang)
            for aspect in languages.ASPECTS:
                self.assertIn(aspect, e, (lang, aspect))
                v = e[aspect]
                if isinstance(v, dict):
                    self.assertEqual(set(v), {"gap"}, (lang, aspect))
                    self.assertTrue(languages.gap(v), (lang, aspect))
                else:
                    self.assertTrue(v, (lang, aspect))

    def test_each_tool_named_is_one_callboard_runs(self):
        from callboard import catalog, coverage, languages
        cat = catalog.catalog()
        runners = cat["unit"]["runners"]
        checks = {t for e in cat.values() if e.get("kind") == "checks" for t in e.get("tools") or []}
        for lang, e in languages.languages().items():
            self.assertEqual(e["tests"], lang, lang)   # (its Unit Tests runner, by the same id)
            self.assertIn(e["tests"], runners, lang)
            self.assertEqual(e["environment"], runners[e["tests"]]["requires"], lang)   # (what the Environment block checks for it)
            if not languages.gap(e["validation"]):
                for t in e["validation"]:
                    self.assertIn(t, checks, (lang, t))
        self.assertEqual(languages.measured(), list(coverage.READERS))   # (a language's coverage read here, or said as a gap)

    def test_each_languages_files_are_its_own(self):
        from callboard import languages
        seen: dict[str, str] = {}
        for lang, e in languages.languages().items():
            self.assertTrue(e["files"], lang)
            for g in e["files"]:
                self.assertNotIn(g, seen, (lang, g, seen.get(g)))
                seen[g] = lang
        self.assertEqual(languages.code_globs(), tuple(g for e in languages.languages().values() for g in e["files"]))   # (every language's coverage read)

    def test_an_edit_to_any_measured_languages_code_is_an_edit(self):
        # (Coverage's unedited code: a Go file changed is an edit, as a Python one is; a README isn't)
        import subprocess

        from callboard import unedited
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        git = ["git", "-C", folder, "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", "init", "-q", "-b", "main", folder], check=True)
        for rel in ("a.go", "b.py", "README.md"):
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write("x\n")
        subprocess.run([*git, "add", "."], check=True)
        subprocess.run([*git, "commit", "-qm", "1"], check=True)
        head = unedited.head(folder)
        self.assertEqual(unedited.clean(folder), head)
        for rel in ("README.md", "a.go", "b.py"):
            subprocess.run([*git, "checkout", "-q", "--", "."], check=True)
            with open(os.path.join(folder, rel), "a", encoding="utf-8") as fh:
                fh.write("y\n")
            self.assertEqual(unedited.clean(folder), head if rel == "README.md" else "", rel)


class GoCoverageTests(unittest.TestCase):
    """Go's coverage (callboard/coverage.py): go test -coverprofile's blocks read as lines, the functions a fresh line needs a
    test to reach, the files go built; and the tests' run saves it as the Python suite's is saved."""

    SOURCE = ("package m\n"                          # 1
              "\n"
              "// One adds.\n"                       # 3
              "func One(a, b int) int {\n"           # 4
              "\tif a > b {\n"                       # 5
              "\t\treturn a\n"                       # 6
              "\t}\n"                                # 7
              "\treturn a + b\n"                     # 8
              "}\n"                                  # 9
              "\n"
              "func (t *Thing) Go() int { return 1 }\n")   # 11

    PROFILE = ("mode: set\n"
               "ex.com/m/a.go:4.24,5.12 1 1\n"        # (the func's first block, and its if: ran)
               "ex.com/m/a.go:5.12,7.3 1 0\n"         # (the if's body: never)
               "ex.com/m/a.go:8.2,8.14 1 1\n"
               "ex.com/m/a.go:11.25,11.35 1 0\n"
               "ex.com/m/a.go:8.2,8.14 1 0\n"          # (another test binary's count of the same block: either ran)
               "other.com/x/y.go:1.1,2.2 1 1\n")      # (not this module's)

    def project(self) -> str:
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        for rel, text in {"go.mod": "module ex.com/m\n\ngo 1.24\n", "a.go": self.SOURCE, "a_test.go": "package m\n",
                          "a_windows.go": "package m\n\nfunc W() {\n\tprintln()\n}\n", "_old/b.go": "package b\n",
                          "testdata/c.go": "package c\n", "cover.out": self.PROFILE}.items():
            os.makedirs(os.path.dirname(os.path.join(folder, rel)) or folder, exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        return folder

    def test_a_profile_is_read_as_lines(self):
        from callboard import coverage
        folder = self.project()
        self.assertEqual(coverage.go_module(folder), "ex.com/m")
        self.assertEqual(coverage.go_files(folder), ["a.go", "a_windows.go"])   # (not its tests, nor the folders go skips)
        got = coverage.go_profile(os.path.join(folder, "cover.out"), folder)
        self.assertEqual(got, {"a.go": {"code": [4, 5, 6, 7, 8, 11], "ran": [4, 5, 8]}})

    def test_its_functions_are_the_units_a_fresh_line_needs_reached(self):
        from callboard import coverage
        folder = self.project()
        units = coverage.go_units(os.path.join(folder, "a.go"), {4, 5, 6, 7, 8, 11})
        self.assertEqual([(u.name, u.line, sorted(u.lines)) for u in units], [("One", 4, [4, 5, 6, 7, 8]), ("Thing.Go", 11, [11])])

    def test_the_files_measured_are_those_go_built(self):
        # (a file the profile hasn't — a_windows.go, not built here — isn't counted as code no test ran)
        from callboard import coverage
        folder = self.project()
        files = coverage.go_measured(coverage.go_profile(os.path.join(folder, "cover.out"), folder), folder)
        self.assertEqual([(f.rel, sorted(f.code), sorted(f.ran)) for f in files], [("a.go", [4, 5, 6, 7, 8, 11], [4, 5, 8])])
        self.assertEqual([u.name for u in files[0].units], ["One", "Thing.Go"])

    def test_a_project_with_no_code_to_measure_is_not_measured(self):
        # (no Python package and no Go module: "not measured", never a pass of no lines; and no copy's tests run for it)
        from callboard import coverage
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        with mock.patch.object(coverage, "ROOT", folder), mock.patch.object(coverage, "PKG", os.path.join(folder, "src")), \
                mock.patch.object(coverage.subprocess, "Popen") as popen, mock.patch.object(coverage.subprocess, "run") as run:
            got, why = coverage.load()
            self.assertIsNone(got)
            self.assertIn("nothing here to measure", why)
            self.assertIsNone(coverage.measure_unedited("abc123"))
        popen.assert_not_called()   # (git's list of the files, to find each language's: the only thing run)
        self.assertEqual([c.args[0][:2] for c in run.call_args_list if c.args], [["git", "ls-files"]] * run.call_count)

    def test_go_coverage_saved_is_read_with_the_code_it_was_saved_on(self):
        from callboard import coverage
        folder = self.project()
        cache = os.path.join(folder, "cache")
        files = coverage.go_profile(os.path.join(folder, "cover.out"), folder)
        with mock.patch.object(coverage, "ROOT", folder), mock.patch.object(coverage, "PKG", os.path.join(folder, "src")), \
                mock.patch.object(coverage, "SAVED_LANG", os.path.join(cache, "coverage-{lang}.json")), \
                mock.patch("callboard.install.unit_found", return_value={"go": {}}):
            self.assertIn("no Go coverage saved yet", coverage.load()[1])
            coverage.save_go(files, "passed", folder)
            got, why = coverage.load()
            self.assertEqual((why, got and got["langs"], got and got["tests"]), ("", {"go": files}, "passed"))
            with open(os.path.join(folder, "a.go"), "a", encoding="utf-8") as fh:
                fh.write("\nfunc Two() {}\n")
            self.assertIn("the Go code has changed", coverage.load()[1])

    def test_a_go_tests_skip_says_why(self):
        from callboard import unittests
        said = ["=== RUN   TestX\n", "    x_test.go:9: set X=1 to run it\n", "--- SKIP: TestX (0.00s)\n"]
        self.assertEqual(unittests.go_skip_why(said), "x_test.go:9: set X=1 to run it")

    def test_a_go_tests_need_not_met_is_missing_not_a_skip(self):
        """A Go test that skips in callboard/needs.py's words is a need not met, as a Python test's is; any other skip is its own."""
        from callboard import unittests
        self.assertEqual(unittests.go_missing("x_test.go:9: needs docker (command), which isn't installed here: install it on this computer"), "docker (command)")
        self.assertEqual(unittests.go_missing("x_test.go:9: set X=1 to run it"), "")



class CoverageReportTests(unittest.TestCase):
    """Every language's coverage report read as lines (callboard/covreport.py): one shape, whatever wrote it — LCOV (c8,
    cargo llvm-cov), Cobertura (coverlet, gcovr, kcov), Clover (PHPUnit), JaCoCo (Maven, Gradle), Ruby's Coverage module,
    llvm-cov's export (swift test), LuaCov and Devel::Cover's statements — with the project's tests and what's outside it
    left out."""

    def project(self, files: dict[str, str]) -> str:
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        for rel, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(folder, rel)) or folder, exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        return folder

    def report(self, folder: str, name: str, text: str) -> str:
        path = os.path.join(folder, "reports", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    WANT = {"src/m.x": {"code": [2, 3, 5], "ran": [2, 5]}}

    def test_whats_a_test_and_whats_outside(self):
        from callboard import covreport
        for rel in ("tests/a.py", "t/a.t", "spec/m_spec.rb", "src/m_test.go", "src/MTest.java", "src/M.Tests.cs", "src/a.test.ts", "x/__tests__/a.js", "test/a.bats"):
            self.assertTrue(covreport.is_test(rel), rel)
        for rel in ("src/m.py", "lib/M.pm", "src/main/java/ex/M.java", "src/contest.c"):
            self.assertFalse(covreport.is_test(rel), rel)
        folder = self.project({"src/m.x": ""})
        self.assertEqual(covreport.inside(os.path.join(folder, "src/m.x"), folder), "src/m.x")
        self.assertEqual(covreport.inside("src/m.x", folder), "src/m.x")
        for outside in ("/usr/lib/x.js", os.path.join(folder, "node_modules/a/b.js"), os.path.join(folder, "tests/a.js"), "../x.c", ""):
            self.assertEqual(covreport.inside(outside, folder), "", outside)

    def test_lcov(self):
        from callboard import covreport
        folder = self.project({"src/m.x": ""})
        path = self.report(folder, "lcov.info", f"TN:\nSF:{folder}/src/m.x\nDA:2,1\nDA:3,0\nDA:5,4\nend_of_record\nSF:/elsewhere/y.x\nDA:1,1\nend_of_record\n"
                                                "SF:src/m.x\nDA:3,0\nend_of_record\n")
        self.assertEqual(covreport.lcov(path, folder), self.WANT)

    def test_cobertura(self):
        from callboard import covreport
        folder = self.project({"src/m.x": ""})
        path = self.report(folder, "c.xml", f'<coverage><sources><source>{folder}/src</source></sources><packages><package><classes>'
                                            '<class filename="m.x"><lines><line number="2" hits="1"/><line number="3" hits="0"/><line number="5" hits="2"/></lines></class>'
                                            '<class filename="m.x"><lines><line number="3" hits="0"/></lines></class>'
                                            '</classes></package></packages></coverage>')
        self.assertEqual(covreport.cobertura(path, folder), self.WANT)

    def test_clover(self):
        from callboard import covreport
        folder = self.project({"src/m.x": ""})
        path = self.report(folder, "clover.xml", f'<coverage><project><file name="{folder}/src/m.x"><line num="1" type="method" count="1"/>'
                                                 '<line num="2" type="stmt" count="1"/><line num="3" type="stmt" count="0"/><line num="5" type="cond" count="3"/></file></project></coverage>')
        self.assertEqual(covreport.clover(path, folder), self.WANT)

    def test_jacoco(self):
        # (found by its package's folder and its name, wherever the module keeps its sources; a line with no
        # instructions isn't code)
        from callboard import covreport
        folder = self.project({"app/src/main/java/ex/m/M.java": "", "other/ex/m/M.java": ""})
        path = self.report(folder, "jacoco.xml", '<report name="r"><package name="ex/m"><sourcefile name="M.java">'
                                                 '<line nr="2" mi="0" ci="3"/><line nr="3" mi="2" ci="0"/><line nr="4" mi="0" ci="0"/><line nr="5" mi="1" ci="1"/>'
                                                 '</sourcefile></package></report>')
        got = covreport.jacoco(path, folder)
        self.assertEqual(set(got), {"app/src/main/java/ex/m/M.java"} if "app/src/main/java/ex/m/M.java" in got else {"other/ex/m/M.java"})
        self.assertEqual(next(iter(got.values())), {"code": [2, 3, 5], "ran": [2, 5]})

    def test_rubys_own_coverage(self):
        from callboard import covreport
        folder = self.project({"src/m.x": ""})
        path = self.report(folder, "1.json", json.dumps({f"{folder}/src/m.x": [None, 1, 0, None, 2], "/usr/lib/ruby/x.rb": [1]}))
        self.assertEqual(covreport.lines_json(path, folder), self.WANT)

    def test_llvm_covs_export_as_swift_test_wrote_it_on_a_mac(self):
        # (swift test --enable-code-coverage's own export of a sample, on macOS with Swift 6.3: llvm-cov said 9 lines,
        # 5 of them run — a line inside a region that ran is code that ran, though a region of nothing begins on it)
        from callboard import covreport
        folder = self.project({"Sources/Sample/Sample.swift": ""})
        segs = [[1, 44, 1, True, True, False], [2, 8, 1, True, True, False], [2, 15, 1, True, False, False], [2, 16, 0, True, True, False], [4, 6, 1, True, True, False],
                [5, 17, 1, True, False, False], [6, 2, 0, False, False, False], [8, 28, 0, True, True, False], [10, 2, 0, False, False, False]]
        path = self.report(folder, "Sample.json", json.dumps({"data": [{"files": [{"filename": f"{folder}/Sources/Sample/Sample.swift", "segments": segs}]}]}))
        self.assertEqual(covreport.llvm_json(path, folder), {"Sources/Sample/Sample.swift": {"code": [1, 2, 3, 4, 5, 6, 8, 9, 10], "ran": [1, 2, 4, 5, 6]}})

    def test_xccovs_report_of_an_xcresult(self):
        # (xcrun xccov view --archive --json of an Xcode test run: by file, each line executable or not and its count;
        # the project's tests and what's outside it left out)
        from callboard import covreport
        folder = self.project({"Sources/Sample/Sample.swift": "", "Tests/SampleTests/SampleTests.swift": ""})
        sample = [{"executionCount": 2, "isExecutable": True, "line": 1}, {"executionCount": 2, "isExecutable": True, "line": 2},
                  {"executionCount": 0, "isExecutable": True, "line": 3}, {"executionCount": 2, "isExecutable": True, "line": 4},
                  {"executionCount": 2, "isExecutable": True, "line": 5}, {"executionCount": 2, "isExecutable": True, "line": 6},
                  {"isExecutable": False, "line": 7}, {"executionCount": 0, "isExecutable": True, "line": 8},
                  {"executionCount": 0, "isExecutable": True, "line": 9}, {"executionCount": 0, "isExecutable": True, "line": 10}]
        path = self.report(folder, "xccov.json", json.dumps({f"{folder}/Sources/Sample/Sample.swift": sample,
                                                              f"{folder}/Tests/SampleTests/SampleTests.swift": [{"executionCount": 1, "isExecutable": True, "line": 3}],
                                                              "/Applications/Xcode.app/x.swift": [{"executionCount": 1, "isExecutable": True, "line": 1}]}))
        want = {"Sources/Sample/Sample.swift": {"code": [1, 2, 3, 4, 5, 6, 8, 9, 10], "ran": [1, 2, 4, 5, 6]}}
        self.assertEqual(covreport.xccov_json(path, folder), want)
        self.assertEqual(covreport.read("xccov_json", [path], folder), want)

    def test_llvm_covs_export(self):
        # (a line is code where a region starts on it, or one that runs over it has a count; the largest count is its)
        from callboard import covreport
        folder = self.project({"src/m.x": ""})
        segs = [[2, 1, 1, True, True, False], [2, 20, 0, True, False, False], [3, 5, 0, True, True, False], [4, 1, 0, False, True, False], [5, 1, 4, True, True, False], [5, 9, 0, False, False, False]]   # (line 4: a region never compiled)
        path = self.report(folder, "export.json", json.dumps({"data": [{"files": [{"filename": f"{folder}/src/m.x", "segments": segs}]}]}))
        self.assertEqual(covreport.llvm_json(path, folder), self.WANT)

    def test_luacov(self):
        from callboard import covreport
        folder = self.project({"src/m.x": ""})
        rule = "=" * 78
        path = self.report(folder, "luacov.report.out", f"{rule}\nsrc/m.x\n{rule}\n   local M = {{}}\n 1 function M.add(a)\n****0   return a\n   end\n12 return M\n\n"
                                                        f"{rule}\nSummary\n{rule}\n\nFile  Hits Missed Coverage\n")
        self.assertEqual(covreport.luacov(path, folder), self.WANT)

    def test_devel_covers_statements(self):
        from callboard import covreport
        folder = self.project({"src/m.x": ""})
        text = f"{folder}/src/m.x\t2\t1\nsrc/m.x\t3\t0\nsrc/m.x\t5\t0\nsrc/m.x\t5\t1\n/usr/bin/prove\t2\t1\nt/a.t\t1\t1\n"
        self.assertEqual(covreport.tsv(text, folder), self.WANT)

    def test_several_reports_are_one(self):
        from callboard import covreport
        folder = self.project({"src/m.x": ""})
        a = self.report(folder, "a.info", "SF:src/m.x\nDA:2,0\nDA:3,0\nend_of_record\n")
        b = self.report(folder, "b.info", "SF:src/m.x\nDA:2,1\nDA:5,1\nend_of_record\n")
        self.assertEqual(covreport.read("lcov", [a, b, os.path.join(folder, "none.info")], folder), self.WANT)


class LanguageCoverageTests(unittest.TestCase):
    """Each language's functions (the units a fresh line needs a test to reach), what a language's tests saved, and what
    the block says of one its tests couldn't measure (callboard/coverage.py)."""

    SAMPLES = {   # (each language's file, and the functions in it: name and the line it starts on)
        "node": ("m.js", "function add(a, b) {\n  return a + b;\n}\nconst sub = (a, b) => {\n  return a - b;\n};\nclass K {\n  go(x) {\n    if (x) {\n      return 1;\n    }\n  }\n}\n",
                 [("add", 1), ("sub", 4), ("go", 8)]),
        "jvm": ("M.java", "public class M {\n    public static int add(int a, int b) {\n        if (a > b) {\n            return a;\n        }\n        return a + b;\n    }\n"
                          "    private String name() {\n        return foo(1);\n    }\n}\n", [("add", 2), ("name", 8)]),
        "dotnet": ("M.cs", "public static class M\n{\n    public static int Add(int a, int b)\n    {\n        if (a > b)\n        {\n            return a;\n        }\n        return a + b;\n    }\n"
                           "    private async Task<string> Name()\n    {\n        return await Foo(1);\n    }\n}\n", [("Add", 3), ("Name", 11)]),
        "ruby": ("m.rb", "module M\n  def self.add(a, b)\n    a + b\n  end\n\n  def valid?\n    true\n  end\nend\n", [("add", 2), ("valid?", 6)]),
        "php": ("M.php", "<?php\nclass M {\n    public static function add(int $a): int {\n        return $a;\n    }\n}\nfunction helper() {\n    return 1;\n}\n", [("add", 3), ("helper", 7)]),
        "rust": ("lib.rs", "pub fn add(a: i32) -> i32 {\n    if a > 1 {\n        return 0;\n    }\n    a\n}\n\nasync fn later() {}\n", [("add", 1), ("later", 8)]),
        "swift": ("M.swift", "struct M {\n    init(x: Int) {}\n    public static func add(_ a: Int) -> Int {\n        return a\n    }\n    mutating func go() {}\n}\n", [("init", 2), ("add", 3), ("go", 6)]),
        "c": ("m.c", "#include <x.h>\nstatic int add(int a, int b)\n{\n    if (a > b) {\n        return a;\n    }\n    return a + b;\n}\n\nint main(void)\n{\n    return add(1, 2);\n}\n",
              [("add", 2), ("main", 10)]),
        "perl": ("M.pm", "package M;\nsub add {\n    return $_[0] + $_[1];\n}\nsub never { 1 }\n1;\n", [("add", 2), ("never", 5)]),
        "lua": ("m.lua", "local M = {}\nfunction M.add(a, b)\n  return a + b\nend\nlocal sub = function(a, b)\n  return a - b\nend\nreturn M\n", [("M.add", 2), ("sub", 5)]),
        "shell": ("m.sh", "#!/bin/sh\nadd() {\n  echo $(($1 + $2))\n}\nfunction sub {\n  echo 1\n}\n", [("add", 2), ("sub", 5)]),
    }

    def test_each_languages_functions(self):
        from callboard import coverage, languages
        self.assertEqual(set(self.SAMPLES), set(languages.languages()) - {"python", "go"})   # (Python's and Go's: from their own syntax)
        for lang, (name, text, want) in self.SAMPLES.items():
            folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
            path = os.path.join(folder, name)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
            got = coverage.lang_units(lang, path, set(range(1, 100)))
            self.assertEqual([(u.name, u.line) for u in got], want, lang)
            self.assertTrue(all(u.lines for u in got), lang)

    def project(self) -> str:
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        for rel, text in {"lib/m.rb": "def add(a)\n  a\nend\n", "test/m_test.rb": "x\n", "vendor/v.rb": "x\n", "Rakefile": "x\n"}.items():
            os.makedirs(os.path.dirname(os.path.join(folder, rel)) or folder, exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        return folder

    def test_a_languages_code_is_its_files_not_its_tests(self):
        from callboard import coverage
        self.assertEqual(coverage.lang_files("ruby", self.project()), ["lib/m.rb"])

    def test_a_language_its_tests_couldnt_measure_is_said_and_the_rest_held(self):
        # (Ruby measured, Rust's tool not here: the block holds Ruby to its rules, and says Rust not measured, with why)
        from callboard import coverage
        folder = self.project()
        with open(os.path.join(folder, "lib.rs"), "w", encoding="utf-8") as fh:
            fh.write("fn a() {}\n")
        cache = os.path.join(folder, "cache")
        with mock.patch.object(coverage, "ROOT", folder), mock.patch.object(coverage, "PKG", os.path.join(folder, "src")), \
                mock.patch.object(coverage, "SAVED_LANG", os.path.join(cache, "coverage-{lang}.json")), \
                mock.patch("callboard.install.unit_found", return_value={"ruby": {}, "rust": {}}):
            self.assertIsNone(coverage.load()[0])   # (neither saved yet: not measured at all)
            coverage.save_lang("ruby", {"lib/m.rb": {"code": [1, 2], "ran": [1]}}, "passed", folder)
            coverage.save_lang("rust", None, "", folder, "cargo llvm-cov isn't installed")
            got, why = coverage.load()
            self.assertEqual((why, got and got["langs"], got and got["missing"]), ("", {"ruby": {"lib/m.rb": {"code": [1, 2], "ran": [1]}}}, {"rust": "Rust: cargo llvm-cov isn't installed"}))
            assert got is not None
            files = coverage.lang_measured("ruby", got["langs"]["ruby"], folder)
            self.assertEqual([(f.rel, f.code, f.ran, [u.name for u in f.units]) for f in files], [("lib/m.rb", {1, 2}, {1}, ["add"])])
            out = coverage.not_measured(got["missing"], "warn")
            self.assertEqual(([f.message for f in out.findings or []], out.facts), (["Rust: cargo llvm-cov isn't installed"], ["1 language not measured: Rust"]))
            with open(os.path.join(folder, "lib/m.rb"), "a", encoding="utf-8") as fh:   # (the code changed since: measured again)
                fh.write("# more\n")
            self.assertIsNone(coverage.load()[0])

    def test_the_ruby_hook_writes_each_processs_lines(self):
        import shutil
        import subprocess
        if not shutil.which("ruby"):
            self.skipTest(needs(command="ruby"))
        from callboard import covreport
        folder = self.project()
        out = os.path.join(folder, "cov")
        os.makedirs(out)
        hook = os.path.join(DEVLIB, "hooks", "coverage.rb")
        got = subprocess.run(["ruby", f"-r{hook}", "-I", "lib", "-e", "require 'm'; add(1)"], cwd=folder, env={**os.environ, "CALLBOARD_RUBY_COVERAGE": out},
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(covreport.read("lines_json", [os.path.join(out, f) for f in os.listdir(out)], folder), {"lib/m.rb": {"code": [1, 2], "ran": [1, 2]}})


class LanguageLintTests(unittest.TestCase):
    """Each language's linter in Code Validation (callboard/typecheck.py): one for every language callboard runs tests for
    (callboard/languages.toml's validation), each a toggle of [types] on where that language's tests are set up, run through
    checks.command (a toolchain's own, or at its pin), what it says read as findings, and a run it couldn't make said."""

    OTHERS = {"python", "go", "node", "shell"}   # (their checks: Python Validation's own tools, go vet, DHTML, Build Validation)

    def test_every_language_has_its_linter_on_with_its_tests(self):
        from callboard import catalog, checks, install, languages, typecheck
        named = {t: lang for lang, e in languages.languages().items() if lang not in self.OTHERS for t in e["validation"]}
        self.assertEqual(set(named), {k for k, *_ in typecheck.LANG_LINTERS})
        self.assertEqual(set(named), {o for linted in install.LINTED.values() for *_, o in linted})
        for tool, lang in named.items():
            s = checks.SCHEMA.settings[tool]
            self.assertEqual((s.kind, s.tool, s.lang), ("toggle", "typecheck", "swiftcode" if lang == "swift" else lang), tool)   # (Swift's: wherever there's Swift)
            self.assertTrue(tool in checks.TOOLCHAIN or tool in checks.tools(), f"{tool}: a toolchain's own, or pinned")
            self.assertIn(tool, catalog.catalog()["types"]["tools"], tool)
            self.assertIn(tool, [t for ts in catalog.APPLIES["types"].values() for t in ts], tool)
            self.assertIn(tool, [x[3] for x in install.LINTED[lang]], tool)

    def test_swift_format_is_on_for_an_xcode_project_too(self):
        # (Pentoniq's shape: an Xcode project, no Package.swift and no tests: swift-format reads its Swift all the same)
        from callboard import checks, install, policy
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        files = ["App/App.xcodeproj/project.pbxproj", "App/App/ContentView.swift"]
        for rel in files:
            os.makedirs(os.path.dirname(os.path.join(folder, rel)), exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write("import SwiftUI\n")
        self.assertTrue(install.test_languages(folder, files)["swiftcode"])
        policy._LANGS[folder] = install.test_languages(folder, files)
        self.assertTrue(policy.toggle_default(checks.SCHEMA.settings["swiftformat"], folder))
        types = {t["option"]: t for t in install.evidence(folder, files).get("types", [])}
        self.assertEqual((types["swiftformat"]["what"], types["swiftformat"]["from"]), ("Swift", "1 .swift file"))

    def test_swift_test_without_xcode_is_given_what_it_needs(self):
        # (a Mac with only the Command Line Tools: Swift Testing found and linked, built for a macOS its macros run on —
        # unless the package names its own; with Xcode, or off a Mac, nothing added)
        from callboard import unittests
        with mock.patch.object(unittests.sys, "platform", "darwin"):
            got = unittests.swift_without_xcode(unittests.CLT, "let p = Package(name: \"S\")\n")
            fw = unittests.CLT + "/Library/Developer/Frameworks"
            self.assertEqual(got[:12], ["-Xswiftc", "-F", "-Xswiftc", fw, "-Xlinker", "-rpath", "-Xlinker", fw, "-Xlinker", "-rpath", "-Xlinker", unittests.CLT + "/Library/Developer/usr/lib"])
            self.assertRegex(" ".join(got[12:]), r"^-Xswiftc -target -Xswiftc (arm64|x86_64)-apple-macosx14\.0$")
            self.assertEqual(len(unittests.swift_without_xcode(unittests.CLT, "platforms: [.macOS(.v15)]\n")), 12)
            self.assertEqual(unittests.swift_without_xcode("/Applications/Xcode.app/Contents/Developer", ""), [])
        with mock.patch.object(unittests.sys, "platform", "linux"):
            self.assertEqual(unittests.swift_without_xcode(unittests.CLT, ""), [])

    def test_an_xcode_project_with_a_unit_test_target_has_swift_tests(self):
        # (no Package.swift: an .xcodeproj whose project has a unit-test bundle is Xcode's tests; one without, as
        # Pentoniq's, has none)
        from callboard import install
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        files = ["App/App.xcodeproj/project.pbxproj", "App/App/ContentView.swift"]
        for rel, text in {files[0]: "productType = \"com.apple.product-type.application\";\n", files[1]: "import SwiftUI\n"}.items():
            os.makedirs(os.path.dirname(os.path.join(folder, rel)), exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        self.assertNotIn("swift", install.unit_found(folder, files))
        with open(os.path.join(folder, files[0]), "a", encoding="utf-8") as fh:
            fh.write("productType = \"com.apple.product-type.bundle.unit-test\";\n")
        self.assertEqual(install.unit_found(folder, files)["swift"], {"what": "Swift", "from": "App.xcodeproj · Xcode's tests", "needs": "xcodebuild"})

    def test_xcodes_tests_are_counted_from_the_xcresult(self):
        # (xcodebuild test on the scheme named as the project, its .xcresult read by xcresulttool: each Test Case one
        # test, a failure told with its message and where; and a scheme with no tests said so, not failed)
        from callboard import unittests
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        files = ["App.xcodeproj/project.pbxproj", "Sources/App.swift"]
        for rel in files:
            os.makedirs(os.path.dirname(os.path.join(folder, rel)), exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write("com.apple.product-type.bundle.unit-test\n")
        tree = {"testNodes": [{"nodeType": "Test Plan", "name": "App", "children": [{"nodeType": "Unit test bundle", "name": "AppTests", "children": [
            {"nodeType": "Test Suite", "name": "AppTests", "children": [
                {"nodeType": "Test Case", "name": "testAdds()", "result": "Passed", "durationInSeconds": 0.01},
                {"nodeType": "Test Case", "name": "testBreaks()", "result": "Failed", "durationInSeconds": 0.02, "children": [
                    {"nodeType": "Failure Message", "name": "XCTAssertEqual failed: (\"3\") is not equal to (\"4\")",
                     "sourceLocation": {"filePath": f"{folder}/Tests/AppTests.swift", "lineNumber": 9}}]}]}]}]}]}
        with mock.patch.object(unittests, "ROOT", folder):
            self.assertEqual(unittests.xcresult(tree), [("AppTests.AppTests.testAdds()", "passed", ""),
                                                        ("AppTests.AppTests.testBreaks()", "failed", 'Tests/AppTests.swift:9: XCTAssertEqual failed: ("3") is not equal to ("4")')])
        self.assertEqual(unittests.xcresult({"testNodes": [{"nodeType": "Unit test bundle", "name": "B", "children": [
            {"nodeType": "Test Case", "name": "s()", "result": "Skipped"}, {"nodeType": "Test Case", "name": "e()", "result": "Expected Failure"}]}]}),
            [("B.s()", "skipped", ""), ("B.e()", "passed", "")])
        seen: list[list[str]] = []

        def run(cmd, **kw):
            seen.append(cmd)
            if cmd[:2] == ["xcodebuild", "-list"]:
                return subprocess.CompletedProcess(cmd, 0, 'note: junk first\n{"project": {"name": "App", "schemes": ["Other", "App"]}}', "")
            return subprocess.CompletedProcess(cmd, 0, json.dumps(tree), "")

        def stream(t, label, cmd, on_line=None, cwd="", env=None):
            seen.append(cmd)
            os.makedirs(cmd[cmd.index("-resultBundlePath") + 1])
            return 65, "** TEST FAILED **\n"

        t = unittests.Tally()
        with mock.patch.object(unittests, "ROOT", folder), mock.patch.object(unittests.subprocess, "run", run), mock.patch.object(unittests, "stream", stream), \
                mock.patch.object(unittests, "xcode_env", lambda: {}), mock.patch.object(unittests.install, "tracked", lambda root: files):
            unittests.run_swift(t)
        test = next(c for c in seen if c[:2] == ["xcodebuild", "test"])
        self.assertEqual(test[2:6], ["-project", "App.xcodeproj", "-scheme", "App"])
        self.assertIn("CODE_SIGNING_ALLOWED=NO", test)
        self.assertEqual((t.progress.total if t.progress else 0, t.failed, t.skipped), (2, 1, 0))
        self.assertEqual(t.failures, [{"test": "AppTests.AppTests.testBreaks()", "text": 'Tests/AppTests.swift:9: XCTAssertEqual failed: ("3") is not equal to ("4")'}])
        self.assertEqual(t.ran, ["xcodebuild test · App"])

        t = unittests.Tally()
        with mock.patch.object(unittests, "ROOT", folder), mock.patch.object(unittests.subprocess, "run", run), \
                mock.patch.object(unittests, "stream", lambda *a, **k: (66, "xcodebuild: error: Scheme App is not currently configured for the test action.\n")), \
                mock.patch.object(unittests, "xcode_env", lambda: {}), mock.patch.object(unittests.install, "tracked", lambda root: files):
            unittests.run_swift(t)
        self.assertEqual((t.failed, t.skipped, t.skips), (0, 1, [{"test": "xcodebuild test · App", "why": "no tests in scheme App"}]))

    def test_xcode_is_found_for_xcodebuild_only_on_a_mac_with_the_command_line_tools(self):
        from callboard import unittests
        with mock.patch.object(unittests.sys, "platform", "linux"):
            self.assertEqual(unittests.xcode_env(), {})
            self.assertEqual(unittests.xcode_env(unittests.CLT), {})
        with mock.patch.object(unittests.sys, "platform", "darwin"), mock.patch.object(unittests.os.path, "isdir", lambda p: p == unittests.XCODE):
            self.assertEqual(unittests.xcode_env(unittests.CLT), {"DEVELOPER_DIR": "/Applications/Xcode.app/Contents/Developer"})
            self.assertEqual(unittests.xcode_env("/Applications/Xcode.app/Contents/Developer"), {})

    def test_a_project_with_rust_tests_has_clippy_on_and_says_so(self):
        from callboard import install, policy
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        for rel, text in {"Cargo.toml": "[package]\nname = \"m\"\n", "src/lib.rs": "pub fn a() {}\n#[cfg(test)]\nmod tests { #[test] fn t() {} }\n"}.items():
            os.makedirs(os.path.dirname(os.path.join(folder, rel)) or folder, exist_ok=True)
            with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        from callboard import checks
        policy._LANGS.pop(folder, None)
        self.assertTrue(policy.toggle_default(checks.SCHEMA.settings["clippy"], folder))
        self.assertFalse(policy.toggle_default(checks.SCHEMA.settings["rubocop"], folder))
        types = {t["option"]: t for t in install.evidence(folder, ["Cargo.toml", "src/lib.rs"]).get("types", [])}   # (what callboard init says it found)
        self.assertEqual((types["clippy"]["what"], types["clippy"]["from"], types["clippy"]["needs"]), ("Rust", "1 .rs file", "cargo"))

    def test_each_linters_output_read_as_findings(self):
        from callboard import typecheck
        folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))

        def said(found):
            return [(f.tool, f.path, f.line, f.col, f.severity, f.message, f.code) for f in found]
        with mock.patch.object(typecheck, "ROOT", folder):
            clippy = "\n".join(json.dumps(d) for d in [
                {"reason": "compiler-message", "message": {"level": "warning", "message": "unused variable: `x`", "code": {"code": "unused_variables"},
                                                           "spans": [{"file_name": "src/lib.rs", "line_start": 20, "column_start": 41, "is_primary": True}]}},
                {"reason": "compiler-message", "message": {"level": "warning", "message": "unused variable: `x`", "code": {"code": "unused_variables"},   # (the test target's: the same, once)
                                                           "spans": [{"file_name": "src/lib.rs", "line_start": 20, "column_start": 41, "is_primary": True}]}},
                {"reason": "compiler-message", "message": {"level": "warning", "message": "a dependency's", "code": None,
                                                           "spans": [{"file_name": "/elsewhere/.cargo/registry/x.rs", "line_start": 1, "column_start": 1, "is_primary": True}]}},
                {"reason": "compiler-message", "message": {"level": "note", "message": "a note", "spans": []}},
                {"reason": "build-finished", "success": True}]) + "\nnot json\n"
            self.assertEqual(said(typecheck.clippy_findings(clippy)), [("Clippy", "src/lib.rs", 20, 41, "warning", "unused variable: `x`", "unused_variables")])
            dotnet = (f"{folder}/M/Calc.cs(4,2): error WHITESPACE: Fix whitespace formatting. [{folder}/M/M.csproj]\n"
                      f"{folder}/M/Calc.cs(9,13): warning CA1822: Member 'Go' does not access instance data [{folder}/M/M.csproj]\n")
            self.assertEqual(said(typecheck.dotnetformat_findings(dotnet)), [("dotnet format", "M/Calc.cs", 4, 2, "warning", "Fix whitespace formatting.", "WHITESPACE"),
                                                                            ("dotnet format", "M/Calc.cs", 9, 13, "warning", "Member 'Go' does not access instance data", "CA1822")])
            php = 'PHP Parse error:  syntax error, unexpected token "{" in bad.php on line 2\nErrors parsing bad.php\nNo syntax errors detected in ok.php\n'
            self.assertEqual(said(typecheck.phplint_findings(php + php)), [("php -l", "bad.php", 2, 1, "error", 'syntax error, unexpected token "{"', "Parseerror")])
            perl = '"my" variable $x masks earlier declaration in same scope at bad.pl line 3.\nsyntax error at bad.pl line 4, near "(;"\nbad.pl had compilation errors.\n'
            self.assertEqual(said(typecheck.perlwarn_findings(perl)), [("perl -cw", "bad.pl", 3, 1, "warning", '"my" variable $x masks earlier declaration in same scope', ""),
                                                                      ("perl -cw", "bad.pl", 4, 1, "error", "syntax error", "")])
            swift = "Sources/M/M.swift:3:5: warning: [Indentation] replace leading whitespace with 4 spaces\n"
            self.assertEqual(said(typecheck.line_findings("swift-format", swift)), [("swift-format", "Sources/M/M.swift", 3, 5, "warning", "replace leading whitespace with 4 spaces", "Indentation")])
            tidy = (f"{folder}/bad.c:5:5: warning: Undefined or garbage value returned to caller [clang-analyzer-core.uninitialized.UndefReturn]\n    5 |     return x;\n"
                    f"{folder}/bad.c:3:5: note: 'x' declared without an initial value\n/usr/include/stdio.h:1:1: warning: a system header's [x]\n")
            self.assertEqual(said(typecheck.line_findings("clang-tidy", tidy)), [("clang-tidy", "bad.c", 5, 5, "warning", "Undefined or garbage value returned to caller", "clang-analyzer-core.uninitialized.UndefReturn")])
            kt = "src/main/kotlin/M.kt:3:9: Newline expected after opening parenthesis (standard:function-signature)\n17:23:27.889 [main] WARN x -- Lint has found errors\n"
            self.assertEqual(said(typecheck.line_findings("ktlint", kt)), [("ktlint", "src/main/kotlin/M.kt", 3, 9, "warning", "Newline expected after opening parenthesis", "standard:function-signature")])
            rubocop = {"files": [{"path": "lib/m.rb", "offenses": [{"severity": "convention", "message": "Missing frozen string literal comment.", "cop_name": "Style/FrozenStringLiteralComment",
                                                                    "correctable": True, "location": {"start_line": 1, "start_column": 1}},
                                                                   {"severity": "warning", "message": "Useless assignment to variable - `x`.", "cop_name": "Lint/UselessAssignment",
                                                                    "correctable": False, "location": {"start_line": 2, "start_column": 3}}]}]}
            got = typecheck.rubocop_findings(rubocop)
            self.assertEqual(said(got), [("RuboCop", "lib/m.rb", 1, 1, "warning", "Missing frozen string literal comment.", "Style/FrozenStringLiteralComment"),
                                         ("RuboCop", "lib/m.rb", 2, 3, "warning", "Useless assignment to variable - `x`.", "Lint/UselessAssignment")])
            self.assertEqual([f.fixable for f in got], [True, False])
            lua = "bad.lua:2:9: (W211) unused variable 'x'\nbad.lua:5:1: (E011) expected expression near 'end'\n\nTotal: 2 warnings / 0 errors in 1 file\n"
            self.assertEqual(said(typecheck.luacheck_findings(lua)), [("luacheck", "bad.lua", 2, 9, "warning", "unused variable 'x'", "W211"),
                                                                     ("luacheck", "bad.lua", 5, 1, "error", "expected expression near 'end'", "E011")])
            pmd = {"files": [{"filename": f"{folder}/src/main/java/Bad.java", "violations": [{"beginline": 6, "begincolumn": 9, "description": "Empty if statement", "rule": "EmptyControlStatement", "priority": 3},
                                                                                             {"beginline": 1, "begincolumn": 1, "description": "a big one", "rule": "X", "priority": 1}]}],
                   "processingErrors": [{"filename": f"{folder}/src/main/java/Broken.java", "message": "ParseException: bad\n at …"}]}
            self.assertEqual(said(typecheck.pmd_findings(pmd)), [("PMD", "src/main/java/Bad.java", 6, 9, "warning", "Empty if statement", "EmptyControlStatement"),
                                                                ("PMD", "src/main/java/Bad.java", 1, 1, "error", "a big one", "X"),
                                                                ("PMD", "src/main/java/Broken.java", 1, 1, "error", "ParseException: bad", "")])

    def test_a_toolchains_linter_not_installed_is_said_never_a_pass(self):
        from callboard import checks, typecheck
        for key, name, run, _ in typecheck.LANG_LINTERS:
            if key not in checks.TOOLCHAIN:
                continue
            with self.subTest(tool=key), mock.patch.object(shutil, "which", lambda n: None):
                got = run()
                self.assertIsNone(got.findings)
                self.assertEqual(got.why, f"{name} needs {checks.TOOLCHAIN[key]['requires']}, which isn't installed")
                self.assertEqual(checks.tool_key(name), key)

    def test_a_linter_that_couldnt_run_is_said(self):
        from callboard import checks, typecheck
        broke = subprocess.CompletedProcess([], 101, "", "error: could not find `Cargo.toml`\n")
        with mock.patch.object(checks, "command", lambda k, *a: (["cargo", "clippy"], "")), mock.patch.object(checks, "version", lambda k: "1"), \
                mock.patch.object(checks, "call", lambda *a, **k: broke):
            self.assertEqual(typecheck.clippy().why, "cargo clippy didn't run: error: could not find `Cargo.toml`")

    def test_each_way_of_fetching_a_linter(self):
        # (gem: its own GEM_HOME; luarocks: a tree of its own, in place, whole only once it's marked; a build tool's jars:
        # a classpath, fetched again where they've gone; pip's entry point: called, as there's no python -m)
        from callboard import checks
        cache = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        calls = []

        def ran(cmd, **kw):
            calls.append(cmd)
            if os.path.basename(cmd[0]) == "gem":   # (the Ruby's own gem, wherever it is: checks.gem_command)
                os.makedirs(os.path.join(cmd[cmd.index("--bindir") + 1]), exist_ok=True)
                open(os.path.join(cmd[cmd.index("--bindir") + 1], "rubocop"), "w").close()
            if "build-classpath" in " ".join(cmd):
                jar = os.path.join(cache, "a.jar")
                open(jar, "w").close()
                with open(next(c for c in cmd if c.startswith("-Dmdep.outputFile=")).split("=", 1)[1], "w") as fh:
                    fh.write(jar)
            return subprocess.CompletedProcess(cmd, 0, "", "")
        with mock.patch.object(checks, "CACHE", cache), mock.patch.object(checks.subprocess, "run", ran), \
                mock.patch.object(shutil, "which", lambda n: "/bin/" + n):
            cmd, why = checks.command("rubocop")
            folder = os.path.join(cache, f"rubocop-{checks.tools()['rubocop']['version']}")
            self.assertEqual((cmd, why), (["env", f"GEM_HOME={folder}", f"GEM_PATH={folder}", os.path.join(folder, "bin", "rubocop")], ""))
            self.assertTrue(checks.fetched("rubocop", checks.tools()["rubocop"], cache))
            cmd, why = checks.command("luacheck")
            tree = os.path.join(cache, f"luacheck-{checks.tools()['luacheck']['version']}")
            self.assertEqual((cmd, why), ([os.path.join(tree, "bin", "luacheck")], ""))
            self.assertEqual(calls[-1], ["luarocks", "--tree", tree, "install", "luacheck", checks.tools()["luacheck"]["version"]])
            self.assertTrue(checks.fetched("luacheck", checks.tools()["luacheck"], cache))
            cmd, why = checks.command("pmd")
            self.assertEqual((cmd, why), (["java", "-cp", os.path.join(cache, "a.jar"), "net.sourceforge.pmd.cli.PmdCli"], ""))
            self.assertIn("org.apache.maven.plugins:maven-dependency-plugin:3.8.1:build-classpath", calls[-1])
            n = len(calls)
            self.assertEqual((checks.command("pmd")[0] or [""])[-1], "net.sourceforge.pmd.cli.PmdCli")
            self.assertEqual(len(calls), n)   # (its classpath kept: not fetched again)
            os.remove(os.path.join(cache, "a.jar"))
            checks.command("pmd")
            self.assertEqual(len(calls), n + 1)   # (its jars gone from the build tool's cache: fetched again)
            self.assertEqual(checks.command("jacoco"), (None, "JaCoCo is put on by the project's own build tool (Maven or Gradle), not run alone"))
        tool = checks.tools()["clangtidy"]
        venv, exe = checks._venv("clangtidy", tool, cache)
        os.makedirs(os.path.dirname(exe))
        open(exe, "w").close()
        with mock.patch.object(checks, "CACHE", cache):
            self.assertEqual(checks.command("clangtidy"), ([exe, "-c", "import sys; from clang_tidy import clang_tidy; sys.exit(clang_tidy())"], ""))

    def test_each_linter_on_a_project_of_its_language(self):
        """Each linter run for real where its toolchain is here (and a pinned one's fetched: callboard setup), on a file
        with a finding of its kind: what it says is a finding at that line."""
        from callboard import checks, home, typecheck
        bad = {"clippy": ({"Cargo.toml": '[package]\nname = "m"\nversion = "0.1.0"\nedition = "2021"\n', "src/lib.rs": "pub fn f(v: &Vec<i32>) -> usize {\n    v.len()\n}\n"}, "src/lib.rs", 1),
               "phplint": ({"bad.php": "<?php\nfunction f( {\n"}, "bad.php", 2),
               "perlwarn": ({"bad.pl": "use strict;\nmy $x = 1;\nmy $x = 2;\n"}, "bad.pl", 3),
               "luacheck": ({"bad.lua": "local function f(a)\n  local x = 1\n  return a\nend\nreturn f\n"}, "bad.lua", 2),
               "clangtidy": ({"bad.c": "int f(void) {\n    int x;\n    return x;\n}\n"}, "bad.c", 3),
               "rubocop": ({"bad.rb": "# frozen_string_literal: true\n\ndef f(arg)\n  x = 1\n  arg\nend\n"}, "bad.rb", 4),
               "ktlint": ({"M.kt": "fun f( a: Int ) = a\n"}, "M.kt", 1),
               "pmd": ({"Bad.java": "public class Bad {\n    public int f(int a) {\n        if (a == 1) {\n        }\n        return a;\n    }\n}\n"}, "Bad.java", 3),
               "dotnetformat": ({"m.csproj": '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>\n',
                                 "M.cs": "public static class M {   public static int A() { return 1; } }\n"}, "M.cs", 1),
               "swiftformat": ({"M.swift": "func f() {\n      return\n}\n"}, "M.swift", 2)}   # (over-indented: swift-format's default is 2 spaces)
        cache = os.path.join(home.cache(TMP, own=False), "tools")
        for key, _name, run, _ in typecheck.LANG_LINTERS:
            with self.subTest(tool=key):
                if key in checks.TOOLCHAIN:
                    needs(command=checks.TOOLCHAIN[key]["requires"])()
                else:
                    needs(tool=key, cache=cache)()
                files, path, line = bad[key]
                folder = os.path.realpath(tempfile.mkdtemp(dir=TMP))
                for rel, text in files.items():
                    os.makedirs(os.path.dirname(os.path.join(folder, rel)) or folder, exist_ok=True)
                    with open(os.path.join(folder, rel), "w", encoding="utf-8") as fh:
                        fh.write(text)
                with mock.patch.object(typecheck, "ROOT", folder), mock.patch.object(checks, "ROOT", folder), mock.patch.object(checks, "CACHE", cache):
                    got = run()
                self.assertIsNotNone(got.findings, got.why)
                self.assertIn((path, line), [(f.path, f.line) for f in got.findings or []], [checks.say(f) for f in got.findings or []])


if __name__ == "__main__":
    unittest.main()
