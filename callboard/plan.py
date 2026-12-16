#!/usr/bin/env python3
"""The board's plan, from the project's callboard.toml: which integrations run, in what order, and what each block is.

    python3 callboard/plan.py <request.json> <plan.json>    # writes the plan (callboard/board.py's); prints the check ids

callboard (the shell script) works out what the run is — the code, where it goes, how the NAS stands, the Sync block —
and writes that as the request; everything about the checks comes from here, so the board, the UI and GitHub's gates
put the same blocks on, with the same rules (callboard/policy.py). The request:

    {"want": "check",          # copy | check | insync | passed | nothing | unreachable | checks | restart | only
     "code": "local", "src": "/the/code", "root": "/the/project", "self": "/path/to/callboard",
     "orig_args": ["dev", "--tests-first"],   # (what callboard was run with: the copy's own section runs it again)
     "env": {"CALLBOARD_RULES": "…", …},       # what every check is told (callboard/policy.py's context)
     "tty": true, "dry_run": false, "tests_first": false, "no_sample": false, "skip_tests": false, "skip_future": false,
     "only": "",                # (--only: the block's id, or several with commas between; "": every block)
     "sync": {…} | null, "sync_more": [{…}], "changes": 12, "passed": {"when": "4 minutes ago (…)", "last": {"unit": "…"}},
     "future_passed": true, "label": "Local Copy on Dev", "commit": "a1b2c3d + uncommitted", "action": "check",
     "sync_only": false, "checks_only": false, "ui": {"cmd": "python3 …/devui.py", "cwd": "…"}}

The plan's sections (callboard/board.py): each integration that's on and set up, in the file's order, as a check (its exit
code read the one way: 4 a warning, 3 a note, 5 not run), a block that only tells (not set up, skipped, already passed),
or, for the dependencies and the style guide, the two-step blocks they are. The check ids printed are the sections
whose result the run's outcome is (callboard records them for next time).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the code a check reads)
from callboard import budget, policy  # noqa: E402

RECORDED = ("tests", "previews", "checks")   # (the kinds whose pass is kept for the code: not run again while the code stays the same)


SMALL = {"a", "an", "the", "of", "to", "in", "on", "at", "for", "and", "or"}


def titled(text: str) -> str:
    """Words as a title has them: each word's first letter a capital, but the small ones inside it and anything that isn't
    a plain word (a tag, a version)."""
    words = text.split()
    return " ".join(w.capitalize() if w.replace("'", "").isalpha() and (i == 0 or w not in SMALL) else w for i, w in enumerate(words))


def q(cmd: str) -> str:
    """A command as the plan shows it."""
    return cmd


def told(i: dict, head: str, line: str) -> dict:
    """A block that only tells, grey: its header ``head``, its one line ``line``."""
    return {"id": i["id"], "title": i["title"], "cmd": f"printf '%s\\n' {shlex.quote(line)}", "info": head, **page(i)}


def page(i: dict) -> dict:
    """The page an integration's block opens, where it has one."""
    return {"page": i["letter"]} if i.get("letter") and i["kind"] not in ("audit", "style") else {}


def venv(root: str) -> str:
    """The project's own Python environment, where it has one (.venv, or venv, at its root): its folder, or ""."""
    for name in (".venv", "venv"):
        d = os.path.join(root, name)
        if os.path.isfile(os.path.join(d, "pyvenv.cfg")):
            return d
    return ""


def activated(root: str, env: dict) -> dict:
    """``env`` as the project's own environment (``venv``) activated, where it has one: its bin first on PATH (the
    install's PATH under it where ``env`` says none), VIRTUAL_ENV said (one already said kept: a .venv activated by
    hand), its bin never put first twice (a by-hand run the board started). ``env`` as it was where there's none."""
    where = venv(root)
    if not where:
        return env
    env = dict(env)
    env.setdefault("VIRTUAL_ENV", where)
    bin_dir, path = os.path.join(where, "bin"), str(env.get("PATH") or home.env()["PATH"])
    env["PATH"] = path if path.split(os.pathsep)[0] == bin_dir else bin_dir + os.pathsep + path
    return env


def run_tool(argv: list[str]) -> int:
    """callboard tool <name> by hand (bin/callboard's): ``argv`` (the Python's flags, the tool's file, its arguments) run
    in the project's Python as the board runs it — its .venv activated where it has one (``activated``: the tests see
    its pytest, typecheck its packages), else the python3 on the PATH, as before — and this install first on its PATH
    and Python's path, as the board gives every block (home.env): a run by hand and the board's see the same, so a
    clean pass one of them kept is the other's to say again (callboard/unittests.py's ``same``). Its exit code, the
    shell's way (a signal 128 and its number; Ctrl-C, which it's sent too, 130 here with nothing more said)."""
    import subprocess
    env = activated(ROOT, {**os.environ, **home.env()})
    try:
        rc = subprocess.run(["python3", *argv], env=env, check=False).returncode
    except KeyboardInterrupt:
        return 130
    return 128 - rc if rc < 0 else rc


def venv_broken(where: str) -> str:
    """What's wrong with that environment, when its Python can't run (the Python it was made from has since gone: a
    Homebrew upgrade takes python@3.13 away, say): said with how to make it again. "" when it's whole."""
    py = os.path.join(where, "bin", "python")
    if os.path.exists(py) and os.access(py, os.X_OK):
        return ""
    home = ""
    try:
        with open(os.path.join(where, "pyvenv.cfg"), encoding="utf-8") as fh:
            home = next((ln.split("=", 1)[1].strip() for ln in fh if ln.split("=", 1)[0].strip() == "home"), "")
    except OSError:
        pass
    name = os.path.basename(where)
    return (f"{name} can't run: the Python it was made from ({home or 'its pyvenv.cfg home'}) isn't there any more. "
            f"Make it again: 'python3 -m venv --clear {name}', then install the project's packages into it")


def beneath(ints: list[dict]) -> list[dict]:
    """The integrations in the board's order: the file's, except that one that relies on others — waits for them
    (``after``: Coverage for the Unit Tests) or reads what they keep (``follows``: Web Security, the tests' page
    checks) — sits under them, so what it relies on is just above it. One that relies on several sits under the one of
    them the board draws last; a chain stays a chain (one under another under a third); several under one keep the
    file's order among them; and one that relies on nothing the board has keeps the file's place."""
    at = {i["id"]: n for n, i in enumerate(ints)}
    relies = {i["id"]: [a for a in [*(i.get("after") or []), *(i.get("follows") or [])] if a in at and a != i["id"]] for i in ints}
    parent = {k: max(v, key=at.__getitem__) for k, v in relies.items() if v}

    def order() -> list[dict]:
        under: dict[str, list[dict]] = {}
        for i in ints:
            if i["id"] in parent:
                under.setdefault(parent[i["id"]], []).append(i)
        out: list[dict] = []
        placed: set[str] = set()

        def put(i: dict):
            out.append(i)
            placed.add(i["id"])
            for j in under.get(i["id"], []):
                if j["id"] not in placed:
                    put(j)
        for i in ints:
            if i["id"] not in parent:
                put(i)
        return out + [i for i in ints if i["id"] not in placed]   # (a loop of them: where the file has them)

    out = order()
    for _ in ints:   # (one under the one of its several the board draws last: settled once none moves)
        pos = {i["id"]: n for n, i in enumerate(out)}
        moved = {k: max(relies[k], key=pos.__getitem__) for k in parent}
        if moved == parent:
            break
        parent = moved
        out = order()
    return out


def build(req: dict, cfg: policy.Config | None = None) -> tuple[dict, list[str]]:
    """The plan and the check ids, from the request."""
    # (a gate's run, CALLBOARD_GATE in the request's context, reads callboard.toml alone: never the local file)
    local = policy.use_local({**os.environ, **(req.get("env") or {})})
    cfg = cfg or policy.Config(req.get("config") or policy.find_file(req["root"], local=local), local=local)
    want, src, root, env = req["want"], req["src"], req["root"], dict(req.get("env") or {})
    # A project with its own environment (.venv) runs its checks in it, as one activated would: python3, pytest, mypy are
    # its, on this computer — so callboard.toml names them plainly, the same for everyone (GitHub has none: its own Python).
    where = venv(root)
    broken = venv_broken(where) if where else ""
    env = activated(root, env)   # (callboard's bin next: callboard tool …, which by hand runs in it the same way: run_tool)
    only, tty = req.get("only") or "", bool(req.get("tty"))
    chosen = set(only.split(",")) if only else set()   # (--only: the blocks the run is of alone; none: every one)
    # the code's context (the gate and whose rules, the branch): an integration that isn't for this branch, or isn't
    # at this gate (or, on GitHub, left out of the event), isn't part of the run
    ctx = policy.context(env=env, cfg=cfg) if env.get("CALLBOARD_CONTEXT") else policy.Context()
    ints = beneath([i for i in cfg.integrations() if cfg.runs(i["id"], ctx)])
    # A run by hand whose focus is a gate after dev (stable, release): the board is that gate's — its blocks held as
    # callboard.toml alone holds them there — with every other check a run by hand has kept on it too, run by hand's
    # rules for the other gates' lights and shown aside (grey, "not at stable"): one run, every gate's verdict.
    aside: dict[str, dict] = {}
    hand_env: dict = {}
    if ctx.focus and ctx.focus != policy.DEV and not ctx.gate and ctx.rules == ctx.focus and not req.get("gate_only"):
        hand = policy.Config(cfg.path, local=True)
        hctx = policy.context(code=req.get("code") or "local", cfg=hand, env={})
        hand_env = {**env, **hctx.env(), "CALLBOARD_FOCUS": ctx.focus, "CALLBOARD_FOCUS_WHY": ctx.why}
        if ctx.commit:
            hand_env["CALLBOARD_COMMIT"] = ctx.commit
        at = {i["id"] for i in ints}
        every = [i for i in hand.integrations() if hand.runs(i["id"], hctx)]
        aside = {i["id"]: i for i in every if i["id"] not in at}
        ints = beneath([next(j for j in ints if j["id"] == i["id"]) if i["id"] in at else i for i in every]
                       + [i for i in ints if i["id"] not in {j["id"] for j in every}])
    by = {i["id"]: i for i in ints}
    words = policy.gate_words(cfg)   # (the gates the board has a light for, each with its word)
    sections: list[dict] = []
    ids: list[str] = []

    def add(sec: dict):
        if chosen and sec["id"] not in chosen:
            return
        sections.append(sec)

    def lit(i: dict) -> dict:
        """A check's block on a run with a focus: its title row ends with every gate's light, the gates it isn't one of
        known before it runs."""
        return {"lights": True, "not_at": policy.not_at(i["id"], env)} if ctx.focus else {}

    def check(i: dict, **more) -> dict:
        away = i["id"] in aside   # (not the focus gate's: run by hand's rules, never part of the run's outcome)
        if not away:
            ids.append(i["id"])
        e = dict(hand_env if away else env, CALLBOARD_INTEGRATION=i["id"])
        if "priority" in i:   # (its place among the computer's workers: callboard/budget.py)
            e.update({budget.PRIORITY_VAR: str(i["priority"]), budget.LEAST_VAR: str(i.get("min_workers", 1))})
        sec = {"id": i["id"], "title": i["title"], "cmd": i["cmd"], "cwd": src, "stoppable": True, "env": e,
               "warn": {"rc": policy.WARN}, "tell": {"rc": policy.INFO}, "not_run_rc": policy.NOTRUN, "lights": bool(ctx.focus), **page(i)}
        if ctx.focus:
            sec["not_at"] = policy.not_at(i["id"], env)   # (the gates it isn't one of: known before it runs)
        if away:
            sec["aside"] = f"not at {words.get(ctx.focus, ctx.focus).lower()}"
        if i["after"]:
            sec["after"] = [a for a in i["after"] if a in by or a == "sync"]
        if i.get("follows"):   # (starts once they've ended, however: it reads what they keep. Not on the board: nothing to wait for)
            sec["follows"] = [a for a in i["follows"] if a in by]
        if i["kind"] == "websecurity" and sec.get("follows"):
            # (what it reads of the tests is their page checks' record: once this run's page checks have kept theirs, of
            # the code as it stands, it starts without waiting for the rest of the tests; asked of the tool itself, each
            # time the record is written. An earlier run's record is never enough: the board asks only of this run's)
            from callboard import websecurity
            sec["sooner"] = {"file": websecurity.record_file(src), "cmd": "callboard tool websecurity current", "what": "Page Checks"}
        if i["stop_with"]:
            sec["stop_with"] = [a for a in i["stop_with"] if a in by]
        if i["kind"] == "audit":   # a, once it says there's code to audit and while the board runs: the audits page
            sec["key"] = {"key": "a", "cmd": f"{i['cmd']} ui", "cwd": root, "does": "Open Audits", "opens": "the audits page",
                          "line": "press a to open the audits page"}
        if i["kind"] == "checks" and policy.runs_tool(i["cmd"], "envcheck"):   # i: callboard install-missing, on the terminal (it asks the internet); the UI's button
            sec["key"] = {"key": "i", "cmd": "callboard install-missing", "cwd": root, "does": "Install What's Missing", "opens": "the setup",
                          "line": "press i to install what's missing"}
        sec.update(more)
        _not_runnable(sec, i, broken, cfg.defaults)
        return sec

    skip_tests, skip_future = bool(req.get("skip_tests")), bool(req.get("skip_future"))
    runnable = [i for i in ints if i["kind"] not in ("upkeep", "style")]
    if want == "passed":
        when, last = req.get("passed", {}).get("when", ""), req.get("passed", {}).get("last", {})
        for i in runnable:
            if i["kind"] in RECORDED:
                if i["id"] == "future" and not req.get("future_passed"):
                    continue
                line = f"Passed {when}" + (f" · {last[i['id']]}" if last.get(i["id"]) else "")
                add({**told(i, "already passed", line)})
            else:
                add(check(i, **({"after": []} if i["kind"] == "coverage" else {})))   # (from what the tests that passed saved: quick)
    elif not skip_tests and want != "nothing":
        for i in runnable:
            if i["id"] == "future" and skip_future:
                add(told(i, "skipped", f"{i['title']} weren't run: callboard {req['code']} --skip-future."))
                continue
            add(check(i))
        if not any(i["kind"] in RECORDED for i in runnable):
            add({"id": "checks", "title": "Tests and checks", "cmd": "printf '%s\\n' 'No tests or checks are set up in callboard.toml ([integrations]).'",
                 "info": "not set up"})
    elif skip_tests and not req.get("sync_only"):
        add({"id": "checks", "title": "Tests and checks", "cmd": "printf '%s\\n' 'None of the integrations was run (--skip-tests).'", "info": "skipped"})
    if chosen:
        ids = [i for i in ids if i in chosen]
    sync = req.get("sync")
    if sync:   # (first on the board: the copy, or how the NAS stands)
        sync = dict(sync)
        after = ids if req.get("tests_first") else []
        if "after" in sync and sync["after"] == "__AFTER__":
            sync["after"] = after
        if isinstance(sync.get("go"), dict) and sync["go"].get("after") == "__AFTER__":
            sync["go"] = dict(sync["go"], after=after)
        sections.insert(0, sync)
    more = [dict(s) for s in req.get("sync_more") or [] if isinstance(s, dict)]
    sections[1 if sync else 0:1 if sync else 0] = more   # (the Tour's other remotes, how each stands: after this run's own)
    upkeep = next((i for i in ints if i["kind"] == "upkeep"), None)
    if upkeep and not req.get("sync_only") and (not chosen or upkeep["id"] in chosen):
        # (in your folder, where its pins move; its CVEs are of the copy being checked: CALLBOARD_COPY, callboard/cves.py)
        e = dict(env, CALLBOARD_INTEGRATION=upkeep["id"], CALLBOARD_COPY=src)
        sections.append({"id": upkeep["id"], "title": upkeep["title"], "cmd": f"export CALLBOARD_UPKEEP=look; {upkeep['cmd']}", "cwd": root,
                         "env": e, "upkeep": True, **page(upkeep), **lit(upkeep),
                         "then": {"cmd": f"export CALLBOARD_UPKEEP=move; {upkeep['cmd']}", "after": list(ids)}})
    style = next((i for i in ints if i["kind"] == "style"), None)
    if style and not skip_tests and want != "nothing" and (not chosen or style["id"] in chosen):
        sec = _style_section(style, env, src, root, tty, req, lit(style))
        sections.append(sec)
    # the board's header: what's sent and tested, the tag's phase, the gate, the run's modes, the commit, how to stop it
    head, kind = _header(req, ctx, cfg, words, ids, bool(style), chosen)
    keys = [{"key": "Enter", "does": "Cancel"}] if tty and ids else []
    import time
    commit = req.get("commit", "")
    if ctx.focus and ids and "uncommitted" in (ctx.why or ""):   # (the header says so already)
        commit = commit.removesuffix("+ uncommitted").strip()
    plan = {"header": [head], "commit": commit, "keys": keys, "mode": req["code"], "kind": kind, "only": only,
            "rules": ctx.rules, "cap": ctx.cap, "phase": ctx.phase, "tag": ctx.tag, "gate": ctx.gate, "diff": ctx.diff, "branch": ctx.branch,
            "focus": ctx.focus if ids else "", "why": ctx.why if ids else "", "gates": words,
            "started": int(time.time()), "project": root, "config": cfg.path, "ui": req.get("ui") or {},
            "letters": {i["id"]: i["letter"] for i in ints}, "hub_key": policy.letters(["Hub"])[0], "sections": sections}
    return plan, ids


def _style_section(style: dict, env: dict, src: str, root: str, tty: bool, req: dict, lights: dict) -> dict:
    """The looks to approve, the last block: every time (it's quick, and approving them changes no code tested), on
    their own — not a check the copy waits for, nor one whose warning fails the run. ``lights``: its title row's (lit)."""
    cmd, e = style["cmd"], dict(env, CALLBOARD_INTEGRATION=style["id"])
    sec: dict = {"id": style["id"], "title": style["title"], "cmd": cmd, "cwd": src, "stoppable": True, "env": e,
                 "warn": {"rc": policy.WARN}, "tell": {"rc": policy.INFO}, **lights}
    is_check = cmd.endswith(" check")
    base = cmd[: -len(" check")] if is_check else cmd
    if tty and is_check:   # r: the review page, in your folder, where approving them writes the guide
        sec["key"] = {"key": "r", "cmd": f"{base} review --board", "cwd": root, "does": "Review Style Changes",
                      "opens": "the review page", "line": "press r to review them"}
    if req.get("no_sample") or not is_check:
        sec["env"] = dict(e, CALLBOARD_SAMPLE="0")   # (--no-sample: the check as it was, nothing of a sample on it)
    else:
        sec["then"] = {"cmd": f"{base} sample", "cwd": root, "after": [], "doing": "looks waiting: making sample",
                       "fail_note": "looks waiting: no sample"}
        if not req.get("dry_run"):
            sec["finale"] = {"cmd": f"{base} review --step", "check": cmd, "cwd": root,
                             "env": {"CALLBOARD_SAMPLE": "0", "CALLBOARD_RECHECK": "1"}, "doing": "in review",
                             "checking": "checking again", "label": "looks · review page open", "enter": "Skip review",
                             "pass_note": "all approved"}
    return sec


def _header(req: dict, ctx: policy.Context, cfg: policy.Config, words: dict, ids: list[str], style: bool, chosen: set[str]) -> tuple[str, str]:
    """The board's header: what's sent and tested, the tag's phase, the gate, the run's modes; and the run's kind."""
    head = req.get("label", "")
    if ctx.phase:
        head += f" · {ctx.phase} ({ctx.tag})"
    if ctx.gate:   # (a git event, held to the gate its branch or tag belongs to)
        head += f" · {cfg.stage(ctx).capitalize()} Gate · {({'push': 'Push', 'merge': 'Pull Request', 'release': 'Tag'})[ctx.gate]}" + (", warnings only" if ctx.cap == "warn" else "")
    elif ctx.focus and ids:   # (a run with no check on it has no focus to say: a push alone)
        head += f" · {words.get(ctx.focus, ctx.focus.capitalize())} Gate"
    if ctx.focus and ctx.why and ids:   # (why this gate is the focus — worked out, pinned, or asked for — as a title has it: "Uncommitted Changes")
        head += " · " + titled({"--focus": "chosen"}.get(ctx.why, ctx.why.removeprefix("auto: ")))
    if ctx.diff:
        head += " · Diff"
    if req.get("tests_first"):
        head += " · Tests first"
    if req.get("dry_run"):
        head += " · Dry run"
    if req.get("no_sample") and style:
        head += " · No sample"
    kind = "run"
    if chosen:
        head += " · One block again" if len(chosen) == 1 else f" · {len(chosen)} blocks again"
        kind = "only"
    elif req.get("checks_only"):   # (nothing said of it: the header says when the code is copied, not when it isn't)
        kind = "checks"
    elif req.get("action") == "restart":
        head = req.get("label", "Restart")
        kind = "restart"
    elif req.get("sync_only"):
        head += " · Push only"
        kind = "sync"
    elif req.get("action") == "push":
        head += " · Copy to the NAS"
    return head, kind


def _not_runnable(sec: dict, i: dict, broken: str, guest: bool) -> None:
    """A block that can't run here said in its place: its Python the wrong one or none (``broken``), or a command it
    runs not on this computer — in guest mode (nothing of the project's asks for it) a notice, never a failure."""
    if broken and (re.search(r"\b(python3?|pytest|mypy|pip3?)\b", i["cmd"]) or "python3" in i["requires"]):
        sec["cmd"] = f"printf '%s\\n' {shlex.quote(broken)}; exit {policy.BROKEN}"   # (its Python would be the wrong one, or none)
        sec.pop("key", None)
    elif i["missing"] and guest:   # (guest mode: nothing of the project's asks for it — a notice of what's missing, never a failure)
        names = " and ".join(i["missing"])
        said = (f"{i['title']} not checked: it needs {names}, which {'is' if len(i['missing']) == 1 else 'are'}n't installed on this computer, "
                f"so this part of the project's status isn't known. To check it: {policy.fix_for('needs ' + i['missing'][0])}")
        sec["cmd"] = f"printf '%s\\n' {shlex.quote(said)}; exit {policy.INFO}"
        sec.pop("key", None)
    elif i["missing"]:   # (a command it runs isn't on this computer: said, the block not run — it couldn't have)
        names = " and ".join(i["missing"])
        said = f"{i['title']} needs {names}, which {'is' if len(i['missing']) == 1 else 'are'}n't installed on this computer (callboard.toml: [integrations.{i['id']}] requires)"
        sec["cmd"] = f"printf '%s\\n' {shlex.quote(said)}; exit {policy.BROKEN}"
        sec.pop("key", None)


def main(argv: list[str] | None = None) -> int:
    """The plan made from a request file and written for the board, the check ids printed."""
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print((__doc__ or "").split("\n")[2].strip(), file=sys.stderr)
        return 2
    with open(args[0], encoding="utf-8") as fh:
        req = json.load(fh)
    try:
        plan, ids = build(req)
    except policy.ConfigError as e:
        print(f"callboard.toml: {e}", file=sys.stderr)
        return 2
    with open(args[1] + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(plan, fh)
    os.replace(args[1] + ".tmp", args[1])
    print(" ".join(ids))
    return 0


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool plan", options=())
    sys.exit(main() if _rc is None else _rc)
