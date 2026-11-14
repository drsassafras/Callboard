#!/usr/bin/env python3
"""Code Validation, as GitHub runs it: pyright's type check and Ruff's lint, each at its version in dev/tools.toml, mypy
where it's ticked, and go vet on a Go project's code.

    callboard tool typecheck          # both (at once); what each found; exit 1 if either found anything
    callboard tool typecheck --fix    # Ruff's safe fixes made first (the import order, unused imports…), then both

Each tool is one a project turns on or off (callboard.toml: [types] pyright, ruff, mypy, or the Integrations page's
checkboxes): pyright and Ruff are on unless set false. mypy is one a project ticks (mypy = true): its type check
beside the two, at its version, installed as Ruff is, and run with the project's Python (the packages it imports). It
reads its own settings (mypy.ini, .mypy.ini, setup.cfg's [mypy] or pyproject.toml's [tool.mypy]); its errors are errors,
its notes information. go vet ([types] govet) is on where the project has a go.mod: it comes with Go, so it runs at
the project's Go version (checks.TOOLCHAIN: no pin), and each line it reports is an error.

pyright (pyrightconfig.json, --warnings: a warning fails it, as an error does) runs through npx. Ruff (ruff.toml: unused
imports and variables, likely bugs, what Python 3.15 says more simply, the import order, the security rules; kept at
zero, a rule wrong for a line said so there: # noqa: <code> — why) is installed the first time, at its version, into a
folder of its own in the cache (~/.cache/plex-cache/tools/ruff-<version>), by the Python that runs this: nothing goes into
that Python (Homebrew's takes no pip installs).

The standards (callboard/standards.toml, each a toggle of [types]: the recommended ones on) hold the Python to the PEPs: the
ones Ruff has rules for are added to Ruff's own run (its ruff.toml's ignores and noqa comments still hold), the rest are
the Standards check here (PEP 440 versions, PEP 508 requirements, PEP 723 script metadata, PEP 621 metadata complete) and
pyright's --verifytypes (PEP 561). The linters a project may keep beside Ruff (flake8, pylint, black, isort, pydocstyle,
bandit) each run where it keeps their settings, as they are: its settings, its plugins (those tools.toml pins), at the
version its own pre-commit hooks or requirements pin; black and isort only ever check, never write.

Each runs through callboard/checks.py, the code every check tool shares: what they find is said one way
(file:line:column - severity: message (Tool CODE)), then the result line every dev tool says ("0 errors · 0 warnings ·
0 Ruff findings"). On callboard's board (CALLBOARD_PROGRESS=feed: its Python Validation section) its bar is the files checked.
On GitHub, the findings are annotated on their lines too. Exit 0 clean, 1 something found, else one of them couldn't run.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import sysconfig
import tomllib

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the code a check reads)
from callboard import checks, policy, standards  # noqa: E402 — the check tools' shared code; the project's version and tags; the PEPs the Python is held to
from callboard.checks import Check, Finding, Outcome  # noqa: E402


def pyright_findings(got: dict) -> list[Finding]:
    """pyright's JSON output as findings, each at its severity."""
    out = []
    for d in got.get("generalDiagnostics") or []:
        start = (d.get("range") or {}).get("start") or {}
        out.append(Finding("pyright", d.get("file", ""), start.get("line", 0) + 1, start.get("character", 0) + 1,
                           d.get("severity", "error"), d.get("message", ""), d.get("rule", "")))
    return out


def pyright() -> Outcome:
    """pyright run over the project, told the Python it imports from."""
    version = checks.version("pyright")
    cmd, why = checks.command("pyright")
    if not cmd:
        return Outcome("pyright", version, None, why)
    # (the project's code imports the install's — from callboard import …: pyright asks Python for its path, so it's told there)
    path = os.pathsep.join(p for p in (home.HOME, os.environ.get("PYTHONPATH", "")) if p)
    # (and the project's Python, the one running this — its .venv's, on callboard's board — named outright, as mypy's is:
    # the packages the code imports are found there, not in whichever python pyright would look up for itself; unless the
    # project's own settings name one, venv or pythonPath)
    config = pyright_config()
    python = [] if config.get("venv") or config.get("pythonPath") else ["--pythonpath", sys.executable]
    got, run = checks.json_out([*cmd, "--warnings", "--outputjson", *python], env=dict(os.environ, PYTHONPATH=path))
    if not isinstance(got, dict):   # (it didn't run: npx or node missing, no network for the download…)
        return Outcome("pyright", version, None, f"pyright didn't run: {checks.last_line(run)}")
    return Outcome("pyright", str(got.get("version") or version), pyright_findings(got), by_level=True,
                   failed=run.returncode != 0)


def ruff_findings(found: list[dict]) -> list[Finding]:
    """Ruff's JSON as findings, in the order of the files (fixable: --fix makes it)."""
    out = []
    for f in sorted(found, key=lambda f: (f.get("filename", ""), f["location"]["row"], f["location"]["column"])):
        out.append(Finding("Ruff", f.get("filename", ""), f["location"]["row"], f["location"]["column"], "error",
                           str(f.get("message", "")), f.get("code") or "syntax",
                           (f.get("fix") or {}).get("applicability") == "safe"))
    return out


def ruff(fix: bool, extra: list[str] | None = None) -> Outcome:
    """Ruff's lint with the project's settings, and ``extra`` (the standards' rules: standards.ruff_args)."""
    version = checks.version("ruff")
    cmd, why = checks.command("ruff")
    if not cmd:
        return Outcome("Ruff", version, None, why)
    if fix:
        checks.call([*cmd, "check", "--fix", "--quiet", "--exit-zero", *(extra or []), "."], cwd=ROOT, timeout=checks.TIMEOUT)
    got, run = checks.json_out([*cmd, "check", "--output-format", "json", "--exit-zero", *(extra or []), "."])
    if run.returncode != 0 or not isinstance(got, list):
        return Outcome("Ruff", version, None, f"Ruff didn't run: {checks.last_line(run)}")
    return Outcome("Ruff", version, ruff_findings(got))


# ---------------------------------------------------------------- the standards Ruff has no rule for
def standards_on(rules) -> list[str]:
    """The standards that are on (each a toggle of the checks' schema, read through the shared code: checks.ticked), in a
    project with Python (they're its standards: a project of Go alone holds none)."""
    if not checks.project_files("*.py"):
        return []
    return [k for k in standards.catalog() if checks.ticked(rules, k)]


def standards_check(on: list[str]) -> Outcome:
    """The Standards check: PEP 440, 508, 723 and 621-complete, each where it's on (callboard/standards.py), its findings
    errors, said through the shared code as every tool's are."""
    found: list[Finding] = []
    problems: list[standards.Problem] = []
    if "pep440" in on:
        version, version_file, tags = "", "", {}
        if policy.find_file():
            try:
                cfg = policy.Config(policy.find_file())
                version_file = str(cfg.table("config").get("version_file") or "")
                version = cfg.version() if version_file else ""
                tags = {k: str(v) for k, v in cfg.table("tags").items() if isinstance(v, str)}
            except policy.ConfigError:
                pass
        problems += standards.pep440(ROOT, version, version_file, tags, pyproject="pep621" not in on)
    if "pep508" in on:
        problems += standards.pep508(ROOT, [f for f in checks.project_files("*.txt") if f in standards.requirement_files(ROOT)])
    if "pep723" in on:
        problems += standards.pep723(ROOT, checks.project_files("*.py"))
    if "pep621_complete" in on:
        problems += standards.pep621_complete(ROOT)
    for path, line, col, message, code in problems:
        found.append(Finding("Standards", path, line, col, "error", message, code))
    return Outcome("Standards", "", found)


def standards_files() -> list[str]:
    """What the Standards check reads: the version file, the requirements files, pyproject.toml, the scripts."""
    return sorted({*checks.project_files("*.py", "*.txt", "pyproject.toml", "callboard.toml")} & {*checks.project_files("*.py"),
                  *standards.requirement_files(ROOT), "pyproject.toml", "callboard.toml"})


def pep561() -> Outcome:
    """PEP 561: each package with a py.typed file, its public API's types whole (pyright --verifytypes): each symbol's
    missing or partial type a finding on its line."""
    version = checks.version("pyright")
    cmd, why = checks.command("pyright")
    if not cmd:
        return Outcome("PEP 561", version, None, why)
    found: list[Finding] = []
    path = os.pathsep.join(p for p in (ROOT, os.path.join(ROOT, "src"), os.environ.get("PYTHONPATH", "")) if p)
    for pkg in standards.typed_packages(ROOT):
        got, run = checks.json_out([*cmd, "--verifytypes", pkg, "--ignoreexternal", "--outputjson"], env=dict(os.environ, PYTHONPATH=path))
        if not isinstance(got, dict):
            return Outcome("PEP 561", version, None, f"pyright --verifytypes {pkg} didn't run: {checks.last_line(run)}")
        for sym in (got.get("typeCompleteness") or {}).get("symbols") or []:
            for d in sym.get("diagnostics") or []:
                start = (d.get("range") or {}).get("start") or {}
                found.append(Finding("PEP 561", d.get("file", ""), start.get("line", 0) + 1, start.get("character", 0) + 1,
                                     "error" if d.get("severity") == "error" else "warning", f"{sym.get('name', '')}: {d.get('message', '')}", "verifytypes"))
    return Outcome("PEP 561", str(version), found)


def typed_files() -> list[str]:
    """The Python files of the project's typed packages."""
    return checks.project_files("*.py", under=tuple(p.replace(".", "/") for p in standards.typed_packages(ROOT)) or ("-",))


# ---------------------------------------------------------------- the project's own linters, run as they are
def theirs(key: str) -> tuple[str, tuple[str, ...]]:
    """How one of the project's linters is run (checks.command's): at the version the project pins (standards.their_version),
    else tools.toml's; flake8 with the plugins it uses that tools.toml pins."""
    return standards.their_version(ROOT, key), tuple(standards.flake8_plugins(ROOT)[0]) if key == "flake8" else ()


def said_version(key: str) -> str:
    """The version a linter runs at: the project's own pin for it, else callboard's."""
    return standards.their_version(ROOT, key) or str(checks.tools().get(key, {}).get("version") or "")


def _py_files() -> list[str]:
    return checks.project_files("*.py")


FLAKE8_LINE = re.compile(r"^(.+?):(\d+):(\d+):([A-Z]+[0-9]*):\s?(.*)$")


def flake8_findings(out: str) -> list[Finding]:
    """flake8's lines (in the format it's told: path:row:col:CODE:text) as findings, each an error, as its own run fails on any."""
    found = []
    for line in out.splitlines():
        m = FLAKE8_LINE.match(line.strip())
        if m:
            found.append(Finding("flake8", checks.rel(m.group(1)), int(m.group(2)), int(m.group(3)), "error", m.group(5), m.group(4)))
    return found


def flake8() -> Outcome:
    """flake8 run as the project runs it: its version, its plugins and its config."""
    version = said_version("flake8")
    cmd, why = checks.command("flake8", *theirs("flake8"))
    if not cmd:
        return Outcome("flake8", version, None, why)
    files = _py_files()
    if not files:
        return Outcome("flake8", version, [])
    run = checks.call([*cmd, "--exit-zero", "--format=%(path)s:%(row)d:%(col)d:%(code)s:%(text)s", *files], cwd=ROOT,
                      capture_output=True, text=True, timeout=checks.TIMEOUT, stdin=subprocess.DEVNULL)
    if run.returncode != 0:
        return Outcome("flake8", version, None, f"flake8 didn't run: {checks.last_line(run)}")
    unknown = standards.flake8_plugins(ROOT)[1]
    return Outcome("flake8", version, flake8_findings(run.stdout),
                   facts=[] if not unknown else [counted_findings(flake8_findings(run.stdout), "flake8"), f"not run: {', '.join(unknown)} (not pinned in tools.toml)"])


def counted_findings(found: list[Finding], tool: str) -> str:
    """A linter's findings counted, as its result line says them."""
    from callboard.progress import counted
    return counted(len(found), f"{tool} finding")


PYLINT_SEVERITY = {"fatal": "error", "error": "error", "warning": "warning", "convention": "warning", "refactor": "warning", "info": "information"}


def pylint_findings(got: dict) -> list[Finding]:
    """pylint's json2 output as findings: its errors errors, its warnings, conventions and refactors warnings (its own run
    fails on each), its notes information; columns from 0, said from 1."""
    return [Finding("pylint", checks.rel(str(m.get("path", ""))), int(m.get("line") or 0), int(m.get("column") or 0) + 1,
                    PYLINT_SEVERITY.get(str(m.get("type", "")), "warning"), str(m.get("message", "")), f"{m.get('messageId', '')} {m.get('symbol', '')}".strip())
            for m in got.get("messages") or []]


def pylint() -> Outcome:
    """pylint run as the project runs it, the project's packages and those it installs on its path."""
    version = said_version("pylint")
    cmd, why = checks.command("pylint", *theirs("pylint"))
    if not cmd:
        return Outcome("pylint", version, None, why)
    files = _py_files()
    if not files:
        return Outcome("pylint", version, [])
    # (the project's Python's packages on its path, as mypy's are: what the code imports is found)
    paths = sysconfig.get_paths()
    path = os.pathsep.join(dict.fromkeys(p for p in (ROOT, paths.get("purelib", ""), paths.get("platlib", ""), os.environ.get("PYTHONPATH", "")) if p))
    got, run = checks.json_out([*cmd, "--output-format=json2", "--exit-zero", *files], env=dict(os.environ, PYTHONPATH=path))
    if not isinstance(got, dict):
        return Outcome("pylint", version, None, f"pylint didn't run: {checks.last_line(run)}")
    return Outcome("pylint", version, pylint_findings(got))


def diff_findings(out: str, tool: str, after: str = "") -> list[Finding]:
    """A formatter's --diff (black's, isort's) as findings: a file it would change, said at its first changed line."""
    found: list[Finding] = []
    path = ""
    for line in out.splitlines():
        if line.startswith("+++ "):
            path = line[4:].split("\t")[0].strip()
            path = path.removesuffix(after) if after else path
            path = checks.rel(path)
        elif line.startswith("@@") and path:
            m = re.match(r"@@ -(\d+)", line)
            found.append(Finding(tool, path, int(m.group(1)) if m else 1, 1, "error",
                                 f"{tool} would change this file (from this line: {tool} . to see it)" if tool == "black" else f"{tool} would reorder these imports", "format"))
            path = ""
    return found


def black() -> Outcome:
    """black in check mode: each file it would change a finding, nothing changed."""
    version = said_version("black")
    cmd, why = checks.command("black", *theirs("black"))
    if not cmd:
        return Outcome("black", version, None, why)
    run = checks.call([*cmd, "--check", "--diff", "--quiet", "."], cwd=ROOT, capture_output=True, text=True, timeout=checks.TIMEOUT, stdin=subprocess.DEVNULL)
    if run.returncode not in (0, 1):
        return Outcome("black", version, None, f"black didn't run: {checks.last_line(run)}")
    return Outcome("black", version, diff_findings(run.stdout, "black"))


def isort() -> Outcome:
    """isort in check mode: each file whose imports it would sort a finding, nothing changed."""
    version = said_version("isort")
    cmd, why = checks.command("isort", *theirs("isort"))
    if not cmd:
        return Outcome("isort", version, None, why)
    run = checks.call([*cmd, "--check-only", "--diff", "--quiet", "."], cwd=ROOT, capture_output=True, text=True, timeout=checks.TIMEOUT, stdin=subprocess.DEVNULL)
    if run.returncode not in (0, 1):
        return Outcome("isort", version, None, f"isort didn't run: {checks.last_line(run)}")
    return Outcome("isort", version, diff_findings(run.stdout, "isort", ":after"))


PYDOCSTYLE_WHERE = re.compile(r"^(\S.*?):(\d+)\b")
PYDOCSTYLE_WHAT = re.compile(r"^\s+(D\d+):\s*(.*)$")


def pydocstyle_findings(out: str) -> list[Finding]:
    """pydocstyle's two lines a finding (path:line where, then its code and message) as findings, each an error."""
    found, where = [], None
    for line in out.splitlines():
        m = PYDOCSTYLE_WHERE.match(line)
        if m and not line.startswith((" ", "\t")):
            where = (checks.rel(m.group(1)), int(m.group(2)))
            continue
        m = PYDOCSTYLE_WHAT.match(line)
        if m and where:
            found.append(Finding("pydocstyle", where[0], where[1], 1, "error", m.group(2), m.group(1)))
            where = None
    return found


def pydocstyle() -> Outcome:
    """pydocstyle run as the project runs it, its convention its config's."""
    version = said_version("pydocstyle")
    cmd, why = checks.command("pydocstyle", *theirs("pydocstyle"))
    if not cmd:
        return Outcome("pydocstyle", version, None, why)
    files = _py_files()
    if not files:
        return Outcome("pydocstyle", version, [])
    run = checks.call([*cmd, *files], cwd=ROOT, capture_output=True, text=True, timeout=checks.TIMEOUT, stdin=subprocess.DEVNULL)
    if run.returncode not in (0, 1):
        return Outcome("pydocstyle", version, None, f"pydocstyle didn't run: {checks.last_line(run)}")
    return Outcome("pydocstyle", version, pydocstyle_findings(run.stdout))


BANDIT_SEVERITY = {"HIGH": "error", "MEDIUM": "warning", "LOW": "information"}


def bandit_findings(got: dict) -> list[Finding]:
    """bandit's JSON results as findings: a high severity an error, a medium a warning, a low information."""
    return [Finding("bandit", checks.rel(str(r.get("filename", ""))), int(r.get("line_number") or 0), int(r.get("col_offset") or 0) + 1,
                    BANDIT_SEVERITY.get(str(r.get("issue_severity", "")).upper(), "warning"), str(r.get("issue_text", "")), str(r.get("test_id", "")))
            for r in got.get("results") or []]


def bandit() -> Outcome:
    """bandit run as the project runs it, its findings at their severity."""
    version = said_version("bandit")
    cmd, why = checks.command("bandit", *theirs("bandit"))
    if not cmd:
        return Outcome("bandit", version, None, why)
    files = _py_files()
    if not files:
        return Outcome("bandit", version, [])
    where = standards.linter_setting(ROOT, "bandit")
    config = ["-c", "pyproject.toml"] if where.startswith("pyproject.toml") else ["--ini", ".bandit"] if where == ".bandit" else []
    got, run = checks.json_out([*cmd, "-f", "json", "-q", *config, *files])
    if not isinstance(got, dict) or run.returncode not in (0, 1):
        return Outcome("bandit", version, None, f"bandit didn't run: {checks.last_line(run)}")
    return Outcome("bandit", version, bandit_findings(got))


VET_LINE = re.compile(r"^(?:vet: )?(\S+?\.go):(\d+):(\d+): (.+)$")


def govet_findings(out: str) -> list[Finding]:
    """go vet's lines (path.go:line:col: message, on stderr; "# package" headers between them) as findings, each an error,
    its path from the project's root."""
    found = []
    for line in out.splitlines():
        m = VET_LINE.match(line.strip())
        if not m:
            continue
        path = m.group(1)
        path = os.path.relpath(path, ROOT) if os.path.isabs(path) else path.removeprefix("./")
        found.append(Finding("go vet", path, int(m.group(2)), int(m.group(3)), "error", m.group(4)))
    return found


def govet() -> Outcome:
    """go vet run over the project's Go packages."""
    version = checks.version("govet")
    cmd, why = checks.command("govet")
    if not cmd:
        return Outcome("go vet", version, None, why)
    run = checks.call([*cmd, "./..."], cwd=ROOT, capture_output=True, text=True, timeout=checks.TIMEOUT, stdin=subprocess.DEVNULL)
    found = govet_findings((run.stderr or "") + "\n" + (run.stdout or ""))
    if run.returncode != 0 and not found:
        return Outcome("go vet", version, None, f"go vet didn't run: {checks.last_line(run)}")
    return Outcome("go vet", version, found)


def govet_files() -> list[str]:
    """What go vet reads: the project's Go."""
    return checks.project_files("*.go")


def mypy_findings(out: str) -> list[Finding]:
    """mypy's JSON lines (-O json) as findings: its columns counted from 0, said from 1; a hint added to its message."""
    found = []
    for line in out.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict) or "message" not in d:
            continue
        message = str(d.get("message", "")) + (f" ({d['hint']})" if d.get("hint") else "")
        found.append(Finding("mypy", str(d.get("file", "")), int(d.get("line") or 0), int(d.get("column") or 0) + 1,
                             {"error": "error", "note": "information"}.get(str(d.get("severity", "")), "warning"), message, str(d.get("code") or "")))
    return found


def mypy_config() -> dict:
    """mypy's settings, where it reads them first: mypy.ini, .mypy.ini, pyproject.toml's [tool.mypy], setup.cfg's [mypy]."""
    import configparser
    for name in ("mypy.ini", ".mypy.ini"):
        if os.path.isfile(os.path.join(ROOT, name)):
            ini = configparser.ConfigParser()
            ini.read(os.path.join(ROOT, name), encoding="utf-8")
            return dict(ini["mypy"]) if ini.has_section("mypy") else {}
    got = _pyproject("mypy")
    if got:
        return got
    ini = configparser.ConfigParser()
    try:
        ini.read(os.path.join(ROOT, "setup.cfg"), encoding="utf-8")
    except configparser.Error:
        return {}
    return dict(ini["mypy"]) if ini.has_section("mypy") else {}


def mypy_targets() -> list[str]:
    """What mypy is told to read: its settings' ``files`` (a list, or ini's comma-separated), else the whole project."""
    files = mypy_config().get("files") or []
    if isinstance(files, str):
        files = [f.strip() for f in files.split(",")]
    return [str(f) for f in files if str(f).strip()]


def mypy_files() -> list[str]:
    """The Python files mypy reads (its bar's): those under its ``files``, else the project's."""
    return checks.project_files("*.py", under=tuple(f.rstrip("/") for f in mypy_targets()) or ("",))


def mypy() -> Outcome:
    """mypy run over the project, where its pin and the project's ticks have it."""
    if "mypy" not in checks.tools():   # (a project that keeps its own pins, dev/tools.toml, without mypy's)
        return Outcome("mypy", "", None, f"mypy has no version in {checks.rel(checks.TOOLS)}: add its [mypy] (as callboard/tools.toml has it)")
    version = checks.version("mypy")
    cmd, why = checks.command("mypy")
    if not cmd:
        return Outcome("mypy", version, None, why)
    # (the project's Python: the packages its code imports are the ones it checks against; the install's ``callboard``
    # package on its path, as pyright's is, for a project whose code imports it)
    path = os.pathsep.join(p for p in (home.HOME, os.environ.get("MYPYPATH", "")) if p)
    run = checks.call([*cmd, "-O", "json", "--python-executable", sys.executable, *([] if mypy_targets() else ["."])],
                      cwd=ROOT, capture_output=True, text=True, timeout=checks.TIMEOUT, env=dict(os.environ, MYPYPATH=path))
    found = mypy_findings(run.stdout)
    if run.returncode not in (0, 1) or (run.returncode == 1 and not found):   # (2: it couldn't run — its settings, a crash)
        return Outcome("mypy", version, None, f"mypy didn't run: {checks.last_line(run)}")
    return Outcome("mypy", version, found)


def _pyproject(tool: str) -> dict:
    """pyproject.toml's [tool.<tool>], where a project keeps its settings there rather than in a file of the tool's own."""
    try:
        with open(os.path.join(ROOT, "pyproject.toml"), "rb") as fh:
            got = tomllib.load(fh).get("tool", {}).get(tool, {})
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    return got if isinstance(got, dict) else {}


def pyright_config() -> dict:
    """pyright's settings: pyrightconfig.json (its // comments left out), else pyproject.toml's [tool.pyright]."""
    import re
    try:
        with open(os.path.join(ROOT, "pyrightconfig.json"), encoding="utf-8") as fh:
            return json.loads(re.sub(r"^\s*//.*$", "", fh.read(), flags=re.M))
    except OSError:
        return _pyproject("pyright")


def pyright_files() -> list[str]:
    """What pyright reads: the Python in its settings' include; without one, the project's Python, as pyright reads it then."""
    config = pyright_config()
    return checks.project_files("*.py", under=tuple(config.get("include") or [""]), skip=tuple(config.get("exclude") or ()))


def ruff_files() -> list[str]:
    """What Ruff reads: the project's Python, but ruff.toml's extend-exclude, or pyproject.toml's [tool.ruff] one (and what
    git ignores, as Ruff does); without either, the project's Python."""
    config = _pyproject("ruff")
    for name in ("ruff.toml", ".ruff.toml"):
        try:
            with open(os.path.join(ROOT, name), "rb") as fh:
                config = tomllib.load(fh)
            break
        except OSError:
            continue
    return checks.project_files("*.py", skip=tuple(config.get("extend-exclude") or ()))


def main() -> int:
    """``callboard tool typecheck``: the tools and standards the project has on, run, and the result said."""
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--fix", action="store_true", help="make Ruff's safe fixes first (in the files), then check")
    args = ap.parse_args()
    rules = checks.tool_rules("typecheck")
    # (the tools the project has on: pyright and Ruff unless it turned one off, mypy where it ticked it; each a check of
    # its own, run at once with the others. pyright, the slow one, is under way while Ruff is installed the first time
    # and runs; Ruff's fixes land before pyright reads the files only when asked for, so --fix runs them first)
    on = {"pyright": checks.ticked(rules, "pyright"), "ruff": checks.ticked(rules, "ruff"), "mypy": checks.ticked(rules, "mypy"),
          "govet": checks.ticked(rules, "govet"), "flake8": checks.ticked(rules, "flake8"), "pylint": checks.ticked(rules, "pylint"),
          "black": checks.ticked(rules, "black"), "isort": checks.ticked(rules, "isort"), "pydocstyle": checks.ticked(rules, "pydocstyle"),
          "bandit": checks.ticked(rules, "bandit")}
    # (the standards on: those Ruff has rules for, in Ruff's run — in place of its own lint where that's turned off — and
    # the rest the Standards check's, PEP 561 pyright's)
    held = standards_on(rules)
    extra = standards.ruff_args(held, ROOT, only=not on["ruff"])
    lint = on["ruff"] or bool(extra)
    fixed = ruff(True, extra) if args.fix and lint else None
    by_check = [c for c in held if standards.catalog()[c].get("check") and c != "pep561"]
    ran = [*([Check("pyright", pyright, pyright_files)] if on["pyright"] else []),
           *([Check("Ruff", (lambda: fixed) if fixed is not None else (lambda: ruff(False, extra)), ruff_files)] if lint else []),
           *([Check("mypy", mypy, mypy_files)] if on["mypy"] else []),
           *([Check("Standards", lambda: standards_check(held), standards_files)] if by_check else []),
           *([Check("PEP 561", pep561, typed_files)] if "pep561" in held and standards.typed_packages(ROOT) else []),
           *([Check("flake8", flake8, _py_files)] if on["flake8"] else []),
           *([Check("pylint", pylint, _py_files)] if on["pylint"] else []),
           *([Check("black", black, _py_files)] if on["black"] else []),
           *([Check("isort", isort, _py_files)] if on["isort"] else []),
           *([Check("pydocstyle", pydocstyle, _py_files)] if on["pydocstyle"] else []),
           *([Check("bandit", bandit, _py_files)] if on["bandit"] else []),
           *([Check("go vet", govet, govet_files)] if on["govet"] else [])]
    if not ran:
        print("Validation: every tool is turned off ([types] pyright, ruff, mypy, govet, the linters and the standards): nothing to check")
        return 0
    return checks.run(ran, bar="types", rules=rules)


if __name__ == "__main__":
    sys.exit(main())
