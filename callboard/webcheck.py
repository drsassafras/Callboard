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
                       lacks but the pages can do without ({feature: why}), "stylelint", "eslint" and "htmlvalidate" each
                       tool's own settings (not set: its recommended checks). A tool that package.json names (in its
                       dependencies) is the project's own install of it, with what goes with it; else each is fetched
                       at its pin in callboard/tools.toml the first time it runs.
    [dhtml] plan       a command of the project's that prints, as JSON, what else there is to check: {"files": [{"path",
                       "as"}]} (files it made in $CALLBOARD_WEB_OUT: a page as the app draws it, a script the server
                       makes) and {"a11y": {"servers", "pages", "wait_for", "settle"}} (the pages the accessibility check
                       draws: callboard/webcheck.js's axe); without one, axe-core draws each .html file as it is.

CALLBOARD_WEB_TARGETS names another key of the package.json to take the targets from (a run a year ahead:
"futureBrowserslist"); CALLBOARD_CHROMIUM a Chromium of this computer's for the accessibility check, in place of
Playwright's own. Exit 0 clean, 1 something found, 2 a tool couldn't run.
"""

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the code a check reads)
from callboard import checks  # noqa: E402 — the check tools' shared code
from callboard.checks import Check, Finding, Outcome  # noqa: E402
from callboard.policy import ConfigError  # noqa: E402

HARNESS = os.path.join(home.LIB, "webcheck.js")
# Each tool: its key (callboard/tools.toml's, and its toggle), its name, the npm package it is, and what it reads.
TOOLS = {"stylelint": ("Stylelint", "stylelint", (".css",)),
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


def tsconfig(folder: str) -> str:
    """The project's jsconfig.json or tsconfig.json for its scripts ("" when it keeps none): the package folder's, else
    the root's."""
    for where in dict.fromkeys((folder or ".", ".")):
        for name in ("jsconfig.json", "tsconfig.json"):
            path = os.path.join(ROOT, where, name)
            if os.path.isfile(path):
                return path
    return ""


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
        return None, f"{name} isn't installed: npm ci --prefix {folder}"
    return pinned()


def findings(tool: str, got: list) -> list[Finding]:
    """A tool's findings as callboard/webcheck.js printed them."""
    return [Finding(tool, str(f.get("path") or ""), int(f.get("line") or 0), int(f.get("col") or 0),
                    str(f.get("severity")) if f.get("severity") in checks.SEVERITIES else "error", str(f.get("message") or ""), str(f.get("code") or ""))
            for f in got if isinstance(f, dict)]


def tool_run(key: str, job: dict, pinned) -> Outcome:
    """One tool run by callboard/webcheck.js on its job, and what it found."""
    name = TOOLS[key][0]
    if not shutil.which("node"):
        return Outcome(name, "", None, f"{name} needs Node, which isn't installed")
    where, why = own_install(key, job["package"], job["folder"], pinned)
    if not where:
        return Outcome(name, "", None, why)
    path = os.path.join(job["scratch"], f"{key}.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({k: v for k, v in job.items() if k not in ("package", "folder", "scratch")} | {"packages": where}, fh)
    got, run = checks.json_out(["node", HARNESS, key, path], timeout=TOOL_TIMEOUT)
    if not isinstance(got, dict):
        return Outcome(name, "", None, f"{name} didn't run: {checks.last_line(run)}")
    if got.get("error"):
        return Outcome(name, str(got.get("version") or ""), None, f"{name} didn't run: {got['error']}")
    return Outcome(name, str(got.get("version") or ""), findings(name, got.get("findings") or []))


# Each tool's run: the project's own install of it, else callboard's at its pin (checks.packages).
def stylelint(job: dict) -> Outcome:
    """Stylelint on the CSS, as written and as the oldest targets get it."""
    return tool_run("stylelint", job, lambda: checks.packages("stylelint"))


def eslint(job: dict) -> Outcome:
    """ESLint on the pages' scripts."""
    return tool_run("eslint", job, lambda: checks.packages("eslint"))


def typescript(job: dict) -> Outcome:
    """TypeScript's check of the scripts the project's jsconfig.json or tsconfig.json names."""
    return tool_run("typescript", job, lambda: checks.packages("typescript"))


def htmlvalidate(job: dict) -> Outcome:
    """html-validate on the pages."""
    return tool_run("htmlvalidate", job, lambda: checks.packages("htmlvalidate"))


def axe(job: dict) -> Outcome:
    """axe-core's accessibility check of each page, drawn in Chromium by Playwright."""
    return tool_run("axe", job, lambda: checks.packages("axe"))


def page_checks(job: dict) -> Outcome:
    """The page checks (the template: callboard/templates.py) run here on each page, for a project that keeps no copy."""
    return tool_run("pages", job, lambda: checks.packages("pages"))


def page_copy(st: dict, mine: bool) -> Outcome:
    """The project's copy of the page checks' template, as callboard/templates.py finds it: its own tests run it, so
    here it's only said whether it's there, as written and current. One that isn't there is a finding only in a project
    of the person's own (elsewhere it's run here instead: ``pages``)."""
    if st["state"] == "missing":
        return Outcome("Page checks", "", [Finding("Page checks", "", 0, 0, "warning", f"not in this project: add {st['folder']} (the Integrations page, DHTML's tools), and say its pages in {st['settings']}", "template")] if mine else [])
    severity = {"edited": "error", "behind": "warning"}.get(st["state"], "")
    said = {"edited": "edited by hand: put it back as the template has it (the Integrations page: Update the copy)", "behind": "behind callboard's template: Update the copy"}
    return Outcome("Page checks", "", [Finding("Page checks", line.split(":")[0], 0, 0, severity, f"{line}: {said[st['state']]}", "template") for line in st["lines"]] if severity else [])


def main() -> int:
    """``callboard tool webcheck``: each tool the project has ticked and has files for, run, and the result said."""
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--only", action="append", choices=list(TOOLS), default=[], metavar="TOOL", help="that tool alone, of the ones ticked (may be given again)")
    ap.add_argument("--skip", action="append", choices=list(TOOLS), default=[], metavar="TOOL", help="every ticked tool but that one (may be given again)")
    args = ap.parse_args()
    rules = checks.tool_rules("webcheck")
    folder = package_folder(rules)
    package = package_json(folder)
    files = web_files(checks.listed(rules, "folders"))
    plan_cmd = checks.setting(rules, "plan").strip()
    with tempfile.TemporaryDirectory(prefix="callboard-web-") as scratch:
        plan, plan_why = planned(plan_cmd, scratch) if plan_cmd else ({}, "")
        made = [{"path": str(f["path"]), "as": str(f.get("as") or os.path.basename(str(f["path"]))), "made": True}
                for f in plan.get("files") or [] if isinstance(f, dict) and f.get("path")]
        every = [{"path": os.path.join(ROOT, f), "as": f} for f in files] + made
        ts = tsconfig(folder)
        a11y = plan.get("a11y") if isinstance(plan.get("a11y"), dict) else None
        if a11y is None:   # (no plan for it: each page as it is, from its file)
            pages = [f for f in files if f.endswith(TOOLS["axe"][2])]
            a11y = {"pages": [{"url": "file://" + os.path.join(ROOT, f), "label": f} for f in pages]}
        job = {"root": ROOT, "files": every, "targets": targets(package), "graceful": package.get("graceful") or {},
               "settings": {k: package[k] for k in SETTINGS if isinstance(package.get(k), dict)},
               "tsconfig": ts, "a11y": a11y, "chromium": os.environ.get("CALLBOARD_CHROMIUM", ""),
               "package": package, "folder": folder, "scratch": scratch}   # (the last three: this tool's, not the job Node reads)

        def reads(key: str) -> list[str]:
            return [f for f in files if f.endswith(TOOLS[key][2])]

        def any_of(key: str) -> bool:
            return any(f["path"].endswith(TOOLS[key][2]) for f in every)

        # (the tools the project has on, each only where it has something to read: a project with no page has no
        # html-validate to run, one with no jsconfig no TypeScript; the accessibility check where it's ticked)
        on = {"stylelint": checks.ticked(rules, "stylelint"), "eslint": checks.ticked(rules, "eslint"), "typescript": checks.ticked(rules, "typescript"),
              "htmlvalidate": checks.ticked(rules, "htmlvalidate"), "axe": checks.ticked(rules, "axe"), "pages": checks.ticked(rules, "pages")}
        on = {key: ticked and (not args.only or key in args.only) and key not in args.skip for key, ticked in on.items()}   # (by hand: fewer of them)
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
            if st["state"] != "missing" or mine:
                ran.append(Check("Page checks", lambda: page_copy(st, mine), lambda: []))
            elif a11y.get("pages"):
                job["template"] = os.path.join(templates.source("pagechecks")[0], "pagechecks.js")   # (the person's own, where they keep one)
                ran.append(Check("Page checks", lambda: page_checks(job), lambda: reads("pages")))
        if plan_why:   # (the plan that couldn't say: said as a check that couldn't run, never passed over)
            ran.insert(0, Check("Plan", lambda: Outcome("The plan", "", None, plan_why), lambda: []))
        return checks.run(ran, bar="dhtml", rules=rules, facts=None if ran else ["no CSS, script or page to check"])


if __name__ == "__main__":
    sys.exit(main())
