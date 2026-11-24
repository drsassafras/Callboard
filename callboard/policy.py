#!/usr/bin/env python3
"""The project's callboard.toml, and the one place that decides what every check is held to.

    callboard config env [--code local|master|dev|release|beta] [--gate push|merge|release] [--branch b] [--diff]
                                      # what callboard tells each check (KEY=value lines: CALLBOARD_RULES, CALLBOARD_PHASE…)
                                      # --focus auto|dev|push|merge|release: a run by hand's, its focus worked out
    callboard config focus [auto|dev|push|merge|release]   # the gate a run by hand is coloured by here, and why; with a
                                      # gate, pinned for this checkout ([gates] focus in callboard.local.toml); auto unpins
    callboard config integrations [--code …]   # the integrations on the board, one a line (id, title, letter, kind…)
    callboard config show [--code …] [--gate …] [--diff]   # every integration's rules as they stand for that code
    callboard config check                                 # the file against each integration's schema
    callboard config migrate [--write]                     # a file from before the gates held the rules (roles), as it is now

The rules — which level a finding is (fail, warn, info or off), the thresholds, the windows — aren't in any tool's code:
each tool holds only a SCHEMA (what its settings are called, and what kind each is), and reads what the project's
callboard.toml sets for them through ``rules()`` here. A setting the file doesn't set is off. So the CLI, the board, the
UI and GitHub can't disagree: they all ask this module, with the same context.

A gate is a checkpoint, and the rules are the gate's: push (before a git push), merge (a pull request), release (a
version tag pushed). Each integration says which gates it runs at, and what's a failure or a warning there — a table
of its own per gate ([<id>.push], [<id>.merge], [<id>.release]). There are no roles: the same check is held to
whatever the gate it's at says.

The context (``context()``): the gate (push, merge, release), and so whose rules hold (``rules``: the gate's; by hand,
with no gate, each integration's nearest one — push, else merge, else release); the branch the code is from (a pull
request's: the one it's going into, ``into``); the version tag a release gate is for and its phase (``[tags]``: a beta
holds the release's rules as warnings, a release candidate and the release as set, an alpha the merge gate's); the mode
(full: the whole codebase; diff: only what changed since the base); and whether it's GitHub running it (only the rules
ticked for GitHub hold there). callboard works that out and puts it in the environment (CALLBOARD_RULES,
CALLBOARD_PHASE, CALLBOARD_BRANCH, CALLBOARD_TAG, CALLBOARD_DIFF, CALLBOARD_GATE, CALLBOARD_BASE…), or, run on its own
(by hand, or on GitHub), the same is worked out from git here. No tool reads those variables itself.

A check's exit code, from what it found and the levels those are (``exit_code()``): 0 nothing to say (PASS), 1 a fail
(FAIL), 2 it couldn't run (BROKEN), 3 only telling (INFO: grey on the board), 4 a warning (WARN: orange). The board reads
4 as orange and 3 as grey for every integration alike (callboard), the note beside the block's title what the tool sent
with progress.status().

The file's shape (callboard.toml, at the project's root, committed; this computer's callboard.local.toml, never committed,
is laid over it add only (``stricter``: its own integrations, and the project's rules made stricter, never looser) — or
stands alone, in a project set up here only. With neither, callboard runs on the defaults it finds (defaults mode: a file
in this computer's cache, ``defaults_file``, no gate). A gate reads callboard.toml alone. callboard/starter.toml is one
that does what callboard did before it):

    [config]              version (2), read_only (the UI may show but not save it), version_file (the code's version:
                          a pre-release tag of another version puts the code in no phase), name and icon (the project as
                          the UI shows it, beside its logo and on its tab: unset, the folder's name and the project's
                          own favicon — callboard/devui.py's project)
    [branches]            release = "main" (where releases are cut), development = "dev" (where the work is merged):
                          a pull request goes into the development branch, the development branch's into the release
                          one. Neither set: the repository's default branch is both
    [tags]                the version tag patterns: release, freeze, preview, alpha ({version}, {n})
    [github]              enabled: whether GitHub runs the gates at all (the rules ticked ``github`` there)
    [gates.<gate>]        optional: diff (true: only what changed; push and merge are, release isn't), base
    [integrations.<id>]   enabled, title, kind, cmd, after (the sections it waits for), needs (files it needs), letter,
                          requires (the commands it runs: one not installed here is said, the block not run),
                          branches (names or globs: only for code on those branches; unset, every branch)
    [tour]                the copy to a remote system and its restart, for a project that has one: formula (callboard/tour.py:
                          a TrueNAS app where none is named) and that formula's settings — host, user, port, app,
                          web_port, dest, paths, exclude
    [<id>]                that integration's settings: its windows of days, toggles, texts and lists (never a rule)
    [<id>.<gate>]         a gate it runs at, and its rules there; ``github = true``: those rules hold on GitHub too
                          (a rule's own ``github`` wins). A setting said here is that gate's
    [<id>.merge.into."<branch>"]   what's different for a pull request into that branch (a name or a glob)

A rule is a level ("fail", "warn" or "info": ``errors = "fail"``, or ``{level = "warn", github = false}``), a number
with what missing it is (a threshold or a count: ``{fail = 90, warn = 95}`` — under 90 a failure, under 95 a warning;
``github = true``, ``false`` or the levels shown there, ``["fail"]``), or targets (a table: language or group to a
percentage, "*" for the rest, ``level`` what missing one is). A setting is a window of days, a toggle, a text or a list.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Any

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home, memo  # noqa: E402 — where the install is, and the project being checked; work done once a read

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the code a check reads)
if __name__ == "__main__":   # (the tools import callboard.policy: the same module as this one, so a Schema is a Schema)
    sys.modules.setdefault("callboard.policy", sys.modules[__name__])
FILE = "callboard.toml"
# The local file, beside it or alone: this computer's own, never committed (callboard init lists it in .git/info/exclude).
# Beside callboard.toml it only adds (``stricter``): more integrations, rules the project doesn't set, and the project's
# own rules made stricter — never one turned off or loosened, so the project's standards always hold here. A gate never
# reads it (the pre-push hook, GitHub, callboard gate …): what a gate holds the code to is what's committed, for everyone.
LOCAL = "callboard.local.toml"
OWN_TABLES = ("config", "branches", "tags", "github", "gates", "tour", "templates")   # (callboard.toml's tables that aren't an integration's rules)
STARTER = os.path.join(home.LIB, "starter.toml")

LEVELS = ("fail", "warn", "info", "off")   # (worst first)
PASS, FAIL, BROKEN, INFO, WARN, NOTRUN = 0, 1, 2, 3, 4, 5   # (NOTRUN: the check couldn't be set up — nothing is known)
RC_OF = {"fail": FAIL, "warn": WARN, "info": INFO, "off": PASS}
KINDS = ("level", "threshold", "window", "count", "toggle", "targets", "text", "list")
RULE_KINDS = ("level", "threshold", "count", "targets")   # (what a gate holds the code to; the rest are settings)
GATES = ("push", "merge", "release")   # (the checkpoints, in the order code meets them)
GATE_DIFF = {"push": True, "merge": True, "release": False}   # (what each looks at, unless [gates.<gate>] diff says)
# The development gate: what a run by hand holds the code to while it's being worked on ([<id>.dev]), before any of the
# checkpoints. It's no checkpoint itself — no hook, nothing on GitHub, no ``callboard gate dev`` — and it's the one gate
# this computer's callboard.local.toml may give a project's integration. An integration without one is held, by hand, to
# its nearest gate's rules, as ever.
DEV = "dev"
TABLES = (DEV, *GATES)   # (the tables an integration's rules are in: the development gate's, then each checkpoint's)
RESERVED = (*TABLES, "into", "github", "level", "diff", "branches", "focus")   # (a gate table's own words: never a setting's name)
PHASES = ("alpha", "preview", "freeze")   # (a tag's; "release" is a tag too, but its phase is over: the code is shipped)
# What a release gate holds a version tag to, by its phase: the gate whose rules, and the level nothing goes above.
PHASE_RULES = {"alpha": ("merge", ""), "preview": ("release", "warn"), "freeze": ("release", ""), "release": ("release", "")}
# Where each kind of integration's schema is (its tool's SCHEMA): this install's tool (callboard/<tool>.py) — but the
# unit tests', whose runner is the project's own where it has one (tests/run.py).
KIND_FILES = {"tests": "tests/run.py", "previews": "callboard/previews.py", "checks": "callboard/checks.py", "coverage": "callboard/coverage.py", "audit": "callboard/audit.py",
              "i18n": "callboard/i18n.py", "release": "callboard/release.py", "upkeep": "callboard/upkeep.py", "style": "callboard/style.py",
              "themekit": "callboard/themekit.py", "mystandard": "callboard/standard.py"}


def kind_file(kind: str) -> tuple[str, str, str]:
    """Where that kind's schema is: the file, how to say it, and the module it is when it's been imported."""
    path = KIND_FILES[kind]
    base = os.path.basename(path)
    if os.path.isfile(os.path.join(ROOT, path)):
        return os.path.join(ROOT, path), path, ""
    return os.path.join(home.LIB, base), f"callboard/{base}", "callboard." + base[:-3]
GITHUB_ACTIONS = os.environ.get("GITHUB_ACTIONS") == "true"
# The board's own keys (bin/callboard: p pushes, a opens the audits page, r the wardrobe, the style review, i installs what
# the Environment block says is missing: callboard setup, g looks at the board as another gate would hold it): no page
# takes them.
RESERVED_KEYS = {"p", "a", "r", "i", "g"}


class ConfigError(Exception):
    """callboard.toml can't be used as it is: what's wrong, and where."""


# ---------------------------------------------------------------- the schema a tool holds
@dataclass(frozen=True)
class Setting:
    """One setting a tool's schema holds: what kind it is (a level, a threshold, a toggle…), what it decides, and how
    the file's word for it is read."""
    kind: str                 # level, threshold, window, count, toggle, targets, text or list
    doc: str                  # what it decides, as the Config tab says it
    full_only: bool = False   # only when the whole codebase is checked: skipped in diff mode, and said so
    unit: str = ""            # "%", "days", "" (what the number is)
    tool: str = ""            # an option of one tool (callboard tool <tool>): only an integration that runs it has it
    on: bool = False          # a toggle's state where the file doesn't set it (a tool a check runs unless told not to)
    lang: str = ""            # a toggle on where the file doesn't set it only if the project has code (tests) in that
                              # language: a Unit Tests runner's (python, go, node, jvm…: callboard/install.py's test_languages,
                              # where the project has those tests set up), gomod (a go.mod: go vet's) or swiftcode (any Swift: swift-format's)
    label: str = ""           # a rule's few words, as a gate's row says it ("Coverage of changed lines": "… below 90%")
    grade: str = ""           # how a setting two layers both say is taken: "" the project's stands; "union" each layer's
                              # counts together (the target browsers: read layer by layer, callboard/browsers.py)
    of: str = ""              # a setting of an outside tool's own (callboard/toolsettings.py): shown under that tool
    found: str = ""           # a toggle on where the file doesn't set it if the project's own settings say it keeps that
                              # (callboard/standards.py's uses: a standard its linters hold it to, a linter it keeps)


@dataclass(frozen=True)
class Schema:
    """What a kind of integration's tool can be told: its settings by name, each a Setting, checked as the schema's
    made."""
    kind: str
    title: str
    settings: dict[str, Setting]
    doc: str = ""

    def __post_init__(self):
        """Each setting's name and kind checked: never a gate's word, a kind callboard knows, a lowercase name."""
        for name, s in self.settings.items():
            if name in RESERVED:
                raise ValueError(f"{self.kind}.{name}: a setting can't be named like a gate, or {', '.join(RESERVED[len(TABLES):])}")
            if s.kind not in KINDS:
                raise ValueError(f"{self.kind}.{name}: {s.kind!r} isn't a kind of setting {KINDS}")
            if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
                raise ValueError(f"{self.kind}: {name!r} isn't a setting's name (lowercase, digits, _)")


_SCHEMAS: dict[str, Schema] = {}


_LANGS: dict[str, dict[str, bool]] = memo.cleared({})   # (emptied at each of the page's reads: callboard/memo.py)


def toggle_default(s: Setting, root: str = "") -> bool:
    """A toggle's state where the file doesn't set it: its ``on``, or for one of a language (``lang``) whether the
    project at ``root`` (the one being checked) has that language's code (callboard/install.py's test_languages); and
    one the project's own settings say it keeps (``found``: a standard its linters already hold it to, a linter it
    keeps — callboard/standards.py) on, whatever else it says."""
    if s.found:
        from callboard import standards
        if standards.uses(root or ROOT, s.found):
            return True
    if not s.lang:
        return s.on
    root = root or ROOT
    if root not in _LANGS:
        from callboard import install
        _LANGS[root] = install.test_languages(root)
    return bool(_LANGS[root].get(s.lang))


def runs_tool(cmd: str, tool: str) -> bool:
    """Whether an integration's command runs that tool of callboard's (``callboard tool <tool>``, its arguments after it)."""
    return bool(re.search(rf"(?:^|[\s;&|(]){re.escape('callboard tool ' + tool)}(?=$|[\s;&|)])", cmd))


# The rules a tool of callboard's holds beyond its kind's, which starter.toml can't give every integration of that kind
# (its unit tests run a runner of their own, tests/run.py, that has no such rule): callboard tool unittests holds a test
# missing what it needs (callboard/needs.py) to [unit] missing.
TOOL_RULES = {"unittests": {"push": {"missing": "warn"}, "merge": {"missing": "warn"}, "release": {"missing": "fail"}}}


def starting_rules(rules: dict, cmd: str) -> dict:
    """An integration's rules as it starts (callboard init, a tick on the Integrations page): starter.toml's table for it
    (``rules``), with its tool's own (TOOL_RULES) at each gate it has."""
    out = {k: dict(v) if isinstance(v, dict) else v for k, v in rules.items()}
    for tool, more in TOOL_RULES.items():
        if runs_tool(cmd, tool):
            for gate, add in more.items():
                if isinstance(out.get(gate), dict):
                    out[gate] = {**out[gate], **add}
    return out


def options_for(sch: Schema, cmd: str) -> Schema:
    """The schema as an integration running ``cmd`` has it: a tool's own option (``Setting.tool``: mypy, Python
    Validation's) only where that tool runs, so a kind's other integrations (Build Validation beside it) never have it."""
    keep = {n: s for n, s in sch.settings.items() if not s.tool or runs_tool(cmd, s.tool)}
    return sch if len(keep) == len(sch.settings) else Schema(sch.kind, sch.title, keep, sch.doc)


def fitted(tables: dict, integrations: dict) -> tuple[dict, list[str]]:
    """My standard's tables as the project can hold them: each integration's settings and rules that its kind has as
    the project runs it (``integrations``: their specs; ``options_for``), and what was left out, a note each. A project's
    own test runner (its tests/run.py's SCHEMA) may know fewer rules than callboard's: the rest wait in my standard."""
    out: dict = {}
    notes: list[str] = []
    for id_, table in tables.items():
        spec = integrations.get(id_)
        if not isinstance(spec, dict) or not isinstance(table, dict):
            out[id_] = table
            continue
        try:
            sch = options_for(schema(str(spec.get("kind") or "")), str(spec.get("cmd") or ""))
        except ConfigError:   # (a kind that can't be read is said where the project's own is checked)
            out[id_] = table
            continue

        def kept(t: dict, where: str, extra: tuple[str, ...], sch=sch, id_=id_) -> dict:   # (this table's own, bound as it's defined)
            got = {}
            for k, v in t.items():
                if k in sch.settings or k in extra:
                    got[k] = v
                else:
                    notes.append(f"my standard's {where} {k}: not a setting of [integrations.{id_}] as it runs here ({', '.join(sch.settings)}): left out")
            return got
        mine = kept({k: v for k, v in table.items() if k not in TABLES}, f"[{id_}]", ())
        for g in TABLES:
            if isinstance(table.get(g), dict):
                gate = kept({k: v for k, v in table[g].items() if k != "into"}, f"[{id_}.{g}]", ("github",))
                if isinstance(table[g].get("into"), dict):
                    gate["into"] = {b: kept(t, f"[{id_}.{g}.into.{json.dumps(b)}]", ("github",)) if isinstance(t, dict) else t
                                    for b, t in table[g]["into"].items()}
                mine[g] = gate
            elif g in table:
                mine[g] = table[g]
        out[id_] = mine
    return out, notes


def schema(kind: str) -> Schema:
    """The schema of that kind of integration, loaded once: the SCHEMA of the tool that's running or already imported
    (a tool is held to its own), else the one callboard keeps for its own tools (callboard/schemas.py), else the
    tool's file's (``kind_file``: this install's, or the project's own test runner)."""
    if kind in _SCHEMAS:
        return _SCHEMAS[kind]
    if kind not in KIND_FILES:
        raise ConfigError(f"{kind!r} isn't a kind of integration ({', '.join(KIND_FILES)})")
    got = None
    full, path, name = kind_file(kind)
    mods = [sys.modules.get(name)] if name else []
    mods += [sys.modules.get("__main__")]
    mods += [m for n, m in list(sys.modules.items()) if n.startswith("callboard.")]
    for mod in mods:   # (a tool the process has: its SCHEMA as it stands)
        s = getattr(mod, "SCHEMA", None)
        if type(s).__name__ == "Schema" and getattr(s, "kind", "") == kind:
            got = s
            break
    if got is None and path.startswith("callboard/"):   # (this install's tool: its schema is callboard's own, with no need to run the tool for it)
        from callboard import schemas
        got = schemas.BY_KIND.get(kind)
    if got is None and os.path.isfile(full):
        import importlib.util
        spec = importlib.util.spec_from_file_location(f"callboard_schema_{kind}", full)
        if spec is None or spec.loader is None:
            raise ConfigError(f"{path} can't be loaded for its schema")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        got = getattr(mod, "SCHEMA", None)
        if got is None or type(got).__name__ != "Schema":
            raise ConfigError(f"{path} has no SCHEMA (every integration's tool holds one)")
        if got.kind != kind:
            raise ConfigError(f"{path}'s SCHEMA is for {got.kind!r}, not {kind!r}")
    if got is None:
        from callboard import schemas
        got = schemas.BY_KIND.get(kind)
    if got is None:
        raise ConfigError(f"{path} isn't there: no schema for the {kind} integrations")
    _SCHEMAS[kind] = got
    return got


# ---------------------------------------------------------------- the file
def use_local(env: dict | None = None) -> bool:
    """Whether the local file is read: not in a gate's run (CALLBOARD_GATE), not on GitHub, not when CALLBOARD_LOCAL=0."""
    e = os.environ if env is None else env
    return not (e.get("CALLBOARD_GATE") or e.get("GITHUB_ACTIONS") or e.get("CALLBOARD_LOCAL") == "0")


def laid(under: dict, over: dict) -> dict:
    """``over`` laid on ``under``: a table into its table, anything else in its place. Neither is changed."""
    out = dict(under)
    for k, v in over.items():
        out[k] = laid(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def stricter(shared: dict, local: dict, found: bool = False) -> tuple[dict, list[str]]:
    """callboard.local.toml laid over callboard.toml, add only: what the two say together, and what of the local file was
    left out (a line each, to say). The local file may bring integrations of its own (taken whole), turn on one the project
    has off, set a rule the project doesn't, and make a project's rule stricter (a level nearer fail; a threshold's bar
    higher, a count's lower; a target higher) — and [tour], which is this computer's. It may never turn off, loosen or
    change anything else the project says (an integration's command, its settings, its gates, the branches, the tags):
    where it tries, the project's stands and it's said. So a contributor's own bar is the project's and more.
    ``found``: what's under it is what callboard found in a project with no file (defaults mode), never the project's
    own say — an integration listed there has no gates of the project's choosing, so the layer may add one."""
    import copy
    out = copy.deepcopy(shared)
    notes: list[str] = []
    own: dict = shared["integrations"] if isinstance(shared.get("integrations"), dict) else {}
    mine: dict = local["integrations"] if isinstance(local.get("integrations"), dict) else {}
    for k, v in local.items():
        if k == "tour":   # (this computer's: where its Tour copies to)
            out[k] = laid(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
        elif k == "integrations" and isinstance(v, dict):
            ints = out.setdefault("integrations", {})
            for id_, spec in v.items():
                if id_ not in own:
                    ints[id_] = copy.deepcopy(spec)
                    continue
                if not isinstance(spec, dict) or not isinstance(ints.get(id_), dict):
                    notes.append(f"[integrations.{id_}]: the project's ({FILE}) stands: {LOCAL} may only add to it")
                    continue
                for key, val in spec.items():
                    if key == "enabled" and val is True:
                        ints[id_]["enabled"] = True   # (turned on here: one more check, never one fewer)
                    elif ints[id_].get(key, True if key == "enabled" else None) != val:
                        notes.append(f"[integrations.{id_}] {key}: the project's ({FILE}) stands: {LOCAL} can't change a project's integration")
        elif k in own and isinstance(v, dict) and isinstance(own.get(k), dict):
            had = out.get(k)
            out[k] = _stricter_tables(k, own[k], had if isinstance(had, dict) else {}, v, notes, found)
        elif k == "gates" and isinstance(v, dict) and set(v) <= {"focus"}:
            pass   # (the focus pinned on this computer: read from the local file itself, ``Config.pinned``)
        elif k in own or k in ("config", "branches", "tags", "github", "gates"):
            if out.get(k) != v:
                notes.append(f"[{k}]: the project's ({FILE}) stands: {LOCAL} may only add to it")
        elif k in mine or k not in shared:
            out[k] = copy.deepcopy(v)   # (an integration of this computer's own: its tables whole; anything else, checked as it is)
        else:
            notes.append(f"[{k}]: the project's ({FILE}) stands: {LOCAL} may only add to it")
    return out, notes


def _stricter_tables(id_: str, spec: dict, shared: dict, local: dict, notes: list[str], found: bool = False) -> dict:
    """A project integration's tables ([<id>], [<id>.<gate>]) with the local file's laid over, add only (``stricter``)."""
    import copy
    kind = str(spec.get("kind") or id_)
    try:
        sch = options_for(schema(kind), str(spec.get("cmd") or ""))
    except ConfigError:
        notes.append(f"[{id_}]: the project's ({FILE}) stands: its kind of integration isn't known here")
        return shared
    out = dict(shared)
    for key, val in local.items():
        where = f"[{id_}]"
        if key == DEV:   # (the development gate is this computer's too: a table the project hasn't is taken as it is, one it has made stricter)
            if isinstance(val, dict) and isinstance(shared.get(key), dict):
                out[key] = _stricter_gate(sch, shared[key], val, f"[{id_}.{key}]", notes)
            else:
                out[key] = copy.deepcopy(val)   # (none of the project's to keep to; or said wrong, and the check says so)
            continue
        if key in GATES:
            if not isinstance(shared.get(key), dict) and found and isinstance(val, dict):
                out[key] = _stricter_gate(sch, {}, val, f"[{id_}.{key}]", notes)   # (callboard's own find: no gate of the project's to keep to)
            elif not isinstance(shared.get(key), dict):
                notes.append(f"[{id_}.{key}]: the project doesn't run {id_} at the {key} gate, and {LOCAL} can't add a gate to a project's integration "
                             f"(by hand its nearest gate would change): give it a rule at a gate it has")
            elif isinstance(val, dict):
                out[key] = _stricter_gate(sch, shared[key], val, f"[{id_}.{key}]", notes)
            continue
        out[key] = _stricter_setting(sch, key, shared.get(key), val, where, notes)
    return out


def _stricter_gate(sch: Schema, shared: dict, local: dict, where: str, notes: list[str]) -> dict:
    out = dict(shared)
    for key, val in local.items():
        if key == "github":
            if shared.get("github", False) != val:
                notes.append(f"{where} github: the project's stands (what GitHub runs is {FILE}'s alone)")
        elif key == "into" and isinstance(val, dict):
            into = dict(shared.get("into") or {})
            base = {k: v for k, v in shared.items() if k not in ("into", "github")}
            for branch, table in val.items():
                if not isinstance(table, dict):
                    into[branch] = table   # (said wrong: the check says so)
                    continue
                # (a branch the project says nothing of: held to the gate's own table, made stricter, never looser)
                got = _stricter_gate(sch, into.get(branch) or base, table, f"{where[:-1]}.into.{json.dumps(branch)}]", notes)
                into[branch] = got if branch in into else {k: got[k] for k in table if k in got}
            out["into"] = into
        else:
            out[key] = _stricter_setting(sch, key, shared.get(key), val, where, notes)
    return out


def _stricter_setting(sch: Schema, key: str, shared: Any, local: Any, where: str, notes: list[str]) -> Any:
    """What a setting or a rule is with both files: the stricter of the two (a rule); the project's, or the local file's
    where the project doesn't say (a setting) — a toggle may be turned on, never off."""
    s = sch.settings.get(key)
    if s is None:
        return local if shared is None else shared   # (not a setting of its kind: the check says so, or the project's stands)
    if s.kind in RULE_KINDS:
        try:
            a, b = _rule(s, shared, f"{where} {key}", False), _rule(s, local, f"{where} {key}", False)
        except ConfigError:
            return local if shared is None else shared   # (said wrong: the check says where)
        got, looser = _stricter_rule(s, shared, local, a, b)
        if looser:
            notes.append(f"{where} {key}: looser than the project's ({FILE}), which stands: {LOCAL} can only make a rule stricter")
        return got
    if shared is None or shared == local:
        return local
    if s.kind == "toggle" and local is True:
        return True
    if s.grade == "union":   # (each layer's is read by itself and counted with the others': nothing to stand over)
        return shared
    notes.append(f"{where} {key}: the project's ({FILE}) stands: {LOCAL} can't change a project's setting")
    return shared


def _stricter_rule(s: Setting, raw: Any, mine: Any, a: dict | None, b: dict | None) -> tuple[Any, bool]:
    """The stricter of two rules (``_rule``'s, None when off): the rule as the file would say it, and whether the local one
    was looser anywhere (that part left out). The project's GitHub ticks stand."""
    if b is None:
        return raw, a is not None
    keep = {"github": raw["github"]} if isinstance(raw, dict) and "github" in raw else {}
    if a is None:
        return mine, False   # (a rule the project doesn't set: the local file's, as it says it)
    looser = False
    if "bars" in a:
        higher = s.kind == "threshold"
        bars = dict(a["bars"])
        for level, n in b["bars"].items():
            if level not in bars:
                bars[level] = n
            elif (n > bars[level]) if higher else (n < bars[level]):
                bars[level] = n
            elif n != bars[level]:
                looser = True
        if set(a["bars"]) - set(b["bars"]):
            looser = True
        return {**bars, **keep}, looser
    level = a["level"] if LEVELS.index(a["level"]) <= LEVELS.index(b["level"]) else b["level"]
    looser = LEVELS.index(b["level"]) > LEVELS.index(a["level"])
    if "targets" in a:
        targets = dict(a["targets"])
        for name, t in b["targets"].items():
            if name not in targets or t > targets[name]:
                targets[name] = t
            elif t < targets[name]:
                looser = True
        looser = looser or bool(set(a["targets"]) - set(b["targets"]))
        return {**targets, "level": level, **keep}, looser
    return ({"level": level, **keep} if keep else level), looser


def _floored(s: Setting, floor: dict, held: dict | None) -> dict:
    """A rule (``_rule``'s) with a floor under it: the stricter of the two, level by level, bar by bar. What the floor
    adds is on GitHub as the floor says (the gate's own tick); what the rule had keeps its own."""
    if held is None:
        return floor
    if "bars" in floor:
        if "bars" not in held:
            return held
        bars, github = dict(held["bars"]), set(held["github"])
        for level, n in floor["bars"].items():
            if level not in bars:
                bars[level] = n
                github |= floor["github"] & {level}
            elif (n > bars[level]) if s.kind == "threshold" else (n < bars[level]):
                bars[level] = n
        return {"bars": bars, "github": github}
    if "level" in floor and "level" in held and LEVELS.index(floor["level"]) < LEVELS.index(held["level"]):
        return {**held, "level": floor["level"], "github": {floor["level"]} if held["github"] else set(floor["github"])}
    return held


def defaults_file(root: str) -> str:
    """Where a project with no callboard.toml keeps the defaults callboard found in it (defaults mode: ``callboard`` run with
    no file, callboard/install.py writes it each run): this computer's cache, never the project's folder."""
    import hashlib
    real = os.path.realpath(root)
    name = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(real) or "root") + "-" + hashlib.sha256(real.encode()).hexdigest()[:10]
    return os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "callboard", "defaults", name, FILE)


def _load(path: str) -> dict:
    with open(path, "rb") as fh:
        try:
            return tomllib.load(fh)
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"{path}: {e}") from None


# The Tour (the copy to a remote system, and its restart): a project's choice, its [tour] table in either file. What
# the remote is — where the files go, each step's command — is its formula's (callboard/tour.py: [tour] formula, a
# TrueNAS app where none is named), and each setting is held to what that formula says it may be.
def _tour():
    """callboard/tour.py, the Tour's formulas (imported when a [tour] is read: most runs of this file have none)."""
    from callboard import tour
    return tour


def _tour_legacy(root: str) -> dict[str, str]:
    """The Tour's settings from the KEY=value files from before [tour] (this computer's, then the project's .callboard
    over it: as bin/callboard reads them), by their names now."""
    return _tour().legacy_files(root)


def tour_set_up(cfg: Config) -> bool:
    """Whether the project has a Tour: its [tour] (either file) names a formula, or gives — there or in the KEY=value
    .callboard from before it — the app and the folder a TrueNAS Tour copies into."""
    return _tour().set_up(cfg.table("tour"), _tour_legacy(cfg.root))


def tour_check(table: dict) -> None:
    """A [tour] table held to its formula (ConfigError: a key that isn't a setting of it, a value it can't be)."""
    try:
        _tour().validate(table)
    except ValueError as e:
        raise ConfigError(str(e)) from None


def modules(cfg: Config) -> list[str]:
    """What this project has of callboard: the integrations on the board (on, and set up), and "tour" when it has a Tour.
    The UI shows what belongs to one of them only where it's here."""
    return [i["id"] for i in cfg.integrations()] + (["tour"] if tour_set_up(cfg) else [])


def find_file(start: str | None = None, local: bool | None = None) -> str:
    """The project's callboard.toml: CALLBOARD_CONFIG when it names one (callboard: the folder's, whichever copy of the code a
    check runs in), else the nearest one from ``start`` (this folder) up to the repository's top. "" when there's none.
    A project set up on this computer alone has only the local file (callboard.local.toml): that one then, where the
    local file is read (``use_local``: never by a gate)."""
    named = os.environ.get("CALLBOARD_CONFIG", "")
    if named and named.endswith(".toml") and start is None:   # (a folder asked for by name is that folder's)
        return named if os.path.isfile(named) else ""   # (callboard checks the project's is there before a run)
    here = os.path.realpath(start or os.getcwd())
    top = git(["rev-parse", "--show-toplevel"], here) or here
    top = os.path.realpath(top)
    d = here
    while True:
        p = os.path.join(d, FILE)
        if os.path.isfile(p):
            return p
        if (use_local() if local is None else local) and os.path.isfile(os.path.join(d, LOCAL)):
            return os.path.join(d, LOCAL)
        if d == top or os.path.dirname(d) == d:
            break
        d = os.path.dirname(d)
    # (defaults mode: neither file, and callboard running on the defaults it found — CALLBOARD_DEFAULTS — never for a gate)
    got = defaults_file(top)
    if os.environ.get("CALLBOARD_DEFAULTS") == "1" and (use_local() if local is None else local) and os.path.isfile(got):
        return got
    return ""


@memo.kept
def git(args: list[str], cwd: str | None = None) -> str:
    """What git says, stripped; "" when it can't (not a repository, no git)."""
    try:
        got = subprocess.run(["git", *args], cwd=cwd or ROOT, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return got.stdout.strip() if got.returncode == 0 else ""


def level_of(v: Any, where: str) -> str:
    """A level as the file says it (fail, warn, info, off, or false for off), or ConfigError naming ``where``."""
    if isinstance(v, str) and v in LEVELS:
        return v
    if v is False:
        return "off"
    raise ConfigError(f"{where}: {v!r} isn't a level ({', '.join(LEVELS)})")


class Config:
    """callboard.toml, read: the integrations it lists, the branches' roles, and each integration's rules resolved for a
    context (``rules``). With this computer's callboard.local.toml laid over it, where there is one and it's read
    (``local``: as ``use_local`` says when not given): ``own`` is the file at ``path`` as it is (what the UI edits and
    saves), ``local`` the local file's tables, ``data`` the two together (what everything else reads)."""

    def __init__(self, path: str = "", data: dict | None = None, local: bool | None = None):
        """callboard.toml at ``path`` (or ``data``, as read), with callboard.local.toml beside it laid over where it's
        read (``local``: as ``use_local`` says when not given)."""
        self.path = path
        self.local: dict = {}
        self.local_path = ""
        self.standard: dict = {}   # (what of my standard holds here: callboard/standard.py's overlay)
        self.standard_path = ""
        read = data is None
        if data is None:
            if not path:
                raise ConfigError(f"no {FILE} here or above (in your project, run: callboard init)")
            data = _load(path)
            beside = os.path.join(os.path.dirname(path), LOCAL)
            if os.path.basename(path) != LOCAL and os.path.isfile(beside) and (use_local() if local is None else local):
                self.local, self.local_path = _load(beside), beside
        for d, p in ((data, path), (self.local, self.local_path)):
            if legacy(d):
                raise ConfigError(f"{p or FILE} is from before the gates held the rules (it has roles): callboard config migrate shows it as it is now, --write saves it")
        self.own: dict = data
        self.notes: list[str] = []   # (what of the local file and my standard was left out: they may only add to the project's)
        self.data: dict = data
        self.root = os.path.dirname(os.path.realpath(path)) if path else ROOT
        made = (data.get("config") or {}).get("defaults") if isinstance(data.get("config"), dict) else None
        self.defaults = isinstance(made, str) and bool(made)   # (defaults mode: the file callboard wrote, for the project it names)
        if self.defaults:
            self.root = os.path.realpath(str(made))
        if self.local:
            self.data, notes = stricter(self.data, self.local)
            self.notes += notes
        # my standard, last (callboard/standard.py): read where the local file would be, laid over everything under it
        # add only, so each layer only pushes a rule up — the stricter of the project's, mine and my standard holds
        # my standard, last (callboard/standard.py), read where the local file would be. In a project that isn't mine it's
        # laid over everything under it add only, a bump: the stricter of the project's, mine and my standard holds. In
        # mine it's laid over the same way, every gate's rules (the settings cascade: stricter wins), all but the
        # integrations it asks for: those aren't added here, they're checked for — the My standard block (``missing``;
        # callboard tool standard), brought as the local file brings one
        self.is_mine = False
        self.short: list[str] = []
        self.missing: list[str] = []
        self.brought: dict = {}
        if read and (use_local() if local is None else local):
            from callboard import standard
            self.standard_path = standard.path()
            std = standard.load(self.standard_path)
            self.standard = standard.overlay(self.root, std)
            self.is_mine = bool(std) and standard.mine(self.root, std)[0]
            if self.is_mine:
                _, self.missing = standard.shortfalls(self.data, self.standard)   # (the integrations it asks for: checked for, never added)
                # (an integration's rules where the project has it: the rest wait in my standard until it's added — a table
                # of rules with no integration of its own isn't one of callboard.toml's)
                has = self.table("integrations")
                over, left = fitted({k: v for k, v in self.standard.items()
                                     if k not in ("integrations", standard.CHECK_ID) and (k in OWN_TABLES or k in has)}, has)
                self.data, notes = stricter(self.data, over)
                self.notes += left + [n.replace(LOCAL, "my standard").replace(f"the project's ({FILE})", "what's under it") for n in notes if ": looser than " not in n]
                if standard.CHECK_ID not in self.table("integrations"):
                    self.brought = {standard.CHECK_ID: dict(standard.CHECK)}
                    # (how hard it's held: as my standard says, its [mine.mystandard] or [everywhere.mystandard]; a warning where it doesn't)
                    said = self.standard.get(standard.CHECK_ID)
                    said = {g: t for g, t in said.items() if g in GATES and isinstance(t, dict)} if isinstance(said, dict) else {}
                    self.data = laid(self.data, {"integrations": self.brought, standard.CHECK_ID: said or standard.CHECK_RULES})
            elif self.standard:
                self.brought = dict(self.standard.get("integrations") or {})
                # (each integration's rules as the one that runs here has them: the project's, else the one my standard brings)
                over, left = fitted(self.standard, {**self.brought, **self.table("integrations")})
                self.data, notes = stricter(self.data, over, found=self.defaults)
                # (a rule of mine a project already holds higher isn't news: it's met; the rest is said)
                self.notes += left + [n.replace(LOCAL, "my standard").replace(f"the project's ({FILE})", "what's under it") for n in notes if ": looser than " not in n]

    def baseline_rows(self, id_: str) -> list[dict]:
        """What the project's own tools already hold of that integration's rules, a row each with where it's said
        (callboard/baseline.py's held: the floor under the file's rules at every gate it runs at, and what the Rules
        page's Baseline shows — the same rows). Read once."""
        from callboard import baseline
        if not hasattr(self, "_baseline"):
            self._baseline = baseline.rows(self.root)
        try:
            spec = self.integration(id_)
            sch = options_for(schema(spec["kind"]), spec["cmd"])
        except ConfigError:
            return []
        return baseline.held(self._baseline, spec["kind"], spec["cmd"], sch.settings, configured=not (self.defaults or self.local_only))

    def baseline(self, id_: str) -> dict:
        """baseline_rows, as a gate's table says them."""
        from callboard import baseline
        return baseline.table(self.baseline_rows(id_))

    @property
    def local_only(self) -> bool:
        """A project with the local file alone: set up on this computer, nothing of callboard's committed, no gate."""
        return os.path.basename(self.path) == LOCAL

    def from_standard(self, id_: str) -> bool:
        """An integration my standard brings here (its [everywhere], [mine] or [others]), not one of the project's files."""
        own = {**(self.own.get("integrations") or {}), **(self.local.get("integrations") or {})}
        return id_ in ((getattr(self, "standard", None) or {}).get("integrations") or {}) and id_ not in own

    def is_local(self, id_: str) -> bool:
        """An integration this computer's local file brings (not one callboard.toml has): never part of a gate."""
        brought = {**self.brought, **(self.local.get("integrations") or {})}
        return self.local_only or (id_ in brought and id_ not in self.own.get("integrations", {}))

    def check(self) -> list[str]:
        """Everything the file says, read: every integration, role, gate and rule as its schema has it (ConfigError on the
        first thing wrong). The rules' names, each said as "<integration>.<role>.<setting>", for the UI."""
        return _check(self)

    # -- what it says
    def table(self, *keys: str) -> dict:
        """The table at ``keys`` ("config", or "integrations", "types"), {} where the file hasn't got it."""
        d: Any = self.data
        for k in keys:
            d = d.get(k) if isinstance(d, dict) else None
            if d is None:
                return {}
        return d if isinstance(d, dict) else {}

    @property
    def read_only(self) -> bool:
        """Whether the UI may only show the file ([config] read_only), never save it."""
        return bool(self.table("config").get("read_only"))

    def version(self) -> str:
        """The code's version, from the file [config] version_file names (a ``__version__ = "X.Y.Z"`` or ``version =
        "X.Y.Z"`` line); "" when the file doesn't say, or none is named. A pre-release tag of another version is stale:
        it puts the code in no phase (``phase_tag``)."""
        rel = str(self.table("config").get("version_file") or "")
        if not rel:
            return ""
        try:
            with open(os.path.join(self.root, rel), encoding="utf-8") as fh:
                text = fh.read()
        except OSError:
            return ""
        m = re.search(r'^\s*(?:__version__|version)\s*[=:]\s*["\']([^"\']+)["\']', text, re.M)
        return m.group(1) if m else ""


    def integrations(self, all_: bool = False) -> list[dict]:
        """The integrations, in the file's order, each as {"id", "title", "kind", "cmd", "after", "needs", "letter",
        "enabled", "ready", "branches", "gates"}: the ones on the board (enabled, and set up: every file in ``needs``
        there, a cmd given), or every one with ``all_`` (the Integrations page). Their letters follow the menu (``letters``)."""
        out = []
        for id_, spec in self.table("integrations").items():
            if not isinstance(spec, dict):
                raise ConfigError(f"[integrations.{id_}] isn't a table")
            if not re.fullmatch(r"[a-z][a-z0-9_]*", id_):
                raise ConfigError(f"[integrations.{id_}]: an id is lowercase letters, digits and _")
            kind = str(spec.get("kind") or id_)
            if kind not in KIND_FILES:
                raise ConfigError(f"[integrations.{id_}] kind = {kind!r}: not one of {', '.join(KIND_FILES)}")
            needs = spec.get("needs") or []
            if not isinstance(needs, list) or not all(isinstance(n, str) for n in needs):
                raise ConfigError(f"[integrations.{id_}] needs: a list of files")
            after = spec.get("after") or []
            if not isinstance(after, list) or not all(isinstance(n, str) for n in after):
                raise ConfigError(f"[integrations.{id_}] after: a list of integrations")
            stop_with = spec.get("stop_with") or []
            if not isinstance(stop_with, list) or not all(isinstance(n, str) for n in stop_with):
                raise ConfigError(f"[integrations.{id_}] stop_with: a list of integrations")
            requires = spec.get("requires") or []
            if not isinstance(requires, list) or not all(isinstance(n, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", n) for n in requires):
                raise ConfigError(f"[integrations.{id_}] requires: a list of commands (go, npm, pytest…)")
            only = spec.get("branches") or []
            if not isinstance(only, list) or not all(isinstance(n, str) and n for n in only):
                raise ConfigError(f"[integrations.{id_}] branches: a list of branch names or globs (\"main\", \"release/*\")")
            cmd = str(spec.get("cmd") or "")
            enabled = bool(spec.get("enabled", True))
            ready = bool(cmd) and all(os.path.exists(os.path.join(self.root, n)) for n in needs)
            out.append({"id": id_, "title": str(spec.get("title") or id_.title()), "kind": kind, "cmd": cmd,
                        "after": list(after), "stop_with": list(stop_with), "needs": list(needs), "enabled": enabled, "ready": ready,
                        "letter": str(spec.get("letter") or "")[:1].lower(), "doc": str(spec.get("doc") or ""),
                        "local": self.is_local(id_), "standard": self.from_standard(id_), "requires": list(requires), "branches": list(only), "gates": self.gates_of(id_), "dev": self.at_dev(id_),
                        "missing": [n for n in requires if shutil.which(n) is None]})
        shown = [i for i in out if i["enabled"] and i["ready"]]
        for i, letter in zip(shown, letters(["Hub", "Sync"] + [i["title"] for i in shown], ["", ""] + [i["letter"] for i in shown])[2:], strict=True):
            i["letter"] = letter
        for i in out:
            if i not in shown:
                i["letter"] = ""   # (hidden: no key)
        return out if all_ else shown

    def integration(self, id_: str) -> dict:
        """One integration by its id, as ``integrations`` gives it (off ones too), or ConfigError when there's none."""
        for i in self.integrations(all_=True):
            if i["id"] == id_:
                return i
        raise ConfigError(f"no [integrations.{id_}] in {self.path or FILE}")

    # -- branches and tags
    def release_branch(self) -> str:
        """Where releases are cut ([branches] release); "" when the file doesn't say (the repository's default branch)."""
        return str(self.table("branches").get("release") or "")

    def development_branch(self) -> str:
        """Where the work is merged ([branches] development), else the release branch."""
        return str(self.table("branches").get("development") or "") or self.release_branch()

    def on_branch(self, id_: str, branch: str) -> bool:
        """Whether that integration is for code on that branch ([integrations.<id>] branches: names or globs; unset,
        every branch — and any integration where the branch isn't known)."""
        only = self.table("integrations", id_).get("branches") or []
        return not only or not branch or any(p == branch or fnmatchcase(branch, p) for p in only)
    def tag_pattern(self, phase: str) -> str:
        """The regex a tag of that phase matches (release, freeze, preview, alpha): [tags]'s pattern, {version} and {n}
        filled in; "" when the file has none for it."""
        pat = self.table("tags").get(phase)
        if not isinstance(pat, str) or not pat:
            return ""
        out = ""
        for part in re.split(r"(\{version\}|\{n\})", pat):
            if part == "{version}":
                out += r"(?P<version>\d+(?:\.\d+)*)"
            elif part == "{n}":
                out += r"(?P<n>\d+)"
            else:
                out += re.escape(part)
        return "^" + out + "$"

    def tag_phase(self, tag: str) -> tuple[str, str]:
        """(phase, version) of that tag: release, freeze, preview or alpha; ("", "") when it's none of them."""
        for phase in ("release", *PHASES):
            pat = self.tag_pattern(phase)
            m = re.match(pat, tag) if pat else None
            if m:
                return phase, m.group("version")
        return "", ""

    # -- gates
    def gate(self, name: str) -> dict:
        """What that gate looks at: {"diff", "base"} — only what changed (push, merge) or everything (release), unless
        [gates.<gate>] says, and the ref its diff is against when the file names one."""
        if name not in GATES:
            raise ConfigError(f"{name!r} isn't a gate ({', '.join(GATES)})")
        spec = self.table("gates", name)
        return {"diff": bool(spec.get("diff", GATE_DIFF[name])), "base": str(spec.get("base") or "")}

    def gates_of(self, id_: str) -> list[str]:
        """The gates that integration runs at: the ones it has a table for ([<id>.push], [<id>.merge], [<id>.release])."""
        own = self.table(id_)
        return [g for g in GATES if isinstance(own.get(g), dict)]

    def at_dev(self, id_: str) -> bool:
        """Whether that integration has rules of its own for the development gate ([<id>.dev])."""
        return isinstance(self.table(id_).get(DEV), dict)

    def rules_gate(self, id_: str, ctx: Context) -> str:
        """The gate whose rules hold for that integration: the context's, or by hand (no gate: the development gate) its
        own development rules ([<id>.dev]) where it has them, else its nearest gate's — the first it has of push, merge,
        release; "" when it has none."""
        if ctx.rules and ctx.rules != DEV:
            return ctx.rules
        return DEV if self.at_dev(id_) else next(iter(self.gates_of(id_)), "")

    def pinned(self) -> str:
        """The focus pinned for this checkout ([gates] focus, this computer's callboard.local.toml first): a gate's name,
        or "" (auto: ``focus`` works it out)."""
        for d in (self.local, self.own):
            got = (d.get("gates") or {}).get("focus") if isinstance(d.get("gates"), dict) else None
            if got is not None:
                if got not in (*TABLES, "auto"):
                    raise ConfigError(f"[gates] focus = {got!r}: one of {', '.join(TABLES)}, or auto")
                return "" if got == "auto" else str(got)
        return ""

    def runs(self, id_: str, ctx: Context) -> bool:
        """Whether that integration is part of a run in that context: for the code's branch, at the gate when there is
        one, and — where GitHub is running it — with a rule there ticked for GitHub."""
        if not self.on_branch(id_, ctx.into or ctx.branch):
            return False
        if not ctx.rules or ctx.rules == DEV:
            return True
        if ctx.rules not in self.gates_of(id_):
            return False
        if not ctx.github:
            return True
        r = self.rules(id_, ctx)   # (on GitHub: a rule of it ticked for GitHub, or — with no rule to tick — its gate's table)
        return bool(r.held) or (r.on_github and not r.any_held)

    # -- the rules
    def rules(self, id_: str, ctx: Context) -> Rules:
        """That integration's rules for the context: its settings ([<id>]), then the gate's table (``rules_gate``) and,
        for a pull request, what that table says for the branch it's going into ([<id>.merge.into."<branch>"])."""
        spec = self.integration(id_)
        full = schema(spec["kind"])
        sch = options_for(full, spec["cmd"])
        settings: dict[str, Any] = {}
        held: dict[str, dict] = {}

        def known(k: str, where: str) -> Setting:
            if k not in sch.settings and k in full.settings:
                raise ConfigError(f"{where} {k}: an option of callboard tool {full.settings[k].tool}, which [integrations.{id_}] doesn't run")
            if k not in sch.settings:
                raise ConfigError(f"{where} {k}: not a setting of a {sch.kind} integration ({', '.join(sch.settings)})")
            return sch.settings[k]

        for k, v in self.table(id_).items():
            if k in TABLES:
                if not isinstance(v, dict):
                    raise ConfigError(f"[{id_}] {k}: a gate is a table ([{id_}.{k}])")
                continue
            if known(k, f"[{id_}]").kind in RULE_KINDS:
                raise ConfigError(f"[{id_}] {k}: a rule is a gate's — say it under " + ", ".join(f"[{id_}.{g}]" for g in TABLES))
            settings[k] = v

        def lay(table: dict, where: str, github: bool) -> bool:
            if "github" in table:
                if not isinstance(table["github"], bool):
                    raise ConfigError(f"{where} github: true or false (whether its rules hold on GitHub too)")
                github = table["github"]
            for k, v in table.items():
                if k in ("github", "into"):
                    continue
                s = known(k, where)
                if s.kind in RULE_KINDS:
                    rule = _rule(s, v, f"{where} {k}", github)
                    held.pop(k, None)
                    if rule:
                        held[k] = rule
                else:
                    settings[k] = v
            return github

        gate = self.rules_gate(id_, ctx)
        if gate:
            table = self.table(id_, gate)
            github = lay(table, f"[{id_}.{gate}]", False)
            into = table.get("into", {})
            if into and gate != "merge":
                raise ConfigError(f"[{id_}.{gate}.into]: only a merge has a branch it goes into ([{id_}.merge.into.\"<branch>\"])")
            if not isinstance(into, dict) or not all(isinstance(t, dict) for t in into.values()):
                raise ConfigError(f"[{id_}.{gate}.into]: a table per branch ([{id_}.merge.into.\"main\"])")
            if ctx.into:   # (the most specific last: a glob's, then the branch's own)
                for pat in sorted(into, key=lambda p: (p == ctx.into, len(p.replace("*", "").replace("?", "")))):
                    if pat == ctx.into or fnmatchcase(ctx.into, pat):
                        lay(into[pat], f"[{id_}.{gate}.into.{json.dumps(pat)}]", github)
        if gate in self.gates_of(id_) or (gate == DEV and self.at_dev(id_)):   # (the baseline under them: what the project's own tools hold already is never held to less)
            on = bool(self.table(id_, gate).get("github"))
            for k, v in self.baseline(id_).items():
                floor = _rule(sch.settings[k], v, f"the baseline's {k}", on)
                if floor:
                    held[k] = _floored(sch.settings[k], floor, held.get(k))
        return Rules(id_, sch, settings, ctx, ctx.cap, held, gate, bool(gate) and bool(self.table(id_, gate).get("github")), guest=self.defaults)


def _rule(s: Setting, v: Any, where: str, github: bool) -> dict | None:
    """A rule as the file says it, read: {"level", "github"} for a level, {"bars": {level: number}, "github"} for a
    threshold or a count, {"targets": {name: %}, "level", "github"} for targets — ``github`` the levels of it that hold
    on GitHub too. None when it's off."""
    def shown(d: dict, levels: list[str]) -> set[str]:
        g = d.get("github", github)
        if isinstance(g, bool):
            return set(levels) if g else set()
        if isinstance(g, list) and all(x in levels for x in g):
            return set(g)
        raise ConfigError(f"{where}.github: true, false, or the levels shown on GitHub ({', '.join(levels)})")

    if v is None or v is False or v == "off":
        return None
    if s.kind == "level":
        if isinstance(v, dict):
            if set(v) - {"level", "github"} or "level" not in v:
                raise ConfigError(f"{where}: a level, or {{level = \"warn\", github = true}}")
            level = level_of(v["level"], f"{where}.level")
            return None if level == "off" else {"level": level, "github": shown(v, [level])}
        level = level_of(v, where)
        return {"level": level, "github": {level} if github else set()}
    if s.kind in ("threshold", "count"):
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            v = {"fail": v}
        if not isinstance(v, dict) or "value" in v:
            raise ConfigError(f"{where} = {v!r}: a number with what missing it is ({{fail = 90}}, {{fail = 90, warn = 95}})")
        bars = {k: n for k, n in v.items() if k != "github"}
        for k, n in bars.items():
            if k not in LEVELS[:3]:
                raise ConfigError(f"{where}.{k}: not a level a number is held at ({', '.join(LEVELS[:3])})")
            if isinstance(n, bool) or not isinstance(n, (int, float)):
                raise ConfigError(f"{where}.{k} = {n!r}: a number is wanted")
        if not bars:
            return None
        return {"bars": bars, "github": shown(v, list(bars))}
    # targets
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        v = {"*": v}
    if not isinstance(v, dict):
        raise ConfigError(f"{where}: a table of targets is wanted ({{\"*\" = 100}})")
    level = level_of(v.get("level", "fail"), f"{where}.level")
    out = {}
    for k, t in v.items():
        if k in ("level", "github"):
            continue
        if isinstance(t, bool) or not isinstance(t, (int, float)):
            raise ConfigError(f"{where}.{k} = {t!r}: a percentage is wanted")
        out[str(k)] = float(t)
    if not out or level == "off":
        return None
    return {"targets": out, "level": level, "github": shown(v, [level])}
def letters(titles: list[str], wanted: list[str] | None = None) -> list[str]:
    """Each menu title's key, in menu order: the letter asked for it when it's free, else the first letter of its first
    word, then of its next words, then any letter in it, that no title before took. "" when every letter is taken."""
    taken: set[str] = set(RESERVED_KEYS)
    out = []
    for n, title in enumerate(titles):
        want = (wanted[n] if wanted and n < len(wanted) else "").lower()
        words = re.findall(r"[A-Za-z0-9]+", title)
        tries = [want] + [w[0].lower() for w in words] + [c.lower() for w in words for c in w]
        pick = next((c for c in tries if c and c not in taken), "")
        if pick:
            taken.add(pick)
        out.append(pick)
    return out


# ---------------------------------------------------------------- the context
@dataclass
class Context:
    """What the checks run in: the gate and whose rules hold, the branch, the tag and its phase, the mode (full or diff)
    and its base, and whether GitHub runs it."""
    root: str = ""          # the project's folder (the repository)
    config: str = ""        # its callboard.toml
    code: str = "local"     # what callboard was asked to check (local, master, dev, release, beta), or local
    branch: str = ""        # the branch the code is from (a pull request's: the one it's going into)
    rules: str = ""         # the gate whose rules hold (push, merge, release); "" by hand: each integration's nearest gate's
    cap: str = ""           # the level no rule goes above (a beta holds the release's rules as warnings: "warn")
    into: str = ""          # a merge gate's: the branch the code is going into
    github: bool = False    # GitHub is running it: only the rules ticked for GitHub hold
    phase: str = ""         # the newest tag's phase, when it's in one (alpha, preview, freeze)
    tag: str = ""           # that tag
    diff: bool = False      # diff mode: only what changed since ``base``
    gate: str = ""          # push, merge or release, when this is a gate's run
    base: str = ""          # the git ref the diff is against
    commit: str = ""        # the commit checked (a copy from git), "" for the folder as it is
    focus: str = ""         # a run by hand's focus: the gate its board is coloured by (dev, push, merge, release); "" where none was worked out
    why: str = ""           # why that focus ("auto: uncommitted changes", "pinned", "--focus")

    @property
    def mode(self) -> str:
        """"diff" when only what changed since the base is looked at, else "full"."""
        return "diff" if self.diff else "full"

    def head(self) -> str:
        """The header's word for it: "Dev · freeze (v0.17.0-rc.2)", "Main", "Feature (login)"."""
        name = (self.branch or "local").replace("-", " ")
        name = name[:1].upper() + name[1:]
        if self.phase:
            return f"{name} · {self.phase} ({self.tag})"
        return name

    def env(self) -> dict[str, str]:
        """What callboard puts in each check's environment, so every tool sees this same context."""
        return {"CALLBOARD_CONTEXT": "1", "CALLBOARD_CONFIG": self.config, "CALLBOARD_CODE": self.code, "CALLBOARD_BRANCH": self.branch,
                "CALLBOARD_RULES": self.rules, "CALLBOARD_CAP": self.cap, "CALLBOARD_INTO": self.into,
                "CALLBOARD_GITHUB": "1" if self.github else "0", "CALLBOARD_PHASE": self.phase, "CALLBOARD_TAG": self.tag,
                "CALLBOARD_DIFF": "1" if self.diff else "0", "CALLBOARD_GATE": self.gate, "CALLBOARD_BASE": self.base,
                "CALLBOARD_FOCUS": self.focus, "CALLBOARD_FOCUS_WHY": self.why}


def context(code: str = "", gate: str = "", branch: str = "", diff: bool | None = None, cfg: Config | None = None,
            env: dict | None = None, repo: str = "") -> Context:
    """The context the checks run in. From the environment when callboard (or a gate) set it (CALLBOARD_CONTEXT…: nothing
    asked of git again, so a copy of the code is judged as the folder it came from); else worked out here, from git:
    the branch (``branch``, GitHub's ref, or HEAD's), the gate asked for and so whose rules hold, and the tag a release
    gate is for."""
    e = os.environ if env is None else env
    cfg = cfg or Config(find_file(repo or None))
    ctx = Context(root=cfg.root, config=cfg.path)
    if e.get("CALLBOARD_CONTEXT") and not (code or gate or branch):
        ctx.code = e.get("CALLBOARD_CODE") or "local"
        ctx.branch, ctx.phase, ctx.tag = e.get("CALLBOARD_BRANCH", ""), e.get("CALLBOARD_PHASE", ""), e.get("CALLBOARD_TAG", "")
        ctx.rules, ctx.cap, ctx.into = e.get("CALLBOARD_RULES", ""), e.get("CALLBOARD_CAP", ""), e.get("CALLBOARD_INTO", "")
        ctx.github = e.get("CALLBOARD_GITHUB") == "1"
        ctx.diff, ctx.gate, ctx.base = e.get("CALLBOARD_DIFF") == "1", e.get("CALLBOARD_GATE", ""), e.get("CALLBOARD_BASE", "")
        ctx.commit = e.get("CALLBOARD_COMMIT", "")
        ctx.focus, ctx.why = e.get("CALLBOARD_FOCUS", ""), e.get("CALLBOARD_FOCUS_WHY", "")
        if ctx.rules and ctx.rules not in TABLES:
            raise ConfigError(f"CALLBOARD_RULES={ctx.rules!r}: not a gate ({', '.join(TABLES)})")
        if ctx.cap:
            level_of(ctx.cap, "CALLBOARD_CAP")
        return ctx
    root = cfg.root
    ctx.code, ctx.gate = code or "local", gate
    ref = "HEAD"
    if code in ("master", "main"):
        ref = default_branch(root)
        branch = branch or ref.split("/", 1)[-1]
    elif code == "dev":
        ref, branch = "origin/dev", branch or "dev"
    elif code in ("release", "beta"):
        ctx.tag = newest_tag(root, cfg, pre=code == "beta")
        ref = ctx.tag or "HEAD"
    if not branch:
        if gate == "merge" and e.get("GITHUB_BASE_REF"):
            branch = e["GITHUB_BASE_REF"]   # (a pull request: the code is judged as the branch it's going to)
        elif gate == "merge":
            branch = gate_base(root, cfg, "merge", git(["rev-parse", "--abbrev-ref", "HEAD"], root)).removeprefix("origin/")
        elif e.get("GITHUB_HEAD_REF"):
            branch = e["GITHUB_HEAD_REF"]
        elif e.get("GITHUB_REF_TYPE") == "branch" and e.get("GITHUB_REF_NAME"):
            branch = e["GITHUB_REF_NAME"]
        elif e.get("GITHUB_REF_TYPE") == "tag" and e.get("GITHUB_REF_NAME"):
            ctx.tag = ctx.tag or e["GITHUB_REF_NAME"]
            branch = branch_of_tag(root, ctx.tag)
        else:
            branch = git(["rev-parse", "--abbrev-ref", "HEAD"], root) or git(["symbolic-ref", "--quiet", "--short", "HEAD"], root)   # (or a branch with no commit yet)
            if branch == "HEAD":   # (a detached HEAD: a tag's, or none)
                branch = branch_of_tag(root, git(["describe", "--tags", "--exact-match", "HEAD"], root))
    if code in ("release", "beta") and not branch:
        branch = branch_of_tag(root, ctx.tag)
    ctx.branch = branch
    if not ctx.tag:
        ctx.tag = phase_tag(root, cfg, ref)
    phase, _version = cfg.tag_phase(ctx.tag) if ctx.tag else ("", "")
    if phase in PHASES:
        ctx.phase = phase
    elif phase == "release":
        ctx.tag = ctx.tag if code == "release" else ""   # (shipped: no phase)
    else:
        ctx.tag = ""
    ctx.github = bool(e.get("GITHUB_ACTIONS"))
    if gate:
        ctx.rules = gate
        if gate == "merge":
            ctx.into = branch
        if gate == "release":
            # the tag the gate is for: GitHub's, or the one this commit has; none yet, the release it would be. Its
            # phase says whose rules: a beta the release's as warnings, an alpha the merge gate's (PHASE_RULES)
            at = e.get("GITHUB_REF_NAME", "") if e.get("GITHUB_REF_TYPE") == "tag" else git(["describe", "--tags", "--exact-match", ref], root)
            kind = cfg.tag_phase(at)[0] if at else ""
            if kind:
                ctx.tag, ctx.phase = at, kind if kind in PHASES else ""
            else:
                ctx.tag, ctx.phase = "", ""
            ctx.rules, ctx.cap = PHASE_RULES.get(kind, ("release", ""))
        spec = cfg.gate(gate)
        ctx.diff = (spec["diff"] if ctx.rules == gate else cfg.gate(ctx.rules)["diff"]) if diff is None else diff
        ctx.base = spec["base"] or gate_base(root, cfg, gate, branch)
    else:
        if code in ("release", "beta") and ctx.tag:   # (a tag's code, checked by hand: as its release gate held it)
            ctx.rules, ctx.cap = PHASE_RULES.get(cfg.tag_phase(ctx.tag)[0], ("release", ""))
        if diff:
            ctx.diff, ctx.base = True, gate_base(root, cfg, "push", branch)
    if ctx.code != "local":
        ctx.commit = git(["rev-parse", ref], root)
    return ctx


def default_branch(root: str) -> str:
    """The repository's default branch as git names it (origin/HEAD's, else origin/main or main, master likewise),
    "HEAD" when there's none."""
    ref = git(["symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"], root)
    if ref:
        return ref
    for b in ("main", "master"):
        if git(["rev-parse", "--verify", "--quiet", f"origin/{b}"], root):
            return f"origin/{b}"
        if git(["rev-parse", "--verify", "--quiet", b], root):
            return b
    return "HEAD"


def tags_sorted(root: str, merged: str = "") -> list[str]:
    """The tags, newest version first (1.0.0-beta.1 before 1.0.0's order: after it), those merged into ``merged`` alone when given."""
    args = ["-c", "versionsort.suffix=-", "tag", "-l", "--sort=-v:refname"]
    if merged:
        args += ["--merged", merged]
    return [t for t in git(args, root).splitlines() if t.strip()]


def newest_tag(root: str, cfg: Config, pre: bool) -> str:
    """The newest release tag ([tags] release), or with ``pre`` the newest of any phase."""
    for t in tags_sorted(root):
        phase, _v = cfg.tag_phase(t)
        if phase == "release" or (pre and phase):
            return t
    return ""


def phase_tag(root: str, cfg: Config, ref: str) -> str:
    """The tag that puts that code in a phase: the newest version tag reachable from ``ref``, when it's a pre-release of
    a version that hasn't been released since (a freeze holds through its fixes until the release tag) and is still the
    code's version ([config] version_file, when it's named: a beta of 0.16.0 says nothing about 0.16.22); else the
    release tag itself when ``ref`` is at one, else ""."""
    current = cfg.version()
    released: set[str] = set()
    for t in tags_sorted(root):
        phase, v = cfg.tag_phase(t)
        if phase == "release":
            released.add(v)
    for t in tags_sorted(root, ref):
        phase, v = cfg.tag_phase(t)
        if not phase:
            continue
        if phase == "release":
            return t
        if v not in released and (not current or v == current):
            return t
        return ""
    return ""


def branch_of_tag(root: str, tag: str) -> str:
    """The branch a tag is on: the first local or remote branch that has it (main before the rest), "" when none."""
    if not tag:
        return ""
    got = git(["branch", "-a", "--format=%(refname:short)", "--contains", tag], root).splitlines()
    names = [b.strip().removeprefix("origin/") for b in got if b.strip() and "HEAD" not in b]
    for b in ("main", "master"):
        if b in names:
            return b
    return names[0] if names else ""


def gate_base(root: str, cfg: Config, gate: str, branch: str) -> str:
    """What a gate's diff is against: push, the branch's upstream (what GitHub hasn't got; or the default branch when it
    has none); merge, the branch the code merges into ([branches]: the development branch, and for that one the release
    branch; the default branch when the file names neither); release, the newest release tag."""
    if gate == "release":
        return newest_tag(root, cfg, pre=False) or default_branch(root)
    if gate == "merge":
        rel, dev = cfg.release_branch(), cfg.development_branch()
        name = rel if branch == dev else dev
        if name and name != branch:
            return f"origin/{name}" if git(["rev-parse", "--verify", "--quiet", f"origin/{name}"], root) else name
        return default_branch(root)
    up = git(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"], root)
    return up or default_branch(root)


def changed_lines(base: str, root: str = "", paths: list[str] | None = None) -> dict[str, set[int]]:
    """The lines the code has that ``base`` hasn't (committed since, and uncommitted), per file from the project's root:
    what a diff-mode check looks at. A file with none isn't in it."""
    out: dict[str, set[int]] = {}
    args = ["diff", "-U0", "--no-color", "--no-ext-diff", "--merge-base", base, "--", *(paths or [])]
    text = git(args, root or ROOT)
    if not text and base:
        text = git(["diff", "-U0", "--no-color", "--no-ext-diff", base, "--", *(paths or [])], root or ROOT)
    path = ""
    for line in text.splitlines():
        if line.startswith("+++ "):
            path = line[4:].strip()
            path = path[2:] if path.startswith("b/") else path
            if path == "/dev/null":
                path = ""
        elif line.startswith("@@") and path:
            m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", line)
            if m:
                start, n = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
                if n:
                    out.setdefault(path, set()).update(range(start, start + n))
    return out


# ---------------------------------------------------------------- the rules a tool reads
class Rules:
    """One integration's rules, resolved for a context: ``level(name)`` for a level rule; ``judge(name, measured)`` for a
    number's (what that measure is: a failure, a warning, or met), with ``value(name)`` and ``value_level(name)`` its
    outermost bar; ``targets(name)`` for targets; and its settings — ``value(name)`` a window, ``on(name)`` a toggle,
    ``text(name)``, ``items(name)``. ``skipped(name)`` when the mode leaves a rule out; ``held``: the rules that are set."""

    def __init__(self, id_: str, sch: Schema, settings: dict[str, Any], ctx: Context, cap: str = "", held: dict[str, dict] | None = None,
                 gate: str = "", on_github: bool = False, guest: bool = False):
        """An integration's rules (``held``: each rule as its gate says it) and settings, in the context ``ctx``: capped
        at ``cap``, only GitHub's where GitHub runs it. ``guest``: guest mode's (defaults mode: a project with neither
        callboard.toml nor callboard.local.toml), where a check tool that can't run is a notice and no tests to run a
        warning, never a failure."""
        self.id, self.schema, self.ctx, self.cap, self.gate = id_, sch, ctx, cap, gate
        self.guest = guest
        self.on_github = on_github          # (its gate's table says github = true)
        self.any_held = bool(held)          # (whether the gate sets any rule at all, on GitHub or not)
        self._v = settings
        self._r: dict[str, dict] = {}
        for name, rule in (held or {}).items():
            if ctx.github:   # (on GitHub: what of it is ticked for GitHub, and nothing else)
                rule = dict(rule)
                if "bars" in rule:
                    rule["bars"] = {k: n for k, n in rule["bars"].items() if k in rule["github"]}
                    if not rule["bars"]:
                        continue
                elif rule["level"] not in rule["github"]:
                    continue
            self._r[name] = rule
        self.skipped_rules: list[str] = [n for n, s in sch.settings.items() if s.full_only and ctx.diff and (n in self._r or n in self._v)]
        self.held: list[str] = [n for n in self._r if n not in self.skipped_rules]

    def _capped(self, level: str) -> str:
        if self.cap and LEVELS.index(level) < LEVELS.index(self.cap):
            return self.cap
        return level

    def skipped(self, name: str) -> bool:
        """Set, but not in this mode (a full-codebase rule in diff mode): the tool says so, never passes it quietly."""
        return name in self.skipped_rules

    def settings(self) -> dict[str, Any]:
        """Its settings as the file says them (never a rule): what its tool is run with."""
        return dict(self._v)

    def raw(self, name: str) -> Any:
        """A setting or rule as the file says it, None where it doesn't."""
        return self._r.get(name) if name in self._r else self._v.get(name)

    def github(self, name: str) -> list[str]:
        """The levels of that rule that hold on GitHub too (as the file says them, before any cap)."""
        return sorted(self._r.get(name, {}).get("github", ()), key=LEVELS.index)

    def level(self, name: str) -> str:
        """A level rule: fail, warn or info; off when the gate doesn't set it, or the mode skips it."""
        self._setting(name, "level")
        rule = self._r.get(name)
        if rule is None or self.skipped(name):
            return "off"
        return self._capped(rule["level"])

    def bars(self, name: str) -> dict[str, float]:
        """A number rule's bars, by what missing each is: {"fail": 90, "warn": 95}; {} when off. A cap moves a bar down
        to its level (a beta's: both warnings — the outermost one stands)."""
        s = self._setting(name, "threshold", "count")
        rule = self._r.get(name)
        if rule is None or self.skipped(name):
            return {}
        out: dict[str, float] = {}
        outer = max if s.kind == "threshold" else min
        for level, n in rule["bars"].items():
            level = self._capped(level)
            out[level] = outer(out[level], n) if level in out else n
        return out

    def judge(self, name: str, measured: float) -> str:
        """What that measure is by the rule: the worst level whose bar it misses (a threshold: under it; a count: over
        it), "off" when it meets them all or the rule isn't set."""
        s = self._setting(name, "threshold", "count")
        missed = [level for level, n in self.bars(name).items() if (measured < n if s.kind == "threshold" else measured > n)]
        return worst(missed)

    def value(self, name: str) -> float | None:
        """A window: its number. A threshold or a count: its outermost bar (the first one a measure misses). None when
        it's off (not set, or skipped in this mode)."""
        s = self._setting(name, "threshold", "window", "count")
        if s.kind == "window":
            v = self._v.get(name)
            if v is None or v is False or self.skipped(name):
                return None
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise ConfigError(f"[{self.id}] {name} = {v!r}: a number is wanted")
            return v
        bars = self.bars(name)
        if not bars:
            return None
        return (max if s.kind == "threshold" else min)(bars.values())

    def value_level(self, name: str) -> str:
        """What missing a number rule's outermost bar is ("off" when it isn't set): with one bar, what missing it is.
        A rule with two (a failure's and a warning's) is judged with ``judge``."""
        bars = self.bars(name)
        v = self.value(name) if bars else None
        return next((level for level, n in bars.items() if n == v), "off")

    def on(self, name: str, root: str = "") -> bool:
        """A toggle: as the file sets it, else its schema's ``on`` (off for most; a tool a check always ran, on), or for a
        language's part, whether the project (``root``, else the one being checked) has that language."""
        s = self._setting(name, "toggle")
        v = self._v.get(name)
        if v is not None and not isinstance(v, bool):
            raise ConfigError(f"[{self.id}] {name} = {v!r}: true or false")
        return (toggle_default(s, root) if v is None else v) and not self.skipped(name)

    def text(self, name: str) -> str:
        """A text setting: as the file says it, "" when it doesn't."""
        self._setting(name, "text")
        v = self._v.get(name)
        return "" if v is None else str(v)

    def items(self, name: str) -> list[str]:
        """A list setting: its strings, [] when off."""
        self._setting(name, "list")
        v = self._v.get(name)
        if v is None or self.skipped(name):
            return []
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            raise ConfigError(f"[{self.id}] {name}: a list of strings is wanted")
        return list(v)

    def targets(self, name: str) -> dict[str, float]:
        """Targets: {language or group: percentage}, "*" the rest; {} when off."""
        self._setting(name, "targets")
        rule = self._r.get(name)
        if rule is None or self.skipped(name):
            return {}
        return dict(rule["targets"])

    def target_for(self, name: str, language: str, groups: dict[str, list[str]] | None = None) -> float | None:
        """That language's target: its own, else its group's, else "*"'s; None when none applies."""
        t = self.targets(name)
        if language in t:
            return t[language]
        for g, members in (groups or {}).items():
            if language in members and g in t:
                return t[g]
        return t.get("*")

    def targets_level(self, name: str) -> str:
        """The level missing a targets rule's target is (fail, warn, info), off when the gate doesn't set it or the mode
        skips it."""
        self._setting(name, "targets")
        rule = self._r.get(name)
        if rule is None or self.skipped(name):
            return "off"
        return self._capped(rule["level"])

    def _setting(self, name: str, *kinds: str) -> Setting:
        s = self.schema.settings.get(name)
        if s is None:
            raise KeyError(f"{self.id}: no setting {name!r} in the {self.schema.kind} schema")
        if s.kind not in kinds:
            raise TypeError(f"{self.id}.{name} is a {s.kind}, not {' or '.join(kinds)}")
        return s

    def said(self) -> list[str]:
        """Each rule and setting as it stands, for ``callboard config show`` and the UI: "fresh_days: 14 days",
        "warnings: fail", "changed: fail under 90%, warn under 95%"."""
        out = []
        for name, s in self.schema.settings.items():
            unit = s.unit if s.unit == "%" else (" " + s.unit if s.unit else "")
            if self.skipped(name):
                out.append(f"{name}: skipped in {self.ctx.mode} mode")
            elif s.kind == "level":
                out.append(f"{name}: {self.level(name)}")
            elif s.kind in ("threshold", "count"):
                bars = self.bars(name)
                word = "under" if s.kind == "threshold" else "over"
                out.append(f"{name}: off" if not bars else f"{name}: " + ", ".join(f"{lv} {word} {n:g}{unit}" for lv, n in sorted(bars.items(), key=lambda b: LEVELS.index(b[0]))))
            elif s.kind == "window":
                v = self.value(name)
                out.append(f"{name}: off" if v is None else f"{name}: {v:g}{unit}")
            elif s.kind == "toggle":
                out.append(f"{name}: {'on' if self.on(name) else 'off'}")
            elif s.kind == "list":
                try:
                    out.append(f"{name}: " + (", ".join(self.items(name)) or "off"))
                except ConfigError:   # (a tool's setting saved as the wrong kind: left out of its run, and said so there)
                    out.append(f"{name}: not a list, left out")
            elif s.kind == "targets":
                t = self.targets(name)
                out.append(f"{name}: off" if not t else f"{name}: " + ", ".join(f"{k} {v:g}%" for k, v in t.items()) + f" ({self.targets_level(name)})")
            else:
                out.append(f"{name}: {self.text(name) or 'off'}")
        return out
def rules(id_: str, ctx: Context | None = None, cfg: Config | None = None) -> Rules:
    """That integration's rules in the current context: what every tool calls."""
    cfg = cfg or Config(find_file())
    return cfg.rules(id_, ctx or context(cfg=cfg))


def worst(levels: list[str]) -> str:
    """The worst of those levels ("off" of none)."""
    return min(levels, key=LEVELS.index) if levels else "off"


# Guest mode (a project with neither callboard.toml nor callboard.local.toml): a check that can't run here is a notice,
# never a failure — nothing of the project's asks for it. What only this computer can install (no fetch of callboard's
# puts it there), as a "why not" names it: the command, and its package where that's another name.
NEEDS_INSTALL = {"node": "node", "npx": "node", "npm": "node", "go": "go"}


def fix_for(why: str) -> str:
    """How to fix a check that couldn't run here, from why it couldn't: a command only this computer can install (Node,
    Go…) said with its install line, else fetching the tool again (a run of the checks does, as callboard setup does)."""
    m = re.search(r"needs (\w+)", why)
    cmd = m.group(1).lower() if m else ""
    if cmd in NEEDS_INSTALL:
        return f"install {cmd} on this computer (macOS: brew install {NEEDS_INSTALL[cmd]}), then run the checks again"
    return "check this computer can reach the internet, then run the checks again (the tool is fetched at its pin)"


def exit_code(levels: list[str], broken: bool = False) -> int:
    """A check's exit code from the levels of what it found: BROKEN when it couldn't run, else FAIL, WARN, INFO or PASS."""
    if broken:
        return BROKEN
    return RC_OF[worst([lv for lv in levels if lv != "off"])]


def state_of(rc: int) -> str:
    """The board's word for a check's exit code: pass, fail, info, warn or notrun."""
    return {PASS: "pass", FAIL: "fail", BROKEN: "fail", INFO: "info", WARN: "warn", NOTRUN: "notrun"}.get(rc, "fail")


# ---------------------------------------------------------------- the focus, and every gate's view of one run
# A run by hand has a focus: the gate its board is coloured by. The development gate while there's work under way, a
# checkpoint once there's nothing uncommitted (the next thing done with the code is that gate's), the release's in a
# freeze or a preview. Whatever the focus, the same run says how every other gate holds what it found (``lights``): a
# check measures once, and the rules judge what it measured as each gate would.
def dirty(root: str) -> bool:
    """Whether that checkout has uncommitted changes (a file changed, staged or new)."""
    return bool(git(["status", "--porcelain"], root))


def focus(cfg: Config, asked: str = "", code: str = "local") -> tuple[str, str]:
    """A run by hand's focus, and why: the one asked for (``asked``: --focus), else the one pinned ([gates] focus, this
    computer's), else worked out (auto) — the release gate for a version tag's code or a branch in a freeze or a preview,
    the development gate while the folder has uncommitted changes, else the first checkpoint the project has (push,
    then merge, then release); the development gate where it has none. A checkpoint is only a focus where something of
    callboard.toml's runs at it (a project set up here only has none)."""
    shared = not (cfg.local_only or cfg.defaults)

    def has(gate: str) -> bool:
        return shared and any(gate in i["gates"] and not i["local"] for i in cfg.integrations())

    asked = "" if asked == "auto" else asked
    for want, why in ((asked, "--focus"), ("" if asked else cfg.pinned(), "pinned")):
        if not want:
            continue
        if want not in TABLES:
            raise ConfigError(f"{want!r} isn't a focus ({', '.join(TABLES)}, or auto)")
        if want != DEV and not has(want):
            raise ConfigError(f"focus {want}: nothing in {FILE} runs at the {want} gate" if shared else
                              f"focus {want}: this project has no {FILE}, so no {want} gate (the development gate is its only focus)")
        return want, why
    ctx = context(code=code or "local", cfg=cfg, env={})
    kind = cfg.tag_phase(ctx.tag)[0] if ctx.tag else ""
    if (code in ("release", "beta") and kind) or kind in ("freeze", "preview"):
        gate = PHASE_RULES.get(kind, ("release", ""))[0]
        if has(gate):
            return gate, f"auto: {kind} {ctx.tag}"
    if code in ("", "local") and git(["rev-parse", "--is-inside-work-tree"], cfg.root) != "true":
        return DEV, "auto: not a git checkout"   # (nothing to push, merge or tag: the folder as it is)
    if code in ("", "local") and dirty(cfg.root):
        return DEV, "auto: uncommitted changes"
    for gate in GATES:
        if has(gate):
            return gate, "auto: nothing uncommitted" if code in ("", "local") else f"auto: {code}'s code"
    return DEV, "auto: no gate here"


def focused(cfg: Config, asked: str = "", code: str = "local", diff: bool | None = None) -> Context:
    """The context of a run by hand with its focus worked out (``focus``): the development gate's — by hand, as ever —
    or the checkpoint's own, exactly as ``callboard gate <name>`` holds the code (callboard.toml alone, its diff mode,
    its base), so the board's colours are that gate's verdict."""
    gate, why = focus(cfg, asked, code)
    if gate == DEV:
        ctx = context(code=code, diff=diff, cfg=cfg, env={})
    else:
        ctx = context(code=code, gate=gate, cfg=Config(cfg.path, local=False), env={})
    ctx.focus, ctx.why = gate, why
    return ctx


_VIEWS: dict[tuple[str, str, str], dict] = {}
_CONTEXTS: dict[tuple[str, str, str], Context] = {}   # (each gate's context of this code: asked of git once a process)


def views(id_: str, env: dict | None = None) -> dict[str, Rules | None]:
    """That integration's rules as each gate holds this code, for a run by hand: {"dev", "push", "merge", "release"},
    None where it isn't that gate's. The development gate's are the run by hand's (this computer's file and my standard
    laid over the project's); a checkpoint's are worked out exactly as its own run would (``callboard gate <name>``:
    callboard.toml alone, the gate's branch, tag, mode and base), so what's judged with them is that gate's verdict."""
    e = os.environ if env is None else env
    code = e.get("CALLBOARD_CODE") or "local"
    path = find_file(local=True)
    key = (path, id_, code)
    if key in _VIEWS:
        return _VIEWS[key]
    if not path:
        raise ConfigError(f"no {FILE} here or above")
    plain: dict = {}   # (each gate's context from git, as its own run works it out: nothing of this run's)
    hand = Config(path, local=True)
    out: dict[str, Rules | None] = dict.fromkeys(TABLES)

    def at(gate: str, cfg: Config) -> Context:
        if (path, code, gate) not in _CONTEXTS:
            _CONTEXTS[(path, code, gate)] = context(code=code, gate=gate, cfg=cfg, env=plain)
        return _CONTEXTS[(path, code, gate)]
    ctx = at("", hand)
    if any(i["id"] == id_ for i in hand.integrations()) and hand.runs(id_, ctx):
        out[DEV] = hand.rules(id_, ctx)
    if not (hand.local_only or hand.defaults):
        shared = Config(hand.path, local=False)
        on = {i["id"] for i in shared.integrations()}
        for gate in GATES:
            ctx = at(gate, shared)
            if id_ in on and shared.runs(id_, ctx):
                out[gate] = shared.rules(id_, ctx)
    _VIEWS[key] = out
    return out


def not_at(id_: str, env: dict | None = None) -> list[str]:
    """The gates that integration isn't one of, on this code (``views``): what the board knows of a check's lights
    before it has run, and of one that never says the rest. [] outside a project."""
    try:
        return [g for g, r in views(id_, env).items() if r is None]
    except (ConfigError, OSError):
        return []


LIGHTS = ("pass", "warn", "fail", "info", "notrun", "-", "?")   # (a gate's light: its verdict; "-" not that gate's; "?" not known)


def lights(id_: str, judge, own: tuple[str, int] | None = None, why: dict[str, str] | None = None) -> dict[str, str]:
    """How every gate holds what a check measured: {gate: "pass" | "warn" | "fail" | "info" | "notrun" | "-" | "?"}.
    ``judge(rules)``: the check's own verdict on what it measured, as an exit code (``exit_code``), by those rules —
    the one function its own exit code comes from too, so a light and its gate's own run can't disagree on the same
    code. ``own``: the gate this run is (its focus) and its exit code, said as they are. "-": the integration isn't
    that gate's; "?": the verdict couldn't be worked out. {} outside a project."""
    try:
        seen = views(id_)
    except ConfigError:
        return {}
    out: dict[str, str] = {}
    for gate, r in seen.items():
        if r is None:
            out[gate] = "-"
            continue
        try:
            out[gate] = state_of(int(judge(r)))
        except Exception as e:   # noqa: BLE001 — a light that can't be worked out is said as that, never guessed, and never the check's failure
            out[gate] = "?"
            if why is not None:   # (why not, for whoever looks: the UI's dot says it)
                why[gate] = str(e) or type(e).__name__
    if own and own[0] in out and out[own[0]] != "-":
        out[own[0]] = state_of(own[1])
    return out


def lit(id_: str, judge, rc: int, rules: Rules | None = None, stream=None) -> dict[str, str]:
    """A check's lights worked out (``lights``) and sent to the board (callboard/progress.py's lights: the record keeps
    them, the board and the UI show them). ``rc``: the check's own exit code, and ``rules`` the ones it ran by — its
    light at the gate this run is. Nothing where there's no board to tell. What every check calls, once it has its result."""
    from callboard import progress
    if not progress.feeding() or not id_:
        return {}
    gate = ""
    if rules is not None:
        gate = rules.ctx.gate or (DEV if not rules.ctx.rules or rules.ctx.rules == DEV else "")
    why: dict[str, str] = {}
    got = lights(id_, judge, (gate, rc) if gate else None, why)
    if got:
        progress.lights(got, stream, {g: w for g, w in why.items() if got.get(g) == "?"})
    return got


# ---------------------------------------------------------------- writing the file (the UI's save)
def dumps(data: dict) -> str:
    """The file as TOML (the UI's save: the whole file written again, comments not kept). A table for each top-level
    table, each entry of [integrations] and [gates], and under an integration's rules each gate's table and each branch
    a merge goes into; everything else inline ({fail = 90, warn = 95}, {"*" = 100})."""
    lines: list[str] = []
    grouped = ("integrations", "gates")

    def key(k: str) -> str:
        return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else json.dumps(k)

    def value(v: Any) -> str:
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, (int, float)):
            return repr(v)
        if isinstance(v, str):
            return json.dumps(v, ensure_ascii=False)
        if isinstance(v, list):
            return "[" + ", ".join(value(x) for x in v) + "]"
        if isinstance(v, dict):
            return "{" + ", ".join(f"{key(k)} = {value(x)}" for k, x in v.items()) + "}"
        raise TypeError(f"{v!r} can't be written to TOML")

    def is_table(path: list[str], k: str, v: Any) -> bool:
        if not isinstance(v, dict):
            return False
        if not path:
            return True
        if path[0] in grouped:
            return len(path) == 1
        if path[0] == "tour":   # ([tour.remotes.<name>]: each remote a Tour names, callboard/tour.py)
            return (len(path) == 1 and k == "remotes") or (len(path) == 2 and path[1] == "remotes")
        if path[0] in ("tags", "branches", "config", "github"):
            return False
        if path[0] == "templates":   # ([templates.<name>], its .checks and .leave_out: callboard/templates.py's opt-outs)
            return len(path) == 1 or (len(path) == 2 and k in ("checks", "leave_out"))
        # an integration's rules: its gates' tables, and under a gate's each branch a merge goes into
        return (len(path) == 1 and k in TABLES) or (len(path) == 2 and k == "into") or (len(path) == 3 and path[2] == "into")

    def table(path: list[str], d: dict):
        plain = {k: v for k, v in d.items() if not is_table(path, k, v)}
        subs = {k: v for k, v in d.items() if is_table(path, k, v)}
        if path and (plain or not subs):
            lines.append(("" if not lines else "\n") + "[" + ".".join(key(p) for p in path) + "]")
        for k, v in plain.items():
            lines.append(f"{key(k)} = {value(v)}")
        for k, v in subs.items():
            table([*path, k], v)

    table([], data)
    return "\n".join(lines) + "\n"


def save(cfg: Config, data: dict) -> str:
    """Writes the file whole, checked first (Config(data).check()); returns the diff the UI shows."""
    if cfg.read_only:
        raise ConfigError(f"{cfg.path} is read only ([config] read_only): change the file itself")
    Config(cfg.path, data).check()   # (the file alone: what a gate reads has to stand without the local file)
    text = dumps(data)
    with open(cfg.path + ".tmp", "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(cfg.path + ".tmp", cfg.path)
    return text


def save_local(cfg: Config, data: dict) -> tuple[str, str]:
    """This computer's callboard.local.toml written whole (beside callboard.toml; made where there isn't one), checked
    first: laid over the project's it has to stand, and nothing of it may be left out (it may only add to the project's
    and make it stricter: ``stricter``). The path and the text."""
    if cfg.local_only:
        return cfg.path, save(cfg, data)
    notes = stricter(cfg.own, data)[1]
    if notes:
        raise ConfigError(notes[0])
    path = cfg.local_path or os.path.join(os.path.dirname(cfg.path), LOCAL)
    Config(cfg.path, stricter(cfg.own, data)[0]).check()
    text = dumps(data)
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(path + ".tmp", path)
    return path, text


def _check(self: Config) -> list[str]:
    """What's wrong with the file against the schemas: every integration's settings and every gate's rules (each branch
    a merge goes into among them), the branches, the gates. Raises ConfigError on the first."""
    for i in self.integrations(all_=True):
        own = self.table(i["id"])
        for k, v in own.items():
            if k in TABLES and isinstance(v, dict):
                for sub in v:
                    if sub == "into" and k != "merge":
                        raise ConfigError(f"[{i['id']}.{k}.into]: only a merge has a branch it goes into")
                if k == DEV and "github" in v:
                    raise ConfigError(f"[{i['id']}.{DEV}] github: the development gate is never GitHub's (it runs by hand, on this computer)")
        for gate in ["", *self.gates_of(i["id"])]:
            for into in ["", *(self.table(i["id"], gate, "into") if gate else {})]:
                for diff in (False, True):
                    r = self.rules(i["id"], Context(rules=gate, into=into, diff=diff))
                    r.said()
                    for name in r.held:   # (every bar a number: said() reads them; and a count's or a threshold's levels in order)
                        r.github(name)
    for k, v in self.table("branches").items():
        if k not in ("release", "development") or not isinstance(v, str) or not v:
            raise ConfigError(f"[branches] {k}: release = \"<branch>\" (where releases are cut) and development = \"<branch>\" (where the work is merged)")
    self.pinned()   # ([gates] focus: a gate's name, or auto)
    for gate, spec in self.table("gates").items():
        if gate == "focus":
            continue
        if gate not in GATES:
            raise ConfigError(f"[gates.{gate}]: not a gate ({', '.join(GATES)})")
        if not isinstance(spec, dict) or set(spec) - {"diff", "base"}:
            raise ConfigError(f"[gates.{gate}]: diff (true: only what changed) and base (what its diff is against); which rules hold on GitHub is each integration's ([<id>.{gate}] github)")
        if not isinstance(spec.get("diff", True), bool) or not isinstance(spec.get("base", ""), str):
            raise ConfigError(f"[gates.{gate}]: diff is true or false, base a git ref")
    for k, v in self.table("github").items():
        if k != "enabled" or not isinstance(v, bool):
            raise ConfigError("[github]: enabled = true or false (whether GitHub runs the gates)")
    ids = {i["id"] for i in self.integrations(all_=True)}
    for i in self.integrations(all_=True):
        for a in i["after"] + i["stop_with"]:
            if a not in ids and a != "sync":
                raise ConfigError(f"[integrations.{i['id']}] after = {a!r}: no such integration")
    if self.table("tour"):
        tour_check(self.table("tour"))
    if "templates" in self.data:   # (the shared tests the project leaves out, each with the reason: callboard/templates.py)
        from callboard import templates
        try:
            templates.check_table(self.data["templates"])
        except ValueError as e:
            raise ConfigError(str(e)) from None
    known = {*OWN_TABLES, "integrations", *ids}
    for k in self.data:
        if k not in known:
            raise ConfigError(f"[{k}]: not a table of {FILE} (an integration's rules go under its id in [integrations])")
    return []




# ---------------------------------------------------------------- a file from before the gates held the rules
def legacy(data: dict) -> bool:
    """Whether that's a file as callboard had it when a branch's role chose the rules: it has roles or phases, a branch
    with a role, a gate with a GitHub setting, or an integration's rules outside any gate."""
    if "roles" in data or "phases" in data:
        return True
    if any(isinstance(v, dict) for v in (data.get("branches") or {}).values()):
        return True
    return any(isinstance(v, dict) and "github" in v for v in (data.get("gates") or {}).values())


def migrate(old: dict) -> tuple[dict, list[str]]:
    """That file as it is now, and what to know about the move (lines to say). Each integration's rules, read as the old
    file had them for a role, become its gates': push and merge the development role's (in the gate's mode), a merge
    into the release branch what the release role's differed by, release the release role's. Its settings (windows,
    toggles, texts, lists) stay its own. A gate GitHub ran has its rules ticked for GitHub."""
    said: list[str] = []
    roles = old.get("roles") or {}
    names = {"development", "release", "release-line", "hotfix", "feature", "preview", "freeze", "alpha", *roles}

    def chain(role: str) -> list[str]:
        out: list[str] = []
        while role and role not in out:
            out.insert(0, role)
            role = str((roles.get(role) or {}).get("inherits") or "")
        return out

    def read(id_: str, role: str, diff: bool) -> dict:
        own = old.get(id_) or {}
        got: dict = {}
        tables = [own, own.get("diff") if diff else None]
        for r in chain(role):
            tables += [own.get(r), (own.get(r) or {}).get("diff") if diff else None]
        for t in tables:
            got.update({k: v for k, v in (t or {}).items() if k not in names and k != "diff"})
        return got

    old_branches = old.get("branches") or {}
    by_role: dict[str, list[str]] = {}
    for name, spec in old_branches.items():
        if isinstance(spec, dict) and "*" not in name and "?" not in name:
            by_role.setdefault(str(spec.get("role") or ""), []).append(name)
    pick = lambda found: next((b for b in ("main", "master", "dev", "develop") if b in found), found[0]) if found else ""   # noqa: E731
    rel, dev = pick(by_role.get("release", [])), pick(by_role.get("development", []))
    new: dict = {"config": {**(old.get("config") or {}), "version": 2}}
    if rel or dev:
        new["branches"] = {"release": rel or dev, **({"development": dev} if rel and dev else {})}
    for k in ("tags", "tour"):
        if old.get(k):
            new[k] = old[k]
    new["github"] = {"enabled": bool((old.get("github") or {}).get("enabled"))}
    old_gates = old.get("gates") or {}
    mode = {g: bool((old_gates.get(g) or {}).get("diff", GATE_DIFF[g])) for g in GATES}
    gates = {g: {**({"diff": mode[g]} if mode[g] != GATE_DIFF[g] else {}), **({"base": old_gates[g]["base"]} if (old_gates.get(g) or {}).get("base") else {})} for g in GATES}
    if any(gates.values()):
        new["gates"] = {g: spec for g, spec in gates.items() if spec}
    on_github = {g: (old_gates.get(g) or {}).get("github", False) for g in GATES}
    if "warn" in on_github.values():
        said.append("a gate GitHub only reported (github = \"warn\") is now shown there as set: make its rules warnings where they shouldn't block")
    new["integrations"] = old.get("integrations") or {}

    def turned(id_: str, sch: Schema, got: dict, diff: bool) -> tuple[dict, dict]:
        """What the old file said for a role and a mode, as (settings, rules) now."""
        default = got.get("level", "warn")
        settings, held = {}, {}
        for k, v in got.items():
            s = sch.settings.get(k)
            if k == "level" or s is None:
                if k != "level":
                    said.append(f"[{id_}] {k}: not a setting of its tool any more, left out")
                continue
            if s.kind not in RULE_KINDS:
                settings[k] = v
            elif v is None or v is False or v == "off" or (s.full_only and diff):
                continue
            elif s.kind == "level":
                held[k] = v
            elif s.kind == "targets":
                t = dict(v) if isinstance(v, dict) else {"*": v}
                held[k] = t if t.get("level", default) == "fail" and "level" not in t else {**t, "level": t.get("level", default)}
            else:
                n, level = (v.get("value"), v.get("level", default)) if isinstance(v, dict) else (v, default)
                if n is not None and level != "off":
                    held[k] = {level: n}
        return settings, held

    for id_, spec in (old.get("integrations") or {}).items():
        try:
            sch = schema(str(spec.get("kind") or id_))
        except ConfigError as e:
            said.append(f"[{id_}]: {e} — its rules were left as they were")
            new[id_] = old.get(id_) or {}
            continue
        base, _ = turned(id_, sch, read(id_, "development", False), False)
        table: dict = dict(base)
        per_gate = {"push": ("development", mode["push"]), "merge": ("development", mode["merge"]), "release": ("release", mode["release"])}
        found: dict[str, tuple[dict, dict]] = {g: turned(id_, sch, read(id_, role, diff), diff) for g, (role, diff) in per_gate.items()}
        none_anywhere = not any(held for _s, held in found.values())
        for g in GATES:
            settings, held = found[g]
            if not held and not none_anywhere:
                continue   # (nothing of it was held there: it isn't that gate's)
            t = {**({"github": True} if on_github[g] else {}), **{k: v for k, v in settings.items() if base.get(k) != v}, **held}
            if g == "merge" and rel and dev and rel != dev:   # (a pull request into the release branch was held to the release's rules)
                s2, h2 = turned(id_, sch, read(id_, "release", mode["merge"]), mode["merge"])
                over = {**{k: v for k, v in s2.items() if settings.get(k) != v}, **{k: v for k, v in h2.items() if held.get(k) != v},
                        **{k: "off" for k in held if k not in h2}}
                if over:
                    t["into"] = {rel: over}
            table[g] = t
        new[id_] = table
    for k in old:
        if k not in new and k not in ("roles", "phases", "gates", "branches", "github"):
            new[k] = old[k]
            said.append(f"[{k}]: not an integration's, left as it was")
    if roles:
        said.append("the roles are gone: push and merge hold what development did, release what the release role did"
                    + (f", and a pull request into {rel} what differed for it" if rel and dev and rel != dev else ""))
    return new, said


# ---------------------------------------------------------------- the command line
def main(argv: list[str] | None = None) -> int:
    """``callboard config <command>``: env, integrations, show, check or migrate, as the module's docstring says them.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print((__doc__ or "").split("\n\n")[1])
        return 0
    cmd, rest = args[0], args[1:]
    opts: dict[str, str] = {"code": "", "gate": "", "branch": "", "diff": "", "repo": "", "write": "", "focus": "", "pin": "", "to": "", "names": ""}
    while rest:
        a = rest.pop(0)
        if a == "--diff":
            opts["diff"] = "1"
        elif a == "--write":
            opts["write"] = "1"
        elif a in ("--code", "--gate", "--branch", "--repo", "--focus", "--to") and rest:
            opts[a[2:]] = rest.pop(0)
        elif a == "--names" and cmd == "tour":
            opts["names"] = "1"
        elif cmd == "focus" and not a.startswith("-") and not opts["pin"]:
            opts["pin"] = a
        else:
            print(f"policy.py: unknown option {a}", file=sys.stderr)
            return 2
    if cmd == "init":   # (callboard init: callboard/install.py, which finds what the project has)
        print("callboard config init is callboard init now (callboard init --local: this computer's alone)", file=sys.stderr)
        return 2
    try:
        if cmd == "migrate":
            path = find_file(opts["repo"] or None)
            if not path:
                raise ConfigError(f"no {FILE} here or above")
            old = _load(path)
            if not legacy(old):
                print(f"{path}: nothing to move (the gates hold its rules already)")
                return 0
            new, notes = migrate(old)
            Config(path, new, local=False).check()
            text = dumps(new)
            if opts["write"]:
                shutil.copyfile(path, path + ".before-gates")
                with open(path + ".tmp", "w", encoding="utf-8") as fh:
                    fh.write(text)
                os.replace(path + ".tmp", path)
                print(f"{path}: written as it is now (the file it was: {os.path.basename(path)}.before-gates)")
            else:
                print(text)
            for n in notes:
                print(f"note: {n}", file=sys.stderr)
            if not opts["write"]:
                print(f"(nothing written: callboard config migrate --write saves this as {path})", file=sys.stderr)
            return 0
        cfg = Config(find_file(opts["repo"] or None))
        if cmd in ("check", "show", "notes"):
            for n in cfg.notes:
                print(f"{LOCAL}: {n}", file=sys.stderr if cmd != "notes" else sys.stdout)
            if cmd == "notes":
                return 0
        if cmd == "check":
            cfg.check()
            if cfg.local_path:
                Config(cfg.path, local=False).check()   # (callboard.toml alone, as a gate reads it)
            print(f"{cfg.path}: ok" + (f" (with {cfg.local_path})" if cfg.local_path else ""))
            return 0
        if cmd == "focus":
            if opts["pin"]:   # (pinned for this checkout, in this computer's file: auto takes the pin out)
                if opts["pin"] not in (*TABLES, "auto"):
                    raise ConfigError(f"{opts['pin']!r} isn't a focus ({', '.join(TABLES)}, or auto)")
                if opts["pin"] != "auto":
                    focus(cfg, opts["pin"], opts["code"] or "local")   # (a gate the project has, or said why not)
                mine = json.loads(json.dumps(cfg.own if cfg.local_only else cfg.local))
                gates = dict(mine.get("gates") or {})
                gates.pop("focus", None)
                if opts["pin"] != "auto":
                    gates["focus"] = opts["pin"]
                if gates:
                    mine["gates"] = gates
                else:
                    mine.pop("gates", None)
                if cfg.defaults:
                    raise ConfigError("this project isn't set up (callboard init, or callboard init --local): there's no file to pin a focus in")
                where, _text = save_local(cfg, mine)
                if not cfg.local_only:
                    from callboard import install
                    install.exclude(cfg.root, True)   # (this computer's file: git never sees it)
                cfg = Config(find_file(opts["repo"] or None))
                print(f"{where}: " + (f"focus pinned to {opts['pin']}" if opts["pin"] != "auto" else "focus is auto again"))
            gate, why = focus(cfg, opts["focus"], opts["code"] or "local")
            print(f"{gate} ({why})")
            return 0
        if opts["focus"] and not opts["gate"]:   # (a run by hand: its focus worked out, and the context that gate's)
            ctx = focused(cfg, opts["focus"], opts["code"] or "local", True if opts["diff"] else None)
        else:
            ctx = context(code=opts["code"], gate=opts["gate"], branch=opts["branch"], diff=True if opts["diff"] else None, cfg=cfg)
        if cmd == "env":
            for k, v in ctx.env().items():
                print(f"{k}={v}")
            print(f"CALLBOARD_HEAD={ctx.head()}")
            print(f"CALLBOARD_COMMIT_REF={ctx.commit}")
            return 0
        if cmd == "tour":   # (bin/callboard: the Tour as its formula resolves it, as its own settings, KEY=value lines)
            tour = _tour()
            before = tour.legacy_env()   # (what the KEY=value files gave: bin/callboard read them)
            if not tour.set_up(cfg.table("tour"), before):
                return 0   # (no Tour: nothing said, and the checks run alone)
            try:
                # (--to: which of its remotes, callboard push --to nas2; --names: the remotes --to names, a line each,
                # for a push to several — bin/callboard runs itself for each)
                names = tour.targets(cfg.table("tour"), opts["to"])
                if opts["names"]:
                    print("\n".join(names))
                    return 0
                if len(names) != 1:
                    raise ConfigError(f"--to {opts['to']}: one remote at a time here")
                print("\n".join(tour.shell_lines(tour.resolve(cfg.table("tour"), cfg.root, before, names[0]))))
            except ValueError as e:
                raise ConfigError(str(e)) from None
            return 0
        if cmd == "integrations":
            for i in cfg.integrations():
                print("\t".join([i["id"], i["title"], i["letter"], i["kind"], ",".join(i["after"]), i["cmd"]]))
            return 0
        if cmd == "show":
            print(f"{ctx.head()} · {ctx.mode} mode" + (f" · {ctx.gate} gate (against {ctx.base})" if ctx.gate else " · by hand: each integration's nearest gate")
                  + (f" · nothing above {ctx.cap}" if ctx.cap else "") + (" · as GitHub runs it" if ctx.github else ""))
            for i in cfg.integrations(all_=True):
                state = "" if i["enabled"] and i["ready"] else " (hidden: " + ("off" if not i["enabled"] else "not set up") + ")"
                r = cfg.rules(i["id"], ctx)
                at = f" · the {r.gate} gate's rules" if r.gate else " · at no gate"
                if not cfg.runs(i["id"], ctx):
                    at = " · not part of this run"
                print(f"\n[{i['id']}] {i['title']}{state}{at}" + (f" (local: {LOCAL})" if i["local"] else ""))
                for line in r.said():
                    print("  " + line)
            return 0
        if cmd == "json":   # (the UI: the file, the integrations and the context, as one object)
            print(json.dumps({"path": cfg.path, "read_only": cfg.read_only, "data": cfg.own, "local": cfg.local, "local_path": cfg.local_path, "context": ctx.__dict__,
                              "integrations": cfg.integrations(all_=True), "gates": list(GATES),
                              "schemas": {k: {"title": schema(k).title, "doc": schema(k).doc, "settings": {n: s.__dict__ for n, s in schema(k).settings.items()}}
                                          for k in {i["kind"] for i in cfg.integrations(all_=True)}}}, default=str))
            return 0
    except ConfigError as e:
        print(f"callboard.toml: {e}", file=sys.stderr)
        return 2
    print(f"policy.py: unknown command {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard config", options=("--diff", "--write", "--names", "--code=", "--gate=", "--branch=", "--repo=", "--focus=", "--to="), commands=("env", "integrations", "show", "check", "notes", "tour", "json", "migrate", "init", "focus"))
    sys.exit(main() if _rc is None else _rc)
