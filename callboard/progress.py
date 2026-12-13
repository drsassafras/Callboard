"""The progress bar the dev tools share: tests/run.py's (a test at a time) and callboard/upkeep.py's (a dependency at a time),
so a long step never looks stuck.

    ▕██████████▏             ▏  59/118  ServerTests.test_export_has_no_secrets
    ▕█████                   ▏   5/24  looking up ffmpeg at ffmpeg.org  (12 s)

Its cells fill an eighth at a time (▏▎▍▌▋▊▉█) over a faint track; in a locale that isn't UTF-8, ``[#####-----]``.

On a terminal, one line is redrawn: ``draw`` when a step finishes (the count moves on), ``show`` for the step under way
(the count stays; with ``ticking``, the seconds it has taken are added every second, so a slow download or npm install
is seen to be going). When the stream isn't a terminal (CI, a log file; unless CALLBOARD_PROGRESS=bar: one later) it prints a line every 10% instead, and ``show``
says nothing. ``clear`` takes the line away, before what's printed next.

Under callboard's board (callboard/board.py, CALLBOARD_PROGRESS=feed) nothing is drawn here: each change goes to the stream as one
line the board reads (``FEED`` and a JSON record, ``record``), and the board draws the bar, in its section, with this same
code (``apply``, then ``render``). ``bar`` names it, for a tool with more than one (callboard/previewsimage.py: the build, the tests).
"""

import json
import locale
import os
import re
import sys
import threading
import time
from collections.abc import Callable

BAR = 24
GREEN, RED, DIM, OFF = "\033[32m", "\033[31m", "\033[2m", "\033[0m"
# a run of tests' counts on its bar, in a capsule (``capsule``): failed, warnings and passed in their colours (a 0 grey),
# the total bold white
CAPSULE = "\033[48;2;38;38;38m"   # (on a terminal; on the board, a deep shade of its block's colour)
FAILED, WARNED, PASSED = "\033[1;38;2;255;143;143m", "\033[1;38;2;255;201;77m", "\033[1;38;2;166;255;166m"
ZERO, RULE, TOTAL = "\033[22;38;2;138;138;138m", "\033[22;38;2;153;153;153m", "\033[1;97m"
SKIPPED = "\033[1;38;2;214;214;214m"   # (a count of what was skipped or not run: a light grey, a conclusion that's neither)
TRACK = "\033[48;5;237m"   # (the bar's empty part on a terminal: a faint track; on the board, its block's colour darkened)
EIGHTHS = " ▏▎▍▌▋▊▉"      # (the cell being filled: 1/8 to 7/8 of it)
GLYPHS = locale.getpreferredencoding(False).lower().replace("-", "") == "utf8"   # (else # and -: a locale without them)
FEED = "\x1e"   # (ASCII's record separator: what starts a line meant for the board, not for reading)
# a step at work with nothing counted yet (a check whose tool sends no count, a run of tests not yet counted): a bar all
# the same, so it's never a blank row. Filled by the time its last run took, where there's one (``expected``); else, or
# once that time is past, a run of SWEEP cells across the track and back, SPEED cells a second
SWEEP, SPEED = 6, 4


# How a tool's bar goes: CALLBOARD_PROGRESS (feed: to callboard's board; bar: drawn though the stream isn't a terminal).
MODE_VAR = "CALLBOARD_PROGRESS"


def mode() -> str:
    """The progress mode the environment names, or ""."""
    return os.environ.get(MODE_VAR, "")


def feeding() -> bool:
    """Whether the bars go to callboard's board (CALLBOARD_PROGRESS=feed) rather than being drawn here."""
    return mode() == "feed"


def timed(took: str, *more: str, feed: bool | None = None) -> str:
    """What follows a result line: " (58 s, 16 workers)" — on callboard's board nothing: its block shows the time, and
    the bar's ``workers`` (under the time)."""
    return "" if (feeding() if feed is None else feed) else f" ({', '.join([took, *more])})"


def counted(n: int, unit: str, plural: str = "", of: int | None = None) -> str:
    """A count as every dev tool says it: "1 test", "550 tests", "3/550 tests" — never "3 of 550" (``plural`` when it
    isn't unit + s)."""
    many = plural or unit + "s"
    return f"{n}/{of} {many if of != 1 else unit}" if of is not None else f"{n} {unit if n == 1 else many}"


def short_version(v: str) -> str:
    """A version as the board's result lines say it: a release or a pre-release's own tag as it is (3.16.0a1, 24.0.0-rc.1,
    2.0.0-beta.1), the build stamp of a nightly or dev build left off ("28.0.0-nightly202611022758c59105" → "28.0.0-nightly",
    "1.2-dev-20261102-abc123" → "1.2-dev", "+git.abc" dropped), and a git snapshot — ffmpeg's "N-121234-g1a2b3c4d" —
    "snapshot"."""
    v = v.split("+", 1)[0]
    if re.match(r"(N-\d+-g[0-9a-f]+|git-)", v):
        return "snapshot"
    return re.sub(r"-(nightly|dev|canary|snapshot)[-.]?\w*([-.][0-9a-f]+)*$", r"-\1", v)


class Shown(str):
    """A count the bar already shows, on callboard's board, and what came of it, which its block's header says: never said."""

    __slots__ = ()


def tally(n: int, unit: str, outcome: str, plural: str = "", of: int | None = None, feed: bool | None = None) -> str:
    """A count and what came of it, the fact of a result line: "550 tests passed", "3/550 tests failed". On callboard's
    board the bar says the count already, and the block's header what came of it: the whole of it (n of n) is left
    out — "Python 3.15.2 · …", or nothing when there's nothing else to say — and part of it is said without the total:
    "3 failed"."""
    if not (feeding() if feed is None else feed):
        return f"{counted(n, unit, plural, of)} {outcome}"
    if of is not None and n != of:
        return f"{n} {outcome}"
    return Shown(outcome)


def counts(done: int, total: int, bad: int, warned: int, skipped: int = 0) -> str:
    """A run of tests' counts in words, as its result line and a log say them: "568 passed · 3 failed · 2 warnings ·
    571 total" (passed: what ran and didn't fail; warnings: those the run printed). All four, always, so they read the
    same each time; its bar shows the same four in a capsule (``capsule``)."""
    # (what was skipped isn't passed: said, when there's any, before the rest; the capsule has it after the warnings)
    return (f"{skipped} skipped · " if skipped else "") + f"{max(0, done - bad - skipped)} passed · {bad} failed · {counted(warned, 'warning')} · {total} total"


def fields(done: int, total: int, bad: int, warned: int, skipped: int = 0, passed: int | None = None) -> tuple[int, int]:
    """The capsule's two field widths these counts need: failed, warnings and skipped, then passed and the total."""
    return max(len(str(skipped)), len(str(bad)), len(str(warned))), max(len(str(max(0, done - bad - skipped) if passed is None else passed)), len(str(total or "-")))


def wider(a: tuple[int, int], b: tuple[int, int]) -> tuple[int, int]:
    """The larger of two widths, field by field: the running widest, that capsules are drawn to (never narrower again)."""
    return max(a[0], b[0]), max(a[1], b[1])


def capsule(done: int, total: int, bad: int, warned: int, bg: str = CAPSULE, widths: tuple[int, int] = (0, 0), skipped: int = 0,
            passed: int | None = None) -> tuple[str, str]:
    """Every bar's counts: "  3 │  1 │ 13 │ 554 / 571 " (failed, warnings, skipped or not run, passed / total: the
    worst first) on ``bg``, each count in its colour and a 0 grey. What was skipped is done but not passed: never in the passed count. No space kept for numbers not seen: each field as wide as ``widths`` says (the widest seen on
    every bar so far: ``wider``, so the capsules line up and a count growing a digit moves them all once) or its own
    number, if that's wider. A total not known yet (callboard/previewsimage.py's image still building) is "-". Its text drawn, and
    plain (for its width)."""
    # (``passed``: said by a bar whose done isn't its passes and failures alone — requirements looked at, some only missed
    # as a warning or a note: the bar is how far the check has got, the count how many are met)
    small, large = wider(widths, fields(done, total, bad, warned, skipped, passed))
    passed = max(0, done - bad - skipped) if passed is None else passed
    nums = [(f"{bad:>{small}}", FAILED if bad else ZERO), (f"{warned:>{small}}", WARNED if warned else ZERO), (f"{skipped:>{small}}", SKIPPED if skipped else ZERO),
            (f"{passed:>{large}}", PASSED if passed else ZERO)]
    whole = f"{total or '-':<{large}}"   # (the total against its slash)
    drawn = bg + " " + f"{RULE} │ ".join(f"{colour}{n}" for n, colour in nums) + f"{RULE} / {TOTAL}{whole} {OFF}"
    return drawn, " " + " │ ".join(n for n, _ in nums) + f" / {whole} "


def tested(done: int, bad: int, warned: int, total: int | None = None, feed: bool | None = None, skipped: int = 0) -> str:
    """A run of tests' counts as a fact of its result line (``counts``). On callboard's board its bar says them, so they
    aren't said again (nor passed or failed: its header says it)."""
    if feeding() if feed is None else feed:
        return Shown("failed" if bad else "passed")
    return counts(done, done if total is None else total, bad, warned, skipped)


def result(*facts: str) -> str:
    """A section's result line, as every dev tool says it on callboard's board (its last line) and after a run: its facts
    joined with " · ", in sentence case, no full stop — "550 tests passed", "0 errors · 0 warnings". No time (the block's
    timer has it), no workers (its bar's row has them: ``timed`` adds those off the board) and no count the bar shows
    (``tally``)."""
    facts = tuple(f for f in facts if f and f.strip())
    # the bar's count, and what came of it (passed, up to date, approved): left out — its block's header says that
    facts = tuple(f for f in facts if not isinstance(f, Shown))
    text = " · ".join(f.strip().rstrip(".") for f in facts)
    return text[:1].upper() + text[1:]


def record(line: str) -> dict | None:
    """The board's side: the record a line of a tool's output carries, None for a line that's just output."""
    if not line.startswith(FEED):
        return None
    try:
        got = json.loads(line[len(FEED):])
    except ValueError:
        return None
    return got if isinstance(got, dict) else None


def relay(line: str, bar: str, stream=None) -> bool:
    """On callboard's board, a bar another tool fed (a line of its output, CALLBOARD_PROGRESS=feed) passed on as this
    tool's ``bar``: drawn in this tool's section with the same code, its counts and label as that tool said them
    (callboard/coverage.py: the tests run on a copy of the unedited code, on Coverage's own bar). Only its bars: what else
    it said (a failure told, its result line) is that tool's, not this one's. Returns whether the line was one."""
    rec = record(line)
    if not feeding() or rec is None or not any(k in rec for k in ("done", "total", "label")):
        return False
    stream = stream or sys.stdout
    # (its counts of what failed or warned are that tool's own, not this one's: the bar passed on without them)
    stream.write(FEED + json.dumps({**{k: v for k, v in rec.items() if k not in ("bad", "warned")}, "bar": bar}) + "\n")
    stream.flush()
    return True


def said(text: str, stream=None):
    """On callboard's board, the line under a section's bar: what came of it, short (callboard/upkeep.py: what moved, from and to).
    Sent only when feeding; elsewhere the tool says it its own way."""
    if feeding():
        stream = stream or sys.stdout
        stream.write(FEED + json.dumps({"said": text}) + "\n")
        stream.flush()


def status(text: str, stream=None):
    """On callboard's board, the note beside a section's title once it's done ("tests to add", "looks waiting", "in
    progress"): what the tool's result is, in a word or three, for its warn (exit 4) and info (exit 3) states — the board
    says the state's own word without one. Sent only when feeding."""
    if feeding():
        stream = stream or sys.stdout
        stream.write(FEED + json.dumps({"status": text}) + "\n")
        stream.flush()


def doing(text: str, stream=None):
    """On callboard's board, what a section's header says while it's under way, in place of "running" ("following
    another run": callboard/unittests.py, waiting its turn behind another run of the same tests); "" back to its own.
    Sent only when feeding."""
    if feeding():
        stream = stream or sys.stdout
        stream.write(FEED + json.dumps({"doing": text}) + "\n")
        stream.flush()


# A run's bar shared with the runs that wait their turn behind it (checks.under_way): each change written whole to the
# file its turn names (``share_bar``), for a run waiting on it to show as its own bar (``Progress.follow``) — on a second
# board the first's tests as they go, never a row that says nothing of them.
_SHARED: dict = {"path": "", "bar": ""}


def share_bar(path: str, bar: str = "") -> None:
    """``bar``'s changes written to ``path`` from now on ("": none written)."""
    _SHARED.update(path=path, bar=bar)


def shared_bar(path: str) -> dict | None:
    """The bar a run shares at ``path`` as it last wrote it; None where there's none (yet)."""
    try:
        with open(path, encoding="utf-8") as fh:
            rec = json.load(fh)
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def lights(gates: dict, stream=None, why: dict | None = None):
    """On callboard's board, how every gate holds what a section found ({gate: "pass" | "warn" | "fail" | "info" |
    "notrun" | "-" | "?"}: callboard/policy.py's lights), for the letters at the end of its title row and the UI's dots.
    Sent only when feeding."""
    if feeding() and gates:
        stream = stream or sys.stdout
        rec: dict = {"lights": {str(k): str(v) for k, v in gates.items()}}
        if why:   # (a gate whose verdict couldn't be worked out, "?": why not)
            rec["why"] = {str(k): str(v) for k, v in why.items()}
        stream.write(FEED + json.dumps(rec) + "\n")
        stream.flush()


LEVELS = ("error", "warning", "notice")   # (what an issue a tool finds is, worst first)

# A command of callboard's in what a person reads (an issue's text, its fix, a hint on the board or its UI) is in single
# quotes when it sits in a sentence, so where it starts and ends is plain: "your MyStandards has moved on:
# 'callboard tool shared sync' brings it up to date". A fix that is the command and nothing else stays bare, so it
# pastes as it is. ``unquoted`` finds the ones that aren't (the tests hold every text of callboard's to it).
_COMMAND = re.compile(r"callboard (?:tool [a-z][\w-]*|install-missing|gate|push|status|serve|ui|release|style)\b")
_WORDS = {"tool": 2, "gate": 1}   # (the plain words a command's path takes after these: callboard tool <tool> <action>)
_TOKEN = re.compile(r"<[^>]*>|\[[^\]]*\]|\S+")
_QUOTED = ("'", "\\'", "`", "<code>", "usage: ", "exec ")   # (quoted, or a usage line or a script's: not a sentence)


def unquoted(text: str) -> list[str]:
    """The commands of callboard's in ``text`` that a sentence says without quotes: one not at the start of the text, or
    one that starts it and goes on into words (more plain words than its path takes: a test's name, an option or a
    <placeholder> is the command's own)."""
    out = []
    for m in _COMMAND.finditer(text):
        if text[:m.start()].endswith(_QUOTED):
            continue
        if m.start() > 0 and not text[:m.start()].isspace():
            out.append(m.group(0))
            continue
        words = m.group(0).split()
        left = _WORDS.get(words[1], 0) - (len(words) - 2)
        for tok in _TOKEN.findall(text[m.end():].split("\n")[0]):
            if not re.fullmatch(r"[a-z][a-z'’]*[,.;:]?", tok):
                continue
            if left <= 0 or tok[-1] in ",.;:":
                out.append(m.group(0))
                break
            left -= 1
    return out


def tell(text: str, stream=None, feed: bool | None = None, where: str = "", level: str = "error") -> bool:
    """On callboard's board, the detail of something found, in full as it comes (a test's traceback): above the board at
    once, and in the section's output (its log, the callboard UI's Output) the same, so what a section that fails found
    is never only at the end, nor only in a count. The finding itself is an ``issue``: this is only what there is to
    read under it. Sent only when feeding (``feed``: whether, for a tool that read it before it changed its
    environment); returns whether it was, so the tool doesn't print it again at the end. ``where``: what it ran on when
    that isn't this machine (an image, another Python), and ``level``: what it is (LEVELS: an error unless said) — both
    in the heading the board puts above it, after the section's title."""
    if not (feeding() if feed is None else feed) or not text.strip() or level not in LEVELS:
        return False
    stream = stream or sys.stdout
    stream.write(FEED + json.dumps({"tell": text.rstrip("\n"), "level": level, **({"where": where} if where else {})}) + "\n")
    stream.flush()
    return True


def issue(level: str, text: str, fix: str = "", stream=None, where: str = "", feed: bool | None = None, log: str = "") -> bool:
    """On callboard's board, something a section found — the one way every tool reports a finding: an error, a warning
    or a notice, what it is, and the command that fixes it when there's one (pasteable as it is). The board says it at
    once, above itself, under its section's title and with its level (board.issue_lines), and only there: its Issues at
    the end count it, never list it again. A finding is never only in a count, nor only once the run is over.
    ``where``: what it was found on when that isn't this machine (``tell``'s). ``log``: the finding as the tool's own
    output has it, kept in the section's output (its log, the callboard UI's Output). Sent only when feeding (``feed``:
    whether, for a tool that read it before it changed its environment, as ``tell``'s); returns whether it was."""
    if not (feeding() if feed is None else feed) or level not in LEVELS:
        return False
    stream = stream or sys.stdout
    stream.write(FEED + json.dumps({"issue": {"level": level, "text": text, "fix": fix, **({"where": where} if where else {}), **({"log": log} if log else {})}}) + "\n")
    stream.flush()
    return True


def placed(line: str, where: str, rerun: Callable[[str], str] | None = None) -> str:
    """A line of another run's output that this tool passes on (a suite run in a container, on another Python): its
    failures told and its issues said with ``where`` they ran (unless it said that itself), and each issue's fix the
    command that runs it again there (``rerun``: from the fix that run gave, one for this machine's shell). Any other
    line as it was."""
    rec = record(line)
    if rec is None or not ("tell" in rec or isinstance(rec.get("issue"), dict)):
        return line
    if "tell" in rec:
        rec.setdefault("where", where)
    else:
        found = rec["issue"] = dict(rec["issue"])
        found.setdefault("where", where)
        if rerun is not None:
            found["fix"] = rerun(str(found.get("fix") or ""))
    return FEED + json.dumps(rec) + ("\n" if line.endswith("\n") else "")


def detail(data: dict) -> str:
    """On callboard's board, what a section's page in the callboard UI shows of it (callboard/devui.py): the tool's own account
    of what it found — a run of tests' failures and timings, a check's findings, the catalogs' counts — as JSON, written
    whole to the file the board names (CALLBOARD_DETAIL, in the run's record) and read from there; nothing when there's
    no board. The tool decides what's in it; the page only shows it. Returns the path written, or ""."""
    path = os.environ.get("CALLBOARD_DETAIL", "")
    if not path:
        return ""
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(data, fh, default=str)
        os.replace(path + ".tmp", path)
    except OSError:
        return ""
    return path


def then(n: int, stream=None):
    """On callboard's board, for a section of two steps (callboard/upkeep.py: look, then move the pins once the checks are done):
    how much the second has to do. 0: there's nothing for it, and the section ends with the first."""
    if feeding():
        stream = stream or sys.stdout
        stream.write(FEED + json.dumps({"then": n}) + "\n")
        stream.flush()


def clock(secs: float) -> str:
    """A time as the board's timers say it: "1:05"."""
    secs = max(0, int(secs))
    return f"{secs // 60}:{secs % 60:02d}"


def swept(at: float) -> int:
    """Where the sweep's first cell is at ``at`` (seconds): across the track and back, SPEED cells a second."""
    span = BAR - SWEEP
    step = int(at * SPEED) % (2 * span)
    return step if step <= span else 2 * span - step


def drawn(stream) -> bool:
    """Whether the bar is drawn on this stream (else a line every 10%): a terminal — or one later, CALLBOARD_PROGRESS=bar
    (callboard's log of callboard/previewsimage.py's run, shown on its terminal once the current tests are done)."""
    if mode() == "bar":
        return True
    try:
        return stream.isatty()
    except (AttributeError, ValueError):
        return False


class Progress:
    """A progress bar: drawn on a terminal, a line now and then on a log, or records fed to the board."""
    def __init__(self, total: int, tty: bool | None = None, stream=None, unit: str = "tests done", bar: str = "main",
                 feed: bool | None = None, tests: bool = False):
        """A bar for ``total`` of ``unit``, drawn on ``stream`` (a terminal's own where ``tty``), or fed to the board.
        """
        self.stream = stream or sys.stdout
        self.tests = tests   # (a run of tests: its counts passed, failed, warnings and the total, ``counts``, not n/total)
        self.total = total
        self.feed = feeding() if feed is None else feed   # (to the board: a record each change, nothing drawn)
        self.bar = bar
        self.tty = False if self.feed else self._isatty() if tty is None else tty
        self.unit = unit
        self.done = 0
        self.bad = 0
        self.warned = 0   # (the warnings a run of tests printed)
        self.skipped = 0  # (what of the done was skipped, not run, or only noted: counted, never as passed)
        self.passed: int | None = None   # (how many passed, where that isn't the done less the failed and the skipped: ``capsule``)
        # (on the board, steps done before it in the same bar: callboard/previewsimage.py's image build — its
        # bar one run, the build's steps then the tests)
        self.before = 0
        self.widths = (0, 0)   # (its capsule's widest fields so far: drawn to them, so it doesn't shrink back as it counts)
        self.next_report = 10
        self.label = ""
        self.since: float | None = None   # when the step under way started (ticking)
        self.workers: int | None = None   # (how many run it at once: tests/run.py's; on the board, at its bar's right)
        # (of its workers, how many are at work now, and how many it has: the rest wait — for room among the computer's
        # with other runs under way, callboard/budget.py, or for nothing, their work done; None where the tool doesn't say)
        self.busy: int | None = None
        self.has: int | None = None
        self.peak: int | None = None   # (the board's side: the most of its workers at work at once, of all its records said — the row's count once it's done)
        self.finished = ""   # (on the board, its label once done: what it counted and what did it — "dependencies · checked against upstream")
        self.expected: float | None = None   # (how long the step took the last time, in seconds: what a step that counts nothing is filled by)
        # (how much of the work is done, 0 to 1, where that's more than the count says: tools at once over the same files,
        # a file counted once every one of them has read it, the bar filled as each reads its share — checks.run)
        self.share: float | None = None
        self.lock = threading.RLock()
        self.ticker: threading.Thread | None = None

    def _isatty(self) -> bool:
        return drawn(self.stream)

    def _width(self) -> int:
        try:
            return os.get_terminal_size(self.stream.fileno()).columns or 100  # (0: a terminal that doesn't say)
        except (AttributeError, ValueError, OSError):
            return int(os.environ.get("COLUMNS") or 0) or 100  # (a log shown on a terminal later: callboard says how wide)

    def render(self, width: int, track: str = TRACK, fill: str | None = None, alert: str = RED, capsule_bg: str = CAPSULE,
               widths: tuple[int, int] | None = None, indent: int = 4, timer: bool = True, edge: bool = False, busy: bool = False) -> str:
        """The bar's line, narrower than ``width`` (the board draws it in its section, on its block's ``track`` with its
        ``fill`` and ``alert`` colours; ``_line`` on the terminal). With ``edge``, as wide as ``width`` exactly: the label after
        the bar, the counts last, against the right edge. ``busy``: its step is at work — with nothing counted yet, the bar
        fills by the time its last run took (``expected``, from ``since``), else sweeps (``waiting``)."""
        pct = min(1.0, self.done / self.total if self.total else 0 if self.tests else 1)   # (tests not counted yet: empty)
        if self.share is not None and self.total:   # (the work done, where it's further on than the count: ``share``)
            pct = max(pct, min(1.0, self.share))
        colour = fill or (RED if self.bad else GREEN)
        if busy and not self.total and not self.done:
            return self.waiting(width, track, colour, indent, edge)
        if GLYPHS:
            eighths = int(BAR * 8 * pct)
            cells = "█" * (eighths // 8) + (EIGHTHS[eighths % 8] if eighths % 8 else "")
            bar = f"▕{track}{colour}{cells}{' ' * (BAR - len(cells))}{OFF}▏"
        else:
            filled = min(BAR, int(BAR * pct))
            bar = f"[{colour}{'#' * filled}{OFF}{DIM}{'-' * (BAR - filled)}{OFF}]"
        if widths is None:   # (on its own: as wide as its own counts have been; on the board, the widest of every bar's)
            widths = self.widths = wider(self.widths, fields(self.done, self.total, self.bad, self.warned, self.skipped, self.passed))
        count, plain = capsule(self.done, self.total, self.bad, self.warned, capsule_bg, widths, self.skipped, self.passed)   # (every bar's counts, one way)
        pad = " " * indent   # (on the board: in line with its block's name, above it — the most room for the label)
        if len(f"{pad}[{'#' * BAR}] {plain}") + 3 > width:   # (a terminal too narrow for the capsule: the count alone)
            count = plain = f"{self.done:>3}/{self.total}"
        # (its step's seconds — not on the board, whose block has its own timer: one timer a block)
        secs = f"  ({time.time() - self.since:.0f} s)" if self.since is not None and timer else ""
        # Keep the line narrower than the terminal: a line that wraps can't be redrawn with \r,
        # so each update would leave a broken copy of the bar behind.
        visible = len(f"{pad}[{'#' * BAR}] {plain}") + 2
        room = width - visible - (0 if edge else 1)
        secs = secs if room - len(secs) > 1 else ""
        room -= len(secs)  # (the seconds stay in sight: it's the label that's cut short)
        name = self.label if len(self.label) <= room else (self.label[: max(0, room - 1)] + "…" if room > 1 else "")
        name += secs
        if edge:
            return f"{pad}{bar}  {DIM}{name}{OFF}{' ' * (room - len(name) + 1)}{count}"
        return f"{pad}{bar} {count}  {DIM}{name}{OFF}"

    def waiting(self, width: int, track: str, colour: str, indent: int, edge: bool) -> str:
        """The bar of a step at work that has counted nothing yet: no counts beside it (there are none), filled by the
        time its last run took ("about 0:40 left · the last run took 1:10") while that lasts, else a sweep across it — a
        first run ("working: no earlier run to time it by"), or one past its last run's time ("longer than the last
        run's 1:10"). Its own label, where its tool gave one, in place of those words."""
        took = time.time() - self.since if self.since is not None else 0.0
        left = self.expected - took if self.expected else 0.0
        if left > 0 and self.expected:
            pct = took / self.expected
            words = f"about {clock(left + 1)} left · the last run took {clock(self.expected)}"
        else:
            pct = -1.0
            # (a last run of under a second is no time to go by: "longer than the last run's 0:00" says nothing)
            last = self.expected or 0.0
            words = f"longer than the last run's {clock(last)}" if last >= 1 else \
                "working: the last run took under a second" if self.expected else "working: no earlier run to time it by"
        if pct >= 0:
            eighths = int(BAR * 8 * pct)
            cells = "█" * (eighths // 8) + (EIGHTHS[eighths % 8] if eighths % 8 else "") if GLYPHS else "#" * (eighths // 8)
            run = cells + " " * (BAR - len(cells))
        else:
            at = swept(time.time())
            run = " " * at + ("█" if GLYPHS else "#") * SWEEP + " " * (BAR - at - SWEEP)
        bar = f"▕{track}{colour}{run}{OFF}▏" if GLYPHS else f"[{colour}{run.replace(' ', '-')}{OFF}]"
        pad = " " * indent
        name = self.label or words
        room = width - len(f"{pad}[{'#' * BAR}]") - 2 - (0 if edge else 1)
        name = name if len(name) <= room else (name[: max(0, room - 1)] + "…" if room > 1 else "")
        return f"{pad}{bar}  {DIM}{name}{OFF}" + (" " * (room - len(name)) if edge else "")

    def _line(self):
        self.stream.write("\r\033[K" + self.render(self._width()))
        self.stream.flush()

    def _share(self):
        """This bar written for the runs waiting their turn behind this one (``share_bar``), where it's the bar shared."""
        path = _SHARED["path"]
        if not path or self.bar != _SHARED["bar"]:
            return
        try:
            with open(path + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(self._record(), fh)
            os.replace(path + ".tmp", path)
        except OSError:
            pass

    def follow(self, rec: dict) -> None:
        """This bar as another run's shared one says (``shared_bar``: a run waiting its turn behind it), sent on as its own."""
        with self.lock:
            self.apply(rec)
            if self.feed:
                self._feed()

    def _feed(self):
        self.stream.write(FEED + json.dumps(self._record()) + "\n")
        self.stream.flush()

    def _record(self) -> dict:
        """The bar as one record: what the board draws it from (``apply``)."""
        rec = {"bar": self.bar, "done": self.done + self.before, "total": self.total + self.before, "bad": self.bad, "warned": self.warned, "skipped": self.skipped, "tests": self.tests, "label": self.label,
               "ticking": self.since is not None, "unit": self.unit,
               "age": round(time.time() - self.since, 1) if self.since is not None else 0}
        if self.workers:
            rec["workers"] = self.workers
        if self.busy is not None and self.has is not None:
            rec["busy"], rec["has"] = self.busy, self.has
        if self.passed is not None:
            rec["passed"] = self.passed
        if self.share is not None:
            rec["share"] = round(self.share, 4)
        return rec

    def apply(self, rec: dict):
        """The board's side of ``_feed``: this bar as the tool's record says (its seconds counted from when it said so)."""
        with self.lock:
            ticking = bool(rec.get("ticking"))
            label = str(rec.get("label", ""))
            if not ticking:
                self.since = None
            elif self.since is None or label != self.label:   # (counted from when it started, by the tool's clock)
                age = rec.get("age")
                self.since = time.time() - (age if isinstance(age, (int, float)) else 0)
            self.label = label
            share = rec.get("share")
            self.share = float(share) if isinstance(share, (int, float)) else None
            for key in ("done", "total", "bad", "warned", "skipped", "passed"):
                if isinstance(rec.get(key), int):
                    setattr(self, key, rec[key])
            self.tests = bool(rec.get("tests", self.tests))
            self.unit = str(rec.get("unit") or self.unit)
            if isinstance(rec.get("workers"), int):
                self.workers = rec["workers"]
            busy, has = rec.get("busy"), rec.get("has")
            self.busy, self.has = (busy, has) if isinstance(busy, int) and isinstance(has, int) else (None, None)
            if self.busy is not None:
                self.peak = max(self.peak or 0, self.busy)

    def draw(self, name: str, bad: int | None = None, warned: int | None = None, skipped: int | None = None):
        """A step finished: the count moves on, its name shown (and, for a run of tests, the failures and warnings so far)."""
        with self.lock:
            self.done += 1
            if bad is not None:
                self.bad = bad
            if warned is not None:
                self.warned = warned
            if skipped is not None:
                self.skipped = skipped
            self.label, self.since = name, None
            pct = self.done / self.total if self.total else 1
            self._share()
            if self.feed:
                self._feed()
            elif self.tty:
                self._line()
            elif pct * 100 >= self.next_report or self.done == self.total:
                if self.tests:
                    self.stream.write(f"    {counts(self.done, self.total, self.bad, self.warned, self.skipped)}\n")
                else:
                    self.stream.write(f"    {self.done}/{self.total} {self.unit}" + (f", {self.bad} failed" if self.bad else "") + "\n")
                self.stream.flush()
                while self.next_report <= pct * 100:
                    self.next_report += 10

    def at(self, done: int, total: int, label: str, ticking: bool = False):
        """Where a step that counts its own stands (callboard/previewsimage.py's image build: step 7 of 19), redrawn or sent on."""
        with self.lock:
            self.done, self.total = done, total
        self.show(label, ticking)

    def show(self, label: str, ticking: bool = False, since: float | None = None):
        """The step under way (the count stays): with ``ticking``, its seconds so far (from ``since``: when it started, if
        not now), redrawn every second."""
        with self.lock:
            self.label = label
            self.since = (since or time.time()) if ticking else None
            self._share()
            if self.feed:
                self._feed()  # (the board counts the seconds)
                return
            if not self.tty:
                return
            self._line()
            if ticking and self.ticker is None:
                self.ticker = threading.Thread(target=self._tick, name="progress", daemon=True)
                self.ticker.start()

    def alone(self) -> Progress:
        """A bar whose work is one thing at a time: one worker, at work — its row's "1/1 worker", as every row at work
        says how many of its workers work."""
        self.workers, self.busy, self.has = 1, 1, 1
        return self

    def working(self, busy: int | None, has: int | None) -> None:
        """Of its workers, how many are at work and how many the run has now: sent on to the board when it changes."""
        with self.lock:
            if (busy, has) == (self.busy, self.has):
                return
            self.busy, self.has = busy, has
            self._share()
            if self.feed:
                self._feed()

    def _tick(self):
        while True:
            time.sleep(1)
            with self.lock:
                if self.since is None:  # (the step is over: a new one starts its own)
                    self.ticker = None
                    return
                self._line()

    def reset(self, total: int, unit: str | None = None):
        """A new count, from 0 (callboard/upkeep.py: the dependencies looked up, then the pins moved)."""
        with self.lock:
            self.clear()
            self.total, self.done, self.bad, self.warned, self.next_report, self.label = total, 0, 0, 0, 10, ""
            self.unit = unit or self.unit
            if self.feed:
                self._feed()

    def more(self, steps: int, unit: str | None = None):
        """More steps on the same count, after those done (callboard/upkeep.py: the pins moved, after the dependencies looked
        up): one bar that fills once, never a second from 0."""
        with self.lock:
            self.total += steps
            self.unit = unit or self.unit
            if self.feed:
                self._feed()

    def judged(self, levels: list[str], passed: int) -> None:
        """Its counts once the check is done, as the check's verdict has them (every check tool's, one way): each thing
        it found at its level — a failure (fail, error) in the red count, a warning (warn, warning) in the yellow, a note
        (any other level) in the grey with what's skipped; "" is met, not counted — and ``passed``, what met everything.
        So the capsule never shows all green over a warning the verdict holds."""
        with self.lock:
            self.bad = sum(1 for lv in levels if lv in ("fail", "error"))
            self.warned = sum(1 for lv in levels if lv in ("warn", "warning"))
            self.skipped = sum(1 for lv in levels if lv and lv not in ("fail", "error", "warn", "warning"))
            self.passed = passed

    def clear(self):
        """The bar taken off: on the board it stays, labelled with what it counted."""
        with self.lock:
            self.since = None
            if self.feed:   # (on the board the bar stays: its label what it counted and what did it, once done)
                self.label = self.finished or self.unit
                self._feed()
            elif self.tty:
                self.stream.write("\r\033[K")
                self.stream.flush()
