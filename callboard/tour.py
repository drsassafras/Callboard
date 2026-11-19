#!/usr/bin/env python3
"""The Tour's formulas: what a kind of remote system is to callboard's push — where the files go, and the command for
each step after the copy — as data, one TOML file a system. bin/callboard is the engine (one SSH connection, rsync's
mirror, the board's Sync block); a formula only fills in what differs from one system to the next, so a new system is a
file, not code. A project names its formula and gives what the formula can't work out:

    [tour]                          # callboard.local.toml (this computer's), or callboard.toml
    formula = "home-assistant"      # no formula: truenas-app, as a [tour] table always meant
    host = "192.168.4.104"

    callboard tool tour list        # the formulas here: the ones callboard ships, and this computer's own
    callboard tool tour show        # this project's Tour as it resolves: each setting, each folder copied where, and
                                    # every command a push would run on the remote (nothing is run)
    callboard tool tour check FILE  # a formula of your own, held to the format: what's wrong with it, or "ok"

A formula (callboard/formulas/<id>.toml, shipped; ~/.config/callboard/formulas/<id>.toml, this computer's own, which
a cloned repository can't bring with it):

    [formula]   id, title, about; name: what a push restarts, as the board says it ("{app}", "Home Assistant");
                help: what to look at when a step fails; status: "tested" (run against the systems [tested] names),
                "untested" (shipped, not yet run against a real one) — a formula of this computer's is always "custom"
    [detect]    files: globs in a project that say this formula fits it (callboard tool tour list marks it)
    [settings]  each setting a project may give in [tour]: its type (what it's held to), a default, or ``from`` and
                ``key`` (read from a JSON file of the project's: a Home Assistant integration's domain is its
                manifest.json's). One with neither must be given
    [copy]      dest: the folder on the remote; paths: what of the project goes there, each to the same path under
                dest, mirrored (a file gone here is removed there, inside that folder only); exclude; whole = true
                lets "." be a path (the whole project mirrored into dest)
    [steps.check]     run on the remote after the copy, before anything restarts: a failure stops the push there
    [steps.activate]  the restart (``fallback``: tried when ``run`` fails, sudo's way say)
    [steps.verify]    asked until it answers (``wait`` seconds at most), after the restart: did it come back
                each a ``run`` (a list of words, {setting} filled in — never a shell line), ``says`` (the bar's label),
                ``login_shell`` (run in the remote's login shell: where a tool needs the environment a login sets)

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
FORMULA_KEYS = {"id", "title", "about", "name", "help", "status"}
STEP_KEYS = {"run", "fallback", "says", "login_shell", "wait"}
# The legacy names of the settings: bin/callboard's own, and its KEY=value files' (.callboard, ~/.config/callboard/config).
SHELL = {"host": "TN_HOST", "user": "TN_USER", "port": "TN_PORT", "app": "TN_APP", "web_port": "TN_WEB_PORT", "dest": "TN_DEST",
         "paths": "TN_PATHS", "exclude": "TN_EXCLUDE"}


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
        if k not in ("formula", "detect", "settings", "copy", "steps", "tested"):
            bad.append(f"[{k}]: not a table of a formula")
    got = data.get("formula")
    f: dict = got if isinstance(got, dict) else {}
    for k in f:
        if k not in FORMULA_KEYS:
            bad.append(f"[formula] {k}: not a key of a formula ({', '.join(sorted(FORMULA_KEYS))})")
    for k in ("id", "title", "name"):
        if not isinstance(f.get(k), str) or not f[k]:
            bad.append(f"[formula] {k}: missing")
    if isinstance(f.get("id"), str) and (not ID.fullmatch(f["id"]) or (id_ and f["id"] != id_)):
        bad.append(f"[formula] id = {f['id']!r}: lower-case letters, digits and -, and its file's name" + (f" ({id_})" if id_ else ""))
    for k in ("title", "about", "name", "help"):
        if k in f and (not isinstance(f[k], str) or not SAID.fullmatch(f[k])):
            bad.append(f"[formula] {k}: one line of text, without double quotes, # or \\")
    if f.get("status", "untested") not in ("tested", "untested"):
        bad.append("[formula] status: \"tested\" or \"untested\"")
    got = data.get("settings")
    settings: dict = got if isinstance(got, dict) else {}
    for k, s in settings.items():
        if not re.fullmatch(r"[a-z_]+", k) or k == "formula":
            bad.append(f"[settings] {k}: a setting's name is lower-case letters and _ (and not \"formula\")")
        if not isinstance(s, dict) or s.get("type") not in TYPES:
            bad.append(f"[settings] {k}: needs a type ({', '.join(TYPES)})")
            continue
        for key in s:
            if key not in ("type", "default", "from", "key"):
                bad.append(f"[settings] {k}.{key}: not a key of a setting (type, default, from, key)")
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
    sample = {k: ("x" if not isinstance(s, dict) or s.get("type") not in LISTS else ["x"]) for k, s in settings.items()}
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
            for w in words:
                try:
                    if not WORD.fullmatch(_fill(w, sample, f"[steps.{name}] {k}")):
                        bad.append(f"[steps.{name}] {k}: {w!r} has a letter a command's word can't (letters, digits, _ @ % + = : , . / -)")
                except FormulaError as e:
                    bad.append(str(e))
        if "says" in step and (not isinstance(step["says"], str) or not SAID.fullmatch(step["says"])):
            bad.append(f"[steps.{name}] says: one line of text, without double quotes, # or \\")
        if not isinstance(step.get("login_shell", False), bool):
            bad.append(f"[steps.{name}] login_shell: true or false")
        if "wait" in step and (isinstance(step["wait"], bool) or not isinstance(step["wait"], int) or not 0 < step["wait"] <= 900):
            bad.append(f"[steps.{name}] wait: seconds, 1 to 900")
    detect = data.get("detect", {})
    if not isinstance(detect, dict) or set(detect) - {"files"} or not all(isinstance(x, str) for x in detect.get("files", [])):
        bad.append("[detect] files: a list of globs")
    tested = data.get("tested", {})
    if not isinstance(tested, dict) or set(tested) - {"on", "with"}:
        bad.append("[tested]: on (the systems it was run against) and with (what they need)")
    elif f.get("status") == "tested" and not tested.get("on"):
        bad.append("[formula] status = \"tested\": [tested] on says which systems it was run against")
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


def formula(id_: str) -> dict:
    """The formula of that id (FormulaError: there's none, or it can't be read)."""
    if not isinstance(id_, str) or not ID.fullmatch(id_):
        raise FormulaError(f"[tour] formula = {id_!r}: a formula's id (callboard tool tour list)")
    got = formulas().get(id_)
    if got is None:
        raise FormulaError(f"[tour] formula = {id_!r}: no such formula (callboard tool tour list; your own go in {custom_dir()})")
    if "error" in got:
        raise FormulaError(got["error"])
    return got


def _held(key: str, type_: str, v: Any) -> Any:
    """A setting's value held to its type: as text (a list's: each as text). What's wrong is said by the setting's name
    as bin/callboard's files always had it (TN_DEST), where it has one."""
    n = SHELL.get(key, key)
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


def set_up(table: dict, legacy: dict[str, str] | None = None) -> bool:
    """Whether a project has a Tour: its [tour] names a formula, or gives (there or in the KEY=value files from before
    it, ``legacy``) the app and the folder a TrueNAS Tour always needed."""
    if table.get("formula"):
        return True
    legacy = legacy or {}
    return bool((table.get("app") or legacy.get("app")) and (table.get("dest") or legacy.get("dest")))


def validate(table: dict) -> None:
    """A project's [tour] table held to its formula: each key a setting of it, each value its type (FormulaError)."""
    f = formula(table.get("formula", DEFAULT))
    for k in table:   # (a key that isn't one, before what any of them says)
        if k != "formula" and k not in f["settings"]:
            raise FormulaError(f"[tour] {k}: not a setting of the Tour ({', '.join(['formula', *f['settings']])})")
    for k, v in table.items():
        if k != "formula":
            _held(k, f["settings"][k]["type"], v)


def resolve(table: dict, root: str, legacy: dict[str, str] | None = None) -> dict:
    """A project's Tour, worked out: {"formula", "title", "status", "name", "help", "settings", "dest", "paths", "exclude",
    "whole", "steps": {step: {"run": [...], "fallback": [...], "says", "login_shell", "wait"}}}. A setting is the
    project's [tour], else the KEY=value files' from before it (``legacy``), else read from the project (``from``),
    else the formula's default; one with none of them is said (FormulaError). The files from before are only a TrueNAS
    Tour's."""
    validate(table)
    f = formula(table.get("formula", DEFAULT))
    # (the KEY=value files are a TrueNAS Tour's, from before formulas: the NAS's host and user there are never another
    # formula's — a Home Assistant box isn't reached as the NAS's admin because a shared file names one)
    legacy = (legacy or {}) if f["formula"]["id"] == DEFAULT else {}
    values: dict[str, Any] = {}
    for k, s in f["settings"].items():
        v = table.get(k)
        if v is None and legacy.get(k):
            v = legacy[k]
        if v is None and "from" in s:
            v = _from_file(root, k, s)
        if v is None:
            v = s.get("default")
        if v is None:
            where = f" (read from {s['from']} where the project has one)" if "from" in s else ""
            if k in ("host", "user", "port"):   # (this computer's, shared by every project: bin/callboard's GLOBAL_CONF)
                conf = os.environ.get("CALLBOARD_CONFIG") or os.path.expanduser("~/.config/callboard/config")
                where += f", or {SHELL.get(k, k)} in {conf} (every project's)"
            raise FormulaError(f"{SHELL.get(k, 'the Tour\'s ' + k)} isn't set: [tour] {k} in callboard.toml or callboard.local.toml{where}")
        values[k] = _held(k, s["type"], v)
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
    return {"formula": meta["id"], "title": meta["title"], "status": meta.get("status", "untested"),
            "name": _fill(meta["name"], values, "[formula] name"), "help": _fill(meta.get("help", ""), values, "[formula] help"),
            "settings": values, "dest": dest, "paths": paths, "exclude": listed(copy.get("exclude", []), "patterns", "exclude"),
            "whole": bool(copy.get("whole")), "steps": steps}


def shell_lines(t: dict) -> list[str]:
    """A resolved Tour as bin/callboard reads it: KEY=value lines (its own settings' names, and the formula's steps)."""
    s, steps = t["settings"], t["steps"]
    step = lambda name, key: steps.get(name, {}).get(key, "")   # noqa: E731
    out = {"TN_HOST": s["host"], "TN_USER": s["user"], "TN_PORT": s["port"], "TN_APP": t["name"], "TN_WEB_PORT": s.get("web_port", "0"),
           "TN_DEST": t["dest"], "TN_PATHS": " ".join(t["paths"]), "TN_EXCLUDE": " ".join(t["exclude"]),
           "TOUR_FORMULA": t["formula"], "TOUR_TITLE": t["title"], "TOUR_HELP": t["help"],
           "TOUR_CHECK": " ".join(step("check", "run")), "TOUR_CHECK_SAYS": step("check", "says"),
           "TOUR_CHECK_LOGIN": "1" if step("check", "login_shell") else "",
           "TOUR_ACTIVATE": " ".join(step("activate", "run")), "TOUR_FALLBACK": " ".join(step("activate", "fallback")),
           "TOUR_SAYS": step("activate", "says"), "TOUR_ACTIVATE_LOGIN": "1" if step("activate", "login_shell") else "",
           "TOUR_VERIFY": " ".join(step("verify", "run")), "TOUR_VERIFY_SAYS": step("verify", "says"),
           "TOUR_VERIFY_LOGIN": "1" if step("verify", "login_shell") else "", "TOUR_WAIT": str(step("verify", "wait") or 0)}
    for k, v in out.items():
        if not SAID.fullmatch(v):
            raise FormulaError(f"the Tour's {k} can't be said on one line: {v!r}")
    return [f"{k}={v}" for k, v in out.items()]


def legacy_env() -> dict[str, str]:
    """What bin/callboard read from the KEY=value files before [tour] (CALLBOARD_TOUR_HOST…): the settings they gave."""
    return {k: os.environ[f"CALLBOARD_TOUR_{k.upper()}"] for k in SHELL if os.environ.get(f"CALLBOARD_TOUR_{k.upper()}")}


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
    """``callboard tool tour list | show | check FILE``."""
    args = list(sys.argv[1:] if argv is None else argv)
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
                print(f"{id_:<18} {m['status'] + on:<28} {m['title']}{' · fits this project' if fits(f, root) else ''}")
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
            if not set_up(table, legacy_env()):
                print("Tour isn't set up for this project: give it a [tour] table (formula = …; callboard tool tour list) in callboard.toml or callboard.local.toml")
                return 5
            t = resolve(table, root, legacy_env())
            s = t["settings"]
            print(f"{t['title']} ({t['formula']}, {t['status']}) · {s['user']}@{s['host']} port {s['port']}")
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
            return 0
        print(__doc__)
        return 2
    except FormulaError as e:
        print(str(e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool tour", options=(), commands=("list", "check", "show"))
    sys.exit(main() if _rc is None else _rc)
