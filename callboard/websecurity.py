#!/usr/bin/env python3
"""Web Security: what the project's pages are held to against other sites and injected code, as one integration (the
catalogue's Web Security, id ``websecurity``), held to the rules callboard.toml gives it at each gate like any check.

    callboard tool websecurity [check]     each web security check, as the project stands

Its checks are in settings (SETTINGS: where the headers come from, the instructions to the browser, what a page may
load and run, the exceptions allowed, cookies and requests), each setting's in groups by what they guard. Every check
is on unless callboard.toml leaves it out, with why; its page sets each on or off, or a whole group, and gives the one
reason for what a setting leaves out (``set_checks``). A check with nothing to check without another goes with it
(the shared tests' template.toml's [needs]: the checks about the Content-Security-Policy need there to be one).

It checks nothing a second way. Each check is one of the shared tests' (callboard/templates.py), on by default in
every project and left out only in callboard.toml, with the reason ([templates.<name>.checks] <check> = "<why>"):

* the secure headers' (secureheaders: the project's own copy, tests/callboard_secureheaders): what the code is held
  to — the app runs the library's copy, no code names a security header itself, every file that answers a request
  uses the library, and everything the headers let in is declared with why. Read here, from the code as it stands;
* the safe writes' (safewrites: the project's own copy, tests/callboard_safewrites): what the code is held to so
  that a request that only reads changes nothing — the app runs the write guard's copy and tells it each request, the
  files that write are declared with what they change, nothing else writes, and every write a read is let make says
  why. Read here too, from the code as it stands;
* the page checks' that are about security (pagechecks: SENT): what a browser was sent and what the pages did under
  it, on every page, the last time the project's tests drew them in Chromium. Read from that run's record
  (``record_file``: the page checks' tests keep it), never drawn again here. It doesn't wait for this run's tests
  (a failing test elsewhere would keep it from running at all): it reads the last run kept, and says how old it is.
  Only where no run is kept at all does it make one itself (``draw``: the project's own copy of the page checks, run
  as its tests run it), so Run again on a project whose tests never finished here still says how every page stands.

Its rules (SCHEMA): ``not_held`` a check that found something, ``no_reason`` a check left out with no reason,
``spare`` something the project declares it lets in that no page used, ``not_run`` no run of the page checks to go
by. Nothing is held that no file says: with no rule at a gate, nothing is.

Reported through the common code every check tool uses (callboard/checks.py's run): a requirement for each check, its
bar counting the ones held. Its page (``page``): how many pages conform, each check and how it stands, what the
project lets in (why, and which pages used it), what can change data (the declared writers, and the writes a read is let make), and the pages in groups — the ones
one server answers with one policy — each with what it was sent, what was found on it, what its policy blocked and
what it used.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
import tomllib

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import policy  # noqa: E402 — the rules (callboard.toml)

ID = "websecurity"   # (the catalogue's entry: callboard/catalog.toml's [websecurity])
# The checks in settings, and in each setting in groups by what they guard, with what the page says of each: this
# tool's own words, kept as data beside it (websecurity.toml: this file names no security header itself). Every check is
# on unless callboard.toml leaves it out, with why ([templates.<name>.checks] <check> = "<why>"): the page sets each on
# or off by itself, or a whole group, and gives one reason for what a setting leaves out. A check that has nothing to
# check without another (the shared tests' own word: their template.toml's [needs]) goes with it.
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "websecurity.toml"), "rb") as _fh:
    _WORDS = tomllib.load(_fh)
# (id, title, what it's of, what it is, why it matters, what its gated checks say, its groups: (title, a line, its checks))
SETTINGS = tuple((st["id"], st["title"], st["of"], st["about"], st["why"], st["gate"], tuple((g["title"], g["line"], tuple(g["checks"])) for g in st["group"])) for st in _WORDS["setting"])
# (each check: in plain words, the header or rule it looks for, why it matters, the reasons a project might leave it out)
SAID = {check: (said["plain"], said["looks_for"], said["why"], said["unless"]) for check, said in _WORDS["check"].items()}
PLACE = {check: (sid, n) for sid, _, _, _, _, _, groups in SETTINGS for n, (_, _, checks) in enumerate(groups) for check in checks}


SCHEMA = policy.Schema("websecurity", "Web Security", {
    "not_held": policy.Setting("level", "a web security check that found something: in the code, or on a page the last time the page checks drew it", label="A web security check isn't held"),
    "no_reason": policy.Setting("level", "a web security check left out with no reason recorded in callboard.toml", label="A web security check is left out with no reason"),
    "spare": policy.Setting("level", "something the project declares it lets in (tests/secureheaders.json) that no page used", label="Something let in goes unused"),
    "not_run": policy.Setting("level", "no run of the page checks to go by: the project's tests haven't drawn its pages here", label="The page checks haven't run"),
}, "What the pages are held to against other sites and injected code: the secure headers every response sends, what they let in and why, cookies, and requests from another site.")
KINDS = ("not_held", "no_reason", "spare", "not_run")
BAR = "websecurity"
MET = "web security checks held"
# (the shared tests its checks are: every one of the secure headers' and the safe writes', read from the code; SENT of
# the page checks', read from their last run)
HEADERS, WRITES, PAGES = "secureheaders", "safewrites", "pagechecks"
CODE = (HEADERS, WRITES)
IN_CODE = ("runtime_copy", "only_source", "every_server", "allowances_explained", "policies_listed", "writers_declared", "writes_behind_writers", "exceptions_explained")
SENT = tuple(c for c in PLACE if c not in IN_CODE)   # (the page checks' that are about security)
RULE_OF = {"nothing_spare": "spare"}   # (a check's findings held by a rule of their own; the rest: not_held)
TOGETHER = "the pages together"   # (pagechecks.js's own word for what's found of every page at once)


def record_file(root: str) -> str:
    """Where the page checks' last whole run on the project at ``root`` is kept (tests/callboard_pagechecks/
    test_pagechecks.py writes it as its run ends): the project's cache, a file of that project's own."""
    from callboard import home
    mark = hashlib.sha256(os.path.realpath(root).encode()).hexdigest()[:12]
    return os.path.join(home.cache(root), f"websecurity-{mark}.json")


def record(root: str) -> dict | None:
    """That run, as kept: {"at", "left_out", "pages": [{"label", "path", "server", "findings", "security"}], "together",
    "declared", "used"}; None where there's none that can be read."""
    try:
        with open(record_file(root), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) and isinstance(got.get("pages"), list) else None


DRAW_LIMIT = 1800   # (s: a run of the page checks made here, every page; their own limit)


def draw(root: str) -> str:
    """The project's own copy of the page checks run once, as its tests run it (the copy's test file, by the Python
    this runs on), its run kept where ``record`` reads it; "" once it's kept, else why there's still none (in a few
    words, for the finding). Whether a page passed is the tests' to say, never this: a run that found things is kept
    all the same."""
    import re
    import subprocess
    import threading

    from callboard import checks, templates
    try:
        test = os.path.join(root, templates.spec(PAGES)["folder"], "test_pagechecks.py")
    except (templates.TemplateError, KeyError):
        return "the page checks' template can't be read"
    if not os.path.isfile(test):
        return "the project has no copy of the page checks (Shared Code puts it there)"
    env = {k: v for k, v in os.environ.items() if not (k.startswith("CALLBOARD_") and k != "CALLBOARD_HOME")}   # (as the tests are run: callboard/unittests.py)
    env.update(PAGECHECKS_RECORD=record_file(root), PYTHONPATH=os.pathsep.join(p for p in (HOME, env.get("PYTHONPATH", "")) if p))
    pages = _json(os.path.join(root, str(templates.spec(PAGES).get("settings") or ""))).get("pages")
    of = len(pages) if isinstance(pages, list) else 0
    # (its bar on the board while the pages are drawn, as every check tool's is before its checks run: the pages done, of
    # the plan's — each of the copy's tests says its page as it ends)
    checks.getting_ready(BAR, "drawing the pages in Chromium", 0, of)
    try:
        proc = subprocess.Popen([sys.executable, test, "-v"], cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, errors="replace")
    except OSError as e:
        return f"the page checks couldn't start: {e}"
    late = threading.Timer(DRAW_LIMIT, proc.kill)
    late.start()
    said, now, done = [], "", 0
    for line in proc.stdout or []:
        line = line.strip()
        if not line:
            continue
        said.append(line)
        if line.startswith("test_"):
            now = line.split(" ", 1)[0]
        if re.search(r" \.\.\. (ok|FAIL|ERROR|skipped\b.*|expected failure|unexpected success)$", line):
            if now.startswith("test_page_"):
                done += 1
                checks.getting_ready(BAR, "drawing the pages in Chromium", min(done, of), of)
            now = ""
    rc = proc.wait()
    cut = not late.is_alive()
    late.cancel()
    if cut:
        return f"the page checks didn't finish within {DRAW_LIMIT // 60} minutes"
    if record(root) is not None:
        return ""
    # (why, in the copy's own words: what it says of the run, else why its pages' tests were skipped, else its last line)
    skipped = next((ln.split(" ... skipped ", 1)[1].strip("'\"") for ln in said if " ... skipped " in ln and "opted out" not in ln), "")
    why = next((ln for ln in said if "the page checks " in ln), skipped and f"its tests were skipped: {skipped}") or (said[-1] if said else f"exit {rc}")
    return "the page checks ran and kept nothing: " + why[:300]


def _json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def code_checks(root: str, name: str = HEADERS) -> dict[str, list[str]] | str:
    """What one shared test's own checks find in the code as it stands (``name``: the secure headers', the safe
    writes'), by check ({check: [a line for each thing wrong]}), read with the project's own copy of them
    (tests/callboard_<name>/test_<name>.py's FOUND_BY, the same code its tests run); or, in words, why they couldn't
    be read."""
    folder = os.path.join(root, "tests", f"callboard_{name}")
    path = os.path.join(folder, f"test_{name}.py")
    if not os.path.isfile(path):
        return f"the project has no copy of {'the secure headers' if name == HEADERS else 'the safe writes'} (tests/callboard_{name}): callboard tool shared sync writes it"
    plan = _json(os.path.join(root, "tests", f"{name}.json"))
    was = list(sys.path)
    try:
        sys.path.insert(0, folder)
        sys.path.insert(0, root)
        spec = importlib.util.spec_from_file_location(f"_callboard_websecurity_{name}", path)
        if spec is None or spec.loader is None:
            return f"{os.path.relpath(path, root)} can't be read"
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return {check: [str(x) for x in found(root, plan)] for check, found in mod.FOUND_BY.items()}
    except Exception as e:   # noqa: BLE001 — a copy edited till it can't be read: said, never a traceback of the tool's
        return f"{os.path.relpath(path, root)} couldn't be read: {type(e).__name__}: {e}"
    finally:
        sys.path[:] = was


def writers(root: str) -> dict:
    """What the project declares of its writes (tests/safewrites.json, with its own copy of the safe writes): {"writers":
    [{"file", "changes"}] the files that write and what each changes, "exceptions": [{"path", "line", "kind", "why"}]
    every write its code lets a read make}; both empty where it declares nothing."""
    plan = _json(os.path.join(root, "tests", f"{WRITES}.json"))
    said = plan.get("writers")
    out: dict = {"writers": [{"file": str(k), "changes": v.strip() if isinstance(v, str) else ""} for k, v in (said.items() if isinstance(said, dict) else ())], "exceptions": []}
    folder = os.path.join(root, "tests", f"callboard_{WRITES}")
    path = os.path.join(folder, f"test_{WRITES}.py")
    if not os.path.isfile(path):
        return out
    was = list(sys.path)
    try:
        sys.path.insert(0, folder)
        spec = importlib.util.spec_from_file_location(f"_callboard_websecurity_{WRITES}_declared", path)
        if spec is not None and spec.loader is not None:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            out["exceptions"] = [{k: e.get(k) for k in ("path", "line", "kind", "why")} for e in mod.exceptions(root, plan)]
    except Exception:   # noqa: BLE001 — a copy that can't be read: its checks say so (code_checks); nothing to list here
        pass
    finally:
        sys.path[:] = was
    return out


def policies(root: str) -> list[dict]:
    """The Trusted Types policies the project's code makes (found with its own copy of the secure headers: policies),
    each {"name", "path", "line", "makes": [{"kind", "any"}], "why", "takes"}: what it lets through as it's written,
    and what the project declares of it (tests/secureheaders.json's "allow" "policies"); none where there's no copy."""
    plan = _json(os.path.join(root, "tests", f"{HEADERS}.json"))
    allow = plan.get("allow")
    said = allow.get("policies") if isinstance(allow, dict) and isinstance(allow.get("policies"), dict) else {}
    folder = os.path.join(root, "tests", f"callboard_{HEADERS}")
    path = os.path.join(folder, f"test_{HEADERS}.py")
    if not os.path.isfile(path):
        return []
    was = list(sys.path)
    try:
        sys.path.insert(0, folder)
        sys.path.insert(0, root)
        spec = importlib.util.spec_from_file_location(f"_callboard_websecurity_{HEADERS}_policies", path)
        if spec is None or spec.loader is None:
            return []
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        out = []
        for made in mod.policies(root, plan):
            v = said.get(made["name"])
            o = v if isinstance(v, dict) else {"why": v if isinstance(v, str) else ""}
            out.append({"name": made["name"], "path": made["path"], "line": made["line"], "makes": [{"kind": k["kind"], "any": bool(k["any"])} for k in made["makes"]],
                        "why": str(o.get("why") or "").strip(), "takes": str(o.get("takes") or "").strip()})
        return out
    except Exception:   # noqa: BLE001 — a copy that can't be read, or an older one with no list: its checks say so (code_checks)
        return []
    finally:
        sys.path[:] = was


def _split(message: str) -> tuple[str, str]:
    """A page check's finding as it says it ("<what> <says>, on <page>, <page>"): (what it says, the pages)."""
    said, _, where = message.rpartition(", on ")
    return (said, where) if said else (message, "")


def page_findings(rec: dict) -> dict[str, list[dict]]:
    """The record's findings that are a security check's, by check: [{"text", "severity", "pages": [label]}], each thing
    found said once with every page it was found on."""
    out: dict[str, dict[str, dict]] = {}
    pages = [(str(p.get("label") or ""), p.get("findings") or []) for p in rec["pages"] if isinstance(p, dict)]
    for label, found in [*pages, (TOGETHER, rec.get("together") or [])]:
        for f in found:
            if not isinstance(f, dict) or f.get("code") not in SENT:
                continue
            text = _split(str(f.get("message") or ""))[0]
            got = out.setdefault(str(f["code"]), {}).setdefault(text, {"text": text, "severity": str(f.get("severity") or "error"), "pages": []})
            if label != TOGETHER and label not in got["pages"]:
                got["pages"].append(label)
    return {k: list(v.values()) for k, v in out.items()}


def rows(root: str, rec: dict | None = None, code: dict[str, dict[str, list[str]] | str | None] | dict[str, list[str]] | str | None = None) -> list[dict]:
    """Each web security check as the project stands: {"id", "template", "of" (its shared test's title), "about",
    "reason" (why it's left out: None where it isn't, "" where no reason is recorded), "state" (held, not_held, left_out,
    no_reason, not_run, or needs: every check it needs is left out, so it has nothing to check), "setting" and "group"
    (where SETTINGS places it), "needs" (the checks it needs: any one will do), "plain", "looks_for", "why", "unless"
    (what the page says of it: SAID), "pages" and "held" (the pages the record has, and how many it's held on: the page checks' only),
    "lines": [(what's wrong, its rule, its severity)]}."""
    from callboard import templates
    reg = templates.registry()
    said = templates.opt_outs(root)
    total = len(rec["pages"]) if rec else 0
    found = page_findings(rec) if rec else {}
    out = []
    # (what was read of the code, by shared test; one answer alone is the secure headers')
    by_code = code if isinstance(code, dict) and set(code) <= set(CODE) and code else {HEADERS: code}
    for name in (HEADERS, WRITES, PAGES):
        t = reg.get(name)
        if not t or t.get("error"):
            continue
        mine = said.get(name, {"opt_out": None, "checks": {}})
        for check, about in t["checks"].items():
            if name == PAGES and check not in SENT:
                continue
            setting, group = PLACE.get(check) or ("", 0)
            plain, looks_for, why, unless = SAID.get(check) or (about, "", "", "")
            row = {"id": check, "template": name, "of": t["title"], "about": about, "reason": None, "state": "held", "lines": [], "pages": 0, "held": 0,
                   "setting": setting, "group": group, "needs": [n.rpartition(".")[2] for n in (t.get("needs") or {}).get(check) or []],
                   "plain": plain, "looks_for": looks_for, "why": why, "unless": unless}
            whole, own = mine["opt_out"], mine["checks"].get(check)
            if whole or own:
                row.update(reason=whole or own, state="left_out")
            elif whole == "" or own == "":
                where = f"[templates.{name}] opt_out" if whole == "" else f"[templates.{name}.checks] {check}"
                row.update(reason="", state="no_reason", lines=[(f"{check}: callboard.toml {where}: left out with no reason: say why, or let it run", "no_reason", "error")])
            elif name in CODE:
                read = by_code.get(name)
                if isinstance(read, str):
                    row.update(state="not_run", lines=[(f"{check}: {read}", "not_run", "warning")])
                else:
                    lines = (read or {}).get(check, [])
                    row.update(state="not_held" if lines else "held", lines=[(f"{check}: {line}", "not_held", "error") for line in lines])
            elif rec is None:
                row["state"] = "not_run"   # (said once, of them all: ``check``'s own requirement)
            else:
                mine_found = found.get(check, [])
                off = {p for f in mine_found for p in f["pages"]}
                row.update(pages=total, held=total - len(off), state="not_held" if mine_found else "held",
                           lines=[(f"{check}: {f['text']}" + (f" (on {_few(f['pages'])})" if f["pages"] else ""), RULE_OF.get(check, "not_held"), f["severity"]) for f in mine_found])
            out.append(row)
    # (a check with nothing to check: every check it needs is left out, so it goes with them — as the shared tests'
    # own copies leave it out, their _needing — and what was found of it, which there's then nothing to hold, isn't said)
    gone = {r["id"] for r in out if r["reason"] is not None}
    for r in out:
        if r["reason"] is None and r["needs"] and all(n in gone for n in r["needs"]):
            r.update(state="needs", lines=[], pages=0, held=0)
    return out


def _few(labels: list[str]) -> str:
    return ", ".join(labels[:3]) + (f" and {len(labels) - 3} more" if len(labels) > 3 else "")


def _ago(at: object) -> str:
    """How long ago a run of the page checks was, in words: Web Security reads the last one kept, whenever it was (it
    doesn't wait for this run's tests), so its result says how old what it read is."""
    import time
    if not isinstance(at, (int, float)):
        return "at a time not kept"
    s = max(0, int(time.time() - at))
    for size, one in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if s >= size:
            n = s // size
            return f"{n} {one}{'' if n == 1 else 's'} ago"
    return "just now"


def let_in(root: str, rec: dict | None) -> list[dict]:
    """What the project declares it lets in (tests/secureheaders.json's "allow"), each {"kind", "what", "why", "used"
    (where it says it's used, for what the page checks never reach), "by": the pages that used it in the record, "all":
    whether that's every page}."""
    allow = _json(os.path.join(root, "tests", "secureheaders.json")).get("allow")
    pages = [p for p in (rec["pages"] if rec else []) if isinstance(p, dict)]
    out = []
    for kind, said in (allow if isinstance(allow, dict) else {}).items():
        for what, v in (said if isinstance(said, dict) else {}).items():
            o = v if isinstance(v, dict) else {"why": v}
            key = f"{kind} {what}"
            by = [str(p.get("label") or "") for p in pages if key in ((p.get("security") or {}).get("used") or [])]
            if not by and rec and key in (rec.get("used") or []):   # (used, by what no one page's record names: a script the pages share)
                by = [str(p.get("label") or "") for p in pages]
            why, used = o.get("why"), o.get("used")
            out.append({"kind": str(kind), "what": str(what), "why": why.strip() if isinstance(why, str) else "",
                        "used": used.strip() if isinstance(used, str) else "", "by": by, "all": bool(pages) and len(by) == len(pages)})
    return out


def groups(rec: dict | None) -> list[dict]:
    """The record's pages in groups, so what's wrong with many reads once: the pages one server answers with one policy
    (the same Content-Security-Policy, letting the same in). Each {"title", "server", "policies", "lets_in", "pages":
    [{"label", "path", "conforms", "findings": [text], "used", "blocked", "cookies", "foreign", "injected", "responses"}],
    "conforming"}; a page conforms when no security check found anything on it."""
    out: dict[tuple, dict] = {}
    for p in (rec["pages"] if rec else []):
        if not isinstance(p, dict):
            continue
        heard = p.get("security")
        sec: dict = heard if isinstance(heard, dict) else {}
        server = str(p.get("server") or "")
        key = (server, tuple(sec.get("policies") or []), tuple(sec.get("lets_in") or []))
        g = out.setdefault(key, {"title": "", "server": server, "policies": list(key[1]), "lets_in": list(key[2]), "pages": [], "conforming": 0})
        found = [_split(str(f.get("message") or ""))[0] for f in p.get("findings") or [] if isinstance(f, dict) and f.get("code") in SENT]
        g["pages"].append({"label": str(p.get("label") or ""), "path": str(p.get("path") or ""), "conforms": not found, "findings": found,
                           "used": list(sec.get("used") or []), "blocked": list(sec.get("blocked") or []), "cookies": list(sec.get("cookies") or []),
                           "foreign": list(sec.get("foreign") or []), "neighbour": list(sec.get("neighbour") or []), "wrong_host": list(sec.get("wrong_host") or []),
                           "injected": sec.get("injected") if isinstance(sec.get("injected"), int) else None, "responses": int(sec.get("responses") or 0)})
        g["conforming"] += not found
    per: dict[str, int] = {}
    for g in out.values():
        per[g["server"]] = per.get(g["server"], 0) + 1
    seen: dict[str, int] = {}
    for g in out.values():
        seen[g["server"]] = seen.get(g["server"], 0) + 1
        name = g["server"] or "The pages"
        g["title"] = name if per[g["server"]] == 1 else f"{name}, policy {seen[g['server']]}"
    return list(out.values())


def settings(root: str, listed: list[dict]) -> list[dict]:
    """Web Security's settings as the project stands, each {"id", "title", "of", "about", "why", "gate" (what its checks
    say where the one they need is off), "groups": [{"title", "line", "checks": [check ids]}], "checks" and "on" (how
    many it has, and how many aren't left out), "reason" (the reason its left-out checks give: the first that gives
    one; "" none), "state" (held, not_held, not_run, no_reason; off: every check left out, with why)}."""
    out = []
    for sid, title, of, about, why, gate, groups in SETTINGS:
        mine = [r for r in listed if r["setting"] == sid]
        if not mine:
            continue
        have = {r["id"] for r in mine}
        live = [r for r in mine if r["reason"] is None and r["state"] != "needs"]
        states = {r["state"] for r in mine}
        state = "no_reason" if "no_reason" in states else "off" if not live else "not_held" if "not_held" in states else "not_run" if "not_run" in states else "held"
        out.append({"id": sid, "title": title, "of": of, "about": about, "why": why, "gate": gate, "state": state, "checks": len(mine), "on": len(live),
                    "reason": next((r["reason"] for r in mine if r["reason"]), ""),
                    "groups": [{"title": g, "line": line, "checks": [c for c in checks if c in have]} for g, line, checks in groups if have & set(checks)]})
    return out


def set_checks(root: str, setting: str, off: list[str], why: str) -> str:
    """The checks of one setting the project leaves out (``off``, each with the one reason ``why``), and the rest of
    it let run, in the project's callboard.toml ([templates.<name>.checks]): the file written whole, checked first
    (policy.save); what it says now. A check is left out only with its reason: with none given, nothing is written.
    Nothing is committed: the change is in the folder, to look at and commit."""
    from callboard import templates
    reg = templates.registry()
    mine = {check: name for name in (HEADERS, WRITES, PAGES) for check in (reg.get(name) or {}).get("checks", {}) if PLACE.get(check, ("",))[0] == setting}
    if not mine:
        raise ValueError(f"no web security setting {setting!r}")
    stray = [c for c in off if c not in mine]
    if stray:
        raise ValueError(f"{setting} has no check {stray[0]!r}")
    if off and not why.strip():
        raise ValueError("say why these checks are left out: the reason is what's kept")
    found = policy.find_file(root)
    if not found or os.path.dirname(os.path.realpath(found)) != os.path.realpath(root):
        raise ValueError("no callboard.toml in this project to say it in")
    cfg = policy.Config(found, local=False)
    data = json.loads(json.dumps(cfg.own))
    tables = data.setdefault("templates", {})
    for check, name in mine.items():
        said = tables.setdefault(name, {})
        table = said.setdefault("checks", {})
        if check in off:
            table[check] = why.strip()
        else:
            table.pop(check, None)
        if not table:
            said.pop("checks", None)
        if not said:
            tables.pop(name, None)
    if not tables:
        data.pop("templates", None)
    return policy.save(cfg, data)


def page(root: str, listed: list[dict], rec: dict | None) -> dict:
    """The Web Security block's page beyond its checks (checks.run's ``more``): how many pages conform, each check and
    how it stands, what the project lets in, and the pages in groups."""
    found = groups(rec)
    return {"kind": "websecurity", "root": root, "at": rec.get("at") if rec else None,
            "pages": sum(len(g["pages"]) for g in found), "conforming": sum(g["conforming"] for g in found),
            "security": [{k: v for k, v in r.items() if k != "lines"} | {"found": [line for line, _, _ in r["lines"]]} for r in listed],
            "settings": settings(root, listed),
            "let_in": let_in(root, rec), "writes": writers(root), "policies": policies(root), "routes": list((rec or {}).get("routes") or []), "groups": found}


def check() -> int:
    """``callboard tool websecurity``: each web security check a requirement, held to the rules the project's files give
    Web Security at the gate; outside a project, said and passed."""
    from callboard import checks, templates
    from callboard.checks import Check, Finding, Outcome
    from callboard.progress import counted

    found = policy.find_file()
    if not found:
        return checks.run([], bar=BAR, facts=["no callboard.toml here or above: no pages to hold"])
    root = os.path.dirname(os.path.realpath(found))
    rules = checks.levels(ID)
    if not rules:   # (no file says how hard it's held: nothing is, never a rule of callboard's own)
        return checks.run([], bar=BAR, facts=["no file says how hard Web Security is held: give it a gate on the Project tab"])
    level = {k: rules.level(k) for k in KINDS}
    said = templates.opt_outs(root)
    serves = not (said.get(PAGES, {}).get("opt_out") and said.get(HEADERS, {}).get("opt_out") and said.get(WRITES, {}).get("opt_out", said.get(HEADERS, {}).get("opt_out")))
    rec = record(root) if not said.get(PAGES, {}).get("opt_out") else None
    why_none = ""
    if rec is None and not said.get(PAGES, {}).get("opt_out"):   # (no run kept at all: one made here, so there's something to go by)
        why_none = draw(root)
        rec = record(root)
    listed = rows(root, rec, {name: code_checks(root, name) if not said.get(name, {}).get("opt_out") else None for name in CODE})
    if not serves:
        return checks.run([], bar=BAR, rules=rules, facts=["this project leaves the page checks and the secure headers out (callboard.toml says why): no pages to hold"],
                          more=page(root, listed, None))

    def unit(name: str, lines: list[tuple[str, str, str]]) -> Check:
        got = [Finding("Web Security", "", 0, 0, severity, line, level=level[kind], rule=kind) for line, kind, severity in lines]
        return Check(name, lambda: Outcome("Web Security", "", got))

    reqs = [(r["id"], r["lines"]) for r in listed if r["state"] != "needs"]
    waits = [r for r in listed if r["template"] == PAGES and r["state"] == "not_run"]
    if waits:
        reqs.append(("the page checks' last run", [("no run of the page checks to go by: run the project's tests here (they draw each page in Chromium and keep what they found)", "not_run", "warning")]))
        if why_none:
            reqs[-1][1][0] = (f"no run of the page checks to go by: {why_none}", "not_run", "warning")
    off = [n for n, lines in reqs if lines]
    left = sum(r["state"] == "left_out" for r in listed)
    facts = [counted(len(off), "web security check", "web security checks") + " not held" if off else counted(len(reqs), "web security check", "web security checks") + " held"]
    if rec:
        shown = page(root, listed, rec)
        facts.append(f"{shown['conforming']} of {counted(shown['pages'], 'page', 'pages')} conform, as the page checks drew them {_ago(rec.get('at'))}")
    if left:
        facts.append(f"{left} left out, callboard.toml says why")
    idle = sum(r["state"] == "needs" for r in listed)
    if idle:
        facts.append(f"{idle} with nothing to check, the check they need being left out")
    return checks.run([unit(n, lines) for n, lines in reqs], bar=BAR, rules=rules, met=MET, facts=facts,
                      notes=dict.fromkeys(policy.LEVELS, "web security check not held"), more=page(root, listed, rec))


def main(args: list[str]) -> int:
    """``callboard tool websecurity [check]``."""
    if args and args != ["check"]:
        print("usage: callboard tool websecurity [check]")
        return 2
    try:
        return check()
    except policy.ConfigError as e:
        from callboard.progress import result
        print(result(str(e)))
        return policy.BROKEN


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool websecurity", options=(), commands=("check",))
    sys.exit(main(sys.argv[1:]) if _rc is None else _rc)
