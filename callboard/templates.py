"""The shared tests and libraries (templates): code a person keeps once and copies into their projects as it is, kept
in step with the template (callboard/copies.py, as the theme kits are): one of Shared Code's sources (callboard/shared.py).
Each is a folder with a template.toml that says what it is: the person's own, in their MyStandards checkout's
templates/<name>/ (callboard/standard.py's checkout), else the one callboard ships (callboard/templates/<name>/). Every
one is in each project that has Shared Code — but one that says which projects it's for (``fits``: a kind of
integration, as the Home Assistant quality tests are only for a project with HA Quality Scale), which no other project
is asked for: a project leaves one out (or one of its checks) only in its callboard.toml, with the reason, for everyone
to see:

    [templates.<name>]            opt_out = "why the whole of it doesn't apply here"
    [templates.<name>.checks]     <check> = "why that check doesn't apply here"

The project's own tests run the copy, so it holds on GitHub and for everyone; callboard says when a copy isn't there,
was edited, or is behind (callboard tool shared, the Shared Code block), and callboard tool shared sync writes them.

    registry()                each template by name: its template.toml as read, with where it's from
    for_project(root)         the ones that project is asked for: all of them, but those for another kind of project
    build(name)               its files as a copy has them, with the manifest
    opt_outs(root)            what the project leaves out, and why: {name: {"opt_out": "…", "checks": {check: "…"}}}
    state(root, name)         the copy in that project: {"state": "missing" | "edited" | "behind" | "current" |
                              "opted_out", "lines": […], "checks": [{id, about, opt_out}], "unexplained": […]}
    sync(root, name)          the copy written (made, or brought back in step); what changed

What's the project's own (which pages, how to start them) is in the settings file beside the copy, never in it.
"""

from __future__ import annotations

import json
import os
import tomllib

from callboard import copies, memo

SHIPPED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")
FORMAT = 2
SPEC = "template.toml"
FIELDS = {"title": str, "version": int, "about": str, "folder": str, "files": list, "empty": list, "settings": str,
          "settings_start": str, "tool": str, "checks": dict, "needs": dict, "fits": str}


class TemplateError(ValueError):
    """A template.toml that can't be read, or says something a template can't be."""


def _read_spec(folder: str, name: str) -> dict:
    """A template's template.toml, checked: a title, a folder its copy goes in, its files (each in the template)."""
    where = os.path.join(folder, SPEC)
    try:
        with open(where, "rb") as fh:
            spec = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise TemplateError(f"{where}: {e}") from None
    for k, v in spec.items():
        if k not in FIELDS or not isinstance(v, FIELDS[k]):
            raise TemplateError(f"{where}: {k} = {v!r}: {', '.join(FIELDS)} ({k} a {FIELDS.get(k, str).__name__})")
    if not spec.get("title") or not spec.get("folder") or not spec.get("files"):
        raise TemplateError(f"{where}: a template says its title, the folder its copy goes in, and its files")
    if os.path.isabs(spec["folder"]) or ".." in spec["folder"].replace("\\", "/").split("/"):
        raise TemplateError(f"{where}: folder = {spec['folder']!r}: a folder in the project")
    for f in spec["files"]:
        if not isinstance(f, str) or not os.path.isfile(os.path.join(folder, f)):
            raise TemplateError(f"{where}: files: {f!r} isn't in {folder}")
    for k, v in (spec.get("checks") or {}).items():
        if not isinstance(v, str) or not v.strip():
            raise TemplateError(f"{where}: [checks] {k}: what it checks, in a sentence")
    for k, v in (spec.get("needs") or {}).items():
        if k not in (spec.get("checks") or {}) or not (isinstance(v, list) and v and all(isinstance(x, str) and x for x in v)):
            raise TemplateError(f"{where}: [needs] {k}: one of its checks = [the checks it has nothing to check without, \"<template>.<check>\" for another template's]")
    return {"version": 1, "empty": [], "checks": {}, "needs": {}, "about": "", **spec, "name": name}


def _folders() -> dict[str, tuple[str, dict]]:
    """Each template's folder and where it's from: the person's MyStandards first, then what callboard ships."""
    from callboard import standard
    out: dict[str, tuple[str, dict]] = {}
    mine = standard.checkout()
    for base, repo in ((os.path.join(mine, "templates") if mine else "", "MyStandards"), (SHIPPED, "callboard")):
        if not base or not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            here = os.path.join(base, name)
            if name not in out and os.path.isfile(os.path.join(here, SPEC)):
                out[name] = (here, {"repo": repo, "base": os.path.dirname(base) if repo == "MyStandards" else ""})
    return out


@memo.kept
def registry() -> dict[str, dict]:
    """Every template by name, its template.toml as read (with "source": the folder, "from": where that is). One
    whose template.toml can't be read is there with "error" said, so it's never dropped without a word."""
    out = {}
    for name, (here, made_from) in _folders().items():
        try:
            out[name] = {**_read_spec(here, name), "source": here, "from": made_from["repo"]}
        except TemplateError as e:
            out[name] = {"name": name, "title": name, "error": str(e), "source": here, "from": made_from["repo"], "checks": {}}
    return out


def fits(root: str, name: str) -> bool:
    """Whether the template is for the project at ``root``: every one is, but one that names the kind of integration
    it's for (template.toml's ``fits``) where the project's callboard.toml has none of that kind."""
    kind = registry()[name].get("fits")
    if not kind:
        return True
    try:
        with open(os.path.join(root, "callboard.toml"), "rb") as fh:
            ints = tomllib.load(fh).get("integrations")
    except (OSError, tomllib.TOMLDecodeError):
        return False
    return any(isinstance(i, dict) and i.get("kind") == kind for i in (ints.values() if isinstance(ints, dict) else ()))


def for_project(root: str) -> dict[str, dict]:
    """The templates the project at ``root`` is asked for, by name: the registry's, but those for another kind of
    project (one whose template.toml can't be read is there, its error said)."""
    return {name: t for name, t in registry().items() if t.get("error") or fits(root, name)}


def spec(name: str) -> dict:
    """One template's spec (a KeyError where there's none; a TemplateError where its template.toml can't be read)."""
    got = registry()[name]
    if got.get("error"):
        raise TemplateError(got["error"])
    return got


def for_tool(tool: str) -> str:
    """The template that's a check tool's (the page checks: pages), "" where none is."""
    return next((n for n, t in registry().items() if t.get("tool") == tool), "")


def source(name: str) -> tuple[str, dict]:
    """The folder the template is made from, and where that is: the person's MyStandards (with its commit), else callboard's."""
    import subprocess
    here, made_from = _folders()[name]
    if made_from["repo"] != "MyStandards":
        return here, {"repo": "callboard"}
    try:
        got = subprocess.run(["git", "rev-parse", "HEAD"], cwd=made_from["base"], capture_output=True, text=True, timeout=20)
        commit = got.stdout.strip() if got.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        commit = ""
    return here, {"repo": "MyStandards", "commit": commit or "not committed yet"}


def build(name: str) -> tuple[dict[str, bytes], dict]:
    """The template's files as a copy has them ({path: bytes}, its manifest.json among them), and the manifest. Which
    commit it's from isn't in the manifest: a copy is current while its files are, whatever was committed since."""
    t = spec(name)
    out = {}
    for rel in t["files"]:
        with open(os.path.join(t["source"], rel), "rb") as fh:
            out[rel] = fh.read()
    for rel in t["empty"]:   # (made here: an empty file, a Python package's __init__.py)
        out[rel] = b""
    where = "your MyStandards" if t["from"] == "MyStandards" else "callboard"
    settings = f"say what's this project's in {os.path.basename(t['settings'])}, and leave a check out only in callboard.toml, with the reason" \
        if t.get("settings") else "leave it out only in callboard.toml, with the reason"
    manifest = {"about": f"{t['title']}: a copy of a shared test from {where}, written by callboard. Never edit this folder by hand: {settings}.",
                "kind": "template", "name": name, "version": t["version"], "format": FORMAT, "from": {"repo": t["from"]}, "files": copies.digest(out)}
    out[copies.MANIFEST] = (json.dumps(manifest, indent=1) + "\n").encode()
    return out, manifest


def _manifest(folder: str) -> dict | None:
    try:
        with open(os.path.join(folder, copies.MANIFEST), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) and got.get("kind") == "template" and isinstance(got.get("files"), dict) else None


def opt_outs(root: str) -> dict[str, dict]:
    """What the project at ``root`` leaves out of the shared tests, and why, as its callboard.toml's [templates] says:
    {name: {"opt_out": "<reason>" or None, "checks": {check: "<reason>"}}}. A reason left empty is kept as "" (said
    as one with no reason, never taken as one). "leave_out": {what: "<reason>"} too, where it says some (the page
    checks: a CSS selector of what they pass over on every page, [templates.pagechecks.leave_out])."""
    try:
        with open(os.path.join(root, "callboard.toml"), "rb") as fh:
            table = tomllib.load(fh).get("templates")
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    out = {}
    for name, t in (table or {}).items() if isinstance(table, dict) else ():
        if not isinstance(t, dict):
            continue
        reason = t.get("opt_out")
        checks, leave = t.get("checks"), t.get("leave_out")
        checks, leave = checks if isinstance(checks, dict) else {}, leave if isinstance(leave, dict) else {}
        out[name] = {"opt_out": reason.strip() if isinstance(reason, str) else None if reason is None else "",
                     "checks": {k: v.strip() if isinstance(v, str) else "" for k, v in checks.items()},
                     "leave_out": {k: v.strip() if isinstance(v, str) else "" for k, v in leave.items()}}
    return out


def check_table(table: object) -> None:
    """callboard.toml's [templates], checked (callboard/policy.py's check): each a table of opt_out (the reason) and
    checks ({check: the reason}), and for the page checks leave_out ({CSS selector: the reason}: what they pass over); a
    ValueError where it says anything else."""
    if not isinstance(table, dict):
        raise ValueError("[templates]: a table of shared tests, each [templates.<name>]")
    for name, t in table.items():
        if not isinstance(t, dict) or set(t) - {"opt_out", "checks", "leave_out"} or ("leave_out" in t and name != "pagechecks"):
            raise ValueError(f"[templates.{name}]: opt_out = \"<why it doesn't apply here>\", and [templates.{name}.checks] <check> = \"<why>\""
                             + (" (and [templates.pagechecks.leave_out] \"<selector>\" = \"<why>\")" if name == "pagechecks" else ""))
        if "opt_out" in t and (not isinstance(t["opt_out"], str) or not t["opt_out"].strip()):
            raise ValueError(f"[templates.{name}] opt_out: the reason it's left out, in words")
        if "checks" in t and not isinstance(t["checks"], dict):
            raise ValueError(f"[templates.{name}.checks]: a table of checks, each = \"<why it's left out>\"")
        for k, v in (t.get("checks") or {}).items():
            if not isinstance(v, str) or not v.strip():
                raise ValueError(f"[templates.{name}.checks] {k}: the reason that check is left out, in words")
        if "leave_out" in t and not isinstance(t["leave_out"], dict):
            raise ValueError(f"[templates.{name}.leave_out]: a table of CSS selectors, each = \"<why the checks pass over it>\"")
        for k, v in (t.get("leave_out") or {}).items():
            if not isinstance(v, str) or not v.strip():
                raise ValueError(f"[templates.{name}.leave_out] {k}: the reason the checks pass over it, in words")


def _settings(root: str, t: dict) -> dict:
    if not t.get("settings"):
        return {}
    try:
        with open(os.path.join(root, t["settings"]), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def unexplained(root: str, name: str) -> list[str]:
    """The template's checks the project leaves out with no reason recorded: an opt-out with its reason empty, or one
    its settings file leaves out ("probes" naming the others, or "skip") that callboard.toml says no reason for."""
    t = spec(name)
    said = opt_outs(root).get(name, {"opt_out": None, "checks": {}})
    out = []
    if said["opt_out"] == "":
        out.append(f"[templates.{name}] opt_out: no reason recorded")
    if said["opt_out"]:
        return out
    s = _settings(root, t)
    only = s.get("probes") if isinstance(s.get("probes"), list) else None
    skip = s.get("skip") if isinstance(s.get("skip"), list) else []
    for check in t["checks"]:
        reason = said["checks"].get(check)
        if reason == "":
            out.append(f"[templates.{name}.checks] {check}: no reason recorded")
        elif reason is None and ((only is not None and check not in only) or check in skip):
            how = "skip" if check in skip else "probes"
            out.append(f"{t['settings']} leaves {check} out ({how}) with no reason: say why in callboard.toml [templates.{name}.checks]")
    for what, reason in said.get("leave_out", {}).items():
        if reason == "":
            out.append(f"[templates.{name}.leave_out] {what}: no reason recorded")
    for check in said["checks"]:
        if check not in t["checks"]:
            out.append(f"[templates.{name}.checks] {check}: {t['title']} has no such check ({', '.join(t['checks'])})")
    return out


def state(root: str, name: str) -> dict:
    """The copy in the project at ``root``: where it goes and its settings file, its state (missing, edited, behind,
    current, or opted out, with the reason), a line for each file that isn't as it should be, each of its checks with
    the reason it's left out where it is, and what's left out with no reason (``unexplained``)."""
    t = spec(name)
    folder = os.path.join(root, t["folder"])
    said = opt_outs(root).get(name, {"opt_out": None, "checks": {}})
    out = {"name": name, "title": t["title"], "about": t["about"], "folder": t["folder"], "settings": t.get("settings", ""),
           "from": t["from"], "has_settings": bool(t.get("settings")) and os.path.isfile(os.path.join(root, t["settings"])),
           "checks": [{"id": k, "about": v, "opt_out": said["checks"].get(k)} for k, v in t["checks"].items()],
           "opt_out": said["opt_out"], "unexplained": unexplained(root, name)}
    m = _manifest(folder)
    if said["opt_out"]:
        return {**out, "state": "opted_out", "lines": []}
    if m is None:
        return {**out, "state": "missing", "lines": [f"{t['folder']}: not in the project"]}
    bad = copies.edited(folder, m["files"])
    if bad:
        return {**out, "state": "edited", "lines": [f"{t['folder']}/{line}" for line in bad]}
    _, fresh = build(name)
    late = sorted(k for k in set(fresh["files"]) | set(m["files"]) if fresh["files"].get(k) != m["files"].get(k))
    if late:
        where = "your MyStandards" if t["from"] == "MyStandards" else "callboard's template"
        return {**out, "state": "behind", "lines": [f"{t['folder']}/{k}: {where} has moved on" for k in late]}
    return {**out, "state": "current", "lines": []}


def sync(root: str, name: str) -> list[str]:
    """The copy written into the project (and, where it has none, a settings file to start from); what changed."""
    t = spec(name)
    files, _ = build(name)
    changed = copies.write(os.path.join(root, t["folder"]), files)
    if t.get("settings") and not os.path.isfile(os.path.join(root, t["settings"])):
        path = os.path.join(root, t["settings"])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        start = json.loads(t["settings_start"]) if t.get("settings_start") else {}
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(start, indent=1) + "\n")
        changed.append(t["settings"])
    return changed
