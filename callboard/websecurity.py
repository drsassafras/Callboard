#!/usr/bin/env python3
"""Web Security: what the project's pages are held to against other sites and injected code, as one integration (the
catalogue's Web Security, id ``websecurity``), held to the rules callboard.toml gives it at each gate like any check.

    callboard tool websecurity [check]     each web security check, as the project stands
    callboard tool websecurity current     whether the page checks' kept run is of the code as it stands (exit 0), or
                                           there's none or it's of other code (exit 1): asked by the board, to start
                                           this block before the tests have ended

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
* the Dependencies block's (OWN: components_current, read from its last look — components): no CVE in what the
  project runs or builds with is left past the time callboard.toml's [upkeep] gives to fix it. A project with no
  Dependencies block has nothing to read: it waits on one;
* the page checks' that are about security (pagechecks: SENT): what a browser was sent and what the pages did under
  it, on every page, the last time the project's tests drew them in Chromium. Read from that run's record
  (``record_file``: the page checks' tests keep it), never drawn again here. Run with the tests it starts once
  they've ended, however they ended ("follows": a failing test never keeps it from running): it reads the run they
  kept, and says how old it is. That run carries a fingerprint of what its pages were served from (``served``); one
  drawn from other code than there is now is out of date (``stale``): nothing of it is said, only to run the tests.
  Only where no run is kept at all does it make one itself (``draw``: the project's own copy of the page checks, run
  as its tests run it), so Run again on a project whose tests never finished here still says how every page stands.

Its rules (SCHEMA): ``not_held`` a check that found something, ``no_reason`` a check left out with no reason,
``spare`` something the project declares it lets in that no page used, ``not_run`` no run of the page checks to go
by. Nothing is held that no file says: with no rule at a gate, nothing is.

Every check is mapped (``unmapped``): to the attacks it guards against, its CWEs, and the OWASP ASVS requirements it
verifies or why it verifies none; and every check a shared test ships is one of them, or said not to be about security.
What isn't is said as a check not held ("every check mapped"), in every project, until websecurity.toml maps it.

Reported through the common code every check tool uses (callboard/checks.py's run): a requirement for each check, its
bar counting the ones held. Its page (``page``): how many pages conform, each check and how it stands, what the
project lets in (why, and which pages used it), what can change data (the declared writers, and the writes a read is let make), what can be asked (the routes, found or declared, and how far the door holds them), and the pages in groups — the ones
one server answers with one policy — each with what it was sent, what was found on it, what its policy blocked and
what it used.
"""

from __future__ import annotations

import glob
import hashlib
import importlib.util
import json
import os
import sys
import tomllib
from collections.abc import Callable

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import memo, policy  # noqa: E402 — what's kept while the files are the same, and the rules (callboard.toml)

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
# (the page's headings: each section's id, title, line and the settings under it, in order)
SECTIONS = tuple((sc["id"], sc["title"], sc["line"], tuple(sc["settings"])) for sc in _WORDS["section"])
# (the attacks a check stops, by id: the filter's chip, its title, a sentence of it, its own CWE numbers)
THREATS = {tid: (t["chip"], t["title"], t["plain"], tuple(t["cwe"])) for tid, t in _WORDS["threat"].items()}
CWE = {int(n): name for n, name in _WORDS["cwe"].items()}   # (MITRE's name for each CWE number named here)
TAGS = {check: (tuple(said["guards"]), tuple(said["cwe"])) for check, said in _WORDS["check"].items()}   # (each check: what it guards against, its CWEs)
# (each check the browser does, not the server: the parts of MDN's browser data a browser needs to do it — () where MDN
# has none; a check not here holds in every browser alike)
BROWSER = {check: tuple(said["browser"]) for check, said in _WORDS["check"].items() if "browser" in said}
# (OWASP ASVS: the requirements each check verifies, and each attack's area of them — the ones an app has to meet against
# it — with each requirement's words and level, as read from OWASP's own file: websecurity-asvs.json)
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "websecurity-asvs.json"), encoding="utf-8") as _fh:
    ASVS_DATA = json.load(_fh)
ASVS = {check: tuple(said.get("asvs") or ()) for check, said in _WORDS["check"].items()}
AREA = {tid: tuple(t.get("asvs") or ()) for tid, t in _WORDS["threat"].items()}
# (each check that verifies no ASVS requirement: why none fits. Every check names its requirements or says why it has none)
ASVS_NONE = {check: str(said.get("asvs_none") or "") for check, said in _WORDS["check"].items()}
# (the shared tests' checks that aren't about security, by shared test: {check: why it isn't on this page})
ELSEWHERE = {name: {str(c): str(why) for c, why in checks.items()} for name, checks in (_WORDS.get("elsewhere") or {}).items()}
# (how strongly each attack is guarded against: whether every layer on stops it outright, and its layers — the defences
# an attack has to get through, each its title and checks)
LAYERS = {tid: (bool(t["shuts"]), tuple((layer["title"], tuple(layer["checks"])) for layer in t["layers"])) for tid, t in _WORDS["threat"].items()}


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
HEADERS, WRITES, ROUTES, PAGES = "secureheaders", "safewrites", "routes", "pagechecks"
CODE = (HEADERS, WRITES, ROUTES)
NAMED = {HEADERS: "the secure headers", WRITES: "the safe writes", ROUTES: "the routes"}
IN_CODE = ("runtime_copy", "only_source", "every_server", "allowances_explained", "policies_listed", "policies_strict", "no_secrets_committed", "shells_declared", "no_code_from_data", "better_not_used", "servers_bounded", "containers_hardened", "workflows_hardened", "json_by_encoder", "queries_parameterized", "templates_fixed", "xml_safe", "regex_linear", "debug_off", "messages_checked", "writers_declared", "writes_behind_writers", "exceptions_explained",
           "routes_declared", "inputs_through_door", "changes_said")
# (Web Security's own checks, read from another block's result rather than a shared test's: the Dependencies block's
# last look, its CVEs past the time callboard.toml's [upkeep] gives to fix them — components)
OWN = ("components_current",)
UPKEEP = "upkeep"   # (the catalogue's kind for the Dependencies block: callboard/upkeep.py)
SENT = tuple(c for c in PLACE if c not in IN_CODE and c not in OWN)   # (the page checks' that are about security)
RULE_OF = {"nothing_spare": "spare"}   # (a check's findings held by a rule of their own; the rest: not_held)
SHOWN = 4   # (checks not held named on the result line before the rest are counted)
TOGETHER = "the pages together"   # (pagechecks.js's own word for what's found of every page at once)


def record_file(root: str) -> str:
    """Where the page checks' last whole run on the project at ``root`` is kept (tests/callboard_pagechecks/
    test_pagechecks.py writes it as its run ends): the project's cache, a file of that project's own."""
    from callboard import home
    mark = hashlib.sha256(_spelled(os.path.realpath(root)).encode()).hexdigest()[:12]
    return os.path.join(home.cache(root), f"websecurity-{mark}.json")


def _spelled(path: str) -> str:
    """``path`` as its folders spell it (a disk that ignores case, as a Mac's does, takes ~/Code/ghostlight for
    ~/Code/Ghostlight; realpath keeps the case it's given): so a project reached either way has one record, and the run
    its tests keep (the tests' own spelling) is the one Web Security reads (the spelling it was started from)."""
    out = os.sep
    for part in path.strip(os.sep).split(os.sep):
        here = os.path.join(out, part)
        try:
            names = os.listdir(out)
        except OSError:
            names = []
        if part not in names:
            here = next((os.path.join(out, n) for n in names if n.lower() == part.lower() and _same(os.path.join(out, n), here)), here)
        out = here
    return out


def _same(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def record(root: str) -> dict | None:
    """That run, as kept: {"at", "left_out", "pages": [{"label", "path", "server", "findings", "security"}], "together",
    "declared", "used"}; None where there's none that can be read."""
    try:
        with open(record_file(root), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) and isinstance(got.get("pages"), list) else None


def served(root: str) -> str:
    """A fingerprint of what the project's pages are served from, as its files stand: the code the shared tests' plans
    name (tests/secureheaders.json, safewrites.json and routes.json "code", routes.json's tables, each plan's "runtime"
    copies), the page checks' own plan with what its servers are started from and their routes read from, the page
    checks themselves, and callboard.toml (what's left out). The page checks keep it with their run as it starts; a
    record whose fingerprint isn't the files' now was drawn from other code (stale). "" where nothing can be read."""
    import glob
    files = {"callboard.toml", "tests/pagechecks.json"}
    for name in (HEADERS, WRITES, ROUTES, PAGES):
        files.add(f"tests/{name}.json")
        try:
            with open(os.path.join(root, "tests", f"{name}.json"), encoding="utf-8") as fh:
                plan = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(plan, dict):
            continue
        patterns = [p for p in plan.get("code") or [] if isinstance(p, str)] if isinstance(plan.get("code"), list) else []
        tables = plan.get("table")
        patterns += [tables] if isinstance(tables, str) else [t for t in tables if isinstance(t, str)] if isinstance(tables, list) else []
        runtime = plan.get("runtime")
        for folder, names in (runtime.items() if isinstance(runtime, dict) else ()):
            patterns += [os.path.join(str(folder), n) for n in names if isinstance(n, str)] if isinstance(names, list) else []
        servers = plan.get("servers")
        for spec in (servers.values() if isinstance(servers, dict) else ()):   # (the page checks' plan: what each server is)
            if isinstance(spec, dict):
                for key in ("routes_from", "cmd"):
                    patterns += [p for p in spec.get(key) or [] if isinstance(p, str)] if isinstance(spec.get(key), list) else []
                patterns += [spec["table"]] if isinstance(spec.get("table"), str) else []
        for pattern in patterns:
            if pattern and not os.path.isabs(pattern) and ".." not in pattern.replace("\\", "/").split("/"):
                files.update(os.path.relpath(p, root).replace(os.sep, "/") for p in glob.glob(os.path.join(root, pattern), recursive=True) if os.path.isfile(p))
    files.update(os.path.relpath(p, root).replace(os.sep, "/") for p in glob.glob(os.path.join(root, "tests", f"callboard_{PAGES}", "*")) if os.path.isfile(p))
    whole = hashlib.sha256()
    for rel in sorted(files):
        try:
            with open(os.path.join(root, rel), "rb") as fh:
                whole.update(rel.encode() + b"\0" + hashlib.sha256(fh.read()).digest())
        except OSError:
            pass
    return whole.hexdigest()[:32]


def stale(root: str, rec: dict | None) -> bool:
    """Whether a kept run was drawn from other code than the project has now (its "served" isn't served()'s, or it
    keeps none)."""
    was = rec.get("served") if isinstance(rec, dict) else None
    return not isinstance(was, str) or not was or was != served(root)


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
    for raw in proc.stdout or []:
        line = raw.strip()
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
    if proc.stdout is not None:
        proc.stdout.close()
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


def unmapped(reg: dict | None = None) -> list[str]:
    """What of the mapping is missing, a line each ([] when nothing is): the one code that holds every web security
    check to it, in every project's Web Security (``check``: said as a check not held) and in Callboard's own tests.
    Each check here guards against a listed attack, names its CWEs (each in [cwe]), and names the OWASP ASVS
    requirements it verifies (each in websecurity-asvs.json and in the area of an attack it guards against) or says why
    it verifies none (asvs_none), and sits in a setting's group. Every check a shared test ships (``reg``: the
    templates, callboard/templates.py's registry) is one of them, or, for the page checks, said under [elsewhere] with
    why it isn't about security; IN_CODE is every check read from the code. So a new check can't reach a project
    without its mapping."""
    if reg is None:
        from callboard import templates
        reg = templates.registry()
    reqs = ASVS_DATA.get("requirements") or {}
    out = []
    for check in SAID:
        guards, cwe = TAGS[check]
        if not guards or any(g not in THREATS for g in guards):
            out.append(f"{check}: guards against no attack that's listed ([threat])")
        if not cwe or any(n not in CWE for n in cwe):
            out.append(f"{check}: names no CWE, or one [cwe] doesn't name")
        ids, none = ASVS[check], ASVS_NONE[check].strip()
        if ids and none:
            out.append(f"{check}: names ASVS requirements and says it verifies none (asvs_none): one or the other")
        elif not ids and not none:
            out.append(f"{check}: names no OWASP ASVS requirement it verifies, and doesn't say why none fits (asvs_none)")
        for n in ids:
            if n not in reqs:
                out.append(f"{check}: ASVS {n} isn't in websecurity-asvs.json")
            elif not any(n in AREA.get(g, ()) for g in guards):
                out.append(f"{check}: ASVS {n} isn't in the area of an attack it guards against")
        if check not in PLACE:
            out.append(f"{check}: in no setting's group")
    shipped: set[str] = set()
    for name in (*CODE, PAGES):
        t = reg.get(name)
        if not t or t.get("error"):
            continue
        aside = ELSEWHERE.get(name) or {}
        for check in t["checks"]:
            shipped.add(check)
            if check in aside:
                if check in PLACE:
                    out.append(f"{check}: both on this page and said to be elsewhere ([elsewhere.{name}])")
                elif not aside[check].strip():
                    out.append(f"{check}: [elsewhere.{name}] says no reason")
            elif check not in SAID:
                out.append(f"{check} ({t.get('title') or name}): a check Web Security doesn't map: give it guards, cwe, asvs and a group in "
                           "callboard/websecurity.toml" + (f", or say why it isn't about security under [elsewhere.{name}]" if name == PAGES else ""))
            if name in CODE and check not in IN_CODE:
                out.append(f"{check}: read from the code ({t.get('title') or name}), but not in websecurity.py's IN_CODE")
    if all(reg.get(n) and not reg[n].get("error") for n in (*CODE, PAGES)):
        out += [f"{check}: mapped, but no shared test has it" for check in SAID if check not in shipped and check not in OWN]
    return out


def _copy(root: str, name: str):
    """The project's own copy of one shared test's checks (tests/callboard_<name>/test_<name>.py), loaded: its module,
    or in words why it can't be."""
    folder = os.path.join(root, "tests", f"callboard_{name}")
    path = os.path.join(folder, f"test_{name}.py")
    if not os.path.isfile(path):
        return f"the project has no copy of {NAMED.get(name, name)} (tests/callboard_{name}): 'callboard tool shared sync' writes it"
    was = list(sys.path)
    try:
        sys.path.insert(0, folder)
        sys.path.insert(0, root)
        spec = importlib.util.spec_from_file_location(f"_callboard_websecurity_{name}", path)
        if spec is None or spec.loader is None:
            return f"{os.path.relpath(path, root)} can't be read"
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception as e:   # noqa: BLE001 — a copy edited till it can't be read: said, never a traceback of the tool's
        return f"{os.path.relpath(path, root)} couldn't be read: {type(e).__name__}: {e}"
    finally:
        sys.path[:] = was


def _found_by(copy) -> list[str]:
    """The checks a loaded copy (``_copy``) reads the code for, by name: what Web Security's bar counts; none where it
    couldn't be loaded, or says none."""
    got = getattr(copy, "FOUND_BY", None) if not isinstance(copy, str) else None
    return [str(k) for k in got] if isinstance(got, dict) else []


def code_checks(root: str, name: str = HEADERS, copy=None, step: Callable[[str], None] | None = None) -> dict[str, list[str]] | str:
    """What one shared test's own checks find in the code as it stands (``name``: the secure headers', the safe
    writes'), by check ({check: [a line for each thing wrong]}), read with the project's own copy of them
    (tests/callboard_<name>/test_<name>.py's FOUND_BY, the same code its tests run: ``copy``, where it's loaded
    already); or, in words, why they couldn't be read. ``step``: told each check's name as it starts (the bar's count)."""
    copy = _copy(root, name) if copy is None else copy
    if isinstance(copy, str):
        return copy
    folder = os.path.join(root, "tests", f"callboard_{name}")
    plan = _json(os.path.join(root, "tests", f"{name}.json"))
    was = list(sys.path)
    try:
        sys.path.insert(0, folder)
        sys.path.insert(0, root)
        out: dict[str, list[str]] = {}
        for check, found in copy.FOUND_BY.items():
            if step is not None:
                step(str(check))
            out[check] = [str(x) for x in found(root, plan)]
        return out
    except Exception as e:   # noqa: BLE001 — a copy edited till it can't be read: said, never a traceback of the tool's
        return f"{os.path.relpath(os.path.join(folder, f'test_{name}.py'), root)} couldn't be read: {type(e).__name__}: {e}"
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
    out["exceptions"] = memo.while_same(("websecurity.writers", root), _writes_read(root, folder, plan), lambda: _exceptions(root, folder, path, plan))
    return out


def _writes_read(root: str, folder: str, plan: dict) -> list[str]:
    """Every file the copy of the safe writes reads to find the writes a read is let make: tests/safewrites.json, the
    copy itself (its folder, and what it imports from there), and what the plan's "code" globs match, the copy's own
    files among them (more than it reads, never less: what's kept is said again only while all of them are the same)."""
    out = [os.path.join(root, "tests", f"{WRITES}.json")]
    for dirpath, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        out += [os.path.join(dirpath, n) for n in sorted(names)]
    code = plan.get("code")
    for pattern in code if isinstance(code, list) else []:
        if isinstance(pattern, str):
            out += sorted(glob.glob(os.path.join(root, pattern), recursive=True))
    return out


def _exceptions(root: str, folder: str, path: str, plan: dict) -> list[dict]:
    """Every write the project's code lets a read make, as its copy of the safe writes finds them (writers'
    "exceptions"); none where the copy can't be read."""
    was = list(sys.path)
    try:
        sys.path.insert(0, folder)
        spec = importlib.util.spec_from_file_location(f"_callboard_websecurity_{WRITES}_declared", path)
        if spec is not None and spec.loader is not None:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return [{k: e.get(k) for k in ("path", "line", "kind", "why")} for e in mod.exceptions(root, plan)]
    except Exception:   # noqa: BLE001 — a copy that can't be read: its checks say so (code_checks); nothing to list here
        pass
    finally:
        sys.path[:] = was
    return []


def policies(root: str) -> list[dict]:
    """The Trusted Types policies the project's code makes (found with its own copy of the secure headers: policies),
    each {"name", "path", "line", "makes": [{"kind", "any"}], "why", "takes"}: what it lets through as it's written,
    and what the project declares of it (tests/secureheaders.json's "allow" "policies"); none where there's no copy."""
    plan = _json(os.path.join(root, "tests", f"{HEADERS}.json"))
    allow = plan.get("allow")
    said = allow.get("policies") if isinstance(allow, dict) else None
    said = said if isinstance(said, dict) else {}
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
    except Exception:   # noqa: BLE001 — a copy that can't be read: its checks say so (code_checks)
        return []
    finally:
        sys.path[:] = was


def components(root: str) -> list[str] | str | None:
    """What the Dependencies block (callboard/upkeep.py) last found to act on, for components_current: a line for each
    CVE in what the project runs or builds with that's past the time callboard.toml's [upkeep] gives to fix it
    (callboard/cves.py's judge, from the last look's answers: nothing is asked of upstream here). Words: why it couldn't
    be read (no look yet: 'callboard tool upkeep' looks). None: the project has no Dependencies block to read."""
    found = policy.find_file(root)
    try:
        if not found or not any(i["kind"] == UPKEEP for i in policy.Config(found).integrations(all_=True)):
            return None
    except policy.ConfigError:
        return None
    from callboard import upkeep
    if os.path.realpath(upkeep.ROOT) != os.path.realpath(root):
        return f"the Dependencies block reads the project it's run in ({upkeep.ROOT}), not this one"
    try:
        upkeep._setup()
        judged = upkeep.check(apply=False, saved=True, cves=True).cves
    except upkeep.Offline:
        return "the Dependencies block hasn't looked yet: 'callboard tool upkeep' looks"
    except (OSError, ValueError, KeyError) as e:   # (a look kept that can't be read: said, never a traceback of the tool's)
        return f"the Dependencies block's last look couldn't be read: {e}"
    if judged is None or any("not looked up yet" in n for n in judged.notes):
        return "the Dependencies block hasn't looked up the CVEs yet: 'callboard tool upkeep' looks"
    return [f"{what}: {todo}" for what, todo in judged.act]


def asked(root: str, rec: dict | None = None) -> dict:
    """What can be asked of the project's servers, and how far that's held: {"level", "why", "tables": [{"file",
    "routes": [{"route", "query", "body", "changes", "serves"}]}], "found": [{"server", "path", "status"}], "door":
    {"tried", "refused"}}. The level is found (nothing declared: its routes are the ones found by reading its code
    and asking each, as the page checks do — "found"; "why": the reason the routes are left out, where callboard.toml
    gives one), reporting (a table, held at a door that only reports what it would refuse: "why" says why not yet) or
    declared (a table, and a door that refuses the rest). "door": what the page checks tried at it, the last time."""
    from callboard import templates
    plan = _json(os.path.join(root, "tests", f"{ROUTES}.json"))
    out: dict = {"level": "found", "why": "", "tables": [], "found": [r for r in (rec or {}).get("routes") or [] if isinstance(r, dict)], "door": {"tried": 0, "refused": 0}}
    for p in (rec or {}).get("pages") or []:
        door = ((p.get("security") if isinstance(p, dict) else None) or {}).get("door")
        if isinstance(door, dict):
            out["door"] = {k: out["door"][k] + int(door.get(k) or 0) for k in ("tried", "refused")}
    left = (templates.opt_outs(root).get(ROUTES) or {}).get("opt_out")
    if left:
        return out | {"why": str(left)}
    said = plan.get("table")
    files = [said] if isinstance(said, str) and said.strip() else [t for t in said if isinstance(t, str) and t.strip()] if isinstance(said, list) else []
    path = os.path.join(root, "tests", f"callboard_{ROUTES}", "routes.py")
    if not files or not os.path.isfile(path):
        return out
    try:
        spec = importlib.util.spec_from_file_location(f"_callboard_websecurity_{ROUTES}_table", path)
        if spec is None or spec.loader is None:
            return out
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for file in files:
            with open(os.path.join(root, file), encoding="utf-8") as fh:
                out["tables"].append({"file": file, "routes": mod.load(fh.read()).listing()})
    except Exception:   # noqa: BLE001 — a table or a copy that can't be read: its checks say so (code_checks); nothing to list here
        return out | {"tables": []}
    why = plan.get("reporting")
    return out | ({"level": "reporting", "why": why.strip()} if isinstance(why, str) and why.strip() else {"level": "declared"})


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


def rows(root: str, rec: dict | None = None, code: dict[str, dict[str, list[str]] | str | None] | dict[str, list[str]] | str | None = None,
         deps: list[str] | str | None = None) -> list[dict]:
    """Each web security check as the project stands: {"id", "template", "of" (its shared test's title), "about",
    "reason" (why it's left out: None where it isn't, "" where no reason is recorded), "state" (held, not_held, left_out,
    no_reason, not_run, or needs: every check it needs is left out, so it has nothing to check), "setting" and "group"
    (where SETTINGS places it), "needs" (the checks it needs: any one will do), "plain", "looks_for", "why", "unless"
    (what the page says of it: SAID), "guards" and "cwe" (the attacks it stops and its CWE numbers: TAGS), "pages" and "held" (the pages the record has, and how many it's held on: the page checks' only),
    "lines": [(what's wrong, its rule, its severity)]}. ``deps``: what the Dependencies block last found (components:
    its lines, or why it couldn't be read; None, with nothing to check: components_current waits on it)."""
    from callboard import templates
    reg = templates.registry()
    said = templates.opt_outs(root)
    total = len(rec["pages"]) if rec else 0
    found = page_findings(rec) if rec else {}
    out = []
    # (what was read of the code, by shared test; one answer alone is the secure headers')
    by_code = code if isinstance(code, dict) and set(code) <= set(CODE) and code else {HEADERS: code}
    for name in (HEADERS, WRITES, ROUTES, PAGES):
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
                   "plain": plain, "looks_for": looks_for, "why": why, "unless": unless,
                   "guards": list(TAGS.get(check, ((), ()))[0]), "cwe": list(TAGS.get(check, ((), ()))[1]),
                   "browser": list(BROWSER[check]) if check in BROWSER else None, "asvs": list(ASVS.get(check, ()))}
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
                    lines = (read.get(check) if isinstance(read, dict) else None) or []
                    row.update(state="not_held" if lines else "held", lines=[(f"{check}: {line}", "not_held", "error") for line in lines])
            elif rec is None:
                row["state"] = "not_run"   # (said once, of them all: ``check``'s own requirement)
            else:
                mine_found = found.get(check, [])
                off = {p for f in mine_found for p in f["pages"]}
                row.update(pages=total, held=total - len(off), state="not_held" if mine_found else "held",
                           lines=[(f"{check}: {f['text']}" + (f" (on {_few(f['pages'])})" if f["pages"] else ""), RULE_OF.get(check, "not_held"), f["severity"]) for f in mine_found])
            out.append(row)
    for check in OWN:   # (read from the Dependencies block's last look: components)
        setting, group = PLACE.get(check) or ("", 0)
        plain, looks_for, why, unless = SAID[check]
        row = {"id": check, "template": UPKEEP, "of": "Dependencies", "about": plain, "reason": None, "state": "needs", "lines": [], "pages": 0, "held": 0,
               "setting": setting, "group": group, "needs": [], "plain": plain, "looks_for": looks_for, "why": why, "unless": unless,
               "guards": list(TAGS[check][0]), "cwe": list(TAGS[check][1]), "browser": None, "asvs": list(ASVS.get(check, ()))}
        if isinstance(deps, str):
            row.update(state="not_run", lines=[(f"{check}: {deps}", "not_run", "warning")])
        elif deps is not None:
            row.update(state="not_held" if deps else "held", lines=[(f"{check}: {line}", "not_held", "error") for line in deps])
        out.append(row)
    # (a check with nothing to check: every check it needs is left out, so it goes with them — as the shared tests'
    # own copies leave it out, their _needing — and what was found of it, which there's then nothing to hold, isn't said)
    # (and one that needs a check of a shared test the project's standard hasn't got at all: nothing declared to hold)
    gone, there = {r["id"] for r in out if r["reason"] is not None}, {r["id"] for r in out}
    # (and the checks of a table of routes, where the project declares none: the Found level — asked says which)
    found = _json(os.path.join(root, "tests", f"{ROUTES}.json")).get("table") in (None, "", [])
    for r in out:
        if r["reason"] is None and ((r["needs"] and all(n in gone or n not in there for n in r["needs"])) or (found and r["setting"] == "asked")):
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
    mine = {check: name for name in (HEADERS, WRITES, ROUTES, PAGES) for check in (reg.get(name) or {}).get("checks", {}) if PLACE.get(check, ("",))[0] == setting}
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


def reach(root: str) -> dict:
    """How far the browser's side of the checks reaches (callboard/browsers.py's support, against the project's target
    browsers): each check the browser does ("check:<id>"), each layer of an attack ("layer:<threat>:<n>": the browsers
    that have what every check of it needs) and its layers all together ("all:<threat>"), each {"coverage": {region: % of people}, "without" and "missed"
    (% not covered: of everyone, and on a target browser), "lacking": [target versions without it], "targets",
    "since"}; with "ready", "why", "targets", "regions" and "data" as support says them.
    A layer of server checks alone needs nothing of the browser: it isn't asked, and holds for everyone."""
    from callboard import browsers
    found = policy.find_file(root)
    cfg = policy.Config(found) if found and os.path.dirname(os.path.realpath(found)) == os.path.realpath(root) else None
    features = {f"check:{c}": list(paths) for c, paths in BROWSER.items() if paths}
    for tid, (_, layers) in LAYERS.items():
        for n, (_, checks) in enumerate(layers):
            need = sorted({p for c in checks for p in BROWSER.get(c, ())})
            if need:
                features[f"layer:{tid}:{n}"] = need
        whole = sorted({p for _, checks in layers for c in checks for p in BROWSER.get(c, ())})
        if whole:
            features[f"all:{tid}"] = whole
    try:
        return browsers.support(root, cfg, features)
    except (OSError, ValueError, policy.ConfigError) as e:
        return {"ready": False, "why": str(e), "targets": [], "regions": [], "data": {}, "features": {}}


def page(root: str, listed: list[dict], rec: dict | None) -> dict:
    """The Web Security block's page beyond its checks (checks.run's ``more``): how many pages conform, each check and
    how it stands, its settings under the page's headings (SECTIONS), the attacks a check stops (THREATS: the filter's
    chips) and the CWE numbers' names, what the project lets in, and the pages in groups."""
    found = groups(rec)
    return {"kind": "websecurity", "root": root, "at": rec.get("at") if rec else None,
            "pages": sum(len(g["pages"]) for g in found), "conforming": sum(g["conforming"] for g in found),
            "security": [{k: v for k, v in r.items() if k != "lines"} | {"found": [line for line, _, _ in r["lines"]]} for r in listed],
            "settings": settings(root, listed), "sections": [{"id": sid, "title": title, "line": line, "settings": list(sets)} for sid, title, line, sets in SECTIONS],
            "threats": [{"id": tid, "chip": chip, "title": title, "plain": plain, "cwe": list(cwe),
                         "shuts": LAYERS[tid][0], "asvs": list(AREA[tid]), "layers": [{"title": title, "checks": list(checks), "browser": any(BROWSER.get(c) for c in checks)} for title, checks in LAYERS[tid][1]]}
                        for tid, (chip, title, plain, cwe) in THREATS.items()],
            "reach": reach(root),
            "asvs": {"version": ASVS_DATA["version"], "read": ASVS_DATA["read"], "requirements": ASVS_DATA["requirements"]},
            "cwe": {str(n): name for n, name in CWE.items()},
            "let_in": let_in(root, rec), "writes": writers(root), "policies": policies(root), "asked": asked(root, rec), "routes": list((rec or {}).get("routes") or []), "groups": found}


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
    checks.getting_ready(BAR, "reading the settings")   # (nothing to count yet: the board's sweep, saying so)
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
    old = rec if stale(root, rec) else None   # (drawn from other code than there is now: nothing of it is said as if it stood)
    if old is not None:
        rec = None
    # (its bar while it reads the code, before its checks run: each check the copies read the code for, then the
    # Dependencies block's last look and the page's own reading — a count of steps known before the first, never a time)
    copies = {name: _copy(root, name) for name in CODE if not said.get(name, {}).get("opt_out")}
    steps = sum(len(_found_by(c)) for c in copies.values()) + 2
    done = 0

    def step(what: str) -> None:
        nonlocal done
        checks.getting_ready(BAR, what, min(done, steps), steps)
        done += 1

    code = {name: code_checks(root, name, copies[name], lambda c: step(f"reading the code: {c}")) if name in copies else None for name in CODE}
    step("reading the Dependencies block's last look")
    deps = components(root)
    listed = rows(root, rec, code, deps)
    step("reading the project's writes and policies")
    if not serves:
        return checks.run([], bar=BAR, rules=rules, facts=["this project leaves the page checks and the secure headers out (callboard.toml says why): no pages to hold"],
                          more=page(root, listed, None))
    more = page(root, listed, rec)

    def unit(name: str, lines: list[tuple[str, str, str]]) -> Check:
        got = [Finding("Web Security", "", 0, 0, severity, line, level=level[kind], rule=kind) for line, kind, severity in lines]
        return Check(name, lambda: Outcome("Web Security", "", got))

    reqs = [(r["id"], r["lines"]) for r in listed if r["state"] != "needs"]
    waits = [r for r in listed if r["template"] == PAGES and r["state"] == "not_run"]
    if waits:
        reqs.append(("the page checks' last run", [("no run of the page checks to go by: run the project's tests here (they draw each page in Chromium and keep what they found)", "not_run", "warning")]))
        if why_none:
            reqs[-1][1][0] = (f"no run of the page checks to go by: {why_none}", "not_run", "warning")
        if old is not None:
            reqs[-1][1][0] = (f"out of date: the code changed since the page checks drew the pages ({_ago(old.get('at'))}): run the project's tests here, which draw them again", "not_run", "warning")
    gaps = unmapped()
    if gaps:   # (a check the shared tests ship that isn't mapped, or a mapping that's wrong: said until it's put right)
        reqs.append(("every check mapped", [(line, "not_held", "error") for line in gaps]))
    off = [n for n, lines in reqs if lines]
    left = sum(r["state"] == "left_out" for r in listed)
    # (the bar counts how many aren't held; the line says which: the first few by name, and how many more)
    few = off if len(off) <= SHOWN + 1 else off[:SHOWN]
    facts = ["not held: " + ", ".join(few) + (f" and {len(off) - len(few)} more" if len(off) > len(few) else "") if off
             else counted(len(reqs), "web security check", "web security checks") + " held"]
    if rec:
        shown = more
        facts.append(f"{shown['conforming']} of {counted(shown['pages'], 'page', 'pages')} conform, as the page checks drew them {_ago(rec.get('at'))}")
    if old is not None:
        facts.append(f"the pages were drawn {_ago(old.get('at'))}, from code that has changed since: out of date")
    if left:
        facts.append(f"{left} left out, callboard.toml says why")
    idle = sum(r["state"] == "needs" for r in listed)
    if idle:
        facts.append(f"{idle} with nothing to check, the check they need being left out")
    return checks.run([unit(n, lines) for n, lines in reqs], bar=BAR, rules=rules, met=MET, facts=facts,
                      notes=dict.fromkeys(policy.LEVELS, "web security check not held"), more=more)


def current(root: str) -> bool:
    """Whether the page checks' run kept for the project at ``root`` is of the code as it stands (there is one, and it
    isn't stale): what the board asks, to start this block without waiting for the tests to end — the run they'd keep
    is this one, or they've just kept it (``callboard tool websecurity current``)."""
    rec = record(root)
    return rec is not None and not stale(root, rec)


def main(args: list[str]) -> int:
    """``callboard tool websecurity [check | current]``."""
    if args == ["current"]:   # (0: the page checks' kept run is of the code as it stands; 1: there's none, or it's of other code)
        found = policy.find_file()
        return 0 if found and current(os.path.dirname(os.path.realpath(found))) else 1
    if args and args != ["check"]:
        print("usage: callboard tool websecurity [check | current]")
        return 2
    try:
        return check()
    except policy.ConfigError as e:
        from callboard.progress import result
        print(result(str(e)))
        return policy.BROKEN


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool websecurity", options=(), commands=("check", "current"))
    sys.exit(main(sys.argv[1:]) if _rc is None else _rc)
