#!/usr/bin/env python3
"""Shared Code: the code copied from one source into a project and kept in step with it, as one integration (the
catalogue's Shared Code, id ``shared``), held to the rules callboard.toml gives it at each gate like any check.

    callboard tool shared [check]      every copy the project keeps, against its source
    callboard tool shared sync         every copy written as its source has it (made, or brought back in step)

Its sources, each kept by the code that knows it:

* the shared tests and libraries (callboard/templates.py): the person's own, in their MyStandards checkout's
  templates/<name>/, else the ones callboard ships. Every one is in each project that has Shared Code, but one for
  another kind of project (its ``fits``: the Home Assistant quality tests are asked of a project with HA Quality
  Scale only); a project leaves one out (or one of its checks) only in its callboard.toml, with the reason
  ([templates.<name>] opt_out);
* the theme kits (callboard/themekit.py): Dionysus's themes, each kit a folder of the project with a kit's
  manifest.json (``callboard tool themekit sync <folder>`` makes one; ``sync`` here brings each back in step).

Its rules (SCHEMA): ``test_missing`` a shared test the project has no copy of, ``test_edited`` a copy edited by hand,
``test_behind`` a copy its source has moved on from, ``test_uncommitted`` a theme kit made from Dionysus work not
committed yet (it clears itself once Dionysus commits the same), ``no_reason`` one left out with no reason. Nothing is held that no
file says: with no rule at a gate, nothing is.

Reported through the common code every check tool uses (callboard/checks.py's run): a requirement for each copy, its
bar counting the ones current. Nothing is committed: ``sync`` writes into the folder, to look at and commit.
"""

from __future__ import annotations

import os
import sys

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import policy  # noqa: E402 — the rules (callboard.toml)

ID = "shared"   # (the catalogue's entry: callboard/catalog.toml's [shared])
SCHEMA = policy.Schema("shared", "Shared Code", {
    "test_missing": policy.Setting("level", "a shared test or library the project has no copy of", label="A shared copy is missing"),
    "test_edited": policy.Setting("level", "a copy edited by hand: it's no longer what its source keeps", label="A shared copy was edited by hand"),
    "test_behind": policy.Setting("level", "a copy its source (your MyStandards, callboard, Dionysus) has moved on from", label="A shared copy is behind its source"),
    "test_uncommitted": policy.Setting("level", "a theme kit made from Dionysus work not committed there yet: it clears once Dionysus commits the same",
                                       label="A shared copy is from its source's uncommitted work"),
    "no_reason": policy.Setting("level", "a shared test, or one of its checks, left out with no reason recorded in callboard.toml", label="A shared copy is left out with no reason"),
}, "The code copied into the project from one source and kept in step: MyStandards' shared tests and libraries, and Dionysus's theme kits.")
KINDS = ("test_missing", "test_edited", "test_behind", "test_uncommitted", "no_reason")
BAR = "shared"
MET = "shared copies current"
FIX = {"test_missing": "'callboard tool shared sync' writes it",
       "test_edited": "put it back as its source has it ('callboard tool shared sync')",
       "test_behind": "'callboard tool shared sync' brings it up to date",
       "test_uncommitted": "commit that work in Dionysus (nothing to sync again)"}


def templates_of(root: str, seen: list[dict] | None = None) -> list[tuple[str, list[tuple[str, str]]]]:
    """Each shared test or library (callboard/templates.py), as a requirement: (its title and name, [(a line that says
    what's wrong, its rule: test_missing, test_edited, test_behind or no_reason)]). ``seen``: each one's state
    (templates.state, or its name, title and error) added to it, for the page (``page``)."""
    from callboard import templates
    out = []
    for name, t in templates.for_project(root).items():
        label = f"{t['title']} ({name})"
        if t.get("error"):
            out.append((label, [(f"{label}: {t['error']}", "test_missing")]))
            if seen is not None:
                seen.append({"type": "test", "name": name, "title": t["title"], "error": t["error"]})
            continue
        st = templates.state(root, name)
        if seen is not None:
            seen.append({"type": "test", **st})
        lines = [(f"{label}: {line}", "no_reason") for line in st["unexplained"]]
        kind = {"missing": "test_missing", "edited": "test_edited", "behind": "test_behind"}.get(st["state"])
        if kind:
            lines += [(f"{label}: {line}: {FIX[kind]}", kind) for line in st["lines"]]
        out.append((label, lines))
    return out


def kits_of(root: str, src: str, seen: list[dict] | None = None) -> list[tuple[str, list[tuple[str, str]]]]:
    """Each theme kit in the project (callboard/themekit.py), as a requirement: (its folder, [(what's wrong, its rule)]);
    with no Dionysus checkout (``src`` ""), only whether it's as sync wrote it."""
    from callboard import themekit
    out = []
    for folder in themekit.kits(root):
        rel = os.path.relpath(folder, root)
        try:
            lines = themekit.lines(folder, src, rel)
            kinds = {k for _, k in lines}
            state = "edited" if "test_edited" in kinds else "behind" if "test_behind" in kinds else "uncommitted" if kinds else "current"
        except themekit.KitError as e:
            lines, state = [(f"{rel}: {e}", "test_edited")], "broken"
        if seen is not None:
            seen.append({"type": "kit", "name": rel, "title": "Theme kit", "folder": rel, "state": state,
                         "about": "Dionysus's themes, as the dev apps wear them" + ("" if src else " (no Dionysus checkout here to say whether it's behind)")})
        out.append((f"Theme kit ({rel})", [(f"{line}: {FIX[k]}", k) for line, k in lines]))
    return out


def page(root: str, seen: list[dict]) -> dict:
    """The Shared Code block's page beyond its checks (checks.run's ``more``): each copy it keeps — a shared test (what it
    checks, its checks, the state of the project's copy) or a theme kit (its folder, its state)."""
    reqs = []
    for st in seen:
        if st.get("error"):
            reqs.append({"type": "test", "id": st["name"], "title": st["title"], "about": st["error"], "asks": [], "state": "broken"})
            continue
        checks = st.get("checks") or []
        reqs.append({"type": st.get("type", "test"), "id": st["name"], "title": st["title"], "about": st.get("about", ""),
                     "folder": st.get("folder", ""), "opt_out": st.get("opt_out") or "", "from": st.get("from", ""),
                     "asks": [f"{c['id']}: {c['about']}" + (f" (left out here: {c['opt_out']})" if c.get("opt_out") else "") for c in checks],
                     "state": st.get("state", "")})
    return {"kind": "shared", "root": root, "requirements": reqs}


def check() -> int:
    """``callboard tool shared``: every copy the project keeps, against its source, each a requirement held to the rules
    the project's files give Shared Code at the gate; outside a project, said and passed."""
    from callboard import checks, themekit
    from callboard.checks import Check, Finding, Outcome
    from callboard.progress import counted

    found = policy.find_file()
    if not found:
        return checks.run([], bar=BAR, facts=["no callboard.toml here or above: no shared code to keep in step"])
    root = os.path.dirname(os.path.realpath(found))
    rules = checks.levels(ID)
    if not rules:   # (no file says how hard it's held: nothing is, never a rule of callboard's own)
        return checks.run([], bar=BAR, facts=["no file says how hard Shared Code is held: give it a gate on the Project tab"])
    level = {k: rules.level(k) for k in KINDS}
    try:
        src = themekit.source()
    except themekit.KitError:
        src = ""
    seen: list[dict] = []
    reqs = templates_of(root, seen) + kits_of(root, src, seen)

    def unit(name: str, lines: list[tuple[str, str]]) -> Check:
        got = [Finding("Shared Code", "", 0, 0, "warning", line, level=level[kind], rule=kind) for line, kind in lines]
        return Check(name, lambda: Outcome("Shared Code", "", got))

    off = [n for n, lines in reqs if any(k != "test_uncommitted" for _, k in lines)]
    loose = [n for n, lines in reqs if lines and n not in off]
    def named(names: list[str], most: int = 3) -> str:
        """The copies by name, the first few: which ones, on the line under the bar, with no page to open for it."""
        return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")
    # (the line under the bar: the copies that need something first, by name — its last facts are the first left off
    # where the board has no room; one made from work not committed yet is said on its own, never as current too)
    facts = []
    if off:
        facts.append(counted(len(off), "shared copy", "shared copies") + " not as " + ("its source keeps it" if len(off) == 1 else "their sources keep them") + ": " + named(off))
    if loose:
        facts.append("waiting for a commit in Dionysus: " + named(loose))
    if off:
        facts.append("'callboard tool shared sync' writes them; leave a shared test out only in callboard.toml, with the reason")
    else:
        facts.append(counted(len(reqs) - len(loose), "shared copy", "shared copies") + " current" if reqs else "no shared code here to keep in step")
    return checks.run([unit(n, lines) for n, lines in reqs], bar=BAR, rules=rules, met=MET, facts=facts,
                      # (beside its title: out of step only where a copy isn't as its source keeps it; one made from its source's work not
                      # committed yet is as that work has it, and only waits for the commit there)
                      notes=dict.fromkeys(("fail", "warn", "info"), "shared copy out of step" if off else "waiting for a commit in Dionysus"), more=page(root, seen))


def sync(root: str) -> int:
    """``callboard tool shared sync``: every shared test written into the project as its template has it (made, or
    brought back in step), but the ones callboard.toml leaves out with a reason; and every theme kit already in it made
    again from Dionysus's themes as they are in its checkout (committed or not, its uncommitted looks held to its style
    guide first: callboard/themekit.py's build), as it was made (its theme, mode and decorations). Nothing is committed."""
    from callboard import templates, themekit
    from callboard.progress import counted, result
    wrote, kept = [], []
    for name, t in templates.for_project(root).items():
        if t.get("error"):
            print(result(f"{name}: {t['error']}"))
            return policy.BROKEN
        st = templates.state(root, name)
        if st["state"] == "opted_out":
            kept.append(f"{t['title']}: left out ({st['opt_out']})")
            continue
        if st["state"] != "current":
            changed = templates.sync(root, name)
            wrote.append(f"{t['title']} ({st['folder']}): {st['state']}, written" + (f": {', '.join(changed)}" if changed else ""))
    folders = themekit.kits(root)
    try:
        src = themekit.source() if folders else ""
    except themekit.KitError as e:
        print(result(str(e)))
        return policy.BROKEN
    for folder in folders:
        rel = os.path.relpath(folder, root)
        if not src:
            kept.append(f"Theme kit ({rel}): no Dionysus checkout to make it from (set CALLBOARD_THEMES_FROM)")
            continue
        try:
            if themekit.as_checkout(folder, src):   # (as Dionysus's checkout has it, committed or not: nothing to write)
                continue
            m = themekit.manifest(folder)
            d = m.get("default") or themekit.DEFAULT
            changed = themekit.sync(folder, src, themekit.WORKTREE, d.get("theme", themekit.DEFAULT["theme"]), d.get("mode", themekit.DEFAULT["mode"]), m.get("decorations", True) is not False)
        except themekit.KitError as e:
            print(result(f"{rel}: {e}"))
            return policy.BROKEN
        wrote.append(f"Theme kit ({rel}): written" + (f": {', '.join(changed)}" if changed else ""))
    for line in wrote + kept:
        print(line)
    print(result(counted(len(wrote), "shared copy", "shared copies") + " written: commit them to keep them" if wrote else "every shared copy is here and current"))
    return 0


def main(args: list[str]) -> int:
    """``callboard tool shared [check | sync]``."""
    if args and args not in (["check"], ["sync"]):
        print("usage: callboard tool shared [check | sync]")
        return 2
    try:
        if args == ["sync"]:
            found = policy.find_file()
            return sync(os.path.dirname(os.path.realpath(found)) if found else policy.ROOT)
        return check()
    except policy.ConfigError as e:
        from callboard.progress import result
        print(result(str(e)))
        return policy.BROKEN


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool shared", options=(), commands=("check", "sync"))
    sys.exit(main(sys.argv[1:]) if _rc is None else _rc)
