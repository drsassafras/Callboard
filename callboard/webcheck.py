#!/usr/bin/env python3
"""DHTML: the web's CSS, scripts and pages, checked — Stylelint on the CSS (as written, and as the oldest target browsers
get it), ESLint on the pages' scripts, TypeScript where the project keeps a jsconfig.json or tsconfig.json for them,
html-validate on the pages, and axe-core's accessibility check of each page drawn in a browser, where that's ticked.

    callboard tool webcheck                      # every tool that's ticked
    callboard tool webcheck --only axe           # one of them alone (stylelint, eslint, typescript, htmlvalidate, axe)
    callboard tool webcheck --skip axe           # all that are ticked but that one

Each is a tool of the integration's, a tick box ([dhtml] stylelint, eslint, typescript, htmlvalidate: on; axe: off until
ticked, since it needs a browser), run only where the project has files for it. All of them run through
callboard/checks.py, the code every check tool shares: what they find said one way (file:line:column - severity: message
(Tool rule)), held to callboard.toml's rules, then the result line. Node does the reading (callboard/webcheck.js, one
tool a run).

What it reads:

    [dhtml] folders    the folders the web's files are in; not set, every .css and .html the project has (what git keeps)
                       and the scripts in the folders that hold one
    [dhtml] package    the folder of the package.json the checks read; not set, the project's root, else dev. Its
                       "browserslist" is the target browsers (not set: Browserslist's defaults), "graceful" what a target
                       lacks but the pages can do without ({feature: why}; a script's as js.<name>), "stylelint", "eslint" and "htmlvalidate" each
                       tool's own settings (not set: its recommended checks). A tool that package.json names (in its
                       dependencies) is the project's own install of it, with what goes with it; else each is fetched
                       at its pin in callboard/tools.toml the first time it runs.
    [dhtml] tsconfig   the TypeScript config the scripts are read with (tsconfig.server.json), from the root; not set,
                       the package folder's jsconfig.json or tsconfig.json, else the root's, else the one the
                       package.json's own scripts build with (tsc -p), else a tsconfig.<what>.json kept alone

A project's own ESLint flat config (eslint.config.js, .mjs…: the package folder's, else the root's) is run as the
project runs it (eslint .): every script of the project's it targets, with its rules as it sets them, and the
standards that are on laid over it where it sets nothing (the scripts beside the pages, no feature a target lacks
too); the scripts beside the pages it leaves out are still linted as in a project with none.

    [dhtml] plan       a command of the project's that prints, as JSON, what else there is to check: {"files": [{"path",
                       "as"}]} (files it made in $CALLBOARD_WEB_OUT: a page as the app draws it, a script the server
                       makes) and {"a11y": {"servers", "pages", "wait_for", "settle"}} (the pages the accessibility check
                       draws: callboard/webcheck.js's axe, and html-validate where html_as_drawn is on); without one,
                       axe-core draws each .html file as it is.
    [dhtml] <standard> the rule sets of callboard/standards.toml that are DHTML's (``tool = "webcheck"``), each a toggle:
                       inline_scripts, ESLint on the script inside each page's <script> tags too; js_conventions,
                       js_likely_bugs, ESLint's rules (and a plugin's) laid over the project's own: a rule
                       the project's own settings set holds as they set it; js_promises, typescript-eslint's, which
                       read the scripts with their types (the project's jsconfig.json or tsconfig.json).

CALLBOARD_WEB_TARGETS names another key of the package.json to take the targets from (a run a year ahead:
"futureBrowserslist"); CALLBOARD_CHROMIUM a Chromium of this computer's for the accessibility check, in place of
Playwright's own. Exit 0 clean, 1 something found, 2 a tool couldn't run.
"""

import argparse
import contextlib
import functools
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the code a check reads)
from callboard import checks, standards, toolsettings  # noqa: E402 — the check tools' shared code, the rule sets a project ticks on (standards.toml), and the tools' own settings layer by layer
from callboard.checks import Check, Finding, Outcome  # noqa: E402
from callboard.policy import ConfigError  # noqa: E402

HARNESS = os.path.join(home.LIB, "webcheck.js")
# Each tool: its key (callboard/tools.toml's, and its toggle), its name, the npm package it is, and what it reads.
TOOLS: dict[str, tuple[str, str, tuple[str, ...]]] = {"stylelint": ("Stylelint", "stylelint", (".css",)),
         "eslint": ("ESLint", "eslint", (".js", ".mjs", ".cjs")),
         "typescript": ("TypeScript", "typescript", (".js", ".mjs", ".cjs", ".ts")),
         "htmlvalidate": ("html-validate", "html-validate", (".html", ".htm")),
         "axe": ("axe-core", "axe-core", (".html", ".htm")),
         "pages": ("Page checks", "playwright", (".html", ".htm"))}
SCRIPTS = (".js", ".mjs", ".cjs")
PAGES = (".css", ".html", ".htm")
PLAN_TIMEOUT = 600    # the project's plan: its pages drawn
TOOL_TIMEOUT = 1800   # one tool's run (the accessibility check draws every page)
SETTINGS = ("stylelint", "eslint", "htmlvalidate")   # (each tool's own settings, by its key in the package.json)


def standards_on(rules) -> list[str]:
    """DHTML's standards that are on (callboard/standards.toml's, each a toggle of the checks' schema, read through the
    shared code: checks.ticked)."""
    if rules is None:
        return []
    return [k for k in standards.catalog("webcheck") if checks.ticked(rules, k)]


def standard_rules(rules, package: dict) -> dict:
    """What the standards that are on add to ESLint's and Stylelint's own settings for the run: {"eslint": {"rules",
    "plugins"}, "stylelint": {"rules"}}, each rule one the project's own settings (``package``'s) don't set already."""
    on = standards_on(rules)

    def own(tool: str) -> dict:
        return (package.get(tool) or {}).get("rules") or {}
    return {"eslint": {"rules": standards.rules_of(on, "eslint", own("eslint")), "plugins": standards.eslint_plugins(on),
                       **({"typed": True} if standards.eslint_typed(on) else {})},
            "stylelint": {"rules": standards.rules_of(on, "stylelint", own("stylelint"))}}


def inline(rules) -> bool:
    """Whether ESLint reads the script inside each page's <script> tags too (a standard that's on says ``inline``)."""
    cat = standards.catalog("webcheck")
    return any(cat[k].get("inline") for k in standards_on(rules))


def as_drawn(rules) -> bool:
    """Whether html-validate reads each page the accessibility check draws, as it's drawn, too (a standard that's on
    says ``drawn``)."""
    cat = standards.catalog("webcheck")
    return any(cat[k].get("drawn") for k in standards_on(rules))


def package_folder(rules) -> str:
    """The folder of the package.json the checks read, from the project's root ("" when it has none): [dhtml] package,
    else the root's own, else dev's."""
    named = checks.setting(rules, "package").strip().rstrip("/")
    if named:
        return named
    for folder in (".", "dev"):
        if os.path.isfile(os.path.join(ROOT, folder, "package.json")):
            return folder
    return ""


def package_json(folder: str) -> dict:
    """That package.json ({} when there's none, or it can't be read)."""
    if not folder:
        return {}
    try:
        with open(os.path.join(ROOT, folder, "package.json"), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def config():
    """The project's settings, every layer of them (callboard.toml, the local file, my standard), None outside a project."""
    from callboard import policy
    try:
        return policy.Config(policy.find_file()) if policy.find_file() else None
    except ConfigError:
        return None


def targets(package: dict) -> list[str]:
    """The target browsers, a Browserslist query: the package.json's "browserslist" (or the key CALLBOARD_WEB_TARGETS
    names, where it has it), else Browserslist's own defaults."""
    key = os.environ.get("CALLBOARD_WEB_TARGETS", "")
    got = package.get(key) if key else None
    got = got or package.get("browserslist") or ["defaults"]
    return [got] if isinstance(got, str) else [str(q) for q in got]


def web_files(folders: list[str]) -> list[str]:
    """The web's files, from the project's root: in ``folders``, their .css, .html and scripts; with none named, every
    .css and .html the project has and the scripts in the folders that hold one (a script beside a page is the page's;
    one elsewhere is Node's or a tool's, and not for a browser). Never a minified copy (*.min.*)."""
    patterns = [f"*{ext}" for ext in (*PAGES, *SCRIPTS)]
    if folders:
        got = checks.project_files(*patterns, under=tuple(f.strip("/") for f in folders))
    else:
        got = checks.project_files(*patterns)
        beside = {os.path.dirname(f) for f in got if f.endswith(PAGES)}
        got = [f for f in got if f.endswith(PAGES) or os.path.dirname(f) in beside]
    return [f for f in got if ".min." not in os.path.basename(f)]


def tsconfig(folder: str, named: str = "", package: dict | None = None) -> str:
    """The project's TypeScript config for its scripts ("" when it keeps none): the one [dhtml] tsconfig names
    (``named``, from the project's root); else a jsconfig.json or tsconfig.json, the package folder's before the root's;
    else the one the package.json's own scripts build with (``tsc -p tsconfig.server.json``: ``package``'s), as the
    project checks its own code; else a tsconfig.<what>.json, where it keeps one alone."""
    if named:
        path = os.path.join(ROOT, named)
        return path if os.path.isfile(path) else ""
    for where in dict.fromkeys((folder or ".", ".")):
        for name in ("jsconfig.json", "tsconfig.json"):
            path = os.path.join(ROOT, where, name)
            if os.path.isfile(path):
                return path
    for cmd in ((package or {}).get("scripts") or {}).values():
        for m in TSC_PROJECT.finditer(str(cmd)):
            path = os.path.join(ROOT, folder or ".", m.group(1).strip("'\""))
            if os.path.isfile(path):
                return os.path.normpath(path)
    from callboard import policy
    for where in dict.fromkeys((folder or ".", ".")):   # (else the one config named for what it builds, where there's one alone)
        try:
            named_for = sorted(n for n in os.listdir(os.path.join(ROOT, where)) if policy.is_tsconfig(n) and os.path.isfile(os.path.join(ROOT, where, n)))
        except OSError:
            continue
        if len(named_for) == 1:
            return os.path.normpath(os.path.join(ROOT, where, named_for[0]))
    return ""


TSC_PROJECT = re.compile(r"\btsc\b[^&|;]*?(?:-p|--project)[ =](\S+\.json)")   # (a package.json script's tsc -p <config>)
ESLINT_CONFIGS = tuple(f"eslint.config.{ext}" for ext in ("js", "mjs", "cjs", "ts", "mts", "cts"))   # (ESLint's flat config, as it looks for it)


def eslint_config(folder: str) -> str:
    """The project's own ESLint flat config (eslint.config.js, .mjs…: "" when it keeps none), the package folder's
    before the root's, as ESLint finds it from there."""
    for where in dict.fromkeys((folder or ".", ".")):
        for name in ESLINT_CONFIGS:
            path = os.path.join(ROOT, where, name)
            if os.path.isfile(path):
                return os.path.normpath(path)
    return ""


def own_eslint(folder: str) -> dict | None:
    """ESLint as the project runs it, where it keeps its own flat config: {"config", "files"} — the config, and every
    script of the project's (what git keeps, never a minified copy) for it to lint the ones it targets, as ``eslint .``
    does. callboard/webcheck.js lays the standards that are on over it, and still lints the scripts beside the pages
    that config leaves out, as it does in a project with none. None where it keeps none."""
    config = eslint_config(folder)
    if not config:
        return None
    scripts = [f for f in checks.project_files(*(f"*{ext}" for ext in SCRIPTS)) if ".min." not in os.path.basename(f)]
    return {"config": config, "files": [{"path": os.path.join(ROOT, f), "as": f} for f in scripts]}


def planned(cmd: str, out: str) -> tuple[dict, str]:
    """The project's plan (its command's JSON), or {} and why it couldn't say. The command is the project's own, run in
    the project as its tests are, with the folder to make its files in (CALLBOARD_WEB_OUT)."""
    try:
        got = subprocess.run(shlex.split(cmd), cwd=ROOT, capture_output=True, text=True, timeout=PLAN_TIMEOUT,
                             env=dict(os.environ, CALLBOARD_WEB_OUT=out, CALLBOARD_PROGRESS="", CALLBOARD_DETAIL=""))
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        return {}, f"the plan ({cmd}) couldn't run: {e}"
    if got.returncode != 0:
        return {}, f"the plan ({cmd}) stopped: {checks.last_line(got)}"
    try:
        plan = json.loads(got.stdout)
    except ValueError:
        return {}, f"the plan ({cmd}) didn't print JSON"
    if not isinstance(plan, dict):
        return {}, f"the plan ({cmd}) printed JSON that isn't an object"
    return plan, ""


def own_install(key: str, package: dict, folder: str, pinned) -> tuple[str | None, str]:
    """Where tool ``key`` is installed: the project's own package folder when its package.json names the tool (None and
    what to run when it isn't installed there yet), else the folder callboard fetched it into at its pin (``pinned``:
    checks.packages for it)."""
    name = TOOLS[key][1]
    named = {**(package.get("dependencies") or {}), **(package.get("devDependencies") or {})}
    if folder and name in named:
        where = os.path.join(ROOT, folder)
        if os.path.isfile(os.path.join(where, "node_modules", *name.split("/"), "package.json")):
            return where, ""
        return None, f"{name} isn't installed: 'npm ci --prefix {folder}'"
    return pinned()


COMPAT = ("plugin/no-unsupported-browser-features", "compat/compat", "web-compat/compat")   # (the rules that say what a browser lacks)


def findings(tool: str, got: list) -> list[Finding]:
    """A tool's findings as callboard/webcheck.js printed them."""
    return [Finding(tool, str(f.get("path") or ""), int(f.get("line") or 0), int(f.get("col") or 0),
                    str(f.get("severity")) if f.get("severity") in checks.SEVERITIES else "error", str(f.get("message") or ""), str(f.get("code") or ""))
            for f in got if isinstance(f, dict)]


KEPT = ("stylelint", "eslint", "typescript", "htmlvalidate")   # (the tools that only read files: their answer kept; the others draw pages in a browser)
READ_ENV = ("NODE_OPTIONS", "NODE_PATH", "BROWSERSLIST_ENV", "BROWSERSLIST_CONFIG", "BROWSERSLIST_STATS", "CALLBOARD_WEB_TARGETS")


@functools.cache
def node_version() -> str:
    """The Node on this computer, as it says ("v22.11.0"); "" where it can't."""
    try:
        return subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def tool_reads(key: str, sent: dict, scratch: str) -> str:
    """Everything a run of tool ``key`` on the job ``sent`` reads, as one word (checks.reads, the check tools' own):
    the job (a file the plan made by what's in it, not by this run's folder for it), Node, callboard's harness, every
    file of the project git doesn't ignore (the tools' own settings, what a script imports), and the tool's install.
    "" where that can't be known (no git, no Node, a made file gone): the tool is simply run."""
    import hashlib
    try:
        got = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "-co", "--exclude-standard"], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    node = node_version()
    if got.returncode != 0 or not node:
        return ""
    names = sorted(n for n in got.stdout.decode("utf-8", "replace").split("\0") if n)
    files = [n for n in names if os.path.isfile(os.path.join(ROOT, n))]
    made = []
    for f in sent.get("files") or []:
        if f.get("made"):
            try:
                with open(f["path"], "rb") as fh:
                    made.append((f.get("as"), hashlib.sha256(fh.read()).hexdigest()))
            except OSError:
                return ""
    where = str(sent.get("packages") or "")
    name = TOOLS[key][1]
    install = [os.path.join(where, x) for x in ("package.json", "package-lock.json", os.path.join("node_modules", ".package-lock.json"),
                                                os.path.join("node_modules", *name.split("/"), "package.json"))]
    job = json.dumps({k: v for k, v in sent.items() if k != "files"} | {"files": [f for f in sent.get("files") or [] if not f.get("made")]},
                     sort_keys=True, default=str).replace(scratch, "<scratch>")
    said: list[object] = ["webcheck", key, os.path.realpath(ROOT), node, job, made, [n for n in names if n not in set(files)], [(k, os.environ.get(k)) for k in READ_ENV]]
    return checks.reads(said, files, [HARNESS, *install])


WHOLE_ENV = (*READ_ENV, "CALLBOARD_CHROMIUM", "CALLBOARD_RULES", "CALLBOARD_GATE", "CALLBOARD_DIFF", "CALLBOARD_CAP", "CALLBOARD_TAG", "CALLBOARD_BRANCH",
             "CALLBOARD_INTEGRATION", "CALLBOARD_ONLY_TOOL", "CALLBOARD_DEFAULTS", "CALLBOARD_CONFIG", "PLAYWRIGHT_BROWSERS_PATH", "PATH", "VIRTUAL_ENV", "PYTHONPATH")
BROWSERS = ("~/Library/Caches/ms-playwright", "~/.cache/ms-playwright")   # (where Playwright keeps the browsers it fetched)


# What of the environment a part of the tools goes by, beside the rules it's held to as they stand: a whole run that
# found nothing, by the same, stands for each of its tools (``part_reads``).
PART_ENV = (*READ_ENV, "CALLBOARD_CHROMIUM", "CALLBOARD_DEFAULTS", "CALLBOARD_CONFIG", "PLAYWRIGHT_BROWSERS_PATH")
ALL = "webcheck-all"   # (the whole run's clean pass, kept for the runs of fewer tools)


def part_reads(folder: str, rules) -> str:
    """What a run of some of the tools reads, as one word a whole run by the same rules has too: all ``whole_reads``
    reads, but for what was asked and for the block's own context — in their place each rule and setting as it
    stands (rules.said()). A whole run that found nothing at all stands for any of its tools run alone by the same
    rules on the same files: the project's own test of one tool, run beside the board's DHTML block, is that block's
    run, the pages drawn once. "" where it can't be known."""
    return whole_reads(["--part"], folder, [list(rules.said()), [(k, os.environ.get(k)) for k in PART_ENV]]) if rules is not None else ""


def whole_reads(argv: list[str], folder: str, held: list | None = None) -> str:
    """Everything a whole run of this tool reads, as one word (checks.project_reads): every file of the project (its
    pages, its settings, the plan's own code), this Python and its packages (the plan is the project's code), Node,
    the tools callboard fetched and the browsers Playwright did (each folder by name and when it was written), the
    project's own packages for them, the shared page checks as they stand beside their source, what the run was
    asked and what of the environment it goes by. "" where that can't be known: the tool is simply run."""
    from callboard import standard, templates
    node = node_version()
    if not node:
        return ""
    try:
        pages = json.dumps(templates.state(ROOT, "pagechecks"), sort_keys=True, default=str)
        mine = bool(standard.mine(ROOT, standard.load())[0])
    except (ConfigError, OSError, ValueError, KeyError):
        return ""
    kept: list[object] = []
    for where in (checks.CACHE, *(os.path.expanduser(b) for b in ((os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or ""), *BROWSERS) if b)):
        try:
            kept.append((where, sorted((n, os.stat(os.path.join(where, n)).st_mtime_ns) for n in os.listdir(where))))
        except OSError:
            kept.append((where, None))
    own = [os.path.join(ROOT, folder, n) for n in ("package-lock.json", os.path.join("node_modules", ".package-lock.json"))] if folder else []
    cfg = config()
    local = [p for p in ((cfg.path, getattr(cfg, "local_path", "")) if cfg is not None else ()) if p]
    # (``held``: what stands in place of the run's own context — part_reads)
    said: list[object] = ["webcheck-whole", list(argv), node, pages, mine, kept, held if held is not None else [(k, os.environ.get(k)) for k in WHOLE_ENV]]
    return checks.project_reads(said, [HARNESS, *own, *local], packages=True)


def tool_run(key: str, job: dict, pinned) -> Outcome:
    """One tool run by callboard/webcheck.js on its job, and what it found."""
    name = TOOLS[key][0]
    if not shutil.which("node"):
        return Outcome(name, "", None, f"{name} needs Node, which isn't installed")
    where, why = own_install(key, job["package"], job["folder"], pinned)
    if not where:
        return Outcome(name, "", None, why)
    path = os.path.join(job["scratch"], f"{key}.json")
    sent = {k: v for k, v in job.items() if k not in ("package", "folder", "scratch", "lacks", "once")} | {"packages": where}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(sent, fh)
    cmd = ["node", HARNESS, key, path]
    if key in DRAWS or job.get("drawer"):   # (it draws the pages: kept by what the pages' servers read — drawn_run)
        got, run = drawn_run(key, sent, job["scratch"], cmd)
    else:
        # (what it's done with, as it goes: the bar; a tool that only reads files, with nothing it reads changed since its
        # last run here, says that run's answer again and isn't run — the shared code's, checks.json_out)
        got, run = checks.json_out(cmd, timeout=TOOL_TIMEOUT, streaming=True, unless=job["scratch"],
                                   kept=(f"webcheck-{key}", lambda: tool_reads(key, sent, job["scratch"])) if key in KEPT and not job.get("drawn_from") else None)   # (pages it reads as drawn: read anew)
    if not isinstance(got, dict):
        return Outcome(name, "", None, f"{name} didn't run: {checks.last_line(run)}")
    if got.get("error"):
        return Outcome(name, str(got.get("version") or ""), None, f"{name} didn't run: {got['error']}")
    found = findings(name, got.get("findings") or [])
    if job.get("lacks") is not None:   # (measuring: what the browsers lack is the measure's, not a finding)
        job["lacks"].extend(f.message for f in found if f.code in COMPAT)
        found = [f for f in found if f.code not in COMPAT]
    return Outcome(name, str(got.get("version") or ""), found)


DRAWS = ("axe", "pages")   # (the tools that draw the plan's pages in a browser; html-validate too, with a "drawer")


def drawn_said(key: str, sent: dict, scratch: str) -> list[object] | None:
    """What a drawing tool's run is told and runs with, beside what the pages' servers read (callboard/readset.py's
    context): the job (its folder for this run left out), each file it's handed by what's in it, callboard's harness and
    the page checks' code that starts the servers, the tool's install and the Playwright that draws, Node and what of
    the environment it goes by. None where that can't be known: the tool is simply run."""
    from callboard import readset, templates
    where, drawer = str(sent.get("packages") or ""), str(sent.get("drawer") or "")
    installs = [os.path.join(where, x) for x in ("package.json", "package-lock.json", os.path.join("node_modules", ".package-lock.json"),
                                                 os.path.join("node_modules", *TOOLS[key][1].split("/"), "package.json"), os.path.join("node_modules", "playwright-core", "package.json"))]
    if drawer:   # (the Playwright that draws html-validate's pages: the accessibility check's install)
        installs.append(os.path.join(drawer, "node_modules", "playwright-core", "package.json"))
    template = str(sent.get("template") or os.path.join(templates.source("pagechecks")[0], "pagechecks.js"))
    files = [(str(f.get("as")), str(f.get("path"))) for f in sent.get("files") or []] + [
        ("<harness>", HARNESS), ("<cli>", os.path.join(home.LIB, "cli.js")), ("<pagechecks>", template)]
    job = json.dumps({k: v for k, v in sent.items() if k not in ("files", "capture", "drawn_from")}, sort_keys=True, default=str).replace(scratch, "<scratch>")
    return readset.context((sent.get("a11y") or {}).get("servers") or {}, files, installs, node_version(),
                           ["webcheck-drawn", key, job, [(k, os.environ.get(k)) for k in PART_ENV]])


def drawn_run(key: str, sent: dict, scratch: str, cmd: list[str]) -> tuple[object | None, subprocess.CompletedProcess]:
    """A drawing tool's run, or its last clean one said again: where the plan's pages are drawn from servers that are
    all Python, each says what it read as it runs (callboard/readset.py), and a run that found nothing is kept with all
    of that; the next with the same job and the same files read, within the day, is that run (its pages as drawn too,
    where it keeps them: "capture"), nothing drawn. Anything else — a finding, a page that didn't draw, a server that
    didn't say what it read, a file changed while it ran — keeps nothing, and the next run draws them all again."""
    from callboard import readset
    servers = (sent.get("a11y") or {}).get("servers") or {}
    said = drawn_said(key, sent, scratch) if servers else None
    kept_as = f"webcheck-{key}-drawn"
    capture = str(sent.get("capture") or "")
    if said is not None:
        hit = readset.kept(kept_as, said)
        if hit is not None and isinstance(hit["answer"], dict) and (not capture or isinstance(hit["extra"], str)):
            if capture:
                with open(capture, "w", encoding="utf-8") as fh:
                    fh.write(hit["extra"])
            return hit["answer"], subprocess.CompletedProcess(cmd, 0, json.dumps(hit["answer"]), "")
    records = os.path.join(scratch, f"reads-{key}")
    started = time.time()
    got, run = checks.json_out(cmd, timeout=TOOL_TIMEOUT, streaming=True, env=readset.recording(records) if said is not None else None)
    clean = isinstance(got, dict) and not got.get("error") and not got.get("findings")
    if said is not None and clean:
        read = readset.collect(records)
        if read is not None and readset.covers(read, servers):
            extra = None
            if capture:
                try:
                    with open(capture, encoding="utf-8") as fh:
                        extra = fh.read()
                except OSError:
                    return got, run   # (its pages as drawn weren't kept: nothing kept)
            readset.keep(kept_as, said, read, got, extra, started)
    return got, run


# Each tool's run: the project's own install of it, else callboard's at its pin (checks.packages).
def stylelint(job: dict) -> Outcome:
    """Stylelint on the CSS, as written and as the oldest targets get it."""
    return tool_run("stylelint", job, lambda: checks.packages("stylelint"))


def eslint(job: dict) -> Outcome:
    """ESLint on the pages' scripts; with a standard that reads their types on (js_promises), typescript-eslint's parser
    and plugin at their pin (``typed``: tools.toml's [tseslint], with the TypeScript they read), even where the project
    runs its own ESLint."""
    if ((job.get("standards") or {}).get("eslint") or {}).get("typed"):
        where, why = checks.packages("tseslint")
        if not where:
            return Outcome(TOOLS["eslint"][0], "", None, f"{TOOLS['eslint'][0]} didn't run: {why}")
        job = dict(job, typed=where)
    # (the project's own ESLint: what callboard lays over it — its presets, the browsers' plugin, the standards' plugins —
    # from callboard's own at its pin, where the project's install hasn't them: ``beside``)
    if TOOLS["eslint"][1] in {**(job["package"].get("dependencies") or {}), **(job["package"].get("devDependencies") or {})}:
        beside, _ = checks.packages("eslint")
        if beside:
            job = dict(job, beside=beside)
    return tool_run("eslint", job, lambda: checks.packages("eslint"))


def typescript(job: dict) -> Outcome:
    """TypeScript's check of the scripts the project's jsconfig.json or tsconfig.json names."""
    return tool_run("typescript", job, lambda: checks.packages("typescript"))


class DrawnOnce:
    """One drawing of the plan's pages for both the tools that read them as drawn, where a run has both: axe-core's
    pass keeps each page's document as it drew it (before axe-core is put in it: the job's "capture"), and html-validate
    reads those (its "drawn_from") instead of drawing every page again. Whichever of the two asks first runs the pass;
    the other waits for it, and has its outcome."""

    def __init__(self, scratch: str):
        """A run's one drawing, its pages as drawn kept in ``scratch`` (the run's own folder)."""
        self.capture = os.path.join(scratch, "drawn.json")
        self._lock = threading.Lock()
        self._axe: Outcome | None = None

    def axe(self, job: dict) -> Outcome:
        """axe-core's outcome, its pass run (once) with the pages as drawn kept."""
        with self._lock:
            if self._axe is None:
                self._axe = axe_pass(dict(job, capture=self.capture))
            return self._axe


def htmlvalidate(job: dict) -> Outcome:
    """html-validate on the pages; with html_as_drawn, on each page as Chromium draws it too — by the accessibility
    check's Playwright (its install: the project's own, else callboard's at its pin), its pages at once borrowed as
    axe-core's are. Where the same run checks them with axe-core too, the pages as its pass drew them (DrawnOnce)."""
    if not (job.get("drawn") and (job.get("a11y") or {}).get("pages")):
        return tool_run("htmlvalidate", job, lambda: checks.packages("htmlvalidate"))
    once = job.get("once")
    if isinstance(once, DrawnOnce):
        once.axe(job)   # (its own outcome is axe-core's to say: a pass that couldn't draw leaves no pages, said below)
        return tool_run("htmlvalidate", dict(job, drawn_from=once.capture), lambda: checks.packages("htmlvalidate"))
    drawer, why = own_install("axe", job["package"], job["folder"], lambda: checks.packages("axe"))
    if not drawer:
        return Outcome(TOOLS["htmlvalidate"][0], "", None, f"{TOOLS['htmlvalidate'][0]} can't draw the pages: {why}")
    from callboard import budget
    with budget.Borrowed(job["workers"]) as held:
        return tool_run("htmlvalidate", dict(job, workers=held.count, drawer=drawer), lambda: checks.packages("htmlvalidate"))


def axe(job: dict) -> Outcome:
    """axe-core's accessibility check of each page, drawn in Chromium by Playwright (the one pass html-validate's pages
    as drawn are read from too, where the run has both: DrawnOnce)."""
    once = job.get("once")
    return once.axe(job) if isinstance(once, DrawnOnce) else axe_pass(job)


def axe_pass(job: dict) -> Outcome:
    """axe-core's pass over the pages: its pages at once borrowed from the computer's workers while it draws them
    (budget.Borrowed), so they count against the other checks' and runs'."""
    from callboard import budget
    with budget.Borrowed(job["workers"]) as held:
        return tool_run("axe", dict(job, workers=held.count), lambda: checks.packages("axe"))


def page_checks(job: dict) -> Outcome:
    """The page checks (the template: callboard/templates.py) run here on each page, for a project that keeps no copy:
    their pages at once borrowed as axe-core's are (the plan's "workers")."""
    from callboard import budget
    with budget.Borrowed(job["workers"]) as held:
        return tool_run("pages", dict(job, a11y=dict(job.get("a11y") or {}, workers=held.count)), lambda: checks.packages("pages"))


def page_copy(st: dict, mine: bool) -> Outcome:
    """The project's copy of the page checks' template, as callboard/templates.py finds it: its own tests run it, so
    here it's only said whether it's there, as written and current. One that isn't there is a finding only in a project
    of the person's own (elsewhere it's run here instead: ``pages``)."""
    if st["state"] == "missing":
        return Outcome("Page checks", "", [Finding("Page checks", "", 0, 0, "warning", f"not in this project: add {st['folder']} (the Integrations page, DHTML's tools), and say its pages in {st['settings']}", "template")] if mine else [])
    severity = {"edited": "error", "behind": "warning"}.get(st["state"], "")
    where = "your MyStandards" if st.get("from") == "MyStandards" else "callboard's template"
    said = {"edited": "edited by hand: put it back as the template has it (the Integrations page: Update the copy)", "behind": f"behind {where}: Update the copy"}
    return Outcome("Page checks", "", [Finding("Page checks", line.split(":")[0], 0, 0, severity, f"{line}: {said[st['state']]}", "template") for line in st["lines"]] if severity else [])


def main() -> int:
    """``callboard tool webcheck``: each tool the project has ticked and has files for, run, and the result said."""
    from callboard import cli  # (callboard/cli.py: the version every tool says)
    ap = argparse.ArgumentParser(prog="callboard tool webcheck", description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--version", action="version", version=f"callboard webcheck {cli.version()}")
    ap.add_argument("--only", action="append", choices=list(TOOLS), default=[], metavar="TOOL", help="that tool alone, of the ones ticked (may be given again)")
    ap.add_argument("--skip", action="append", choices=list(TOOLS), default=[], metavar="TOOL", help="every ticked tool but that one (may be given again)")
    ap.add_argument("--fresh", action="store_true", help="run every tool whatever was kept: without it, a run that found nothing isn't made again while nothing it reads "
                                                         "has changed (the project's files, the tools, the browsers, the settings), within the day")
    args = ap.parse_args()
    if args.fresh:
        os.environ[checks.FRESH_VAR] = "1"
    checks.getting_ready("dhtml", "reading the settings", 0, 3)   # (its block's bar at once: the steps before its tools run)
    rules = checks.tool_rules("webcheck")
    folder = package_folder(rules)
    package = package_json(folder)
    files = web_files(checks.listed(rules, "folders"))
    plan_cmd = checks.setting(rules, "plan").strip()
    # (the whole run, where its last here found nothing in any tool and nothing it reads has changed since — the
    # project's files, the tools, the browsers, the settings: said again, the plan not built and no page drawn; the
    # shared code's, checks.clean_before. Only for a project with its own callboard.toml, never while a setting is
    # tried: there the run measures)
    cfg0 = config()
    steady = rules is not None and cfg0 is not None and not (cfg0.defaults or cfg0.local_only) and not toolsettings.trial()
    asked = [a for a in sys.argv[1:] if a != "--fresh"]
    whole = whole_reads(asked, folder) if steady else ""
    import hashlib
    as_asked = "webcheck" + (f"-{hashlib.sha256(' '.join(asked).encode()).hexdigest()[:8]}" if asked else "")   # (a run of fewer tools: its own, the whole run's kept beside it)
    before = checks.clean_before(as_asked, whole)
    if before is not None:
        return checks.run(checks.clean_again(before, "callboard tool webcheck --fresh"), bar="dhtml", rules=rules)
    # (some of the tools, where the whole run found nothing by the same rules and nothing it reads has changed: each of
    # the tools asked for said again from it — every one of them a tool that run ran; part_reads)
    part = part_reads(folder, rules) if steady and whole else ""
    wanted = {TOOLS[k][0] for k in TOOLS if checks.ticked(rules, k) and (not args.only or k in args.only) and k not in args.skip} if asked and part else set()

    def of_whole() -> dict | None:
        got = checks.clean_before(ALL, part) if wanted else None
        return dict(got, checks=[c for c in got["checks"] if c["name"] in wanted]) if got is not None and wanted <= {c["name"] for c in got["checks"]} else None
    before = of_whole()
    if before is not None:
        return checks.run(checks.clean_again(before, "callboard tool webcheck --fresh"), bar="dhtml", rules=rules)
    # (the very same run under way beside this one — two boards on one folder: waited for, and what it kept said again,
    # the pages drawn once for both; the shared code's, checks.under_way)
    turn = contextlib.ExitStack()
    if whole and turn.enter_context(checks.under_way(checks.answer_file(f"clean-{as_asked}"), whole, not os.environ.get(checks.FRESH_VAR),
                                                     lambda: checks.status("waiting for the same checks, under way in another run"), checks.CLEAN_DAYS)):
        before = checks.clean_before(as_asked, whole)
        if before is not None:
            turn.close()
            return checks.run(checks.clean_again(before, "callboard tool webcheck --fresh"), bar="dhtml", rules=rules)
    # (the whole run's turn is the turn of each of its tools too: a run of some of them started beside it waits for it,
    # and says what it kept; the whole run waits for none of those, and they for none of each other — shared)
    if part and turn.enter_context(checks.under_way(checks.answer_file(f"clean-{ALL}"), part, bool(asked) and not os.environ.get(checks.FRESH_VAR),
                                                    lambda: checks.status("waiting for the same checks, under way in another run"), checks.CLEAN_DAYS,
                                                    shared=bool(asked))):
        before = of_whole()
        if before is not None:
            turn.close()
            return checks.run(checks.clean_again(before, "callboard tool webcheck --fresh"), bar="dhtml", rules=rules)
    with turn, tempfile.TemporaryDirectory(prefix="callboard-web-") as scratch:
        if plan_cmd:
            checks.getting_ready("dhtml", f"building the page plan ({plan_cmd})", 1, 3)
        plan, plan_why = planned(plan_cmd, scratch) if plan_cmd else ({}, "")
        checks.getting_ready("dhtml", "the target browsers and each tool's settings", 2, 3)
        made = [{"path": str(f["path"]), "as": str(f.get("as") or os.path.basename(str(f["path"]))), "made": True}
                for f in plan.get("files") or [] if isinstance(f, dict) and f.get("path")]
        every: list[dict] = [{"path": os.path.join(ROOT, f), "as": f} for f in files] + made
        ts = tsconfig(folder, checks.setting(rules, "tsconfig").strip(), package)
        on_eslint = checks.ticked(rules, "eslint")
        a11y = plan.get("a11y") if isinstance(plan.get("a11y"), dict) else None
        if a11y is None:   # (no plan for it: each page as it is, from its file)
            pages = [f for f in files if f.endswith(TOOLS["axe"][2])]
            a11y = {"pages": [{"url": "file://" + os.path.join(ROOT, f), "label": f} for f in pages]}
        # the target browsers: every layer's together (callboard/browsers.py), unless a run names another key of the package.json
        from callboard import browsers, budget
        # (asked layer by layer only where a layer names some: [<id>] browsers; else the package.json's own, as it was)
        found = browsers.layers(config(), rules.id, package) if rules is not None and not os.environ.get("CALLBOARD_WEB_TARGETS") and checks.listed(rules, "browsers") else []
        said = [x for x in found if not x.get("off")]
        # no layer names any, the project's own package.json neither: nothing is asked of the code — the run measures how
        # far back it works as it stands (against the widest list), keeps that as its baseline, and finds nothing in it
        # — only in a project with no callboard.toml: one that has it is held to what its configs choose and nothing is
        # measured, so with no browsers named there, none is asked of the code and none is checked
        unnamed = rules is not None and not found and not package.get("browserslist") and not os.environ.get("CALLBOARD_WEB_TARGETS")
        cfg = config()
        configured = cfg is not None and not (cfg.defaults or cfg.local_only)
        measuring = unnamed and not configured
        lacks: list[str] = []
        tool_layers = toolsettings.layers(config(), rules.id, toolsettings.files(ROOT, (folder, package))) if rules is not None else []   # (mine and my standard's, over the project's)
        job = {"root": ROOT, "files": every, "targets": browsers.years(browsers.YEARS[0], True) if measuring else targets(package), "layers": [x["queries"] for x in said] if len(said) > 1 or (said and said[0]["layer"] != "baseline") else [],
               "nocompat": (bool(found) and not said) or (unnamed and configured),   # (every layer that speaks of browsers says not to check them; or, with a callboard.toml, none names any)
               "graceful": package.get("graceful") or {},
               "settings": {k: v for k in SETTINGS if (v := toolsettings.settings(k, package.get(k), tool_layers)) is not None},
               "tsconfig": ts, "a11y": a11y, "chromium": os.environ.get("CALLBOARD_CHROMIUM", ""),
               # (the pages axe-core draws at once: as many as one tool has workers — most of a page's time is waiting for it
               # to draw — but never more than the CPU cores it may use: budget.pages)
               "workers": budget.pages(budget.each(budget.folder())),
               "package": package, "folder": folder, "scratch": scratch,   # (the last four: this tool's, not the job Node reads)
               "lacks": lacks if measuring else None,
               # (the tools that take theirs another way: TypeScript's as tsc's own flags, axe-core's — it has no file — as
               # its run's options, the page checks' when they're run here: the checks to leave out, how long each page is watched)
               "flags": {"typescript": toolsettings.flags("typescript", tool_layers)},
               "inline": inline(rules),   # (ESLint and TypeScript on each page's own script too: standards.toml's inline)
               "drawn": as_drawn(rules),   # (html-validate on each page as Chromium draws it too: standards.toml's drawn)
               "standards": standard_rules(rules, package),   # (the rules the standards that are on lay over each tool's own)
               "axe": toolsettings.overrides("axe", tool_layers),
               "skip": (toolsettings.in_effect(tool_layers).get("pages_skip") or {}).get("value")}
        waits = (toolsettings.in_effect(tool_layers).get("pages_wait") or {}).get("value")
        if waits:
            job["a11y"] = dict(a11y, live_wait=waits)

        def ends(key: str) -> tuple[str, ...]:   # (what a tool reads: ESLint and TypeScript each page too, where they read their own scripts)
            return TOOLS[key][2] + (TOOLS["htmlvalidate"][2] if key in ("eslint", "typescript") and job["inline"] else ())

        # (ESLint with the project's own config: every script it may target too — webcheck.js lints the ones it does)
        own = own_eslint(folder) if on_eslint else None
        own_scripts = [f["as"] for f in own["files"]] if own else []
        job["eslint_own"] = own

        def reads(key: str) -> list[str]:
            return list(dict.fromkeys([*(f for f in files if f.endswith(ends(key))), *(own_scripts if key == "eslint" else [])]))

        def any_of(key: str) -> bool:
            return (any(f["path"].endswith(ends(key)) for f in every) or (key == "eslint" and bool(own_scripts))
                    or (key == "htmlvalidate" and bool(job["drawn"] and a11y.get("pages"))))

        # (the tools the project has on, each only where it has something to read: a project with no page has no
        # html-validate to run, one with no jsconfig no TypeScript; the accessibility check where it's ticked)
        on = {"stylelint": checks.ticked(rules, "stylelint"), "eslint": checks.ticked(rules, "eslint"), "typescript": checks.ticked(rules, "typescript"),
              "htmlvalidate": checks.ticked(rules, "htmlvalidate"), "axe": checks.ticked(rules, "axe"), "pages": checks.ticked(rules, "pages")}
        on = {key: ticked and (not args.only or key in args.only) and key not in args.skip for key, ticked in on.items()}   # (by hand: fewer of them)
        # (axe-core and html-validate's pages as drawn, both in this run: the pages drawn once for the two — DrawnOnce)
        if on["axe"] and a11y.get("pages") and on["htmlvalidate"] and job["drawn"] and any_of("htmlvalidate"):
            job["once"] = DrawnOnce(scratch)
        ran = [*([Check("Stylelint", lambda: stylelint(job), lambda: reads("stylelint"))] if on["stylelint"] and any_of("stylelint") else []),
               *([Check("ESLint", lambda: eslint(job), lambda: reads("eslint"))] if on["eslint"] and any_of("eslint") else []),
               *([Check("TypeScript", lambda: typescript(job), lambda: reads("typescript"))] if on["typescript"] and ts else []),
               *([Check("html-validate", lambda: htmlvalidate(job), lambda: reads("htmlvalidate"))] if on["htmlvalidate"] and any_of("htmlvalidate") else []),
               *([Check("axe-core", lambda: axe(job), lambda: reads("axe"))] if on["axe"] and a11y.get("pages") else [])]
        if on["pages"]:   # (a copy in the project: its own tests run it, said here as it stands; none, in someone else's: run here)
            from callboard import standard, templates
            st = templates.state(ROOT, "pagechecks")
            try:
                mine = standard.mine(ROOT, standard.load())[0]
            except ConfigError:
                mine = False
            if st["state"] == "opted_out":
                pass   # (left out in callboard.toml, with the reason: the My standard check says it)
            elif st["state"] != "missing" or mine:
                ran.append(Check("Page checks", lambda: page_copy(st, mine), list))
            elif a11y.get("pages"):
                job["template"] = os.path.join(templates.source("pagechecks")[0], "pagechecks.js")   # (the person's own, where they keep one)
                ran.append(Check("Page checks", lambda: page_checks(job), lambda: reads("pages")))
        if plan_why:   # (the plan that couldn't say: said as a check that couldn't run, never passed over)
            ran.insert(0, Check("Plan", lambda: Outcome("The plan", "", None, plan_why), list))
        done = checks.run(ran, bar="dhtml", rules=rules, facts=None if ran else ["no CSS, script or page to check"],
                          clean=(as_asked, whole, lambda: whole_reads(asked, folder)) if whole and ran else None)
        if part and not asked:   # (the whole run, kept clean or not: kept so, or not, for the runs of fewer tools too)
            checks.clean_also(as_asked, whole, ALL, part, lambda: part_reads(folder, rules))
        if measuring and rules is not None and not toolsettings.trial() and any(k in ("stylelint", "eslint", "htmlvalidate") and v for k, v in on.items()):
            try:
                kept = browsers.measure(lacks, browsers.packages(ROOT, folder))
                os.makedirs(os.path.dirname(browsers.measure_file(ROOT, rules.id)), exist_ok=True)
                with open(browsers.measure_file(ROOT, rules.id), "w", encoding="utf-8") as fh:
                    json.dump(kept, fh)
            except OSError:
                pass
        return done


if __name__ == "__main__":
    sys.exit(main())
