#!/usr/bin/env python3
"""The project's callboard.toml, and the one place that decides what every check is held to.

    callboard config env [--code local|master|dev|release|beta] [--gate push|merge|release] [--branch b] [--diff]
                                      # what callboard tells each check (KEY=value lines: CALLBOARD_RULES, CALLBOARD_PHASE…)
                                      # --focus auto|dev|stable|release: a run by hand's, its focus worked out
    callboard config focus [auto|dev|stable|release]   # the gate a run by hand is coloured by here, and why; with a
                                      # gate, pinned for this checkout ([gates] focus in callboard.local.toml); auto unpins
    callboard config integrations [--code …]   # the integrations on the board, one a line (id, title, letter, kind…)
    callboard config show [--code …] [--gate …] [--diff]   # every integration's rules as they stand for that code
    callboard config check                                 # the file against each integration's schema

The rules — which level a finding is (fail, warn, info or off), the thresholds, the windows — aren't in any tool's code:
each tool holds only a SCHEMA (what its settings are called, and what kind each is), and reads what the project's
callboard.toml sets for them through ``rules()`` here. A setting the file doesn't set is off. So the CLI, the board, the
UI and GitHub can't disagree: they all ask this module, with the same context.

The gates are where the code is, in the order it meets them: dev, stable and release ([gate.dev], [gate.stable],
[gate.release]). Each says what belongs to it — its branches (names or patterns) and its kinds of tag (release, freeze,
preview, alpha: [tags]'s) — and which of git's events GitHub runs there (push, pull_request, tag). A push and a pull
request are held to the gate of their branch (a pull request's: the one it goes into), a version tag to the gate of its
kind (warn_tags: that gate's rules as warnings only). An integration's rules cascade, dev first: [<id>.dev],
[<id>.stable], [<id>.release], each saying only what it changes ("off" drops a rule there and after), and the
integration is at every gate the project uses from its first table on. ``callboard gate push|merge|release`` is the run
for each of git's events.

The context (``context()``): the run (push, merge, release), and so the gate whose rules hold (``rules``: the gate of the
event's branch or tag; by hand, with no event, the dev gate, or the focus); the branch the code is from (a pull request's:
the one it's going into, ``into``); the version tag and its phase; the mode (full: the whole codebase; diff: only what
changed since the base); and whether it's GitHub running it. callboard works that out and puts it in the environment
(CALLBOARD_RULES, CALLBOARD_PHASE, CALLBOARD_BRANCH, CALLBOARD_TAG, CALLBOARD_DIFF, CALLBOARD_GATE, CALLBOARD_BASE…), or,
run on its own (by hand, or on GitHub), the same is worked out from git here. No tool reads those variables itself.

A check's exit code, from what it found and the levels those are (``exit_code()``): 0 nothing to say (PASS), 1 a fail
(FAIL), 2 it couldn't run (BROKEN), 3 only telling (INFO: grey on the board), 4 a warning (WARN: orange). The board reads
4 as orange and 3 as grey for every integration alike (callboard), the note beside the block's title what the tool sent
with progress.status().

The file's shape (callboard.toml, at the project's root, committed; this computer's callboard.local.toml, never committed,
is laid over it add only (``stricter``: its own integrations, and the project's rules made stricter, never looser) — or
stands alone, in a project set up here only. With neither, callboard runs on the defaults it finds (defaults mode: a file
in this computer's cache, ``defaults_file``). A gate reads callboard.toml alone. callboard/starter.toml is where a
project's file starts):

    [config]              version (2), read_only (the UI may show but not save it), version_file (the code's version:
                          a pre-release tag of another version puts the code in no phase), name and icon (the project as
                          the UI shows it, beside its logo and on its tab: unset, the folder's name and the project's
                          own favicon — callboard/devui.py's project)
    [tags]                the version tag patterns: release, freeze, preview, alpha ({version}, {n})
    [github]              enabled: whether GitHub runs the gates at all
    [gate.<gate>]         dev, stable, release: branches, tags, warn_tags, github (the git events GitHub runs there).
                          No [gate]: the dev gate alone
    [gates]               focus (this computer's pin); [gates.<run>] diff (true: only what changed — a push's and a
                          pull request's are, a tag's isn't), base
    [integrations.<id>]   enabled, title, kind, cmd, after (the sections it waits for: not run unless they pass, and
                          it sits under them), follows (the sections it starts after, however they ended: it reads
                          what they keep, and sits under them too), needs (files it needs), letter,
                          requires (the commands it runs: one not installed here is said, the block not run),
                          branches (names or globs: only for code on those branches; unset, every branch)
    [tour]                the copy to a remote system and its restart, for a project that has one: formula (callboard/tour.py:
                          a TrueNAS app where none is named) and that formula's settings — host, user, port, app,
                          web_port, dest, paths, exclude
    [<id>]                that integration's settings: its windows of days, toggles, texts and lists (never a rule),
    [<id>.<gate>]         its rules at that gate, and its settings there: what it changes of the gate before it's

A rule is a level ("fail", "warn" or "info": ``errors = "fail"``), a number with what missing it is (a threshold or a
count: ``{fail = 90, warn = 95}`` — under 90 a failure, under 95 a warning), or targets (a table: language or group to a
percentage, "*" for the rest, ``level`` what missing one is). Any of them may opt out of git, ``git = false`` in its
table (``{level = "fail", git = false}``, ``{fail = 90, git = false}``): held by hand and on the board, never at a git
event — and a check whose every rule at a gate opts out isn't run at that gate's git events. A setting is a window of
days, a toggle, a text or a list.
"""

from __future__ import annotations

import functools
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable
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
# An integration's place on the board ([integrations.<id>]): every word it may say there. What it's told is its own table's.
SPEC_KEYS = ("enabled", "title", "kind", "cmd", "after", "follows", "stop_with", "needs", "letter", "requires", "branches", "doc", "priority", "min_workers")
OWN_TABLES = ("config", "tags", "github", "gates", "gate", "tour", "templates", "ignored", "catalog")   # (callboard.toml's tables that aren't an integration's rules)
STARTER = os.path.join(home.LIB, "starter.toml")

LEVELS = ("fail", "warn", "info", "off")   # (worst first)
PASS, FAIL, BROKEN, INFO, WARN, NOTRUN = 0, 1, 2, 3, 4, 5   # (NOTRUN: the check couldn't be set up — nothing is known)
RC_OF = {"fail": FAIL, "warn": WARN, "info": INFO, "off": PASS}
KINDS = ("level", "threshold", "window", "count", "toggle", "targets", "text", "list", "table")
RULE_KINDS = ("level", "threshold", "count", "targets")   # (what a gate holds the code to; the rest are settings)
# The runs, one for each of git's events (callboard gate <name>): a push, a pull request, a version tag.
GATES = ("push", "merge", "release")
GATE_DIFF = {"push": True, "merge": True, "release": False}   # (what each looks at, unless [gates.<run>] diff says)
EVENTS = {"push": "push", "pull_request": "merge", "tag": "release"}   # (git's events, as [gate.<name>] github says them, and the run each is)
EVENT_OF = {v: k for k, v in EVENTS.items()}
# The gates, where the code is, in the order it meets them: what an integration's rules are said for ([<id>.dev],
# [<id>.stable], [<id>.release]). Dev is every gate's start: what a run by hand holds the code to, and the one gate this
# computer's callboard.local.toml may give a project's integration.
DEV = "dev"
STABLE = "stable"
STAGES = (DEV, STABLE, "release")
TABLES = STAGES   # (the tables an integration's rules are in)
RESERVED = (*TABLES, "level", "diff", "branches", "focus")   # (a gate table's own words: never a setting's name)
PHASES = ("alpha", "preview", "freeze")   # (a tag's; "release" is a tag too, but its phase is over: the code is shipped)
TAG_KINDS = ("release", "freeze", "preview", "alpha")
# Where each kind of integration's schema is (its tool's SCHEMA): this install's tool (callboard/<tool>.py) — but the
# unit tests', whose runner is the project's own where it has one (tests/run.py).
KIND_FILES = {"tests": "tests/run.py", "previews": "callboard/previews.py", "checks": "callboard/checks.py", "coverage": "callboard/coverage.py", "audit": "callboard/audit.py",
              "i18n": "callboard/i18n.py", "release": "callboard/release.py", "upkeep": "callboard/upkeep.py", "style": "callboard/style.py",
              "shared": "callboard/shared.py", "mystandard": "callboard/standard.py", "websecurity": "callboard/websecurity.py", "haquality": "callboard/haquality.py", "mqtt": "callboard/mqtt.py",
              "guides": "callboard/guides.py"}
def kind_file(kind: str) -> tuple[str, str, str]:
    """Where that kind's schema is: the file, how to say it, and the module it is when it's been imported."""
    path = KIND_FILES[kind]
    base = os.path.basename(path)
    if os.path.isfile(os.path.join(ROOT, path)):
        return os.path.join(ROOT, path), path, ""
    return os.path.join(home.LIB, base), f"callboard/{base}", "callboard." + base[:-3]
GITHUB_ACTIONS = os.environ.get("GITHUB_ACTIONS") == "true"
# The board's own keys (bin/callboard: p pushes, a opens the audits page, r the wardrobe, the style review, i installs what
# the Environment block says is missing: callboard install-missing, g looks at the board as another gate would hold it): no page
# takes them.
RESERVED_KEYS = {"p", "a", "r", "i", "g"}


class ConfigError(Exception):
    """callboard.toml can't be used as it is: what's wrong, and where."""


# ---------------------------------------------------------------- the schema a tool holds
@dataclass(frozen=True)
class Setting:
    """One setting a tool's schema holds: what kind it is (a level, a threshold, a toggle…), what it decides, and how
    the file's word for it is read."""
    kind: str                 # level, threshold, window, count, toggle, targets, text, list or table (a table of its own,
                              # [<id>.<name>]: each key = true, or the words that say why: an own script's, own_settings)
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
    choices: tuple = ()       # a text's named values, a switch beside "Not set" on the page: (value, label, in effect,
                              # why) each — "auto", "Auto", "15 at once", "one and a half per CPU core, 10 cores on this computer"
    typed: str = ""           # a text's own whole number, its place on that switch ("A number"); "" none
    says: str = ""            # that number in effect, its {} the number ("{} at once")
    unset: str = ""           # what holds where no file sets it, in effect ("1 at a time"; why: the doc's "not set: …")
    part: str = ""            # a level rule for one part of a version (major, minor, patch): its gate's row shows, beside its
                              # level, whether that part moves by itself there (callboard/upkeep.py, its move setting)
    detect: str = ""          # a text's or a list's values found in the project, offered to pick on the page: the detector's
                              # name (callboard/detect.py's DETECTORS); what's found and not used is raised there until it's
                              # used or ignored ([ignored]), and a value used that the project no longer has is said
    reads: str = ""           # a rule another kind of integration's check answers (release's translations: i18n's): it
                              # applies only where the project has one of that kind on — a gate's new rules start without
                              # it elsewhere (applies), and the page folds it away there ("don't apply here")
    needs: tuple[str, ...] = ()   # what of the project it works on, any one of these (NEEDS: a part callboard finds here,
                              # "Go", "CSS"…, or a kind of file, "py.typed"): with none of them here it can't be used,
                              # and the page folds it away ("don't apply here", unavailable's why) unless a file sets it
    through: tuple[str, ...] = ()   # the integration's toggles it runs through, any one of them (a standard of pyright's
                              # rules: "pyright"): with all of them off it can't be used, folded away the same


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
            if s.reads and s.reads not in KIND_FILES:
                raise ValueError(f"{self.kind}.{name}: reads = {s.reads!r} isn't a kind of integration ({', '.join(KIND_FILES)})")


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


# ---------------------------------------------------------------- whether a setting can be used here
# What a setting may need of the project (Setting.needs), beyond the parts callboard init finds in it (callboard/
# install.py's evidence: "Python", "Go", "Kotlin", "CSS", "JavaScript", "HTML", "shell", "workflows", "Docker"…, as
# catalog.toml's langs say them): each kind of file by the words the page says it with, and how it's found.
def _has_file(*names: str) -> Callable[[str, list[str]], bool]:
    return lambda root, files: any(os.path.basename(f) in names for f in files)


def is_tsconfig(name: str) -> bool:
    """Whether a file's name is a TypeScript config's: jsconfig.json, tsconfig.json, or one named for what it builds
    (tsconfig.server.json), as callboard/webcheck.py's tsconfig finds them."""
    return name in ("jsconfig.json", "tsconfig.json") or (name.startswith("tsconfig.") and name.endswith(".json"))


NEEDS_FILES: dict[str, Callable[[str, list[str]], bool]] = {
    "pyproject.toml": lambda root, files: "pyproject.toml" in files,
    "a requirements file": lambda root, files: any(f.lower().endswith(".txt") and "requirements" in f.lower() for f in files),
    "a typed package (py.typed)": _has_file("py.typed"),
    "package.json": _has_file("package.json"),
    "a jsconfig.json or tsconfig.json": lambda root, files: any(f.count("/") <= 1 and is_tsconfig(os.path.basename(f)) for f in files),
}
_FOUND_HERE: dict[str, set[str]] = memo.cleared({})   # (emptied at each of the page's reads: callboard/memo.py)


def found_here(root: str = "") -> set[str]:
    """What of NEEDS the project at ``root`` has: the parts callboard init finds in it, and the kinds of file it keeps."""
    root = root or ROOT
    if root not in _FOUND_HERE:
        from callboard import install
        files = install.tracked(root)
        _FOUND_HERE[root] = {x["what"] for got in install.evidence(root).values() for x in got} | {k for k, has in NEEDS_FILES.items() if has(root, files)}
    return _FOUND_HERE[root]


def unavailable(s: Setting, root: str = "", on: Callable[[str], bool] | None = None) -> str:
    """Why a setting can't be used in the project at ``root`` ("": it can): what it works on (``needs``) isn't there, or
    every toggle it runs through (``through``) is off — ``on`` says which are, where it's known (the integration's
    rules). The one test every page and tool asks: the Integrations page folds such a setting away ("doesn't apply
    here"), and callboard/catalog.py says the same of a tool's toggle."""
    if s.needs and not set(s.needs) & found_here(root):
        return f"for {' or '.join(s.needs)}: this project has none, so it would find nothing to check"
    if s.through and on is not None and not any(on(t) for t in s.through):
        return f"runs through {' or '.join(s.through)}, which {'is' if len(s.through) == 1 else 'are'} off here"
    return ""


def setting_view(s: Setting, root: str = "") -> dict:
    """A setting as a page is sent it: its fields, with what holds where no file sets a toggle (``default``: its own
    ``on``, or by the project's languages and its own settings: toggle_default) and why it can't be used here
    (``away``: unavailable's, "" it can; the toggles it runs through are the page's to judge, as they're ticked)."""
    return {**s.__dict__, "default": toggle_default(s, root) if s.kind == "toggle" else None, "away": unavailable(s, root)}


@functools.lru_cache(maxsize=4096)   # (asked of the same few commands tens of thousands of times a run: worked out once each)
def runs_tool(cmd: str, tool: str) -> bool:
    """Whether an integration's command runs that tool of callboard's (``callboard tool <tool>``, its arguments after it)."""
    return bool(re.search(rf"(?:^|[\s;&|(]){re.escape('callboard tool ' + tool)}(?=$|[\s;&|)])", cmd))


# The rules a tool of callboard's holds beyond its kind's, which starter.toml can't give every integration of that kind
# (its unit tests run a runner of their own, tests/run.py, that has no such rule): callboard tool unittests holds a test
# missing what it needs (callboard/needs.py) to [unit] missing.
TOOL_RULES = {"unittests": {DEV: {"missing": "warn"}, "release": {"missing": "fail"}}}


def starting_rules(rules: dict, cmd: str) -> dict:
    """An integration's rules as it starts (callboard init, a tick on the Integrations page): starter.toml's table for it
    (``rules``), with its tool's own (TOOL_RULES) at each gate it's at (its first table on)."""
    out = {k: dict(v) if isinstance(v, dict) else v for k, v in rules.items()}
    for tool, more in TOOL_RULES.items():
        if runs_tool(cmd, tool):
            for gate, add in more.items():
                if isinstance(out.get(gate), dict):
                    out[gate] = {**out[gate], **add}
                elif any(isinstance(out.get(g), dict) for g in STAGES[:STAGES.index(gate)]):
                    out[gate] = dict(add)
    return out


def applies(rules: dict, kind: str, kinds: set[str]) -> dict:
    """An integration's starting rules (``kind``: its kind) without the ones that don't apply to the project: a rule
    another kind's check answers (``Setting.reads``: release's translations, Translations') where the project has none
    of that kind on (``kinds``: the kinds it has). Its other tables, and every rule of its own, as they are."""
    sch = schema(kind) if kind in KIND_FILES else None
    if sch is None:
        return rules
    away = {n for n, s in sch.settings.items() if s.reads and s.reads not in kinds}
    return {k: {n: v for n, v in t.items() if n not in away} if k in STAGES and isinstance(t, dict) else t for k, t in rules.items()}


def kinds_on(*tables: dict) -> set[str]:
    """The kinds of the integrations a file's ``[integrations]`` tables have on (enabled isn't false): what a rule
    another kind's check answers is told by (``applies``)."""
    return {str(spec.get("kind") or id_) for table in tables for id_, spec in (table or {}).items() if isinstance(spec, dict) and spec.get("enabled") is not False}


def options_for(sch: Schema, cmd: str) -> Schema:
    """The schema as an integration running ``cmd`` has it: a tool's own option (``Setting.tool``: mypy, Python
    Validation's) only where that tool runs, so a kind's other integrations (Build Validation beside it) never have it;
    and where ``cmd`` runs a script of the project's own, the settings that script declares (own_settings), its alone."""
    keep = {n: s for n, s in sch.settings.items() if not s.tool or runs_tool(cmd, s.tool)}
    own = own_settings(cmd)
    for name in own:
        if name in sch.settings:
            raise ConfigError(f"{own_script(cmd)}: SETTINGS {name}: a setting of every {sch.kind} integration already: name it otherwise")
    if not own:
        return sch if len(keep) == len(sch.settings) else Schema(sch.kind, sch.title, keep, sch.doc)
    try:
        return Schema(sch.kind, sch.title, {**keep, **own}, sch.doc)
    except ValueError as e:
        raise ConfigError(f"{own_script(cmd)}: {e}") from None


# A script of the project's own that an integration runs (``python3 dev/check.py``: a check tool of the project's, not
# one of callboard's) may say what else its integration's table holds for it, as a project's tests/run.py says its
# SCHEMA: a SETTINGS = {"<name>": policy.Setting(...)} of its own, read from its text (never run: reading callboard.toml
# runs no code of the project's), its words given as they're written (strings, numbers, true or false, a tuple of them).
# Only that integration has them: every other project's, and every other integration, is as it was.
_OWN_SCRIPT = re.compile(r"(?:^|[\s;&|(])python3?\s+([\w./-]+\.py)(?=$|[\s;&|)])")


def own_script(cmd: str) -> str:
    """The project's own Python script an integration's command runs, from the project's root ("dev/check.py"); "" for
    a command that runs none (a tool of callboard's, a script outside the project)."""
    m = _OWN_SCRIPT.search(cmd or "")
    if not m:
        return ""
    rel = os.path.normpath(m.group(1))
    if os.path.isabs(rel) or rel.split(os.sep)[0] == "..":
        return ""
    return rel if os.path.isfile(os.path.join(ROOT, rel)) else ""


def own_settings(cmd: str) -> dict[str, Setting]:
    """The settings the project's own script ``cmd`` runs declares for its integration (its SETTINGS), {} for none."""
    rel = own_script(cmd)
    if not rel:
        return {}
    full = os.path.join(ROOT, rel)
    try:
        return _declared(full, os.path.getmtime(full), rel)
    except OSError:
        return {}


@functools.lru_cache(maxsize=64)   # (a script's, as it stood when asked: read again once it's changed)
def _declared(full: str, _mtime: float, rel: str) -> dict[str, Setting]:
    import ast
    try:
        with open(full, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), rel)
    except (OSError, SyntaxError, ValueError) as e:
        raise ConfigError(f"{rel} can't be read for its SETTINGS: {e}") from None
    said = next((n.value for n in tree.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "SETTINGS" for t in n.targets)), None)
    if said is None:
        return {}
    shape = f'{rel}: SETTINGS is {{"<name>": policy.Setting("<kind>", "<what it decides>", …)}}, its words as written'
    if not isinstance(said, ast.Dict):
        raise ConfigError(shape)
    out: dict[str, Setting] = {}
    for k, v in zip(said.keys, said.values, strict=True):
        called = v.func.attr if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) else v.func.id if isinstance(v, ast.Call) and isinstance(v.func, ast.Name) else ""
        if not (isinstance(k, ast.Constant) and isinstance(k.value, str) and isinstance(v, ast.Call) and called == "Setting"):
            raise ConfigError(shape)
        try:
            out[k.value] = Setting(*[ast.literal_eval(a) for a in v.args], **{str(kw.arg): ast.literal_eval(kw.value) for kw in v.keywords})
        except (ValueError, TypeError, SyntaxError) as e:
            raise ConfigError(f"{shape} ({k.value}: {e})") from None
    return out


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
                mine[g] = kept(table[g], f"[{id_}.{g}]", ())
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


# ---------------------------------------------------------------- the gates
# What belongs to each gate ([gate.<name>]): its branches (names or patterns) and its kinds of tag. An integration's rules
# cascade through the gates the project uses (``stages``), dev first: a gate's table says only what differs from the
# gate before it's — every other rule and setting holds on, a value of its own replaces the one it had whole, and "off"
# drops a rule there and at every gate after it, until one sets it again. ``flat`` spells that out, each gate's table
# whole, which is what everything else reads; the file itself (what the page edits and saves) stays as it's written.
def stage_spec(data: dict, stage: str) -> dict:
    """A gate's own table in callboard.toml's [gate] ({} where it has none)."""
    spec = (data.get("gate") or {}).get(stage) if isinstance(data.get("gate"), dict) else None
    return spec if isinstance(spec, dict) else {}


def stages(data: dict) -> tuple[str, ...]:
    """The gates that file uses, in order: dev always, stable and release where a branch or a tag belongs to them."""
    return tuple(g for g in STAGES if g == DEV or stage_spec(data, g).get("branches") or stage_spec(data, g).get("tags"))


def stage_of_branch(data: dict, branch: str) -> str:
    """The gate that branch belongs to: the first of release, stable, dev that lists it (a name or a pattern); dev's,
    where none does."""
    for g in reversed(STAGES):
        pats = stage_spec(data, g).get("branches") or []
        if branch and any(p == branch or fnmatchcase(branch, p) for p in pats if isinstance(p, str)):
            return g
    return DEV


def stage_branches(data: dict, stage: str) -> list[str]:
    """The branches that gate lists by name (no pattern), in the file's order."""
    return [p for p in stage_spec(data, stage).get("branches") or [] if isinstance(p, str) and p and not any(c in p for c in "*?[")]


def merges_into(data: dict, branch: str) -> str:
    """The branch that one's code goes into next, as the gates have it: a working branch into the dev gate's own, that
    one into the stable gate's, that into the release gate's — the first there is; "" where there's none."""
    at = stage_of_branch(data, branch)
    after = STAGES[STAGES.index(at) + (branch in stage_branches(data, at)):]
    return next((b for g in after for b in stage_branches(data, g) if b != branch), "")


# The three ways a project's branches and tags meet the gates, to start from (the Gates page, callboard init): one
# branch and its tags; a main branch that's stable, released by tag; release lines of their own.
LAYOUT_NAMES = {"one": "One branch", "main": "Main and tags", "lines": "Release lines"}
LAYOUTS = {
    "one": {"dev": {"branches": [], "tags": ["alpha"]}, "stable": {}, "release": {"tags": ["release", "freeze", "preview"], "warn_tags": ["preview"]}},
    "main": {"dev": {"branches": ["dev"], "tags": ["alpha"]}, "stable": {"branches": ["main"]}, "release": {"tags": ["release", "freeze", "preview"], "warn_tags": ["preview"]}},
    "lines": {"dev": {"branches": [], "tags": ["alpha"]}, "stable": {"branches": ["main"]},
              "release": {"branches": ["release/*"], "tags": ["release", "freeze", "preview"], "warn_tags": ["preview"]}},
}


def layout(name: str, main: str = "main", dev: str = "dev", kinds: tuple[str, ...] | list[str] = TAG_KINDS, github: dict | None = None) -> dict:
    """That starting point's [gate] tables, with the project's own branch names and only the kinds of tag it has.
    ``github``: [gate] tables whose git events GitHub runs are given each gate where it has what they need (callboard/
    starter.toml's: a pull request at dev only where branches belong to it, a tag only where tags do)."""
    import copy
    out = copy.deepcopy(LAYOUTS[name])
    for spec in out.values():
        if "branches" in spec:
            spec["branches"] = [b for b in ({"main": main, "dev": dev}.get(b, b) for b in spec["branches"]) if b]
            if not spec["branches"]:
                del spec["branches"]
        for k in ("tags", "warn_tags"):
            if k in spec:
                spec[k] = [t for t in spec[k] if t in kinds]
                if not spec[k]:
                    del spec[k]
    for g, spec in out.items():
        ev = [e for e in stage_spec({"gate": github or {}}, g).get("github") or []
              if e == "push" or (e == "tag" and spec.get("tags")) or (e == "pull_request" and (g != DEV or spec.get("branches")))]
        if ev and (spec or g == DEV):
            spec["github"] = ev
    return {g: spec for g, spec in out.items() if spec or g == DEV}


def stage_of_tag(data: dict, kind: str) -> tuple[str, str]:
    """(gate, cap) for a tag of that kind ([tags]'s: release, freeze, preview, alpha): the first of release, stable,
    dev that lists it, and "warn" where that gate holds it to warnings only ([gate.<name>] warn_tags); ("", "") where
    no gate does."""
    for g in reversed(STAGES):
        spec = stage_spec(data, g)
        if kind and kind in (spec.get("tags") or []):
            return g, "warn" if kind in (spec.get("warn_tags") or []) else ""
    return "", ""


def rule_tables(data: dict) -> list[tuple[str, dict]]:
    """Each integration's rule tables in that file ([<id>] and its gates'), by its id."""
    return [(k, v) for k, v in data.items() if k not in OWN_TABLES and k != "integrations" and isinstance(v, dict)]


def _is_off(v: Any) -> bool:
    return v is False or v == "off"


def same_rule(s: Setting | None, a: Any, b: Any) -> bool:
    """Whether two values of one rule or setting say the same: what a gate may not say again of what it's handed."""
    if s is None or s.kind not in RULE_KINDS:
        return a == b
    try:
        return _rule(s, a, "") == _rule(s, b, "")
    except ConfigError:
        return a == b


def handed_on(sch: Schema | None, under: dict, own: dict) -> dict:
    """A gate's table whole: what the gate before it holds (``under``, whole) with its own table laid over — a rule
    it turns off dropped."""
    out = dict(under)
    for k, v in own.items():
        s = sch.settings.get(k) if sch else None
        if _is_off(v) and (s is None or s.kind in RULE_KINDS) and not (s is None and v is False):
            out.pop(k, None)
        else:
            out[k] = v
    return out


def _schema_of(spec: Any) -> Schema | None:
    if not isinstance(spec, dict):
        return None
    try:
        return options_for(schema(str(spec.get("kind") or "")), str(spec.get("cmd") or ""))
    except ConfigError:
        return None


FLAT = "_flat"   # (a file spelled out already: its marker, so it's never spelled out twice — a rule turned off is gone from it)


def _flat(data: dict, project: dict | None = None, whole: bool = False) -> tuple[dict, set[tuple[str, str, str]]]:
    """``flat``, and what of it was handed on from an earlier gate ({(integration, gate, name)}) rather than said.
    ``whole``: a layer whose gate tables are each whole already (my standard in a project that isn't mine: the Stable
    gate's alone) — nothing handed on from one to the next."""
    import copy
    ref = data if project is None else project
    handed: set[tuple[str, str, str]] = set()
    if project is None and data.get(FLAT) is True:
        return data, handed
    out = copy.deepcopy(data)
    order = stages(ref)
    ints: dict = {}
    for d in (ref, data):
        if isinstance(d.get("integrations"), dict):
            ints.update(d["integrations"])
    for id_, table in rule_tables(data):
        sch = _schema_of(ints.get(id_))
        theirs = got if project is not None and isinstance(got := project.get(id_), dict) else {}
        acc: dict | None = None
        for g in order:
            own = table.get(g)
            if not isinstance(own, dict):
                if whole or g in table or acc is None or (project is not None and not isinstance(theirs.get(g), dict)):
                    continue   # (not at a gate before its first; a layer over a project's integration follows the project's gates)
                own = {}
            full = handed_on(sch, {} if whole else acc or {}, own)
            if project is not None:   # (a layer's "off" is kept, for what it's laid over to read: a rule turned off is looser, and said)
                full.update({k: v for k, v in own.items() if k not in full and _is_off(v)})
            handed |= {(id_, g, k) for k in full if k not in own}
            out[id_][g] = acc = full
        if project is not None:   # (a layer's table for a gate the project doesn't use: nothing is held there)
            for g in STAGES:
                if g not in order and isinstance(out[id_].get(g), dict):
                    del out[id_][g]
    if project is None:
        out[FLAT] = True
    return out, handed


def flat(data: dict, project: dict | None = None) -> dict:
    """A file with each gate's table spelled out whole (the cascade read: see above), the file itself untouched: an
    integration is at every gate the file uses from its first table on; marked spelled out (FLAT), so it's never spelled
    out again. ``project``: the project's file, for a layer laid over it (this computer's callboard.local.toml,
    my standard) — it follows the project's gates: what it says at one gate holds at the project's later gates too."""
    return _flat(data, project)[0]


def tidy(data: dict) -> dict:
    """A file with nothing said twice: a gate's rule or setting that says what it's handed anyway is taken out, an "off"
    for a rule it isn't handed, and a later gate's table that's left with nothing to change. What the file holds at
    every gate is the same before and after."""
    import copy
    out = copy.deepcopy(data)
    order = stages(data)
    ints = got if isinstance(got := data.get("integrations"), dict) else {}
    for id_, table in rule_tables(out):
        sch = _schema_of(ints.get(id_))
        acc: dict | None = None
        for g in order:
            own = table.get(g)
            if not isinstance(own, dict):
                continue
            under = acc or {}
            for k in list(own):
                s = sch.settings.get(k) if sch else None
                v = own[k]
                if s is not None and s.kind in RULE_KINDS and _is_off(v) and k not in under:
                    del own[k]
                elif k in under and same_rule(s, v, under[k]):
                    del own[k]
            acc = handed_on(sch, under, own)
        at = [g for g in STAGES if isinstance(table.get(g), dict)]
        out[id_] = {k: v for k, v in table.items() if k not in at[1:] or v}
    return out


def stricter(shared: dict, local: dict, found: bool = False, whole: bool = False) -> tuple[dict, list[str]]:
    """callboard.local.toml laid over callboard.toml, add only: what the two say together, and what of the local file was
    left out (a line each, to say). The local file may bring integrations of its own (taken whole), turn on one the project
    has off, set a rule the project doesn't, and make a project's rule stricter (a level nearer fail; a threshold's bar
    higher, a count's lower; a target higher) — and [tour], which is this computer's. It may never turn off, loosen or
    change anything else the project says (an integration's command, its settings, its gates, the branches, the tags):
    where it tries, the project's stands and it's said. So a contributor's own bar is the project's and more.
    ``found``: what's under it is what callboard found in a project with no file (defaults mode), never the project's
    own say — an integration listed there has no gates of the project's choosing, so the layer may add one. ``whole``:
    the layer's gate tables are whole already, nothing of one handed on to the next (``_flat``)."""
    shared = flat(shared)   # (each file's gates spelled out first, then laid over each other gate by gate)
    local, handed = _flat(local, shared, whole)
    if handed:   # (what the layer hands on from an earlier gate is a floor where it's stricter, and nothing to say where it isn't)
        got, said = _stricter(shared, local, found)
        quiet = tuple(f"[{i}.{g}] {k}: looser than " for i, g, k in handed)
        return got, [n for n in said if not n.startswith(quiet)]
    return _stricter(shared, local, found)


def _stricter(shared: dict, local: dict, found: bool = False) -> tuple[dict, list[str]]:
    """``stricter``, of two files whose gates are spelled out."""
    import copy
    out = copy.deepcopy(shared)
    notes: list[str] = []
    own: dict = shared["integrations"] if isinstance(shared.get("integrations"), dict) else {}
    mine: dict = local["integrations"] if isinstance(local.get("integrations"), dict) else {}
    for k, v in local.items():
        if k == "tour":   # (this computer's: where its Tour copies to)
            out[k] = laid(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
        elif k == "ignored":   # (what was found and turned down: either file's, together — a notice less, never a rule)
            from callboard import detect
            out[k] = detect.laid_ignored(out.get(k), v)
        elif k == "catalog":   # (the catalogue entries put away here: either file's, together — a shorter list, never a rule)
            from callboard import catalog
            out[k] = catalog.laid_hidden(out.get(k), v)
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
        elif k in own or k in ("config", "tags", "github", "gates", "gate"):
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
        if key == DEV:   # (the dev gate is this computer's too: a table the project hasn't is taken as it is, one it has made stricter)
            if isinstance(val, dict) and isinstance(shared.get(key), dict):
                out[key] = _stricter_gate(sch, shared[key], val, f"[{id_}.{key}]", notes)
            else:
                out[key] = copy.deepcopy(val)   # (none of the project's to keep to; or said wrong, and the check says so)
            continue
        if key in STAGES:
            if not isinstance(shared.get(key), dict) and found and isinstance(val, dict):
                out[key] = _stricter_gate(sch, {}, val, f"[{id_}.{key}]", notes)   # (callboard's own find: no gate of the project's to keep to)
            elif not isinstance(shared.get(key), dict):
                notes.append(f"[{id_}.{key}]: the project doesn't run {id_} at the {key} gate, and {LOCAL} can't add a gate to a project's integration")
            elif isinstance(val, dict):
                out[key] = _stricter_gate(sch, shared[key], val, f"[{id_}.{key}]", notes)
            continue
        out[key] = _stricter_setting(sch, key, shared.get(key), val, where, notes)
    return out


def _stricter_gate(sch: Schema, shared: dict, local: dict, where: str, notes: list[str]) -> dict:
    out = dict(shared)
    for key, val in local.items():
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
            a, b = _rule(s, shared, f"{where} {key}"), _rule(s, local, f"{where} {key}")
        except ConfigError:
            return local if shared is None else shared   # (said wrong: the check says where)
        got, looser = _stricter_rule(s, shared, local, a, b)
        if a is not None and a.get("git") is False and got is not shared:   # (the project's opt-out of git stands under a stricter rule)
            got = {**got, "git": False} if isinstance(got, dict) else {"level": got, "git": False}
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
    was looser anywhere (that part left out)."""
    if b is None:
        return raw, a is not None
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
        return bars, looser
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
        return {**targets, "level": level}, looser
    return level, looser


def _floored(s: Setting, floor: dict, held: dict | None) -> dict:
    """A rule (``_rule``'s) with a floor under it: the stricter of the two, level by level, bar by bar."""
    if held is None:
        return floor
    if "bars" in floor:
        if "bars" not in held:
            return held
        bars = dict(held["bars"])
        for level, n in floor["bars"].items():
            if level not in bars or ((n > bars[level]) if s.kind == "threshold" else (n < bars[level])):
                bars[level] = n
        return {"bars": bars}
    if "level" in floor and "level" in held and LEVELS.index(floor["level"]) < LEVELS.index(held["level"]):
        return {**held, "level": floor["level"]}
    return held


def defaults_file(root: str) -> str:
    """Where a project with no callboard.toml keeps the defaults callboard found in it (defaults mode: ``callboard`` run with
    no file, callboard/install.py writes it each run): this computer's cache, never the project's folder."""
    import hashlib
    real = os.path.realpath(root)
    name = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(real) or "root") + "-" + hashlib.sha256(real.encode()).hexdigest()[:10]
    return os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "callboard", "defaults", name, FILE)


def _load(path: str) -> dict:
    try:
        return memo.toml(path)   # (read once a command, while the file stays as it was)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from None


# The Tour (the copy to a remote system, and its restart): a project's choice, its [tour] table in either file. What
# the remote is — where the files go, each step's command — is its formula's (callboard/tour.py: [tour] formula, a
# TrueNAS app where none is named), and each setting is held to what that formula says it may be.
def _tour():
    """callboard/tour.py, the Tour's formulas (imported when a [tour] is read: most runs of this file have none)."""
    from callboard import tour
    return tour


def tour_set_up(cfg: Config) -> bool:
    """Whether the project has a Tour: its [tour] (either file) names a formula, or gives the app and the folder a
    TrueNAS Tour copies into."""
    return _tour().set_up(cfg.table("tour"))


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
    top = home.top_of(here) or here   # (the checkout's top, as it really is: asked once a command, callboard/home.py)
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
@memo.asked_once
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


# The line that says the code's version, in the file [config] version_file names: a ``__version__ = "X.Y.Z"`` or
# ``version = "X.Y.Z"`` line (Python, TOML), a ``"version": "X.Y.Z"`` key (JSON: a Home Assistant manifest, a
# package.json) or a shell script's ``NAME_VERSION="X.Y.Z"``. Its groups: what's before the version, the version, the
# quote after it (callboard/release.py's bump writes a new version between them).
VERSION_LINE = r'^(\s*["\']?(?:__version__|version|[A-Z][A-Z0-9_]*_VERSION)["\']?\s*[=:]\s*["\'])([^"\']+)(["\'])'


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
        self.own: dict = data
        self.notes: list[str] = []   # (what of the local file and my standard was left out: they may only add to the project's)
        self.data: dict = flat(data)   # (the gates spelled out, each table whole: what everything below reads)
        self.root = os.path.dirname(os.path.realpath(path)) if path else ROOT
        made = (data.get("config") or {}).get("defaults") if isinstance(data.get("config"), dict) else None
        self.defaults = isinstance(made, str) and bool(made)   # (defaults mode: the file callboard wrote, for the project it names)
        if self.defaults:
            self.root = os.path.realpath(str(made))
        if self.local:
            self.data, notes = stricter(self.data, self.local)
            self.notes += notes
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
                                     if k != "integrations" and (k in OWN_TABLES or k in has)}, has)
                self.data, notes = stricter(self.data, over)
                self.notes += left + [n.replace(LOCAL, "my standard").replace(f"the project's ({FILE})", "what's under it") for n in notes if ": looser than " not in n]
                # (the My standard check, and Shared Code, are integrations like any other: on the board only where a
                # file puts them — callboard.toml, or my standard asking for them, said as missing until the project has
                # them — and held only to the rules a file gives them. Nothing is brought here unasked.)
            elif self.standard:
                self.brought = dict(self.standard.get("integrations") or {})
                # (each integration's rules as the one that runs here has them: the project's, else the one my standard brings)
                over, left = fitted(self.standard, {**self.brought, **self.table("integrations")})
                self.data, notes = stricter(self.data, over, found=self.defaults, whole=True)   # (the Stable gate's alone: never handed on to Release)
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
        """The code's version, from the file [config] version_file names (its first ``VERSION_LINE``); "" when the file
        doesn't say, or none is named. A pre-release tag of another version is stale:
        it puts the code in no phase (``phase_tag``)."""
        rel = str(self.table("config").get("version_file") or "")
        if not rel:
            return ""
        try:
            with open(os.path.join(self.root, rel), encoding="utf-8") as fh:
                text = fh.read()
        except OSError:
            return ""
        m = re.search(VERSION_LINE, text, re.M)
        return m.group(2) if m else ""


    def integrations(self, all_: bool = False) -> list[dict]:
        """The integrations, in the file's order, each as {"id", "title", "kind", "cmd", "after", "needs", "letter",
        "enabled", "ready", "branches", "gates"}: the ones on the board (enabled, and set up: every file in ``needs``
        there, a cmd given), or every one with ``all_`` (the Integrations page). Their letters follow the menu (``letters``).
        Within a page's read, listed once (each rule asked for lists them again: hundreds of times a read)."""
        return memo.kept_on(self, f"integrations {all_}", lambda: self._integrations(all_),
                            lambda got: [{k: list(v) if isinstance(v, list) else v for k, v in i.items()} for i in got])   # (each its own: lists of words, flat)

    def _integrations(self, all_: bool) -> list[dict]:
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
            follows = spec.get("follows") or []
            if not isinstance(follows, list) or not all(isinstance(n, str) for n in follows):
                raise ConfigError(f"[integrations.{id_}] follows: a list of integrations")
            stop_with = spec.get("stop_with") or []
            if not isinstance(stop_with, list) or not all(isinstance(n, str) for n in stop_with):
                raise ConfigError(f"[integrations.{id_}] stop_with: a list of integrations")
            requires = spec.get("requires") or []
            if not isinstance(requires, list) or not all(isinstance(n, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", n) for n in requires):
                raise ConfigError(f"[integrations.{id_}] requires: a list of commands (go, npm, pytest…)")
            only = spec.get("branches") or []
            if not isinstance(only, list) or not all(isinstance(n, str) and n for n in only):
                raise ConfigError(f"[integrations.{id_}] branches: a list of branch names or globs (\"main\", \"release/*\")")
            # (its place among the computer's workers, callboard/budget.py: the priority it's given them by — 1 first, the
            # tests'; 2, the previews'; else the last — and the least it always has)
            from callboard import budget
            priority, least = spec.get("priority", budget.PRIORITY.get(kind, budget.LAST)), spec.get("min_workers", 1)
            for name, n in (("priority", priority), ("min_workers", least)):
                if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 99:
                    raise ConfigError(f"[integrations.{id_}] {name}: a whole number, 1 or more")
            cmd = str(spec.get("cmd") or "")
            enabled = bool(spec.get("enabled", True))
            ready = bool(cmd) and all(os.path.exists(os.path.join(self.root, n)) for n in needs)
            out.append({"id": id_, "title": str(spec.get("title") or id_.title()), "kind": kind, "cmd": cmd,
                        "after": list(after), "follows": list(follows), "stop_with": list(stop_with), "needs": list(needs), "enabled": enabled, "ready": ready,
                        "letter": str(spec.get("letter") or "")[:1].lower(), "doc": str(spec.get("doc") or ""),
                        "local": self.is_local(id_), "standard": self.from_standard(id_), "requires": list(requires), "branches": list(only), "gates": self.gates_of(id_), "dev": self.at_dev(id_),
                        "priority": priority, "min_workers": least,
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
        """Where releases are cut: the release gate's branch, else the stable gate's; "" when neither names one (the
        repository's default branch)."""
        return next((b for g in ("release", STABLE) for b in stage_branches(self.own, g)), "")

    def development_branch(self) -> str:
        """Where the work is merged: the dev gate's branch, else the release branch."""
        return next(iter(stage_branches(self.own, DEV)), "") or self.release_branch()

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
        """What that run looks at: {"diff", "base"} — only what changed (push, merge) or everything (release), unless
        [gates.<run>] says, and the ref its diff is against when the file names one."""
        if name not in GATES:
            raise ConfigError(f"{name!r} isn't one of git's runs ({', '.join(GATES)})")
        spec = self.table("gates", name)
        return {"diff": bool(spec.get("diff", GATE_DIFF[name])), "base": str(spec.get("base") or "")}

    def stages(self) -> tuple[str, ...]:
        """The gates the project uses, in order (``stages``): dev, stable and release where something belongs to them."""
        return stages(self.own)

    def stage(self, ctx: Context) -> str:
        """The gate a context's rules are (dev, stable, release)."""
        return ctx.rules or DEV

    def opted_out(self, id_: str, stage: str) -> bool:
        """Whether that integration is out of git at that gate: rules of its there opt out of git (``git = false``) and,
        at a git event, nothing is left that it's held to — not its other rules, nor a floor the baseline lays under."""
        got = self.rules(id_, Context(rules=stage, gate="push"))
        return bool(got.out_of_git) and not got.held

    def github_runs(self, stage: str, event: str) -> bool:
        """Whether GitHub runs that git event (push, pull_request, tag) at that gate ([gate.<name>] github)."""
        return event in (stage_spec(self.own, stage).get("github") or [])

    def gates_of(self, id_: str) -> list[str]:
        """The gates that integration is at, in order: every gate the project uses from its first table on."""
        own = self.table(id_)
        return [g for g in STAGES if isinstance(own.get(g), dict)]

    def at_dev(self, id_: str) -> bool:
        """Whether that integration is at the dev gate ([<id>.dev])."""
        return isinstance(self.table(id_).get(DEV), dict)

    def rules_gate(self, id_: str, ctx: Context) -> str:
        """The gate whose rules hold for that integration: the context's, or by hand (the dev gate) the first it's at;
        "" when it's at none."""
        if ctx.rules and ctx.rules != DEV:
            return ctx.rules
        return next(iter(self.gates_of(id_)), "")

    def pinned(self) -> str:
        """The focus pinned for this checkout ([gates] focus, this computer's callboard.local.toml first): a gate's name,
        or "" (auto: ``focus`` works it out)."""
        for d in (self.local, self.own):
            got = (d.get("gates") or {}).get("focus") if isinstance(d.get("gates"), dict) else None
            if got is not None:
                if got not in (*STAGES, "auto"):
                    raise ConfigError(f"[gates] focus = {got!r}: one of {', '.join(STAGES)}, or auto")
                return "" if got == "auto" else str(got)
        return ""

    def runs(self, id_: str, ctx: Context) -> bool:
        """Whether that integration is part of a run in that context: for the code's branch; at a git event, at the
        gate its branch or tag belongs to, not out of git there (``opted_out``), and — where GitHub is running it — an
        event that gate has GitHub run; by hand, at the gate in focus (the dev gate: every integration, at its first gate)."""
        if not self.on_branch(id_, ctx.into or ctx.branch):
            return False
        stage = self.stage(ctx)
        if ctx.gate:
            event = EVENT_OF[ctx.gate]
            return stage in self.gates_of(id_) and not self.opted_out(id_, stage) and (not ctx.github or self.github_runs(stage, event))
        return stage == DEV or stage in self.gates_of(id_)


    # -- the rules
    def rules(self, id_: str, ctx: Context) -> Rules:
        """That integration's rules for the context: its settings ([<id>]), then the gate's table (``rules_gate``), with
        what the project's own tools hold already under them (the baseline)."""
        spec = self.integration(id_)
        full = schema(spec["kind"])
        sch = options_for(full, spec["cmd"])
        settings: dict[str, Any] = {}
        held: dict[str, dict] = {}
        out_of_git: set[str] = set()

        def known(k: str, where: str) -> Setting:
            if k not in sch.settings and k in full.settings:
                raise ConfigError(f"{where} {k}: an option of 'callboard tool {full.settings[k].tool}', which [integrations.{id_}] doesn't run")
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
        gate = self.rules_gate(id_, ctx)
        gates = self.gates_of(id_)
        if gate in gates:
            where = f"[{id_}.{gate}]"
            for k, v in self.table(id_, gate).items():
                s = known(k, where)
                if s.kind in RULE_KINDS:
                    rule = _rule(s, v, f"{where} {k}")
                    if rule and rule.get("git") is False and ctx.gate:   # (opted out of git: a git event doesn't hold it, nor its floor)
                        out_of_git.add(k)
                    elif rule:
                        held[k] = rule
                else:
                    settings[k] = v
        if gate in gates or not gates:   # (an integration with no gate of its own runs at the dev gate all the same: the baseline holds it there too)
            for k, v in self.baseline(id_).items():   # (the baseline under them: what the project's own tools hold already is never held to less)
                if k in out_of_git:
                    continue
                floor = _rule(sch.settings[k], v, f"the baseline's {k}")
                if floor:
                    held[k] = _floored(sch.settings[k], floor, held.get(k))
        got = Rules(id_, sch, settings, ctx, ctx.cap, held, gate, guest=self.defaults)
        got.out_of_git = sorted(out_of_git)
        return got


def _rule(s: Setting, v: Any, where: str) -> dict | None:
    """A rule as the file says it, read: {"level"} for a level, {"bars": {level: number}} for a threshold or a count,
    {"targets": {name: %}, "level"} for targets — each with ``"git": False`` where it opts out of git (``git = false``
    in its table: ``{level = "fail", git = false}``, ``{fail = 90, git = false}``), so no git event holds it. None when
    it's off."""
    if v is None or v is False or v == "off":
        return None
    git = True
    if isinstance(v, dict) and "git" in v:
        if not isinstance(v["git"], bool):
            raise ConfigError(f"{where}.git = {v['git']!r}: true or false (false: no git event holds it)")
        git, v = v["git"], {k: x for k, x in v.items() if k != "git"}
    rule = _read_rule(s, v, where, git)
    return {**rule, "git": False} if rule and not git else rule


def _read_rule(s: Setting, v: Any, where: str, git: bool = True) -> dict | None:
    """``_rule``'s, its git said (``git``: True unless it opts out)."""
    if s.kind == "level":
        if isinstance(v, dict) and git is False:   # (a level said as a table only to opt it out of git)
            if set(v) != {"level"}:
                raise ConfigError(f"{where}: a level, or {{level = \"fail\", git = false}}")
            v = v["level"]
        level = level_of(v, where)
        return None if level == "off" else {"level": level}
    if s.kind in ("threshold", "count"):
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            v = {"fail": v}
        if not isinstance(v, dict) or "value" in v:
            raise ConfigError(f"{where} = {v!r}: a number with what missing it is ({{fail = 90}}, {{fail = 90, warn = 95}})")
        for k, n in v.items():
            if k not in LEVELS[:3]:
                raise ConfigError(f"{where}.{k}: not a level a number is held at ({', '.join(LEVELS[:3])})")
            if isinstance(n, bool) or not isinstance(n, (int, float)):
                raise ConfigError(f"{where}.{k} = {n!r}: a number is wanted")
        return {"bars": dict(v)} if v else None
    # targets
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        v = {"*": v}
    if not isinstance(v, dict):
        raise ConfigError(f"{where}: a table of targets is wanted ({{\"*\" = 100}})")
    level = level_of(v.get("level", "fail"), f"{where}.level")
    out = {}
    for k, t in v.items():
        if k == "level":
            continue
        if isinstance(t, bool) or not isinstance(t, (int, float)):
            raise ConfigError(f"{where}.{k} = {t!r}: a percentage is wanted")
        out[str(k)] = float(t)
    if not out or level == "off":
        return None
    return {"targets": out, "level": level}


def bars_clash(s: Setting, bars: Any) -> str:
    """What's wrong with a number rule's failure and warning bars said together ({fail = 90, warn = 95}): "" when the
    warning shows before the failure does — a threshold's warning over its failure, a count's under it. At the same
    number they're the same check twice; the wrong way round, the failure always comes first. Either way the warning
    never shows (devui.html's barsClash, the page's)."""
    if s.kind not in ("threshold", "count") or not isinstance(bars, dict):
        return ""
    fail, warn = bars.get("fail"), bars.get("warn")
    if isinstance(fail, bool) or isinstance(warn, bool) or not isinstance(fail, (int, float)) or not isinstance(warn, (int, float)):
        return ""
    unit = s.unit if s.unit == "%" else (" " + s.unit if s.unit else "")
    if fail == warn:
        return f"the failure and the warning are both at {fail:g}{unit}: the same check twice, so the warning would never show"
    word = "below" if s.kind == "threshold" else "above"
    if (fail > warn) if s.kind == "threshold" else (fail < warn):
        return f"a failure {word} {fail:g}{unit} comes before the warning {word} {warn:g}{unit}, so the warning would never show"
    return ""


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
    rules: str = ""         # the gate whose rules hold (dev, stable, release); "" by hand: the dev gate's (each integration's nearest)
    cap: str = ""           # the level no rule goes above (a beta holds the release's rules as warnings: "warn")
    into: str = ""          # a pull request's: the branch the code is going into
    github: bool = False    # GitHub is running it: only the events its gate has GitHub run
    phase: str = ""         # the newest tag's phase, when it's in one (alpha, preview, freeze)
    tag: str = ""           # that tag
    diff: bool = False      # diff mode: only what changed since ``base``
    gate: str = ""          # push, merge or release, when this is a gate's run
    base: str = ""          # the git ref the diff is against
    commit: str = ""        # the commit checked (a copy from git), "" for the folder as it is
    focus: str = ""         # a run by hand's focus: the gate its board is coloured by (dev, stable, release); "" where none was worked out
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
    the branch (``branch``, GitHub's ref, or HEAD's), the run asked for and so the gate whose rules hold (its branch's,
    or its tag's), and the tag a release run is for."""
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
        if gate == "merge":
            ctx.into = branch
        if gate == "release":
            # the tag the run is for: GitHub's, or the one this commit has; none yet, the release it would be — held to
            # the gate its kind belongs to (warn_tags: that gate's rules as warnings)
            at = e.get("GITHUB_REF_NAME", "") if e.get("GITHUB_REF_TYPE") == "tag" else git(["describe", "--tags", "--exact-match", ref], root)
            kind = cfg.tag_phase(at)[0] if at else ""
            if kind:
                ctx.tag, ctx.phase = at, kind if kind in PHASES else ""
            else:
                ctx.tag, ctx.phase = "", ""
            stage, ctx.cap = stage_of_tag(cfg.own, kind or "release")
            ctx.rules = stage or "release"
        else:   # (a push or a pull request: the gate its branch belongs to)
            ctx.rules, ctx.cap = stage_of_branch(cfg.own, branch), ""
        spec = cfg.gate(gate)
        ctx.diff = spec["diff"] if diff is None else diff
        ctx.base = spec["base"] or gate_base(root, cfg, gate, branch)
    else:
        if code in ("release", "beta") and ctx.tag:   # (a tag's code, checked by hand: as the gate its kind belongs to holds it)
            stage, ctx.cap = stage_of_tag(cfg.own, cfg.tag_phase(ctx.tag)[0])
            ctx.rules = stage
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
    every = tags_sorted(root)
    if not every:   # (a repository with no tags: none is reachable from ``ref`` either, so git isn't asked twice)
        return ""
    for t in every:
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
    has none); merge, the branch the code merges into (``merges_into``: the next gate's branch; the default branch where
    there's none); release, the newest release tag."""
    if gate == "release":
        return newest_tag(root, cfg, pre=False) or default_branch(root)
    if gate == "merge":
        name = merges_into(cfg.own, branch)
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
            path = path.removeprefix("b/")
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
                 gate: str = "", guest: bool = False):
        """An integration's rules (``held``: each rule as its gate says it) and settings, in the context ``ctx``: capped
        at ``cap``. ``guest``: guest mode's (defaults mode: a project with neither
        callboard.toml nor callboard.local.toml), where a check tool that can't run is a notice and no tests to run a
        warning, never a failure."""
        self.id, self.schema, self.ctx, self.cap, self.gate = id_, sch, ctx, cap, gate
        self.guest = guest
        self._v = settings
        self._r: dict[str, dict] = dict(held or {})
        self.skipped_rules: list[str] = [n for n, s in sch.settings.items() if s.full_only and ctx.diff and (n in self._r or n in self._v)]
        self.held: list[str] = [n for n in self._r if n not in self.skipped_rules]
        self.out_of_git: list[str] = []   # (the rules a git event doesn't hold here: each opts out of git, ``git = false``)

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
        for said, n in rule["bars"].items():
            level = self._capped(said)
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

    def entries(self, name: str) -> dict[str, bool | str]:
        """A table setting ([<id>.<name>]): each key, true or the words that say why; {} when the file has none."""
        self._setting(name, "table")
        v = self._v.get(name)
        if v is None or self.skipped(name):
            return {}
        if not isinstance(v, dict) or not all(isinstance(k, str) and (x is True or (isinstance(x, str) and x.strip())) for k, x in v.items()):
            raise ConfigError(f"[{self.id}.{name}]: each key = true, or the words that say why")
        return dict(v)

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
            elif s.kind == "table":
                try:
                    n = len(self.entries(name))
                    out.append(f"{name}: " + (f"{n} entr{'y' if n == 1 else 'ies'}" if n else "off"))
                except ConfigError:
                    out.append(f"{name}: not a table, left out")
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
    Go…) said with its install line, else fetching the tool again (a run of the checks does, as callboard install-missing does)."""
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
def focus(cfg: Config, asked: str = "", code: str = "local") -> tuple[str, str]:
    """A run by hand's focus, and why: the one asked for (``asked``: --focus), else the one pinned ([gates] focus, this
    computer's), else worked out (auto) — the gate the code belongs to: a version tag's code its kind's, anything else
    its branch's; the dev gate where that gate holds nothing, and outside a git checkout. A gate after dev is only a
    focus where something of callboard.toml's runs at it (a project set up here only has none)."""
    shared = not (cfg.local_only or cfg.defaults)

    def has(gate: str) -> bool:
        return shared and any(gate in i["gates"] and not i["local"] for i in cfg.integrations())

    asked = "" if asked == "auto" else asked
    for want, why in ((asked, "--focus"), ("" if asked else cfg.pinned(), "pinned")):
        if not want:
            continue
        if want not in STAGES:
            raise ConfigError(f"{want!r} isn't a focus ({', '.join(STAGES)}, or auto)")
        if want != DEV and not has(want):
            raise ConfigError(f"focus {want}: nothing in {FILE} runs at the {want} gate" if shared else
                              f"focus {want}: this project has no {FILE}, so no {want} gate (the dev gate is its only focus)")
        return want, why
    ctx = context(code=code or "local", cfg=cfg, env={})
    kind = cfg.tag_phase(ctx.tag)[0] if ctx.tag else ""
    if code in ("release", "beta") and kind:
        stage = stage_of_tag(cfg.own, kind)[0]
        if stage and (stage == DEV or has(stage)):
            return stage, f"auto: {kind} {ctx.tag}"
    if code in ("", "local") and git(["rev-parse", "--is-inside-work-tree"], cfg.root) != "true":
        return DEV, "auto: not a git checkout"   # (nothing to push, merge or tag: the folder as it is)
    stage = stage_of_branch(cfg.own, ctx.branch)
    if stage != DEV and has(stage):
        return stage, f"auto: the {ctx.branch} branch"
    return DEV, f"auto: the {ctx.branch} branch" if ctx.branch else "auto: no gate here"


def focused(cfg: Config, asked: str = "", code: str = "local", diff: bool | None = None) -> Context:
    """The context of a run by hand with its focus worked out (``focus``): the dev gate's — by hand, as ever — or a
    later gate's, the code as it is held to that gate's rules as callboard.toml alone says them (no git event), so the
    board's colours are that gate's verdict."""
    gate, why = focus(cfg, asked, code)
    if gate == DEV:
        ctx = context(code=code, diff=diff, cfg=cfg, env={})
    else:
        ctx = context(code=code, diff=diff, cfg=Config(cfg.path, local=False), env={})
        ctx.rules, ctx.cap = gate, ctx.cap if ctx.rules == gate else ""
    ctx.focus, ctx.why = gate, why
    return ctx



_VIEWS: dict[tuple[str, str, str], dict] = {}
_CONTEXTS: dict[tuple[str, str], Context] = {}   # (this code's context: asked of git once a process)


def views(id_: str, env: dict | None = None) -> dict[str, Rules | None]:
    """That integration's rules as each gate the project uses holds this code, for a run by hand: {"dev", "stable",
    "release"}, None where it isn't that gate's. The dev gate's are the run by hand's (this computer's file and my
    standard laid over the project's); a later gate's are callboard.toml's alone, as that gate holds the code, so what's
    judged with them is that gate's verdict."""
    from dataclasses import replace
    e = os.environ if env is None else env
    code = e.get("CALLBOARD_CODE") or "local"
    path = find_file(local=True)
    key = (path, id_, code)
    if key in _VIEWS:
        return _VIEWS[key]
    if not path:
        raise ConfigError(f"no {FILE} here or above")
    hand = Config(path, local=True)
    out: dict[str, Rules | None] = dict.fromkeys(hand.stages())
    if (path, code) not in _CONTEXTS:   # (this code's context from git, as a run by hand works it out: nothing of this run's)
        _CONTEXTS[(path, code)] = context(code=code, cfg=hand, env={})
    ctx = _CONTEXTS[(path, code)]
    if any(i["id"] == id_ for i in hand.integrations()) and hand.runs(id_, ctx):
        out[DEV] = hand.rules(id_, ctx)
    if not (hand.local_only or hand.defaults):
        shared = Config(hand.path, local=False)
        on = {i["id"] for i in shared.integrations()}
        for stage in shared.stages()[1:]:   # (each later gate, holding this same code: no git event, so nothing of one)
            at = replace(ctx, rules=stage, cap="", gate="")
            if id_ in on and shared.runs(id_, at):
                out[stage] = shared.rules(id_, at)
    _VIEWS[key] = out
    return out



def other_gates(rules: Rules) -> list[Rules]:
    """The rules every other gate holds that integration to, on this code (``views``, the one it runs as left out, and
    any it isn't at): what a check that runs something for another gate's light alone asks of. [] where they can't be read."""
    try:
        return [r for g, r in views(rules.id).items() if r is not None and g != (rules.ctx.rules or DEV)]
    except (ConfigError, OSError):
        return []


def not_at(id_: str, env: dict | None = None) -> list[str]:
    """The gates that integration isn't one of, on this code (``views``): what the board knows of a check's lights
    before it has run, and of one that never says the rest. [] outside a project."""
    try:
        return [g for g, r in views(id_, env).items() if r is None]
    except (ConfigError, OSError):
        return []


def gate_words(cfg: Config) -> dict[str, str]:
    """The gates a board shows a light for, in order, each with its word: {"dev": "Dev", "stable": "Stable", …}."""
    return {g: g.capitalize() for g in cfg.stages()}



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


EARLY = ("fail", "warn", "info")   # (a gate's light that what's been found so far already settles: the end can only be as bad, or worse)


def lit(id_: str, judge, rc: int, rules: Rules | None = None, stream=None, early: bool = False) -> dict[str, str]:
    """A check's lights worked out (``lights``) and sent to the board (callboard/progress.py's lights: the record keeps
    them, the board and the UI show them). ``rc``: the check's own exit code, and ``rules`` the ones it ran by — its
    light at the gate this run is. Nothing where there's no board to tell. What every check calls, once it has its result.
    ``early``: while it still runs, judged on what it has found so far — only the gates where that's already an outcome
    are sent: a failure, a warning or a note found can't be taken back by the end (it can only get worse), so the gate
    says it at once, never still to come; a gate that only passes so far waits for its result."""
    from callboard import progress
    if not progress.feeding() or not id_:
        return {}
    gate = (rules.ctx.rules or DEV) if rules is not None else ""   # (the gate its code belongs to, whatever the git event)
    why: dict[str, str] = {}
    got = lights(id_, judge, (gate, rc) if gate else None, why)
    if early:
        got = {g: v for g, v in got.items() if v in EARLY}
    if got:
        progress.lights(got, stream, {g: w for g, w in why.items() if got.get(g) == "?"})
    return got


# ---------------------------------------------------------------- writing the file (the UI's save)
def dumps(data: dict) -> str:
    """The file as TOML (the UI's save: the whole file written again, comments not kept). A table for each top-level
    table, each entry of [integrations], [gate] and [gates], and under an integration's rules each gate's table;
    everything else inline ({fail = 90, warn = 95}, {"*" = 100})."""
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
        if path[0] in ("tags", "config", "github", "catalog"):
            return False
        if path[0] == "gate":   # ([gate.dev], [gate.stable], [gate.release]: what belongs to each)
            return len(path) == 1
        if path[0] == "ignored":   # ([ignored.<id>]: what each integration's settings turned down, callboard/detect.py)
            return len(path) == 1
        if path[0] == "templates":   # ([templates.<name>], its .checks and .leave_out: callboard/templates.py's opt-outs)
            return len(path) == 1 or (len(path) == 2 and k in ("checks", "leave_out"))
        return len(path) == 1 and k in TABLES   # (an integration's rules: its gates' tables)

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
    data = tidy(data)   # (a gate never says again what it's handed)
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
    """What's wrong with the file against the schemas: every integration's settings and every gate's rules, the gates
    and what belongs to them. Raises ConfigError on the first."""
    for i in self.integrations(all_=True):
        for gate in ["", *self.gates_of(i["id"])]:
            for diff in (False, True):
                self.rules(i["id"], Context(rules=gate, diff=diff)).said()   # (every bar a number: said() reads them)
    ints = got if isinstance(got := self.own.get("integrations"), dict) else {}
    for id_, table in rule_tables(self.own):   # (a number rule's bars, as each table says them: never the same check twice)
        sch = _schema_of(ints.get(id_))
        for where, t in [(f"[{id_}]", table), *((f"[{id_}.{g}]", v) for g, v in table.items() if g in STAGES and isinstance(v, dict))]:
            for k, v in t.items():
                s = sch.settings.get(k) if sch else None
                if s is not None and (why := bars_clash(s, v)):
                    raise ConfigError(f"{where} {k}: {why}")
    _check_gates(self)
    for id_, spec in (self.own.get("integrations") or {}).items():
        extra = sorted(set(spec) - set(SPEC_KEYS)) if isinstance(spec, dict) else []
        if extra:
            raise ConfigError(f"[integrations.{id_}] {extra[0]}: not a word of an integration's place on the board ({', '.join(SPEC_KEYS)})")
    _check_runs(self)
    ids = _check_order(self)
    _check_tables(self, ids)
    return []


def _check_gates(self: Config) -> None:
    """[gate]: each gate's branches, tags and git events, no kind of tag in two gates, and no integration's rules for a
    gate the project doesn't use."""
    gates = self.own.get("gate", {})
    if not isinstance(gates, dict):
        raise ConfigError(f"[gate]: a table for each gate ({', '.join(f'[gate.{g}]' for g in STAGES)})")
    for name, spec in gates.items():   # ([gate.<name>]: what belongs to each gate, and the git events GitHub runs there)
        if name not in STAGES or not isinstance(spec, dict) or set(spec) - {"branches", "tags", "warn_tags", "github"}:
            raise ConfigError(f"[gate.{name}]: a gate is one of {', '.join(STAGES)}, and says its branches, its tags, warn_tags and github")
        for key, allowed, what in (("branches", None, "branch names or patterns"), ("tags", TAG_KINDS, "kinds of tag"), ("warn_tags", TAG_KINDS, "kinds of tag"), ("github", tuple(EVENTS), "git events")):
            got = spec.get(key, [])
            if not isinstance(got, list) or any(not isinstance(x, str) or not x or (allowed is not None and x not in allowed) for x in got):
                raise ConfigError(f"[gate.{name}] {key}: a list of {what}" + (f" ({', '.join(allowed)})" if allowed else ""))
        if set(spec.get("warn_tags") or []) - set(spec.get("tags") or []):
            raise ConfigError(f"[gate.{name}] warn_tags: only tags the gate lists (its tags) can be held to warnings")
    seen: dict[str, str] = {}
    for name in STAGES:
        for kind in stage_spec(self.own, name).get("tags") or []:
            if kind in seen:
                raise ConfigError(f"[gate.{name}] tags: {kind} tags belong to {seen[kind]} already")
            seen[kind] = name
    used = stages(self.own)
    for id_, table in rule_tables(self.own):
        for k, v in table.items():
            if k in STAGES and isinstance(v, dict) and k not in used:
                raise ConfigError(f"[{id_}.{k}]: the project doesn't use the {k} gate (no branch or tag belongs to it: [gate.{k}])")


def _check_runs(self: Config) -> None:
    """[gates] (git's runs: each one's diff and base) and [github]."""
    self.pinned()   # ([gates] focus: a gate's name, or auto)
    for run, spec in self.table("gates").items():
        if run == "focus":
            continue
        if run not in GATES:
            raise ConfigError(f"[gates.{run}]: not one of git's runs ({', '.join(GATES)})")
        if not isinstance(spec, dict) or set(spec) - {"diff", "base"}:
            raise ConfigError(f"[gates.{run}]: diff (true: only what changed) and base (what its diff is against)")
        if not isinstance(spec.get("diff", True), bool) or not isinstance(spec.get("base", ""), str):
            raise ConfigError(f"[gates.{run}]: diff is true or false, base a git ref")
    for k, v in self.table("github").items():
        if k != "enabled" or not isinstance(v, bool):
            raise ConfigError("[github]: enabled = true or false (whether GitHub runs the gates)")


def _check_order(self: Config) -> set[str]:
    """Each integration's after, stop_with and follows: integrations there are. The integrations' ids."""
    ids = {i["id"] for i in self.integrations(all_=True)}
    for i in self.integrations(all_=True):
        for a in i["after"] + i["stop_with"]:
            if a not in ids and a != "sync":
                raise ConfigError(f"[integrations.{i['id']}] after = {a!r}: no such integration")
        for a in i["follows"]:
            if a not in ids or a == i["id"]:
                raise ConfigError(f"[integrations.{i['id']}] follows = {a!r}: no such integration")
    return ids


def _check_tables(self: Config, ids: set[str]) -> None:
    """The tables beside the integrations ([tour], ignored, catalog, templates), and none the file doesn't have."""
    if self.table("tour"):
        tour_check(self.table("tour"))
    if "ignored" in self.data:   # (what each integration's settings were offered and turned down: callboard/detect.py)
        from callboard import detect
        if why := detect.check_ignored(self.data["ignored"]):
            raise ConfigError(why)
    if "catalog" in self.data:   # (the catalogue entries put away on the Integrations page: callboard/catalog.py)
        from callboard import catalog
        if why := catalog.check_hidden(self.data["catalog"]):
            raise ConfigError(why)
    if "templates" in self.data:   # (the shared tests the project leaves out, each with the reason: callboard/templates.py)
        from callboard import templates
        try:
            templates.check_table(self.data["templates"])
        except ValueError as e:
            raise ConfigError(str(e)) from None
    known = {*OWN_TABLES, "integrations", FLAT, *ids}
    for k in self.data:
        if k not in known:
            raise ConfigError(f"[{k}]: not a table of {FILE} (an integration's rules go under its id in [integrations])")



START = "== callboard start: "   # (what each part of ``start``'s answer begins with: its command, then its exit code)


def started(opts: dict[str, str]) -> int:
    """``start``: what bin/callboard asks as a run begins, in one go and one Python — the Tour (``tour``), the
    integrations on the board (``integrations``) and the context (``env``): each as that command alone says it, after
    a line of START, its name and its exit code. The Tour's part is what it printed, or, where it failed, what it
    said of why; the others' are all they said, as bin/callboard reads them."""
    import contextlib
    import io
    here = ["--repo", opts["repo"]] if opts["repo"] else []
    env = ["--code", opts["code"]] if opts["code"] else []
    env += ["--gate", opts["gate"]] if opts["gate"] else ["--focus", opts["focus"]] if opts["focus"] else []
    env += ["--diff"] if opts["diff"] else []
    for name, more in (("tour", ["--to", opts["to"]] if opts["to"] else []), ("integrations", []), ("env", env)):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err if name == "tour" else out):
            rc = main([name, *more, *here])
        text = out.getvalue() if rc == 0 or name != "tour" else err.getvalue()
        sys.stdout.write(f"{START}{name} {rc}\n{text}" + ("" if not text or text.endswith("\n") else "\n"))
    return 0


def main(argv: list[str] | None = None) -> int:
    """``callboard config <command>``: env, focus, integrations, show or check, as the module's docstring says them.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print((__doc__ or "").split("\n\n")[1])
        return 0
    cmd, rest = args[0], args[1:]
    opts: dict[str, str] = {"code": "", "gate": "", "branch": "", "diff": "", "repo": "", "focus": "", "pin": "", "to": "", "names": ""}
    while rest:
        a = rest.pop(0)
        if a == "--diff":
            opts["diff"] = "1"
        elif a in ("--code", "--gate", "--branch", "--repo", "--focus", "--to") and rest:
            opts[a[2:]] = rest.pop(0)
        elif a == "--names" and cmd == "tour":
            opts["names"] = "1"
        elif cmd == "focus" and not a.startswith("-") and not opts["pin"]:
            opts["pin"] = a
        else:
            print(f"policy.py: unknown option {a}", file=sys.stderr)
            return 2
    if cmd == "start":
        return started(opts)
    try:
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
                if opts["pin"] not in (*STAGES, "auto"):
                    raise ConfigError(f"{opts['pin']!r} isn't a focus ({', '.join(STAGES)}, or auto)")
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
        if cmd in ("env", "show", "json"):   # (what's said from the context: worked out for those alone — the Tour and the integrations ask git nothing)
            if opts["focus"] and not opts["gate"]:   # (a run by hand: its focus worked out, and the context that gate's)
                ctx = focused(cfg, opts["focus"], opts["code"] or "local", True if opts["diff"] else None)
            else:
                ctx = context(code=opts["code"], gate=opts["gate"], branch=opts["branch"], diff=True if opts["diff"] else None, cfg=cfg)
        else:
            ctx = Context()
        if cmd == "env":
            for k, v in ctx.env().items():
                print(f"{k}={v}")
            print(f"CALLBOARD_HEAD={ctx.head()}")
            print(f"CALLBOARD_COMMIT_REF={ctx.commit}")
            return 0
        if cmd == "tour":   # (bin/callboard: the Tour as its formula resolves it, as its own settings, KEY=value lines)
            tour = _tour()
            if not tour.set_up(cfg.table("tour")):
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
                print("\n".join(tour.shell_lines(tour.resolve(cfg.table("tour"), cfg.root, names[0]))))
            except ValueError as e:
                raise ConfigError(str(e)) from None
            return 0
        if cmd == "integrations":
            for i in cfg.integrations():
                print("\t".join([i["id"], i["title"], i["letter"], i["kind"], ",".join(i["after"]), i["cmd"]]))
            return 0
        if cmd == "show":
            print(f"{ctx.head()} · {ctx.mode} mode" + (f" · {ctx.gate} run at the {ctx.rules} gate (against {ctx.base})" if ctx.gate else " · by hand: each integration's first gate")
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
                              "schemas": {k: {"title": schema(k).title, "doc": schema(k).doc, "settings": {n: setting_view(s) for n, s in schema(k).settings.items()}}
                                          for k in {i["kind"] for i in cfg.integrations(all_=True)}}}, default=str))
            return 0
    except ConfigError as e:
        print(f"callboard.toml: {e}", file=sys.stderr)
        return 2
    print(f"policy.py: unknown command {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard config", options=("--diff", "--names", "--code=", "--gate=", "--branch=", "--repo=", "--focus=", "--to="), commands=("env", "integrations", "show", "check", "notes", "tour", "json", "focus", "start"))
    sys.exit(main() if _rc is None else _rc)
