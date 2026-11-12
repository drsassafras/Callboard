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
--sync-only``, Restart ``restart``), one at a time, and the page shows the record that run writes. Its Connected to says
where callboard pushes and how the NAS stands beside the code picked (``callboard status <code>``), and which Dionysus answers
there: its fingerprint and identicon, as its own pages show them (its open /peer/v1/hello, at TN_WEB_PORT; the identicon
drawn by app.js's own stIdenticon, put in the page). Opened with nothing under way, it starts a fresh scan of the checks
(``--checks-only``, as the last run was: its code), unless --no-scan.

Besides the board: the Integrations page (every integration callboard.toml lists, on the board or hidden, and its letter),
a Config tab per integration (its rules as they stand for each role — callboard/policy.py's reading — and the file's own
tables, saved back to callboard.toml from the page unless [config] read_only: the whole file written again, never
committed), and the Gates page (the gates and what GitHub runs of them, the tags and phases, the change notes written
since the last release, and the manual release items, ticked here: python3 dev/release.py tick).

The board opens it too (u, or a block's letter: --record is that run's, --open the block; --from-board: what it says
goes to ui.log in the record, the terminal being the board's), and tells an open page which block to show ("wanted" in
the record). The page is served as the dev tools' pages are (callboard/devpage.py: this computer, the browser that opened it)
in the app's own themes (plexcache/themes.py, plexcache/web/app.css; its own looks in callboard/devui.css, outside the style
guide: no approval is asked for the dev tools' pages). It closes once the page is closed and no run of its own is under way.
"""

import json
import os
import re
import subprocess
import sys
import threading
import time
import tomllib
import urllib.request

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the code a check reads)
MODULE_OF = {"sync": "tour"}   # (a block's module, where it isn't the integration of its id: the Tour's copy and restart)

from callboard import devpage, gate, notes, policy  # noqa: E402

SCRIPT = home.SCRIPT
PAGE = os.path.join(home.LIB, "devui.html")
EXTRA = os.path.join(home.LIB, "devui.css")
# The page's looks: a copy of Dionysus's themes, shipped with callboard (ui/refresh.py takes it again from Plex Cache).
UI = os.path.join(home.LIB, "ui")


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


def _json(path: str):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


class Run:
    """One record: the plan callboard wrote for it and, once the board ran, how it stood (state.json, as it goes)."""

    def __init__(self, folder: str):
        self.folder = folder
        self.name = os.path.basename(folder)
        self.plan = _json(os.path.join(folder, "plan.json")) or {}
        self.state = _json(os.path.join(folder, "state.json"))
        try:
            self.fresh = time.time() - os.path.getmtime(os.path.join(folder, "state.json")) < FRESH
        except OSError:
            self.fresh = False

    @property
    def kind(self) -> str:
        return str(self.plan.get("kind") or "run")

    @property
    def mode(self) -> str:
        return str(self.plan.get("mode") or "local")

    @property
    def done(self) -> bool:
        return bool(self.state and self.state.get("done"))

    @property
    def live(self) -> bool:
        """Under way: the board is writing its state (and hasn't said it's done)."""
        return self.state is not None and not self.done and self.fresh

    @property
    def started(self) -> float | None:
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


class Data:
    """The records, read anew at each request (the board writes them as it goes), and the runs started from the page."""

    def __init__(self, runs: str | None = None, record: str | None = None, script: str = SCRIPT, root: str = ROOT):
        self.runs_dir = runs or runs_dir()
        self.root = root   # (the project: its callboard.toml, for the Config tabs and the Gates page)
        self.record = record   # (the board's own run, when it opened the page: where "wanted" is written)
        self.script = script
        self.job: subprocess.Popen | None = None   # (the one run of callboard started here, while it runs)
        self.job_what = ""
        self.job_log = ""
        self.lock = threading.Lock()
        self.wanted = ""   # (a block the board asked the page to show, not yet taken)

    # ------------------------------------------------------------- the records
    def runs(self) -> list[Run]:
        """Every record, newest first (they're named by when they started)."""
        try:
            names = sorted((n for n in os.listdir(self.runs_dir) if n[:1].isdigit()), reverse=True)
        except OSError:
            return []
        out = []
        for n in names:
            folder = os.path.join(self.runs_dir, n)
            if os.path.isfile(os.path.join(folder, "plan.json")):
                out.append(Run(folder))
        return out

    def view(self) -> dict:
        """The board as it stands, across the records: each block from the newest record that has it (a block run again on
        its own, or the copy alone, over the last full run), what it said the time before (``before``), the run under way,
        and the history. One rule, not a judgement: the newest word on each block is the board's own."""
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
            blocks = [b for b in blocks if MODULE_OF.get(b["id"], b["id"]) in mods]
        live = next((r for r in runs if r.live), None)
        with self.lock:
            job = {"what": self.job_what, "running": self.job is not None and self.job.poll() is None,
                   "rc": None if self.job is None or self.job.poll() is None else self.job.returncode}
            wanted, self.wanted = self.wanted, ""
        if self.record:   # (the board's word on which block to show: taken once)
            path = os.path.join(self.record, "wanted")
            try:
                with open(path, encoding="utf-8") as fh:
                    wanted = fh.read().strip() or "hub"
                os.unlink(path)
            except OSError:
                pass
        plan = base.plan if base else {}
        return {"header": (base.state or {}).get("header") if base and base.state else (plan.get("header") if base else []),
                "commit": ((base.state or {}).get("commit") or plan.get("commit", "")) if base else "", "mode": base.mode if base else "local",
                "run": base.name if base else "",
                # the code's context, as the plan held it (callboard/plan.py: the role its branch or tag's phase gives it, the gate, diff mode)
                "context": {k: plan.get(k) or ("" if k != "diff" else False) for k in ("role", "phase", "tag", "gate", "diff", "branch")},
                "hub_key": str(plan.get("hub_key") or "h"), "letters": plan.get("letters") or {},
                "started": base.started if base else None, "ended": (base.state or {}).get("ended") if base else None,
                "live": {"run": live.name, "kind": live.kind, "header": (live.state or {}).get("header") or live.plan.get("header")} if live else None,
                "blocks": blocks, "modules": mods, "job": job, "wanted": wanted, "history": [r.summary() for r in runs[:20]],
                "project": base.plan.get("project", ROOT) if base else ROOT}

    def modules(self) -> list[str] | None:
        """policy.modules for this project: None when its file can't be read (then nothing is hidden for it)."""
        try:
            return policy.modules(policy.Config(policy.find_file(self.root)))
        except (policy.ConfigError, OSError):
            return None

    def block(self, sid: str) -> tuple[Run, dict] | None:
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
    def busy(self) -> bool:
        with self.lock:
            return self.job is not None and self.job.poll() is None

    def start(self, args: list[str], what: str) -> dict:
        """callboard with these arguments (its mode first), one at a time, in the project; its own words (the banners, the
        board's lines without a terminal) to a log of yours alone. The record it writes is what the page then shows."""
        with self.lock:
            if self.job is not None and self.job.poll() is None:
                raise ValueError(f"{self.job_what} is still running")
            os.makedirs(self.runs_dir, exist_ok=True)
            self.job_log = os.path.join(self.runs_dir, "ui-job.log")
            out = devpage.private(self.job_log)
            env = {k: v for k, v in os.environ.items() if k not in ("CALLBOARD_PROGRESS", "PLEXCACHE_PROGRESS", "CALLBOARD_STEP")}
            try:
                self.job = subprocess.Popen([self.script, *args], cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                            stderr=subprocess.STDOUT, start_new_session=True)
            finally:
                out.close()
            self.job_what = what
        return {"ok": True, "what": what}

    def _mode(self, q: dict) -> list[str]:
        mode = str(q.get("mode") or "")
        if mode not in MODES:
            runs = self.runs()
            base = next((r for r in runs if r.kind in ("run", "checks")), None) or (runs[0] if runs else None)
            mode = base.mode if base and base.mode in MODES else "local"   # (a restart's record has no code)
        return [mode]

    def scan(self, q: dict) -> dict:
        return self.start([*self._mode(q), "--checks-only"], "the checks")

    def rerun(self, q: dict) -> dict:
        sid = str(q.get("id", ""))
        if not sid.replace("_", "").isalnum():
            raise ValueError("no such block")
        return self.start([*self._mode(q), "--only", sid], f"{sid} again")

    def push(self, q: dict) -> dict:
        """Push: the code picked, copied to the NAS and the app restarted (callboard push <code> --sync-only)."""
        return self.start(["push", *self._mode(q), "--sync-only"], "the push")

    def restart(self, q: dict) -> dict:
        """Restart: the app restarted, nothing copied (callboard restart)."""
        return self.start(["restart"], "the restart")

    def status(self, q: dict) -> dict:
        """Connected to: how the NAS stands beside the code picked (callboard status <code>), and the Dionysus that answers
        at its web port (its open hello: who it is — its fingerprint and identity — and its version), each looked at now."""
        mode = str(q.get("mode") or "")
        if mode not in MODES:
            mode = self._mode({})[0]
        try:
            got = subprocess.run([self.script, "status", mode], cwd=ROOT, capture_output=True, text=True, timeout=60,
                                 stdin=subprocess.DEVNULL, env={k: v for k, v in os.environ.items() if k not in ("CALLBOARD_PROGRESS", "PLEXCACHE_PROGRESS", "CALLBOARD_STEP")})
            st = json.loads(got.stdout or "null")
        except subprocess.TimeoutExpired:   # (a NAS slow to answer: not known yet, rather than a failure)
            return {"error": "The NAS took more than a minute to answer, so how it stands isn't known yet: refresh to ask again",
                    "slow": True, "mode": mode}
        except (OSError, ValueError) as e:
            return {"error": f"callboard status couldn't be run: {e}", "mode": mode}
        if not isinstance(st, dict):
            said = (got.stderr or "").strip().splitlines()
            return {"error": said[-1] if said else f"callboard status said nothing (exit {got.returncode})", "mode": mode}
        st["hello"] = hello(str(st.get("host") or ""), st.get("web_port"))
        return st

    def stop(self) -> None:
        with self.lock:
            if self.job is not None and self.job.poll() is None:
                try:
                    os.killpg(self.job.pid, 15)
                except OSError:
                    pass

    # ------------------------------------------------------------- callboard.toml: the Integrations page, the Config tabs, the Gates page
    def _cfg(self) -> policy.Config:
        path = policy.find_file(self.root)
        if not path:
            raise ValueError(f"no {policy.FILE} in {self.root} (callboard init writes one)")
        try:
            cfg = policy.Config(path)
            cfg.check()
        except policy.ConfigError as e:
            raise ValueError(f"{policy.FILE}: {e}") from None
        return cfg

    def config(self, q: dict) -> dict:
        """callboard.toml as the page shows it: the file's tables (``data``), every integration (on the board or hidden, with
        its letter), and each integration's rules as they stand for each role (callboard/policy.py's reading: ``said``, by
        role, full and diff mode) — what the Config tab shows beside the tables it edits."""
        cfg = self._cfg()
        said: dict[str, dict] = {}
        for i in cfg.integrations(all_=True):
            said[i["id"]] = {}
            for role in cfg.roles:
                try:
                    said[i["id"]][role] = {"full": cfg.rules(i["id"], policy.Context(role=role)).said(),
                                           "diff": cfg.rules(i["id"], policy.Context(role=role, diff=True)).said()}
                except policy.ConfigError as e:
                    said[i["id"]][role] = {"full": [f"({e})"], "diff": []}
        tools: list[dict] = []
        try:   # the check tools (dev/tools.toml): pinned there, fetched by callboard/checks.py — shown, not edited here
            own = os.path.join(self.root, "dev", "tools.toml")   # (the project's pins, else the install's)
            with open(own if os.path.isfile(own) else os.path.join(home.LIB, "tools.toml"), "rb") as fh:
                for key, t in tomllib.load(fh).items():
                    tools.append({"id": key, "name": str(t.get("name") or key), "version": str(t.get("version") or ""),
                                  "get": str(t.get("get") or ""), "package": str(t.get("package") or ""),
                                  "config": str(t.get("config") or ""), "upstream": str(t.get("upstream") or "")})
        except OSError:
            pass
        # (``data``: the file at ``path`` as it is, what the tabs edit and save; ``local``: this computer's callboard.local.toml,
        # laid over it for everything shown, never saved into it)
        return {"path": cfg.path, "read_only": cfg.read_only, "data": cfg.own, "local": cfg.local, "local_path": cfg.local_path,
                "integrations": cfg.integrations(all_=True),
                "roles": cfg.roles, "hub_key": policy.letters(["Hub"])[0], "said": said,
                "kinds": list(policy.KIND_FILES), "tools": tools,
                "languages": [{"code": c, "name": n} for c, n in languages()],   # (what a target may name)
                "schemas": {k: {"title": policy.schema(k).title, "doc": policy.schema(k).doc,
                                "settings": {n: dict(st.__dict__) for n, st in policy.schema(k).settings.items()}}
                            for k in {i["kind"] for i in cfg.integrations(all_=True)}}}

    def save_config(self, q: dict) -> dict:
        """The file written again from the page's tables (policy.save: checked first; refused when [config] read_only).
        Nothing is committed: the change is in the folder, to look at and commit as any other."""
        cfg = self._cfg()
        data = q.get("data")
        if not isinstance(data, dict):
            raise ValueError("no data to save")
        try:
            text = policy.save(cfg, data)
        except policy.ConfigError as e:
            raise ValueError(f"{policy.FILE}: {e}") from None
        return {"ok": True, "path": cfg.path, "text": text}

    def gates(self, q: dict) -> dict:
        """The Gates page: each gate as callboard.toml holds it and whether GitHub runs it ([github], [gates]), the tags and
        the phases, the version and the change notes written since the last release (dev/release.py), and the manual
        release items with what's ticked of them for this version."""
        cfg = self._cfg()
        env = dict(os.environ, CALLBOARD_REPO=self.root, CALLBOARD_CONFIG=cfg.path)
        with _env(env):
            version = cfg.version()   # ([config] version_file)
            try:
                r = cfg.rules("release", policy.Context(role="release"))
                items = r.items("manual_items")
                notes_dir = r.text("notes_dir") or "changes"
            except policy.ConfigError:
                items, notes_dir = [], "changes"
        tag = policy.newest_tag(self.root, cfg, pre=False)
        found = notes.change_notes(self.root, notes_dir, tag)
        ticked = notes.manual_state(self.root, notes_dir, version)
        gh = gate.github_config(cfg)
        return {"github": gh, "gates": {g: {"diff": bool(cfg.table("gates", g).get("diff")), "github": gh[g]} for g in gate.GATES},
                "tags": cfg.table("tags"), "phases": {p: cfg.phase_role(p) for p in cfg.table("phases")},
                "branches": {b: spec.get("role", "") for b, spec in cfg.table("branches").items() if isinstance(spec, dict)},
                "version": version, "last_release": tag, "notes_dir": notes_dir, "notes": found,
                "manual": [{"item": i, "done": bool(ticked.get(i))} for i in items]}

    def tick(self, q: dict) -> dict:
        """A manual release item ticked (or unticked: done = false) for this version (callboard/notes.py: the file a project's release tool reads)."""
        item = str(q.get("item") or "")
        if not item:
            raise ValueError("no item")
        cfg = self._cfg()
        try:
            where = cfg.rules("release", policy.Context(role="release")).text("notes_dir") or "changes"
        except policy.ConfigError:
            where = "changes"
        return {"ok": True, "said": notes.tick(self.root, where, cfg.version(), item, bool(q.get("done", True)))}


class _env:
    """The environment set for a while (the project the page serves, told to dev/release.py's functions)."""

    def __init__(self, env: dict[str, str]):
        self.env, self.saved = env, dict(os.environ)

    def __enter__(self):
        os.environ.clear()
        os.environ.update(self.env)

    def __exit__(self, *_):
        os.environ.clear()
        os.environ.update(self.saved)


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
    return {"url": url, "fingerprint": fingerprint(str(got.get("public") or "")), "name": str(got.get("name") or ""),
            "version": str(got.get("version") or ""),
            "identity": {k: str(ident.get(k) or "") for k in ("id", "short", "source", "name")}}


def _ui(name: str) -> str:
    with open(os.path.join(UI, name), encoding="utf-8") as fh:
        return fh.read()


def identicon_js() -> str:
    """The app's own stIdenticon (the picture of an identity, as Dionysus draws it everywhere), for the page: the copy
    shipped in ui/, taken from app.js."""
    return _ui("identicon.js").strip()


def page() -> str:
    """devui.html with the themes (their CSS and the script that picks one), the identicon and the UI's own looks put in."""
    with open(PAGE, encoding="utf-8") as fh:
        html = fh.read()
    with open(EXTRA, encoding="utf-8") as fh:
        extra = fh.read()
    return (html.replace("/*THEMES*/", _ui("themes.css"), 1).replace("/*EXTRA*/", extra, 1)
            .replace("/*THEME_JS*/", _ui("theme.js"), 1).replace("/*IDENTICON*/", identicon_js(), 1))


def files() -> dict[str, str]:
    """What the page loads besides itself: the stylesheet, and what the themes load (their fonts and the script that
    draws their decorations) — everything under ui/static, by its address."""
    out = {}
    static = os.path.join(UI, "static")
    for dirpath, _, names in os.walk(static):
        for n in sorted(names):
            full = os.path.join(dirpath, n)
            out["static/" + os.path.relpath(full, static).replace(os.sep, "/")] = full
    return out


def serve(data: Data, open_browser: bool = True, port: int = 0, ready=None, first: str = "", scan: bool = True,
          idle: float = 3600.0) -> int:
    """The page, until it's closed (or Ctrl-C): a fresh scan of the checks started first when nothing is under way."""
    if scan and not data.busy() and not any(r.live for r in data.runs()):
        try:
            data.scan({})
        except (ValueError, OSError) as e:
            print(f"The checks couldn't be started: {e}")
    if first:
        data.wanted = first
    html = page()

    def served(token: str) -> str:
        return html.replace("__TOKEN__", token, 1).replace("/*BEAT*/", devpage.beat(token, 5), 1)
    routes_get = {"/api/run": lambda q: data.view(), "/api/log": data.log, "/api/detail": data.detail, "/api/status": data.status,
                  "/api/config": data.config, "/api/gates": data.gates}
    routes_post = {"/api/scan": data.scan, "/api/rerun": data.rerun, "/api/push": data.push, "/api/restart": data.restart,
                   "/api/config": data.save_config, "/api/tick": data.tick}
    devpage.serve("callboard", served, routes_get, routes_post, files=files(), gone=(3.0, 30.0), busy=data.busy,
                  idle=(idle, "callboard ui"), port=port, open_browser=open_browser, ready=ready,
                  note="Ctrl-C to stop; it stops by itself once the page is closed and nothing is running")
    if data.busy():
        print(f"  {data.job_what} is still running: left to finish (its record is kept)")
    return 0


def main(args: list[str]) -> int:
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
    data = Data(record=record or None)
    saved = sys.stdout, sys.stderr
    if from_board and record:   # (the terminal is the board's: what this says goes to the record)
        sys.stdout = sys.stderr = devpage.private(os.path.join(record, "ui.log"))
    try:
        return serve(data, open_browser=open_browser, port=port, first=first, scan=scan and not record)
    finally:
        if from_board and record:
            sys.stdout.close()
            sys.stdout, sys.stderr = saved


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
