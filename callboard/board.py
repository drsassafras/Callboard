#!/usr/bin/env python3
"""callboard's board: its steps run at once, each in a section of its own that's redrawn as it goes.

    python3 callboard/board.py <plan.json> <results>

callboard writes the plan ({"header": [its lines: what this run is], "commit": "a1b2c3d + uncommitted" (after the first
line, the first thing cut when there's no room), "keys": [{"key": "Enter", "does": "Cancel"}: the keys it offers, said
"[Enter] Cancel" on the header's next line with each section's key while it works, the tally of sections done on its
right], "ui": {"cmd": "callboard ui", "cwd": "…"}: the callboard UI (u on the board opens it at its hub, a
section's letter at that section's page; running already, it's told which page to show: "wanted" beside the results),
"sections": [...]}, or just the list) and reads the results (KEY=value lines) when the board is done; each section's
output is kept beside the results (their folder's logs/), and how the board stands is written beside them as it goes
(state.json: Board.snapshot, what the UI shows — the run's record, which callboard keeps):

    {"id": "current", "title": "Current Tests", "cmd": "python3 tests/run.py", "cwd": "/the/code",
     "after": ["…"],        # (optional) starts only once these have passed; one that didn't (or a test of it failed): not run
     "follows": ["…"],      # (optional) starts only once these have ended, however they ended: it reads what they keep
     "sooner": {"file": "…", "cmd": "…", "what": "…"},   # (optional, with follows) what it reads may be kept before they end: it starts
                            # without waiting for them once ``cmd`` (asked each time ``file`` is written after the board starts) exits 0;
                            # ``what`` names what keeps it ("Page Checks"), what its line says it waits for till then ("waiting: Page Checks")
     "stop_with": ["…"],    # (optional) stopped when one of these fails, at its first failing test (the future tests, with the current ones)
     "stoppable": true,     # (optional) Enter stops it (the tests; a copy under way is left to finish)
     "warn": {"rc": 1, "note": "…", "more": {"3": "…"}},   # (optional) that exit code is a warning (orange: the style guide's looks to approve), said in its block alone
     "tell": {"rc": 3, "note": "…"},   # (optional) that exit code only tells (grey: the translations between releases), the note its header's
     "not_run_rc": 3,       # (optional) the exit code that means "couldn't be set up" (yellow: nothing is known)
     "upkeep": true,        # (optional) the dependencies: its output's first line says current / behind / cves / else
     "page": "c",           # (optional) its letter, underlined in its title while the board runs: pressed, it opens the
                            # callboard UI (the plan's "ui") at this section's page (a section with a "key" has that instead)
     "key": {"key": "r", "cmd": "…", "cwd": "…", "does": "Review Style Changes", "opens": "the review page",
             "line": "press r to review them"},   # (optional) while the board runs, whatever the section's state
                            # (waiting, running or done), that key starts cmd (the style guide's review page), on the
                            # terminal but in a session of its own, so it outlives the board; it says what it has to
                            # say to a file of its own. Once it has warned, its last line says "line" in place of what
                            # follows its last ": " while the key works (the command to run instead, once the board
                            # is done)
     "finale": {"cmd": "…", "check": "…", "doing": "…", "label": "…", "enter": "…", "pass_note": "…"},   # (optional,
                            # Section's: its last step, once the rest is done, on a terminal)
     "then": {"cmd": "…", "after": ["…"],   # (optional) a second command, once those are done, however they went (after
              "cwd": "…", "doing": "…",     # []: at once), the first's result standing when it passes; its own folder, what
              "fail_note": "…"},            # the header says while it runs, and when it fails, the first's result with that
     "go": {"key": "p", "does": "Tour Push", "title": "Tour Push: nas", "cmd": "…", "cwd": "…", "env": {…}, "doing": "pushing",
            "after": ["…"]}}   # (optional) a section that only told (its "info"), done: while the board runs, that key
                            # runs it again as this command (callboard's push, from a check's Sync block), a section like
                            # any other from then on — blue while it runs (once "after" have passed), then its result;
                            # once, and only with the board on a terminal. The board waits for it to end

Each section is a block — blue while it runs (or waits), then green, orange, red or grey (COLOUR) — with the bars its command sends
(callboard/progress.py's, CALLBOARD_PROGRESS=feed: drawn here with the same code) and the last line it printed. Its full
output is kept; a section that fails has it printed under the board at the end, as it came. Enter stops the sections
that can be stopped (the results say ``aborted=1``); a section's key, pressed at any time while the board runs (the
section still waiting or running, or done), starts its command. Without a terminal, a line as each section starts and ends.

The results, per section: ``<id>=pass|fail|warn|notrun|stopped|skipped`` (warn: the dependencies behind, or not
checked), ``<id>_rc=<exit code>``, ``<id>_log=<its output, a file>``, ``<id>_last=<its last line>``.
"""

import contextlib
import json
import os
import re
import selectors
import shutil
import signal
import subprocess
import sys
import time

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the code a check reads)

from callboard.progress import DIM, FAILED, LEVELS, MODE_VAR, OFF, PASSED, RED, WARNED, ZERO, Progress, capsule, counted, fields, record, wider  # noqa: E402 — the bar the dev tools share

# blue: under way (running, or waiting its turn); then what came of it — green passed, orange a warning (stopped with
# Enter, the dependencies behind), red failed, grey for the record (not run, skipped, already in sync): callboard's colours
BLUE = WAIT = "\033[1;97;48;2;10;90;128m"   # (Prussian blue #0A5A80, truecolour: running or waiting alike)
GREY, GOOD, MEH, BAD = "\033[1;97;48;5;240m", "\033[1;97;48;5;22m", "\033[1;30;48;5;214m", "\033[1;97;48;5;88m"
COLOUR = {"running": BLUE, "waiting": WAIT, "pass": GOOD, "warn": MEH, "stopped": MEH, "fail": BAD,
          "notrun": GREY, "skipped": GREY, "info": GREY}
HEAD = "\033[1;97;48;2;11;74;74m"   # (the board's header, deep teal #0B4A4A: what this run is, how to stop it)
SETUP_NOTHING = (3, 4)   # (callboard install-missing --dry-run with nothing it would do: nothing missing, or only what the person installs — setup.py's NOTHING_MISSING, YOURS_ONLY)
OK = ("pass", "notrun", "info")   # (what a section waiting on another counts as done well enough to go on)
BODY = {k: v.replace("[1;", "[") for k, v in COLOUR.items()}   # (the block under the header: the same colours, not bold)
# a bar's track: its block's colour darkened 30% toward black (blue #073F59, forest #004200, yellow #B27A00, red #5E0000,
# grey #3D3D3D), its cells in the block's text colour (white; black on yellow)
SHADE = {BLUE: "\033[48;2;7;63;89m", GOOD: "\033[48;2;0;66;0m", MEH: "\033[48;2;178;122;0m", BAD: "\033[48;2;94;0;0m",
         GREY: "\033[48;2;61;61;61m"}
TRACK = {k: SHADE[v] for k, v in COLOUR.items()}
# its cells in deep grey #2E2E2E on yellow (black there was as heavy as the counts' capsule beside it)
FILL = {k: "\033[38;2;46;46;46m" if v == MEH else "\033[97m" for k, v in COLOUR.items()}
# a run of tests' counts (callboard/progress.py's capsule): on a deep shade of its block's colour, the four at one depth —
# blue #0B3A52, green #0B3F0B, amber #5A3A00, red #520808, grey #2A2A2A
CAPSULES = {BLUE: "\033[48;2;11;58;82m", GOOD: "\033[48;2;11;63;11m", MEH: "\033[48;2;90;58;0m", BAD: "\033[48;2;82;8;8m",
            GREY: "\033[48;2;42;42;42m"}
CAPSULE = {k: CAPSULES[v] for k, v in COLOUR.items()}
HEAD_CAPSULE = "\033[48;2;6;46;46m"   # (the header's tally likewise, on deep teal #062E2E)
ROWS = 3   # each section's lines, kept from the start
# The other gates' lights, at the end of a block's title row (and the header's, for the whole board): each gate's letter
# in the colour of its verdict on this same run (callboard/policy.py's lights), in a capsule like the counts' — green
# passes there, yellow warns, red would stop it, pale only a note; a grey letter where it isn't known (not yet, or a
# check that doesn't say), a grey dot where the check isn't that gate's
GATE_ORDER = ("dev", "stable", "release")
NOTE = "\033[1;38;2;214;214;214m"   # (bold, as every lit letter is)
LIGHT = {"pass": PASSED, "warn": WARNED, "fail": FAILED, "info": NOTE, "notrun": NOTE}
WORSE = ("fail", "warn", "", "?", "notrun", "info", "pass", "-")
SETTLED = ("fail", "warn", "info")   # (a light a check that still runs has said already: the end can only be as bad, or worse — callboard/policy.py's EARLY)
RANK = {"pass": 0, "info": 1, "warn": 2, "fail": 3}   # (a gate's light as it can only go, in one run: never back to better)   # (the whole board's light at a gate: the worst of its blocks')


BUSY = "\033[1;38;2;125;175;235m"   # (a light while its check runs: the blue of a block at work)


GATE_WORD = {"dev": "Dev", "stable": "Stable", "release": "Release"}
SHORT = {"pass": "Pass", "fail": "Fail", "warn": "Warn", "info": "Note", "notrun": "Skip", "skipped": "Skip", "waiting": "Wait", "running": "Run",
         "stopped": "Stop", "-": "–"}   # (how the gate looked at as is said in the capsule: four letters, so nothing moves)


def gate_box(gates: tuple[str, ...], lights: dict[str, str], bg: str, at: str = "", busy: bool = False, word: str = "", words: dict[str, str] | None = None) -> tuple[str, int]:
    """The lights' capsule for those gates, and how wide it reads: " D P M R " on ``bg``, each a letter in the colour
    ``lights`` has its gate at — every row the same width, the gate the board is looked at as (``at``; the header names
    it) a letter like the rest: its block's status says how it stands there. ("", 0) with no gates to show."""
    if not gates:
        return "", 0
    # (a dash where the check isn't that gate's; while it runs, what it has found there already settled in its colour at
    # once — a failure, a warning, a note can't be taken back by the end — and blue for the rest, a pass so far never
    # green before its end (the page's dots likewise); grey for a grey conclusion: not run, or not known)
    def colour(light: str) -> str:
        return LIGHT[light] if light in SETTLED else BUSY if busy else LIGHT.get(light, ZERO)
    cells = [f"{ZERO}–" if lights.get(g) == "-" else f"{colour(lights.get(g, ''))}{(words or GATE_WORD).get(g, g)[0].upper()}" for g in gates]
    wide = 2 * len(gates) + 1
    return f"{bg} {' '.join(cells)} ", wide
SKIP = re.compile(r"^(\S+) skipped: (.+)$", re.S)   # (a test skipped, as a runner says it: its name, then why)
FAILURE = re.compile(r"^FAIL: (\S+): (.+)$", re.S)   # (a test failed, as a runner says it: its name, then its cause — unittests.cause)
NAMED = 6   # (the most tests a folded issue names: the rest counted — its fix runs them all)


def skip_key(i: dict) -> tuple | None:
    """What a skipped test's issue shares with the others skipped for the same reason (None: not one of them)."""
    m = SKIP.match(i["text"])
    return (i["level"], m.group(2), i.get("fix", ""), i.get("where", "")) if m else None


def fail_key(i: dict) -> tuple | None:
    """What a failed test's issue shares with the others that failed of the same cause (None: not one of them): not
    its fix, each test's own — the folded one's runs them all (``rerun``)."""
    m = FAILURE.match(i["text"])
    return ("FAIL", i["level"], m.group(2), i.get("where", "")) if m else None


def issue_key(i: dict) -> tuple:
    """What makes an issue the same one: said once above the board, however many times it's found."""
    return (i["level"], i["text"], i.get("fix", ""), i.get("where", ""))


def named(names: list[str]) -> str:
    """Which tests a folded issue is: their class said once when they share it, the first NAMED of them and how many
    more — twenty page tests are one line to read, not twenty."""
    heads = {x.rsplit(".", 1)[0] for x in names if "." in x}
    same = len(heads) == 1 and all("." in x for x in names)
    shown = [x.rsplit(".", 1)[1] for x in names] if same else list(names)
    more = len(shown) - NAMED if len(shown) > NAMED + 1 else 0
    listed = ", ".join(shown[: len(shown) - more]) + (f" and {more} more" if more else "")
    return f"{heads.pop()}: {listed}" if same else listed


def rerun(names: list[str], fixes: list[str]) -> str:
    """The one command that runs the tests of a folded failure again: each test's own fix with its name at the end
    (python3 -m unittest a.B.test_x) given all their names, or their class when they share one and there are more than a
    few; else the first one's (go test's, its pattern its own)."""
    prefixes = {f[: -len(n)] for f, n in zip(fixes, names, strict=True) if n and f.endswith(n)}
    if len(prefixes) != 1 or not all(f.endswith(n) for f, n in zip(fixes, names, strict=True)):
        return fixes[0] if fixes else ""
    prefix = prefixes.pop()
    heads = {x.rsplit(".", 1)[0] for x in names if "." in x}
    if len(names) > 3 and len(heads) == 1 and all("." in x for x in names):
        return prefix + heads.pop()
    return prefix + " ".join(names)


def folded(found: list[dict]) -> list[dict]:
    """The issues with the tests skipped for one reason as one of them, and the tests that failed of one cause: how
    many, why, and which ("more": their names, named), a failure's fix the one command that runs them all again —
    thirteen page tests without their tool, or twenty whose server didn't start, are one thing to know, not thirteen or
    twenty. Each where the first of its kind was; anything else as it is."""
    out: list[dict] = []
    groups: dict[tuple, list[tuple[str, str]]] = {}
    for i in found:
        key = skip_key(i) or fail_key(i)
        m = (SKIP if key and key[0] != "FAIL" else FAILURE).match(i["text"])
        if key is None or m is None:
            out.append(i)
            continue
        if key not in groups:
            groups[key] = []
            out.append({**i, "_key": key})
        groups[key].append((m.group(1), i.get("fix", "")))
    for n, grouped in enumerate(out):
        key = grouped.get("_key")
        if key is None:
            continue
        names = [x for x, _ in groups[key]]
        i = out[n] = {k: v for k, v in grouped.items() if k != "_key"}
        if len(names) > 1:
            failed = key[0] == "FAIL"
            i["text"] = f"{len(names)} tests {'failed' if failed else 'skipped'}: {key[2] if failed else key[1]}"
            i["more"] = named(names)
            if failed:
                i["fix"] = rerun(names, [f for _, f in groups[key]])
    return out


def issue_lines(title: str, found: list[dict]) -> list[str]:
    """A section's issues as they're listed, above the board as they're found (said there only: the Issues at the end count them): headed with
    whose they are and what they are ("Environment · warning", as what's told in full is: Section.heading), then one a
    line under it, a fix on its own line (to paste as it is). Those of one level in a row share a heading."""
    out: list[str] = []
    level = None
    for i in found:   # (what it was found on, when that isn't this machine: its fix runs it there)
        if i["level"] != level:
            level = i["level"]
            out.append(f"    {title} · {level}")
        out.append(f"      {i['text']}" + (f" · {i['where']}" if i.get("where") else ""))
        if i.get("more"):
            out.append(f"        {i['more']}")
        if i["fix"]:
            out.append(f"        {i['fix']}")
    return out


TITLE = 24   # a block's title column: its status starts after it (and the header's commit, under it)
SAID = {"waiting": "waiting", "running": "running", "pass": "passed", "warn": "check above", "notrun": "not run",
        "skipped": "skipped", "info": "done",
        "stopped": "stopped", "fail": "FAILED"}
def status(text: str) -> str:
    """A block's status as every block says it: in capitals, all of it ("STOPPED: CURRENT TESTS FAILED"). So it's kept
    short — a few words, no host, path or option that capitals would change; what explains it goes in its last line."""
    return text.upper()


ANSI = re.compile(r"\033\[[0-9;?]*[A-Za-z]|\033\][^\a]*\a")
WIDTH = 100     # (the board's widest; a narrower terminal gets a narrower board)
FRAME = 0.25    # seconds between redraws
SOONER_TIMEOUT = 20   # seconds a section's "sooner" command may take to say whether what it reads is kept already


def plain(text: str) -> str:
    """A line as it reads: colours gone, and of a line redrawn with \\r, what it ended as."""
    return ANSI.sub("", text.rsplit("\r", 1)[-1]).replace("\t", "  ").strip()


TOLD_WIDE = 240   # (the widest line of what's told that's put above the board: a test's 100 KB assertion, its start)
TOLD_LINES = 30   # (and the most lines of it: a traceback's end, where its cause is)
RULE = re.compile(r"^[=\-]{10,}$")   # (a runner's rule between its failures: ===… and ---…)


def trimmed(text: str, log: str = "") -> str:
    """What's told, as it's put above the board: the runner's rules gone, each line cut at TOLD_WIDE, and of more than
    TOLD_LINES its first line (whose it is) and its last ones (the traceback's end: where it failed, and why); where
    anything was left out, a last line says where all of it is (``log``: the section's output)."""
    kept = [x for x in text.split("\n") if not RULE.match(x.strip())]
    lines = [x if len(x) <= TOLD_WIDE else f"{x[:TOLD_WIDE]}… ({len(x) - TOLD_WIDE:,} more characters)" for x in kept]
    if len(lines) > TOLD_LINES - 1:
        lines = [lines[0], f"… {len(lines) - TOLD_LINES + 2} lines left out", *lines[-(TOLD_LINES - 3):]]
    if log and lines != kept:
        lines.append(f"(all of it: {log})")
    return "\n".join(lines)


def written(file: str) -> int | None:
    """When a file was last written (None: there's none, or no file named)."""
    try:
        return os.stat(file).st_mtime_ns if file else None
    except OSError:
        return None


class Section:
    """One section of the board: an integration's command, run in a shell of its own, its bars, what it said, and the
    state it ended in."""
    def __init__(self, spec: dict, logs: str):
        """A section as the plan gives it (``spec``: its id, title, command and what it waits for), its log kept in
        ``logs``."""
        self.id = spec["id"]
        self.title = spec["title"]
        self.cmd = spec["cmd"]
        self.cwd = spec.get("cwd") or os.getcwd()
        self.env = {str(k): str(v) for k, v in (spec.get("env") or {}).items()}
        self.after = list(spec.get("after") or [])
        self.follows = list(spec.get("follows") or [])
        self.sooner = dict(spec.get("sooner") or {})   # (what it reads, where it may be kept before those have ended: ``kept_already``)
        self.sooner_seen = written(str(self.sooner.get("file") or ""))   # (its file as last looked at: when it was written, None while there's
                                        # none. As the board starts: what an earlier run kept is never asked about, only what's written from here on)
        self.sooner_ok = False
        self.sooner_missed = False   # (its file written this run, and its command said no: it waits for what it follows to end, as it says)
        self.stop_with = list(spec.get("stop_with") or [])
        self.stoppable = bool(spec.get("stoppable"))
        self.not_run_rc = spec.get("not_run_rc")
        warn = spec.get("warn") or {}   # (optional) {"rc": 1, "note": "…"}: that exit code is a warning (orange), its output not printed
        self.warn_rc, self.warn_note = warn.get("rc"), warn.get("note")
        # (and other exit codes that are warnings too, each its own note: {"3": "not measured"})
        self.warn_more = {int(k): str(v) for k, v in (warn.get("more") or {}).items()}
        tell = spec.get("tell") or {}   # (optional) {"rc": 3, "note": "…"}: that exit code only tells (grey), the note its header's
        self.tell_rc, self.tell_note = tell.get("rc"), tell.get("note")
        # (optional) its last step, once every other section is done, it's ended in a warning and none has failed, on a
        # terminal: an action of its own run as a step (blue: "doing", its bar's label "label") — callboard's review page,
        # open until it's closed — then its own check again ("check", with "env"), which gives its end state; Enter skips it
        self.finale: dict = dict(spec.get("finale") or {})
        self.final_phase = 0   # 0 not yet, 1 the action, 2 the check again, 3 done (or skipped)
        self.kept: tuple = ()  # (its note and last line before the action: what a skip puts back)
        self.upkeep = bool(spec.get("upkeep"))
        self.doing = spec.get("doing")   # (what its header says while it's under way, for "running")
        self.info = spec.get("info")   # (a section that only tells: grey when it's done, this its header)
        self.aside = str(spec.get("aside") or "")   # (a check that isn't the focus gate's: run for the other gates' lights, its block grey, this its header)
        self.lit = bool(spec.get("lights"))   # (a check: its title row ends with the other gates' lights)
        self.gates: tuple[str, ...] = ()      # (the gates those are: every one but the one the board is looked at as — Board sets it)
        self.lights_why: dict[str, str] = {}   # (a gate whose light isn't known, "?": why, as the check said)
        self.words: dict[str, str] = {}       # (each gate's word: its letter is the light's — Board sets it)
        self.own = ""                         # (the board's focus: the gate it ran as)
        self.view = ""                        # (another gate the board is looked at as, g: its block drawn as that gate holds it; "" as it ran)
        # how each gate holds what it found: "-" for the gates it isn't one of, the rest from progress.lights once it has its result
        self.lights: dict[str, str] = {str(g): "-" for g in spec.get("not_at") or ()}
        self.then: dict = dict(spec.get("then") or {})
        self.key = dict(spec.get("key") or {})   # (its key, while the board runs: {"key", "cmd", "cwd", "does", "opens"})
        self.page = str(spec.get("page") or "")[:1]   # (its letter: the UI at its page, while the board runs)
        self.go = dict(spec.get("go") or {})   # (its key, once it has told: it runs again as the go command)
        self.gone = False   # (its go key has been pressed: it's that command now)
        self.helper: subprocess.Popen | None = None   # (what its key started)
        self.live = False   # (the board is running and reads keys: its key works)
        self.why = ""       # (its key's command's errors, a file)
        self.key_said = ""  # (why its key's command didn't start: its last line)
        self.opened = ""    # (how its key's page stands, in its header: "is open", "has closed", "didn't open")
        self.state = "waiting"
        self.note = ""                # (why it's waiting, stopped or not run)
        self.status_note = ""         # (what the tool said its result is, progress.status: the note for warn and info)
        self.told_doing = ""          # (what its tool says it's doing, while it is, progress.doing: "following another run")
        self.rc: int | None = None
        self.proc: subprocess.Popen | None = None
        self.started: float | None = None
        self.ended: float | None = None
        self.cpu: float | None = None   # (the processor seconds its commands used, once they've ended: ``reaped``)
        self.bars: dict[str, Progress] = {}
        self.last = ""
        self.buf = b""
        self.log = os.path.join(logs, f"{self.id}.log")
        # (kept open while it runs, each line written as it comes: the callboard UI reads the file as the block runs, and a
        # run stopped short — Ctrl-C — keeps what was printed)
        self.out = open(self.log, "w", buffering=1, encoding="utf-8", errors="replace")  # noqa: SIM115
        self.phase = 0                # 1: its "then" command
        self.reported = False         # (what it had to say beyond its block: said)
        self.telling: list[str] = []  # (failures said as they came, not yet put above the board)
        self.told_above: list[str] = []   # (those already put above it: in its output too, not said again at its end)
        self.owed_said = False        # (ended red or orange with nothing found said at that level: its result said as one, once)
        self.first = ""               # (the dependencies: the first line of the command that counts)
        self.looked = ""              # (the first line of its first step's)
        self.then_work: int | None = None   # (what its second step has to do, as its first said: 0, it isn't run)
        self.then_failed = False            # (its second step failed, and said so: then's fail_note)
        self.issues: list[dict] = []        # (what it found, as it said: {"level", "text", "fix"} — dev/progress.issue)
        self.skipsaid: set[tuple] = set()   # (why tests were skipped, or failed, as said above the board already: once a reason)
        self.issuesaid: set[tuple] = set()  # (each issue said above the board already: found again (its check run again), not said again)
        self.fresh: list[dict] = []         # (those of them not yet said above the board: said at the next frame, as they're found)
        self.said: str | None = None   # (what the tool said came of it, for the line under its bar: dev/progress.said)

    @property
    def done(self) -> bool:
        """Whether it's over: ended in any state but waiting or running."""
        return self.state not in ("waiting", "running")

    @property
    def failing(self) -> bool:
        """Whether it has failed, or will: ended red, or still running with a failure on one of its bars (a test of the
        suite's failed). What waits on it, or stops with it, needn't wait for the rest."""
        return self.state == "fail" or (self.state == "running" and any(b.bad for b in self.bars.values()))

    def failed_note(self) -> str:
        """What a section it held up or stopped says of it: "Current Tests failed", or "Current Tests failing" (a test of
        it has failed, and it runs on)."""
        return f"{self.title} failed" if self.state == "fail" or not self.bars else f"{self.title} failing"

    @property
    def shown(self) -> str:
        """The state its block is drawn in: red when its key's command failed (the review page didn't open), however it
        went itself (its result stays what it was); while it runs, red from its first failure and orange from its first
        warning (a run of tests' bar: it needn't end for its colour to say so); once passed, orange when it printed
        warnings (its result a pass all the same)."""
        if self.key_said:
            return "fail"
        if self.viewed:
            return self.viewed[0]
        if self.state == "running" and self.failing:
            return "fail"
        if self.settled:   # (its first step's result, a warning or a failure, while its second runs or waits: said now)
            return self.settled
        if self.state in ("running", "pass") and self.warned:
            return "warn"
        return self.state

    @property
    def viewed(self) -> tuple[str, str] | None:
        """Looked at as another gate (g), a check that's done: the state that gate holds it in, and how its header says
        so — its light there, nothing run again. Grey where it isn't that gate's, or the check doesn't say. None as it ran."""
        if not (self.view and self.lit and self.done):
            return None
        light = self.lamps.get(self.view, "")
        if light in LIGHT or light == "notrun":
            return light, SAID[light]
        return "info", f"not at {self.view}" if light == "-" else f"not known at {self.view}"

    @property
    def settled(self) -> str:
        """A warning or a failure its run has found already, while it still has a step to go: its first step's result
        (the looks waiting, while the sample is made) —
        a result its second step can't make better, so its block and its letter say it now, not once it all ends. ""
        when it's done, in its first step, or its first step found nothing wrong."""
        if self.done or self.phase != 1 or self.aside or self.info is not None or self.upkeep:   # (the dependencies' second step says their result again: moved, they may be current)
            return ""
        rc = self.rc
        if not rc:
            return ""
        if (self.warn_rc is not None and rc == self.warn_rc) or rc in self.warn_more:
            return "warn"
        if rc in (self.tell_rc, self.not_run_rc):
            return ""
        return "fail"

    @property
    def lamps(self) -> dict[str, str]:
        """Its lights, with the focus gate's the state it ended in (a check that doesn't say its lights has that one) —
        or, still running with a failure (``failing``), red there already: its block is red by it, and a failure can't
        get better by the end. The other gates' stay to come (blue) until it says them: their rules may hold it otherwise. (A
        check says, at its first failure, the gates that already fail it: those are red then too — policy.lit's early.)"""
        if self.own and not self.aside:
            now = self.state if self.done else "fail" if self.failing else self.settled or ("warn" if self.state == "running" and self.warned else "")
            if now:   # (a warning found while it runs, or its first step's: orange now, as its block is — it can only get worse)
                return {**self.lights, self.own: now}
        return self.lights

    @property
    def held(self) -> str:
        """Its state as the board is looked at: that gate's (``viewed``), else its own."""
        return self.viewed[0] if self.viewed else self.state

    @property
    def warned(self) -> int:
        """The warnings its run of tests printed (its bar's count): 0 for anything else."""
        return sum(b.warned for b in self.bars.values() if b.tests)

    @property
    def keyed(self) -> bool:
        """Whether its key does something now: while the board runs, however the section stands — still waiting or
        running (the board loading), or done — so its page opens at any time, not only once it has warned."""
        return bool(self.key) and self.live

    def heading(self, where: str = "", level: str = "error") -> str:
        """Whose what's told above the board is, and what it is: its section's title, its level (an error, a warning or
        a notice: progress.tell's), and what it ran on when that isn't this machine (``where``, as the tool said it) —
        "Previews · error · Python 3.16.0a1 image (plex-cache:future)"."""
        return " · ".join(x for x in (self.title, level if level in LEVELS else "error", where) if x)

    def owed(self) -> list[dict]:
        """What a section that ended red or orange still owes the board: its result as an issue at that level, when
        nothing it found was said at it (a tool that reports outside the shared code, or only counts) — so no block is
        ever red or orange with nothing said of it, whose it is and what it is. [] for any other."""
        # (orange too for a run of tests that passed and printed warnings: its bar's count, with none of them said)
        level = {"fail": "error", "warn": "warning"}.get(self.state, "warning" if self.state == "pass" and self.warned else "")
        if not self.done or not level or any(i["level"] == level for i in self.issues):
            return []
        if level == "warning" and self.issues:   # (orange for what it did say, a notice held as one: nothing owed)
            return []
        last = self.said or self.last   # (a tool that said nothing under its bar, "": what it printed last)
        if self.state == "pass":
            last = ""   # (its result line says it passed: what's owed is its note, "passed · 3 warnings")
        text = last or (f"failed and printed nothing (exit {self.rc}: {self.cmd})" if level == "error" else status(self.note or SAID[self.state]).lower())
        return [{"level": level, "text": text, "fix": ""}]

    @property
    def goes(self) -> bool:
        """Whether its go key works now: the board running on a terminal, the section done telling, not pressed yet."""
        return bool(self.go) and self.live and not self.gone and self.state == "info"

    def go_now(self):
        """Its go key: it runs again, as the go command (its own block, blue, then green or red), once "after" have passed."""
        self.gone, self.info, self.cmd = True, None, str(self.go["cmd"])
        self.cwd = self.go.get("cwd") or self.cwd
        self.env.update({str(k): str(v) for k, v in (self.go.get("env") or {}).items()})
        self.after = [str(x) for x in self.go.get("after") or []]
        self.doing = self.go.get("doing") or self.doing
        self.state, self.note, self.rc, self.said, self.last, self.bars, self.status_note = "waiting", "", None, None, "", {}, ""
        self.told_doing = ""
        self.started = self.ended = self.cpu = None
        self.reported = False
        self.out.write(f"\n==> {self.go.get('does') or 'go'}: {self.cmd}\n")

    def press(self, tty: int):
        """Its key: its command, on the terminal (the board's stdin and stdout: the review page won't open without
        one) in a session of its own, so it stays open after the board, and Enter or Ctrl-C on the board don't reach it."""
        if self.helper is not None and self.helper.poll() is None:
            return
        env = {k: v for k, v in os.environ.items() if k != MODE_VAR}
        self.why = self.log[: -len(".log")] + ".key.log"   # (what it says if it can't start: its header says it)
        with open(self.why, "w", encoding="utf-8") as why:
            self.helper = subprocess.Popen(["bash", "-c", self.key["cmd"]], cwd=self.key.get("cwd") or self.cwd, env=env,
                                           stdin=tty, stdout=tty, stderr=why, start_new_session=True)
        self.opened, self.key_said = "is open", ""

    def helped(self):
        """Its key's command, once it has ended: said in its header."""
        if self.helper is None or self.helper.poll() is None:
            return
        rc, self.helper = self.helper.returncode, None
        said = ""
        try:
            with open(self.why, encoding="utf-8", errors="replace") as fh:
                said = next((plain(x) for x in reversed(fh.read().splitlines()) if plain(x)), "")
        except OSError:
            pass
        self.opened = "has closed" if rc == 0 else "didn't open"
        self.key_said = "" if rc == 0 else said or f"(exit {rc})"   # (why, in its last line)

    def start(self, cmd: str, cwd: str | None = None, more: dict | None = None):
        """Its command started (or a last step's, ``cmd`` in ``cwd``), in a process group of its own, its output read as
        it comes; ``more``: the environment laid over its own."""
        # (and where its tool writes its detail for its page in the callboard UI: callboard/progress.py's detail, in the record)
        detail = os.path.join(os.path.dirname(os.path.dirname(self.log)), "detail", f"{self.id}.json")
        # (CALLBOARD_HOME, and the install on Python's path and its callboard first on PATH: a project's own tools use this install's code)
        # (laid over in this order, the block's own last: its PATH, say — a project's .venv first — over the install's)
        env = {**os.environ, MODE_VAR: "feed", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1", "CALLBOARD_DETAIL": detail,
               **home.env(), **self.env, **(more or {})}
        self.proc = subprocess.Popen(["bash", "-c", cmd], cwd=cwd or self.cwd, env=env, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        os.set_blocking(self.proc.stdout.fileno(), False)  # type: ignore[union-attr]
        self.state = "running"
        self.note = ""
        if self.started is None:
            self.started = time.time()

    def take(self, chunk: bytes):
        """Output as it came from its command: each whole line read, and a bar redrawn with no newline yet kept as its
        latest state."""
        self.buf += chunk
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            self.line(line.decode("utf-8", "replace"))
        # (a bar redrawn with \r and no newline yet: its latest state still shows)
        if self.buf and b"\x1e" not in self.buf:
            text = plain(self.buf.decode("utf-8", "replace"))
            if text:
                self.last = text

    def line(self, text: str):
        """One line of its output: a record the shared code wrote (a bar, a status, an issue, a failure told) taken as
        that, anything else logged and kept as its last line."""
        rec = record(text)
        if rec is not None and "said" in rec:   # (the line under its bar: what came of it, as the tool puts it)
            self.said = str(rec["said"])
        if rec is not None and isinstance(rec.get("status"), str):   # (the note beside its title, once done: the tool's word)
            self.status_note = rec["status"]
            return
        if rec is not None and isinstance(rec.get("lights"), dict):   # (how every gate holds what it found: the letters on its title row)
            # (a gate's light never goes back to better in one run: what was found can't be taken back — a check that
            # said it early, or one run in parts, each saying its own lights, is held there at the worst any part said)
            for k, v in rec["lights"].items():
                was = self.lights.get(str(k), "")
                if not (was in RANK and str(v) in RANK and RANK[str(v)] < RANK[was]):
                    self.lights[str(k)] = str(v)
            self.lights_why = {str(k): str(v) for k, v in (rec.get("why") or {}).items()} if isinstance(rec.get("why"), dict) else {}
            return
        if rec is not None and isinstance(rec.get("issue"), dict):   # (something it found: said now, as it comes, once; the board's Issues at the end count it)
            # (every tool's findings, the one way: no finding waits for the run's end, with a terminal or without)
            self.issues.append({k: str(rec["issue"].get(k) or "") for k in ("level", "text", "fix", "where")})
            self.fresh.append(self.issues[-1])
            kept = str(rec["issue"].get("log") or "").rstrip("\n")
            if kept:   # (and as the tool's own output has it, in its log: said already, so not again at its end)
                self.out.write(kept + "\n")
                self.told_above.append(kept)
            return
        if rec is not None and isinstance(rec.get("tell"), str):   # (what there is to read of one, in full, as it comes: said now)
            # (headed with whose it is, what it is, and what it ran on when the tool said: no block beside it says so)
            told = f"{self.heading(str(rec.get('where') or ''), str(rec.get('level') or 'error'))}\n{rec['tell']}"
            # (above the board, what there is to read of it, trimmed: no line wider than a few of the terminal's, no more
            # than a screenful — the whole of it in its output as it came, the log the callboard UI shows: trimmed())
            self.telling.append(trimmed(told, self.log))
            self.told_above.append(told)
            self.out.write(told + "\n")
            return
        if rec is not None and isinstance(rec.get("doing"), str):   # (what its header says while it's under way, as its tool says now: "" its own)
            self.told_doing = rec["doing"]
            return
        if rec is not None and isinstance(rec.get("then"), int):   # (what its second step has to do: 0, nothing)
            self.then_work = rec["then"]
            return
        if rec is not None:
            name = str(rec.get("bar") or "main")
            bar = self.bars.pop(name, None) or Progress(0, tty=True, feed=False, bar=name)
            self.bars[name] = bar   # (the last one moved is the one shown)
            bar.apply(rec)
            return
        self.out.write(text + "\n")
        shown = plain(text)
        if shown:
            self.last = shown
            if self.upkeep and self.phase == (1 if self.then else 0) and not self.first:
                self.first = shown
            if self.upkeep and self.phase == 0 and not self.looked:
                self.looked = shown   # (the first step's first line: what counts when it's the only step)

    def finished(self, rc: int):
        """Its command ended with ``rc``: the rest of its output read, and its state (pass, warn, fail, info) from the
        exit code, or its last step's next phase."""
        if self.buf:
            self.line(self.buf.decode("utf-8", "replace"))
            self.buf = b""
        self.release()
        if self.state in ("stopped", "skipped"):
            self.rc = rc
            self.halt()   # (what it said as it went down: still not at work)
            return
        if self.final_phase == 1:   # (its action done: its check again next, the end state its)
            self.final_phase, self.phase, self.state = 2, 2, "waiting"
            self.issues, self.owed_said = [], False   # (what it found is its check's again: said as that run finds it)
            return
        if self.final_phase == 2:
            self.final_phase = 3
        if self.then and self.phase == 0 and self.then_work == 0:   # (nothing for the second step: it ends with the first)
            self.then, self.first = {}, self.first or self.looked
        if self.then and self.phase == 0:   # (the first command's end: the second waits its turn, its output the log)
            self.phase = 1
            self.state = "waiting"
            self.bars = {}   # (the second step's bars its own)
            self.rc = rc
            self.out.close()
            self.log = self.log[: -len(".log")] + ".then.log"
            self.out = open(self.log, "w", buffering=1, encoding="utf-8", errors="replace")  # noqa: SIM115
            return
        if self.phase == 1 and not self.upkeep:   # (a second step after one with a result of its own: the first's stands —
            if rc != 0 and self.then.get("fail_note"):   # the looks still waiting, the sample not made: said, not failed)
                self.then_failed, rc = True, self.rc if self.rc is not None else rc
            elif rc == 0 and self.rc:
                rc = self.rc
        self.rc = rc
        self.ended = time.time()
        if self.info is not None:   # (a section that only tells: its header the same, red when its command failed)
            self.state, self.note = "info" if rc == 0 else "fail", str(self.info)
        elif self.upkeep:   # (its first line is the word; its exit code, what callboard.toml holds that as: callboard/upkeep.py's verdict)
            self.state = {"current": "pass", "behind": "warn", "moved": "info", "cves": "warn"}.get(self.first, "skipped")
            if self.state != "skipped" and rc in (1, 3, 4):   # (what callboard.toml holds that as, when its exit code says: fail, a note, a warning)
                self.state = {1: "fail", 3: "info", 4: "warn"}[rc]
            self.note = self.status_note or {"current": "up to date", "behind": "new versions upstream", "moved": "new versions · nothing to do",
                                             "cves": "up to date · CVEs to act on"}.get(self.first, "not checked")   # (the box, above)
            self.last = ""
        elif rc == 0:
            self.state = "pass"
            if self.final_phase == 3 and self.finale.get("pass_note"):   # (after its last step: "all approved")
                self.note = str(self.finale["pass_note"])
            elif self.warned:   # (its tests passed, with warnings: said, in orange)
                self.note = f"passed · {counted(self.warned, 'warning')}"
        elif self.warn_rc is not None and rc == self.warn_rc:   # (its block says it all: the line it said, the note)
            self.state = "warn"
            self.note = self.status_note or self.warn_note   # (its key: in the header's keys, and its last line)
        elif rc in self.warn_more:
            self.state = "warn"
            self.note = self.warn_more[rc]
        elif self.tell_rc is not None and rc == self.tell_rc:   # (nothing wrong, only how things stand: its last line says)
            self.state = "info"
            self.note = self.status_note or self.tell_note
        elif self.not_run_rc is not None and rc == self.not_run_rc:
            self.state = "notrun"
        else:
            self.state = "fail"
        if self.aside and self.info is None:   # (not the focus gate's: nothing it found is held here — grey, and said so; its lights say the rest)
            if self.state in LIGHT:
                self.lights.setdefault("dev", self.state)   # (run by hand's rules: how it ended is the development gate's light)
            self.state, self.note = "info", self.aside

    def release(self):
        """Its process is done with: the pipe it wrote to closed (left open, it warns when it's dropped), and forgotten."""
        if self.proc is not None and self.proc.stdout is not None:
            self.proc.stdout.close()
        self.proc = None

    def halt(self):
        """Its bars once it's stopped part way: nobody at work on them (no workers, no ticking), and the step it was at
        said as where it stopped ("stopped at build ffmpeg 2/4: …"), not as one still under way."""
        for b in self.bars.values():
            b.workers, b.since = None, None
            if b.label and not b.label.startswith("stopped at "):
                b.label = f"stopped at {b.label}"

    def stop(self, note: str, state: str = "stopped"):
        """Ended before its end: stopped (Enter: orange), or skipped (another's failure made it pointless: grey)."""
        if self.proc is not None:
            self.state = state
            self.note = note
            stop_group(self.proc)
            self.halt()
        elif self.state == "waiting":
            self.state = state
            self.note = note
        self.ended = self.ended or time.time()

    # ------------------------------------------------------------- drawing
    def lines(self, width: int, widths: tuple[int, int] | None = None) -> list[str]:
        """Its block: always ROWS lines, all in its colour (so nothing moves as it fills in) — the header (what it is, how
        it stands, its time), its bar (the one it moved last: the future tests' build, then their tests) and the last line
        it printed (once it's done, its result). Its bar's capsule drawn to ``widths`` (the board's widest: Board.widths), or
        its own."""
        took = ""
        if self.started is not None:
            secs = int((self.ended or time.time()) - self.started)
            took = f"{secs // 60}:{secs % 60:02d}"
        said = status(self.note or SAID[self.state])
        if self.doing and not self.done and not self.note:   # (what it's doing: its status while it runs)
            said = status(self.doing)
        if self.told_doing and self.state == "running" and not self.note:   # (its tool's own word for it, while it is)
            said = status(self.told_doing)
        if self.phase == 1 and self.state == "running" and self.then.get("doing"):   # (its second step's, likewise)
            said = status(self.then["doing"])
        if self.final_phase in (1, 2) and not self.done:   # (its last step's: the action, then its check again)
            said = status(self.finale.get("doing" if self.final_phase == 1 else "checking", "running"))
        if self.then_failed and self.done:
            said = status(self.then["fail_note"])
        if self.viewed:
            said = status(self.viewed[1])
        between = self.state == "waiting" and self.phase == 1 and bool(self.then.get("after"))   # (the second waits for the checks)
        if between:
            said = status("waiting: checks")
        if self.opened:   # (its key's page, however the section stands: "running: the audits page is open")
            said += status(f": {self.key.get('opens', 'it')} {self.opened}")
        title = str(self.go.get("title") or self.title) if self.goes else self.title   # (its go key's name for it, while the key works: "Tour Push: nas", p underlined)
        left = f"  {title:<{TITLE}}{said}" if len(title) < TITLE else f"  {title}  {said}"
        shown = [b for b in self.bars.values() if (b.done or b.label) and not between]   # (one reset to nothing to do, or none at work: not shown)
        busy = self.state == "running" and not between
        if busy and not shown:   # (at work, and its tool has counted nothing: a bar all the same — progress.Progress.waiting)
            stand = Progress(0, tty=True, feed=False)
            stand.since = self.started
            shown = [stand]
        n = shown[-1].workers if shown else 0
        if n and took:   # (its workers before its time, a dot between the two: the row's facts, left to right)
            last = shown[-1]
            # (at work, where its tool says: how many of its workers work now over how many the run has now — its
            # share of the computer's, with other runs under way: "5/6 workers"; once done, the most of them that were
            # at work at once — a run that never got past 1/12 ran with "1 worker" — or, where its tool never said
            # how many worked, the workers it had)
            at_work = counted(last.busy, "worker", of=last.has) if busy and last.busy is not None and last.has is not None else ""
            took = f"{at_work or counted(n if busy or not last.peak else last.peak, 'worker')} · {took}"
        room = width - len(took) - 3
        box, boxed = gate_box(self.gates if self.lit else (), self.lamps, CAPSULE[self.shown], self.view or self.own, busy=self.state == "running",   # (its letters blue while it's at work; dim while it waits, as when it's done)
                               word=SHORT["-"] if (self.aside and not self.view and self.done) or self.lamps.get(self.view or self.own) == "-" else SHORT.get(self.shown, ""), words=self.words)
        if boxed and room - boxed < TITLE + 12:   # (a terminal too narrow for both: the status stays)
            box, boxed = "", 0
        if room < TITLE + 12 and " · " in took:   # (narrower yet: the time alone)
            room += len(took)
            took = took.rsplit(" · ", 1)[1]
            room -= len(took)
        if boxed:
            room -= boxed
        left = left[:room] if len(left) > room else left
        letter = str(self.go.get("key", "")) if self.goes and self.go.get("title") else self.page if self.page and self.live else self.key.get("key", "") if self.keyed else ""
        if letter:   # (its letter underlined in its title: pressed, it opens a page — put in after the padding, so nothing moves)
            at = underlined(title, letter)
            if at >= 0:
                left = left[: 2 + at] + "\033[4m" + left[2 + at] + "\033[24m" + left[3 + at:]
        pad = " " * (room - len(ANSI.sub("", left)))
        # (its time, then every gate's light: the capsule the row's last thing, against the board's right edge)
        head = f"{COLOUR[self.shown]}{left}{pad}  {took} {box}{OFF}" if boxed else f"{COLOUR[self.shown]}{left}{pad} {took}  {OFF}"
        bar = ""
        if shown:
            # (on its block's track, in its text colour; a failure count red while it runs, the block's own once done)
            # its counts on the right, against the board's edge under the gates' lights (the bar's label cut short first)
            label = shown[-1].label
            if self.final_phase == 1 and self.finale.get("label"):   # (what's under way, while it is: the page open, say)
                shown[-1].label = str(self.finale["label"])
            bar = shown[-1].render(width, TRACK[self.shown], FILL[self.shown], "" if self.done else RED, CAPSULE[self.shown], widths, indent=2, timer=False, edge=True,
                                   busy=busy).replace(DIM, "")
            shown[-1].label = label
        # its last line: what the tool says of it; while it runs with a bar, nothing else (the bar says how it goes:
        # no stray line, a warning on stderr say — that's kept for the failure printout); once done, what it printed last
        # (stopped or skipped part way, likewise: what it printed last is where it was, not a result)
        last = self.said if self.said or (self.said is not None and not self.done) else "" if self.upkeep or (self.bars and (not self.done or self.state in ("stopped", "skipped"))) else self.last
        if self.keyed and self.state == "warn" and self.key.get("line") and ": " in last:   # (warned, its key working: the key, not the command)
            last = last.rsplit(": ", 1)[0] + ": " + self.key["line"]
        last = self.key_said or last
        while len(last) > width - 6 and " · " in last:   # (a result line's facts: the last, the least, left off first)
            last = last.rsplit(" · ", 1)[0]
        text = f"    {last}" if len(last) <= width - 6 else f"    {last[: width - 7]}…"
        return [head, *(self.row(x, width) for x in (bar, text))]

    def row(self, text: str, width: int) -> str:
        """A line of the block: on its colour all the way across (a colour the text sets put back after it ends)."""
        body = BODY[self.shown]
        pad = width - len(ANSI.sub("", text))
        return body + text.replace(OFF, OFF + body) + " " * max(0, pad) + OFF


def fit(header: list[str], blocks: list[tuple[Section, list[str]]], room: int) -> list[str]:
    """The board's lines, in ``room`` lines at most: the terminal's height, less the line the cursor waits on. The board is
    drawn again over itself by going back up the lines it took, and a terminal goes back up no further than its top line:
    a board taller than the screen would leave a copy of itself in the scrollback at every frame. So it gives up room, a
    little at a time, until it fits — the blank lines between the blocks first, then the lines under a block that's done
    and passed (its header says so), then under every block but the ones running or failed, then under all of them; and
    at last, how many blocks didn't fit, in a line of its own."""
    def joined(parts: list[list[str]], gaps: bool) -> list[str]:
        out = list(header)
        for b in parts:
            out += ([""] if gaps and out else []) + b
        return out
    full = [b for _, b in blocks]
    tries = [joined(full, True), joined(full, False)]
    quiet = {"pass", "info", "skipped", "notrun", "stopped"}
    tries.append(joined([b[:1] if s.done and s.state in quiet else b for s, b in blocks], False))
    tries.append(joined([b if s.state in ("running", "fail") else b[:1] for s, b in blocks], False))
    tries.append(joined([b[:1] for _, b in blocks], False))
    for t in tries:
        if len(t) <= room:
            return t
    t, left = tries[-1], len(tries[-1]) - max(room, 1) + 1
    return [*t[: max(room, 1) - 1], f"  … {left} more below: a taller terminal shows them"]


def quoted(text: str) -> str:
    """A path or word as one argument on a bash command line."""
    import shlex
    return shlex.quote(text)


def underlined(title: str, letter: str) -> int:
    """Where a section's letter is underlined in its title: at the start of a word when it begins one ("Current Tests",
    c; "Security Audit", a), else its first occurrence ("Wardrobe", r); -1 when it isn't in it."""
    low = title.lower()
    for i, ch in enumerate(low):
        if ch == letter.lower() and (i == 0 or low[i - 1] == " "):
            return i
    return low.find(letter.lower())


def reaped(proc: subprocess.Popen) -> tuple[int, float | None]:
    """A section's command, ended: its exit code, and the processor seconds it used — its own and those of every process
    it started and waited for (user and system: what the run cost the computer, beside how long it took; work done
    elsewhere — in Docker's VM — isn't the command's, and isn't counted). None where the system doesn't say (the command
    waited for already, or no wait4 here): the code alone, as ever."""
    if proc.returncode is None and hasattr(os, "wait4"):
        try:
            _, status, used = os.wait4(proc.pid, 0)
        except OSError:
            return proc.wait(), None
        proc.returncode = os.waitstatus_to_exitcode(status)
        return proc.returncode, used.ru_utime + used.ru_stime
    return proc.wait(), None


def stop_group(proc: subprocess.Popen):
    """SIGTERM to its process group (tests/run.py then says how far it got), SIGKILL 2 s later if it's still there."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except OSError:
        return
    end = time.time() + 2
    while proc.poll() is None and time.time() < end:
        time.sleep(0.05)
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        pass


class Board:
    """The board: every section of the plan run at once (each when what it waits for is done), drawn on a terminal frame
    by frame, and the keys it takes."""
    def __init__(self, plan: list[dict] | dict, logs: str, tty: bool):
        """The board for ``plan`` (its sections, header and keys), the logs in ``logs``, drawn on a terminal when
        ``tty``."""
        if isinstance(plan, list):
            plan = {"sections": plan}
        self.header = [str(x) for x in plan.get("header") or []]   # (the board's own block on top: what this run is)
        self.commit = str(plan.get("commit") or "")   # (the commit checked: after the header's first line)
        self.offered = [dict(k) for k in plan.get("keys") or []]   # (the keys the board says under it: Enter)
        self.ui_open = bool(os.environ.get("CALLBOARD_UI_OPEN"))   # (started from the callboard UI, drawn on its terminal: it's open already)
        self.ui = dict(plan.get("ui") or {})   # (the callboard UI: the hub's key opens its hub, a section's letter its page)
        self.hub_key = str(plan.get("hub_key") or "u")[:1]
        self.record = os.path.dirname(logs)    # (the run's record: the plan and results, each section's log, and state.json)
        self.ui_proc: subprocess.Popen | None = None   # (the UI, once a key opened it from here)
        self.written = ""        # (state.json as last written: written again only when it changed)
        self.touched = 0.0       # (when it was last written or touched)
        self.started: float | None = None   # (its timer, on the header's right: from the start until the last section ends)
        self.ended: float | None = None
        self.sections = [Section(s, logs) for s in plan["sections"]]
        self.by_id = {s.id: s for s in self.sections}
        said = plan.get("gates") if isinstance(plan.get("gates"), dict) else None   # (the project's gates and their words: Dev, Stable, Release — or all three)
        self.words = {str(k): str(v) for k, v in said.items()} if said else dict(GATE_WORD)
        self.order = tuple(self.words) if said else GATE_ORDER
        self.focus = str(plan.get("focus") or "")   # (a run by hand's focus: the gate the blocks are coloured by; the others are lights)
        self.look(self.focus)
        self.tty = tty
        self.drawn = 0           # lines on the terminal from the last frame
        self.last = ""           # the last frame, as it was written (the same again isn't written)
        self.queued: list[str] = []   # what's to go above the board at the next frame (above)
        self.widths = (0, 0)     # (the widest capsule fields any bar has had: every bar's drawn to them, so they line up)
        self.aborted = False
        self.sel = selectors.DefaultSelector()
        self.stdin_tty = tty and sys.stdin.isatty()
        self.pressed = False     # (a section's key has been pressed)
        for s in self.sections:
            s.live = self.stdin_tty

    def ready(self, s: Section) -> bool | None:
        """Whether a waiting section may start: True, None (not yet), False (never: a section it waits on didn't pass)."""
        wait = s.then.get("after", []) if s.phase == 1 and s.then else s.after
        others = [self.by_id[i] for i in wait if i in self.by_id]
        if s.phase == 0 and any(o.failing for o in others):   # (one failed, or a test of it has: never, now)
            return False
        for other in others:
            if not other.done:
                return None
            if s.phase == 0 and other.state not in OK:
                return False
        if s.phase == 0 and any(not self.by_id[i].done for i in s.follows if i in self.by_id) and not self.kept_already(s):
            return None   # (what it reads isn't kept yet: it starts when they've ended, however they end)
        return True

    def kept_already(self, s: Section) -> bool:
        """Whether what a section reads of the ones it follows is kept already, as it would be once they've ended (its
        "sooner": Web Security, the page checks' record of the code as it stands, as soon as this run's page checks keep
        theirs, the rest of the tests still running): it needn't wait for them. Its command is asked only when its file
        has been written since the board started, and since it was last asked (never while there's no file, and never
        of what an earlier run kept: what's read is this run's own), and says yes by exiting 0; anything else — no file, no command, one that fails or takes too long — is no: it
        waits, as ever."""
        file, cmd = str(s.sooner.get("file") or ""), str(s.sooner.get("cmd") or "")
        if not file or not cmd:
            return False
        now = written(file)
        if now != s.sooner_seen:
            s.sooner_seen, s.sooner_ok = now, False
            if now is not None:
                try:
                    s.sooner_ok = subprocess.run(["bash", "-c", cmd], cwd=s.cwd, env={**os.environ, **s.env}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                                 stderr=subprocess.DEVNULL, timeout=SOONER_TIMEOUT).returncode == 0
                except (OSError, subprocess.SubprocessError):
                    s.sooner_ok = False
                s.sooner_missed = not s.sooner_ok
        return s.sooner_ok

    def finale_due(self, s: Section) -> bool:
        """Whether a section's last step starts now: every other one done, none failed, it ended in a warning, and the
        board on a terminal (its action is one there: a page opened in the browser)."""
        others = [o for o in self.sections if o is not s]
        return (bool(s.finale) and s.final_phase == 0 and s.state == "warn" and self.stdin_tty and not self.aborted
                and all(o.done for o in others) and not any(o.state == "fail" for o in others))

    def step(self):
        """One turn of the loop: each section whose turn has come started (a last step, a check again, or one whose
        waits are over), each one stopped with another stopped."""
        for s in self.sections:
            if self.finale_due(s):
                s.kept, s.final_phase, s.state, s.ended = (s.note, s.said), 1, "running", None
                s.note = ""
                s.start(s.finale["cmd"], s.finale.get("cwd"))
                self.sel.register(s.proc.stdout, selectors.EVENT_READ, s)  # type: ignore[union-attr]
            elif s.final_phase == 2 and s.state == "waiting" and s.proc is None:   # (its check again: at once)
                s.state = "running"
                s.start(s.finale.get("check") or s.cmd, s.finale.get("cwd"), s.finale.get("env"))
                self.sel.register(s.proc.stdout, selectors.EVENT_READ, s)  # type: ignore[union-attr]
        for s in self.sections:
            if s.state == "waiting":
                go = self.ready(s)
                if go is False:
                    short = [self.by_id[i] for i in s.after if self.by_id[i].state not in OK]
                    short = [o for o in short if o.failing] or short  # (the one that failed, not the one stopped for it)
                    early = [o for o in short if not o.done]   # (still running, a test of it failed: it said so first)
                    note = ", ".join(o.failed_note() for o in early) if early else ", ".join(o.title for o in short) + " didn't pass"
                    s.state, s.note, s.ended = "skipped", "not run: " + note, time.time()
                    if not self.tty:
                        self.said(s)
                elif go:
                    if s.phase == 1 and s.then:   # (its second step, in its own folder if it says one)
                        s.start(s.then["cmd"], s.then.get("cwd"))
                    else:
                        s.start(s.cmd)
                    self.sel.register(s.proc.stdout, selectors.EVENT_READ, s)  # type: ignore[union-attr]
                    if not self.tty:
                        print(f"==> {s.title}: {s.then['cmd'] if s.phase == 1 and s.then else s.cmd}", flush=True)
                elif self.ready_note(s):
                    s.note = self.ready_note(s)
        for s in self.sections:
            if s.state in ("running", "waiting") and s.phase == 0:
                for i in s.stop_with:
                    other = self.by_id.get(i)
                    if other is not None and other.failing:   # (at its first failing test: not once it has ended)
                        self.close(s)
                        s.stop(f"stopped: {other.failed_note()}", "skipped")
                        break

    def ready_note(self, s: Section) -> str:
        """What a section still waits for, as its line says it ("waiting: Unit Tests"); "" when nothing. One that may start
        before what it follows has ended names what it waits for of them (its "sooner"'s ``what``: Web Security, "waiting:
        Page Checks", not the whole of the tests), till this run has kept it and it wasn't enough (``sooner_missed``)."""
        wait = s.then.get("after", []) if s.phase == 1 and s.then else s.after
        pending = [self.by_id[i].title for i in wait if i in self.by_id and not self.by_id[i].done]
        follows = [i for i in (s.follows if s.phase == 0 else []) if i in self.by_id and not self.by_id[i].done and i not in wait]
        what = str(s.sooner.get("what") or "")
        if follows and what and not s.sooner_missed:
            pending.append(what)
        else:
            pending += [self.by_id[i].title for i in follows]
        return "waiting: " + ", ".join(pending) if pending else ""

    def close(self, s: Section):
        """A section's output no longer read: its pipe taken off the selector."""
        if s.proc is not None and s.proc.stdout is not None:
            try:
                self.sel.unregister(s.proc.stdout)
            except (KeyError, ValueError):
                pass

    def read(self, timeout: float):
        """Up to ``timeout`` seconds of waiting on the sections' output and the keyboard: what came read into its
        section, a key taken, a section whose command ended finished."""
        if self.stdin_tty:
            try:
                self.sel.register(sys.stdin, selectors.EVENT_READ, None)
            except KeyError:
                pass
        if not self.sel.get_map():
            time.sleep(timeout)
            return
        for key, _ in self.sel.select(timeout):
            s = key.data
            if s is None:      # a key: Enter, or a section's
                self.keys(os.read(sys.stdin.fileno(), 1024).decode("utf-8", "replace"))
                continue
            try:
                chunk = os.read(key.fd, 65536)
            except BlockingIOError:
                continue
            if chunk:
                s.take(chunk)
                continue
            self.sel.unregister(key.fileobj)
            proc = s.proc
            rc, used = reaped(proc) if proc is not None else (0, None)
            if proc is not None:
                if used is not None:   # (each of its steps' together: a second step's added to the first's)
                    s.cpu = (s.cpu or 0.0) + used
                s.finished(rc)
                if not self.tty and s.done:
                    self.said(s)

    def said(self, s: Section):
        """Without a terminal: a line as each section ends, what it found said first (its "check above" is above it)."""
        self.above(self.telling(s))
        said = status(s.then["fail_note"]) if s.then_failed else status(s.note or SAID[s.state])
        last = s.said if s.said is not None else s.last   # (what the tool says of it, as its block's last line has it)
        print(f"    {s.title}: {said}" + (f" ({last})" if last else ""), flush=True)

    def keys(self, typed: str):
        """The keys typed: Enter, the hub's key (the UI), a section's own key or letter."""
        for ch in typed:
            if ch in "\r\n":
                self.enter()
                continue
            if self.ui and ch == self.hub_key:
                self.open_ui("")
                continue
            if self.focus and ch == "g":   # (the next gate's view of this same run, round to the focus's own)
                self.look(self.order[(self.order.index(self.view) + 1) % len(self.order)] if self.view in self.order else self.focus)
                continue
            for s in self.sections:
                if s.goes and s.go.get("key") == ch:
                    s.go_now()
                elif s.keyed and s.key.get("key") == ch:
                    s.press(sys.stdin.fileno())
                    self.pressed = True
                elif self.ui and s.page and s.page == ch and s.live:
                    self.open_ui(s.id)

    def open_ui(self, page: str):
        """The callboard UI (the plan's "ui"), on the terminal in a session of its own (as a section's key starts its
        page: it stays open after the board), at a section's page, or its hub (""). Open already, it's told which page to
        show: "wanted" beside the results, which it reads — as the UI that started this run (CALLBOARD_UI_OPEN) is told."""
        if self.ui_open or (self.ui_proc is not None and self.ui_proc.poll() is None):
            with open(os.path.join(self.record, "wanted"), "w", encoding="utf-8") as fh:
                fh.write(page)
            return
        with contextlib.suppress(OSError):   # (an old word for a page no longer open: the new page takes only what's said to it)
            os.remove(os.path.join(self.record, "wanted"))
        env = {k: v for k, v in os.environ.items() if k != MODE_VAR}
        cmd = f"{self.ui['cmd']} --record {quoted(self.record)} --from-board" + (f" --open {quoted(page)}" if page else "")
        with open(os.path.join(self.record, "ui.key.log"), "w", encoding="utf-8") as why:
            self.ui_proc = subprocess.Popen(["bash", "-c", cmd], cwd=self.ui.get("cwd") or None, env=env, stdin=sys.stdin.fileno(),
                                            stdout=sys.stdout.fileno(), stderr=why, start_new_session=True)
        self.pressed = True

    def snapshot(self) -> dict:
        """How the board stands, as the UI shows it: the run's header, and each section's state, status line, bar, last
        line, issues and times (callboard/devui.py reads it; nothing it says is decided there)."""
        out: dict = {"header": self.header, "commit": self.commit, "started": self.started, "ended": self.ended,
               "done": self.ended is not None, "aborted": self.aborted, "focus": self.focus, "lights": self.lights(), "sections": []}
        for s in self.sections:
            said = status(s.then["fail_note"]) if s.then_failed and s.done else status(s.note or SAID[s.state])
            if s.doing and not s.done and not s.note:
                said = status(s.doing)
            if s.told_doing and s.state == "running" and not s.note:   # (its tool's own word for it, as the board's row says: lines)
                said = status(s.told_doing)
            bars = [{"name": b.bar, "done": b.done, "total": b.total, "bad": b.bad, "warned": b.warned, "skipped": b.skipped, "passed": b.passed, "label": b.label,
                     "unit": b.unit, "workers": b.workers, "peak": b.peak, "tests": b.tests, "ticking": b.since is not None, "share": b.share}
                    for b in s.bars.values() if b.done or b.label]
            out["sections"].append({
                "id": s.id, "title": s.title, "page": s.page, "key": s.key.get("key", ""), "state": s.state, "shown": s.shown,
                "status": said, "note": s.note, "last": s.said if s.said is not None else s.last, "rc": s.rc, "log": s.log,
                "started": s.started, "ended": s.ended, "cpu": None if s.cpu is None else round(s.cpu, 2), "bar": bars[-1] if bars else None, "issues": self.found(s) if s.done else list(s.issues),
                "warned": s.warned, "lights": dict(s.lamps) if s.lit else {}, "lights_why": dict(s.lights_why), "aside": s.aside})
        return out

    def look(self, gate: str):
        """The board looked at as that gate holds it (g; the focus: as it ran): each check's block in its light there,
        the lights the other gates'. Nothing is run again, and the run's outcome stays its focus's."""
        self.view = gate
        self.gates = self.order if self.focus else ()   # (every gate's light, the one looked at as among them: its letter underlined)
        for s in self.sections:
            s.gates, s.own, s.view, s.words = self.gates, self.focus, "" if gate == self.focus else gate, self.words

    def lights(self) -> dict[str, str]:
        """The whole board's light at each of the other gates: the worst of its checks' there ("-" where none is that
        gate's; a failure or a warning as soon as one has failed or warned there — it can't get better than its worst so
        far — else not known until every one that is has said)."""
        out = {}
        for g in self.gates:
            got = [s.lamps.get(g, "") for s in self.sections if s.lit]
            known = all(x in WORSE and x not in ("", "?") for x in got)   # (a failure is one whatever isn't known yet)
            out[g] = "fail" if "fail" in got else "warn" if "warn" in got else min(got, key=WORSE.index, default="-") if known else "?"
        return out

    def write_state(self):
        """state.json beside the results, as the board stands (put in place whole: a reader never sees half of it)."""
        text = json.dumps(self.snapshot(), default=str)
        path = os.path.join(self.record, "state.json")
        if text == self.written:   # (nothing new: its time touched, so a reader knows the board is still here)
            if time.time() - self.touched >= 1:
                self.touched = time.time()
                try:
                    os.utime(path)
                except OSError:
                    pass
            return
        self.touched = time.time()
        try:
            with open(path + ".tmp", "w", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(path + ".tmp", path)
        except OSError:
            return
        self.written = text

    def enter(self):
        """Enter: a last step under way skipped (the section as it was before it), else, once the run is over or
        stopped, the board closed."""
        for s in self.sections:   # (a last step under way: Enter skips it, the section as it was before it)
            if s.final_phase in (1, 2) and not s.done:
                self.close(s)
                if s.proc is not None:
                    stop_group(s.proc)
                    s.proc.wait(5)
                    s.release()
                s.final_phase, s.state, s.ended = 3, "warn", time.time()
                s.note, s.said = s.kept or (s.warn_note, s.said)
                return
        if self.aborted:
            return
        self.aborted = True
        for s in self.sections:
            if s.stoppable and not s.done:
                self.close(s)
                s.stop("stopped: you pressed Enter")
            elif not s.done and s.phase == 0 and any(self.by_id[i].stoppable for i in [*s.after, *s.follows] if i in self.by_id):
                if s.proc is None:
                    s.state, s.note, s.ended = "stopped", "not run: you pressed Enter", time.time()

    def collect_stopped(self):
        """A stopped section's process, once it has gone."""
        for s in self.sections:
            if s.state in ("stopped", "skipped") and s.proc is not None and s.proc.poll() is not None:
                rc = s.proc.returncode
                try:
                    rest = os.read(s.proc.stdout.fileno(), 1 << 20) if s.proc.stdout is not None else b""
                except OSError:  # (BlockingIOError: nothing left to read)
                    rest = b""
                if rest:
                    s.take(rest)
                s.finished(rc)
                if not self.tty:
                    self.said(s)

    def frame(self):
        """The board drawn again over itself on a terminal, what's been said since put above it first."""
        if not self.tty:
            return
        width = min(WIDTH, shutil.get_terminal_size((WIDTH, 40)).columns - 1)
        # what a section that ended has to say goes above the board, into the terminal's scrollback; the board stays the
        # last thing on the screen, where it was
        for s in self.sections:
            self.above(self.telling(s) + self.told(s))
        said, self.queued = "".join(self.queued), []
        lines: list[str] = []
        for b in (b for s in self.sections for b in s.bars.values()):   # (no space kept for what no bar has counted)
            self.widths = wider(self.widths, fields(b.done, b.total, b.bad, b.warned, b.skipped, b.passed))
        header = list(self.header) or [""]
        keys = [s.go for s in self.sections if s.goes] + list(self.offered) + ([s.key for s in self.sections if s.keyed] if not self.pressed else [])
        if self.ui and self.stdin_tty and not self.pressed:
            keys.append({"key": self.hub_key, "does": "Show the callboard UI" if self.ui_open else "Open the callboard UI"})
        if self.focus and self.stdin_tty:
            keys.append({"key": "g", "does": "Gate"})
        if self.view != self.focus:
            header[0] += f" · seen as the {self.view.capitalize()} gate holds it"
        last = [s for s in self.sections if s.final_phase in (1, 2) and not s.done]
        if last:   # (a last step under way: Enter skips it)
            keys = [{"key": "Enter", "does": last[0].finale.get("enter", "Skip")}]
        header.insert(1, ", ".join(f"[{k['key']}] {k.get('does', 'go on')}" for k in keys))
        took = ""
        if self.started is not None:
            secs = int((self.ended or time.time()) - self.started)
            took = f"{secs // 60}:{secs % 60:02d}"
        for i, head_text in enumerate(header):
            text = head_text   # (as it's drawn: the first line's with the commit after it, each cut to the room)
            body = HEAD if i == 0 else HEAD.replace("[1;", "[")
            right, drawn = (took, took) if i == 0 else self.tally()[::-1] if i == 1 else ("", "")
            box, boxed = gate_box(self.gates if i == 0 and any(s.lit for s in self.sections) else (), self.lights(), HEAD_CAPSULE, self.view,
                                   busy=any(s.lit and s.state == "running" for s in self.sections),
                                   word="Run" if any(s.lit and not s.done for s in self.sections) else SHORT.get(self.lights().get(self.view, ""), ""), words=self.words)
            tail = "  "
            if boxed and width - 4 - len(right) - boxed - 2 >= TITLE + 12:   # (the whole board's lights, after its time: against the right edge)
                right, drawn, tail = right + " " * (boxed - 1), f"{drawn}{body} {box}", ""
            if i == 1 and width - 4 - len(right) - 1 < 20:   # (the tally always, the keys cut short beside it: gone only on a terminal too narrow for both)
                right = drawn = ""
            room = width - 4 - (len(right) + 1 if right else 0)
            if i == 0 and self.commit:   # (the commit after it, cut first when there's no room)
                text = f"{text:<{TITLE}}" if len(text) < TITLE else text + "   "   # (in line with the blocks' statuses)
                rest = room - len(text)
                text = (text + (self.commit if len(self.commit) <= rest else self.commit[: rest - 1] + "…" if rest > 1 else "")).rstrip()
            text = text if len(text) <= room else text[: room - 1] + "…"
            edge = 2 if i == 1 and right else 0   # (the tally against the board's edge, under the gates' lights, as every block's counts are)
            lines.append(f"{body}  {text}{' ' * (width - 4 + edge - len(text) - len(right))}{drawn}{body}{'' if edge else tail}{OFF}")
        height = shutil.get_terminal_size((WIDTH, 40)).lines
        lines = fit(lines, [(s, s.lines(width, self.widths)) for s in self.sections], height - 1)
        out = f"\033[{self.drawn}F" if self.drawn else ""
        if said:
            out += "\033[J" + said.replace("\n", "\033[K\n") + "\n"
        # Each line drawn over the one that was there and only what's left of it cleared after (cleared first, a row
        # shows the terminal's own background — white, on a light one — until its colours arrive); and the frame as one
        # update where the terminal has synchronized output (mode 2026: begun and ended here, ignored where it isn't known).
        out += "".join(f"\r{line}\033[K\n" for line in lines)
        out += "\033[J"
        if out == self.last and not said:   # (the board as it already stands on the screen: nothing drawn, nothing for the terminal to do)
            return
        self.last = out
        sys.stdout.write(f"\033[?2026h{out}\033[?2026l")
        sys.stdout.flush()
        self.drawn = len(lines)

    def tally(self) -> tuple[str, str]:
        """How far the board is, on the header's right: its sections' counts in every bar's capsule — failed,
        warnings, not run, passed / total (" 0 │ 1 │ 0 │ 6 / 7 "), no space kept (the bars' widths aren't its) — on a deep shade of the
        header's teal. Drawn, and plain."""
        failed = sum(s.held == "fail" for s in self.sections)
        warned = sum(s.held == "warn" for s in self.sections)
        skipped = sum(s.done and s.held in ("notrun", "skipped", "stopped") for s in self.sections)   # (its blocks not run: done, never passed)
        return capsule(sum(s.done for s in self.sections), len(self.sections), failed, warned, HEAD_CAPSULE, skipped=skipped)

    def run(self) -> None:
        """The whole run: the sections stepped, read and drawn until every one is done, then the last frame, what it
        found and the issues."""
        if not self.tty and self.header:
            print("\n".join([self.header[0] + (f"   {self.commit}" if self.commit else ""), *self.header[1:]]), flush=True)
        if self.tty:   # (three blank lines first: what the board says above itself later comes under them)
            sys.stdout.write("\n\n\n\033[?25l")  # (the cursor hidden while the board moves)
        self.started = time.time()
        last = 0.0
        while True:
            self.step()
            if all(s.done for s in self.sections) and not any(self.finale_due(s) for s in self.sections):
                break
            self.read(FRAME)
            self.collect_stopped()
            for s in self.sections:
                s.helped()
            if not self.tty:   # (without a terminal: what was found since, said as it comes — no frame to wait for)
                for s in self.sections:
                    self.above(self.telling(s))
            if time.time() - last >= FRAME:
                self.frame()
                self.write_state()
                last = time.time()
        self.ended = max((s.ended for s in self.sections if s.ended), default=None) or time.time()   # (the timer stops)
        self.look(self.focus)   # (as it ran: what's said under it is the focus's)
        for s in self.sections:   # (the board done: no key works now, and its block says the command to run instead)
            s.live = False
            if s.helper is None:
                s.opened = ""
        self.frame()
        self.write_state()
        if self.tty:
            sys.stdout.write("\033[?25h")
            sys.stdout.flush()

    def kill(self):
        """Every section's command stopped, its process group with it."""
        for s in self.sections:
            if s.proc is not None:
                stop_group(s.proc)

    def above(self, text: str) -> None:
        """The one way anything is said beside the board: on a terminal, it goes above the board at the next frame, so
        the board stays the last thing on the screen; without one, it's written as it comes."""
        if not text:
            return
        if self.tty:
            self.queued.append(text)
        else:
            sys.stdout.write(text)
            sys.stdout.flush()

    def telling(self, s: Section) -> str:
        """What a section found since the last frame, as it came — the one way anything found is said while the board
        runs: what it told in full (progress.tell), then its issues (progress.issue), each under its section's title
        and with its level; and of a section that ended red or orange with nothing said at that level, its result as
        one (Section.owed)."""
        text, s.telling = "".join(f"\n{t.rstrip()}\n" for t in s.telling), []
        if s.done and not s.owed_said and not self.finale_due(s) and s.final_phase in (0, 3):
            s.owed_said = True
            s.fresh += s.owed()
        s.fresh = [i for i in s.fresh if not (issue_key(i) in s.issuesaid or s.issuesaid.add(issue_key(i)))]   # (each issue said once: found again, not said again)
        if s.fresh:   # (what it found since the last frame: every tool's, the one way, and the only place an issue is said)
            # (tests skipped for a reason already said here: not said again as each comes — the Issues count them)
            # (and tests that failed of a cause already said: not said again, nor told again in full — the Issues count them)
            keys = [skip_key(i) or (k[:3] if (k := fail_key(i)) else None) for i in s.fresh]
            new, s.fresh = folded([i for i, k in zip(s.fresh, keys, strict=True) if k is None or k[:3 if k[0] == "FAIL" else 2] not in s.skipsaid]), []
            s.skipsaid.update(k[:3 if k[0] == "FAIL" else 2] for k in keys if k)
            if new:
                found = "\n".join(issue_lines(s.title, new))
                text += f"\n{found}\n"
        return text

    def told(self, s: Section) -> str:
        """What there is to say of a section beyond its block, once it's done: what a failed one printed, as it came (the
        tests' failures in full); the dependencies' box when they aren't all current. Said once."""
        if s.reported or not s.done:
            return ""
        s.reported = True
        if s.state != "fail" and not (s.upkeep and s.state in ("warn", "skipped")) and not s.then_failed:   # (a warning of its own: its block says it)
            return ""
        s.out.flush()
        with open(s.log, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        for t in s.told_above:   # (above the board already, as it came: not said twice)
            text = text.replace(t + "\n", "", 1)
        text = re.sub(r"\n{3,}", "\n\n", text).strip("\n").rstrip()
        if s.upkeep:   # (its first line is the word callboard reads; the rest, the box)
            text = "\n".join(line for line in text.split("\n")[1:] if record(line) is None).strip("\n")
        lines = text.split("\n")
        if lines and plain(lines[-1]) == s.last and s.said is None:   # (its last line is in its block already: not said twice)
            text = "\n".join(lines[:-1]).rstrip()
        if not text and s.state == "fail" and not s.told_above:   # (a failure is never silent: one that printed nothing says so)
            return f"\n{s.title} failed and printed nothing but its result: {s.last or 'none'} (exit {s.rc}; its command: {s.cmd})\n"
        if not text:
            return ""
        return f"\n{text}\n"   # (just what it printed: whose it is, its block says)

    def report(self):
        """Once the board is done: what there is still to say of each section, then the Issues (how many errors, warnings
        and notices, each said above already as it was found), all through above — on a terminal, above the board, drawn
        once more under them."""
        for s in self.sections:
            self.above(self.telling(s) + self.told(s))
            s.out.close()
        self.above(self.issues())
        self.frame()

    def found(self, s: Section) -> list[dict]:
        """A section's issues: what it said it found; or, a section that failed (or warned) and said nothing of it,
        its result as one — so every red or yellow block is in the Issues."""
        seen: set[tuple] = set()   # (one found twice is one: said once above the board, counted once)
        once = [i for i in s.owed() + s.issues if not (issue_key(i) in seen or seen.add(issue_key(i)))]
        return folded(once)   # (the same one it said above itself when it ended: Section.owed)

    def issues(self) -> str:
        """The Issues, under the board: how many of each, on one line; nothing when there are none. Not each of them
        again: every one was said above the board as it was found (telling), and an issue is said once."""
        every = [i for s in self.sections for i in self.found(s)]
        if not every:
            return ""
        head = " · ".join(f"{n} {lv}{'s' if n != 1 else ''}" for lv in LEVELS if (n := sum(i["level"] == lv for i in every)))
        return f"\n  Issues: {head}\n"

    def results(self) -> str:
        """How each section ended, as KEY=value lines for bin/callboard: its state, exit code, log, last line and first
        line."""
        out = [f"aborted={1 if self.aborted else 0}"]
        for s in self.sections:
            out += [f"{s.id}={s.state}", f"{s.id}_rc={'' if s.rc is None else s.rc}", f"{s.id}_log={s.log}",
                    f"{s.id}_last={s.last.replace(chr(10), ' ')}", f"{s.id}_first={s.first}"]
        return "\n".join(out) + "\n"


def compiled(where: str = "") -> bool:
    """The install's own Python compiled where it changed since it last was (``where``: its folder), before the board
    starts a block: the blocks' tools, and every Python a test starts, are told to write no bytecode (nothing put in the
    project), so each of them would compile the changed modules again for itself, every start of the run. A moment
    here when something changed, nothing when nothing did; an install that can't be written is left as it is. Whether
    all of it stands compiled."""
    import compileall
    try:
        return bool(compileall.compile_dir(where or os.path.dirname(os.path.abspath(__file__)), maxlevels=0, quiet=2))
    except OSError:
        return False


def main() -> int:
    """``board.py <plan.json> <results>``: the board run for that plan, the results written; the exit code 0, or 1 when
    it was stopped."""
    args = sys.argv[1:]
    if len(args) != 2:
        print((__doc__ or "").split("\n\n")[1])
        return 2
    with open(args[0], encoding="utf-8") as fh:
        plan = json.load(fh)
    logs = os.path.join(os.path.dirname(os.path.abspath(args[1])), "logs")
    os.makedirs(logs, exist_ok=True)
    tty = sys.stdout.isatty()
    compiled()
    board = Board(plan, logs, tty)
    old = None
    if board.stdin_tty:
        import termios
        old = termios.tcgetattr(sys.stdin.fileno())
        quiet = termios.tcgetattr(sys.stdin.fileno())
        quiet[3] &= ~(termios.ECHO | termios.ICANON)   # (a key isn't echoed, and comes as it's pressed: no Enter after it)
        quiet[6][termios.VMIN], quiet[6][termios.VTIME] = 1, 0
        termios.tcsetattr(sys.stdin.fileno(), termios.TCSANOW, quiet)

    def ended(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, ended)
    try:
        board.run()
    except KeyboardInterrupt:
        board.kill()
        if tty:
            sys.stdout.write("\033[?25h\n")
        if old is not None:
            import termios
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSANOW, old)
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        os.kill(os.getpid(), signal.SIGINT)  # (ended as Ctrl-C ends a command, so callboard stops too)
        return 130
    finally:
        if old is not None:
            import termios
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSANOW, old)
    board.report()
    with open(args[1], "w", encoding="utf-8") as fh:
        fh.write(board.results())
    offer_setup(board)
    return 0


def declined_path(root: str) -> str:
    """Where the board keeps what setup offered that the person said N to: the project's cache, setup/declined-<project>.json."""
    from callboard import needs
    return os.path.join(home.cache(root), "setup", "declined-" + needs.saved_name(root))


def offered(said: str) -> list[str]:
    """The steps of setup's "What it would do", from its dry run's words."""
    out, inside = [], False
    for line in said.splitlines():
        if line == "What it would do:":
            inside = True
        elif inside and line.startswith("  - "):
            out.append(line[4:])
        elif inside and not line.startswith("    "):
            break
    return out


def declined(root: str) -> list[str]:
    """The steps the person last said N to (none when they haven't)."""
    try:
        with open(declined_path(root), encoding="utf-8") as fh:
            got = json.load(fh).get("steps") or []
        return [str(x) for x in got] if isinstance(got, list) else []
    except (OSError, ValueError, AttributeError):
        return []


def decline(root: str, steps: list[str]) -> None:
    """Those steps kept as said N to, so the same question isn't asked again."""
    path = declined_path(root)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump({"steps": steps}, fh, indent=1)
        os.replace(path + ".tmp", path)
    except OSError:
        pass   # (not kept: asked again next time, nothing worse)


SETUP = "callboard install-missing"


def setup_block(board: Board):
    """The block whose warning setup answers: the Environment block (its i key runs callboard install-missing), red or
    orange; else, where a project has none (a guest's board), a block that ended red or orange saying itself that
    'callboard install-missing' puts what it lacked here (the Unit Tests' "the project asks for Node 24…"). None for neither."""
    ended = [s for s in board.sections if s.state in ("warn", "fail")]
    env = next((s for s in ended if s.key.get("cmd") == SETUP), None)
    if env is not None:
        return env
    told = f"'{SETUP}'"
    for s in ended:
        words = [str(getattr(s, "said", "") or ""), str(getattr(s, "last", "") or ""),
                 *(str(i.get(k) or "") for i in getattr(s, "issues", []) for k in ("text", "fix"))]
        if any(told in w for w in words):
            return s
    return None


def offer_setup(board: Board) -> None:
    """After a run on a terminal whose Environment block found something missing (or, with no such block, a block that
    says 'callboard install-missing' puts what it lacked here: ``setup_block``): callboard install-missing's dry run, which says
    what it would install and where (and what it can't), then what y and N each do, and "Install now? [y/N]"; on y, it
    run there. Where setup has nothing it would do (exit 3: the block looked before this run's tests had finished, or
    only the person can install what's missing), what it said, and no question. An N is kept: while setup would do only
    what was said N to, one line says so, and nothing is asked (something new to install asks again). Never anywhere
    else — a gate, a hook (git gives it no terminal), CI, a pipe: those only warn, as the block did."""
    s = setup_block(board)
    if s is None or not (board.stdin_tty and board.tty) or os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS") or os.environ.get("CALLBOARD_GATE"):
        return
    cmd, cwd = SETUP, s.key.get("cwd") or s.cwd
    keyed = s.key.get("cmd") == SETUP   # (the Environment block: its i key does it too; a guest's board has none)
    block = "the Environment block" if keyed else f"the {s.title} block"
    press, i_too = (" (or press i on the board)", " (or i on the board)") if keyed else ("", "")
    got = subprocess.run(["bash", "-c", f"{cmd} --dry-run"], cwd=cwd, capture_output=True, text=True)
    said = "".join((got.stdout or "").splitlines(keepends=True)[1:])   # (its first line, "Setting up …", left out)
    if got.returncode in SETUP_NOTHING:
        sys.stdout.write(f"\n{block[0].upper()}{block[1:]} warned that something the checks or tests need is missing. 'callboard install-missing' checked again:\n"
                         + said + ("" if got.returncode == SETUP_NOTHING[1] else
                                   "So nothing is missing now: the block looked before this run's tests had finished, and its warning goes on the next run.\n"))
        return
    if got.returncode != 0:   # (setup couldn't say: its own words, and nothing asked)
        sys.stdout.write("\n'callboard install-missing' couldn't work out what's missing:\n" + said + (got.stderr or ""))
        return
    steps = offered(said)
    if steps and set(steps) <= set(declined(cwd)):   # (said N to all of it before: not asked again)
        sys.stdout.write(f"\n'callboard install-missing' can install {counted(len(steps), 'thing')} the tests need, which you said no to before: "
                         f"run 'callboard install-missing'{press} whenever you want them.\n")
        return
    sys.stdout.write("\nSome things the checks or tests need aren't on this computer. 'callboard install-missing' can put them here.\n" + said
                     + "\n  y: it does each thing under \"What it would do\", and nothing else. Your code, settings and git are left alone.\n"
                     f"  N: nothing changes. Tests that need these are skipped, and {block} keeps warning.\n"
                     f"     Run 'callboard install-missing'{press} whenever you like.\n")
    sys.stdout.flush()
    try:
        yes = input("Install now? [y/N] ").strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        sys.stdout.write("\n")
        return
    if yes:
        decline(cwd, [])
        subprocess.run(["bash", "-c", cmd], cwd=cwd)
    else:
        decline(cwd, steps)
        sys.stdout.write("Nothing installed, and this isn't asked again until there's something new to install. "
                         f"'callboard install-missing'{i_too} does it whenever you like.\n")

if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool board", options=())
    sys.exit(main() if _rc is None else _rc)
