"""The computer's workers, shared by the runs of tests under way on it.

A run of several workers (callboard/unittests.py) asks for as many as its project names; alone on the computer it has
them all. With other runs under way (another project's board, a second terminal) each has its share of what the computer
gives at once (``most``: two a CPU core), never more than it asked for and never fewer than one — so three boards
at once are sixteen workers between them on eight cores, not forty-eight and their checks besides. A run's share is
worked out again as the others start and end: it grows as they finish.

A run's part is kept for it, and what it isn't using of it (its queue down to one long test) the others may use
until it has tests for them again (``allowed``). Every tool that works with several at once is a run here: the tests'
workers (callboard/unittests.py), a check tool's checks (callboard/checks.py's run: ``Places``), and the Previews'
image build and the tests in its containers (callboard/previewsimage.py: ``Lender``, a place kept here for a run that
can't see the others) — one pool of workers for all of them. Which runs are
under way is callboard/unittests.py's to keep (``Among``: a file a run, locked while it lives).
"""

import math
import os
import re
import sys
import threading
import time
from collections.abc import Sequence
from typing import Self

try:
    import fcntl
except ImportError:   # (Windows: no flock; every run has what it asked for — Among)
    fcntl = None

SHARE = "share"   # the file in a run's queue folder that tells its workers how many of them work now (testfeed.Queue.has reads it)


PER_CORE = 2      # the workers the computer gives at once, a CPU core: measured on an 8-core Mac, where three a core left it loaded several times over (the tests compute, and each starts programs of its own) and two finished sooner — set another for a computer in the file MOST
MOST = "most"     # the file among the runs under way (``folder``) that says how many workers the computer gives, where the user set it


def most(where: str = "") -> int:
    """The workers the computer gives at once, between every run: what the user set for this computer (a number in
    the file ``MOST`` of ``where``, the folder its runs under way are kept in — one number for every project, to try
    how many it does best with), else PER_CORE a CPU core."""
    if where:
        try:
            with open(os.path.join(where, MOST), encoding="utf-8") as fh:
                set_ = int(fh.read().strip())
            if 1 <= set_ <= 1024:
                return set_
        except (OSError, ValueError):
            pass
    return PER_CORE * (os.cpu_count() or 1)


PER_TOOL = 1.5    # the workers one tool has at most where nothing names how many, a CPU core: 12 of an 8-core computer's 16, so a tool alone leaves room for the board's others


def each(where: str = "") -> int:
    """The most workers one tool asks for where nothing names how many (PER_TOOL a core), never more than the
    computer gives at once (``most``): what a check tool's checks run in, and the tests' ``workers = "auto"``."""
    return max(1, min(int(PER_TOOL * (os.cpu_count() or 1)), most(where)))


def per_tool(cores: int) -> int:
    """The most workers one tool has on ``cores`` CPU cores (PER_TOOL a core, a part of one counted as one), never fewer
    than one: what a run on fewer cores than the computer's (Docker's VM's) can use."""
    return max(1, math.ceil(PER_TOOL * cores))


def pages(asked: int) -> int:
    """How many pages a browser draws at once for a run of ``asked`` workers: as many, but never more than the CPU
    cores this process may use (``os.process_cpu_count``), never fewer than one. A page check's waiting is a browser's
    drawing, and every page is several of its processes at work: past a page a core they starve each other (a 4-core
    Docker VM's twelve at once spent most of their time waiting for the CPU, and pages that load in seconds timed out
    at 30) — what the page checks (callboard/unittests.py's PAGES_AT_ONCE) and the accessibility check (webcheck's
    job "workers") are told."""
    return max(1, min(asked, os.process_cpu_count() or 1))


LAST = 3          # the priority of a run that names none: after the tests' (1) and the previews' (2)
PRIORITY = {"tests": 1, "previews": 2}   # each kind of integration's priority, where its own settings name none ([integrations.<id>] priority)
PRIORITY_VAR, LEAST_VAR = "CALLBOARD_PRIORITY", "CALLBOARD_MIN_WORKERS"   # (what callboard's board tells each integration's command: callboard/plan.py)
TASK_VAR = "CALLBOARD_TASK"   # (the task a run is part of, where one process's isn't: its runs share one least — ``Among``)


def shares(asked: list[int], most: int, priority: Sequence[int] | None = None, least: Sequence[int] | None = None) -> list[int]:
    """What each run has of ``most`` workers, given what each asked for (in the order they started). First each its
    least (``least``: one, where none is given; never more than it asked for), so every run gets on. Then what's left
    goes by priority (``priority``: 1 first; the same for all where none is given): to the runs of the first priority
    all they asked for, an even part each where there isn't enough, then to those of the next, and so on down — so the
    tests' workers are found before a check's, and a check has its least while they run. Among runs of one priority,
    what one doesn't need of its part is dealt to those that asked for more, the first to start first."""
    priority = list(priority) if priority is not None else [LAST] * len(asked)
    least = list(least) if least is not None else [1] * len(asked)
    got = [max(1, min(low, a)) for low, a in zip(least, asked, strict=True)]
    left = most - sum(got)
    for p in sorted(set(priority)):
        while left > 0:
            wanting = [i for i, a in enumerate(asked) if priority[i] == p and got[i] < a]
            if not wanting:
                break
            each = max(1, left // len(wanting))
            for i in wanting:
                give = min(each, asked[i] - got[i], left)
                got[i] += give
                left -= give
                if left <= 0:
                    break
    return got


def allowed(runs: Sequence[tuple[int, int | None]], mine: int, most: int, priority: Sequence[int] | None = None, least: Sequence[int] | None = None,
            wanted: Sequence[int | None] | None = None) -> int:
    """How many of its workers run ``mine`` may have at work now. ``runs``: every run under way, the first to start
    first — the workers each asked for, and how many of them are at work (None: not said yet). Its own part of
    ``most`` (``shares``: kept for it whatever the others do), and with it what the other runs aren't using of theirs
    (a run down to its last long test, one whose workers wait on something else): that goes first to the runs of a
    higher priority that are using all their part and asked for more, then between those of its own priority that are
    — so the computer's workers are at work wherever there are tests to run, the first priority's first, and given
    back as soon as their own run has work for them. Never more than it asked for; and never more than the computer
    has free of the others' workers at work now (one that started alone, with every worker on a long test, is over its
    part until each of them is done: the part of this run it's still using isn't this run's to start on yet) — save
    what a run of a lower priority has at work over its own part: that was only lent it, and a run before it on the line
    has it back at once (the tests, the previews' containers still on what they took while the tests had none to run:
    they give way as each is done with it, and are never what the tests wait for) — but always its least, so it gets on. ``wanted``: how many of its workers each run would have at work if it might
    (those at work, and those waiting for room; None: as many as are at work) — only the part a run doesn't want is
    another's to use, so one held under its part for a moment isn't taken for one that needs no more."""
    asked = [a for a, _ in runs]
    priority = list(priority) if priority is not None else [LAST] * len(runs)
    part = shares(asked, most, priority, least)
    wants = [None if busy is None else max(busy, (wanted[j] if wanted is not None else None) or 0) for j, (_, busy) in enumerate(runs)]
    spare = sum(max(0, part[j] - w) for j, w in enumerate(wants) if j != mine and w is not None)
    hungry = [j for j, w in enumerate(wants) if j != mine and w is not None and w >= part[j] and asked[j] > part[j]]
    before = sum(asked[j] - part[j] for j in hungry if priority[j] < priority[mine])
    peers = sum(1 for j in hungry if priority[j] == priority[mine])
    may = min(asked[mine], part[mine] + max(0, spare - before) // (peers + 1))
    # (what the others are really using — one that hasn't said: its part — leaves this much of the computer's; one of a
    # lower priority counted at no more than its part, what it has over that this run's to take back)
    free = most - sum(part[j] if busy is None else min(busy, part[j]) if priority[j] > priority[mine] else busy for j, (_, busy) in enumerate(runs) if j != mine)
    low = max(1, min((list(least) if least is not None else [1] * len(runs))[mine], asked[mine]))
    return max(low, min(may, free))


YOUNG = 5   # how long a run's file is taken as a living run's without asking its lock (seconds): the moment it's made in


# (the folder of runs a suite's tests are among: callboard/unittests.py's, of its own — ``folder``. Not named CALLBOARD_…:
# a suite takes every CALLBOARD_ setting out of its own environment as it starts, so callboard's board feeds nothing from
# inside a test — callboard's own does — and this one, taken with them, had the tools its tests start back among the
# computer's runs)
APART_VAR = "CB_RUNS_APART"


def folder() -> str:
    """Where the runs under way are kept: one folder for every project of the user's, whatever cache each names
    ($CALLBOARD_CACHE's own where that's set: a run kept apart, as its cache is). Else, in a suite's tests (APART_VAR,
    which callboard/unittests.py sets for its workers), a folder of the run's own: a tool a test runs (a check tool's
    checks, a run of tests inside a test) is that test's work, one of the run's workers already — among the
    computer's runs it was one more, its least taken off the top and its part of what's left besides, and a board
    alone on the computer had its tests down to 2 of their 12 workers while the tests' own tools took the rest."""
    named = os.environ.get("CALLBOARD_CACHE", "")
    if named:
        return os.path.join(named, "runs")
    apart = os.environ.get(APART_VAR, "")
    if apart:
        return apart
    return os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "callboard-runs")


class Among:
    """A run of ``asked`` workers under way: among the computer's runs while it lives (``share``: the workers it has
    now — the sum above), out of them once closed or its process ended. Each run is a file in one folder
    of the user's (``folder``), locked while its run lives (flock: the system lets go of it when the process ends,
    however it ends), so a run that was killed counts for nothing."""

    def __init__(self, asked: int, where: str | None = None, limit: int | None = None, priority: int = LAST, least: int = 1, floor: int = 1) -> None:
        """Among the runs in ``where`` (``folder()`` when not given), asking for ``asked`` workers of ``limit``
        (``most()``); alone, and with all it asked for, where the folder can't be written or there's no flock.
        ``priority`` and ``least``: where callboard's board didn't tell this command its own (PRIORITY_VAR, LEAST_VAR:
        its integration's, callboard/plan.py) — a tool run by hand; ``floor``: the least it has whatever it's told (the
        page checks' pages: ``Borrowed``). Its task: the one its board named (TASK_VAR), else its process — the
        runs one task keeps at once (the Previews' image build and its containers) share the task's least (``ranks``)."""
        self.asked, self.where, self.limit = max(1, asked), where or folder(), limit
        self.priority, self.least = _told(PRIORITY_VAR, priority), max(1, floor, _told(LEAST_VAR, least))
        self.task = re.sub(r"[^A-Za-z0-9_-]", "", os.environ.get(TASK_VAR, "")) or str(os.getpid())
        self.path, self.fd = "", -1
        self.wanted: dict[str, int | None] = {}   # (each run's workers wanted, as its file last said: ``others`` reads them)
        if fcntl is None:
            return
        try:
            os.makedirs(self.where, exist_ok=True)
            # (its name: when it started, then one no other run has — the first to start dealt to first)
            self.path = os.path.join(self.where, f"{_now():020d}-{os.urandom(8).hex()}.{self.task}.{self.priority}.{self.least}.{self.asked}")
            self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.close()

    def tell(self, busy: int, wanted: int | None = None) -> None:
        """How many of its workers are at work now, written to its file for the other runs to read (what it doesn't
        want of its part, they may: budget.allowed); ``wanted``: how many would be if they might — those at work and
        those waiting for room — after it on the line, where the run knows."""
        if self.fd < 0:
            return
        said = f"{busy}\n" if wanted is None else f"{busy} {max(busy, wanted)}\n"
        try:
            os.pwrite(self.fd, said.encode(), 0)
            os.ftruncate(self.fd, len(said))
        except OSError:
            pass

    def others(self) -> list[tuple[str, int, int | None]]:
        """Every run under way, this one among them: its file's name, the workers it asked for and how many of them it
        says are at work (None where it hasn't said), the first to start first. One whose process has ended (its lock
        let go) is taken out."""
        found = []
        try:
            names = sorted(os.listdir(self.where))
        except OSError:
            return []
        for name in names:
            path = os.path.join(self.where, name)
            try:
                asked = int(name.rsplit(".", 1)[1])
            except (IndexError, ValueError):
                continue
            if path != self.path and not _alive(path):
                continue
            busy: int | None = None
            wanted: int | None = None
            try:
                with open(path, encoding="utf-8") as fh:
                    words = fh.read().split()
                busy = max(0, int(words[0]))
                wanted = max(busy, int(words[1])) if len(words) > 1 else None
            except (OSError, ValueError, IndexError):
                busy = None
            found.append((name, max(1, asked), busy))
            self.wanted[name] = wanted
        return found

    def ranks(self, runs: list[tuple[str, int, int | None]]) -> tuple[list[int], list[int]]:
        """Each of ``runs``' priority and its least, as its file's name says them (one named the older way: the last
        priority, and one). A task's least is its own once, not once a run: the first of its runs to start has it, the
        others of the same task one each, so they get on — the Previews' image build and its two containers are one
        task's least between them, not three (a run named without its task is a task of its own)."""
        priority, least, seen = [], [], set()
        for name, _, _ in runs:
            words = name.split(".")
            try:
                p, low = (max(1, int(words[-3])), max(1, int(words[-2]))) if len(words) >= 4 else (LAST, 1)
            except ValueError:
                p, low = LAST, 1
            task = (words[-4], p) if len(words) >= 5 else (name, p)
            priority.append(p)
            least.append(1 if task in seen else low)
            seen.add(task)
        return priority, least

    def share(self) -> int:
        """The workers this run has now: all it asked for alone, its part of the computer's with others under way."""
        if self.fd < 0:
            return self.asked
        runs = self.others()
        mine = os.path.basename(self.path)
        if mine not in [name for name, _, _ in runs]:
            return self.asked
        got = shares([asked for _, asked, _ in runs], self.limit or most(self.where), *self.ranks(runs))
        return min(self.asked, got[[name for name, _, _ in runs].index(mine)])

    def allowed(self) -> int:
        """How many of its workers may be at work now: its part (``share``), and what the other runs aren't using of
        theirs (``allowed``)."""
        if self.fd < 0:
            return self.asked
        runs = self.others()
        mine = os.path.basename(self.path)
        if mine not in [name for name, _, _ in runs]:
            return self.asked
        return allowed([(asked, busy) for _, asked, busy in runs], [name for name, _, _ in runs].index(mine), self.limit or most(self.where), *self.ranks(runs),
                       wanted=[self.wanted.get(name) for name, _, _ in runs])

    def close(self) -> None:
        """Out of the runs under way: its lock let go, its file gone."""
        if self.fd >= 0:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = -1
        if self.path:
            try:
                os.unlink(self.path)
            except OSError:
                pass
            self.path = ""


def _told(var: str, otherwise: int) -> int:
    """What callboard's board told this command in ``var`` (a whole number, one or more), else ``otherwise``."""
    said = os.environ.get(var, "")
    return max(1, int(said)) if said.isdigit() and int(said) >= 1 else max(1, otherwise)


def _now() -> int:
    """The time now, in nanoseconds: what a run's file is named by, so they sort as they started."""
    return time.time_ns()


def _alive(path: str) -> bool:
    """Whether the run a file stands for still lives: its lock held. One let go (its process ended) is deleted."""
    if fcntl is None:
        return True
    try:
        fd = os.open(path, os.O_WRONLY)
        young = _now() - os.fstat(fd).st_mtime_ns < YOUNG * 10**9
    except OSError:
        return False
    if young:   # (just made: its run may not have locked it yet)
        os.close(fd)
        return True
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        try:   # (nobody holds it: a run that ended without closing)
            os.unlink(path)
        except OSError:
            pass
        return False
    finally:
        os.close(fd)


WAIT = 0.25    # how often a worker waiting for a place looks again (seconds)
FRESH = 0.5    # how long what a run may use is taken as still so, before the other runs are asked again (seconds)


class Places:
    """The places a tool's workers work in, inside one process (a check tool's checks, each a thread): ``asked`` of
    them at most, and of those as many as the computer has for this run now (``Among.allowed``: its part, and what
    the others aren't using). ``with places:`` waits for one, holds it, and gives it back. ``busy``: those held now."""

    def __init__(self, asked: int, where: str | None = None, limit: int | None = None, priority: int = LAST, least: int = 1) -> None:
        """A run of ``asked`` workers, among the computer's (``Among``): never more than one tool has (``each``; of
        ``limit`` workers, that many) — a tool of 52 small checks is a run of 16 workers on 8 cores, not of 52."""
        asked = min(max(1, asked), limit or each(where or folder()))
        self.among = Among(asked, where, limit, priority, least)
        self.asked, self.busy, self.waiting = asked, 0, 0
        self.free = threading.Condition()
        self.may, self.at = self.among.allowed(), time.monotonic()

    def allowed(self) -> int:
        """How many may be held now (``free`` held): asked of the other runs again once it's FRESH seconds old."""
        if time.monotonic() - self.at >= FRESH:
            self.may, self.at = self.among.allowed(), time.monotonic()
        return self.may

    def __enter__(self) -> Self:
        """A place held, once there's one (never fewer than one a run: it always gets on)."""
        with self.free:
            self.waiting += 1
            try:
                while self.busy >= max(1, self.allowed()):   # (never fewer than one: a run always gets on)
                    self.among.tell(self.busy, self.busy + self.waiting)   # (those waiting for room wanted too: its part isn't another's)
                    self.free.wait(WAIT)
            finally:
                self.waiting -= 1
            self.busy += 1
            self.among.tell(self.busy, self.busy + self.waiting)
        return self

    def __exit__(self, *exc: object) -> None:
        """The place given back, and those waiting told."""
        with self.free:
            self.busy -= 1
            self.among.tell(self.busy, self.busy + self.waiting)
            self.free.notify_all()

    def close(self) -> None:
        """Out of the runs under way."""
        self.among.close()


# The workers one page a browser draws weighs, against the computer's (``Borrowed``). Measured on the 8-core Mac,
# Callboard's own 13 page checks: on average a page is a quarter of a core (96 s of processor time, node, Chromium and
# the pages' servers together, at one page at once and at four alike), less than a test worker's 0.44 (the rest of
# the suite: 453 s over 85 s, twelve workers); but a page's checks open about six tabs at once, each a Chromium renderer
# of its own (up to 28 Chromium processes at four pages), and as they load and reload together one page takes 1.8
# cores (its 99th percentile, a second at a time; 3.2 at most), where a worker — one Python — takes a core at most.
# A page's reload, in such a moment, is what timed out on a busy computer, and a page weighed that burst at first: two
# workers. But at two the 8-core Mac sat idle through the page checks (under two of its cores at work, Dionysus's
# tests and DHTML together: the page checks drew three pages at once beside the suite, and took 288 s of a 289 s run);
# at one they drew six and took 202 s of 203, for no more processor time (400 s against 417) and no page timed out —
# so a page weighs its average and a worker's most, one worker. Still never more pages than cores (``pages``: twelve
# at once on the Mac took no less time than eight, for 40% more processor time).
PAGE_WEIGHT = 1
# The pages a page check always has, of those it asks for (``Borrowed``): its least, at the tests' priority. The page
# checks are a suite's longest group, often its whole run (Dionysus's: 304 s of 308), and Web Security starts once
# their record is kept (callboard/plan.py's "sooner"): drawn a page at a time while the rest of the suite and the
# Previews had the computer's workers, they ended with the suite, and Web Security waited for all of it.
PAGES_LEAST = 2
RUNS_VAR = "CALLBOARD_TESTS_RUNS"   # the folder of runs under way a run of tests is among (``folder``'s, as it saw it), told to its workers: what a page check there borrows from


def _runs_here() -> str:
    """The folder of runs the run of tests this process is a worker of is among, as its worker took it (testfeed's RUNS:
    taken out of the environment as the worker starts, so the tools its tests start aren't told it); "" outside one."""
    feed = sys.modules.get("callboard.testfeed")
    return str(getattr(feed, "RUNS", "") or "")


class Borrowed:
    """Pages a browser draws at once, borrowed from the computer's workers for as long as it draws them: a run of its
    own among the others (``Among``), asking for as many as it would draw (``pages``: never more than the cores), each
    weighing PAGE_WEIGHT workers, and holding what's free of them as it starts — never fewer than one page. Each page is several of a browser's processes at
    work, so a page check (the project's own, in its tests; the accessibility check's) drawing beside the rest of a
    run's workers took more than the computer gives: in a 4-core VM its pages and twelve workers starved each other
    until pages timed out. Held as a run, its pages count against what the run's other workers may have (they wait for
    them: ``allowed``), and theirs against its. ``count``: the pages it may draw (``again``: more as they're free,
    fewer as they're done with); ``with``, or ``close`` once drawn."""

    def __init__(self, asked: int, where: str | None = None, limit: int | None = None, priority: int = PRIORITY["tests"]) -> None:
        """``asked`` pages, among the runs in ``where`` (else the folder the run of tests this is part of was among,
        RUNS_VAR — said to this process, else as the worker it's in took it: ``_runs_here`` — else ``folder()``), of
        ``limit`` workers (``most``)."""
        self.asked = pages(asked)
        self.among: Among | None = Among(self.asked * PAGE_WEIGHT, where or os.environ.get(RUNS_VAR) or _runs_here() or None, limit, priority,
                                         floor=min(self.asked, PAGES_LEAST) * PAGE_WEIGHT)
        self.count = max(1, min(self.asked, self.among.allowed() // PAGE_WEIGHT))
        # (all of them at work, and no more wanted: what it doesn't take of its part is the others')
        self.among.tell(self.count * PAGE_WEIGHT, self.count * PAGE_WEIGHT)

    def again(self, wanted: int | None = None) -> int:
        """How many pages it may draw now, asked of the other runs again (a page check that takes on more pages as the
        rest of the run's workers are done, and gives them back as its pages run out): ``wanted`` of them (all it asked
        for where not given; never more), as many of those as are free now, never fewer than one — what's free counting
        the pages it holds already as its own. The new ``count``."""
        if self.among is None:
            return self.count
        want = self.asked if wanted is None else max(1, min(self.asked, wanted))
        self.among.tell(self.count * PAGE_WEIGHT, want * PAGE_WEIGHT)   # (those it would have too: its part isn't lent to another while it asks)
        self.count = max(1, min(want, self.among.allowed() // PAGE_WEIGHT))
        self.among.tell(self.count * PAGE_WEIGHT, want * PAGE_WEIGHT)
        return self.count

    def __enter__(self) -> Self:
        """Borrowed, for as long as the ``with``."""
        return self

    def __exit__(self, *exc: object) -> None:
        """Given back, however the ``with`` ended."""
        self.close()

    def close(self) -> None:
        """Given back: out of the runs under way."""
        if self.among is not None:
            self.among.close()
            self.among = None


LENT_VAR = "CALLBOARD_LENT"   # the folder a run in a container is lent its workers through (``Lent``; the lender's: ``Lender``)
MAY, BUSY = "may", "busy"     # its two files: how many of the run's workers may work now (the lender's to write), and how many do (the run's)


def _number(path: str) -> int | None:
    """The whole number a file holds, None where there's none to read."""
    try:
        with open(path, encoding="utf-8") as fh:
            return max(0, int(fh.read().strip()))
    except (OSError, ValueError):
        return None


def _numbers(path: str) -> list[int]:
    """The whole numbers a file holds, in its order: none where there's none to read."""
    try:
        with open(path, encoding="utf-8") as fh:
            return [max(0, int(word)) for word in fh.read().split()]
    except (OSError, ValueError):
        return []


def _put(path: str, *n: int) -> None:
    """A number (or a few, in order) written whole to a file (never read half written)."""
    try:
        with open(path + ".new", "w", encoding="utf-8") as fh:
            fh.write(" ".join(map(str, n)))
        os.replace(path + ".new", path)
    except OSError:   # (the folder gone: the run's over)
        pass


class Lent:
    """A run of ``asked`` workers where the computer's runs can't be seen (in a container: another system's files and
    locks): its place among them is kept for it outside, by the ``Lender`` that started it, and told through a folder
    both reach (LENT_VAR) — how many of its workers may work now read from it, how many do written to it. As ``Among``
    is used: ``allowed``, ``tell``, ``close``."""

    def __init__(self, asked: int, where: str) -> None:
        """A run of ``asked`` workers, lent its place through the folder ``where``."""
        self.asked, self.where = max(1, asked), where

    def allowed(self) -> int:
        """How many of its workers may be at work now, as the lender last said: all it asked for until it has."""
        may = _number(os.path.join(self.where, MAY))
        return self.asked if may is None else max(1, min(self.asked, may))

    def tell(self, busy: int, wanted: int | None = None) -> None:
        """How many of its workers are at work now, for the lender to tell the computer's other runs; ``wanted``: how
        many would be if they might (those waiting for room too, as ``Among.tell``'s: their part isn't lent to another)."""
        _put(os.path.join(self.where, BUSY), busy, *(() if wanted is None else (max(busy, wanted),)))

    def close(self) -> None:
        """The run over: none of its workers at work."""
        _put(os.path.join(self.where, BUSY), 0)


def among(asked: int, priority: int = LAST, least: int = 1) -> Among | Lent:
    """A run of ``asked`` workers' place among the computer's: its own (``Among``), or, where it was started with one
    lent it (LENT_VAR: in a container), that one (``Lent``)."""
    lent = os.environ.get(LENT_VAR, "")
    return Lent(asked, lent) if lent and os.path.isdir(lent) else Among(asked, priority=priority, least=least)


LEND = 1.0   # how often a lender passes on what its run may use, and what it's using (seconds)


class Lender:
    """The place among the computer's workers of a run that can't keep its own (the tests in a container, which
    callboard/previewsimage.py starts): an ``Among`` held here for it, and a folder the run reaches too (mounted into
    its container, named to it in LENT_VAR), through which it's told how many of its workers may work now and says how
    many do, and how many would (``Lent``) — passed on every LEND seconds while it runs. ``busy`` and ``may``: as last passed on."""

    def __init__(self, asked: int, folder: str, priority: int = LAST, least: int = 1, where: str | None = None, limit: int | None = None) -> None:
        """A run of ``asked`` workers lent its place through ``folder`` (made here), among the runs in ``where``."""
        self.folder = folder
        os.makedirs(folder, exist_ok=True)
        self.among = Among(asked, where, limit, priority, least)
        self.asked, self.busy, self.may = self.among.asked, 0, self.among.allowed()
        _put(os.path.join(folder, MAY), self.may)
        self.over = threading.Event()
        self.thread = threading.Thread(target=self._lend, name="lender", daemon=True)
        self.thread.start()

    def pass_on(self) -> None:
        """What the run says it's using told to the other runs, and what it may use now told to it."""
        said = _numbers(os.path.join(self.folder, BUSY))   # (at work, and wanted where the run says so)
        if said:
            self.busy = min(said[0], self.asked)
            self.among.tell(self.busy, min(max(said[:2]), self.asked) if len(said) > 1 else None)
        self.may = self.among.allowed()
        _put(os.path.join(self.folder, MAY), self.may)

    def _lend(self) -> None:
        while not self.over.wait(LEND):
            self.pass_on()

    def close(self) -> None:
        """The run over: out of the runs under way, its folder gone."""
        self.over.set()
        self.thread.join(timeout=LEND * 5)
        self.among.close()
        import shutil
        shutil.rmtree(self.folder, ignore_errors=True)
