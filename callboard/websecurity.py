#!/usr/bin/env python3
"""Web Security: what the project's pages are held to against other sites and injected code, as one integration (the
catalogue's Web Security, id ``websecurity``), held to the rules callboard.toml gives it at each gate like any check.

    callboard tool websecurity [check]     each web security check, as the project stands

Its checks are in groups, its settings (SETTINGS: the library in use, the baseline headers, the content policy, what
is let in, cookies and requests), each asked up to a level, every level adding to the one before. A project asks
every level unless its callboard.toml sets one lower, with why ([websecurity] <setting> = "<level>", <setting>_why =
"<why>"): the checks above that level are left out, here and in the shared tests alike (their template.toml's
[levels] says which check is asked from which level).

It checks nothing a second way. Each check is one of the shared tests' (callboard/templates.py), on by default in
every project and left out only in callboard.toml, with the reason ([templates.<name>.checks] <check> = "<why>"):

* the secure headers' (secureheaders: the project's own copy, tests/callboard_secureheaders): what the code is held
  to — the app runs the library's copy, no code names a security header itself, every file that answers a request
  uses the library, and everything the headers let in is declared with why. Read here, from the code as it stands;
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
project lets in (why, and which pages used it), and the pages in groups — the ones one server answers with one policy
— each with what it was sent, what was found on it, what its policy blocked and what it used.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import policy  # noqa: E402 — the rules (callboard.toml)

ID = "websecurity"   # (the catalogue's entry: callboard/catalog.toml's [websecurity])
# The checks in groups, each a setting of Web Security's the project asks up to a level (each level what it adds to the
# one before; every level asked unless callboard.toml sets one lower, with why: [websecurity] <id> = "<level>",
# <id>_why = "<why>"). Which check is asked from which level is the shared tests' own word (their template.toml's
# [levels]), so the tests leave out the same checks this does. (id, title, what it's about, what each level adds)
SETTINGS = (
    ("library", "Headers come from the library", "Every security header is the shared library's to send, from one place.",
     ("the app runs the library's own copy, no code names a security header itself, and every file that answers a request sends the library's",)),
    ("headers", "Baseline headers", "What every response says besides its policy.",
     ("nosniff, no referrer, never framed, same-origin only, never a shared cache, and every answer says what it is",
      "other sites kept apart: Cross-Origin-Opener-Policy and Cross-Origin-Embedder-Policy",
      "every browser feature off (Permissions-Policy), but for the page itself")),
    ("content_policy", "Content policy", "The Content-Security-Policy: what a page may load and run.",
     ("one policy, with no eval and no wildcard, and nothing the page does blocked by it",
      "nothing inline: only the server's own files, nonces and hashes",
      "it starts from default-src 'none', and asks for Trusted Types")),
    ("let_in", "What is let in", "What the headers let in, held to what the project declares (tests/secureheaders.json).",
     ("everything the headers let in is declared", "each with why", "nothing declared goes unused")),
    ("requests", "Cookies and requests", "How the server answers what another site's page could send.",
     ("every cookie is HttpOnly and SameSite", "a request that changes something, sent as another site would send it, is refused")),
)
TOP = {sid: len(steps) for sid, _, _, steps in SETTINGS}


def _level_settings() -> dict:
    out = {}
    for sid, title, about, steps in SETTINGS:
        out[sid] = policy.Setting("text", f"{title}: the level asked of the pages, each adding to the one before. {about} Not set: every level.",
                                  choices=(("0", "Off", "none of it asked", "the whole setting left out"),
                                           *((str(n), f"Level {n}", "adds: " + adds, "") for n, adds in enumerate(steps, 1))),
                                  unset=f"Level {len(steps)}")
        out[f"{sid}_why"] = policy.Setting("text", f"Why {title} is below its top level: the reason, in words. A level below the top with no reason fails")
    return out


SCHEMA = policy.Schema("websecurity", "Web Security", {
    **_level_settings(),
    "not_held": policy.Setting("level", "a web security check that found something: in the code, or on a page the last time the page checks drew it", label="A web security check isn't held"),
    "no_reason": policy.Setting("level", "a web security check left out with no reason recorded in callboard.toml", label="A web security check is left out with no reason"),
    "spare": policy.Setting("level", "something the project declares it lets in (tests/secureheaders.json) that no page used", label="Something let in goes unused"),
    "not_run": policy.Setting("level", "no run of the page checks to go by: the project's tests haven't drawn its pages here", label="The page checks haven't run"),
}, "What the pages are held to against other sites and injected code: the secure headers every response sends, what they let in and why, cookies, and requests from another site.")
KINDS = ("not_held", "no_reason", "spare", "not_run")
BAR = "websecurity"
MET = "web security checks held"
HEADERS, PAGES = "secureheaders", "pagechecks"   # (the two shared tests its checks are: every one of the first, SENT of the second)
SENT = ("headers_basic", "csp_basic", "csp_no_inline", "csp_strict", "trusted_types", "isolation", "permissions_policy", "nothing_blocked", "nothing_undeclared",
        "nothing_spare", "cookies_guarded", "foreign_refused", "types_said")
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


def code_checks(root: str) -> dict[str, list[str]] | str:
    """What the secure headers' own checks find in the code as it stands, by check ({check: [a line for each thing
    wrong]}), read with the project's own copy of them (tests/callboard_secureheaders/test_secureheaders.py's FOUND_BY,
    the same code its tests run); or, in words, why they couldn't be read."""
    folder = os.path.join(root, "tests", "callboard_secureheaders")
    path = os.path.join(folder, "test_secureheaders.py")
    if not os.path.isfile(path):
        return "the project has no copy of the secure headers (tests/callboard_secureheaders): callboard tool shared sync writes it"
    plan = _json(os.path.join(root, "tests", "secureheaders.json"))
    was = list(sys.path)
    try:
        sys.path.insert(0, folder)
        sys.path.insert(0, root)
        spec = importlib.util.spec_from_file_location("_callboard_websecurity_headers", path)
        if spec is None or spec.loader is None:
            return f"{os.path.relpath(path, root)} can't be read"
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return {name: [str(x) for x in found(root, plan)] for name, found in mod.FOUND_BY.items()}
    except Exception as e:   # noqa: BLE001 — a copy edited till it can't be read: said, never a traceback of the tool's
        return f"{os.path.relpath(path, root)} couldn't be read: {type(e).__name__}: {e}"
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


def rows(root: str, rec: dict | None = None, code: dict[str, list[str]] | str | None = None) -> list[dict]:
    """Each web security check as the project stands: {"id", "template", "of" (its shared test's title), "about",
    "reason" (why it's left out: None where it isn't, "" where no reason is recorded), "state" (held, not_held, left_out,
    no_reason, not_run, or above: asked only from a level above the one the project asks of its setting), "setting" and
    "level" (the Web Security setting it belongs to and the level it's asked from), "pages" and "held" (the pages the record has, and how many it's held on: the page checks' only),
    "lines": [(what's wrong, its rule, its severity)]}."""
    from callboard import templates
    reg = templates.registry()
    said = templates.opt_outs(root)
    total = len(rec["pages"]) if rec else 0
    found = page_findings(rec) if rec else {}
    out = []
    for name in (HEADERS, PAGES):
        t = reg.get(name)
        if not t or t.get("error"):
            continue
        mine = said.get(name, {"opt_out": None, "checks": {}})
        for check, about in t["checks"].items():
            if name == PAGES and check not in SENT:
                continue
            setting, level = (t.get("levels") or {}).get(check) or ("", 0)
            row = {"id": check, "template": name, "of": t["title"], "about": about, "reason": None, "state": "held", "lines": [], "pages": 0, "held": 0,
                   "setting": setting, "level": level}
            whole, own = mine["opt_out"], mine["checks"].get(check)
            by_level = check in (mine.get("by_level") or {})
            if by_level and not whole and whole != "":   # (above the level asked: the setting's own row says why, or that it doesn't)
                row.update(reason=own, state="above")
            elif whole or own:
                row.update(reason=whole or own, state="left_out")
            elif whole == "" or own == "":
                where = f"[templates.{name}] opt_out" if whole == "" else f"[templates.{name}.checks] {check}"
                row.update(reason="", state="no_reason", lines=[(f"{check}: callboard.toml {where}: left out with no reason: say why, or let it run", "no_reason", "error")])
            elif name == HEADERS:
                if isinstance(code, str):
                    row.update(state="not_run", lines=[(f"{check}: {code}", "not_run", "warning")])
                else:
                    lines = (code or {}).get(check, [])
                    row.update(state="not_held" if lines else "held", lines=[(f"{check}: {line}", "not_held", "error") for line in lines])
            elif rec is None:
                row["state"] = "not_run"   # (said once, of them all: ``check``'s own requirement)
            else:
                mine_found = found.get(check, [])
                off = {p for f in mine_found for p in f["pages"]}
                row.update(pages=total, held=total - len(off), state="not_held" if mine_found else "held",
                           lines=[(f"{check}: {f['text']}" + (f" (on {_few(f['pages'])})" if f["pages"] else ""), RULE_OF.get(check, "not_held"), f["severity"]) for f in mine_found])
            out.append(row)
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
    [{"label", "path", "conforms", "findings": [text], "used", "blocked", "cookies", "foreign", "responses"}],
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
                           "foreign": list(sec.get("foreign") or []), "responses": int(sec.get("responses") or 0)})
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
    """Web Security's settings as the project stands, each {"id", "title", "about", "top" (its levels), "level" (the one
    asked), "why" (the reason it's below the top: "" none), "steps": [{"level", "adds", "asked", "checks": [check
    ids]}], "state" (held, not_held, not_run, off; no_reason: below the top with no reason), "pages" and "held" (the
    pages drawn, and how many every check asked of it is held on)}."""
    from callboard import templates
    asked = templates.levels_asked(root)
    out = []
    for sid, title, about, steps in SETTINGS:
        mine = [r for r in listed if r["setting"] == sid]
        if not mine:
            continue
        level, why = asked.get(sid, (len(steps), ""))
        level = max(0, min(len(steps), level))
        live = [r for r in mine if r["state"] != "above"]
        states = {r["state"] for r in live}
        state = "no_reason" if (level < len(steps) and not why) or "no_reason" in states else "off" if not level else \
            "not_held" if "not_held" in states else "not_run" if "not_run" in states else "held"
        drawn = [r for r in live if r["pages"]]
        out.append({"id": sid, "title": title, "about": about, "top": len(steps), "level": level, "why": why, "state": state,
                    "pages": max((r["pages"] for r in drawn), default=0), "held": min((r["held"] for r in drawn), default=0),
                    "steps": [{"level": n, "adds": adds, "asked": n <= level, "checks": [r["id"] for r in mine if r["level"] == n]} for n, adds in enumerate(steps, 1)]})
    return out


def page(root: str, listed: list[dict], rec: dict | None) -> dict:
    """The Web Security block's page beyond its checks (checks.run's ``more``): how many pages conform, each check and
    how it stands, what the project lets in, and the pages in groups."""
    found = groups(rec)
    return {"kind": "websecurity", "root": root, "at": rec.get("at") if rec else None,
            "pages": sum(len(g["pages"]) for g in found), "conforming": sum(g["conforming"] for g in found),
            "security": [{k: v for k, v in r.items() if k != "lines"} | {"found": [line for line, _, _ in r["lines"]]} for r in listed],
            "settings": settings(root, listed),
            "let_in": let_in(root, rec), "groups": found}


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
    serves = not (said.get(PAGES, {}).get("opt_out") and said.get(HEADERS, {}).get("opt_out"))
    rec = record(root) if not said.get(PAGES, {}).get("opt_out") else None
    why_none = ""
    if rec is None and not said.get(PAGES, {}).get("opt_out"):   # (no run kept at all: one made here, so there's something to go by)
        why_none = draw(root)
        rec = record(root)
    listed = rows(root, rec, code_checks(root) if not said.get(HEADERS, {}).get("opt_out") else None)
    if not serves:
        return checks.run([], bar=BAR, rules=rules, facts=["this project leaves the page checks and the secure headers out (callboard.toml says why): no pages to hold"],
                          more=page(root, listed, None))

    def unit(name: str, lines: list[tuple[str, str, str]]) -> Check:
        got = [Finding("Web Security", "", 0, 0, severity, line, level=level[kind], rule=kind) for line, kind, severity in lines]
        return Check(name, lambda: Outcome("Web Security", "", got))

    reqs = [(r["id"], r["lines"]) for r in listed if r["state"] != "above"]
    for st in settings(root, listed):   # (a level below the top is a choice the file gives its reason for)
        if st["level"] < st["top"] and not st["why"]:
            reqs.append((st["title"], [(f"{st['title']} is asked at level {st['level']} of {st['top']} with no reason: say why in callboard.toml "
                                        f"([websecurity] {st['id']}_why), or raise it", "no_reason", "error")]))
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
    low = [f"{st['title']} at level {st['level']} of {st['top']}" for st in settings(root, listed) if st["level"] < st["top"]]
    if low:
        facts.append(", ".join(low))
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
