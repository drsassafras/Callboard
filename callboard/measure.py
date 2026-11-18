"""What the code meets today, measured: each check tool's own settings held up against the code as it stands.

A project with no callboard.toml asks nothing of its code through callboard, so nothing a check tool finds there fails.
What's kept instead is where the code is: each tool's findings as it stands, and, for each of the tool's settings that
has a stricter way (callboard/toolsettings.py's switches and ladders), the strictest the code already meets — the one
that costs it no finding it hasn't got today. That's the tool's "Measured" baseline, as the target browsers have theirs
(callboard/browsers.py's measure): kept in the project's cache, said by the run, shown on Baseline, and replaced by a
config of the project's. Every check tool is measured through this one code (callboard/checks.py's run): none has a
way of its own.

    wanted(rules)         whether a run measures: a checks integration in a project with no callboard.toml
    rungs(option, now)    the values of a setting stricter than ``now``, the strictest first
    option(o, now, base, trial)   one setting measured: {"value", "from", "tried"}
    run(...)              every tool of a run measured and kept: {tool: {"name", "version", "errors", "findings", "options"}}
    read(root, runner)    what's kept for a check tool's runner ({} when no run has measured)
    said(entry)           a tool's measure as the run says it
    summary(root, runner) the measure in a line, as Baseline's rows say where they're from

A setting is tried by running its tool again, alone (CALLBOARD_ONLY_TOOL), with the value laid over the project's own
settings as a layer of the run's (CALLBOARD_TRIAL: toolsettings.trial). A tool is only measured again once what it reads,
its version, its settings or what it finds has changed (``mark``).
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from typing import Any

from callboard import home, toolsettings
from callboard.progress import counted

WAIT = 900   # (one trial run of one tool, in seconds)
RUNNERS = ("webcheck", "typecheck", "buildcheck")   # (the check tools whose own tools have settings: toolsettings.RUNNER's, less the tests')
MEASURED = ("toggle", "ladder")   # (the rules with a stricter way to go: a list or a fact about the code has none to try)


def file(root: str, runner: str) -> str:
    """Where a check tool's measure is kept: the project's cache."""
    return os.path.join(home.cache(root), f"measure-{runner}.json")


def read(root: str, runner: str) -> dict:
    """The measure kept for that check tool: {tool: its entry} ({} when no run has made one)."""
    try:
        with open(file(root, runner), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return {}
    got = got.get("tools") if isinstance(got, dict) else None
    return {k: v for k, v in got.items() if isinstance(v, dict)} if isinstance(got, dict) else {}


def keep(root: str, runner: str, tools: dict) -> None:
    """The measure, kept (written whole: a run cut short leaves the last one)."""
    path = file(root, runner)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump({"tools": tools}, fh)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def wanted(rules) -> bool:
    """Whether a run measures its tools: a checks integration's own run (never a trial's, nor one tool's alone) in a
    project with no callboard.toml — defaults mode, or set up on this computer only. One that has the file is held to
    what its configs choose, and nothing is measured."""
    from callboard import policy
    if not isinstance(rules, policy.Rules) or rules.schema.kind != "checks" or toolsettings.trial() or os.environ.get("CALLBOARD_ONLY_TOOL"):
        return False
    try:
        cfg = policy.Config(policy.find_file()) if policy.find_file() else None
    except policy.ConfigError:
        return False
    return cfg is not None and bool(cfg.defaults or cfg.local_only)


def rungs(option: dict, now: object) -> list:
    """An option's values stricter than ``now`` (what holds: None where nothing does), the strictest first: a switch's
    on, a choice's later ones, a number's stops past it."""
    if option["rule"] not in MEASURED:
        return []
    if option["kind"] == "toggle":
        every: list = [True]
    elif option["kind"] == "choice":
        every = [c[0] for c in option["choices"]]
    else:
        every = list(option.get("stops") or [])
    return sorted((v for v in every if toolsettings.rank(option, v) > toolsettings.rank(option, now)), key=lambda v: -toolsettings.rank(option, v))


def meets(base: dict, got: dict | None) -> bool:
    """Whether the code meets a setting: the tool ran with it, and found no error and no finding more than as it stands."""
    return got is not None and got["errors"] <= base["errors"] and got["findings"] <= base["findings"]


def option(o: dict, now: object, base: dict, trial: Callable[[dict], dict | None]) -> dict:
    """One setting measured: {"value": the strictest the code meets (``now`` where it meets nothing stricter), "from":
    what held as it stood, "tried": [[value, what the tool found with it, None where it couldn't run]]}. Tried from the
    strictest down, to the first it meets."""
    out: dict = {"value": now, "from": now, "tried": []}
    for v in rungs(o, now):
        got = trial({o["name"]: v})
        out["tried"].append([v, got])
        if meets(base, got):
            out["value"] = v
            break
    return out


def tried(tool: str, id_: str, root: str, values: dict) -> dict | None:
    """What ``tool`` finds with ``values`` laid over its settings ({"errors", "findings"}; None where it couldn't run):
    the check tool that runs it run again in the project, that tool alone, as the integration's own run goes."""
    from callboard import checks
    runner = toolsettings.RUNNER[tool]
    with tempfile.TemporaryDirectory(prefix="callboard-measure-") as scratch:
        detail = os.path.join(scratch, "detail.json")
        env = dict(os.environ, **home.env(), CALLBOARD_ONLY_TOOL=tool, CALLBOARD_DETAIL=detail, CALLBOARD_PROGRESS="", PLEXCACHE_PROGRESS="", CALLBOARD_INTEGRATION=id_)
        env[toolsettings.TRIAL] = json.dumps(values)
        try:
            subprocess.run([sys.executable, os.path.join(home.LIB, runner + ".py")], cwd=root, env=env, capture_output=True, text=True, timeout=WAIT)
            with open(detail, encoding="utf-8") as fh:
                ran = json.load(fh).get("tools") or []
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return None
    for t in ran:
        if checks.tool_key(str(t.get("name") or "")) == tool:
            counts = t.get("counts")
            return counts if t.get("ran") and isinstance(counts, dict) else None
    return None


def mark(root: str, tool: str, version: str, files: list[str], held: dict, base: dict) -> str:
    """What a tool's measure was made of: its version, the files it reads as they are, the settings that hold and what
    it finds. The same again: nothing to measure."""
    seen = []
    for f in sorted(files):
        try:
            st = os.stat(f if os.path.isabs(f) else os.path.join(root, f))
            seen.append([f, st.st_mtime_ns, st.st_size])
        except OSError:
            seen.append([f, 0, 0])
    return hashlib.sha256(json.dumps([tool, version, seen, held, base], sort_keys=True, default=str).encode()).hexdigest()[:20]


def run(root: str, runner: str, id_: str, ran: Sequence[tuple[str, Any, list[str]]], found: list[dict],
        trial: Callable[[str, dict], dict | None] | None = None, tell: Callable[[str], None] | None = None) -> dict:
    """Every tool of a run measured, and the measure kept: ``ran`` is each check that ran as (its tool's id, its
    Outcome, the files it reads), ``found`` the settings' layers (toolsettings.layers). A tool with no setting that
    has a stricter way is kept all the same: its findings as the code stands. Returns {tool: entry} of the tools of
    this run. ``trial``: what tries a tool with values ((tool, values) -> counts; ``tried`` when not given)."""
    effect = toolsettings.in_effect(found)
    kept = read(root, runner)
    out: dict = {}
    for tool, o, files in ran:
        base = getattr(o, "counts", None)
        if tool not in toolsettings.OPTIONS or toolsettings.RUNNER.get(tool) != runner or getattr(o, "findings", None) is None or getattr(o, "fix", "") or not base:
            continue
        options = [x for x in toolsettings.OPTIONS[tool] if x["rule"] in MEASURED and "custom" not in (effect.get(x["name"]) or {})]
        now = {x["name"]: (effect[x["name"]]["value"] if x["name"] in effect else toolsettings.default(x)) for x in options}
        made = mark(root, tool, getattr(o, "version", ""), files, now, base)
        was = kept.get(tool) or {}
        if was.get("mark") == made:
            out[tool] = was
            continue
        if tell:
            tell(getattr(o, "tool", tool))
        entry = {"name": getattr(o, "tool", tool), "version": getattr(o, "version", ""), "mark": made, "at": time.time(), **base, "options": {}}
        for x in options:
            entry["options"][x["name"]] = option(x, now[x["name"]], base, (lambda values, tool=tool: trial(tool, values)) if trial else (lambda values, tool=tool: tried(tool, id_, root, values)))
        out[tool] = entry
    if out:
        keep(root, runner, {**kept, **out})
    return out


def met(entry: dict) -> list[tuple[dict, object]]:
    """The settings a tool's measure found the code meets past what held: [(the option, the value)]."""
    out = []
    for name, got in (entry.get("options") or {}).items():
        if name in toolsettings.BY_NAME and isinstance(got, dict) and got.get("value") != got.get("from"):
            out.append((toolsettings.BY_NAME[name][1], got.get("value")))
    return out


def said(entry: dict) -> str:
    """A tool's measure as the run says it: what it finds as the code stands, and each setting the code meets already."""
    more = [f"{o['label']}: {toolsettings.shown(o, v)}" for o, v in met(entry)]
    return (f"{entry.get('name', '')}: {counted(int(entry.get('findings') or 0), 'finding')} as the code stands"
            + (f", and it meets {', '.join(more)}" if more else ""))


def summary(root: str, runner: str) -> str:
    """A check tool's measure in a line (where Baseline's rows say they're from): each tool's findings as the code
    stands; before any run has measured, that the first one will."""
    got = read(root, runner)
    if not got:
        return "measured on the first run"
    return "as the code stands · " + ", ".join(f"{e.get('name', k)} {counted(int(e.get('findings') or 0), 'finding')}" for k, e in sorted(got.items()))
