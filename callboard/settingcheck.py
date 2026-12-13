"""The tools' own settings held up against the tools themselves, so a tool's new version never meets a saved setting it
no longer takes as a crash: what every check tool shares (callboard/checks.py runs each check through it).

A setting is saved in one of four places (callboard/toolsettings.py's layers): the tool's own file in the project
("baseline"), callboard.toml for what has no place in a file of the tool's ("project"), callboard.local.toml ("mine") and
my standard ("standard"). Before a run, each of callboard's saved ones is held up against the option it's for (its kind,
its choices): one that isn't one the tool takes is left out of the run (toolsettings reads only what fits) and said,
never passed over quietly; so is one callboard.toml says of a tool that has a file of its own (the project's settings
for it are that file's alone), and one this computer's file sets looser than the project's (it can only tighten). After a run, a
tool that didn't start is asked why: where it said its settings were the reason, that's said as the setting it was
(the option, its value, where it's saved) and how to fix it, in place of the tool's own last words.

    NAMES               {tool id: the name its checks give it ("Ruff")}: every tool with settings of its own
    saved(cfg, id_)     each of callboard's saved settings that isn't one its tool takes: [Problem]
    explain(...)        why a tool didn't start, where it was a setting: a Problem, else None
    context(rules)      what a run's notices are said from, read once (callboard/checks.py's run)
    review(o, ctx)      a check's outcome with both said (callboard/checks.py's run, each check)
    said_for(...)       the same of a test runner that didn't run (callboard/unittests.py: pytest, go test)
    told(text)          the line of a tool's output that says a setting was the reason, else ""
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from callboard import toolsettings

# Each tool with settings of its own, by the name its checks give it: the one name a finding, a run and a pin share.
# (A tool here and not in toolsettings.OPTIONS, or there and not here, fails the suite: no tool is left out.)
NAMES = {"stylelint": "Stylelint", "eslint": "ESLint", "htmlvalidate": "html-validate", "ruff": "Ruff", "pyright": "pyright",
         "shellcheck": "ShellCheck", "actionlint": "actionlint", "govet": "go vet", "gosec": "gosec", "mypy": "mypy", "flake8": "flake8",
         "pylint": "pylint", "black": "black", "isort": "isort", "pydocstyle": "pydocstyle", "bandit": "bandit",
         "hadolint": "hadolint", "typescript": "TypeScript", "axe": "axe-core", "pages": "Page checks", "python": "pytest", "go": "go test"}
WHERE = {"project": "callboard.toml", "standard": "my standard", "mine": "callboard.local.toml"}

# What a tool says when its settings stopped it: the words every tool here uses for one (each checked against the tool's
# own output at its pin by the suite: tests' test_every_setting_*). Matched a line at a time, without regard to case.
CONFIG_ERRORS = (
    r"unknown (?:field|option|rule|key|setting|selector|flag|value|config|preset|test|profile)",
    r"unknown rule selector", r"flag provided but not defined", r"\billegal\b", r"invalid (?:value|option|literal|configuration|config|setting)",
    r"is not a valid", r"must be (?:one of|a|an)\b", r"expected one of", r"could not find \"", r"failed to load configuration",
    r"no such (?:preset|rule|option|config)", r"unrecognized (?:arguments|option)", r"not a recognized", r"config(?:uration)? error",
    r"error in (?:config|configuration)", r"couldn't parse", r"failed to parse", r"cannot parse", r"invalid choice",
    r"while parsing the following",
)
CONFIG_ERROR = re.compile("|".join(CONFIG_ERRORS), re.I)


@dataclass
class Problem:
    """A saved setting a tool doesn't take: the tool, the option (None: something in its own file callboard doesn't
    offer), the value, where it's saved, what's wrong with it and how to fix it."""
    tool: str
    option: dict | None
    value: object
    layer: str
    said: str
    file: str = ""
    id_: str = ""   # (the integration it's saved under: [<id>])
    said_as: str = ""   # (the name it's saved under, where that isn't the option's own: <name>_drop)

    def where(self) -> str:
        """Where the setting is saved, as a person finds it."""
        return self.file or WHERE.get(self.layer, self.layer)

    def fix(self) -> str:
        """How to fix it: where to change it (the page, and the file)."""
        name = NAMES.get(self.tool, self.tool)
        if self.option is None and not self.file:
            return f"check what {name} is run with (its settings files, and the standards it's held to): a newer {name} may have renamed or removed one of them, and its release notes say"
        if self.option is None:
            return f"correct it in {self.where()} (a newer {name} may have renamed or removed it: its release notes say)"
        page = f"the Integrations page ({name} › {self.option['label']})"
        if self.layer == "baseline":
            return f"change it on {page}, or {self.option['key']} in {self.where()}"
        return f"change or clear it on {page}, or [{self.id_ or '<integration>'}] {self.said_as or self.option['name']} in {self.where()}"

    def setting(self) -> str:
        """The setting as a person knows it: its label, the tool's key for it, its value and where it's saved."""
        if self.option is None:
            return self.where()
        value = ", ".join(str(x) for x in self.value) if isinstance(self.value, list) else ("true" if self.value else "false") if isinstance(self.value, bool) else str(self.value)
        return f"{self.option['label']} ({self.option['key']} = {value}, saved in {self.where()})"

    def notice(self, version: str = "") -> str:
        """The notice for a tool that didn't start: the setting, what the tool said of it, and the fix."""
        name = f"{NAMES.get(self.tool, self.tool)} {version}".strip()
        if self.option is None and not self.file:
            return f"{name} couldn't start with the settings it was run with: {self.said}. To fix: {self.fix()}"
        if self.option is None:
            return f"{name} couldn't start: its settings in {self.where()} have something it doesn't take: {self.said}. To fix: {self.fix()}"
        return f"{name} couldn't start with its setting {self.setting()}: {self.said}. To fix: {self.fix()}"

    def left_out(self) -> str:
        """The notice for a saved setting that was left out of a run, as it isn't one the tool takes."""
        return f"The setting {self.setting()} was left out of this run: {self.said}. To fix: {self.fix()}"


def _tables(cfg) -> list[tuple[str, object]]:
    """callboard's own layers, lowest first, as toolsettings.layers reads them."""
    if cfg is None:
        return []
    out = []
    if not (cfg.local_only or getattr(cfg, "defaults", False)):
        out.append(("project", cfg.own))
    out.append(("mine", cfg.own if cfg.local_only else cfg.local))
    out.append(("standard", cfg.standard))
    return out


def _wrong(option: dict, raw: object) -> str:
    """Why a saved value isn't one the option takes (as its kind and choices say)."""
    if option["kind"] == "toggle":
        return "true or false is wanted"
    if option["kind"] == "choice":
        return "it's one of " + ", ".join(toolsettings.toml_value(c[0]) if isinstance(c[0], bool) else str(c[0]) for c in option["choices"])
    if option["kind"] == "number":
        return "a whole number above 0 is wanted"
    return "a list is wanted, such as [\"a\", \"b\"]"


def saved(cfg, id_: str, own_files: dict | None = None) -> list[Problem]:
    """Each of callboard's saved settings for integration ``id_`` (callboard.toml's, my standard's, callboard.local.toml's)
    that doesn't hold: one that isn't one its tool takes; one callboard.toml says of a tool with a settings file of its
    own (set there); and, with the tools' own files given (``own_files``), one this computer's file sets looser than
    what's under it. Each is left out of the run by toolsettings, and said here."""
    out = []
    alone = cfg is not None and bool(cfg.local_only or getattr(cfg, "defaults", False))
    for layer, table in _tables(cfg):
        got = table.get(id_) if isinstance(table, dict) else None
        if not isinstance(got, dict):
            continue
        file = os.path.basename(getattr(cfg, "local_path", "") or "") if layer == "mine" and not getattr(cfg, "local_only", False) else ""
        for said, raw in got.items():
            name = toolsettings.DROPS.get(said, said)
            if name not in toolsettings.BY_NAME or raw in (None, "", [], False):
                continue
            tool, option = toolsettings.BY_NAME[name]
            held = toolsettings.is_held(tool, option)
            ground = layer == "project" or (alone and layer == "mine" and held)
            if said != name and ground:
                out.append(Problem(tool, option, raw, layer, f"only a file laid over the project's takes one away: here it's {name}, the list itself", file, id_, said))
            elif layer == "project" and not held:
                out.append(Problem(tool, option, raw, layer, f"{NAMES.get(tool, tool)} has a settings file of its own, and the project's settings for it are that file's alone: set {option['key']} there", file, id_))
            elif said == name and option["rule"] == "skips" and not ground:
                out.append(Problem(tool, option, raw, layer, f"a file laid over the project's can take one away ({name}_drop), never add one", file, id_))
            elif toolsettings._value(option, raw) is None:
                out.append(Problem(tool, option, raw, layer, f"it isn't one {NAMES.get(tool, tool)} takes ({_wrong(option, raw)})", file, id_, said))
    if own_files is not None and cfg is not None:
        file = os.path.basename(getattr(cfg, "local_path", "") or "") if not cfg.local_only else ""
        for name, why in toolsettings.looser(cfg, id_, own_files):
            tool, option = toolsettings.BY_NAME[name]
            out.append(Problem(tool, option, toolsettings._said(option, cfg.own if cfg.local_only else cfg.local, id_, over=True), "mine", why, file, id_,
                               name + toolsettings.DROP if option["rule"] == "skips" else ""))
    return out


def told(text: str) -> str:
    """The line of a tool's output that says its settings stopped it, else "": the last such (a tool that says a chain
    of causes says the nearest last), without the run's own "<tool> didn't run:" before it."""
    got = ""
    lines = (text or "").splitlines()
    for n, raw in enumerate(lines):
        bare = re.sub(r"^.{1,40}? didn't run:\s*", "", raw.strip()).removeprefix("Cause:").strip()
        line = re.sub(r"^error\s*:\s*", "", bare, flags=re.I)   # (its word for it: the notice says what kind of thing it is)
        if line and CONFIG_ERROR.search(line):
            after = next((x.strip() for x in lines[n + 1:] if x.strip()), "")
            # (a line that ends in a colon names what it means on the next: pytest's "…the following warning configuration:")
            got = f"{line} {after}" if line.endswith(":") and after and len(after) <= 120 else line
    return got


def _mentions(text: str, word: str, key: bool = False) -> bool:
    """Whether a tool's words name a value (as itself, or as a flag: -composites) or a key (never as part of another:
    select isn't extend-select)."""
    edge = r"[\w-]" if key else r"\w"
    return len(word) > 1 and re.search(rf"(?<!{edge}){re.escape(word)}(?!{edge})", text, re.I) is not None


def explain(tool: str, why: str, found: list[dict], own_files: dict | None = None, id_: str = "") -> Problem | None:
    """Why ``tool`` didn't start (``why``: what it said), where its settings were the reason: the setting it was — one
    of callboard's whose value or key it names (``found``: toolsettings.layers'), else its own file's — else None."""
    said = told(why)
    if not said:
        return None
    said = re.sub(r",? expected one of .*$", "", said)   # (the tool's whole list of what it does take: its docs say it better)
    said = (said if len(said) <= 300 else said[:297] + "...").rstrip(".")
    effect = toolsettings.in_effect(found)
    options = toolsettings.OPTIONS.get(tool, [])
    own, file = (own_files or {}).get(tool) or (None, "")
    for o in options:   # (what the tool's own file says that callboard's reading of it leaves out: a value it doesn't offer)
        raw = toolsettings._dig(own, o["key"]) if isinstance(own, dict) else None
        shared = any(x["key"] == o["key"] and x["name"] != o["name"] and x["name"] in effect for x in options)   # (a key two options read: the one that read it has it)
        if (o["name"] not in effect or "custom" in effect[o["name"]]) and raw not in (None, "", []) and not shared:
            effect[o["name"]] = {"value": raw[0] if isinstance(raw, list) and len(raw) == 1 and o["kind"] == "choice" else raw, "from": "baseline"}

    def values(o: dict) -> list[str]:
        v = (effect.get(o["name"]) or {}).get("value")
        return [str(x) for x in v] if isinstance(v, list) else [] if v is None or isinstance(v, bool) else [str(v)]

    def keys(o: dict) -> list[str]:
        last = o["key"].rsplit(".", 1)[-1]
        flag = re.match(r"^-+[\w-]+", o.get("flag") or "")
        return [o["key"], last, last.replace("-", "_"), last.replace("_", "-"), *([flag[0]] if flag else [])]

    def another(o: dict) -> bool:
        """Whether what it said names a value that isn't one of a list's own: the list's key is run with more than
        the list (Ruff's --extend-select: the standards' rules too), so the value named is someone else's."""
        if o["kind"] != "list":
            return False
        mine = {k.lower() for k in keys(o)} | {v.lower() for v in values(o)}
        quoted = [w for w in re.findall(r"[`'\"]([^`'\"\s]+)[`'\"]", said) if not w.startswith("-")]
        return any(w.lower() not in mine for w in quoted)

    # (a value it names is the surest sign; else a key, only of one that's set: an unset option can't be the reason)
    hit = next((o for o in options if any(_mentions(said, v) for v in values(o))), None) \
        or next((o for o in options if values(o) and any(_mentions(said, k, key=True) for k in keys(o)) and not another(o)), None)
    if hit is None:   # (none of the settings callboard offers: its own file's, where what it said names one, else what it was run with)
        file = file if any(_mentions(said, w, key=True) for w in _words(own)) else "callboard.toml" if tool in toolsettings.HELD else ""
        return Problem(tool, None, None, "baseline", said, file, id_)
    held = effect.get(hit["name"]) or {}
    layer = held.get("from", "baseline")
    named = next((v for v in values(hit) if _mentions(said, v)), None)
    if named is not None and named in (held.get("sources") or {}):   # (a list every layer adds to: the layer the word it names is from)
        layer = held["sources"][named]
    layer = "baseline" if layer == "default" else layer
    return Problem(tool, hit, held.get("value"), layer, said, file if layer == "baseline" else "", id_)


def _words(config: object) -> list[str]:
    """Every key and plain value a tool's own settings say (its file, as read), at any depth."""
    if isinstance(config, dict):
        return [w for k, v in config.items() for w in (str(k), *_words(v))]
    if isinstance(config, list):
        return [w for v in config for w in _words(v)]
    return [str(config)] if isinstance(config, (str, int)) and not isinstance(config, bool) else []


def tool_of(name: str) -> str:
    """A check's tool id, from the name it's run as ("Ruff", "go vet"): "" for a check that isn't one tool's."""
    lower = name.strip().lower()
    return next((k for k, n in NAMES.items() if n.lower() == lower or k == lower), "")


@dataclass
class Context:
    """What a run's notices are said from: its integration, the layers, the tools' own files, and the saved settings
    that don't fit (callboard/checks.py's run reads it once, before its checks)."""
    id_: str = ""
    found: list | None = None
    own_files: dict | None = None
    problems: list | None = None


def context(rules) -> Context:
    """A run's Context (``rules``: its integration's): empty outside a project."""
    from callboard import policy
    if not isinstance(rules, policy.Rules) or not policy.find_file():
        return Context()
    try:
        cfg = policy.Config(policy.find_file())
        from callboard import browsers, checks
        own_files = toolsettings.files(checks.ROOT, browsers.package_of(checks.ROOT, cfg, rules.id))
        return Context(rules.id, toolsettings.layers(cfg, rules.id, own_files), own_files, saved(cfg, rules.id, own_files))
    except (policy.ConfigError, OSError, ValueError):
        return Context(rules.id)


def said_for(tool: str, why: str, ctx: Context) -> str:
    """Why a runner that isn't a check (the unit tests' pytest and go test) didn't run, said as review says a check's:
    the setting and its fix where a setting stopped it, else as it was."""
    if tool not in NAMES:
        return why
    got = explain(tool, why, ctx.found or [], ctx.own_files, ctx.id_)
    return got.notice() if got is not None else why


def review(outcome, ctx: Context):
    """A check's outcome with its settings said (callboard/checks.py's run, for every check): a tool that didn't start
    because of a setting is said as that setting and its fix; each saved setting of its that it doesn't take (left out of
    the run) a warning beside what it found."""
    from callboard.checks import Finding
    tool = tool_of(outcome.tool)
    if not tool:
        return outcome
    if outcome.findings is None:
        got = explain(tool, outcome.why, ctx.found or [], ctx.own_files, ctx.id_)
        if got is not None:
            outcome.why = got.notice(outcome.version)
        return outcome
    for p in ctx.problems or []:
        if p.tool == tool:
            outcome.findings.append(Finding(outcome.tool, "", 0, 0, "warning", p.left_out(), "settings", level="warn"))   # (always said: never held off)
    return outcome
