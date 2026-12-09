#!/usr/bin/env python3
"""HA Quality Scale: a Home Assistant integration held to Home Assistant's Integration Quality Scale, as one integration
(the catalogue's HA Quality Scale, id ``haquality``), held to the rules callboard.toml gives it at each gate like any check.

    callboard tool haquality [check]     every rule of the tier the project is held to, as its status file and its code stand
    callboard tool haquality init        write the status file (quality_scale.yaml) where there's none: each rule the code
                                         is seen to meet done, the rest to do
    callboard tool haquality scale VERSION   the scale itself, checked: Home Assistant's own list of rules at that release
                                         against callboard/haquality.toml's — a rule added, dropped or moved to another
                                         tier is said, and it exits 1 (what Upkeep asks before it moves the release the
                                         rules were read at: [upkeep] also … check=callboard tool haquality scale {version})

The scale's rules are data (callboard/haquality.toml): each one's tier (bronze, silver, gold, platinum), what it asks, and
the check that reads the code for it where there is one. What the project says of each is its status file, in Home
Assistant's own format, kept in the integration's folder (the one with the manifest.json that names its domain):

    rules:
      config-flow: done
      discovery:
        status: exempt
        comment: There is no network device to discover.
      docs-examples: todo

Each rule of the tier the project is held to ([haquality] tier; not set: bronze, and a tier asks for the ones before it)
is a requirement:

* done: met, and where the rule has a check (CHECKS) the code is read for it — a rule called done that the code doesn't
  meet is said (``not_met``). The code is read as Python (its syntax tree): every entity class and every platform is
  asked, not whether the word appears somewhere; the two rules about the tests' coverage read what the unit tests saved
  (callboard/coverage.py's coverage.json: none saved, or code changed since, isn't met). A rule about the documentation
  is looked for there (the README, and docs/): a section whose heading names it (the rule's ``docs`` words) and that
  says something, and, for the two rules about the fields of setup and of the options, each field's label named
  (the rule's ``fields``: the translations' config or options table) — that it's written up, never how well. A rule
  about how the integration behaves is shown by a test (the rule's ``tests``): one of the project's tests that has
  one of the rule's forms, or that a comment marks as the rule's ("# quality scale: <rule>") — found, never set up.
  A rule with none of these is one only a person can judge: it's taken as the file says it;
* exempt: the rule doesn't apply, with why (its ``comment``); one with no reason is said (``no_reason``), and so is
  one the code contradicts (the rule's ``applies``: "no actions", of an integration that registers one — ``not_met``);
* todo: still to do (``todo``);
* not in the file, or no file at all (``missing``).

An entry that isn't a rule of the scale, or whose status isn't one of the three, is said too (``unknown``). Nothing is
held that no file says: with no rule at a gate, nothing is.

Reported through the common code every check tool uses (callboard/checks.py's run): a requirement for each rule, its
bar counting the ones met. ``init`` commits nothing: it writes the file into the folder, to look at and commit.
"""

from __future__ import annotations

import ast
import json
import os
import re
import sys
import tomllib
from collections.abc import Callable

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import policy  # noqa: E402 — the rules (callboard.toml)

ID = "haquality"   # (the catalogue's entry: callboard/catalog.toml's [haquality])
NAME = "HA Quality Scale"
TIERS = ("bronze", "silver", "gold", "platinum")   # (lowest first: each asks for the ones before it)
STATUSES = ("done", "exempt", "todo")
STATUS_FILE = "quality_scale.yaml"
SCHEMA = policy.Schema("haquality", NAME, {
    "tier": policy.Setting("text", "the tier the integration is held to: bronze, silver, gold or platinum, each asking for the ones before it; not set: bronze",
                           choices=tuple((t, t.capitalize(), t.capitalize(), "its own rules and those of every tier before it") for t in TIERS), unset="Bronze"),
    "not_met": policy.Setting("level", "a rule the status file calls done that the code, the documentation or the tests don't bear out, or calls exempt while the code says it applies", label="A rule isn't as the status file says"),
    "todo": policy.Setting("level", "a rule of the tier still to do", label="A rule is still to do"),
    "missing": policy.Setting("level", "a rule of the tier the status file doesn't list, or no status file at all", label="A rule isn't in the status file"),
    "no_reason": policy.Setting("level", "a rule marked exempt with no comment that says why", label="A rule is exempt with no reason"),
    "unknown": policy.Setting("level", "an entry of the status file that isn't a rule of the scale, or a status that isn't done, exempt or todo",
                              label="A status file entry can't be read"),
}, "A Home Assistant integration held to the Integration Quality Scale: each rule of its tier done, or exempt with why.")
KINDS = ("not_met", "todo", "missing", "no_reason", "unknown")
BAR = "haquality"
MET = "rules met"
FIX = "'callboard tool haquality init' writes one"

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "haquality.toml"), "rb") as _fh:
    RULES: list[dict] = tomllib.load(_fh)["rule"]   # (the scale: each rule's id, tier, asks, check and docs words, in the scale's order)

# The entity platforms an integration may have a file for (sensor.py, light.py…): the ones the rules about entities read.
PLATFORMS = ("ai_task", "air_quality", "alarm_control_panel", "assist_satellite", "binary_sensor", "button", "calendar", "camera", "climate",
             "conversation", "cover", "date", "datetime", "device_tracker", "event", "fan", "geo_location", "humidifier", "image", "lawn_mower",
             "light", "lock", "media_player", "notify", "number", "remote", "scene", "select", "sensor", "siren", "stt", "switch", "text", "time",
             "todo", "tts", "update", "vacuum", "valve", "wake_word", "water_heater", "weather")
SKIPPED = (".git", ".venv", "venv", "node_modules", "__pycache__")   # (folders no check reads)


# ---------------------------------------------------------------- the project's integration
def manifest(folder: str) -> dict:
    """An integration's manifest.json, read: {} where there's none, or it isn't a manifest (no domain)."""
    try:
        with open(os.path.join(folder, "manifest.json"), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) and isinstance(got.get("domain"), str) and got["domain"] else {}


def integration(root: str, named: str = "") -> str:
    """The integration's folder, from the project's root: ``named`` (callboard.toml's [config] package) where that's one,
    else the first of custom_components/'s folders with a manifest.json that names its domain; "" where there's none."""
    if named and manifest(os.path.join(root, named)):
        return named.rstrip("/")
    base = os.path.join(root, "custom_components")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return ""
    return next((f"custom_components/{n}" for n in names if manifest(os.path.join(base, n))), "")


def _text(path: str) -> str:
    """A file's text, "" where it can't be read."""
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError):
        return ""


def _json(path: str) -> dict:
    """A JSON file's table, {} where it can't be read or isn't one."""
    try:
        got = json.loads(_text(path) or "{}")
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


def sources(root: str, pkg: str) -> dict[str, str]:
    """Every Python file of the integration: its path from the project's root, and its text."""
    out = {}
    for dirpath, dirs, names in os.walk(os.path.join(root, pkg)):
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED)
        for n in sorted(names):
            if n.endswith(".py"):
                full = os.path.join(dirpath, n)
                out[os.path.relpath(full, root).replace(os.sep, "/")] = _text(full)
    return out


def platforms(root: str, pkg: str) -> list[str]:
    """The integration's entity platform files (sensor.py, binary_sensor.py…), from the project's root."""
    return [f"{pkg}/{p}.py" for p in PLATFORMS if os.path.isfile(os.path.join(root, pkg, f"{p}.py"))]


def _defines(text: str, name: str) -> bool:
    """Whether that Python defines a function of that name (async or not; a name that starts with it counts: async_step_reauth_confirm)."""
    return re.search(rf"^\s*(?:async\s+)?def\s+{name}", text, re.M) is not None


# ---------------------------------------------------------------- the code, read as Python
def trees(root: str, pkg: str) -> dict[str, ast.Module]:
    """Every Python file of the integration that parses: its path from the project's root, and its syntax tree."""
    out = {}
    for rel, text in sources(root, pkg).items():
        try:
            out[rel] = ast.parse(text)
        except (SyntaxError, ValueError):
            continue
    return out


def _last(node: ast.expr) -> str:
    """An expression's last name: a base class's (``sensor.SensorEntity[T]``: SensorEntity), a call's (``a.b.c()``: c)."""
    while isinstance(node, ast.Subscript):
        node = node.value
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def _dotted(node: ast.expr) -> str:
    """An expression as its dotted name (``hass.services.async_register``), as far as it is one."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def classes(root: str, pkg: str) -> dict[str, tuple[str, ast.ClassDef]]:
    """Every class the integration defines: its name, the file it's in and its node."""
    return {n.name: (rel, n) for rel, tree in trees(root, pkg).items() for n in ast.walk(tree) if isinstance(n, ast.ClassDef)}


def _derives(name: str, suffix: str, known: dict[str, tuple[str, ast.ClassDef]], seen: tuple[str, ...] = ()) -> bool:
    """Whether a class comes, through the integration's own classes, from one of Home Assistant's whose name ends with
    ``suffix`` (Entity: SensorEntity, CoordinatorEntity; Coordinator: DataUpdateCoordinator)."""
    if name not in known:
        return name.endswith(suffix)
    return name not in seen and any(_derives(_last(b), suffix, known, (*seen, name)) for b in known[name][1].bases)


def entities(root: str, pkg: str) -> tuple[dict[str, tuple[str, ast.ClassDef]], list[str]]:
    """The integration's classes, and the names of its entities: each class that comes from one of Home Assistant's
    entity classes and that no other class of the integration is built on (a base of its own isn't an entity by itself)."""
    known = classes(root, pkg)
    based = {_last(b) for _, node in known.values() for b in node.bases}
    return known, [n for n in known if n not in based and _derives(n, "Entity", known)]


def _sets(name: str, attr: str, known: dict[str, tuple[str, ast.ClassDef]], value: object = None, seen: tuple[str, ...] = ()) -> bool:
    """Whether a class, or one of the integration's it's built on, sets an entity attribute: ``_attr_<attr>`` given a
    value in its body or on self (``value``: that very one), or ``<attr>`` defined (a property)."""
    if name not in known or name in seen:
        return False
    node = known[name][1]
    for n in ast.walk(node):
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n.name == attr:
            return True
        if isinstance(n, ast.Assign | ast.AnnAssign) and n.value is not None:
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            named = any(_last(x) == f"_attr_{attr}" for t in targets for x in ast.walk(t) if isinstance(x, ast.Name | ast.Attribute))
            if named and (value is None or (isinstance(n.value, ast.Constant) and n.value.value is value)):
                return True
    return any(_sets(_last(b), attr, known, value, (*seen, name)) for b in node.bases)


def _described(name: str, known: dict[str, tuple[str, ast.ClassDef]], seen: tuple[str, ...] = ()) -> bool:
    """Whether a class, or one of the integration's it's built on, has an entity description (what names it, and
    gives its device class and its category, in one place)."""
    if name not in known or name in seen:
        return False
    node = known[name][1]
    return any(_last(n) == "entity_description" for n in ast.walk(node) if isinstance(n, ast.Name | ast.Attribute)) or any(_described(_last(b), known, (*seen, name)) for b in node.bases)


def _without(root: str, pkg: str, attr: str, value: object = None) -> tuple[str, str]:
    """The entities that don't set that attribute: (their names, the first one's file); ("", "") where each does."""
    known, names = entities(root, pkg)
    short = [n for n in names if not _sets(n, attr, known, value)]
    return (", ".join(short), known[short[0]][0]) if short else ("", "")


def _calls(root: str, pkg: str, ending: str) -> list[tuple[str, int, str]]:
    """Each call of the integration's whose dotted name ends with ``ending``: (its file, its line, the function it's in)."""
    out = []

    def visit(node: ast.AST, rel: str, inside: str) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            inside = node.name
        if isinstance(node, ast.Call) and _dotted(node.func).endswith(ending):
            out.append((rel, node.lineno, inside))
        for kid in ast.iter_child_nodes(node):
            visit(kid, rel, inside)

    for rel, tree in trees(root, pkg).items():
        visit(tree, rel, "")
    return out


def _says(root: str, pkg: str, pattern: str) -> bool:
    """Whether any Python file of the integration has that pattern."""
    return any(re.search(pattern, t) for t in sources(root, pkg).values())


def _strings(root: str, pkg: str) -> dict:
    """The integration's own texts: strings.json where it has one, else translations/en.json (a custom integration's)."""
    return _json(os.path.join(root, pkg, "strings.json")) or _json(os.path.join(root, pkg, "translations", "en.json"))


# ---------------------------------------------------------------- the tests' coverage, as the unit tests saved it
COVERED = 95   # (the scale's bar: more than this share of every module's lines run by the tests)


def covered(root: str, pkg: str) -> tuple[dict[str, float] | None, str]:
    """Each Python file of the integration and the share of its lines the tests ran (100 for one with no code), from
    what the unit tests saved (callboard/coverage.py's coverage.json, in the project's cache): (None, why) where none is
    saved, or the code has changed since."""
    from callboard import home
    again = "'callboard tool unittests' saves it, where the project has a Coverage block"
    try:
        with open(os.path.join(home.cache(root), "coverage.json"), encoding="utf-8") as fh:
            saved = json.load(fh)
        hit, at = saved["hit"], float(saved["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None, f"no coverage of the tests is saved ({again})"
    files = list(sources(root, pkg))
    if any(os.path.getmtime(os.path.join(root, f)) > at for f in files):
        return None, f"the code has changed since the tests' coverage was saved ({again})"
    from callboard.coverage import code_lines
    out = {}
    for f in files:
        try:
            code = code_lines(os.path.join(root, f))
        except (SyntaxError, ValueError):   # (a file that isn't Python as written: none of it counted as run)
            out[f] = 0.0
            continue
        out[f] = 100.0 if not code else 100.0 * len(code & set(hit.get(f, []))) / len(code)
    return out, ""


# ---------------------------------------------------------------- the checks: a rule read from the code
# Each takes the project's root and the integration's folder, and gives ("", "") where the rule is met, else (why it
# isn't, the file to look at). A check reads only what is plainly there or not: what takes judgment has none. One that
# asks something of the entities asks it of each (entities), and is met where the integration has none.
def brands(root: str, pkg: str) -> tuple[str, str]:
    """The integration's own icon: brand/icon.png in its folder."""
    return ("", "") if os.path.isfile(os.path.join(root, pkg, "brand", "icon.png")) else ("there's no brand/icon.png in the integration's folder", f"{pkg}/manifest.json")


def config_flow(root: str, pkg: str) -> tuple[str, str]:
    """A config flow: the manifest says so, and config_flow.py is there."""
    if manifest(os.path.join(root, pkg)).get("config_flow") is not True:
        return 'manifest.json doesn\'t say "config_flow": true', f"{pkg}/manifest.json"
    if not os.path.isfile(os.path.join(root, pkg, "config_flow.py")):
        return "there's no config_flow.py", f"{pkg}/manifest.json"
    return "", ""


def _short(got: dict[str, float], bar: float, full: bool = False) -> str:
    """The files under a bar, said: "sensor.py (91%), light.py (80%)" — ``full``: the bar is every line."""
    low = sorted((f for f, pct in got.items() if (pct < bar if full else pct <= bar)), key=lambda f: (got[f], f))
    return ", ".join(f"{os.path.basename(f)} ({int(got[f])}%)" for f in low[:4]) + (f" and {len(low) - 4} more" if len(low) > 4 else "")


def config_flow_tests(root: str, pkg: str) -> tuple[str, str]:
    """The config flow's tests: a test_config_flow.py somewhere in the project, and every line of config_flow.py run
    by the tests, as their saved coverage says."""
    flow = f"{pkg}/config_flow.py"
    for _dirpath, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIPPED]
        if "test_config_flow.py" in names:
            break
    else:
        return "the project has no test_config_flow.py", flow
    got, why = covered(root, pkg)
    if got is None:
        return why, flow
    low = _short({flow: got[flow]} if flow in got else {}, 100, full=True)
    return (f"the tests don't run every line of {low}", flow) if low else ("", "")


def test_coverage(root: str, pkg: str) -> tuple[str, str]:
    """The tests' coverage: more than 95% of the lines of every module of the integration, as their saved coverage says."""
    got, why = covered(root, pkg)
    if got is None:
        return why, f"{pkg}/manifest.json"
    low = _short(got, COVERED)
    return (f"the tests run {COVERED}% or less of {low}", min(got, key=lambda f: (got[f], f))) if low else ("", "")


def entity_unique_id(root: str, pkg: str) -> tuple[str, str]:
    """A unique ID: every entity sets one (_attr_unique_id, or a unique_id property)."""
    short, file = _without(root, pkg, "unique_id")
    return (f"no unique ID is set by {short} (_attr_unique_id, or a unique_id property)", file) if short else ("", "")


def has_entity_name(root: str, pkg: str) -> tuple[str, str]:
    """has_entity_name: every entity sets it to True."""
    short, file = _without(root, pkg, "has_entity_name", True)
    return (f"_attr_has_entity_name = True isn't set by {short}", file) if short else ("", "")


def runtime_data(root: str, pkg: str) -> tuple[str, str]:
    """Runtime data: the code uses the config entry's runtime_data, and keeps nothing of an entry's in hass.data (what
    every entry shares may still be there: only what's kept by an entry's id is the entry's)."""
    for rel, text in sources(root, pkg).items():
        for n, line in enumerate(text.splitlines(), 1):
            if re.search(r"\bhass\.data\b.*\bentry_id\b", line):
                return f"{os.path.basename(rel)} line {n} keeps an entry's data in hass.data", rel
    if _says(root, pkg, r"\bruntime_data\b"):
        return "", ""
    return "nothing uses the config entry's runtime_data", f"{pkg}/__init__.py"


def config_entry_unloading(root: str, pkg: str) -> tuple[str, str]:
    """Unloading: __init__.py defines async_unload_entry."""
    if _defines(_text(os.path.join(root, pkg, "__init__.py")), "async_unload_entry"):
        return "", ""
    return "__init__.py doesn't define async_unload_entry", f"{pkg}/__init__.py"


def integration_owner(root: str, pkg: str) -> tuple[str, str]:
    """An owner: the manifest's codeowners names at least one."""
    owners = manifest(os.path.join(root, pkg)).get("codeowners")
    return ("", "") if isinstance(owners, list) and owners else ("manifest.json's codeowners names no one", f"{pkg}/manifest.json")


def parallel_updates(root: str, pkg: str) -> tuple[str, str]:
    """PARALLEL_UPDATES: every entity platform file sets it."""
    without = [f for f in platforms(root, pkg) if not re.search(r"^PARALLEL_UPDATES\s*(?::[^=\n]+)?=", _text(os.path.join(root, f)), re.M)]
    return ("", "") if not without else ("PARALLEL_UPDATES isn't set in " + ", ".join(os.path.basename(f) for f in without), without[0])


def _flow_step(root: str, pkg: str, step: str) -> tuple[str, str]:
    """A step of the config flow: config_flow.py defines it."""
    if _defines(_text(os.path.join(root, pkg, "config_flow.py")), step):
        return "", ""
    return f"config_flow.py doesn't define {step}", f"{pkg}/config_flow.py"


def reauthentication_flow(root: str, pkg: str) -> tuple[str, str]:
    """Reauthentication: the config flow has its reauth step."""
    return _flow_step(root, pkg, "async_step_reauth")


def reconfiguration_flow(root: str, pkg: str) -> tuple[str, str]:
    """Reconfiguration: the config flow has its reconfigure step."""
    return _flow_step(root, pkg, "async_step_reconfigure")


def diagnostics(root: str, pkg: str) -> tuple[str, str]:
    """Diagnostics: diagnostics.py gives a config entry's, or a device's; and where it gives the entry's own data
    (what setup was told: where an address or a password is), it redacts (async_redact_data)."""
    text = _text(os.path.join(root, pkg, "diagnostics.py"))
    if not (_defines(text, "async_get_config_entry_diagnostics") or _defines(text, "async_get_device_diagnostics")):
        return "there's no diagnostics.py that defines async_get_config_entry_diagnostics", f"{pkg}/manifest.json"
    if re.search(r"\.data\b|\.as_dict\(\)", text) and "async_redact_data" not in text:
        return "diagnostics.py gives the entry's data with nothing redacted (async_redact_data)", f"{pkg}/diagnostics.py"
    return "", ""


def entity_translations(root: str, pkg: str) -> tuple[str, str]:
    """Entity names translated: the integration's texts have their entity table, every entity is named from it (its
    translation key; or its device class, its entity description, or no name of its own: the device's), and every
    translation key the code names is in that table."""
    table = _strings(root, pkg).get("entity")
    if not table:
        return "neither strings.json nor translations/en.json has an entity table", f"{pkg}/manifest.json"
    known, names = entities(root, pkg)
    short = [n for n in names if not (any(_sets(n, a, known) for a in ("translation_key", "device_class", "name")) or _described(n, known))]
    if short:
        return f"no translated name is given to {', '.join(short)} (_attr_translation_key)", known[short[0]][0]
    keys = {k for of in (table.values() if isinstance(table, dict) else []) if isinstance(of, dict) for k in of}
    for name in names:
        for n in ast.walk(known[name][1]):
            if (isinstance(n, ast.Assign) and any(_last(t) == "_attr_translation_key" for t in n.targets) and isinstance(n.value, ast.Constant)
                    and isinstance(n.value.value, str) and n.value.value not in keys):
                return f"{name}'s translation key {n.value.value} isn't in the texts' entity table", known[name][0]
    return "", ""


def icon_translations(root: str, pkg: str) -> tuple[str, str]:
    """Icons: icons.json has its entity table."""
    return ("", "") if _json(os.path.join(root, pkg, "icons.json")).get("entity") else ("there's no icons.json with an entity table", f"{pkg}/manifest.json")


def strict_typing(root: str, pkg: str) -> tuple[str, str]:
    """Strict typing: the project's mypy settings say strict (pyproject.toml's [tool.mypy], mypy.ini or setup.cfg)."""
    try:
        said = tomllib.loads(_text(os.path.join(root, "pyproject.toml"))).get("tool", {}).get("mypy", {}).get("strict") is True
    except (tomllib.TOMLDecodeError, AttributeError):
        said = False
    if said or any(re.search(r"^\s*strict\s*=\s*[Tt]rue\b", _text(os.path.join(root, f)), re.M) for f in ("mypy.ini", "setup.cfg")):
        return "", ""
    return "mypy isn't set to strict (pyproject.toml's [tool.mypy] strict = true)", "pyproject.toml"


# -- the rules read by what the code uses: that the pattern is there, never that it's everywhere it should be
def _registers(root: str, pkg: str) -> list[tuple[str, int, str]]:
    """Each action the integration registers itself (hass.services.async_register; an entity platform's own aren't these)."""
    return _calls(root, pkg, "services.async_register")


def action_setup(root: str, pkg: str) -> tuple[str, str]:
    """Actions registered when the integration loads: none is registered in async_setup_entry, and __init__.py has
    the async_setup they're registered from. Met where it registers none."""
    made = _registers(root, pkg)
    late = [(rel, line) for rel, line, inside in made if inside == "async_setup_entry"]
    if late:
        return f"{os.path.basename(late[0][0])} line {late[0][1]} registers an action in async_setup_entry", late[0][0]
    if made and not re.search(r"^\s*(?:async\s+)?def\s+async_setup\s*\(", _text(os.path.join(root, pkg, "__init__.py")), re.M):
        return "actions are registered, and __init__.py has no async_setup to register them from", f"{pkg}/__init__.py"
    return "", ""


def action_exceptions(root: str, pkg: str) -> tuple[str, str]:
    """Actions that fail: where it registers actions, the code raises ServiceValidationError or HomeAssistantError."""
    made = _registers(root, pkg)
    if not made or _says(root, pkg, r"\b(ServiceValidationError|HomeAssistantError)\b"):
        return "", ""
    return "actions are registered, and nothing raises ServiceValidationError or HomeAssistantError", made[0][0]


def test_before_setup(root: str, pkg: str) -> tuple[str, str]:
    """Setup that checks first: the code raises ConfigEntryNotReady, ConfigEntryAuthFailed or ConfigEntryError, or
    asks its coordinator for a first refresh (which raises them)."""
    if _says(root, pkg, r"\b(ConfigEntryNotReady|ConfigEntryAuthFailed|ConfigEntryError|async_config_entry_first_refresh)\b"):
        return "", ""
    return "setup raises no ConfigEntryNotReady, ConfigEntryAuthFailed or ConfigEntryError, and asks no coordinator for a first refresh", f"{pkg}/__init__.py"


def unique_config_entry(root: str, pkg: str) -> tuple[str, str]:
    """Not set up twice: the config flow sets a unique ID or aborts on a matching entry, or the manifest allows one entry."""
    if manifest(os.path.join(root, pkg)).get("single_config_entry") is True:
        return "", ""
    if re.search(r"\b(async_set_unique_id|_async_abort_entries_match)\b", _text(os.path.join(root, pkg, "config_flow.py"))):
        return "", ""
    return "config_flow.py neither sets a unique ID (async_set_unique_id) nor aborts on a matching entry (_async_abort_entries_match)", f"{pkg}/config_flow.py"


def entity_unavailable(root: str, pkg: str) -> tuple[str, str]:
    """Unavailable when unreachable: every entity says whether it's available (_attr_available, or an available
    property), or is a coordinator's (CoordinatorEntity: unavailable when its update fails)."""
    known, names = entities(root, pkg)
    short = [n for n in names if not _sets(n, "available", known) and not _derives(n, "CoordinatorEntity", known)]
    return (f"{', '.join(short)} never say they're unavailable (_attr_available, an available property, or a CoordinatorEntity)", known[short[0]][0]) if short else ("", "")


def devices(root: str, pkg: str) -> tuple[str, str]:
    """Devices: every entity gives its device (_attr_device_info, or a device_info property)."""
    short, file = _without(root, pkg, "device_info")
    return (f"no device is given by {short} (_attr_device_info, or a device_info property)", file) if short else ("", "")


def common_modules(root: str, pkg: str) -> tuple[str, str]:
    """Common modules: a coordinator of the integration's is in coordinator.py, and an entity class its entities in
    other files are built on is in entity.py."""
    known = classes(root, pkg)
    for name, (rel, _node) in known.items():
        if _derives(name, "Coordinator", known) and rel != f"{pkg}/coordinator.py":
            return f"the coordinator {name} is in {os.path.basename(rel)}, not coordinator.py", rel
    for name, (rel, _node) in known.items():
        users = {r for r, node in known.values() if name in {_last(b) for b in node.bases}}
        if _derives(name, "Entity", known) and users - {rel} and rel != f"{pkg}/entity.py":
            return f"the base entity {name} is in {os.path.basename(rel)}, not entity.py", rel
    return "", ""


SUBSCRIBES = r"\basync_track_\w+\(|\basync_dispatcher_connect\(|\.async_add_listener\(|\.async_listen\("


def entity_event_setup(root: str, pkg: str) -> tuple[str, str]:
    """Events let go of: where the code subscribes to something (a state's changes, a timer, a dispatcher's signal,
    a coordinator), what it's handed to unsubscribe is kept for when it's removed (async_on_remove, the entry's
    async_on_unload, or an async_will_remove_from_hass). Met where it subscribes to nothing."""
    made = [rel for rel, text in sources(root, pkg).items() if re.search(SUBSCRIBES, text)]
    if not made or _says(root, pkg, r"\basync_on_remove\(|\basync_on_unload\(|def\s+async_will_remove_from_hass\b"):
        return "", ""
    return f"{os.path.basename(made[0])} subscribes to events, and nothing unsubscribes (async_on_remove, async_on_unload or async_will_remove_from_hass)", made[0]


def appropriate_polling(root: str, pkg: str) -> tuple[str, str]:
    """A polling interval chosen: every entity is pushed to (_attr_should_poll = False), is a coordinator's, or is
    in a platform that sets its SCAN_INTERVAL; and a coordinator of the integration's says its update_interval. That
    the interval suits the data is a person's to say."""
    known, names = entities(root, pkg)
    texts = sources(root, pkg)
    short = [n for n in names if not (_sets(n, "should_poll", known, False) or _derives(n, "CoordinatorEntity", known)
                                      or re.search(r"^SCAN_INTERVAL\s*(?::[^=\n]+)?=", texts[known[n][0]], re.M))]
    if short:
        return f"{', '.join(short)} poll at Home Assistant's default, with no interval chosen (SCAN_INTERVAL, a coordinator, or _attr_should_poll = False)", known[short[0]][0]
    for name, (rel, _node) in known.items():
        if _derives(name, "Coordinator", known) and "update_interval" not in texts[rel]:
            return f"the coordinator {name} doesn't say its update_interval", rel
    return "", ""


def _uses(pattern: str, what: str) -> Callable[[str, str], tuple[str, str]]:
    """A check that the integration's code uses something at all: met where any file has ``pattern``, else ``what``."""
    def check(root: str, pkg: str) -> tuple[str, str]:
        return ("", "") if _says(root, pkg, pattern) else (what, f"{pkg}/__init__.py")
    return check


def exception_translations(root: str, pkg: str) -> tuple[str, str]:
    """Translated errors: an exception is raised with its translation_key, and the integration's texts have the
    exceptions table those keys are in."""
    raised = any(isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call) and any(k.arg == "translation_key" for k in n.exc.keywords)
                 for tree in trees(root, pkg).values() for n in ast.walk(tree))
    if not raised:
        return "no exception is raised with a translation_key", f"{pkg}/__init__.py"
    if not _strings(root, pkg).get("exceptions"):
        return "neither strings.json nor translations/en.json has an exceptions table", f"{pkg}/manifest.json"
    return "", ""


DISCOVERED = ("bluetooth", "dhcp", "homekit", "mqtt", "ssdp", "usb", "zeroconf")   # (the manifest's keys that say how it's discovered: each has its config flow step)


def discovery(root: str, pkg: str) -> tuple[str, str]:
    """Discovery: the manifest says how its devices are found, and the config flow has that way's step."""
    ways = [w for w in DISCOVERED if manifest(os.path.join(root, pkg)).get(w)]
    if not ways:
        return "manifest.json names no way its devices are discovered (" + ", ".join(DISCOVERED) + ")", f"{pkg}/manifest.json"
    text = _text(os.path.join(root, pkg, "config_flow.py"))
    without = [w for w in ways if not _defines(text, f"async_step_{w}")]
    return (f"config_flow.py doesn't define async_step_{without[0]}", f"{pkg}/config_flow.py") if without else ("", "")


def discovery_update_info(root: str, pkg: str) -> tuple[str, str]:
    """A known device's new address taken: the config flow aborts a known device with what's new (updates=), or
    updates its entry."""
    if re.search(r"_abort_if_unique_id_configured\([^)]*\bupdates\s*=|\basync_update_entry\b|\basync_update_reload_and_abort\b", _text(os.path.join(root, pkg, "config_flow.py")), re.S):
        return "", ""
    return "config_flow.py never updates a known device's entry (_abort_if_unique_id_configured(updates=…))", f"{pkg}/config_flow.py"


def dependency_transparency(root: str, pkg: str) -> tuple[str, str]:
    """Dependencies in the open: each of the manifest's requirements is a release on PyPI, pinned (name==version) —
    never a URL or a repository. Whether its source and its build are public is a person's to say."""
    odd = [r for r in manifest(os.path.join(root, pkg)).get("requirements") or [] if not (isinstance(r, str) and re.fullmatch(r"[A-Za-z0-9._-]+(\[[^\]]+\])?==[^\s,;@]+", r))]
    return (f"manifest.json's requirement {odd[0]} isn't a pinned release on PyPI (name==version)", f"{pkg}/manifest.json") if odd else ("", "")


CHECKS: dict[str, Callable[[str, str], tuple[str, str]]] = {
    "brands": brands, "config_flow": config_flow, "config_flow_tests": config_flow_tests, "entity_unique_id": entity_unique_id,
    "has_entity_name": has_entity_name, "runtime_data": runtime_data, "config_entry_unloading": config_entry_unloading,
    "integration_owner": integration_owner, "parallel_updates": parallel_updates, "reauthentication_flow": reauthentication_flow,
    "reconfiguration_flow": reconfiguration_flow, "diagnostics": diagnostics, "entity_translations": entity_translations,
    "icon_translations": icon_translations, "strict_typing": strict_typing,
    "test_coverage": test_coverage, "action_setup": action_setup, "action_exceptions": action_exceptions, "test_before_setup": test_before_setup,
    "unique_config_entry": unique_config_entry, "entity_unavailable": entity_unavailable, "devices": devices, "common_modules": common_modules,
    "exception_translations": exception_translations, "discovery": discovery, "discovery_update_info": discovery_update_info,
    "dependency_transparency": dependency_transparency, "entity_event_setup": entity_event_setup, "appropriate_polling": appropriate_polling,
    "entity_category": _uses(r"entity_category\b|\bEntityCategory\b", "nothing gives an entity its category (entity_category)"),
    "entity_device_class": _uses(r"device_class\b", "nothing gives an entity a device class (device_class)"),
    "entity_disabled_by_default": _uses(r"entity_registry_enabled_default\b", "no entity is disabled by default (entity_registry_enabled_default)"),
    "repair_issues": _uses(r"\basync_create_issue\b", "nothing raises a repair issue (async_create_issue)"),
    "stale_devices": _uses(r"\b(async_remove_config_entry_device|async_remove_device|remove_config_entry_id)\b",
                           "nothing removes a device that's gone (async_remove_config_entry_device, or the device registry's own)"),
    "inject_websession": _uses(r"\b(async_get_clientsession|async_create_clientsession|get_async_client|create_async_httpx_client)\b",
                               "nothing takes Home Assistant's web session (async_get_clientsession, or httpx's get_async_client)"),
}


# ---------------------------------------------------------------- an exemption, held to the code
# A rule marked exempt says it doesn't apply here. Where the code plainly says it does, that's said: each of these
# gives why the rule applies ("" where nothing in the code says so — the exemption stands on its comment).
def _asks(root: str, pkg: str, pattern: str) -> bool:
    """Whether the config flow asks for a field of that kind: its constant in config_flow.py, or its key in the texts' config table."""
    return bool(re.search(pattern, _text(os.path.join(root, pkg, "config_flow.py")))) or any(re.search(pattern, k, re.I) for k in labels(root, pkg, "config"))


def _has_entities(root: str, pkg: str) -> str:
    names = entities(root, pkg)[1]
    return f"the integration has entities ({names[0]})" if names else ""


def _has_actions(root: str, pkg: str) -> str:
    made = _registers(root, pkg)
    if made:
        return f"{os.path.basename(made[0][0])} line {made[0][1]} registers an action"
    return "the integration has a services.yaml" if os.path.isfile(os.path.join(root, pkg, "services.yaml")) else ""


def _has_requirements(root: str, pkg: str) -> str:
    needs = manifest(os.path.join(root, pkg)).get("requirements") or []
    return f"manifest.json has a requirement ({needs[0]})" if needs else ""


def _has_file(*names: str) -> Callable[[str, str], str]:
    def applies(root: str, pkg: str) -> str:
        there = [n for n in names if os.path.isfile(os.path.join(root, pkg, n))]
        return f"the integration has a {there[0]}" if there else ""
    return applies


def _always(root: str, pkg: str) -> str:
    return "it's asked of every integration"


APPLIES: dict[str, Callable[[str, str], str]] = {
    "always": _always,
    "actions": _has_actions,
    "entities": _has_entities,
    "requirements": _has_requirements,
    "platforms": lambda root, pkg: f"the integration has an entity platform ({os.path.basename(platforms(root, pkg)[0])})" if platforms(root, pkg) else "",
    "config_flow": lambda root, pkg: "the integration has a config_flow.py" if os.path.isfile(os.path.join(root, pkg, "config_flow.py")) else "",
    "conditions": _has_file("condition.py", "device_condition.py"),
    "triggers": _has_file("trigger.py", "device_trigger.py"),
    "credentials": lambda root, pkg: "setup asks for a password, a key or a token" if _asks(root, pkg, r"CONF_(PASSWORD|API_KEY|TOKEN|ACCESS_TOKEN|CLIENT_SECRET)\b|^(password|api_key|token|access_token)$") else "",
    "address": lambda root, pkg: "setup asks for an address to connect to" if _asks(root, pkg, r"CONF_(HOST|URL|IP_ADDRESS|PORT)\b|^(host|url|ip_address|port)$") else "",
    "discovery": lambda root, pkg: next((f"manifest.json says it's discovered by {w}" for w in DISCOVERED if manifest(os.path.join(root, pkg)).get(w)), ""),
    "devices": lambda root, pkg: "an entity gives its device (device_info)" if _says(root, pkg, r"device_info\b|\bDeviceInfo\(") else "",
    "web": lambda root, pkg: "the code makes web requests of its own (aiohttp, httpx or requests)" if _says(root, pkg, r"\b(aiohttp\.ClientSession|httpx\.(AsyncClient|Client)|requests\.(get|post|Session))\(") else "",
    "exceptions": lambda root, pkg: "the code raises an error people are shown (HomeAssistantError, ServiceValidationError, ConfigEntryNotReady…)"
    if _says(root, pkg, r"\braise\s+(HomeAssistantError|ServiceValidationError|ConfigEntryNotReady|ConfigEntryAuthFailed|ConfigEntryError|UpdateFailed)\b") else "",
}


# ---------------------------------------------------------------- a rule shown by a test
# What a rule asks of how the integration behaves, no reading of its code shows: a test does. A rule with ``tests``
# is met by a test of the project's that has one of its forms (each a line that says it, and the patterns a test
# function has every one of, its name counted), or that a comment marks as the rule's: nothing to set up.
MARK = r"quality[ -]scale:\s*{}\b"   # (a comment on a test, or just above it: "# quality scale: log-when-unavailable")


def proofs(root: str) -> list[tuple[str, str, str]]:
    """The project's tests: (the file, the test's name, its text — with the two lines above it, where a comment may mark it)."""
    out = []
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED)
        for n in sorted(names):
            if not (n.endswith(".py") and (n.startswith("test_") or n.endswith("_test.py"))):
                continue
            rel = os.path.relpath(os.path.join(dirpath, n), root).replace(os.sep, "/")
            text = _text(os.path.join(dirpath, n))
            try:
                tree = ast.parse(text)
            except (SyntaxError, ValueError):
                continue
            lines = text.splitlines()
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test"):
                    first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                    out.append((rel, node.name, "\n".join(lines[max(first - 3, 0):node.end_lineno])))
    return out


def proven(root: str, rule: dict) -> tuple[str, str]:
    """A rule's test, looked for: ("", "") where a test of the project's has one of the rule's forms or is marked as
    its; else (the forms that would count, the first file of tests)."""
    found = proofs(root)
    mark = MARK.format(re.escape(rule["id"]))
    for _rel, _name, text in found:
        if re.search(mark, text, re.I) or any(all(re.search(p, text, re.I) for p in form[1:]) for form in rule["tests"]):
            return "", ""
    forms = [form[0] for form in rule["tests"]] + [f"any test with the comment '# quality scale: {rule['id']}'"]
    return "no test shows it (one would: " + "; or ".join(forms) + ")", found[0][0] if found else ""


def held(root: str, pkg: str, rule: dict) -> tuple[str, str]:
    """A rule called done, held to everything that reads it: its check of the code, or the documentation's; then
    its test, where it's one a test shows. ("", "") met; else (why not, the file to look at)."""
    why, file = CHECKS[rule["check"]](root, pkg) if rule["check"] else documented(root, rule["docs"], pkg, rule.get("fields", "")) if rule.get("docs") else ("", "")
    return (why, file) if why or "tests" not in rule else proven(root, rule)


def read(rule: dict) -> str:
    """How a rule called done is read: code, docs, tests, code+tests; "" one taken on the project's word."""
    return "+".join(w for w, on in (("code", rule["check"]), ("docs", rule.get("docs")), ("tests", "tests" in rule)) if on)


# ---------------------------------------------------------------- the documentation
INTRODUCTION = "(introduction)"   # (a docs word of its own: the README says something before its first section)


def documents(root: str) -> list[str]:
    """The project's documentation, from its root: its README (README.md, .rst or .txt, however it's cased) and the
    Markdown of docs/."""
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    out = [n for n in names if re.fullmatch(r"readme(\.(md|rst|txt))?", n, re.I) and os.path.isfile(os.path.join(root, n))]
    for dirpath, dirs, files in os.walk(os.path.join(root, "docs")):
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED)
        out += [os.path.relpath(os.path.join(dirpath, f), root).replace(os.sep, "/") for f in sorted(files) if f.lower().endswith(".md")]
    return out


def sections(text: str) -> list[tuple[str, int, str]]:
    """A document's sections, in order: (its heading, lowercase; how deep it is: 1 the title's; what it says before the
    next heading). Markdown's headings (# …), and a line underlined with = (1) or - (2) (reStructuredText's, Markdown's)."""
    lines = text.splitlines()
    marks: list[tuple[int, int, str, int]] = []   # (the heading's line, the line its text starts on, the heading, its depth)
    for i, line in enumerate(lines):
        under = lines[i + 1] if i + 1 < len(lines) else ""
        if m := re.match(r"(#{1,6})\s+(.*?)\s*#*\s*$", line):
            marks.append((i, i + 1, m.group(2).strip().lower(), len(m.group(1))))
        elif line.strip() and re.fullmatch(r"(=+|-+)\s*", under) and len(under.strip()) >= 3 and not re.fullmatch(r"(=+|-+)\s*", line):
            marks.append((i, i + 2, line.strip().lower(), 1 if under.startswith("=") else 2))
    ends = [*(m[0] for m in marks[1:]), len(lines)][:len(marks)]
    return [(name, depth, "\n".join(lines[start:end]).strip()) for (_, start, name, depth), end in zip(marks, ends, strict=True)]


def headings(text: str) -> list[str]:
    """A document's headings, lowercase, in order."""
    return [name for name, _, _ in sections(text)]


def introduced(text: str) -> bool:
    """Whether a README says something before its first section: a line of text that is no heading, badge or image,
    after its title and before the next heading."""
    seen = False
    for line in text.splitlines():
        t = line.strip()
        if re.match(r"#{1,6}\s", t):
            if seen:
                return False
            seen = True
        elif t and not re.fullmatch(r"(=+|-+)", t) and not t.startswith(("[![", "![", "<")):
            return True
    return False


FIELDS = {"config": "setup", "options": "options"}   # (a docs rule's ``fields``: the translations' table whose fields the documentation names, and what they're called)


def labels(root: str, pkg: str, table: str) -> dict[str, str]:
    """The fields a flow asks for, as the integration's texts name them: each key of every step's data in that table
    (config: setup's; options: the options flow's), and its label."""
    steps = _strings(root, pkg).get(table, {}).get("step", {}) if pkg else {}
    out: dict[str, str] = {}
    for step in steps.values() if isinstance(steps, dict) else []:
        data = step.get("data") if isinstance(step, dict) else None
        out.update({k: v for k, v in (data.items() if isinstance(data, dict) else []) if isinstance(v, str)})
    return out


def documented(root: str, words: list[str], pkg: str = "", fields: str = "") -> tuple[str, str]:
    """A documentation rule, looked for: ("", "") where a section of the project's documentation has one of ``words``
    in its heading and says something (text of its own, or sections under it) — or, for the introduction, the README
    says something before its first section — and, where the rule names ``fields`` (config or options), the
    documentation names each field that flow asks for, by its label or its key; else (why not, the file to look at)."""
    docs = documents(root)
    if not docs:
        return "the project has no README or docs/ to look in", ""
    if INTRODUCTION in words:
        return ("", "") if introduced(_text(os.path.join(root, docs[0]))) else (f"{docs[0]} says nothing before its first section", docs[0])
    texts = {d: _text(os.path.join(root, d)) for d in docs}
    empty = ""
    for d, text in texts.items():
        found = sections(text)
        for i, (name, depth, body) in enumerate(found):
            if not any(w in name for w in words):
                continue
            if body or (i + 1 < len(found) and found[i + 1][1] > depth):
                break
            empty = empty or d
        else:
            continue
        break
    else:
        if empty:
            return "the section that names it says nothing (the one with: " + ", ".join(words) + ")", empty
        return "no heading of the README or docs/ names it (one with: " + ", ".join(words) + ")", docs[0]
    whole = "\n".join(texts.values()).lower()
    unnamed = [label for key, label in labels(root, pkg, fields).items() if label.lower() not in whole and key.lower() not in whole]
    if unnamed:
        return f"the documentation doesn't name the {FIELDS[fields]} field {unnamed[0]}" + (f", or {len(unnamed) - 1} more" if len(unnamed) > 1 else ""), docs[0]
    return "", ""


# ---------------------------------------------------------------- the status file
def _scalar(text: str) -> str:
    """A YAML value as written on its line: its comment and its quotes taken away."""
    text = text.strip()
    if text[:1] in ("'", '"'):
        end = text.find(text[0], 1)
        return text[1:end] if end > 0 else text[1:]
    return re.sub(r"\s+#.*$", "", text).strip()


def read_status(text: str) -> tuple[dict[str, dict], list[tuple[int, str]]]:
    """A status file read: ({rule: {"status", "comment", "line"}}, [(line, what can't be read there)]). Home Assistant's
    quality_scale.yaml as it's written, and no more of YAML than that: ``rules:``, under it each rule with its status
    beside it (``rule: done``) or in a table of its own (``status:``, and ``comment:`` on its line or as a block below)."""
    rules: dict[str, dict] = {}
    odd: list[tuple[int, str]] = []
    inside, rule, block, depth = False, "", -1, 0
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        indent = len(line) - len(line.lstrip(" "))
        if block >= 0:   # (a comment's block: every line set further in than its key)
            if not line.strip() or indent > block:
                rules[rule]["comment"] = (rules[rule]["comment"] + " " + line.strip()).strip()
                continue
            block = -1
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = re.match(r"([A-Za-z0-9_.-]+)\s*:(?:\s+(.*)|$)", line.strip())
        if not m:
            odd.append((n, f"line {n} isn't a key and its value"))
            continue
        key, value = m.group(1), _scalar(m.group(2) or "")
        if indent == 0:
            inside, rule = key == "rules", ""
        elif not inside:
            continue
        elif not rule or indent <= depth:   # (a rule: as far in as the first one is)
            rule, depth = key, indent
            rules[rule] = {"status": value, "comment": "", "line": n}
        elif key == "status":
            rules[rule]["status"] = value
        elif key == "comment":
            if value[:1] in ("|", ">"):
                block = indent
            else:
                rules[rule]["comment"] = value
    return rules, odd


def tier_rules(tier: str) -> list[dict]:
    """The rules a tier asks for: its own and those of every tier before it, in the scale's order."""
    asked = TIERS[:TIERS.index(tier) + 1]
    return [r for r in RULES if r["tier"] in asked]


def review(root: str, pkg: str, tier: str) -> list[tuple[dict, list[tuple[str, str, str, int]]]]:
    """Each rule of the tier as the project stands: (the rule, [(what's wrong, its kind — not_met, todo, missing,
    no_reason, or unknown for a status that isn't one —, the file to look at, the line)]); no line, met. Last, an entry
    of its own ({"id": the file}) for what else the status file says that can't be read (unknown: an entry that isn't a
    rule of the scale, a line that isn't a key and its value), where there's some."""
    where = f"{pkg}/{STATUS_FILE}"
    said, odd = read_status(_text(os.path.join(root, where)))
    out: list[tuple[dict, list[tuple[str, str, str, int]]]] = []
    for r in tier_rules(tier):
        s = said.get(r["id"])
        lines: list[tuple[str, str, str, int]] = []
        if s is None:
            lines.append((f"{r['id']} isn't in {STATUS_FILE}: {r['asks']}", "missing", where, 0))
        elif s["status"] == "todo":
            lines.append((f"{r['id']} is still to do: {r['asks']}", "todo", where, s["line"]))
        elif s["status"] == "exempt" and not s["comment"]:
            lines.append((f"{r['id']} is exempt with no comment that says why", "no_reason", where, s["line"]))
        elif s["status"] == "exempt" and r.get("applies"):   # (an exemption the code contradicts: the rule applies here)
            why = APPLIES[r["applies"]](root, pkg)
            if why:
                lines.append((f"{r['id']} is marked exempt, but {why}", "not_met", where, s["line"]))
        elif s["status"] == "done" and read(r):
            why, file = held(root, pkg, r)
            if why:
                lines.append((f"{r['id']} is marked done, but {why}", "not_met", file or where, 0))
        elif s["status"] not in STATUSES:
            lines.append((f"{r['id']}: {s['status'] or 'no status'} isn't a status (done, exempt or todo)", "unknown", where, s["line"]))
        out.append((r, lines))
    known = {r["id"] for r in RULES}
    unread = [(f"{name} isn't a rule of the quality scale", "unknown", where, s["line"]) for name, s in said.items() if name not in known]
    unread += [(what, "unknown", where, n) for n, what in odd]
    if unread:
        out.append(({"id": STATUS_FILE, "tier": "", "asks": "", "check": ""}, sorted(unread, key=lambda u: u[3])))
    return out


def reached(root: str, pkg: str) -> str:
    """The highest tier the project meets as it stands (every rule of it and of the tiers before it done or exempt, and
    met where it's checked); "" where it doesn't meet bronze."""
    return _top(review(root, pkg, TIERS[-1]))


def _top(whole: list[tuple[dict, list[tuple[str, str, str, int]]]]) -> str:
    """The highest tier met, of a review of the whole scale (``whole``); "" where bronze isn't."""
    short = {r["tier"] for r, lines in whole if lines and r["tier"]}
    got = ""
    for t in TIERS:
        if t in short:
            break
        got = t
    return got


# ---------------------------------------------------------------- the page
BROKEN = ("not_met", "no_reason")   # (the kinds that say a rule isn't met, whatever the file calls it)


def page(pkg: str, tier: str, whole: list[tuple[dict, list[tuple[str, str, str, int]]]], said: dict[str, dict]) -> dict:
    """What HA Quality Scale's page in the callboard UI draws under the checks' own tiles (devui.html's
    KINDS.haquality), of a review of the whole scale (``whole``) and the status file as read (``said``): each tier —
    how many of its own rules are met, and how it stands (reached, not_met, look: some to look at, or waits: its own
    rules met, a tier below it not; ``needs``: the tiers below with rules of their own to meet, ``asked``: whether the
    project is held to it) —, the highest tier reached, and each rule of the tier the project is held to: what it asks,
    what the file says of it, how a done one was checked (code, docs, tests, code+tests; or word: taken on the project's word), its note
    (an exempt one's why; what's wrong with it, ``bad`` where that's a rule not met) and how it stands (done, exempt
    or its shortfall's kind)."""
    tiers: list[dict] = []
    needs: list[str] = []
    for t in TIERS:
        short = [lines[0][1] for r, lines in whole if r["tier"] == t and lines]
        own = sum(1 for r, _ in whole if r["tier"] == t)
        state = ("not_met" if set(short) & set(BROKEN) else "look") if short else "waits" if needs else "reached"
        tiers.append({"id": t, "name": t.capitalize(), "own": own, "met": own - len(short), "short": len(short), "state": state, "needs": list(needs),
                      "asked": TIERS.index(t) <= TIERS.index(tier)})
        if short:
            needs.append(t.capitalize())
    rules: list[dict] = []
    for r, lines in whole:
        if not r["tier"] or TIERS.index(r["tier"]) > TIERS.index(tier):
            continue
        s = said.get(r["id"]) or {"status": "", "comment": ""}
        kind = lines[0][1] if lines else ""
        note = {"not_met": f"Marked {s['status']}, but " + lines[0][0].partition(f"marked {s['status']}, but ")[2] + "." if kind == "not_met" else "",
                "no_reason": "No comment says why.", "missing": f"Not in {STATUS_FILE}.",
                "unknown": f"{s['status'] or 'No status'}: not a status (done, exempt or todo)."}.get(kind, s["comment"])
        rules.append({"id": r["id"], "tier": r["tier"], "asks": r["asks"], "status": s["status"], "state": kind or s["status"], "note": note, "bad": kind in BROKEN,
                      "how": (read(r) or "word") if s["status"] == "done" else ""})
    return {"kind": ID, "tier": tier, "reached": _top(whole), "file": f"{pkg}/{STATUS_FILE}", "tiers": tiers, "rules": rules}


# ---------------------------------------------------------------- the command
def _project() -> tuple[str, str]:
    """The project here (its root, its integration's folder from it): ("", "") outside a project, (root, "") where
    the project has no Home Assistant integration."""
    found = policy.find_file()
    if not found:
        return "", ""
    root = os.path.dirname(os.path.realpath(found))
    return root, integration(root, str(policy.Config(found).table("config").get("package") or ""))


def check() -> int:
    """``callboard tool haquality``: each rule of the tier the project is held to, a requirement held to the rules the
    project's files give HA Quality Scale at the gate; outside a project, or where there's no integration, said and passed."""
    from callboard import checks
    from callboard.checks import Check, Finding, Outcome
    from callboard.progress import counted

    root, pkg = _project()
    rules = checks.levels(ID) if root else None
    if rules is None:
        return checks.run([], bar=BAR, facts=["no callboard.toml here or above: no integration to hold to the quality scale"])
    if not pkg:
        return checks.run([], bar=BAR, facts=["no Home Assistant integration here (a folder of custom_components with a manifest.json that names its domain)"])
    tier = rules.text("tier").strip().lower() or TIERS[0]
    if tier not in TIERS:
        raise policy.ConfigError(f"[{rules.id}] tier = {tier!r}: one of {', '.join(TIERS)}")
    level = {k: rules.level(k) for k in KINDS}

    def unit(name: str, lines: list[tuple[str, str, str, int]]) -> Check:
        got = [Finding(NAME, file, line, 0, "warning", what, code=name, level=level[kind], rule=kind) for what, kind, file, line in lines]
        return Check(name, lambda: Outcome(NAME, "", got))

    held = f"held to {tier.capitalize()}"
    if not os.path.isfile(os.path.join(root, pkg, STATUS_FILE)):
        none = [(f"there's no {STATUS_FILE} in {pkg}: {FIX}", "missing", f"{pkg}/manifest.json", 0)]
        return checks.run([unit(STATUS_FILE, none)], bar=BAR, rules=rules, met=MET, facts=[held, f"no {STATUS_FILE} yet: {FIX}"],
                          notes=dict.fromkeys(("fail", "warn", "info"), "no status file"))
    whole = review(root, pkg, TIERS[-1])   # (the whole scale, for its page: the tier it's held to is the part the bar counts)
    reqs = [(r, lines) for r, lines in whole if not r["tier"] or TIERS.index(r["tier"]) <= TIERS.index(tier)]
    said, _ = read_status(_text(os.path.join(root, pkg, STATUS_FILE)))
    off = [r["id"] for r, lines in reqs if lines]
    met = [r for r, lines in reqs if r["tier"] and not lines]   # (the rules the bar counts as met: done or exempt, and nothing found against it)

    def stands(status: str, checked: bool = False) -> int:
        """How many of the rules met the file says are that (``checked``: only those read from the code, the docs or the tests)."""
        return sum(1 for r in met if said.get(r["id"], {}).get("status") == status and (read(r) or not checked))
    # (the line under the bar: what needs looking at first, by name — its last facts are the first left off where the
    # board has no room; then the tier, and the rules met by how they're met, so they add up to the bar's count)
    facts = [counted(len(off), "rule") + " to look at: " + ", ".join(off[:3]) + (f" and {len(off) - 3} more" if len(off) > 3 else "")] if off else []
    facts += [held] + ([] if off else [f"meets {_top(whole).capitalize()}"])   # (nothing to look at: the highest tier it meets is said)
    facts += [counted(stands("done"), "rule") + " done", counted(stands("exempt"), "rule") + " exempt",
              counted(stands("done", True), "rule") + " checked in the code, the docs and the tests"]
    return checks.run([unit(r["id"], lines) for r, lines in reqs], bar=BAR, rules=rules, met=MET, facts=facts,
                      notes=dict.fromkeys(("fail", "warn", "info"), "quality scale rules to look at"), more=page(pkg, tier, whole, said))


def starting(root: str, pkg: str) -> str:
    """A status file to start from: every rule of the scale, tier by tier — done where its check finds the code meets
    it, the rest to do (what only a person can judge is theirs to mark done, or exempt with why)."""
    out = ["# Home Assistant's Integration Quality Scale, as this integration stands: each rule done, exempt (with a comment",
           "# that says why) or todo. 'callboard tool haquality' holds the code to it.", "rules:"]
    for t in TIERS:
        out.append(f"  # {t.capitalize()}")
        for r in RULES:
            if r["tier"] == t:
                out.append(f"  {r['id']}: {'done' if r['check'] and not held(root, pkg, r)[0] else 'todo'}")
    return "\n".join(out) + "\n"


def init() -> int:
    """``callboard tool haquality init``: the status file written where the integration has none; one that's there is kept."""
    from callboard.progress import result
    root, pkg = _project()
    if not pkg:
        print(result("no Home Assistant integration here: nothing to write"))
        return 1
    where = os.path.join(root, pkg, STATUS_FILE)
    if os.path.exists(where):
        print(result(f"{pkg}/{STATUS_FILE} is already there: kept as it is"))
        return 0
    text = starting(root, pkg)
    with open(where, "w", encoding="utf-8") as fh:
        fh.write(text)
    done = text.count(": done")
    print(result(f"wrote {pkg}/{STATUS_FILE}", f"{done} of {len(RULES)} rules seen in the code and marked done", "mark the rest done, exempt (with a comment) or todo"))
    return 0


# ---------------------------------------------------------------- the scale itself, against Home Assistant's
# Home Assistant's own list of the scale's rules, at a release: the one hassfest holds its integrations to.
SCALE_URL = "https://raw.githubusercontent.com/home-assistant/core/{version}/script/hassfest/quality_scale.py"
ASK = 30   # (seconds a look at it may take)


def theirs(text: str) -> dict[str, str]:
    """Home Assistant's list, read from that file: each rule's id and its tier (``Rule("brands", ScaledQualityScaleTiers.BRONZE``)."""
    return {name: tier.lower() for name, tier in re.findall(r'Rule\(\s*"([a-z0-9-]+)"\s*,\s*ScaledQualityScaleTiers\.([A-Z]+)', text)}


def moved(their: dict[str, str]) -> list[str]:
    """What Home Assistant's list has that callboard's hasn't, one line each: a rule added, one dropped, one in another tier."""
    ours = {r["id"]: r["tier"] for r in RULES}
    out = [f"{name} is new in Home Assistant's scale ({their[name]}): not in callboard/haquality.toml" for name in their if name not in ours]
    out += [f"{name} is no longer in Home Assistant's scale" for name in ours if name not in their]
    out += [f"{name} is {their[name]} in Home Assistant's scale, {ours[name]} here" for name in ours if name in their and their[name] != ours[name]]
    return out


def _fetch(url: str) -> str:
    """That page's text (a public file of Home Assistant's repository)."""
    import urllib.request
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "callboard"}), timeout=ASK) as r:   # (SCALE_URL: https, a public file)
        return r.read().decode("utf-8")


def scale(version: str, fetch: Callable[[str], str] = _fetch) -> int:
    """``callboard tool haquality scale VERSION``: Home Assistant's list of rules at that release against
    callboard/haquality.toml's. 0 the same; 1 each difference said; 2 its list couldn't be read (not checked)."""
    from callboard.progress import counted, result
    try:
        their = theirs(fetch(SCALE_URL.format(version=version)))
    except (OSError, ValueError) as e:
        print(result(f"Home Assistant's rules at {version} couldn't be read: {e}"))
        return 2
    if not their:
        print(result(f"Home Assistant's rules at {version} couldn't be read: no rule found where its list was"))
        return 2
    diff = moved(their)
    for line in diff:
        print(f"  {line}")
    print(result(f"{counted(len(their), 'rule')} in Home Assistant's scale at {version}", f"{counted(len(diff), 'difference')} from callboard/haquality.toml" if diff else "the same as callboard/haquality.toml"))
    return 1 if diff else 0


def main(args: list[str]) -> int:
    """``callboard tool haquality [check | init | scale VERSION]``."""
    if args[:1] == ["scale"] and len(args) == 2:
        return scale(args[1])
    if args and args not in (["check"], ["init"]):
        print("usage: callboard tool haquality [check | init | scale VERSION]")
        return 2
    try:
        return init() if args == ["init"] else check()
    except policy.ConfigError as e:
        from callboard.progress import result
        print(result(str(e)))
        return policy.BROKEN


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool haquality", options=(), commands=("check", "init", "scale"))
    sys.exit(main(sys.argv[1:]) if _rc is None else _rc)
