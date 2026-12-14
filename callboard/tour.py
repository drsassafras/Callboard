#!/usr/bin/env python3
"""The Tour's formulas: what a kind of remote system is to callboard's push — where the files go, and the command for
each step after the copy — as data, one TOML file a system. bin/callboard is the engine (one SSH connection, rsync's
mirror, the board's Sync block); a formula only fills in what differs from one system to the next, so a new system is a
file, not code. A project names its formula and gives what the formula can't work out:

    [tour]                          # callboard.local.toml (this computer's), or callboard.toml
    formula = "home-assistant"      # no formula: truenas-app, as a [tour] table always meant
    host = "192.168.4.104"          # or several, tried in turn: ["192.168.4.104", "ha.tail1234.ts.net"]

    callboard tool tour list        # the formulas here: the ones callboard ships, and this computer's own
    callboard tool tour show        # this project's Tour as it resolves: each setting, each folder copied where, and
                                    # every command a push would run on the remote (nothing is run)
    callboard tool tour show --to nas2   # the same of one of its remotes (--to all: each of them)
    callboard tool tour check FILE  # a formula of your own, held to the format: what's wrong with it, or "ok"

A project that pushes to more than one remote names each ([tour.remotes.<name>]: lower-case letters, digits and -):

    [tour]                          # what every remote shares: each setting here is a remote's unless it says its own
    formula = "truenas-app"         # (a setting only some remotes' formulas have is those remotes' alone)
    paths = ["app", "compose.yaml"]
    default = "nas"                 # the remote a push goes to when none is named (none said: the first one on)
    [tour.remotes.nas]
    app = "myapp"
    dest = "/mnt/tank/apps/myapp"
    [tour.remotes.box]              # another kind of remote: its own formula
    formula = "home-assistant"

    [tour.remotes.nas]              # callboard.local.toml: where each is reached from this computer
    host = "192.168.4.10"

callboard push --to box goes to that one, --to nas,box to each in turn, --to all to every remote that's on (enabled =
false keeps a remote's settings, off).

A formula (callboard/formulas/<id>.toml, shipped; ~/.config/callboard/formulas/<id>.toml, this computer's own, which
a cloned repository can't bring with it):

    [formula]   id, title, about; name: what a push restarts, as the board says it ("{app}", "Home Assistant");
                help: what to look at when a step fails; status: "tested" (run against the systems [tested] names),
                "untested" (shipped, not yet run against a real one) — a formula of this computer's is always "custom";
                logo: a picture of the system (a file of callboard/formulas/logos/, shipped: LOGOS), drawn on the UI's
                Connected to card in place of its name, brand ("TrueNAS", "Home Assistant": the logo's words, and what
                it stands for at the start of the remote's system name); with no logo, the name is said, as it is
    [detect]    files: globs in a project that say this formula fits it (callboard tool tour list marks it)
    [settings]  each setting a project may give in [tour]: its type (what it's held to), a default, or ``from`` and
                ``key`` (read from a JSON file of the project's: a Home Assistant integration's domain is its
                manifest.json's). One with neither must be given. Each has the line beside it on the Integrations
                page (``summary``) and its info button's words, in three parts ([settings.<name>.info]: ``does``, what
                it does; ``when``, when to use it; ``config``, what to give it) — the settings format's (MyStandards'
                SETTINGS.md), held as that format holds every setting's: one with a part missing, too short to explain
                anything, or its name said again, is an error
    [copy]      dest: the folder on the remote; paths: what of the project goes there, each to the same path under
                dest, mirrored (a file gone here is removed there, inside that folder only); exclude; whole = true
                lets "." be a path (the whole project mirrored into dest)
    [shows]     what the UI's Connected to card names as what's pushed (one of several on the remote: the integration,
                not Home Assistant): ``from``, a JSON file of the project's ({setting} filled in), and ``key``, the name's
                key in it; none, or none found, and it's the formula's name ("{app}": the TrueNAS app)
    [shows.remote]  what callboard status reads on the remote for that card, each "<a JSON file there>: <its key>":
                ``version`` (what's installed there), ``id`` (the system's own id: its picture and fingerprint, as a
                Dionysus's are) and ``id_name`` (the name said under its picture)
    [steps.check]     run on the remote after the copy, before anything restarts: a failure stops the push there
    [steps.activate]  the restart (``fallback``: tried when ``run`` fails, sudo's way say)
    [steps.verify]    asked until it answers (``wait`` seconds at most), after the restart: did it come back
                each a ``run`` (a list of words, {setting} filled in — never a shell line), ``says`` (the bar's label),
                ``login_shell`` (run in the remote's login shell: where a tool needs the environment a login sets)
    [setup]     the formula's words for setting its system up, a line each, said as the next steps under a light that
                isn't green: ``ssh`` (where SSH is switched on there and its port shown), ``key`` (where this computer's
                key is pasted), ``dest`` (where the folder is shown), ``web`` (where the web page's port is shown)
    [discover.system] what the Integrations page's look at a remote asks it, to say what system it is: ``run`` (its
                first line of output is shown after ``says``, the system's name), ``fallback``
    [discover.signin] ``users``: the accounts the system has come with, its versions over the years: each offered for
                the SSH user where the sign-in is refused
    [discover.app]    what lists the remote's apps, as JSON (a list of tables, each with a name): ``run``, ``fallback``,
                and ``setting``, the setting that names the app — found there or not, and each one offered for it

Every word a formula puts in a command is held to letters that need no quoting, and every setting to its type's
pattern, so nothing a project or a formula says can be read as an ssh option, a second command, or a path outside its
folder. The vocabulary is closed: a key this file doesn't know is an error, not an extension.
"""

import glob
import json
import os
import re
import sys
import tomllib
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
SHIPPED = os.path.join(HERE, "formulas")
DEFAULT = "truenas-app"   # (a [tour] table with no formula: what it always meant)
STEPS = ("check", "activate", "verify")
OWN_KEYS = ("formula", "enabled")   # (a [tour] table's own keys: the rest are its formula's settings; enabled = false keeps them, off)
# The settings that are this computer's (where the remote is reached from here, and as whom): the Integrations page saves
# them to callboard.local.toml, the rest to the project's callboard.toml.
COMPUTERS = ("host", "user", "port")
REMOTE_KEYS = ("remotes", "default")   # (a [tour] table's own keys where it names its remotes: [tour.remotes.<name>], and the one a push goes to)
ALL = "all"   # (--to all: every remote that's on — never a remote's name)

# What each type of setting is held to (bin/callboard holds the host, user, port, folder and paths again as it reads them).
TYPES: dict[str, str] = {
    "host": r"[A-Za-z0-9][A-Za-z0-9._-]*",
    "user": r"[A-Za-z0-9_][A-Za-z0-9._-]*",
    "port": r"[0-9]{1,5}",
    "path": r"/[A-Za-z0-9._/-]+",                   # (a folder on the remote: absolute, no spaces)
    "name": r"[A-Za-z0-9_][A-Za-z0-9_-]*",          # (one word: an integration's domain)
    "app": r"[a-z0-9][a-z0-9-]*",                   # (a TrueNAS app's name)
    "paths": r"[A-Za-z0-9._][A-Za-z0-9._/-]*",      # (each: a path in the project)
    "patterns": r"[A-Za-z0-9._*?\[\]-][A-Za-z0-9._*?\[\]/-]*",   # (each: an rsync exclude)
}
LISTS = ("paths", "patterns")
WORD = re.compile(r"[A-Za-z0-9_@%+=:,./-]+")        # (a word of a command: nothing a shell reads as its own)
SAID = re.compile(r"(?!')[^\x00-\x1f\"#\\]*")        # (a title, a label: one line, nothing the settings' reader strips)
ID = re.compile(r"[a-z0-9][a-z0-9-]*")
FORMULA_KEYS = {"id", "title", "about", "name", "help", "status", "logo", "brand"}
LOGOS = os.path.join(SHIPPED, "logos")   # (the formulas' logos: callboard's own, never a file a project or this computer brings)
LOGO = re.compile(r"[a-z0-9][a-z0-9-]*\.svg")
# What the Connected to card reads on the remote ([shows.remote]): what's installed there, and the system's own identity
# (its picture and fingerprint, as a Dionysus's), each "<file>: <key>", the first "key": "value" of the file
READS = ("version", "id", "id_name")
READ = re.compile(r"([/{][A-Za-z0-9._/{}-]*): ([A-Za-z_]+)")
STEP_KEYS = {"run", "fallback", "says", "login_shell", "wait"}
SETUP = {"ssh", "key", "dest", "web"}   # (a formula's words for setting its system up, said as a failed light's next steps)
DISCOVER = {"system": {"says", "run", "fallback"}, "app": {"setting", "run", "fallback"}, "signin": {"users"}}   # (what a look at the remote asks it: callboard/discover.py)


# The field a setting of each type gets on the Integrations page (the settings format's kind, and its type where the
# format has one that holds the same; else this file's own pattern for it, and what's said of a value that isn't one).
FIELDS: dict[str, tuple[str, str, str]] = {
    "host": ("list", "host", ""), "port": ("text", "port", ""), "name": ("text", "name", ""),
    "user": ("text", "", "A user's name: letters, digits, . _ and -"),
    "path": ("text", "", "A folder on the remote: it starts with /, and has no spaces"),
    "app": ("text", "", "A TrueNAS app's name: small letters, digits and -"),
    "paths": ("list", "", "Paths in the project: letters, digits, . _ / and -"),
    "patterns": ("list", "", "Patterns as rsync takes them, with no spaces"),
}


def _lib():
    """The settings library (callboard/settingslib), from a run as a script too."""
    try:
        from callboard.settingslib import settingslib
    except ImportError:
        sys.path.insert(0, os.path.dirname(HERE))
        from callboard.settingslib import settingslib
    return settingslib


class FormulaError(ValueError):
    """A formula, or a project's [tour], that can't be used: said as it is."""


def custom_dir() -> str:
    """Where this computer's own formulas are: ~/.config/callboard/formulas (XDG_CONFIG_HOME's, where it's set)."""
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"), "callboard", "formulas")


def _fill(text: str, values: dict[str, Any], where: str) -> str:
    """``text`` with each {setting} filled in from ``values`` (a list's can't be: said)."""
    def one(m: re.Match) -> str:
        k = m.group(1)
        if k not in values:
            raise FormulaError(f"{where}: {{{k}}} isn't one of the formula's settings")
        if isinstance(values[k], list):
            raise FormulaError(f"{where}: {{{k}}} is a list, which a word can't hold")
        return str(values[k])
    return re.sub(r"\{([a-z_]+)\}", one, text)


def check(data: dict, id_: str = "") -> list[str]:
    """What's wrong with a formula as read from its file (nothing: it's well formed). ``id_``: its file's name, which
    its id must be."""
    bad: list[str] = []
    for k in data:
        if k not in ("formula", "detect", "settings", "copy", "steps", "tested", "discover", "setup", "shows"):
            bad.append(f"[{k}]: not a table of a formula")
    got = data.get("formula")
    f: dict = got if isinstance(got, dict) else {}
    bad += _formula_problems(f, id_)
    bad += _shows_problems(data)
    got = data.get("settings")
    settings: dict = got if isinstance(got, dict) else {}
    bad += _settings_problems(settings)
    sample = {k: ("x" if not isinstance(s, dict) or s.get("type") not in LISTS else ["x"]) for k, s in settings.items()}
    bad += _copy_problems(data, settings, sample)
    bad += _steps_problems(data, sample)
    detect = data.get("detect", {})
    if not isinstance(detect, dict) or set(detect) - {"files"} or not all(isinstance(x, str) for x in detect.get("files", [])):
        bad.append("[detect] files: a list of globs")
    tested = data.get("tested", {})
    if not isinstance(tested, dict) or set(tested) - {"on", "with"}:
        bad.append("[tested]: on (the systems it was run against) and with (what they need)")
    elif f.get("status") == "tested" and not tested.get("on"):
        bad.append("[formula] status = \"tested\": [tested] on says which systems it was run against")
    setup = data.get("setup", {})
    if not isinstance(setup, dict) or set(setup) - SETUP or not all(isinstance(v, str) and v and SAID.fullmatch(v) for v in setup.values()):
        bad.append(f"[setup]: {', '.join(sorted(SETUP))}, each one line of text, without double quotes, # or \\")
    bad += _discover_problems(data, settings, sample)
    return bad


def _formula_problems(f: dict, id_: str) -> list[str]:
    """What's wrong with a formula's [formula] table: its keys, id, words, status and logo."""
    bad: list[str] = []
    for k in f:
        if k not in FORMULA_KEYS:
            bad.append(f"[formula] {k}: not a key of a formula ({', '.join(sorted(FORMULA_KEYS))})")
    for k in ("id", "title", "name"):
        if not isinstance(f.get(k), str) or not f[k]:
            bad.append(f"[formula] {k}: missing")
    if isinstance(f.get("id"), str) and (not ID.fullmatch(f["id"]) or (id_ and f["id"] != id_)):
        bad.append(f"[formula] id = {f['id']!r}: lower-case letters, digits and -, and its file's name" + (f" ({id_})" if id_ else ""))
    for k in ("title", "about", "name", "help", "brand"):
        if k in f and (not isinstance(f[k], str) or not SAID.fullmatch(f[k])):
            bad.append(f"[formula] {k}: one line of text, without double quotes, # or \\")
    if f.get("status", "untested") not in ("tested", "untested"):
        bad.append("[formula] status: \"tested\" or \"untested\"")
    if "logo" in f and (not isinstance(f["logo"], str) or not LOGO.fullmatch(f["logo"]) or not os.path.isfile(os.path.join(LOGOS, f["logo"]))):
        bad.append(f"[formula] logo = {f['logo']!r}: an SVG of callboard/formulas/logos/ (its file's name)")
    if "logo" in f and not f.get("brand"):
        bad.append("[formula] logo: its brand too (the name the logo stands for)")
    return bad


def _shows_problems(data: dict) -> list[str]:
    """What's wrong with a formula's [shows] (where the name it shows is read, here and on the remote)."""
    bad: list[str] = []
    shows = data.get("shows")
    said = {k: v for k, v in shows.items() if k != "remote"} if isinstance(shows, dict) else None
    if shows is not None and (said is None or set(said) != {"from", "key"}
                              or not all(isinstance(v, str) and v and SAID.fullmatch(v) for v in said.values())):
        bad.append("[shows]: from (a JSON file of the project's, {setting} filled in) and key (the name's key in it)")
    reads = shows.get("remote", {}) if isinstance(shows, dict) else {}
    if not isinstance(reads, dict) or set(reads) - set(READS) or not all(isinstance(v, str) and READ.fullmatch(v) for v in reads.values()):
        bad.append(f"[shows.remote]: {', '.join(READS)}, each \"<a JSON file on the remote>: <its key>\" ({{setting}} filled in)")
    return bad


def _settings_problems(settings: dict) -> list[str]:
    """What's wrong with a formula's [settings]: each one's name, type, keys and words, and the SSH connection's."""
    bad: list[str] = []
    for k, s in settings.items():
        if not re.fullmatch(r"[a-z_]+", k) or k == "formula":
            bad.append(f"[settings] {k}: a setting's name is lower-case letters and _ (and not \"formula\")")
        if not isinstance(s, dict) or s.get("type") not in TYPES:
            bad.append(f"[settings] {k}: needs a type ({', '.join(TYPES)})")
            continue
        for key in s:
            if key not in ("type", "label", "default", "from", "key", "summary", "info"):
                bad.append(f"[settings] {k}.{key}: not a key of a setting (type, label, default, from, key, summary, info)")
        # (its info button's words: the settings format's three parts, held as that format holds them)
        said = [s.get("label", ""), s.get("summary", ""), *(s["info"].values() if isinstance(s.get("info"), dict) else [])]
        if not all(isinstance(x, str) and SAID.fullmatch(x) for x in said):
            bad.append(f"[settings] {k}: its summary and each part of its info are one line of text, without double quotes, # or \\")
        else:
            bad += [f"[settings] {k}: {line}" for line in _lib().info_problems({"label": label_of(k, s), "summary": s.get("summary", ""), "kind": FIELDS[s["type"]][0], "info": s.get("info")})]
        if ("from" in s) != ("key" in s) or not all(isinstance(s.get(x, ""), str) for x in ("from", "key")):
            bad.append(f"[settings] {k}: from (a JSON file of the project's) and key (the value's name in it) go together")
        if "default" in s:
            try:
                _held(k, s["type"], s["default"])
            except FormulaError as e:
                bad.append(f"[settings] {k}: its default: {e}")
    for k in ("host", "user", "port"):
        if k not in settings:
            bad.append(f"[settings] {k}: every formula has one (the SSH connection)")
    for k, t in (("host", "host"), ("user", "user"), ("port", "port"), ("web_port", "port")):
        if isinstance(settings.get(k), dict) and settings[k].get("type") != t:
            bad.append(f"[settings] {k}: its type is {t}")
    return bad


def _copy_problems(data: dict, settings: dict, sample: dict) -> list[str]:
    """What's wrong with a formula's [copy]: its keys, and the settings its dest, paths and exclude are filled from."""
    bad: list[str] = []
    copy = data.get("copy")
    if not isinstance(copy, dict):
        bad.append("[copy]: missing (dest, paths)")
    else:
        for k in copy:
            if k not in ("dest", "paths", "exclude", "whole"):
                bad.append(f"[copy] {k}: not a key of the copy (dest, paths, exclude, whole)")
        if not isinstance(copy.get("dest"), str):
            bad.append("[copy] dest: the folder on the remote, as text ({setting}s filled in)")
        paths = copy.get("paths")
        if not (isinstance(paths, str) and re.fullmatch(r"\{[a-z_]+\}", paths)) and not (isinstance(paths, list) and paths and all(isinstance(p, str) for p in paths)):
            bad.append("[copy] paths: a list of paths in the project, or one {setting} that is a list of them")
        if "exclude" in copy and not (isinstance(copy["exclude"], str) or (isinstance(copy["exclude"], list) and all(isinstance(p, str) for p in copy["exclude"]))):
            bad.append("[copy] exclude: a list of patterns, or one {setting} that is a list of them")
        if not isinstance(copy.get("whole", False), bool):
            bad.append("[copy] whole: true or false")
        for k in ("dest", "paths", "exclude"):
            said = copy.get(k)
            for text in ([said] if isinstance(said, str) else said if isinstance(said, list) else []):
                if isinstance(text, str) and not re.fullmatch(r"\{[a-z_]+\}", text):
                    try:
                        _fill(text, sample, f"[copy] {k}")
                    except FormulaError as e:
                        bad.append(str(e))
                elif isinstance(text, str) and text[1:-1] not in settings:
                    bad.append(f"[copy] {k}: {text} isn't one of the formula's settings")
    return bad


def _steps_problems(data: dict, sample: dict) -> list[str]:
    """What's wrong with a formula's [steps]: each step's keys, commands and words."""
    bad: list[str] = []
    steps = data.get("steps", {})
    if not isinstance(steps, dict) or not isinstance(steps.get("activate"), dict):
        bad.append("[steps.activate]: missing (the restart: what makes the remote run what was copied)")
    for name, step in (steps.items() if isinstance(steps, dict) else []):
        if name not in STEPS:
            bad.append(f"[steps.{name}]: not a step ({', '.join(STEPS)})")
            continue
        if not isinstance(step, dict):
            bad.append(f"[steps.{name}]: a table (run, says…)")
            continue
        for k in step:
            if k not in STEP_KEYS or (k == "wait" and name != "verify") or (k == "fallback" and name != "activate"):
                bad.append(f"[steps.{name}] {k}: not a key of this step")
        for k in ("run", "fallback"):
            words = step.get(k, [] if k == "fallback" else None)
            if not isinstance(words, list) or (k == "run" and not words) or not all(isinstance(w, str) and w for w in words):
                bad.append(f"[steps.{name}] {k}: a list of words (the command and its arguments), never a shell line")
                continue
            bad += _words_problems(f"[steps.{name}] {k}", words, sample)
        if "says" in step and (not isinstance(step["says"], str) or not SAID.fullmatch(step["says"])):
            bad.append(f"[steps.{name}] says: one line of text, without double quotes, # or \\")
        if not isinstance(step.get("login_shell", False), bool):
            bad.append(f"[steps.{name}] login_shell: true or false")
        if "wait" in step and (isinstance(step["wait"], bool) or not isinstance(step["wait"], int) or not 0 < step["wait"] <= 900):
            bad.append(f"[steps.{name}] wait: seconds, 1 to 900")
    return bad


def _discover_problems(data: dict, settings: dict, sample: dict) -> list[str]:
    """What's wrong with a formula's [discover]: the system, the app and the sign-in."""
    bad: list[str] = []
    discover = data.get("discover", {})
    for name, d in (discover.items() if isinstance(discover, dict) else [("", None)]):
        if name not in DISCOVER or not isinstance(d, dict) or set(d) - DISCOVER.get(name, set()):
            bad.append(f"[discover.{name}]: system (says, run, fallback), app (setting, run, fallback) or signin (users)")
            continue
        if name == "signin":
            if not isinstance(d.get("users"), list) or not all(isinstance(u, str) and re.fullmatch(TYPES["user"], u) for u in d["users"]):
                bad.append("[discover.signin] users: a list of user names (the accounts the system has had by default)")
            continue
        for k in ("run", "fallback"):
            words = d.get(k, [] if k == "fallback" else None)
            if not isinstance(words, list) or (k == "run" and not words) or not all(isinstance(w, str) and w for w in words):
                bad.append(f"[discover.{name}] {k}: a list of words (the command and its arguments), never a shell line")
                continue
            bad += _words_problems(f"[discover.{name}] {k}", words, sample)
        if name == "system" and (not isinstance(d.get("says"), str) or not d["says"] or not SAID.fullmatch(d["says"])):
            bad.append("[discover.system] says: the system's name, one line of text")
        if name == "app" and d.get("setting") not in settings:
            bad.append("[discover.app] setting: the setting that names the app")
    return bad


def _words_problems(where: str, words: list[str], sample: dict) -> list[str]:
    """What's wrong with a command's words (``where`` names it): each a word a command can take, its {setting}s filled."""
    bad: list[str] = []
    for w in words:
        try:
            if not WORD.fullmatch(_fill(w, sample, where)):
                bad.append(f"{where}: {w!r} has a letter a command's word can't (letters, digits, _ @ % + = : , . / -)")
        except FormulaError as e:
            bad.append(str(e))
    return bad


def read(path: str) -> dict:
    """A formula's file, well formed (FormulaError with what's wrong: every fault, a line each)."""
    try:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise FormulaError(f"{path}: {e}") from None
    bad = check(data, os.path.splitext(os.path.basename(path))[0])
    if bad:
        raise FormulaError(f"{path}:\n  " + "\n  ".join(bad))
    return data


def formulas() -> dict[str, dict]:
    """Every formula here, by id: the shipped ones, and this computer's own (status "custom"; one named as a shipped one
    is isn't taken: the shipped one stands). One that can't be read is kept as {"error": …}, to be said."""
    out: dict[str, dict] = {}
    for folder, custom in ((SHIPPED, False), (custom_dir(), True)):
        for path in sorted(glob.glob(os.path.join(folder, "*.toml"))):
            id_ = os.path.splitext(os.path.basename(path))[0]
            if id_ in out:
                continue
            try:
                data = read(path)
            except FormulaError as e:
                out[id_] = {"error": str(e), "path": path, "custom": custom}
                continue
            data["path"], data["custom"] = path, custom
            if custom:
                data["formula"]["status"] = "custom"
            out[id_] = data
    return out


def logos() -> dict[str, dict]:
    """Each formula's logo, by its id, for the UI's Connected to card: {"svg", "brand"} (the picture as text, the name
    it stands for). A formula with none, or one that can't be read, isn't here: its system's name is said instead."""
    out: dict[str, dict] = {}
    for id_, f in formulas().items():
        said = f.get("formula", {}) if "error" not in f else {}
        if not said.get("logo"):
            continue
        try:
            with open(os.path.join(LOGOS, said["logo"]), encoding="utf-8") as fh:
                out[id_] = {"svg": fh.read().strip(), "brand": said["brand"]}
        except OSError:
            pass
    return out


def formula(id_: object) -> dict:
    """The formula of that id (FormulaError: there's none, or it can't be read)."""
    if not isinstance(id_, str) or not ID.fullmatch(id_):
        raise FormulaError(f"[tour] formula = {id_!r}: a formula's id ('callboard tool tour list')")
    got = formulas().get(id_)
    if got is None:
        raise FormulaError(f"[tour] formula = {id_!r}: no such formula ('callboard tool tour list'; your own go in {custom_dir()})")
    if "error" in got:
        raise FormulaError(got["error"])
    return got


def _held(key: str, type_: str, v: Any) -> Any:
    """A setting's value held to its type: as text (a list's: each as text). What's wrong is said by the setting's name."""
    n = f"the Tour's {key}"
    if type_ == "host" and (isinstance(v, list) or (isinstance(v, str) and re.search(r"[\s,]", v))):
        # (several addresses where the remote may answer — its LAN name, its tailnet one…: each tried in turn, the first
        # that answers is the push's. Said as one line of them, spaces between; the first is the remote's own)
        each = [x for x in re.split(r"[\s,]+", v) if x] if isinstance(v, str) else v
        if not each or not all(isinstance(x, str) for x in each):
            raise FormulaError(f"{n} = {v!r}: a host name or address, or a list of them")
        return " ".join(_held(key, type_, x) for x in each)
    if type_ in LISTS:
        v = v.split() if isinstance(v, str) else v
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            raise FormulaError(f"{n} = {v!r}: a list of {'paths in the project' if type_ == 'paths' else 'patterns'}")
        for x in v:
            if not re.fullmatch(TYPES[type_], x.rstrip("/") or x):
                raise FormulaError(f"{n} entries must be {'paths in the project' if type_ == 'paths' else 'patterns'}, without spaces or quotes: {x}")
            if type_ == "paths" and ".." in x.split("/"):
                raise FormulaError(f"{n} entries must be inside the project (no ..): {x}")
        return [x.rstrip("/") or x for x in v]
    if isinstance(v, bool) or not isinstance(v, (str, int)) or not re.fullmatch(TYPES[type_], str(v)):
        if type_ == "path":
            raise FormulaError(f"{n} must be an absolute path without spaces: '{v}'")
        if type_ == "port":
            raise FormulaError(f"{n} must be a number")
        what = {"host": "a host name or address (letters, digits, . _ -)", "user": "a user name (letters, digits, . _ -)",
                "name": "one word (letters, digits, _ -)", "app": "a TrueNAS app name"}[type_]
        raise FormulaError(f"{n} '{v}' doesn't look like {what}")
    if type_ == "path":
        said = str(v)
        v = re.sub(r"/+", "/", said).rstrip("/")
        if not v:
            raise FormulaError(f"{n} can't be /")
        if any(p in (".", "..") for p in v.split("/")):
            raise FormulaError(f"{n} can't have . or .. in it: '{said}'")
    return str(v)


def _from_file(root: str, key: str, s: dict) -> Any:
    """A setting read from the project (its ``from`` glob's one JSON file, the value at ``key``); None where there's none."""
    found = sorted(glob.glob(os.path.join(root, s["from"])))
    values = []
    for path in found:
        try:
            with open(path, encoding="utf-8") as fh:
                values.append(json.load(fh).get(s["key"]))
        except (OSError, ValueError, AttributeError):
            continue
    values = [v for v in values if v is not None]
    if len(values) > 1:
        raise FormulaError(f"{key}: {len(values)} files here match {s['from']}, so say which: [tour] {key} = …")
    return values[0] if values else None


def remotes(table: dict) -> dict[str, dict]:
    """A [tour] table's remotes, each as a table of its own, by name and in the file's order: what [tour] says for all
    of them (a setting the remote's formula has: one it hasn't is another remote's), under what [tour.remotes.<name>]
    says for that one. A [tour] turned off turns each of them off. A table that names none is one remote, "" its name."""
    if "remotes" not in table:
        return {"": {k: v for k, v in table.items() if k != "default"}}
    said = table["remotes"]
    if not isinstance(said, dict) or not all(isinstance(v, dict) for v in said.values()):
        raise FormulaError("[tour.remotes]: a table for each remote ([tour.remotes.nas])")
    base = {k: v for k, v in table.items() if k not in REMOTE_KEYS}
    out: dict[str, dict] = {}
    for name, own in said.items():
        if not ID.fullmatch(name) or name == ALL:
            raise FormulaError(f"[tour.remotes.{name}]: a remote's name is lower-case letters, digits and - (and not \"{ALL}\", which is every one of them)")
        try:
            has = formula(own.get("formula", base.get("formula", DEFAULT)))["settings"]
        except FormulaError:
            has = None   # (no such formula: said when the remote is held to it, validate)
        one = {k: v for k, v in base.items() if k in OWN_KEYS or has is None or k in has}
        one.update(own)
        if base.get("enabled") is False:
            one["enabled"] = False
        out[name] = one
    return out


def default_remote(table: dict) -> str:
    """The remote a push goes to when none is named: [tour] default, else the first that's set up (else the first). "" for
    a table that names none."""
    if "remotes" not in table:
        return ""
    if isinstance(table.get("default"), str) and table["default"]:
        return table["default"]
    each = remotes(table)
    return next((n for n, t in each.items() if _on(t)), next(iter(each), ""))


def targets(table: dict, to: str = "") -> list[str]:
    """The remotes a command line's ``--to`` names (FormulaError: one that isn't there, or is off): none said, the
    default; "all", each that's on; else the names, commas between them."""
    each = remotes(table)
    if "remotes" not in table:
        if to not in ("", ALL):
            raise FormulaError(f"--to {to}: this project's Tour is one remote, with no name ([tour.remotes.{to}] in callboard.toml or callboard.local.toml names one)")
        return [""]
    on = [n for n, t in each.items() if _on(t)]
    if to == ALL:
        if not on:
            raise FormulaError("--to all: none of this project's remotes is on ([tour.remotes])")
        return on
    names = [n for n in to.split(",") if n] if to else [default_remote(table)]
    for n in names:
        if n not in each:
            raise FormulaError(f"--to {n}: no such remote (this project's: {', '.join(each) or 'none'})")
        if n not in on:
            raise FormulaError(f"--to {n}: that remote is off ([tour.remotes.{n}] enabled = false, or [tour]'s)")
    return list(dict.fromkeys(names))


def set_up(table: dict) -> bool:
    """Whether a project has a Tour: its [tour] names a formula, or gives the app and the folder a TrueNAS Tour always
    needed. With remotes named ([tour.remotes]): any of them that's on."""
    if "remotes" in table:
        try:
            return any(_on(t) for t in remotes(table).values())
        except FormulaError:
            return False   # (said where the file is checked: validate)
    return _one_set_up(table)


def _on(table: dict) -> bool:
    """Whether a remote [tour.remotes] names is on: named there is set up, unless it (or [tour]) says enabled = false."""
    return table.get("enabled") is not False


def _one_set_up(table: dict) -> bool:
    """set_up, of one remote's table."""
    if table.get("enabled") is False:   # (unticked on the Integrations page: its settings kept, nothing pushed or asked)
        return False
    if table.get("formula"):
        return True
    return bool(table.get("app") and table.get("dest"))


def validate(table: dict) -> None:
    """A project's [tour] table held to its formula: each key a setting of it, each value its type (FormulaError). With
    remotes named, each remote's table held to its own formula, and what [tour] says for all of them to the formulas
    that have it (a key none of them has is an error)."""
    if "remotes" not in table:
        if "default" in table:
            raise FormulaError("[tour] default: the remote a push goes to, of those [tour.remotes.<name>] names (there are none here)")
        _validate(table, "[tour]")
        return
    each = remotes(table)
    if not isinstance(table.get("enabled", True), bool):
        raise FormulaError("[tour] enabled: true or false")
    if "default" in table and table["default"] not in each:
        raise FormulaError(f"[tour] default = {table['default']!r}: not one of the remotes ({', '.join(each) or 'none'})")
    for name, one in each.items():
        _validate(one, f"[tour.remotes.{name}]")
    has: dict[str, str] = {}   # (every setting some remote's formula has, and [tour]'s own formula's: its type)
    for fid in [table.get("formula", DEFAULT), *(one.get("formula", DEFAULT) for one in each.values())]:
        for k, s in formula(fid)["settings"].items():
            has.setdefault(k, s["type"])
    for k, v in table.items():
        if k in OWN_KEYS or k in REMOTE_KEYS:
            continue
        if k not in has:
            raise FormulaError(f"[tour] {k}: not a setting of any remote's formula here ({', '.join(['formula', *has])})")
        _held(k, has[k], v)


def _validate(table: dict, where: str) -> None:
    """validate, of one remote's table (``where``: its table's name, as said)."""
    f = formula(table.get("formula", DEFAULT))
    if not isinstance(table.get("enabled", True), bool):
        raise FormulaError(f"{where} enabled: true or false")
    for k in table:   # (a key that isn't one, before what any of them says)
        if k not in OWN_KEYS and k not in f["settings"]:
            raise FormulaError(f"{where} {k}: not a setting of the Tour ({', '.join(['formula', *f['settings']])})")
    for k, v in table.items():
        if k not in OWN_KEYS:
            _held(k, f["settings"][k]["type"], v)


def resolve(table: dict, root: str, remote: str = "") -> dict:
    """A project's Tour, worked out: {"formula", "title", "status", "name", "help", "settings", "hosts", "dest", "paths", "exclude",
    "whole", "steps": {step: {"run": [...], "fallback": [...], "says", "login_shell", "wait"}}, "remote", "others"}. A
    setting is the project's [tour], else read from the project (``from``), else the formula's default; one with none
    of them is said (FormulaError). With remotes named ([tour.remotes]) it's ``remote``'s that's worked out (none said: the default's), "remote" its name and "others" the rest that are on."""
    validate(table)
    if "remotes" not in table:
        if remote:
            targets(table, remote)   # (said: there's no remote of that name)
        return {**_resolve(table, root, "[tour]"), "remote": "", "others": []}
    each = remotes(table)
    name = remote or default_remote(table)
    if name not in each:
        raise FormulaError(f"--to {name}: no such remote (this project's: {', '.join(each) or 'none'})")
    return {**_resolve(each[name], root, f"[tour.remotes.{name}]"), "remote": name,
            "others": [n for n, t in each.items() if n != name and _on(t)]}


def _resolve(table: dict, root: str, said: str) -> dict:
    """resolve, of one remote's table (``said``: its table's name, where a setting it needs is missing)."""
    f = formula(table.get("formula", DEFAULT))
    values: dict[str, Any] = {}
    for k, s in f["settings"].items():
        v = table.get(k)
        if v is None and "from" in s:
            v = _from_file(root, k, s)
        if v is None:
            v = s.get("default")
        if v is None:
            where = f" (read from {s['from']} where the project has one)" if "from" in s else ""
            raise FormulaError(f"the Tour's {k} isn't set: {said} {k} in callboard.toml or callboard.local.toml{where}")
        values[k] = _held(k, s["type"], v)
    hosts = values["host"].split()
    values["host"] = hosts[0]   # (the remote's own address, as its steps and help say it; the others tried after it)
    copy = f["copy"]
    dest = _held("dest", "path", _fill(copy["dest"], values, "[copy] dest"))

    def listed(v: Any, type_: str, what: str) -> list[str]:
        if isinstance(v, str):
            return list(values[v[1:-1]])
        return _held(what, type_, [_fill(x, values, f"[copy] {what}") for x in v])
    paths = listed(copy["paths"], "paths", "paths")
    if not paths:
        raise FormulaError("the Tour copies nothing: [tour] paths is empty")
    if "." in paths and not copy.get("whole"):
        raise FormulaError(f"the {f['formula']['title']} formula never mirrors a whole project into {dest}: paths can't have \".\"")
    steps = {}
    for name, step in f["steps"].items():
        steps[name] = {"run": [_fill(w, values, f"[steps.{name}] run") for w in step["run"]],
                       "fallback": [_fill(w, values, f"[steps.{name}] fallback") for w in step.get("fallback", [])],
                       "says": _fill(step.get("says", ""), values, f"[steps.{name}] says"),
                       "login_shell": bool(step.get("login_shell")), "wait": int(step.get("wait", 0))}
        for w in steps[name]["run"] + steps[name]["fallback"]:
            if not WORD.fullmatch(w):
                raise FormulaError(f"[steps.{name}]: {w!r} isn't a word a command can have")
    meta = f["formula"]
    name = _fill(meta["name"], values, "[formula] name")
    reads = {}
    for k, said in (f.get("shows") or {}).get("remote", {}).items():
        m = READ.fullmatch(said)
        if m:
            reads[k] = [_held(f"[shows.remote] {k}", "path", _fill(m[1], values, f"[shows.remote] {k}")), m[2]]
    return {"formula": meta["id"], "title": meta["title"], "status": meta.get("status", "untested"),
            "name": name, "shows": _shows(f, root, values) or name, "reads": reads, "help": _fill(meta.get("help", ""), values, "[formula] help"),
            "settings": values, "hosts": hosts, "dest": dest, "paths": paths, "exclude": listed(copy.get("exclude", []), "patterns", "exclude"),
            "whole": bool(copy.get("whole")), "steps": steps}


def _shows(f: dict, root: str, values: dict[str, Any]) -> str:
    """What the formula's [shows] reads from the project (a Home Assistant integration's manifest.json name): one line
    of text, at most 80 letters; "" where it has none, or none is found."""
    s = f.get("shows")
    if not s:
        return ""
    try:
        got = _from_file(root, "shows", {"from": _fill(s["from"], values, "[shows] from"), "key": s["key"]})
    except FormulaError:
        return ""
    return got.strip()[:80] if isinstance(got, str) and SAID.fullmatch(got.strip()) else ""


def facts(shared: dict, local: dict, root: str) -> dict:
    """The Tour as the Integrations page shows it: the formulas here (each one's settings: type, default, whether it's
    this computer's), what the project's file and this computer's say, and the Tour as it resolves (``push``: what's copied where and each step's command; else ``error``, said as it is).
    Nothing is run or asked of the remote."""
    table = laid(shared, local)
    listed = []
    for id_, f in formulas().items():
        if "error" in f:
            listed.append({"id": id_, "title": id_, "error": f["error"], "settings": []})
            continue
        m = f["formula"]
        listed.append({"id": id_, "title": m["title"], "about": m.get("about", ""), "status": m.get("status", "untested"),
                       "tested_on": list(f.get("tested", {}).get("on", [])), "fits": fits(f, root),
                       "settings": [{"name": k, "type": s["type"], "list": s["type"] in LISTS, "computer": k in COMPUTERS,
                                     "default": s.get("default"), "from": s.get("from", ""), "id": setting_id(id_, k)} for k, s in f["settings"].items()]})
    out: dict[str, Any] = {"formulas": listed, "default": DEFAULT, "shared": shared, "local": local,
           "set_up": set_up(table), "off": table.get("enabled") is False, "push": None, "error": "", "remotes": [], "default_remote": ""}

    def push(t: dict) -> dict:
        return {"formula": t["formula"], "title": t["title"], "name": t["name"], "dest": t["dest"], "paths": t["paths"], "exclude": t["exclude"],
                "host": t["settings"]["host"], "hosts": t["hosts"], "user": t["settings"]["user"], "port": t["settings"]["port"], "remote": t["remote"],
                "steps": [{"step": n, "says": t["steps"][n]["says"], "run": remote(t["steps"][n], t["steps"][n]["run"]), "wait": t["steps"][n]["wait"]}
                          for n in STEPS if n in t["steps"]]}
    if "remotes" in table:   # (each remote as it resolves, on or off; the page's push the default's)
        try:
            validate(table)
            out["default_remote"] = default_remote(table)
            for name, one in remotes(table).items():
                r: dict[str, Any] = {"name": name, "default": name == out["default_remote"], "on": _on(one), "off": one.get("enabled") is False, "push": None, "error": ""}
                try:
                    r["push"] = push({**_resolve({k: v for k, v in one.items() if k != "enabled"}, root, f"[tour.remotes.{name}]"), "remote": name})
                except FormulaError as e:
                    r["error"] = str(e)
                out["remotes"].append(r)
                if r["default"]:
                    out["push"], out["error"] = r["push"], r["error"]
        except FormulaError as e:
            out["error"] = str(e)
    elif shared or local:
        try:
            out["push"] = push(resolve({k: v for k, v in table.items() if k != "enabled"}, root))
        except FormulaError as e:
            out["error"] = str(e)
    return out


def setting_id(formula_id: str, name: str) -> str:
    """A formula's setting's id among callboard's settings (callboard/settings.py): tour_<formula>_<name>."""
    return f"tour_{formula_id.replace('-', '_')}_{name}"


def label_of(name: str, s: dict) -> str:
    """A formula's setting as the page names it: its ``label`` where it gives one (what it is asked for as: SSH User),
    else its name with spaces (the saved key stays the name either way)."""
    return s.get("label") or name.replace("_", " ")


def tested_says(f: dict) -> str:
    """How far a formula has been tried, as its bubble and the tool say it: supported on which systems (tested there),
    experimental (untested), or this computer's own (custom)."""
    on = f.get("tested", {}).get("on", [])
    status = f["formula"].get("status", "untested")
    return "supported on " + ", ".join(on) if status == "tested" and on else SUPPORT.get(status, status)


SUPPORT = {"tested": "supported", "untested": "experimental"}   # (a formula's status, as it's said to the user)


def said_as(f: dict) -> str:
    """A formula as the Integrations page's picker lists it: its title alone (how far it's been tried is in the
    formula's bubble: tested_says)."""
    if "error" in f:
        return os.path.splitext(os.path.basename(f.get("path", "")))[0] + " \u00b7 can't be read"
    return f["formula"]["title"]


def as_settings(f: dict) -> dict[str, dict]:
    """A formula's settings in the settings format, as callboard/settings.py adds them to callboard's own: each by its
    id (setting_id), in the Tour's group, one for each remote (the tour_remotes set: [tour.remotes.<name>] <name>, and
    [tour] <name> for every remote, or for the one a Tour that names none has), shown while its formula is the one
    picked — every one saved in the local file, as the page keeps a whole remote there (the CLI still reads both)."""
    fid, out = f["formula"]["id"], {}
    for k, s in f["settings"].items():
        kind, type_, says = FIELDS[s["type"]]
        one: dict[str, Any] = {"label": label_of(k, s), "kind": kind, "group": "tour", "each": "tour_remotes", "info": dict(s["info"]),
                               "saved": {"file": "computer", "key": k},   # (the page keeps a whole remote in the local file)
                               "shown_when": {"setting": "tour_formula", "is": fid}}
        if s.get("summary"):
            one["summary"] = s["summary"]
        if type_:
            one["type"] = type_
        else:
            one["pattern"], one["pattern_says"] = TYPES[s["type"]], says
        if "default" in s:
            one["default"] = s["default"]
        elif "from" in s:
            one["default_from"], one["default_says"] = setting_id(fid, k) + "_from", f"Read from {s['from']}"
        else:
            one["required"] = True
        out[setting_id(fid, k)] = one
    return out


def read_from(f: dict, root: str) -> dict:
    """What works out each default of a formula's that's read from a file of the project's, by the name its setting asks
    for it (as_settings' default_from): {name: fn(member)}, None where the project has no such file, or more than one."""
    def reader(k: str, s: dict):
        def read(member: Any = None) -> Any:
            try:
                return _from_file(root, k, s)
            except FormulaError:
                return None
        return read
    return {setting_id(f["formula"]["id"], k) + "_from": reader(k, s) for k, s in f["settings"].items() if "from" in s}


def laid(under: dict, over: dict) -> dict:
    """``over`` laid on ``under`` (this computer's [tour] on the project's): a table into its table — a remote's into
    that remote's — anything else in its place. Neither is changed. As callboard/policy.py lays the two files."""
    out = dict(under)
    for k, v in over.items():
        out[k] = laid(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def shell_lines(t: dict) -> list[str]:
    """A resolved Tour as bin/callboard reads it: KEY=value lines (its own settings' names, and the formula's steps)."""
    s, steps = t["settings"], t["steps"]
    step = lambda name, key: steps.get(name, {}).get(key, "")   # noqa: E731
    out = {"TN_HOST": s["host"], "TN_USER": s["user"], "TN_PORT": s["port"], "TN_APP": t["name"], "TN_WEB_PORT": s.get("web_port", "0"),
           "TN_DEST": t["dest"], "TN_PATHS": " ".join(t["paths"]), "TN_EXCLUDE": " ".join(t["exclude"]),
           "TOUR_FORMULA": t["formula"], "TOUR_TITLE": t["title"], "TOUR_HELP": t["help"],
           "TOUR_HOSTS": " ".join(t.get("hosts") or [s["host"]]), "TOUR_REMOTE": t.get("remote", ""), "TOUR_OTHERS": " ".join(t.get("others", [])),
           "TOUR_CHECK": " ".join(step("check", "run")), "TOUR_CHECK_SAYS": step("check", "says"),
           "TOUR_CHECK_LOGIN": "1" if step("check", "login_shell") else "",
           "TOUR_ACTIVATE": " ".join(step("activate", "run")), "TOUR_FALLBACK": " ".join(step("activate", "fallback")),
           "TOUR_SAYS": step("activate", "says"), "TOUR_ACTIVATE_LOGIN": "1" if step("activate", "login_shell") else "",
           "TOUR_VERIFY": " ".join(step("verify", "run")), "TOUR_VERIFY_SAYS": step("verify", "says"),
           "TOUR_VERIFY_LOGIN": "1" if step("verify", "login_shell") else "", "TOUR_WAIT": str(step("verify", "wait") or 0)}
    for k in READS:   # (what callboard status reads on the remote for the Connected to card: "<file> <key>")
        out["TOUR_READ_" + k.upper()] = " ".join(t.get("reads", {}).get(k, []))
    for k, v in out.items():
        if not SAID.fullmatch(v):
            raise FormulaError(f"the Tour's {k} can't be said on one line: {v!r}")
    return [f"{k}={v}" for k, v in out.items()]


def fits(f: dict, root: str) -> bool:
    """Whether a formula's [detect] finds its files in the project."""
    return any(glob.glob(os.path.join(root, g)) for g in f.get("detect", {}).get("files", []))


def remote(step: dict, words: list[str]) -> str:
    """A step's command as the remote's shell is given it (bin/callboard builds the same from the lines above)."""
    line = " ".join(words)
    return f"sh -l -c '{line}'" if step["login_shell"] else line


def _project_table() -> tuple[dict, str]:
    """This project's [tour] (both files, as callboard/policy.py lays them) and its folder."""
    sys.path.insert(0, os.path.dirname(HERE))
    from callboard import home, policy
    root = home.on_path()
    path = policy.find_file()
    if not path:
        return {}, root
    try:
        return policy.Config(path).table("tour"), root
    except policy.ConfigError as e:
        raise FormulaError(f"callboard.toml: {e}") from None


def main(argv: list[str] | None = None) -> int:
    """``callboard tool tour list | show [--to NAME] | check FILE``."""
    args = list(sys.argv[1:] if argv is None else argv)
    to = ""
    for i, a in enumerate(args):   # (--to nas2, --to=nas2: which remote's, of a project that names them)
        if a == "--to" and i + 1 < len(args):
            to = args[i + 1]
            del args[i:i + 2]
            break
        if a.startswith("--to="):
            to = a[5:]
            del args[i]
            break
    cmd = args[0] if args else "show"
    try:
        if cmd == "list":
            _, root = _project_table()
            for id_, f in formulas().items():
                if "error" in f:
                    print(f"{id_:<18} can't be read:\n  {f['error']}")
                    continue
                m = f["formula"]
                tested = f.get("tested", {})
                on = f" on {', '.join(tested['on'])}" if m["status"] == "tested" and tested.get("on") else ""
                print(f"{id_:<18} {str(SUPPORT.get(m['status'], m['status'])) + on:<28} {m['title']}{' · fits this project' if fits(f, root) else ''}")
                if m.get("about"):
                    print(f"{'':<18} {m['about']}")
            return 0
        if cmd == "check":
            if len(args) != 2:
                print("callboard tool tour check FILE", file=sys.stderr)
                return 2
            read(args[1])
            print(f"{args[1]}: ok")
            return 0
        if cmd == "show":
            table, root = _project_table()

            def show(t: dict) -> None:
                s = t["settings"]
                print((f"{t['remote']}: " if t["remote"] else "") + f"{t['title']} ({t['formula']}, {SUPPORT.get(t['status'], t['status'])}) · {s['user']}@{s['host']} port {s['port']}")
                for k, v in s.items():
                    print(f"  {k} = {' '.join(v) if isinstance(v, list) else v}")
                print("A push, in order (nothing is run here):")
                for p in t["paths"]:
                    print(f"  copy    {p + '/' if p != '.' else './'}  to  {s['host']}:{t['dest']}{'/' + p if p != '.' else ''}/  (mirrored: what's gone here is removed there)")
                if t["exclude"]:
                    print(f"          but for {' '.join(t['exclude'])}")
                for name in STEPS:
                    step = t["steps"].get(name)
                    if not step:
                        continue
                    print(f"  {name:<7} {remote(step, step['run'])}" + (f"  (asked for up to {step['wait']} s)" if step["wait"] else ""))
                    if step["fallback"]:
                        print(f"          else {remote(step, step['fallback'])}")

            if not set_up(table):
                print("Tour isn't set up for this project: give it a [tour] table (formula = …; 'callboard tool tour list') in callboard.toml or callboard.local.toml")
                return 5
            for name in targets(table, to):
                show(resolve(table, root, name))
            return 0
        print(__doc__)
        return 2
    except FormulaError as e:
        print(str(e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool tour", options=("--to=",), commands=("list", "check", "show"))
    sys.exit(main() if _rc is None else _rc)
