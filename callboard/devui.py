#!/usr/bin/env python3
"""The callboard UI: callboard' board in the browser, a page behind each block, and the buttons that run callboard again.

    callboard ui                   the last run as it was, and a fresh scan of the checks as it comes in
    callboard ui [--record <folder>] [--open <block>] [--no-scan] [--no-browser] [--port <n>] [--from-board]

What it shows is what callboard decided: each run of callboard is a record (~/.local/state/callboard/runs/<when>/: the
plan callboard wrote, each block's output, and how the board stood as it went — callboard/board.py's state.json). This serves
those records to a page (callboard/devui.html) that polls them, so a run under way moves on the page as on the board. Nothing
is judged here: a block's state, its line and its bar are the board's, and a block's page shows the detail file its
tool wrote beside the record (callboard/progress.py's detail: CALLBOARD_DETAIL). The buttons run callboard itself (bin/callboard,
next to this file: Run again is ``--checks-only``, a block's Run again ``--only <block>``, Push ``push <code>
--sync-only``, Restart ``restart``; a block's own page, the Wardrobe's Review looks, its tool's: TOOL_PAGES; Shared Code's
Sync and check, its tool's sync and then ``--only <block>``: TOOL_ACTIONS), one at a time — Push and Restart one at a time beside the checks, never waiting on them —
and the page shows the record that run writes. Its Connected to says
where callboard pushes and how the NAS stands beside the code picked (``callboard status <code> --json``), and which Dionysus answers
there: its fingerprint and identicon, as its own pages show them (its open /peer/v1/hello, at TN_WEB_PORT; the identicon
drawn by app.js's own stIdenticon, put in the page). Opened with nothing under way, it starts a fresh scan of the checks
(``--checks-only``, as the last run was: its code), unless --no-scan.

Besides the board: the Integrations page (every integration callboard knows, callboard/catalog.toml's, and the project's own:
each ticked on or off there, opened for its tools, its rules' levels and its place on the board),
a Config tab per integration (its rules as they stand for each role — callboard/policy.py's reading — and the file's own
tables, saved back to callboard.toml from the page unless [config] read_only: the whole file written again, never
committed), and the Gates page (the gates and what GitHub runs of them, the tags and phases, the change notes written
since the last release, and the manual release items, ticked here: callboard tool release tick).

The board opens it too (u, or a block's letter: --record is that run's, --open the block; --from-board: what it says
goes to ui.log in the record, the terminal being the board's), and tells an open page which block to show ("wanted" in
the record). The page is served as the dev tools' pages are (callboard/devpage.py: this computer, the browser that opened it)
in the app's own themes (dionysus/themes.py, dionysus/web/app.css; its own looks in callboard/devui.css, outside the style
guide: no approval is asked for the dev tools' pages). It closes once the page is closed and no run of its own is under way.

Opened on a terminal (not the board's), a run of callboard started here draws its board there too, as it would run from it,
with its keys (its stdin the terminal's too: Enter stops it, g looks at it as another gate, a section's key starts its
command; u and a section's letter show that page in this UI, already open, through "wanted" in the run's record): one run
at a time, the others' words to their logs as before. Ctrl-C here stops that run too, as it would stop the board, so the
terminal's keys go back to the shell.
"""

import base64
import contextlib
import copy
import hashlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the code a check reads)
MODULE_OF = {"sync": "tour"}   # (a block's module, where it isn't the integration of its id: the Tour's copy and restart)


def module_of(block_id: str) -> str:
    """A block's module: the integration of its id, or the Tour for its copy and for each of its other remotes' blocks
    (sync_<remote>: bin/callboard's, on a check's board)."""
    return "tour" if block_id.startswith("sync_") else MODULE_OF.get(block_id, block_id)

from callboard import catalog, detect, devpage, gate, install, memo, notes, pins, plan, policy, standard  # noqa: E402

SCRIPT = home.SCRIPT
PAGE = os.path.join(home.LIB, "devui.html")
EXTRA = os.path.join(home.LIB, "devui.css")
# The page's looks: Dionysus's themes, shipped with callboard as the theme kit (ui/theme: callboard/themekit.py; ui/refresh.py
# takes it again from Plex Cache, with the identicon).
UI = os.path.join(home.LIB, "ui")
KIT = os.path.join(UI, "theme")


def languages() -> list[tuple[str, str]]:
    """The languages a translation target may name on a Config tab (ui/languages.json: code, name)."""
    try:
        with open(os.path.join(UI, "languages.json"), encoding="utf-8") as fh:
            return [(str(c), str(n)) for c, n in json.load(fh)]
    except (OSError, ValueError):
        return []


FRESH = 6.0     # seconds since the board last wrote (or touched) a record's state: beyond it, the run isn't under way
KEEP = 2_000_000   # the most of a block's log sent to the page
MODES = ("local", "master", "main", "dev", "release", "beta")   # (the code callboard checks or pushes)


def runs_dir() -> str:
    """Where callboard keeps the runs' records (its STATE_DIR/runs; CALLBOARD_RUNS for a test)."""
    got = os.environ.get("CALLBOARD_RUNS")
    if got:
        return got
    state = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(state, "callboard", "runs")


KNOWN = "projects.json"   # (beside the records: the projects a UI was opened in, newest first — the switcher's list)
KNOWN_MOST = 60


def own_env(environ) -> dict[str, str]:
    """The environment another project's UI is started with: this one's, without any CALLBOARD_ setting of this project's
    (its project, its config, its page's ask to open again: the other's are its own), and with this install's (home.env)."""
    env = {k: v for k, v in environ.items() if not k.startswith("CALLBOARD_")}
    env.update(home.env())
    return env


def known_file(runs: str) -> str:
    """Where the projects a UI was opened in are kept (KNOWN): beside the records' folder."""
    return os.path.join(os.path.dirname(runs), KNOWN)


def _json(path: str):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


class Run:
    """One record: the plan callboard wrote for it and, once the board ran, how it stood (state.json, as it goes)."""

    def __init__(self, folder: str):
        """A run read from its folder in the record: its plan, the state the board last wrote, and whether that's fresh.
        """
        self.folder = folder
        self.name = os.path.basename(folder)
        self.plan = _json(os.path.join(folder, "plan.json")) or {}
        self.state = _json(os.path.join(folder, "state.json"))
        try:
            self.fresh = time.time() - os.path.getmtime(os.path.join(folder, "state.json")) < FRESH
        except OSError:
            self.fresh = False

    @property
    def project(self) -> str:
        """The project it ran in, as a real path: its plan's (or, a record from before plans said, its request's root);
        "" where neither says."""
        got = self.plan.get("project") or (_json(os.path.join(self.folder, "request.json")) or {}).get("root")
        return os.path.realpath(got) if isinstance(got, str) and got else ""

    @property
    def kind(self) -> str:
        """What kind of run it was ("run", a push, a gate), as its plan says."""
        return str(self.plan.get("kind") or "run")

    @property
    def mode(self) -> str:
        """The code it checked (local, master, dev, release, beta), as its plan says."""
        return str(self.plan.get("mode") or "local")

    @property
    def done(self) -> bool:
        """Whether the board said it's over."""
        return bool(self.state and self.state.get("done"))

    @property
    def live(self) -> bool:
        """Under way: the board is writing its state (and hasn't said it's done)."""
        return self.state is not None and not self.done and self.fresh

    @property
    def started(self) -> float | None:
        """When it started (seconds since the epoch), None where neither the state nor the plan says."""
        got = (self.state or {}).get("started") or self.plan.get("started")
        return float(got) if isinstance(got, (int, float)) else None

    def sections(self) -> list[dict]:
        """Its blocks as the board last had them; before the board wrote anything, as the plan has them (waiting)."""
        if self.state and isinstance(self.state.get("sections"), list):
            return [dict(s, run=self.name) for s in self.state["sections"]]
        return [{"id": s.get("id"), "title": s.get("title"), "page": s.get("page", ""), "key": (s.get("key") or {}).get("key", ""),
                 "state": "waiting", "shown": "waiting", "status": "WAITING", "note": "", "last": "", "rc": None, "bar": None,
                 "issues": [], "started": None, "ended": None, "run": self.name}
                for s in self.plan.get("sections") or [] if isinstance(s, dict)]

    def summary(self) -> dict:
        """A line of the history: when, what, and each block's state."""
        return {"run": self.name, "kind": self.kind, "mode": self.mode, "only": self.plan.get("only") or "",
                "header": (self.state or {}).get("header") or self.plan.get("header") or [], "commit": self.plan.get("commit") or "",
                "started": self.started, "ended": (self.state or {}).get("ended"), "done": self.done, "live": self.live,
                "aborted": bool((self.state or {}).get("aborted")),
                "blocks": {s["id"]: s.get("state") for s in self.sections()}}


# The slots runs started from the page take, one run at a time in each: the checks (Run again, a block's Run again,
# Install what's missing) and the remote's (Push, Restart: a copy and a restart, which never wait on the checks), each
# with its own log.
SLOTS = ("checks", "remote")
LOGS = {"checks": "ui-job.log", "remote": "ui-remote.log"}


# The pages a block's own tool serves (callboard/devpage.py's, as this one is), opened from its block and its hub card
# with a button: by the integration's kind, the button's words, what it opens, and the command — the integration's own
# cmd with its last word (check) replaced by these. One way for every tool that has a page: the Wardrobe's review page
# (each look Before and After, its Diff and Slider, and the Approve buttons, which only you press, on that page).
CLOSING = 30.0   # (seconds a tool page that's closing is waited for, before it's opened afresh: its sample stopped first)
# Its button is always there; it's lit when the records say the page waits on you, and ``count`` (a pattern of the block's
# last line, the number its first group) puts how many on it once that's known (waits_on_you).
TOOL_PAGES = {"style": {"label": "Review looks", "what": "the review page", "args": "review --ui",
                        "count": r"(\d+) looks? needs? your approval"}}   # (callboard/style.py's review_line)

# The blocks whose tool can put right what it found itself, from a button on its page and its hub card, as TOOL_PAGES'
# are: by the integration's kind, the button's words, what it's called once started, and the command (the integration's
# own cmd, its last word check left off, with ``args`` after it). Its button is always there; lit while ``count`` (a
# pattern of the block's last line, the number its first group: waits_on_you) says there's something it would put right.
# Pressed: the tool's fix, then the block again (callboard --only <block>), in the checks' slot; a fix that writes
# nothing and says why (Shared Code's sync, where it would write over a change of yours not committed) is said on the
# block's page, and the block isn't run again.
TOOL_ACTIONS = {"shared": {"label": "Sync and check", "what": "the sync", "args": "sync",
                           "count": r"(\d+) shared cop(?:y|ies) not as"}}   # (callboard/shared.py's check: its facts)
ACTING = 300.0   # (seconds a tool's fix is given before it's given up on)
QUEUED = 0.5   # (seconds between looks at the checks' slot, for a fix or a block's check waiting its turn: Data.after_checks)
# The file a block's tool page is told to write once it has nothing left for you (the Wardrobe's review page, every look
# approved: callboard/style.py's review): the UI that opened it then checks the block again, so its light goes green
# without anyone pressing Run again — and says who asked for that run (Data.reviewed).
REVIEWED = "CALLBOARD_REVIEWED"


def waits_on_you(block: dict, spec: dict) -> dict:
    """Whether a block's tool page waits on you, as far as the records know — ``waits`` True or False, None while
    nothing says — and how many (``count``, None until that's known): the block's own result once it has one (or its
    first step's, said while the rest runs), else — its run still under way, or not run yet — the last finished one's
    (``before``). The button is there either way: this only says whether to light it, and the count to put on it."""
    own = block.get("shown") or block.get("state")
    told = block if own in ("pass", "warn", "fail") else (block.get("before") or {})
    state = told.get("shown") or told.get("state")
    if state not in ("pass", "warn", "fail"):
        return {"waits": None, "count": None}
    found = re.match(spec["count"], str(told.get("last") or "")) if spec.get("count") and state != "pass" else None
    return {"waits": state != "pass", "count": int(found.group(1)) if found else None}


class Adopted:
    """A process this UI started before it restarted itself in place (os.execv: the same process, so it's still this
    one's child): looked after as its Popen was — whether it's going, how it ended, waited for — by its pid alone."""

    def __init__(self, pid: int):
        """The process by its pid, not ended yet as far as this one knows."""
        self.pid = pid
        self.returncode: int | None = None

    def poll(self) -> int | None:
        """Its exit once it has ended (reaped then), None while it runs."""
        if self.returncode is None:
            try:
                got, status = os.waitpid(self.pid, os.WNOHANG)
            except ChildProcessError:   # (not this process's to wait for any more: it has gone)
                self.returncode = 0
                return 0
            if got:
                self.returncode = os.waitstatus_to_exitcode(status)
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        """Its exit, waited for (``timeout`` seconds at most: TimeoutExpired after)."""
        until = None if timeout is None else time.time() + timeout
        while (rc := self.poll()) is None:
            if until is not None and time.time() >= until:
                raise subprocess.TimeoutExpired(str(self.pid), timeout or 0)
            time.sleep(0.1)
        return rc

    def send_signal(self, sig: int) -> None:
        """``sig`` sent to it, as Popen's does: nothing once it has ended (reaped, or gone already)."""
        if self.poll() is None:
            with contextlib.suppress(ProcessLookupError):
                os.kill(self.pid, sig)

    def terminate(self) -> None:
        """Asked to stop (SIGTERM), as Popen's terminate."""
        self.send_signal(signal.SIGTERM)

    def kill(self) -> None:
        """Stopped outright (SIGKILL), as Popen's kill."""
        self.send_signal(signal.SIGKILL)


class Busy(ValueError):
    """A run asked for while its slot (or a block's fix) is still at work: one waiting its turn tries again (after_checks)."""


class Job:
    """One slot's run of callboard started here: its process (while it runs, and after: its exit), what it is, its log."""

    def __init__(self, slot: str):
        """A slot with nothing started in it yet."""
        self.slot = slot
        self.proc: subprocess.Popen | Adopted | None = None
        self.what = ""
        self.log = ""
        self.drawn = False   # (its board drawn on the UI's terminal, rather than its words to its log)

    def running(self) -> bool:
        """Whether its run is still going."""
        return self.proc is not None and self.proc.poll() is None

    def rc(self) -> int | None:
        """How its run ended: its exit, or None while it runs (or before one has started)."""
        return None if self.proc is None or self.proc.poll() is None else self.proc.returncode

    def said(self) -> str:
        """Its log's last line once it has ended other than well (a tool page with nothing to show: "There's no sample to
        review…"), for the page to say where no tab opened; "" while it runs, once it ended well, or with no log."""
        if self.rc() in (None, 0) or not self.log:
            return ""
        try:
            with open(self.log, encoding="utf-8", errors="replace") as fh:
                lines = [ln.strip() for ln in fh.read().splitlines() if ln.strip()]
        except OSError:
            return ""
        return lines[-1] if lines else ""


class Data:
    """The records, read anew at each request (the board writes them as it goes), and the runs started from the page."""

    def __init__(self, runs: str | None = None, record: str | None = None, script: str = SCRIPT, root: str = ROOT,
                 terminal: int | None = None, keyboard: int | None = None):
        """The UI's state: the runs in ``runs`` (the record), the project at ``root``, the board's own run (``record``),
        the callboard script it starts runs with, and the terminal it was opened on (its file descriptor: a run started
        here draws its board there), if any."""
        self.runs_dir = runs or runs_dir()
        self.terminal = terminal
        self.keyboard = keyboard   # (the terminal's keys, for the run drawn there: its stdin)
        self.root = root   # (the project: its callboard.toml, for the Config tabs and the Gates page)
        self.record = record   # (the board's own run, when it opened the page: where "wanted" is written)
        self.script = script
        # (the runs of callboard started here, one at a time in each slot: the checks — Run again, a block's, Install —
        # and the remote's — Push, Restart — so a push needn't wait for a run of the checks, nor the checks for a push)
        self.jobs = {slot: Job(slot) for slot in SLOTS}
        self.pages: dict[str, Job] = {}   # (each block's tool page opened from here: TOOL_PAGES, its own process)
        self.acting = ""   # (the block whose fix runs now, from its button: TOOL_ACTIONS; one at a time, in the checks' slot)
        self.acted: dict[str, str] = {}   # (what a block's fix said when it wrote nothing, or failed: shown on its page until it's pressed again)
        self.queued: dict[str, str] = {}   # (what waits its turn for the checks' slot, by its key: a fix pressed while they run, a block to check again)
        self.lock = threading.Lock()
        self.wanted = ""   # (a block the board asked the page to show, not yet taken)
        self.wanted_seen: tuple | None = None   # (the board's "wanted" file as last taken: its inode, time and size)
        self.where: tuple[str, int] | None = None   # (where the app's web page answers, as callboard status last said: the knock's address)

    # ------------------------------------------------------------- the records
    def runs(self) -> list[Run]:
        """This project's records, newest first (they're named by when they started). Every project's are kept in the one
        folder: another's (its plan says so) is left out, so a run of it under way neither holds back this one's scan
        nor fills its board; one that says no project is kept."""
        try:
            names = sorted((n for n in os.listdir(self.runs_dir) if n[:1].isdigit()), reverse=True)
        except OSError:
            return []
        mine = os.path.realpath(self.root)
        out = []
        for n in names:
            folder = os.path.join(self.runs_dir, n)
            if os.path.isfile(os.path.join(folder, "plan.json")):
                run = Run(folder)
                if run.project in ("", mine):
                    out.append(run)
        return out

    def view(self, take: bool = True) -> dict:
        """The board as it stands, across the records: each block from the newest record that has it (a block run again on
        its own, or the copy alone, over the last full run), what it said the time before (``before``), the run under way,
        and the history. One rule, not a judgement: the newest word on each block is the board's own. ``take`` False: a
        read of the board for callboard's own use (the Integrations page's, as it's warmed), which leaves the block the
        board asked the page to show (``wanted``) for the page's own read to take."""
        runs = self.runs()
        base = next((r for r in runs if r.kind in ("run", "checks")), None) or (runs[0] if runs else None)
        order: list[str] = [s["id"] for s in base.sections()] if base else []
        for r in runs:
            if r.kind in ("run", "checks") and r is not base and all(i in order for i in (s["id"] for s in r.sections())):
                continue
            for s in r.sections():
                if s["id"] not in order and r.name >= (base.name if base else ""):
                    order.append(s["id"])
        blocks = []
        for sid in order:
            newest = next((r for r in runs if any(s["id"] == sid for s in r.sections())), None)
            if newest is None:
                continue
            block = next(s for s in newest.sections() if s["id"] == sid)
            older = [r for r in runs if r.name < newest.name and any(s["id"] == sid and s.get("state") not in ("waiting", "running") for s in r.sections())]
            before = next((s for s in older[0].sections() if s["id"] == sid), None) if older else None
            block["before"] = {"state": before.get("state"), "status": before.get("status"), "last": before.get("last"),
                               "ended": before.get("ended"), "run": older[0].name} if before else None
            block["live"] = newest.live
            block["detail"] = os.path.isfile(os.path.join(newest.folder, "detail", f"{sid}.json"))
            planned = next((s for s in newest.plan.get("sections") or [] if isinstance(s, dict) and s.get("id") == sid), {})
            block["cmd"] = str(planned.get("cmd") or "")   # (what runs it: the page says when that writes no detail)
            blocks.append(block)
        # What the project has now (callboard.toml, and this computer's file over it): a block of an integration since taken
        # out, or the Tour's copy where there's no Tour, isn't shown, whatever an older record says.
        mods = self.modules()
        if mods is not None:
            blocks = [b for b in blocks if module_of(b["id"]) in mods]
        else:   # (no file to say what it has: nothing hidden but the Tour's, which is only where one is set up)
            blocks = [b for b in blocks if module_of(b["id"]) != "tour"]
        # and one ticked on the board since the last run (the Integrations page's checkbox): its block, not run yet, so the
        # menu and the hub have every integration that's on, the next run its first
        blocks += self.not_run(blocks)
        # (a block whose tool serves a page of its own: its button's words, and whether it's open now — one not run yet
        # too: the button is always there)
        pages = self.tool_pages()
        for block in blocks:
            if block["id"] in pages:
                spec = TOOL_PAGES[pages[block["id"]]["kind"]]
                job = self.pages.get(block["id"])
                block["opens"] = {"label": spec["label"], "what": spec["what"], "open": bool(job and job.running()),
                                  "said": job.said() if job else "", **waits_on_you(block, spec)}
        acts = self.tool_actions()
        for block in blocks:
            if block["id"] in acts:
                spec = TOOL_ACTIONS[acts[block["id"]]["kind"]]
                lit = waits_on_you(block, spec)
                block["acts"] = {"label": spec["label"], "what": spec["what"], "running": self.acting == block["id"], "queued": f"act-{block['id']}" in self.queued,
                                 "said": self.acted.get(block["id"], ""), "waits": lit["waits"] is True and lit["count"] is not None, "count": lit["count"]}
        live = next((r for r in runs if r.live), None)
        self.reviewed()
        with self.lock:
            jobs = {slot: {"what": j.what, "running": j.running(), "rc": j.rc()} for slot, j in self.jobs.items()}
            queued = list(self.queued.values())
            wanted = ""
            if take:
                wanted, self.wanted = self.wanted, ""
            drawn = live is not None and any(j.drawn and j.running() for j in self.jobs.values())
            told = self.record or (live.folder if drawn and live is not None else "")   # (the board's own run, or the one drawn on this terminal)
            if take and told:   # (the board's word on which block to show: taken once — each time the board writes it — and
                # left where it is, a read never changing the record (safewrites); the board clears it as it opens a new page)
                path = os.path.join(told, "wanted")
                try:
                    st = os.stat(path)
                    said = (st.st_ino, st.st_mtime_ns, st.st_size)
                    if said != self.wanted_seen:
                        with open(path, encoding="utf-8") as fh:
                            wanted = fh.read().strip() or "hub"
                        self.wanted_seen = said
                except OSError:
                    pass
        plan = base.plan if base else {}
        return {"header": (base.state or {}).get("header") if base and base.state else (plan.get("header") if base else []),
                "commit": ((base.state or {}).get("commit") or plan.get("commit", "")) if base else "", "mode": base.mode if base else "local",
                "run": base.name if base else "",
                # the code's context, as the plan held it (callboard/plan.py: whose rules it's held to, the tag's phase, the gate, diff mode)
                "context": {k: plan.get(k) or ("" if k != "diff" else False) for k in ("rules", "phase", "tag", "gate", "diff", "branch")},
                # a run by hand's focus (the gate its blocks are held to) and why, and the whole board's light at each other gate
                "focus": str(plan.get("focus") or ""), "why": str(plan.get("why") or ""), "gates": plan.get("gates") if isinstance(plan.get("gates"), dict) else None,
                "lights": ((base.state or {}).get("lights") or {}) if base else {},
                "hub_key": str(plan.get("hub_key") or "h"), "letters": plan.get("letters") or {},
                "started": base.started if base else None, "ended": (base.state or {}).get("ended") if base else None,
                "live": {"run": live.name, "kind": live.kind, "header": (live.state or {}).get("header") or live.plan.get("header")} if live else None,
                "blocks": blocks, "modules": mods, "jobs": jobs, "queued": queued, "wanted": wanted, "history": [r.summary() for r in runs[:20]],
                "project": base.plan.get("project", ROOT) if base else ROOT}

    def not_run(self, blocks: list[dict]) -> list[dict]:
        """The integrations on the board (on, and set up) that no record has a block of yet: each a block waiting for its
        first run ("notrun"), its letter the file's (callboard/policy.py's letters, as the next plan gives it)."""
        try:
            ints = policy.Config(policy.find_file(self.root)).integrations()
        except (policy.ConfigError, OSError):
            return []
        have = {b["id"] for b in blocks}
        return [{"id": i["id"], "title": i["title"], "page": i["letter"], "key": i["letter"], "state": "notrun", "shown": "notrun",
                 "status": "NOT RUN YET", "note": "", "last": "on the board since the last run: Run again checks it",
                 "rc": None, "bar": None, "issues": [], "started": None, "ended": None, "run": "", "before": None, "live": False,
                 "detail": False, "cmd": i["cmd"], "fresh": True} for i in ints if i["id"] not in have]

    def modules(self) -> list[str] | None:
        """policy.modules for this project: None when its file can't be read (then nothing is hidden for it but the Tour's)."""
        try:
            return policy.modules(policy.Config(policy.find_file(self.root)))
        except (policy.ConfigError, OSError):
            return None

    def block(self, sid: str) -> tuple[Run, dict] | None:
        """The newest run's block of that id and the run it's in, None when no run has one."""
        for r in self.runs():
            for s in r.sections():
                if s["id"] == sid:
                    return r, s
        return None

    def log(self, q: dict) -> dict:
        """A block's output, as the board kept it (the newest record's): the log file the board named."""
        got = self.block(str(q.get("id", "")))
        if got is None:
            raise ValueError("no such block")
        run, s = got
        path = str(s.get("log") or "")
        if not path or os.path.dirname(os.path.dirname(path)) != run.folder:   # (the record's own logs/ only)
            path = os.path.join(run.folder, "logs", f"{s['id']}.log")
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read(KEEP + 1)
        except OSError:
            text = ""
        cut = len(text) > KEEP
        return {"id": s["id"], "run": run.name, "text": text[:KEEP], "cut": cut}

    def detail(self, q: dict) -> dict:
        """A block's detail, as its tool wrote it (callboard/progress.py's detail, in the newest record that has the block)."""
        got = self.block(str(q.get("id", "")))
        if got is None:
            raise ValueError("no such block")
        run, s = got
        data = _json(os.path.join(run.folder, "detail", f"{s['id']}.json"))
        return {"id": s["id"], "run": run.name, "detail": data}

    # ------------------------------------------------------------- callboard, run from here
    def busy(self, slot: str = "") -> bool:
        """Whether a run started here is still going (in ``slot`` alone, when one is named)."""
        with self.lock:
            return any(j.running() for s, j in self.jobs.items() if not slot or s == slot)

    def start(self, args: list[str], what: str, slot: str = "checks") -> dict:
        """callboard with these arguments (its mode first), one at a time in its slot, in the project; its own words (the
        banners, the board's lines without a terminal) to a log of yours alone — or, opened on a terminal with no other
        run drawing there, its board drawn on it as it goes (the log says so). The record it writes is what the page then shows."""
        with self.lock:
            job = self.jobs[slot]
            if job.running():
                raise Busy(f"{job.what} is still running")
            os.makedirs(self.runs_dir, exist_ok=True)
            job.log = os.path.join(self.runs_dir, LOGS[slot])
            job.drawn = self.terminal is not None and not any(j.drawn and j.running() for j in self.jobs.values())
            out = devpage.private(job.log)
            if job.drawn:
                out.write("Drawn on the terminal the UI was opened on.\n")
                out.flush()
            env = {k: v for k, v in os.environ.items() if k not in ("CALLBOARD_PROGRESS", "CALLBOARD_STEP")}
            to = self.terminal if job.drawn else out
            keys = self.keyboard if job.drawn and self.keyboard is not None else subprocess.DEVNULL
            if job.drawn:
                env["CALLBOARD_UI_OPEN"] = "1"   # (the board's u and letters: this UI told which page to show, none opened)
            try:
                job.proc = subprocess.Popen([self.script, *args], cwd=ROOT, env=env, stdin=keys, stdout=to,
                                            stderr=subprocess.STDOUT, start_new_session=True)
            finally:
                out.close()
            job.what = what
        return {"ok": True, "what": what}

    def leave(self) -> list[str]:
        """As the UI closes: a run drawn on its terminal with its keys stopped (as Ctrl-C stops the board, its terminal
        put back before the shell's prompt comes), the others left to finish; what's said of each."""
        said = []
        for job in self.jobs.values():
            if job.proc is not None and job.running() and job.drawn and self.keyboard is not None:
                with contextlib.suppress(OSError):
                    os.killpg(job.proc.pid, 15)
                with contextlib.suppress(subprocess.TimeoutExpired):
                    job.proc.wait(10)
                said.append(f"  {job.what} stopped, as Ctrl-C stops the board (its record is kept)")
            elif job.running():
                said.append(f"  {job.what} is still running: left to finish (its record is kept)"
                            + ("; its board goes on drawing here until it ends" if job.drawn else ""))
        return said

    def _mode(self, q: dict) -> list[str]:
        mode = str(q.get("mode") or "")
        if mode not in MODES:
            runs = self.runs()
            base = next((r for r in runs if r.kind in ("run", "checks")), None) or (runs[0] if runs else None)
            mode = base.mode if base and base.mode in MODES else "local"   # (a restart's record has no code)
        return [mode]

    def scan(self, q: dict) -> dict:
        """The checks again, as the page asks (its mode): callboard --checks-only. With a ``focus``, held to that gate
        (--focus: the page's Confirm results, on a run looked at as another gate)."""
        focus = str(q.get("focus") or "")
        if focus and focus not in policy.TABLES:
            raise ValueError("no such gate")
        return self.start([*self._mode(q), "--checks-only", *(["--focus", focus] if focus else [])],
                          f"the checks at the {focus} gate" if focus else "the checks")

    def rerun(self, q: dict) -> dict:
        """One block again (callboard --only <id>), its id one the page names."""
        sid = str(q.get("id", ""))
        if not sid.replace("_", "").isalnum():
            raise ValueError("no such block")
        return self.start([*self._mode(q), "--only", sid], f"{sid} again")

    def push(self, q: dict) -> dict:
        """Push: the code picked, copied to the NAS and the app restarted (callboard push <code> --sync-only)."""
        return self.start(["push", *self._mode(q), "--sync-only"], "the push", "remote")

    def restart(self, q: dict) -> dict:
        """Restart: the app restarted, nothing copied (callboard restart)."""
        return self.start(["restart"], "the restart", "remote")

    def setup(self, q: dict) -> dict:
        """Install what's missing: what the Environment block found, put here (callboard install-missing), from its page."""
        return self.start(["install-missing"], "installing what's missing")

    def status(self, q: dict) -> dict:
        """Connected to: how the NAS stands beside the code picked (callboard status <code> --json), and the Dionysus that answers
        at its web port (its open hello: who it is — its fingerprint and identity — and its version), each looked at now."""
        mode = str(q.get("mode") or "")
        if mode not in MODES:
            mode = self._mode({})[0]
        mark = local_mark() if mode == "local" else ""   # (taken first: an edit made while the NAS is asked is one it may not have seen)
        try:
            got = subprocess.run([self.script, "status", mode, "--json"], cwd=ROOT, capture_output=True, text=True, timeout=60,
                                 stdin=subprocess.DEVNULL, env={k: v for k, v in os.environ.items() if k not in ("CALLBOARD_PROGRESS", "CALLBOARD_STEP")})
            st = json.loads(got.stdout or "null")
        except subprocess.TimeoutExpired:   # (a NAS slow to answer: not known yet, rather than a failure)
            return {"error": "The remote took more than a minute to answer, so how it stands isn't known yet: refresh to ask again",
                    "slow": True, "mode": mode}
        except (OSError, ValueError) as e:
            return {"error": f"'callboard status' couldn't be run: {e}", "mode": mode}
        if not isinstance(st, dict):
            said = (got.stderr or "").strip().splitlines()
            return {"error": said[-1] if said else f"'callboard status' said nothing (exit {got.returncode})", "mode": mode}
        # Who answers there, as one record whatever the remote (who): a TrueNAS app that may be a Dionysus asked itself;
        # another kind of remote, from what callboard status read on it ([shows.remote]: a Home Assistant's own id, the
        # integration's version installed there)
        if st.get("formula", "truenas-app") == "truenas-app":
            st["hello"] = hello(str(st.get("host") or ""), st.get("web_port"))
            port = st.get("web_port")
            self.where = (str(st.get("host") or ""), port) if isinstance(port, int) and not isinstance(port, bool) else None
        elif isinstance(st.get("read"), dict):
            st["hello"] = read_who(st["read"])
        if mark:
            st["mark"] = mark
        shows = self._shows(str(st.get("remote") or ""))
        if shows:
            st["shows"] = shows
        return st

    def _shows(self, remote: str) -> str:
        """What the Connected to card names as what's pushed (callboard/tour.py's [shows]: a Home Assistant
        integration's name, not Home Assistant's), for the remote callboard status answered for; "" where it can't be worked out."""
        from callboard import tour
        try:
            entry = catalog.tour_entry(self._cfg(), self.root)["tour"]
            return str(tour.resolve(tour.laid(entry["shared"], entry["local"]), self.root, remote).get("shows") or "")
        except (tour.FormulaError, OSError, ValueError, KeyError, TypeError):
            return ""

    def edits(self, q: dict) -> dict:
        """The Local Copy's files as they stand now, as one word (local_mark; no SSH): what the Connected to card asks every
        few seconds, to ask callboard status again once the folder has changed since it last did."""
        return {"mark": local_mark()}

    def knock(self, q: dict) -> dict:
        """The Dionysus at the address callboard status last found, asked now and quickly (its open hello alone, no SSH):
        what the Connected to card asks every couple of seconds while the app starts up again after a restart or a push."""
        if not self.where:
            return {"url": "", "error": "no address to ask"}
        return hello(*self.where, timeout=2.0)

    def look(self, q: dict) -> dict:
        """A Tour's remote looked at now, for its card's lights on the Integrations page (callboard/discover.py: found,
        signed in, its system, its app, the folder a push copies to, its web page): ``table``, the remote's settings as
        the page has them, else as the files have ``remote`` (its name, "" for a Tour that names none). Every value is
        held to its setting's type before a word is sent. Read-only: nothing on the remote changes."""
        from callboard import discover, tour
        entry = catalog.tour_entry(self._cfg(), self.root)["tour"]
        table = tour.laid(entry["shared"], entry["local"])
        name = str(q.get("remote") or "")
        try:
            if isinstance(q.get("table"), dict):   # (as the page has it, saved or not: a remote being set up is looked at before it can be saved)
                one = {k: v for k, v in q["table"].items() if k not in tour.REMOTE_KEYS}
            elif "remotes" in table:
                one = tour.remotes(table).get(name)
                if one is None:
                    raise ValueError(f"{name or 'no name'}: not one of the Tour's remotes")
            else:
                one = table
            return {"remote": name, **discover.look({k: v for k, v in one.items() if k != "enabled"}, self.root)}
        except tour.FormulaError as e:
            raise ValueError(str(e)) from None

    def tool_pages(self) -> dict[str, dict]:
        """The project's integrations whose tool serves a page of its own (TOOL_PAGES), by block id: none when its
        file can't be read."""
        try:
            ints = policy.Config(policy.find_file(self.root)).integrations()
        except (policy.ConfigError, OSError):
            return {}
        return {i["id"]: i for i in ints if i.get("kind") in TOOL_PAGES and str(i.get("cmd") or "").endswith(" check")}

    def tool_actions(self) -> dict[str, dict]:
        """The project's integrations whose tool can put right what it found (TOOL_ACTIONS), by block id: none when its
        file can't be read."""
        try:
            ints = policy.Config(policy.find_file(self.root)).integrations()
        except (policy.ConfigError, OSError):
            return {}
        return {i["id"]: i for i in ints if i.get("kind") in TOOL_ACTIONS and str(i.get("cmd") or "").strip()}

    def after_checks(self, key: str, what: str, fn) -> dict:
        """``fn`` (a block's fix, a block's check) once the checks' slot is free: asked for while a run of the checks or a
        fix is at work, it waits its turn — by a thread of its own, started as soon as they end — rather than being
        refused (its button greyed until they end). One per ``key``: asked again, it's said to be waiting already. What
        the page is told: queued, and what."""
        with self.lock:
            if key in self.queued:
                return {"ok": True, "what": self.queued[key], "queued": True, "already": True}
            self.queued[key] = what

        def turn():
            while True:
                while self.busy("checks") or self.acting:
                    time.sleep(QUEUED)
                with self.lock:
                    self.queued.pop(key, None)
                try:
                    fn()
                    return
                except Busy:   # (another took the slot first: its turn again)
                    with self.lock:
                        self.queued[key] = what
                except (ValueError, OSError):   # (a fix that wrote nothing: act keeps what it said, for its block's page)
                    return
        threading.Thread(target=turn, name=f"queued-{key}", daemon=True).start()
        return {"ok": True, "what": what, "queued": True}

    def reviewed_file(self, sid: str) -> str:
        """Where a block's tool page, opened from here, says it has nothing left for you (REVIEWED)."""
        return os.path.join(self.runs_dir, f"ui-page-{sid}.reviewed")

    def reviewed(self) -> None:
        """Each block whose tool page, opened from here, has told this UI it has nothing left for you (REVIEWED: the
        Wardrobe's review page, every look approved) checked again (callboard --only <block>), so its light goes green
        with no press — waiting its turn behind a run of the checks — the run saying who asked for it: its page."""
        for sid in list(self.pages):
            path = self.reviewed_file(sid)
            try:
                with open(path, encoding="utf-8") as fh:
                    told = json.load(fh)
                os.remove(path)
            except (OSError, ValueError):
                continue
            told = told if isinstance(told, dict) else {}
            by = str(told.get("by") or "its page")
            n = told.get("approved")
            why = f"{n} approved just now" if isinstance(n, int) and n > 0 else "nothing left to approve"
            self.after_checks(f"reviewed-{sid}", f"{sid} again, as {by} asked once everything was approved ({why})",
                              lambda sid=sid, by=by, why=why: self.start([*self._mode({}), "--only", sid], f"{sid} again, as {by} asked ({why})"))

    def act(self, q: dict, wait: bool = True) -> dict:
        """A block's fix (TOOL_ACTIONS), from its button: the tool's own command in the project (as its tool page's is
        started: open_page), waited for, then the block again (callboard --only <block>, as its Run again), in the
        checks' slot — never while a run of the checks, or another fix, is under way: pressed then, it waits its turn
        (after_checks) and runs as soon as they end (``wait`` False: refused, Busy, as its turn comes and another took the
        slot first). A fix that ends with anything but 0 (one that wrote nothing, and said why) is kept to show on the
        block's page, and the block isn't run again."""
        sid = str(q.get("id") or "")
        got = self.tool_actions().get(sid)
        if got is None:
            raise ValueError(f"{sid or 'no block'}: nothing to put right from here")
        spec = TOOL_ACTIONS[got["kind"]]
        cmd = str(got["cmd"]).strip()
        cmd = cmd.removesuffix(" check") + " " + spec["args"]
        with self.lock:
            job = self.jobs["checks"]
            busy = job.what if job.running() else ""
            if (busy or self.acting) and not wait:
                raise Busy(f"{busy or spec['what'].capitalize()} is still running")
            if not busy and not self.acting:
                self.acting = sid
                self.acted.pop(sid, None)
        if busy or self.acting != sid:
            return self.after_checks(f"act-{sid}", f"{spec['what']}, then {sid} again, once {busy or spec['what']} ends",
                                     lambda: self.act(q, wait=False))
        try:
            env = {k: v for k, v in os.environ.items() if k not in ("CALLBOARD_PROGRESS", "CALLBOARD_STEP", "CALLBOARD_DETAIL")}
            env.update(home.env(), CALLBOARD_INTEGRATION=sid)
            try:
                ran = subprocess.run(["bash", "-c", cmd], cwd=self.root, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                                     text=True, timeout=ACTING)
                rc, out = ran.returncode, (ran.stdout or "") + (ran.stderr or "")
            except subprocess.TimeoutExpired:
                rc, out = -1, f"{spec['what'].capitalize()} took more than {int(ACTING)} seconds: given up on"
            except OSError as e:
                rc, out = -1, f"'{cmd}' couldn't be run: {e}"
            if rc != 0:
                said = "\n".join(line.rstrip() for line in out.strip().splitlines()[-12:])   # (its last words: what it held back, and why)
                with self.lock:
                    self.acted[sid] = said or f"'{cmd}' ended with {rc}"
                raise ValueError(said.splitlines()[-1] if said else f"'{cmd}' ended with {rc}")
            return self.start([*self._mode(q), "--only", sid], f"{spec['what']}, then {sid} again")
        finally:
            with self.lock:
                self.acting = ""

    def open_page(self, q: dict) -> dict:
        """A block's tool page (TOOL_PAGES), started from its button: the tool's own command, in the project, in a
        session of its own (as the board's r key starts it), so it opens its page in the browser and outlives this one.
        What it says goes to a file of yours alone (the review's, review.log beside its sample). One at a time per block:
        pressed again while it's up, it's asked to open its page in a tab again (devpage.AGAIN: its last tab may have
        just closed, and it not yet gone); one that's closing, as it was asked, is waited for (CLOSING s at most) and then
        started afresh — never "already open" with no tab to show. Nothing is approved by opening it: only the page's
        Approve buttons do."""
        sid = str(q.get("id") or "")
        got = self.tool_pages().get(sid)
        if got is None:
            raise ValueError(f"{sid or 'no block'}: no page of its own to open")
        spec = TOOL_PAGES[got["kind"]]
        cmd = str(got["cmd"])[: -len(" check")] + " " + spec["args"]
        env = {k: v for k, v in os.environ.items() if k not in ("CALLBOARD_PROGRESS", "CALLBOARD_STEP")}
        env.update(home.env(), CALLBOARD_INTEGRATION=sid, **{REVIEWED: self.reviewed_file(sid)})   # (told when it has nothing left for you: reviewed)
        already = self._launch(sid, ["bash", "-c", cmd], self.root, os.path.join(self.runs_dir, f"ui-page-{sid}.log"), spec["what"], env)
        return {"ok": True, "what": spec["what"], "already": already}

    def _launch(self, key: str, argv: list[str], cwd: str, log: str, what: str, env: dict[str, str]) -> bool:
        """A page served by a process of its own (a block's tool page, another project's UI), started in a session of its
        own so it opens its page in the browser and outlives this one; what it says goes to ``log``, a file of yours alone.
        One at a time per ``key``: asked again while it's up, it's asked to open its page in a tab again (devpage.AGAIN: its
        last tab may have just closed, and it not yet gone); one that's closing, as it was asked, is waited for (CLOSING s
        at most) and then started afresh — never "already open" with no tab to show. Whether it was up already."""
        with self.lock:
            job = self.pages.setdefault(key, Job("page"))
            proc, again = job.proc, job.log + ".again" if job.log else ""
            if job.running() and again:
                with open(again, "w", encoding="utf-8"):
                    pass
        if proc is not None and proc.poll() is None and again:
            if self._page_again(proc, again):
                return True
            try:
                proc.wait(CLOSING)
            except subprocess.TimeoutExpired:
                raise ValueError(f"The {what.replace('the ', '', 1)} is still closing: press it again in a moment") from None
        with self.lock:
            if job.proc is not proc and job.running():   # (another press started it meanwhile)
                return True
            os.makedirs(self.runs_dir, exist_ok=True)
            job.log = log
            with contextlib.suppress(OSError):
                os.remove(job.log + ".again")   # (a last one's ask, never taken: not this one's)
            out = devpage.private(job.log)
            try:
                job.proc = subprocess.Popen(argv, cwd=cwd, env={**env, devpage.AGAIN: job.log + ".again"}, stdin=subprocess.DEVNULL,
                                            stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
            finally:
                out.close()
            job.what = what
        return False

    # ------------------------------------------------------------- the other projects: the switcher on the project's name
    def _named_projects(self) -> list[str]:
        """The projects callboard knows of on this computer, newest first: each one the runs' records name (their plans'),
        then each one a UI was opened in (KNOWN, kept beside the records, so one whose records have all been cleared away
        is still there); this one's always. Each folder once, however its path is spelled (a Mac's: Ghostlight and
        ghostlight are one folder), and only those still there."""
        try:
            names = sorted((n for n in os.listdir(self.runs_dir) if n[:1].isdigit()), reverse=True)
        except OSError:
            names = []
        paths = [Run(os.path.join(self.runs_dir, n)).project for n in names]
        kept = _json(known_file(self.runs_dir))
        paths += [p for p in kept if isinstance(p, str)] if isinstance(kept, list) else []
        out, seen = [], set()
        for p in [*paths, self.root]:
            try:
                st = os.stat(p) if p else None
            except OSError:
                continue
            if st is None or not os.path.isdir(p) or (st.st_dev, st.st_ino) in seen:
                continue
            seen.add((st.st_dev, st.st_ino))
            out.append(os.path.realpath(p))
        return out

    def pages_kept(self) -> dict:
        """The pages started from here that are still up (a block's tool page, another project's UI), for a restart in
        place to look after again (adopt): each one's pid, log and what it is, by its key."""
        with self.lock:
            return {k: {"pid": j.proc.pid, "log": j.log, "what": j.what} for k, j in self.pages.items() if j.proc is not None and j.running()}

    def adopt(self, pages: dict) -> None:
        """The pages a UI started before it restarted itself in place, looked after again (Adopted: by their pids), so the
        switcher still sees them open and asks them to open a tab again rather than starting another."""
        with self.lock:
            for key, got in (pages or {}).items():
                if isinstance(got, dict) and isinstance(got.get("pid"), int):
                    job = self.pages.setdefault(str(key), Job("page"))
                    job.proc, job.log, job.what = Adopted(got["pid"]), str(got.get("log") or ""), str(got.get("what") or "")

    def remember(self) -> None:
        """This project put first in the list of those a UI was opened in (KNOWN: the switcher's, as the records are), at most
        KNOWN_MOST kept. Nothing said where it can't be written: the records still name it."""
        path = known_file(self.runs_dir)
        kept = _json(path)
        here = os.path.realpath(self.root)
        rest = [p for p in kept if isinstance(p, str) and p != here] if isinstance(kept, list) else []
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".tmp", "w", encoding="utf-8") as fh:
                json.dump([here, *rest][:KNOWN_MOST], fh, indent=1)
            os.replace(path + ".tmp", path)
        except OSError:
            pass

    def projects(self, q: dict) -> dict:
        """The switcher's list: each project callboard knows of (_named_projects) with its name and icon as its own page
        shows them (project), whether it's the one this page is for, and whether its UI started from here is up."""
        here = os.stat(self.root)
        out = []
        for p in self._named_projects():
            st = os.stat(p)
            job = self.pages.get("project:" + p)
            out.append({"path": p, **project(p), "current": (st.st_dev, st.st_ino) == (here.st_dev, here.st_ino),
                        "open": bool(job and job.running())})
        return {"projects": out}

    def open_project(self, q: dict) -> dict:
        """Another project's UI, picked on the switcher: ``callboard ui --no-scan`` started in that project, a server of its
        own (each project's UI is its own: its records, its settings, its runs), which opens its page in a tab of its own;
        one started from here already is asked to open its page again. Only a project the switcher lists (_named_projects),
        never any folder asked for."""
        asked = str(q.get("path") or "")
        try:
            st = os.stat(asked)
        except OSError:
            raise ValueError("that project isn't on this computer any more") from None
        path = next((p for p in self._named_projects() if (os.stat(p).st_dev, os.stat(p).st_ino) == (st.st_dev, st.st_ino)), "")
        if not path:
            raise ValueError("that folder isn't a project callboard knows of")
        name = project(path)["name"]
        if os.path.samefile(path, self.root):
            return {"ok": True, "name": name, "current": True, "already": True}
        env = own_env(os.environ)
        log = os.path.join(self.runs_dir, f"ui-project-{hashlib.sha256(path.encode()).hexdigest()[:12]}.log")
        already = self._launch("project:" + path, [self.script, "ui", "--no-scan"], path, log, f"the {name} UI", env)
        return {"ok": True, "name": name, "current": False, "already": already}

    @staticmethod
    def _page_again(proc: subprocess.Popen | Adopted, again: str, within: float = 4.0) -> bool:
        """Whether a tool page that's up took the ask to open its page again (it removes the file): False once it has
        ended, or when it leaves the ask there (it's closing)."""
        until = time.time() + within
        while time.time() < until:
            if not os.path.exists(again):
                return True
            if proc.poll() is not None:
                break
            time.sleep(0.1)
        with contextlib.suppress(OSError):
            os.remove(again)
        return False

    def ssh_key(self, q: dict) -> dict:
        """Make a key, pressed under a remote's refused sign-in where this computer has no SSH key: one made (never one
        replaced), and its public half to paste into the remote."""
        from callboard import discover
        return {"key": discover.make_key()}

    def stop(self) -> None:
        """The runs started here stopped, each one's process group with it."""
        with self.lock:
            for job in self.jobs.values():
                if job.proc is not None and job.running():
                    try:
                        os.killpg(job.proc.pid, 15)
                    except OSError:
                        pass

    # ------------------------------------------------------------- callboard.toml: the Integrations page, the Config tabs, the Gates page
    def _cfg(self) -> policy.Config:
        """The project's setup: its callboard.toml (with this computer's laid over), its callboard.local.toml alone, or —
        neither — the defaults callboard finds in it (defaults mode: written again now, in this computer's cache), so the
        baseline and the rules are there to see with no file in the project at all."""
        path = policy.find_file(self.root)
        if not path:
            path, _ = install.write_defaults(self.root)
        try:
            cfg = policy.Config(path)
            cfg.check()
        except policy.ConfigError as e:
            raise ValueError(f"{policy.FILE}: {e}") from None
        return cfg

    def broken(self, listed: list[dict]) -> None:
        """Each part found here (``evidence``) that the integration's last run couldn't run (exit 2: broken, not failed):
        its ``broken``, what that run said. With one part found, the run's; with several, each the run's last line names."""
        try:
            board = {b["id"]: b for b in self.view(take=False)["blocks"]}   # (not the page's: what it's to show is left for it)
        except (OSError, ValueError, KeyError):
            return
        for e in listed:
            b = board.get(e["id"]) if e["in_file"] else None
            if not b or b.get("rc") != policy.BROKEN:
                continue
            said = str(b.get("last") or b.get("status") or "it couldn't run")
            for x in e["evidence"]:
                if not x["off"] and (len(e["evidence"]) == 1 or x["what"].lower() in said.lower()):
                    x["broken"] = said

    def config(self, q: dict) -> dict:
        """callboard.toml as the page shows it: the file's tables (``data``), every integration (on the board or hidden, with
        its letter, the gates it runs at and the branches it's for), each kind's schema (its rules and settings: what a
        gate's "more rules" offers), and each integration's rules as they stand at each gate (callboard/policy.py's
        reading: ``said``, by gate — "" by hand — in the gate's own mode). One read (callboard/memo.py): what its parts
        ask of the project again (git, the files it tracks, the templates, the baseline) is worked out once."""
        with memo.once():
            return self._config()

    def warm(self) -> None:
        """The Integrations page's read worked out once, with nothing to show it to, as the page opens: what's kept while
        the files are the same (callboard/memo.py's while_same: the scripts with texts, Web Security's writes) and the
        modules it imports are ready when it's first asked for, and only what changed since is read again then."""
        try:
            self.config({})
        except Exception:   # noqa: BLE001 — what can't be read is said when the page asks for it, never here
            pass

    def _config(self) -> dict:
        """config's answer, read within one read."""
        cfg = self._cfg()
        said: dict[str, dict] = {}
        for i in cfg.integrations(all_=True):
            said[i["id"]] = {}
            for name in ("", *cfg.stages()):
                try:
                    there = not name or name in i["gates"]
                    said[i["id"]][name] = cfg.rules(i["id"], policy.Context(rules=name)).said() if there else []
                except policy.ConfigError as e:
                    said[i["id"]][name] = [f"({e})"]
        # the check tools (dev/tools.toml, else the install's): pinned there, fetched by callboard/checks.py — shown, not edited here
        tools = list(catalog.tool_pins(self.root).values())
        try:   # the Integrations page's list: the catalogue's entries and the file's own (callboard/catalog.py)
            listed = catalog.entries(cfg, self.root)
        except (policy.ConfigError, OSError, ValueError) as e:
            raise ValueError(f"the catalogue: {e}") from None
        self.broken(listed)
        # (``data``: the file at ``path`` as it is, what the tabs edit and save; ``local``: this computer's callboard.local.toml,
        # laid over it for everything shown, never saved into it)
        # (the baseline: what the project's own tools hold already, by integration — the rows every run lays under its rules)
        floors = {i["id"]: cfg.baseline_rows(i["id"]) for i in cfg.integrations(all_=True)}
        # (and of what's found here that isn't on the board — Coverage where its package isn't plain: what would hold it)
        from callboard import baseline
        held = baseline.rows(self.root)
        for e in listed:
            if not e["in_file"] and e["found"] and e["kind"] and e["id"] not in floors:
                try:
                    sch = policy.options_for(policy.schema(e["kind"]), e["cmd"])
                except policy.ConfigError:
                    continue
                floors[e["id"]] = baseline.held(held, e["kind"], e["cmd"], sch.settings, configured=not (cfg.defaults or cfg.local_only))
        # (each tool's own settings, callboard/toolsettings.py's: what the project's file says, and what holds with the layers)
        from callboard import browsers, measure, toolsettings
        for e in listed:
            if not any(t["id"] in toolsettings.OPTIONS for t in e["tools"]):
                continue
            web = any(t["id"] in toolsettings.PACKAGE_KEY for t in e["tools"])   # (the DHTML tools': in the package.json the web checks read)
            own_files = toolsettings.files(self.root, browsers.package_of(self.root, cfg, e["id"]) if web else None)
            found = toolsettings.layers(cfg, e["id"], own_files)
            own, eff = next((x["values"] for x in found if x["layer"] == "baseline"), {}), toolsettings.in_effect(found)
            project = next((x["values"] for x in found if x["layer"] == "project" or x.get("ground")), {})   # (callboard.toml's of what has no file; this computer's, where it stands in for it)
            for t in e["tools"]:
                opts = toolsettings.OPTIONS.get(t["id"], []) if toolsettings.RUNNER.get(t["id"]) != "unittests" or (e["kind"] == "tests" and (t["id"] != "python" or install.uses_pytest(self.root))) else []
                # (a test runner's: Unit Tests' alone, pytest's where the tests are pytest's. Each as the page draws it: what the
                # project says — its file's, or callboard.toml's of what has no file —, what holds and whose say it is, the floor
                # under each page that's edited, which way is stricter, and the file's keys that may undo a stricter layer's)
                may = toolsettings.undone(t["id"], own_files[t["id"]][0], found) if opts else {}
                # (and, with no callboard.toml, what the code was measured to meet as it stands: callboard/measure.py's)
                kept = measure.read(self.root, toolsettings.RUNNER.get(t["id"], "")).get(t["id"]) if opts and (cfg.defaults or cfg.local_only) else None
                if kept:
                    t["measured"] = {"errors": kept.get("errors"), "findings": kept.get("findings"), "version": kept.get("version"), "at": kept.get("at"),
                                     "options": {name: got.get("value") for name, got in (kept.get("options") or {}).items() if isinstance(got, dict)}}
                t["settings"] = [dict(o, held=toolsettings.is_held(t["id"], o), unset=toolsettings.default(o), caption=toolsettings.caption(o),
                                      project=(project if toolsettings.is_held(t["id"], o) else own).get(o["name"]), effect=eff.get(o["name"]),
                                      under=toolsettings.under(found, o["name"]), undone=may.get(o["name"]) or []) for o in opts]
                if t["settings"]:
                    t["settings_file"] = own_files[t["id"]][1]
                    t["settings_held"] = t["id"] in toolsettings.HELD   # (no file of its own: callboard's files hold its settings, the Project tab's in callboard.toml)
                    t["settings_of"] = toolsettings.NAMED.get(t["id"], t["name"])
        # (Web Security's checks as the project stands, for its panel: each with why it's left out, and what the project
        # lets in — from what the files say and the page checks' last run, nothing run here)
        from callboard import templates, websecurity
        for e in listed:
            if e["kind"] == websecurity.ID:
                try:
                    rec = websecurity.record(self.root)
                    e["websecurity"] = websecurity.page(self.root, websecurity.rows(self.root, rec), rec)
                except (templates.TemplateError, OSError, ValueError):
                    pass   # (said by Shared Code: a template that can't be read)
        return {"path": cfg.path, "read_only": cfg.read_only, "data": cfg.own, "local": cfg.local, "local_path": cfg.local_path,
                "local_only": alone(cfg), "defaults": cfg.defaults, "has_project": os.path.isfile(os.path.join(self.root, policy.FILE)),
                "local_name": policy.LOCAL, "baseline": floors, "hook": install.hook_state(self.root), "notes": cfg.notes, "standard": self._standard(cfg),
                "integrations": plan.beneath(cfg.integrations(all_=True)),   # (the board's order: a block under what it waits for)
                **stage_parts(cfg, self.root),
                "gates": gate_list(cfg),
                "rule_kinds": list(policy.RULE_KINDS),
                "hub_key": policy.letters(["Hub"])[0], "said": said,
                "kinds": list(policy.KIND_FILES), "tools": tools, "catalog": listed,
                "languages": [{"code": c, "name": n} for c, n in languages()],   # (what a target may name)
                "found": detect.finds(cfg, self.root),   # (what each setting tagged detect could be, found in the project: callboard/detect.py)
                "schemas": {k: {"title": policy.schema(k).title, "doc": policy.schema(k).doc,
                                "settings": {n: policy.setting_view(st, self.root) for n, st in policy.schema(k).settings.items()}}
                            for k in {i["kind"] for i in cfg.integrations(all_=True)} | {e["kind"] for e in listed if e["kind"]}}}

    def _standard(self, cfg: policy.Config | None = None) -> dict:
        """My standard as the page shows it (callboard/standard.py): the file as it is (``data``: [standard], [everywhere],
        [mine]), where it is, and whether this project counts as mine and why (``cfg``: the project's setup, where it's read already)."""
        where = standard.path()
        try:
            got = standard.load(where)
        except policy.ConfigError as e:
            return {"path": where, "exists": True, "error": str(e), "data": {}, "mine": False, "why": ""}
        mine, why = standard.mine(self.root, got)
        marked = ((got.get("standard") or {}).get("projects") or {}).get(os.path.realpath(self.root))
        # (its rules and settings hold here through the cascade, laid over the project's: only the integrations it asks for are checked for)
        short, missing = ([], standard.shortfalls(self._under(cfg), standard.overlay(self.root, got))[1]) if mine else ([], [])
        return {"path": where, "exists": os.path.isfile(where), "data": got, "mine": mine, "why": why, "marked": marked, "unset": standard.unset(self.root, got), "owners": (got.get("standard") or {}).get("owners") or [],
                "short": short, "missing": missing}

    def _under(self, cfg: policy.Config | None = None) -> dict:
        """The project's settings with the local file's, as my standard is checked against them (never with it laid over;
        ``cfg``: the project's setup, where it's read already)."""
        if cfg is None:
            try:
                cfg = self._cfg()
            except policy.ConfigError:
                return {}
        return policy.stricter(cfg.own, cfg.local)[0] if cfg.local and not cfg.local_only else cfg.own

    def save_standard(self, data: dict) -> dict:
        """My standard written whole, read first as this project would lay it (its rules have to make sense here)."""
        cfg = self._cfg()
        under = self._under()   # (the project and mine, without the standard as it was)
        over = standard.overlay(self.root, data)
        policy.Config(cfg.path, policy.stricter(under, over)[0]).check()
        where = standard.path()
        return {"ok": True, "path": where, "text": standard.save(data, where)}

    def tool_setting(self, q: dict) -> dict:
        """One of a tool's own settings, written into the project's file for it (callboard/toolsettings.py's write: the
        package.json the web checks read, Ruff's and pyright's own). Nothing is committed: the change is in the folder, to look at and commit."""
        from callboard import browsers, toolsettings
        cfg, id_ = self._cfg(), str(q.get("id") or "")
        if cfg.read_only:
            raise ValueError("this project is read only here")
        if id_ not in {i["id"] for i in cfg.integrations(all_=True)}:
            raise ValueError(f"no integration {id_!r}")
        name = str(q.get("name") or "")
        web = toolsettings.BY_NAME.get(name, ("",))[0] in (*toolsettings.PACKAGE_KEY, "typescript")
        folder = browsers.package_of(self.root, cfg, id_)[0] if web else ""
        return {"ok": True, "path": toolsettings.write(self.root, folder, name, q.get("value"))}

    def template(self, q: dict) -> dict:
        """A test template's copy written into the project (callboard/templates.py: made, or brought back in step), and
        its settings file where it has none. Nothing is committed: the change is in the folder, to look at and commit."""
        from callboard import templates
        name = str(q.get("name") or "")
        if name not in templates.registry():
            raise ValueError(f"no template {name!r}")
        changed = templates.sync(self.root, name)
        return {"ok": True, "changed": changed, **templates.state(self.root, name)}

    def websecurity(self, q: dict) -> dict:
        """What one of Web Security's settings leaves out (its checks ``off``, with the one reason ``why``), written to
        the project's callboard.toml (callboard/websecurity.py's set_checks). Nothing is committed: the change is in
        the folder."""
        from callboard import websecurity
        if self._cfg().read_only:
            raise ValueError("this project is read only here")
        off, why = q.get("off"), q.get("why")
        if not isinstance(off, list) or not all(isinstance(x, str) for x in off) or not isinstance(why, str):
            raise ValueError("off: the checks left out, and why: the reason, in words")
        try:
            text = websecurity.set_checks(self.root, str(q.get("setting") or ""), off, why)
        except policy.ConfigError as e:
            raise ValueError(f"{policy.FILE}: {e}") from None
        return {"ok": True, "text": text}

    def mark_mine(self, q: dict) -> dict:
        """This project marked mine (true), not mine (false), or left to its git remote (null), in my standard."""
        value = q.get("mine")
        if value not in (True, False, None):
            raise ValueError("mine: true, false or null")
        standard.set_mine(self.root, value)
        return {"ok": True, **self._standard()}

    def save_config(self, q: dict) -> dict:
        """The file written again from the page's tables (policy.save: checked first; refused when [config] read_only).
        Nothing is committed: the change is in the folder, to look at and commit as any other."""
        cfg = self._cfg()
        data = q.get("data")
        if not isinstance(data, dict):
            raise ValueError("no data to save")
        if q.get("file") == "standard":   # (my standard: in my home folder, every project's, never a project's file)
            try:
                return self.save_standard(data)
            except policy.ConfigError as e:
                raise ValueError(f"my standard: {e}") from None
        self._no_looser(cfg, data, q.get("file") == "local")
        if cfg.defaults:   # (the defaults callboard found, changed: the first change makes them this computer's own setup)
            return self._alone(data)
        if q.get("file") == "local":   # (this computer's own: callboard.local.toml, laid over the project's add only, never committed)
            try:
                path, text = policy.save_local(cfg, data)
            except policy.ConfigError as e:
                raise ValueError(f"{policy.LOCAL}: {e}") from None
            install.exclude(self.root, True)
            return {"ok": True, "path": path, "text": text}
        try:
            text = policy.save(cfg, data)
        except policy.ConfigError as e:
            raise ValueError(f"{policy.FILE}: {e}") from None
        return {"ok": True, "path": cfg.path, "text": text}

    def _no_looser(self, cfg: policy.Config, data: dict, local: bool) -> None:
        """A save of this computer's settings refused where it would newly set one of a tool's own looser than what's
        under it (callboard/toolsettings.py's looser: a setting can only be made stricter, a fact is the project's).
        One the file had that way already is left: the page and each run say it's left out."""
        import types

        from callboard import browsers, toolsettings
        if not (local or cfg.local_only or cfg.defaults):
            return
        was = cfg.local if local else cfg.own
        new = types.SimpleNamespace(own=cfg.own if local else data, local=data if local else {}, local_only=not local, defaults=False, is_mine=True, standard={})
        for id_, table in data.items():
            if id_ in ("integrations", "config", "gates") or not isinstance(table, dict) or not any(k in toolsettings.BY_NAME or k in toolsettings.DROPS for k in table):
                continue
            own_files = toolsettings.files(self.root, browsers.package_of(self.root, cfg, id_))
            for name, why in toolsettings.looser(new, id_, own_files):
                key = name + toolsettings.DROP if toolsettings.BY_NAME[name][1]["rule"] == "skips" else name
                if table.get(key) != ((was or {}).get(id_) or {}).get(key):
                    raise ValueError(f"{toolsettings.BY_NAME[name][1]['label']}: {why}")

    def switch(self, q: dict) -> dict:
        """An integration ticked on or off on the Integrations page (callboard/catalog.py's switch: a catalogue entry the
        file hasn't got added with its starter rules; off kept, enabled = false), or one put away in this project or brought
        back (``hide``), the file saved as the Config tabs save it."""
        cfg = self._cfg()
        key = str(q.get("key") or "")
        if not key:
            raise ValueError("no integration")
        if q.get("file") == "standard":   # (one my standard brings, in every project: added whole to a tree, or taken out of both)
            try:
                return self.switch_standard(cfg, key, bool(q.get("on")), str(q.get("scope") or "everywhere"))
            except policy.ConfigError as e:
                raise ValueError(f"my standard: {e}") from None
        try:
            # (``hide``: a catalogue entry put away in this project, or back — [catalog] hide, callboard/catalog.py's hide)
            data = catalog.hide(cfg.own, key.removeprefix("catalog:"), bool(q["hide"])) if "hide" in q else catalog.switch(cfg, cfg.own, key, bool(q.get("on")))
            if cfg.defaults:
                return self._alone(data)
            text = policy.save(cfg, data)
        except policy.ConfigError as e:
            raise ValueError(f"{policy.FILE}: {e}") from None
        return {"ok": True, "path": cfg.path, "text": text}

    def tour(self, q: dict) -> dict:
        """The Tour's [tour] table saved from the Integrations page: ticked on or off (``on``: callboard/catalog.py's
        switch_tour), or its settings (``shared``: the project's callboard.toml's; ``local``: this computer's, callboard.local.toml's
        — where the remote is and who signs in). Each file is written as the Config tabs write it, held to the formula first."""
        from callboard import tour
        cfg = self._cfg()
        entry = catalog.tour_entry(cfg, self.root)["tour"]
        one = cfg.local_only or cfg.defaults   # (one file here: this computer's own setup holds all of it)
        shared, local = dict(entry["shared"]), dict(entry["local"])
        if "on" in q:
            if not entry["formulas"]:
                raise ValueError(entry["error"] or "no Tour formula here")
            if shared or not local:
                shared = catalog.switch_tour(shared, bool(q["on"]), entry["formulas"], entry["default"])
            else:
                local = catalog.switch_tour(local, bool(q["on"]), entry["formulas"], entry["default"])
        else:
            if not isinstance(q.get("shared"), dict) or not isinstance(q.get("local"), dict):
                raise ValueError("no Tour settings to save")
            shared, local = q["shared"], ({} if one else q["local"])
            if one:
                shared = tour.laid(q["shared"], q["local"])   # (a remote's table into that remote's)
            # (a Tour that names its remotes: the panel sends each remote's table, in the file it's saved to, and which
            # is the default — a remote added, renamed or removed there. A save that says nothing of them leaves each
            # as the files have it; one that names none ([tour] remotes = {}) makes the Tour one remote again, unnamed)
            shared, local = dict(shared), dict(local)
            if not any(k in table for table in (shared, local) for k in tour.REMOTE_KEYS):
                for k in tour.REMOTE_KEYS:
                    for table, was in ((shared, entry["shared"]), (local, entry["local"])):
                        if k in was:
                            table[k] = was[k]
            for table in (shared, local):
                if table.get("remotes") == {}:
                    del table["remotes"]
            if "remotes" not in shared and "remotes" not in local:
                shared.pop("default", None)
                local.pop("default", None)
        try:
            tour.validate(tour.laid(shared, local))
        except tour.FormulaError as e:
            raise ValueError(str(e)) from None

        def put(data: dict, table: dict) -> dict:
            data = copy.deepcopy(data)
            if table:
                data["tour"] = table
            else:
                data.pop("tour", None)
            return data
        try:
            if cfg.defaults:
                return self._alone(put(cfg.own, shared))
            out = {"ok": True, "path": cfg.path}

            def mine() -> None:
                if not one and local != entry["local"]:
                    out["local_path"], _ = policy.save_local(cfg, put(cfg.local or {}, local))
                    install.exclude(self.root, True)
            # (each file is held to the Tour as the other then has it: where settings move from the project's file to
            # this computer's, this computer's is written first — the project's, without them, would not stand over the old one)
            first = False
            if not one and local != entry["local"]:
                try:
                    tour.validate(tour.laid(entry["shared"], local))
                    first = True
                except tour.FormulaError:
                    pass
            if first:
                mine()
                cfg = self._cfg()
            if shared != entry["shared"]:
                out["text"] = policy.save(cfg, put(cfg.own, shared))
            if not first:
                cfg = self._cfg()
                mine()
            return out
        except policy.ConfigError as e:
            raise ValueError(str(e)) from None

    def switch_standard(self, cfg: policy.Config, key: str, on: bool, scope: str) -> dict:
        """An integration my standard brings ticked on (a catalogue entry, added whole to [everywhere] or [mine] with its
        starter rules) or off (taken out of both)."""
        if scope not in standard.TREES:
            raise ValueError("scope: everywhere or mine")
        std = standard.load()
        if on:
            std[scope] = catalog.switch(cfg, std.get(scope) or {}, key, True)
        else:
            id_ = key.removeprefix("catalog:")
            for tree in standard.TREES:
                t = std.get(tree) or {}
                (t.get("integrations") or {}).pop(id_, None)
                t.pop(id_, None)
        return self.save_standard(std)

    def _alone(self, data: dict) -> dict:
        """Defaults mode's setup, changed, written as this computer's own (callboard.local.toml, the whole setup): from
        now on the project's set up here, and never committed."""
        try:
            path, text = install.write_alone(self.root, data)
        except policy.ConfigError as e:
            raise ValueError(f"{policy.LOCAL}: {e}") from None
        return {"ok": True, "path": path, "text": text}

    def make_project(self, q: dict) -> dict:
        """callboard.toml made for a project that has none, from the setup in view (defaults mode's, or this computer's
        callboard.local.toml): written, never committed. The page says first what that takes on."""
        cfg = self._cfg()
        if not alone(cfg):
            raise ValueError(f"{policy.FILE} is here already")
        data = cfg.own
        if q.get("fill"):   # (filled from my standard: what it asks of my own projects, laid over the setup in view — add only)
            import copy
            std = standard.load(standard.path())
            over = policy.laid(copy.deepcopy(std.get("everywhere") or {}), std.get("mine") or {})
            data = policy.stricter(data, over)[0]
            # (only what applies here: a tool my standard turns on that this project has nothing for — TypeScript with
            # no jsconfig.json — isn't taken on, nor that tool's own settings; what the setup in view said already stays)
            from callboard import toolsettings
            for e in catalog.entries(cfg, self.root):
                table = data.get(e["id"])
                if not isinstance(table, dict):
                    continue
                for t in e["tools"]:
                    if t.get("applies") is False:
                        for name in [t.get("option"), *(o["name"] for o in toolsettings.OPTIONS.get(t["id"], []))]:
                            if name and name in table and name not in (cfg.own.get(e["id"]) or {}):
                                del table[name]
                if not table and e["id"] not in cfg.own:
                    del data[e["id"]]
        try:
            path, text = install.write_project(self.root, data)
        except policy.ConfigError as e:
            raise ValueError(f"{policy.FILE}: {e}") from None
        made = []
        if q.get("fill") and isinstance(data.get("integrations"), dict) and "shared" in data["integrations"]:   # (my standard asks for Shared Code: and every shared test, copies its own tests run; one's left out only with a reason)
            from callboard import templates
            for name, t in templates.for_project(self.root).items():
                if not t.get("error") and templates.sync(self.root, name):
                    made.append(t["title"])
        if cfg.local_only:   # (the local file was the whole setup: now it's the same setup again, laid over; emptied)
            with open(cfg.path, "w", encoding="utf-8") as fh:
                fh.write(install.LOCAL_HEADER.format(what=f"Laid over {policy.FILE} table by table: what's set here wins, on this computer's board and UI."))
        return {"ok": True, "path": path, "text": text, "templates": made}

    def pins(self, q: dict) -> dict:
        """The check tools' pins beside their newest releases (callboard/pins.py: asked once an hour, or now with fresh)."""
        return {"pins": pins.cached(self.root, fresh=bool(q.get("fresh")))}

    def fetch_tools(self, q: dict) -> dict:
        """The pinned tools an integration is waiting on (callboard/catalog.py's to_fetch: on, with something here to run
        on, not on this computer yet) fetched now, as its first run would: asked from its row's Install now."""
        from callboard import checks
        cfg, id_ = self._cfg(), str(q.get("id") or "")
        entry = next((e for e in catalog.entries(cfg, self.root) if e["id"] == id_), None)
        if entry is None:
            raise ValueError(f"no integration {id_!r}")
        known, done, failed = checks.tools(), [], []
        for key in entry["to_fetch_ids"]:
            tool = known.get(key) or {}
            if tool.get("get") == "beside":   # (comes with the tools it's installed beside)
                continue
            got, why = checks.packages(key) if tool.get("get") == "npm" else checks.command(key)
            (done if got else failed).append(str(tool.get("name") or key) if got else why)
        return {"ok": not failed, "fetched": done, "failed": failed}

    def browsers(self, q: dict) -> dict:
        """The target browsers of an integration that runs the web checks (callboard/browsers.py): each layer's and the
        ones in effect, how many people each covers (the world's, each continent's), and what the newest run found a
        target lacks with what would clear it. ``layer`` and ``queries``: that layer as it would be, not saved yet."""
        from callboard import browsers
        cfg, id_ = self._cfg(), str(q.get("id") or "")
        if id_ not in {i["id"] for i in cfg.integrations(all_=True)}:
            raise ValueError(f"no integration {id_!r}")
        folder, package = browsers.package_of(self.root, cfg, id_)
        trial = {"layer": str(q["layer"]), "queries": [str(x) for x in q.get("queries") or []]} if q.get("layer") and isinstance(q.get("queries"), list) else None
        got = browsers.report(self.root, cfg, id_, package, folder, trial)
        try:
            text = self.log({"id": id_})["text"]
        except ValueError:
            text = ""
        groups = browsers.misses(text)
        found = [{"layer": x["layer"], "queries": x["queries"]} for x in got["layers"]]
        where = browsers.packages(self.root, folder)
        got["misses"] = browsers.passes(found, got["layers"], groups, where) if groups and got["ready"] else groups
        return got

    def move_pin(self, q: dict) -> dict:
        """A tool's pin moved to its newest release (callboard/pins.py's move: the file written in place, never committed)."""
        key = str(q.get("id") or "")
        got = pins.look(self.root, key)
        if not got:
            raise ValueError(f"no tool {key!r}")
        row = got[0]
        if row["error"]:
            raise ValueError(f"{row['name']}'s newest release couldn't be asked: {row['error']}")
        if not row["step"]:
            raise ValueError(f"{row['name']} {row['version']} is the newest already")
        try:
            file = pins.move(self.root, key, row["newest"])
        except (OSError, ValueError) as e:
            raise ValueError(f"{row['name']} couldn't be moved to {row['newest']}: {e}") from None
        pins.cached(self.root, fresh=True)
        return {"ok": True, "path": file, "name": row["name"], "version": row["newest"]}

    def gates(self, q: dict) -> dict:
        """The Gates page, the whole picture: each integration on the board with what it's held to at each gate (``grid``:
        its rules there as rows — the level, the words, whether GitHub shows it too; None where it isn't that gate's),
        what each gate looks at, the project's setup (the pre-push hook here, GitHub's switch and its workflow, the
        branches, the tags), and — a release's — the version, the change notes written since the last release and the
        manual release items with what's ticked of them for this version. The Version card's choices (what bump and the
        tags would make) are asked of git at length: they're ``versioning``'s, asked beside this, so the page is drawn
        without waiting for them (``versioned``: whether there's a card to fill in)."""
        cfg = self._cfg()
        env = dict(os.environ, CALLBOARD_REPO=self.root, CALLBOARD_CONFIG=cfg.path)
        with _env(env):
            version = cfg.version()   # ([config] version_file)
            try:
                r = cfg.rules("release", policy.Context(rules="release"))
                items = r.items("manual_items")
                notes_dir = r.text("notes_dir") or "changes"
                areas = r.items("areas")
            except policy.ConfigError:
                items, notes_dir, areas = [], "changes", []
        tag = policy.newest_tag(self.root, cfg, pre=False)
        found = notes.change_notes(self.root, notes_dir, tag)
        read = {n.path: n for n in notes.read(self.root, found, areas)}   # (each note's type and summary, and what's wrong with it)
        waiting = notes.read(self.root, notes.uncommitted(self.root, notes_dir), areas)   # (what a commit made now carries: its message)
        ticked = notes.manual_state(self.root, notes_dir, version)
        gh = gate.github_config(cfg)
        shared = policy.Config(cfg.path, local=False) if cfg.local_path and not cfg.local_only else cfg   # (a gate reads callboard.toml alone)
        layer = str(q.get("layer") or "project")   # (whose picture: the baseline's alone, the project's (what a gate holds), or this computer's with its own laid over)
        if layer in ("mine", "standard", "effect"):   # (with Local and my standard laid over: what holds here, by hand; In effect, all of it)
            shared = cfg

        grid = []
        for i in plan.beneath(shared.integrations()):
            row: dict = {"id": i["id"], "title": i["title"], "kind": i["kind"], "branches": i["branches"], "gates": {}}
            for g in shared.stages():   # (each gate the project uses, the baseline's where that's the picture)
                row["gates"][g] = None if g not in i["gates"] else baseline_rows(shared, i["id"]) if layer == "baseline" else rule_rows(shared, i["id"], g)

            grid.append(row)
        return {"github": gh, "workflow": os.path.isfile(os.path.join(self.root, WORKFLOW)), "workflow_path": WORKFLOW,
                "hook": install.hook_state(self.root), "local_only": alone(cfg), "defaults": cfg.defaults, "local_name": policy.LOCAL, "read_only": cfg.read_only,
                "gates": gate_list(shared), "grid": grid,
                **stage_parts(shared, self.root),
                "tags": cfg.table("tags"), "branches": {"release": cfg.release_branch(), "development": cfg.development_branch(),
                                                        "default": policy.default_branch(self.root).removeprefix("origin/")},
                "version": version, "last_release": tag, "notes_dir": notes_dir, "notes": found, "versioned": self._versioned(cfg),
                "note_list": [{"path": p, **({"type": n.type, "summary": n.summary, "breaking": n.breaking, "typed": n.typed, "problems": n.problems} if (n := read.get(p)) else {})}
                              for p in found],
                "message": notes.message(waiting), "areas": areas,
                "version_files": [x for x in [cfg.table("config").get("version_file"), *(release_also(cfg))] if x],
                "manual": [{"item": i, "done": bool(ticked.get(i))} for i in items]}

    def hook(self, q: dict) -> dict:
        """The pre-push hook in this checkout, and the commit-msg hook beside it, installed or taken out
        (callboard/install.py: a hook of the project's own is never written over): what was done, said."""
        if alone(self._cfg()):
            raise ValueError(f"this project is set up here only ({policy.LOCAL}): no gate reads it, so there's no hook to run")
        on = q.get("on", True)
        said = install.install_hook(self.root) if on else install.remove_hook(self.root)
        msg = install.install_message_hook(self.root) if on else install.remove_message_hook(self.root)   # (the commit-msg hook beside it: messages made of the change notes)
        said = "; ".join(x for x in (said, msg) if x)
        return {"ok": True, "said": said or "no hook of callboard's here", "hook": install.hook_state(self.root)}

    def stages(self, q: dict) -> dict:
        """What belongs to each gate, and the git events GitHub runs there ([gate.dev], [gate.stable], [gate.release]:
        ``gate``, the three tables whole), the file saved. A gate left with no branch and no tag is out of the file; one
        an integration still says rules at is refused, as the file's own check says it."""
        cfg = self._cfg()
        asked = q.get("gate")
        if not isinstance(asked, dict):
            raise ValueError("no gates")
        new: dict = {}
        for g in policy.STAGES:
            spec = got if isinstance(got := asked.get(g), dict) else {}
            kept = {k: [str(x).strip() for x in spec[k] if str(x).strip()] for k in ("branches", "tags", "warn_tags", "github") if isinstance(spec.get(k), list)}
            kept = {k: list(dict.fromkeys(v)) for k, v in kept.items() if v}
            kept["warn_tags"] = [t for t in kept.get("warn_tags", []) if t in kept.get("tags", [])]
            has = {"push": bool(kept.get("branches")) or g == policy.DEV, "pull_request": bool(kept.get("branches")) or g == policy.DEV, "tag": bool(kept.get("tags"))}
            kept["github"] = [e for e in kept.get("github", []) if has.get(e)]   # (an event the gate has nothing for isn't its to run)
            kept = {k: v for k, v in kept.items() if v}
            if kept or g == policy.DEV:
                new[g] = kept
        data = json.loads(json.dumps(cfg.own))
        data["gate"] = new
        try:
            policy.save(cfg, data)
        except policy.ConfigError as e:
            raise ValueError(f"{policy.FILE}: {e}") from None
        return {"ok": True, "said": "Saved what belongs to each gate"}

    def github(self, q: dict) -> dict:
        """GitHub's switch ([github] enabled) set, the file saved; switched on where the project has no workflow for the
        gates yet, callboard's is written (.github/workflows/gates.yml, from callboard/gates.yml: to commit). An existing
        workflow is never written over."""
        cfg = self._cfg()
        on = bool(q.get("on", True))
        data = json.loads(json.dumps(cfg.own))
        data.setdefault("github", {})["enabled"] = on
        try:
            policy.save(cfg, data)
        except policy.ConfigError as e:
            raise ValueError(f"{policy.FILE}: {e}") from None
        said = f"[github] enabled = {'true' if on else 'false'}"
        path = os.path.join(self.root, WORKFLOW)
        if on and not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            shutil.copyfile(os.path.join(os.path.dirname(os.path.abspath(__file__)), "gates.yml"), path)
            said += f"; wrote {WORKFLOW} (commit it: GitHub runs the gates from the next push)"
        return {"ok": True, "said": said}

    def _release(self, cfg: policy.Config):
        """callboard/release.py, told the project this page serves (its root and its callboard.toml) for a while."""
        from callboard import checks, release
        env = dict(os.environ, CALLBOARD_REPO=self.root, CALLBOARD_CONFIG=cfg.path)
        stack = contextlib.ExitStack()
        stack.enter_context(_env(env))
        stack.callback(setattr, release, "ROOT", release.ROOT)
        stack.callback(setattr, checks, "ROOT", checks.ROOT)
        release.ROOT = checks.ROOT = self.root
        return stack, release

    def versioning(self, q: dict) -> dict:
        """The Gates page's Version card: where the next release stands (``next``), the tags the code could be given now
        and the commit each makes first (``tagging``), and what bump would move the version to by each step (``bump``).
        Asked beside the page's own read (gates), as it asks git the most."""
        bumps, tagging, nxt = self._releasing(self._cfg())
        return {"bump": bumps, "tagging": tagging, "next": nxt}

    @staticmethod
    def _versioned(cfg: policy.Config) -> bool:
        """Whether the project has a Version card: a version file, in a project a gate reads."""
        return not alone(cfg) and bool(cfg.table("config").get("version_file"))

    def _releasing(self, cfg: policy.Config) -> tuple[list[dict], list[dict], str]:
        """The Version card's choices: what bump would move the version to by each step, the tags the code could be
        given now, and where the next release stands (callboard/release.py's bump_options, tag_options and next_up); none
        where the project has no version file."""
        if not self._versioned(cfg):
            return [], [], ""
        stack, release = self._release(cfg)
        with stack:
            try:
                return release.bump_options(), release.tag_options(cfg), release.next_up(cfg)
            except (OSError, ValueError, policy.ConfigError):
                return [], [], ""

    def bump(self, q: dict) -> dict:
        """The version bumped from the Gates page (callboard tool release bump: ``to`` a step, patch, minor or major),
        held to the Version check's rules: the files moved, said."""
        to = str(q.get("to") or "")
        if to not in ("patch", "minor", "major", "notes"):
            raise ValueError("bump by patch, minor or major, or as the notes suggest")
        to = "" if to == "notes" else to   # (bump's own way when it isn't told: what the notes suggest)
        cfg = self._cfg()
        stack, release = self._release(cfg)
        said: list[str] = []
        with stack:
            new = release.bump(to, said=said)
        memo.changed()
        return {"ok": True, "said": f"The version is {new} now: " + "; ".join(said) + " (to commit)"}

    def tag(self, q: dict) -> dict:
        """The code tagged from the Gates page (callboard tool release alpha, start, candidate or final: ``step``), the
        version files committed first where they don't say its version, never pushed: what git did, and the push to
        start it, said."""
        from callboard import release
        step = str(q.get("step") or "")
        if step not in release.STEP_PHASES:   # (refused before the project's set for release: nothing of it left set)
            raise ValueError("tag an alpha, a preview (start), a release candidate (candidate) or the release (final)")
        cfg = self._cfg()
        stack, release = self._release(cfg)
        out = io.StringIO()
        with stack, contextlib.redirect_stdout(out):
            rc = release.step(step, [])
        said = " ".join(out.getvalue().split())
        if rc != 0:
            raise ValueError(said or f"the {step} tag couldn't be made")
        return {"ok": True, "said": said}

    def note(self, q: dict) -> dict:
        """A change note written from the Gates page (callboard tool release notes add): its type, summary, and the area and
        what a user must do where it's breaking; its path said."""
        cfg = self._cfg()
        try:
            r = cfg.rules("release", policy.Context(rules="release"))
            where, areas = r.text("notes_dir") or "changes", r.items("areas")
        except policy.ConfigError:
            where, areas = "changes", []
        area = str(q.get("area") or "").strip()
        if area and areas and area not in areas:
            raise ValueError(f"{area!r} isn't one of [release] areas ({', '.join(areas)})")
        path = notes.write(self.root, where, str(q.get("type") or ""), str(q.get("summary") or ""), area=area, breaking=str(q.get("breaking") or "").strip())
        memo.changed()
        return {"ok": True, "said": f"Wrote {path} (to commit with the work)"}

    def tick(self, q: dict) -> dict:
        """A manual release item ticked (or unticked: done = false) for this version (callboard/notes.py: the file a project's release tool reads)."""
        item = str(q.get("item") or "")
        if not item:
            raise ValueError("no item")
        cfg = self._cfg()
        try:
            where = cfg.rules("release", policy.Context(rules="release")).text("notes_dir") or "changes"
        except policy.ConfigError:
            where = "changes"
        return {"ok": True, "said": notes.tick(self.root, where, cfg.version(), item, bool(q.get("done", True)))}


def release_also(cfg: policy.Config) -> list[str]:
    """The files besides the version file that say the version ([release] version_also): bump moves them too."""
    try:
        return cfg.rules("release", policy.Context(rules="release")).items("version_also")
    except policy.ConfigError:
        return []


def gate_list(cfg: policy.Config) -> list[dict]:
    """The gates as the page lists them: the ones the project uses, in the order code meets them (dev, stable,
    release), each looking at whatever its git event does."""
    return [{"id": g, "diff": False, "base": ""} for g in cfg.stages()]



def stage_parts(cfg: policy.Config, root: str) -> dict:
    """What the page needs of the gates dev, stable and release: what belongs to each and the git events GitHub runs there (``stage``: all three, an unused one empty), the starting points with
    this repository's branch names (``layouts``) and which of them the file matches (``layout``, "" for its own), the
    git events and the kinds of tag ([tags]'s patterns)."""
    kinds = [k for k in policy.TAG_KINDS if k == "release" or cfg.table("tags").get(k)]
    names = install.branches(root)
    main, dev = names.get("release") or "main", names.get("development") or "dev"
    stage = {g: {k: list(v) for k, v in policy.stage_spec(cfg.own, g).items() if isinstance(v, list)} for g in policy.STAGES}
    layouts: dict[str, dict] = {n: {"title": policy.LAYOUT_NAMES[n], "gate": policy.layout(n, main, dev, kinds)} for n in policy.LAYOUTS}

    def bare(spec: dict) -> dict:
        return {k: sorted(v) for k, v in spec.items() if k != "github" and v}
    now = {g: bare(s) for g, s in stage.items() if bare(s) or g == policy.DEV}
    match = next((n for n, lay in layouts.items() if {g: bare(s) for g, s in lay["gate"].items()} == now), "")
    return {"stage": stage, "layouts": layouts, "layout": match, "events": list(policy.EVENTS), "tag_kinds": kinds,
            "tag_patterns": {k: str(cfg.table("tags").get(k) or "") for k in kinds}, "used": list(cfg.stages())}


WORKFLOW = os.path.join(".github", "workflows", "gates.yml")   # (what GitHub runs the gates from: callboard/gates.yml, written there)


def rule_rows(cfg: policy.Config, id_: str, g: str) -> list[dict]:
    """An integration's rules at a gate, as the Gates page's rows: {"level", "text"} each — a level rule one
    row, a number's one per bar ("Coverage of changed lines below 90%"), targets one; worst first."""
    try:
        r = cfg.rules(id_, policy.Context(rules=g))   # (full mode: every rule it has there, a full-only one among them)
    except policy.ConfigError as e:
        return [{"level": "fail", "text": str(e)}]
    rows = []
    for name in r.held:
        s = r.schema.settings[name]
        words = s.label or name.replace("_", " ")
        unit = s.unit if s.unit == "%" else (" " + s.unit if s.unit else "")
        if s.kind == "level":
            rows.append({"level": r.level(name), "text": words})
        elif s.kind == "targets":
            t = r.targets(name)
            rows.append({"level": r.targets_level(name), "text": words + " below " + ", ".join(f"{v:g}% ({k})" if k != "*" else f"{v:g}%" for k, v in t.items())})
        else:
            for level, n in r.bars(name).items():
                rows.append({"level": level, "text": f"{words} {'below' if s.kind == 'threshold' else 'above'} {n:g}{unit}"})
    return sorted(rows, key=lambda x: policy.LEVELS.index(x["level"]))


def alone(cfg: policy.Config) -> bool:
    """A project with no callboard.toml: set up on this computer alone (callboard.local.toml), or not set up (defaults
    mode) — the page's Baseline and Mine, no Project, no gate."""
    return cfg.local_only or cfg.defaults


def baseline_rows(cfg: policy.Config, id_: str) -> list[dict]:
    """The baseline's rows for an integration, as the Gates page's (``rule_rows``): what its tools hold already."""
    r = cfg.rules(id_, policy.Context())
    out = []
    for name, v in cfg.baseline(id_).items():
        s = r.schema.settings[name]
        words = s.label or name.replace("_", " ")
        if isinstance(v, dict):
            out += [{"level": level, "text": f"{words} {'below' if s.kind == 'threshold' else 'above'} {n:g}{s.unit if s.unit == '%' else ''}"} for level, n in v.items()]
        else:
            out.append({"level": v, "text": words})
    return out


class _env:
    """The environment set for a while (the project the page serves, told to callboard/release.py's functions)."""

    def __init__(self, env: dict[str, str]):
        self.env, self.saved = env, dict(os.environ)

    def __enter__(self):
        os.environ.clear()
        os.environ.update(self.env)

    def __exit__(self, *_):
        os.environ.clear()
        os.environ.update(self.saved)


def local_mark() -> str:
    """The Local Copy as it stands, as one word that changes when it does: each of the project's files (what git keeps
    or would, checks.project_files) by its name, size and when it was last written, and the commit checked out. An edit,
    a new file, one deleted or a commit changes it, an edit to a file that was already uncommitted too. "" where nothing
    can be listed."""
    import hashlib

    from callboard import checks
    h = hashlib.sha256()
    try:
        head = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
        h.update(head.stdout.strip().encode() + b"\n")
    except (OSError, subprocess.SubprocessError):
        pass
    files = checks.project_files("*")
    for f in files:
        try:
            st = os.stat(os.path.join(ROOT, f))
        except OSError:
            continue
        h.update(f"{f}\0{st.st_size}\0{st.st_mtime_ns}\n".encode())
    return h.hexdigest()[:16] if files else ""


def fingerprint(public: str) -> str:
    """A Dionysus's fingerprint, of its public key, as its own pages show it: three groups of four characters."""
    import hashlib
    if not public:
        return ""
    h = hashlib.sha256(public.lower().encode()).hexdigest().upper()
    return "-".join(h[i:i + 4] for i in (0, 4, 8))


def hello(host: str, port, timeout: float = 4.0) -> dict:
    """The Dionysus at that address: its open hello (/peer/v1/hello: public facts only), as {"url", "fingerprint",
    "identity", "name", "version"}, or {"url", "error"} when nothing answers there as Dionysus."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", host) or not isinstance(port, int):
        return {"url": "", "error": "no address to ask"}
    url = f"http://{host}:{port}"
    try:
        with urllib.request.urlopen(url + "/peer/v1/hello", timeout=timeout) as r:   # (http to the NAS, as the app's own peers ask)
            got = json.loads(r.read(1 << 20))
    except (OSError, ValueError) as e:
        return {"url": url, "error": str(getattr(e, "reason", "") or e)}
    if not isinstance(got, dict) or got.get("app") != "plexcache":
        return {"url": url, "error": "what answers there isn't Dionysus"}
    ident = got.get("identity")
    ident = ident if isinstance(ident, dict) else {}
    return who(url, fingerprint(str(got.get("public") or "")), str(got.get("name") or ""), str(got.get("version") or ""),
               {k: str(ident.get(k) or "") for k in ("id", "short", "source", "name")}, "Dionysus")


def who(url: str, fp: str, name: str, version: str, identity: dict, product: str = "") -> dict:
    """Who answers on the remote, as the Connected to card draws it whatever the remote is: {"url", "fingerprint",
    "name", "version", "product" (what the version is of: "Dionysus"; "" where it's what's pushed), "identity" ({"id":
    its picture's, "short": the word under it, "source", "name"})}. A Dionysus's (hello) and another remote's (read_who)."""
    return {"url": url, "fingerprint": fp, "name": name, "version": version, "product": product,
            "identity": {k: str(identity.get(k) or "") for k in ("id", "short", "source", "name")}}


def read_who(read) -> dict:
    """Who answers on a remote that isn't a Dionysus, from what callboard status read there ([shows.remote]): its own
    id (a Home Assistant's instance uuid: its picture, and its fingerprint as a Dionysus's is of its key), the name
    under it, and the version of what's pushed installed there. Nothing read: an empty record, nothing drawn."""
    got = read if isinstance(read, dict) else {}
    id_, name = str(got.get("id") or ""), str(got.get("id_name") or "")
    return who("", fingerprint(id_), "", str(got.get("version") or ""), {"id": id_, "short": name[:16], "source": "own", "name": name})


def _ui(name: str) -> str:
    with open(os.path.join(UI, name), encoding="utf-8") as fh:
        return fh.read()


def identicon_js() -> str:
    """The app's own stIdenticon (the picture of an identity, as Dionysus draws it everywhere), for the page: the copy
    shipped in ui/, taken from app.js."""
    return _ui("identicon.js").strip()


# The project's own icon, found when callboard.toml doesn't name one ([config] icon). The kinds, best first:
#   a favicon (ICON_NAMES: an SVG before a PNG before an ICO, wherever it is);
#   one a page or a site's settings name as its icon (LINKED: an index.html's <link rel="icon">, Create React App's and
#     Vite's among them; MkDocs' theme favicon, Sphinx's html_favicon, Docusaurus' favicon);
#   a home screen icon (TOUCH: an Apple touch icon, a favicon generator's android-chrome-*.png and mstile-*.png);
#   a web app manifest's icons (MANIFESTS, *.webmanifest, a browser extension's manifest.json: what the app is
#     installed with);
#   an app's icon (APP: an Xcode asset catalogue's *.appiconset, the Dock's icon on a Mac; an Android app's
#     mipmap-*/ic_launcher.png, its round one, its ic_launcher-playstore.png; a Home Assistant integration's
#     brand/icon.png; a Tauri app's src-tauri/icons; an Electron app's build/icon.png or build/icons, or package.json's
#     build icon; a VS Code extension's package.json icon; an Expo app's app.json icon; a Flutter app's
#     flutter_launcher_icons image_path in pubspec.yaml; a Linux app's, its .desktop file's Icon, and
#     icons/hicolor/<size>/apps);
#   an icon by its name (NAMED: ICON_STEMS and ICON_SIZED, icon.svg, app-icon.png, icon-192.png, a Windows app's
#     app.ico..., in assets/, public/, static/, images/, resources/, wherever; or a picture named for the project,
#     harman_easytouch_resolver.png for Harman-EASY-Touch-Resolver);
#   else a logo (LOGO: LOGO_STEMS and LOGO_SIZED, logo.svg, brand.svg, mark.svg, logo-512.png...; MkDocs' theme
#     logo, Sphinx's html_logo, Docusaurus' navbar logo; the first picture in the README at the project's top, in
#     .github/ or docs/), a square one only, not a wordmark.
# Of a kind, the one nearest the project's top (by its sizes, an SVG, else the smallest PNG of at least ICON_PX pixels:
# size_sub), in no hidden folder (but SHOWN's: .github, where a README's pictures often are) or one of SKIP's (what's
# built or installed, not the project's own), at most ICON_DEPTH folders down; by its name, never a test's own
# (TEST_DIRS). A file a setting names is the project's (never an address, never outside it); one in a format a page
# can't show (a Mac's .icns) stands for its PNG, SVG or ICO beside it, where there is one. Of an icon in its sizes, the
# smallest of at least ICON_PX pixels (sharp at the size the page shows it, and small). One bigger than ICON_MAX isn't
# a tab icon: the next one found stands.
ICON_NAMES = ("favicon.svg", "favicon.png", "favicon.ico")
TOUCH_NAMES = ("apple-touch-icon.png", "apple-touch-icon-precomposed.png", "apple-icon.png")
TOUCH_SIZED = re.compile(r"^(android-chrome|mstile)-\d+x\d+\.png$")
MANIFESTS = ("manifest.json", "manifest.webmanifest", "site.webmanifest")
LAUNCHERS = ("ic_launcher.png", "ic_launcher_round.png", "ic_launcher-playstore.png")
ICON_STEMS = ("icon", "app-icon", "app_icon", "appicon")
ICON_SIZED = re.compile(r"^(app[-_]?)?icon[-_]?\d+(x\d+)?(@\dx)?$")
LOGO_STEMS = ("logo", "logo-icon", "logo-square", "logo-mark", "logomark", "brand", "mark", "symbol", "avatar")
LOGO_SIZED = re.compile(r"^logo[-_]?\d+(x\d+)?(@\dx)?$")
README_HEAD = 4096   # (how far into a README its picture is looked for: its top, where a project's logo is)
NAMED_TYPES = (".svg", ".png", ".ico")   # (an icon or a logo by its name)
LINKED, TOUCH, MANIFEST, APP, NAMED, LOGO = range(len(ICON_NAMES), len(ICON_NAMES) + 6)   # (the kinds after a favicon, best first)
ICON_TYPES = {".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon"}
ICON_DEPTH = 5
ICON_PX = 64
ICON_MAX = 256 * 1024
SKIP = {"node_modules", "venv", "dist", "build", "vendor", "__pycache__", "site-packages", "target", "DerivedData", "Pods"}
SHOWN = {".github"}
TEST_DIRS = {"test", "tests", "testdata", "fixtures", "__tests__", "spec"}


def png_size(path: str) -> tuple[int, int]:
    """A PNG's width and height in pixels (its IHDR), (0, 0) for what isn't one."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(24)
    except OSError:
        return (0, 0)
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return (0, 0)
    return (int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big"))


def png_width(path: str) -> int:
    """A PNG's width in pixels (its IHDR), 0 for what isn't one."""
    return png_size(path)[0]


def square(path: str) -> bool:
    """Whether a picture is square, within a tenth (a logo that's a mark, not a wordmark): a PNG's own size, an SVG's
    viewBox (else its width and height); an SVG that says neither, and an ICO, as square."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".png":
        w, h = png_size(path)
    elif ext == ".svg":
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                head = fh.read(4096)
        except OSError:
            return False
        num = r"[\"']\s*([\d.]+)(?:px)?\s*[\"']"
        box = re.search(r"viewBox\s*=\s*[\"']\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)", head)
        wh = re.search(r"<svg\b[^>]*?\bwidth\s*=\s*" + num, head), re.search(r"<svg\b[^>]*?\bheight\s*=\s*" + num, head)
        got = box.groups() if box else (wh[0][1], wh[1][1]) if wh[0] and wh[1] else None
        if not got:
            return True
        try:
            w, h = (float(n) for n in got)
        except ValueError:
            return True
    else:
        return True
    return w > 0 and h > 0 and w * 10 <= h * 11 and h * 10 <= w * 11


def app_icon(folder: str, names: list[str]) -> str:
    """Of an app's icon in its sizes (the PNGs in ``folder``), the smallest of at least ICON_PX pixels, else the biggest; "" for none."""
    sized = [(png_width(os.path.join(folder, n)), n) for n in sorted(names) if n.lower().endswith(".png")]
    sized = [(w, n) for w, n in sized if w]
    if not sized:
        return ""
    big = [(w, n) for w, n in sized if w >= ICON_PX]
    return os.path.join(folder, min(big)[1] if big else max(sized)[1])


def manifest_icon(path: str) -> str:
    """A web app manifest's icon (its "icons", a list; a browser extension's, sizes to files), the file it names: an SVG
    first, else the smallest PNG of at least ICON_PX pixels, else the biggest; a maskable one (cut to a shape) only where
    there's no other. "" for none, or for a manifest with no icons (a Home Assistant integration's, an npm package's). A
    src is the manifest's folder's, a leading / too (public/, static/: what a site serves from its top)."""
    try:
        if os.path.getsize(path) > ICON_MAX:
            return ""
        with open(path, encoding="utf-8") as fh:
            icons = json.load(fh).get("icons")
    except (OSError, ValueError, AttributeError):
        return ""
    if isinstance(icons, dict):
        icons = [{"src": v} for v in icons.values()]
    folder = os.path.dirname(path)
    best: list[tuple[bool, bool, tuple[int, int], str]] = []
    for i in icons if isinstance(icons, list) else []:
        src = i.get("src") if isinstance(i, dict) else None
        if not isinstance(src, str) or ":" in src or src.startswith("//"):   # (a file here, never an address)
            continue
        file = os.path.normpath(os.path.join(folder, src.split("?")[0].split("#")[0].lstrip("/")))
        ext = os.path.splitext(file)[1].lower()
        if ext not in ICON_TYPES or not os.path.isfile(file):
            continue
        w = png_width(file)
        purpose = str(i.get("purpose") or "any").split()
        best.append(("any" not in purpose, ext != ".svg", (0, w) if w >= ICON_PX else (1, -w), file))
    return min(best)[3] if best else ""


def size_sub(path: str) -> int:
    """Where an icon stands among its sizes, the lower the better: an SVG first (every size at once), then the smallest
    PNG of at least ICON_PX pixels, then the biggest of the rest; what says no size (an ICO) last."""
    if path.lower().endswith(".svg"):
        return 0
    w = png_width(path)
    return w if w >= ICON_PX else 2 ** 20 - w


def stem_key(name: str) -> str:
    """A name as a file named for it is matched: its letters and digits, in lower case (Harman-EASY-Touch-Resolver and
    harman_easytouch_resolver alike)."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def resolve(base: str, ref: object, root: str, tops: tuple[str, ...] = ("", "public", "static")) -> str:
    """The picture a setting names (``ref``, beside the file that names it, or in one of ``tops`` there: a leading / is
    a site's top, its public/ or static/), its path; "" for an address, what isn't there, or what's outside ``root``.
    One a page can't show (a Mac's .icns, a name with no extension) stands for its PNG, SVG or ICO beside it."""
    if not isinstance(ref, str) or not ref.strip() or re.match(r"^([a-z][a-z0-9+.-]*:|//)", ref.strip(), re.I):
        return ""
    rel = ref.strip().replace("%PUBLIC_URL%", "").split("?")[0].split("#")[0].lstrip("/")
    stem, ext = os.path.splitext(rel)
    tries = [rel] if ext.lower() in ICON_TYPES else [stem + e for e in NAMED_TYPES]
    for top in tops:
        for t in tries:
            path = os.path.realpath(os.path.join(base, top, t))
            if os.path.isfile(path) and os.path.commonpath([root, path]) == root:
                return path
    return ""


def _settings_text(path: str) -> str:
    """A settings file's text, its first ICON_MAX bytes; "" for one that can't be read."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read(ICON_MAX)
    except OSError:
        return ""


def _settings(path: str) -> dict:
    """A settings file's JSON, {} for one that isn't an object."""
    try:
        got = json.loads(_settings_text(path))
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


def declared(folder: str, names: list[str], root: str, readme: bool = False) -> tuple[list[tuple[int, str]], set[str]]:
    """The icons the files in ``folder`` name (as find_icon's kinds: LINKED, APP, LOGO), [(kind, path)]; and the
    icons a Linux app's .desktop file names by a theme's name, not a file's (found by that name: find_icon). With
    ``readme``, the first picture in the README here too."""
    got: list[tuple[int, str]] = []
    themed: set[str] = set()
    for n in names:
        low, path = n.lower(), os.path.join(folder, n)
        if low in ("index.html", "index.htm"):
            for tag in re.findall(r"<link\b[^>]*>", _settings_text(path), re.I):
                rel = re.search(r"\brel\s*=\s*[\"']([^\"']*)[\"']", tag, re.I)
                href = re.search(r"\bhref\s*=\s*[\"']([^\"']*)[\"']", tag, re.I)
                if rel and href and "icon" in rel[1].lower().split():   # (icon, shortcut icon; a touch icon is its own)
                    got.append((LINKED, resolve(folder, href[1], root)))
        elif low == "package.json":   # (a VS Code extension's icon; an Electron app's, electron-builder's build icon)
            data = _settings(path)
            build = data.get("build")
            got += [(APP, resolve(folder, ref, root, ("", "build"))) for ref in (data.get("icon"), build.get("icon") if isinstance(build, dict) else None)]
        elif low in ("app.json", "app.config.json"):   # (an Expo app's: expo.icon)
            data = _settings(path)
            expo = data.get("expo")
            got.append((APP, resolve(folder, (expo if isinstance(expo, dict) else data).get("icon"), root)))
        elif low == "pubspec.yaml":   # (a Flutter app's: flutter_launcher_icons' image_path)
            got += [(APP, resolve(folder, ref, root)) for ref in re.findall(r"^\s*image_path(?:_\w+)?\s*:\s*[\"']?([^\"'\s#]+)", _settings_text(path), re.M)]
        elif low.endswith(".desktop"):   # (a Linux app's: Icon=, a file, else a name in the icon theme)
            for ref in re.findall(r"^Icon\s*=\s*(\S+)\s*$", _settings_text(path), re.M):
                if os.path.splitext(ref)[1].lower() in ICON_TYPES or "/" in ref:
                    got.append((APP, resolve(folder, ref, root)))
                else:
                    themed.add(stem_key(ref))
        elif low in ("mkdocs.yml", "mkdocs.yaml"):   # (MkDocs' theme favicon and logo, in its docs_dir)
            text = _settings_text(path)
            docs = re.search(r"^docs_dir\s*:\s*[\"']?([^\"'\s#]+)", text, re.M)
            for key, kind in (("favicon", LINKED), ("logo", LOGO)):
                got += [(kind, resolve(os.path.join(folder, docs[1] if docs else "docs"), ref, root, ("",)))
                        for ref in re.findall(rf"^\s+{key}\s*:\s*[\"']?([^\"'\s#]+)", text, re.M)]
        elif low == "conf.py":   # (Sphinx's html_favicon and html_logo)
            text = _settings_text(path)
            for key, kind in (("html_favicon", LINKED), ("html_logo", LOGO)):
                ref = re.search(rf"^{key}\s*=\s*[\"']([^\"']+)[\"']", text, re.M)
                got.append((kind, resolve(folder, ref[1], root, ("", "_static")) if ref else ""))
        elif low.startswith("docusaurus.config."):   # (Docusaurus' favicon and navbar logo, in static/)
            text = _settings_text(path)
            fav = re.search(r"\bfavicon\s*:\s*[\"'`]([^\"'`]+)", text)
            logo = re.search(r"\blogo\s*:\s*\{[^}]*?\bsrc\s*:\s*[\"'`]([^\"'`]+)", text, re.S)
            got += [(LINKED, resolve(folder, fav[1], root, ("static",)) if fav else ""),
                    (LOGO, resolve(folder, logo[1], root, ("static",)) if logo else "")]
        elif readme and low in ("readme.md", "readme.markdown"):   # (the README's first picture: a project's logo, at its top)
            pic = re.search(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)|<img\b[^>]*?\bsrc\s*=\s*[\"']([^\"']+)", _settings_text(path)[:README_HEAD], re.I)
            got.append((LOGO, resolve(folder, (pic[1] or pic[2]) if pic else "", root, ("",))))
    return [(k, p) for k, p in got if p], themed


def find_icon(root: str, name: str = "") -> str:
    """The project's own icon (a favicon, one a page or a site's settings name, a home screen icon, a manifest's, an
    app's, an icon or a logo by its name: as above), its path; "" when it has none. ``name``, the project's (else its
    folder's): a picture named for it is an icon by its name."""
    root = os.path.realpath(root)
    found: list[tuple[int, int, int, str]] = []
    pictures: list[tuple[int, str, str]] = []   # (what may be named for the project or a .desktop's icon: depth, key, path)
    wanted: dict[int, set[str]] = {APP: set(), NAMED: {stem_key(name or os.path.basename(root))} - {""}}
    top = root.rstrip(os.sep).count(os.sep)
    for dirpath, dirs, names in os.walk(root):
        depth = dirpath.rstrip(os.sep).count(os.sep) - top
        tested = bool(TEST_DIRS.intersection(os.path.relpath(dirpath, root).split(os.sep)))
        base, parent = os.path.basename(dirpath), os.path.basename(os.path.dirname(dirpath))
        for n in names:
            low, path = n.lower(), os.path.join(dirpath, n)
            stem, ext = os.path.splitext(low)
            if low in ICON_NAMES:
                found.append((ICON_NAMES.index(low), depth, 0, path))
            elif low in TOUCH_NAMES:
                found.append((TOUCH, depth, TOUCH_NAMES.index(low), path))
            elif TOUCH_SIZED.match(low):
                found.append((TOUCH, depth, len(TOUCH_NAMES) + size_sub(path), path))
            elif low in MANIFESTS or ext == ".webmanifest":
                if got := manifest_icon(path):
                    found.append((MANIFEST, depth, 0, got))
            elif low in LAUNCHERS and (base.startswith("mipmap-") or low == "ic_launcher-playstore.png"):
                found.append((APP, depth, LAUNCHERS.index(low), path))
            elif base == "apps" and f"{os.sep}hicolor{os.sep}" in dirpath and ext in NAMED_TYPES:
                found.append((APP, depth, size_sub(path), path))
            elif tested or ext not in NAMED_TYPES:
                continue
            elif stem in ICON_STEMS or ICON_SIZED.match(stem) or (stem == "app" and ext == ".ico"):
                found.append((NAMED, depth, size_sub(path), path))
            elif (stem in LOGO_STEMS or LOGO_SIZED.match(stem)) and square(path):
                found.append((LOGO, depth, size_sub(path), path))
            else:
                pictures.append((depth, stem_key(stem), path))
        made, themed = declared(dirpath, names, root, readme=depth == 0 or base in SHOWN or (depth == 1 and base == "docs"))
        found += [(kind, depth, 0, p) for kind, p in made if kind != LOGO or square(p)]
        wanted[APP] |= themed
        apps = [app_icon(dirpath, names) if base.endswith(".appiconset") or (base == "icons" and parent == "src-tauri") else
                app_icon(dirpath, [n for n in names if n.lower().startswith("icon")]) if base == "brand" else ""]
        if "build" in dirs:   # (an Electron app's, in build/: looked in though what's built isn't)
            built = os.path.join(dirpath, "build")
            apps.append(os.path.join(built, "icon.png") if os.path.isfile(os.path.join(built, "icon.png")) else
                        app_icon(os.path.join(built, "icons"), sorted(os.listdir(os.path.join(built, "icons"))))
                        if os.path.isdir(os.path.join(built, "icons")) else "")
        found += [(APP, depth, 0, a) for a in apps if a]
        dirs[:] = sorted(d for d in dirs if (not d.startswith(".") or d in SHOWN) and d not in SKIP) if depth < ICON_DEPTH else []
    found += [(kind, depth, size_sub(p), p) for depth, key, p in pictures for kind in (APP, NAMED) if key in wanted[kind]]

    def fits(path: str) -> bool:
        try:
            return os.path.getsize(path) <= ICON_MAX
        except OSError:
            return False
    found = [f for f in found if fits(f[3])]
    return min(found)[3] if found else ""


def project(root: str = ROOT) -> dict:
    """Which project this page is callboard's for, so each one open is told apart: {"name", "icon"}. The name is callboard.toml's
    [config] name, else the project's folder's; the icon (a data: address, as the page's CSP takes pictures; "" for none)
    the file [config] icon names, inside the project, else its own favicon (find_icon). The page draws it beside the
    logo and on the tab icon (devui.html's showProject); where there's none, the name's first letter stands in."""
    root = os.path.realpath(root)
    try:
        own = policy.Config(policy.find_file(root)).table("config")
    except (policy.ConfigError, OSError, ValueError):
        own = {}
    name = own.get("name") if isinstance(own.get("name"), str) and own["name"].strip() else os.path.basename(root)
    named = own.get("icon") if isinstance(own.get("icon"), str) else ""
    path = os.path.realpath(os.path.join(root, named)) if named else find_icon(root, str(name))
    kind = ICON_TYPES.get(os.path.splitext(path)[1].lower(), "")
    icon = ""
    if path and kind and os.path.commonpath([root, path]) == root:   # (never a file outside the project)
        try:
            if os.path.getsize(path) <= ICON_MAX:
                with open(path, "rb") as fh:
                    icon = f"data:{kind};base64," + base64.b64encode(fh.read()).decode()
        except OSError:
            pass
    return {"name": str(name).strip(), "icon": icon}


def page(root: str = ROOT) -> str:
    """devui.html with the themes (their CSS and the script that picks one), the identicon, the settings drawer
    (callboard/settingslib/settings.js: what draws each setting's row), the UI's own looks and the project it's for
    (project) put in."""
    from callboard import settings, tour
    with open(PAGE, encoding="utf-8") as fh:
        html = fh.read()
    with open(EXTRA, encoding="utf-8") as fh:
        extra = fh.read()
    return (html.replace("/*THEMES*/", _ui("theme/themes.css"), 1).replace("/*EXTRA*/", extra, 1)
            .replace("/*THEME_JS*/", kit_script(), 1).replace("/*IDENTICON*/", identicon_js(), 1).replace("/*SETTINGS_JS*/", settings.drawer(), 1)
            .replace("/*PROJECT*/null", json.dumps(project(root)).replace("</", "<\\/"), 1)
            .replace("/*LOGOS*/null", json.dumps(tour.logos()).replace("</", "<\\/"), 1))


STATIC = "/static/"   # (where the page's own files are served: its table's GET /static/*)


def kit_script() -> str:
    """The theme kit's script (ui/theme/theme.js) as the page wears it: each file it loads given its integrity hash, read
    from the file as it's served (the kit's static/: secureheaders.integrity), for the page's Integrity-Policy."""
    from callboard import secureheaders
    script = _ui("theme/theme.js")
    for name in re.findall(r"__SRI_([\w.-]+)__", script):
        script = script.replace(f"__SRI_{name}__", secureheaders.integrity(os.path.join(KIT, "static", name)))
    return script


def files() -> dict[str, str]:
    """What the page loads besides itself: the stylesheet, and what the themes load (their fonts and the script that
    draws their decorations) — everything under the kit's static/ (ui/theme/static), by its address."""
    out = {}
    static = os.path.join(KIT, "static")
    for dirpath, _, names in os.walk(static):
        for n in sorted(names):
            full = os.path.join(dirpath, n)
            out[STATIC.lstrip("/") + os.path.relpath(full, static).replace(os.sep, "/")] = full
    return out


# How long the page can go without a tab's beat before it counts as closed (a tab that said goodbye counts sooner).
# A browser holds back a tab that's out of sight: Chrome lets its timers run once a minute after five minutes hidden
# (and on a Mac, a window covered by another is hidden), and freezes or discards one left in the background long enough
# (Safari too): no beat at all until it's looked at again. At 150 seconds the server stopped under a tab still open but
# set aside, and everything the page asked for after was "Failed to fetch". Now a working day: a tab looked at again
# within it finds its server there. Closing the tab still closes the server (its goodbye) once LINGER has passed.
BEAT_GONE = 12 * 3600.0
IDLE = 12 * 3600.0   # (seconds with nothing asked of the server — no tab polling — before it closes unused: devpage's idle)
LINGER = 10 * 60.0   # (seconds it stays up once its last tab is closed: a tab opened again from the browser's history finds it)


# A UI whose own code changes under it (callboard updated, or worked on) would go on serving the old code — its settings'
# rules, its pages — and say what the files on disk no longer mean. So it watches its code (Code), and once it has
# changed, nothing started here is running and a tab is open to come back to, it starts itself again in place (os.execv,
# the same process: the pages it opened still its children), on the same address with the same keys (devpage's kept), and
# the tab reloads by itself as the new one answers. While a run keeps it, the tab says it's waiting.
UI_KEPT = "CALLBOARD_UI_KEPT"   # (the environment's name for the file a restarted UI takes its address, keys and pages from)
RESTART_EVERY = 2.0   # (seconds between looks at whether it's time to start again)
TAB_SEEN = 30.0       # (a tab that beat within this long: one open to come back to)
CODE_KINDS = (".py", ".html", ".css", ".js", ".json", ".toml", ".svg")


class Code:
    """What the UI's code is: each file of callboard's own (its package, and bin/callboard) by its size and when it was
    written, as it was when the UI started; ``changed()`` whether it differs now (looked at once a second at most)."""

    def __init__(self, home: str = HOME):
        """Its code as it is now, under ``home`` (callboard's own folder): what later looks are held to."""
        self.home = home
        self.lock = threading.Lock()
        self.start = self.now()
        self.said, self.at = False, 0.0

    def now(self) -> str:
        """Its code's fingerprint as it is now: each file's path, size and when it was written, hashed."""
        found = []
        for top in (os.path.join(self.home, "callboard"), os.path.join(self.home, "bin")):
            for dirpath, dirs, names in os.walk(top):
                dirs[:] = sorted(d for d in dirs if d not in ("__pycache__", "node_modules", ".venv"))
                for n in sorted(names):
                    if top.endswith("bin") or n.endswith(CODE_KINDS):
                        try:
                            st = os.stat(os.path.join(dirpath, n))
                        except OSError:
                            continue
                        found.append(f"{os.path.relpath(os.path.join(dirpath, n), self.home)}:{st.st_size}:{st.st_mtime_ns}")
        return hashlib.sha256("\n".join(found).encode()).hexdigest()

    def changed(self) -> bool:
        """Whether its code differs now from when the UI started (once it has, it stays so)."""
        with self.lock:
            if not self.said and time.time() - self.at >= 1.0:
                self.at = time.time()
                self.said = self.now() != self.start
            return self.said


def take_kept() -> dict | None:
    """What a UI that restarted itself in place left for this one (UI_KEPT): its address and keys (devpage's kept) and the
    pages it had open; the file removed, and the name out of the environment, so nothing after this sees it."""
    path = os.environ.pop(UI_KEPT, "")
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        got = None
    with contextlib.suppress(OSError):
        os.remove(path)
    return got if isinstance(got, dict) and isinstance(got.get("port"), int) else None


def restart(data: Data, keys: dict) -> None:
    """This UI started again in place, on the code as it is now: its address, keys and open pages left in a file only you
    can read (take_kept), and the same command line run again (without a scan of its own: nothing was asked for)."""
    os.makedirs(data.runs_dir, exist_ok=True)
    path = os.path.join(data.runs_dir, f"ui-kept-{os.getpid()}.json")
    with devpage.private(path) as fh:
        json.dump({**keys, "pages": data.pages_kept()}, fh)
    argv, skip = [], False
    for a in sys.orig_argv:   # (the page it was opened on isn't asked for again: the tab is where it was)
        if skip or a.startswith("--open="):
            skip = False
            continue
        skip = a == "--open"
        if not skip:
            argv.append(a)
    if "--no-scan" not in argv:
        argv.append("--no-scan")
    print("callboard's code changed: the UI starts again on it, at the same address (the tab reloads by itself).", flush=True)
    sys.stdout.flush()
    sys.stderr.flush()
    os.execve(sys.executable, argv, {**os.environ, UI_KEPT: path})  # noqa: S606 — (the UI replaces itself in place: the same interpreter and its own command line)


def serve(data: Data, open_browser: bool = True, port: int = 0, ready=None, first: str = "", scan: bool = True,
          idle: float = IDLE, kept: dict | None = None, code: Code | None = None, again=restart) -> int:
    """The page, until it's closed (or Ctrl-C): a fresh scan of the checks started first when nothing is under way (once
    the page's address is said, so a board drawn on the terminal comes under it). ``kept``: a restart's (take_kept): the
    address, keys and pages it had. Once callboard's code changes under it (``code``), it starts again in place
    (``again``: restart) when nothing started here runs and a tab is open to come back to."""
    scan = scan and not data.busy() and not any(r.live for r in data.runs())
    code = code or Code()
    ended, keys, seen, wanted = threading.Event(), dict(kept or {}), [0.0], [False]
    keys.pop("pages", None)
    if kept:
        data.adopt(kept.get("pages") or {})

    def stale() -> bool:   # (asked at each tab's beat: the page says it's waiting, and reloads once the new one answers)
        if code.changed():
            seen[0] = time.time()
            return True
        return False

    def keep(info: dict) -> None:
        keys.update(info)

    def restart_when_free() -> None:
        while not ended.wait(RESTART_EVERY):
            if code.changed() and not data.busy() and time.time() - seen[0] < TAB_SEEN:
                wanted[0] = True
                ended.set()   # (devpage's watch stops the server: then it starts again, below)
                return
    threading.Thread(target=restart_when_free, name="callboard-restart", daemon=True).start()

    def started(*got):
        if scan:
            try:
                data.scan({})
            except (ValueError, OSError) as e:
                print(f"The checks couldn't be started: {e}", flush=True)
        if ready:
            ready(*got)
    if first:
        data.wanted = first
    data.remember()   # (this project on the switcher's list of every UI's)
    memo.serving()   # (from here on, as the pages are served: the warming below keeps nothing for the process's life but what's checked)
    threading.Thread(target=data.warm, name="callboard-warm", daemon=True).start()   # (the Integrations page's read, ready before it's clicked)
    html = page(data.root)

    def served(token: str) -> str:
        return html.replace("__TOKEN__", token, 1).replace("/*BEAT*/", devpage.beat(token, 5), 1)
    # (the Integrations page's heavy reads: asked by many tabs at once, worked out once for them all — memo.together)
    routes_get = {"/api/run": lambda q: data.view(), "/api/output": data.log, "/api/detail": data.detail, "/api/status": data.status, "/api/hello": data.knock, "/api/edits": data.edits,
                  "/api/config": memo.together(data.config), "/api/pins": memo.together(data.pins), "/api/gates": memo.read(data.gates),   # (the Gates page: one read, as /api/config is)
                  "/api/versioning": memo.read(data.versioning),   # (its Version card: a read of its own, asked beside it)
                  "/api/browsers": data.browsers, "/api/look": data.look, "/api/projects": data.projects}
    routes_post = {"/api/scan": data.scan, "/api/rerun": data.rerun, "/api/push": data.push, "/api/restart": data.restart, "/api/setup": data.setup,
                   "/api/config": data.save_config, "/api/integration": data.switch, "/api/pins": data.move_pin, "/api/tick": data.tick, "/api/bump": data.bump, "/api/note": data.note, "/api/tag": data.tag,
                   "/api/hook": data.hook, "/api/stages": data.stages, "/api/github": data.github, "/api/project-file": data.make_project, "/api/mine": data.mark_mine,
                   "/api/template": data.template, "/api/websecurity": data.websecurity, "/api/browsers": data.browsers, "/api/fetch-tools": data.fetch_tools,
                   "/api/tool-setting": data.tool_setting, "/api/tour": data.tour, "/api/ssh-key": data.ssh_key, "/api/look": data.look,
                   "/api/open-page": data.open_page, "/api/act": data.act, "/api/open-project": data.open_project}
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "routes_devui.json"), encoding="utf-8") as fh:
        table = devpage.routes.load(fh.read())   # (everything the page can be asked: what isn't there is refused at the door)
    devpage.serve("callboard", served, routes_get, routes_post, table=table, files=files(), gone=(3.0, BEAT_GONE), busy=data.busy,
                  idle=(idle, "callboard ui"), linger=LINGER, port=port, open_browser=open_browser, ready=started, ended=ended,
                  stale=stale, kept=keys if kept else None, keep=keep,
                  note="Ctrl-C to stop; it stops by itself once the page is closed and nothing is running")
    if wanted[0] and keys.get("port"):
        try:
            again(data, keys)   # (restart: never comes back, the process is the new code's from here)
            return 0
        except OSError as e:   # (it can't: closed, saying how to open it on the new code)
            print(f"callboard's code changed, and the UI couldn't start again on it ({e}): 'callboard ui' opens it afresh.", flush=True)
    for line in data.leave():
        print(line)
    return 0


def main(args: list[str]) -> int:
    """``callboard ui``: the UI's server started on this computer (its port, the record it opens on, whether a scan runs
    first) and the page opened in the browser."""
    record, first, port, from_board = "", "", 0, False
    open_browser, scan = True, True
    rest = list(args)
    while rest:
        a = rest.pop(0)
        if a == "--record" and rest:
            record = rest.pop(0)
        elif a == "--open" and rest:
            first = rest.pop(0)
        elif a.startswith("--port=") or (a == "--port" and rest):
            port = int(a.split("=", 1)[1] if "=" in a else rest.pop(0))
        elif a == "--no-browser":
            open_browser = False
        elif a == "--no-scan":
            scan = False
        elif a == "--from-board":
            from_board = True
        else:
            print(f"devui: unknown option {a}", file=sys.stderr)
            return 2
    terminal = sys.stdout.fileno() if sys.stdout.isatty() and not from_board else None   # (the board's own terminal: never)
    keyboard = sys.stdin.fileno() if terminal is not None and sys.stdin.isatty() else None   # (its keys, the board's as on the command line)
    data = Data(record=record or None, terminal=terminal, keyboard=keyboard)
    saved = sys.stdout, sys.stderr
    if from_board and record:   # (the terminal is the board's: what this says goes to the record)
        sys.stdout = sys.stderr = devpage.private(os.path.join(record, "ui.log"))
    try:
        return serve(data, open_browser=open_browser, port=port, first=first, scan=scan and not record, kept=take_kept())
    finally:
        if from_board and record:
            sys.stdout.close()
            sys.stdout, sys.stderr = saved


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool devui", options=("--record=", "--open=", "--port=", "--no-browser", "--no-scan", "--from-board"))
    sys.exit(main(sys.argv[1:]) if _rc is None else _rc)
