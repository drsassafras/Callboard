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
the project's Go version (checks.TOOLCHAIN: no pin), and each line it reports is an error. gosec ([types] gosec) is one a
Go project ticks: its security scan, at its pin (a release binary), a high severity an error, a medium a warning, a
low information; its settings (the rules left out, the lowest severity and confidence reported) are kept in callboard's
files and passed as its flags. Every other language callboard
runs tests for has its linter here too (callboard/languages.toml's validation), on where that language's tests are set
up: Clippy (Rust), dotnet format (C#), php -l, perl -cw and swift-format, each its toolchain's own; RuboCop (Ruby),
luacheck (Lua), clang-tidy (C/C++), ktlint (Kotlin) and PMD (Java), each at its pin. Each reads the project's own
settings for it where it keeps them, and checks, never writes. The EditorConfig standard ([types] editorconfig: on, where the
project keeps an .editorconfig) holds each file to what it asks of an editor saving it (callboard/editorconfig.py), whatever its
language; Prettier ([types] prettier: on where it keeps a Prettier config) checks its layout as ``prettier --check .``
does there, never writing.

pyright (pyrightconfig.json, --warnings: a warning fails it, as an error does) runs through npx. Ruff (ruff.toml: unused
imports and variables, likely bugs, what Python 3.15 says more simply, the import order, the security rules; kept at
zero, a rule wrong for a line said so there: # noqa: <code> — why) is installed the first time, at its version, into a
folder of its own in the cache (~/.cache/dionysus/tools/ruff-<version>), by the Python that runs this: nothing goes into
that Python (Homebrew's takes no pip installs).

The standards (callboard/standards.toml, each a toggle of [types]: the recommended ones on) hold the Python to the PEPs: the
ones Ruff has rules for are added to Ruff's own run (its ruff.toml's ignores and noqa comments still hold), the rest are
the Standards check here (PEP 440 versions, PEP 508 requirements, PEP 723 script metadata, PEP 621 metadata complete) and
pyright's --verifytypes (PEP 561). After the PEPs, the wider rule sets that are no PEP's (the likely bugs, the dead code, the strict inference, the complexity cap), each a
toggle too: its Ruff rules added as the PEPs' are, its pyright rules laid over pyrightconfig.json for the run. The
linters a project may keep beside Ruff (flake8, pylint, black, isort, pydocstyle, bandit) each run where it keeps their settings, as they are: its settings, its plugins (those tools.toml pins), at the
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
import shutil
import subprocess
import sys
import sysconfig
import tomllib

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the code a check reads)
from callboard import checks, policy, standards, toolsettings  # noqa: E402 — the check tools' shared code; the project's version and tags; the PEPs the Python is held to; the tools' own settings layer by layer
from callboard.checks import Check, Finding, Outcome  # noqa: E402


def pyright_findings(got: dict) -> list[Finding]:
    """pyright's JSON output as findings, each at its severity."""
    out = []
    for d in got.get("generalDiagnostics") or []:
        start = (d.get("range") or {}).get("start") or {}
        out.append(Finding("pyright", d.get("file", ""), start.get("line", 0) + 1, start.get("character", 0) + 1,
                           d.get("severity", "error"), d.get("message", ""), d.get("rule", "")))
    return out


# What callboard's layers (mine, my standard's, callboard.toml's own) change of each linter, laid over its settings
# file for this run (main fills these in): as the linter's own flags (toolsettings.flags), or, for one whose flags can
# only add to its file, as a settings file of the run's own (toolsettings.laid_file: LAID_FILES, taken away after).
# SCORE: the lowest score pylint may give the code (its fail-under, with the layers), where one's set.
LAID: dict[str, list[str]] = {}
LAID_FILES: dict[str, str] = {}
SCORE: list[float] = []
SKIPPED: dict[str, list[str]] = {}   # (the files each tool is told to skip, with the layers: flake8's, which callboard holds it to itself)


def skipped_by(path: str, pattern: str) -> bool:
    """Whether a file (from the project's root) is one a tool's skip pattern takes in, as the linters read theirs: the
    path itself, any folder it's in, or any one name on the way to it."""
    import fnmatch
    parts = path.replace(os.sep, "/").split("/")
    pattern = pattern.rstrip("/")
    return any(fnmatch.fnmatch(p, pattern) for p in parts) or any(fnmatch.fnmatch("/".join(parts[:n]), pattern) for n in range(1, len(parts) + 1))
LINTERS = ("mypy", "flake8", "pylint", "black", "isort", "pydocstyle", "bandit")


def own_layers(rules) -> list[dict]:
    """The layers that set Ruff's and pyright's own settings (callboard/toolsettings.py): the project's files for them,
    my standard's and this computer's. [] with no rules (a run outside a project)."""
    if not isinstance(rules, policy.Rules) or not policy.find_file():
        return []
    try:
        return toolsettings.layers(policy.Config(policy.find_file()), rules.id, toolsettings.files(ROOT))
    except policy.ConfigError:
        return []


def pyright_over(over: dict) -> str:
    """A settings file for one run of pyright: the project's own (pyrightconfig.json, else pyproject.toml's
    [tool.pyright]) with ``over`` laid over it (pyright's "extends"). It's at the project's root, beside the file it
    extends, so every path either says is read as the project means it; the run takes it away after."""
    import tempfile
    base = next((n for n in ("pyrightconfig.json", "pyproject.toml") if os.path.isfile(os.path.join(ROOT, n)) and (n.endswith(".json") or _pyproject("pyright"))), "")
    fd, path = tempfile.mkstemp(prefix=".callboard-pyright-", suffix=".json", dir=ROOT)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({**({"extends": "./" + base} if base else {}), **over}, fh)
    return path


PYRIGHT_MOST = 20000   # (the most files read to know a run would say the same: past it, pyright is simply run)


def _python_files(top: str) -> list[str] | None:
    """Every Python file (.py, .pyi) and type marker (py.typed) under ``top`` that pyright could read, git's or not
    (none in a folder pyright never looks in: one whose name starts with a dot, node_modules, __pycache__); None past
    PYRIGHT_MOST of them."""
    out: list[str] = []
    for dirpath, dirs, names in os.walk(top):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__"))
        out += [os.path.join(dirpath, n) for n in sorted(names) if n.endswith((".py", ".pyi")) or n == "py.typed"]
        if len(out) > PYRIGHT_MOST:
            return None
    return out


def pyright_inputs(cmd: list[str], over: dict | None, path: str) -> str:
    """Everything a run of pyright reads, as one word (a SHA-256): its command (its version in it), the settings laid
    over, the project's own settings for it, every Python file of the project and of the folders on its path (the
    install's), the Python it's told and each package that Python has (their names and when each was last installed).
    Two runs with the same word say the same. "" where that can't be known from here, and pyright is run: the
    project's settings name a Python or folders of their own, a package is installed from a folder elsewhere (a .pth
    file's, an editable install), or there are more files than are worth reading for it."""
    import hashlib
    import site
    config = pyright_config()
    if any(k in config for k in ("venv", "venvPath", "pythonPath", "extraPaths", "stubPath", "typeshedPath", "executionEnvironments", "extends")):
        return ""
    named = [str(x) for k in ("include", "exclude", "ignore", "strict") for x in (config.get(k) or []) if isinstance(config.get(k), list)]
    if any(os.path.isabs(x) or x.replace("\\", "/").split("/")[0] == ".." for x in named):   # (files outside the project: not read here)
        return ""
    h = hashlib.sha256()

    def add(*words: object) -> None:
        for w in words:
            h.update(repr(w).encode("utf-8", "replace") + b"\0")
    # (its version by its pin too: a command that's Node's own start of it — checks.npx_direct — doesn't name one)
    add(cmd, checks.version("pyright"), json.dumps(over or {}, sort_keys=True, default=str), sys.version, sys.executable, os.path.realpath(sys.executable))
    tops = [ROOT, *[p for p in path.split(os.pathsep) if p and os.path.realpath(p) != os.path.realpath(ROOT)]]
    for top in tops:
        files = _python_files(top)
        if files is None:
            return ""
        add("folder", top)
        for f in files:
            try:
                with open(f, "rb") as fh:
                    add(os.path.relpath(f, top), hashlib.sha256(fh.read()).hexdigest())
            except OSError:
                return ""
    for name in ("pyrightconfig.json", "pyproject.toml", "setup.cfg"):
        try:
            with open(os.path.join(ROOT, name), "rb") as fh:
                add(name, hashlib.sha256(fh.read()).hexdigest())
        except OSError:
            add(name, None)
    try:
        packages = [*site.getsitepackages(), site.getusersitepackages()]
    except AttributeError:   # (a Python with no site: nothing known of its packages)
        return ""
    for folder in packages:
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            add(folder, None)
            continue
        for e in entries:
            if e.name.endswith((".pth", ".egg-link")) and e.name != "distutils-precedence.pth":
                return ""   # (code read from a folder elsewhere: what it holds isn't known from here)
            try:
                add(e.name, e.stat().st_mtime_ns)
            except OSError:
                return ""
    return h.hexdigest()


def pyright(over: dict | None = None) -> Outcome:
    """pyright run over the project, told the Python it imports from; ``over``: its settings callboard's layers set
    (mine, my standard's), laid over the project's own for this run. Where nothing it reads has changed since its last
    run here (``pyright_inputs``: the code, the settings, the packages, its own version), what that run said is said
    again, not worked out again."""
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
    laid = pyright_over(over) if over else ""
    try:
        # (kept: the same read as its last run here — the code, the settings, the packages, its own version — and that
        # run's own answer is said again: the shared code's, checks.json_out)
        got, run = checks.json_out([*cmd, "--warnings", "--outputjson", *python, *(["--project", laid] if laid else [])], env=dict(os.environ, PYTHONPATH=path),
                                   kept=("pyright", lambda: pyright_inputs([*cmd, "--warnings", "--outputjson", *python], over, path)))
    finally:
        if laid:
            os.unlink(laid)
    if not isinstance(got, dict):   # (it didn't run: npx or node missing, no network for the download…)
        return Outcome("pyright", version, None, f"pyright didn't run: {checks.last_line(run)}")
    return Outcome("pyright", str(got.get("version") or version), pyright_findings(got), by_level=True)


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
    return [k for k in standards.catalog("typecheck") if checks.ticked(rules, k)]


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
    # (its extend-exclude, held here: flake8 only skips what it finds for itself, and it's handed each file by name)
    files = [f for f in _py_files() if not any(skipped_by(checks.rel(f), p) for p in SKIPPED.get("flake8", []))]
    if not files:
        return Outcome("flake8", version, [])
    run = checks.call([*cmd, "--exit-zero", "--format=%(path)s:%(row)d:%(col)d:%(code)s:%(text)s", *LAID.get("flake8", []), *files], cwd=ROOT,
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
    got, run = checks.json_out([*cmd, "--output-format=json2", "--exit-zero", *LAID.get("pylint", []), *files], env=dict(os.environ, PYTHONPATH=path))
    if not isinstance(got, dict):
        return Outcome("pylint", version, None, f"pylint didn't run: {checks.last_line(run)}")
    found = pylint_findings(got)
    score = (got.get("statistics") or {}).get("score")
    if SCORE and isinstance(score, (int, float)) and score < SCORE[0]:   # (its fail-under: said as a finding, since its own exit isn't read)
        found.append(Finding("pylint", "", 0, 0, "error", f"pylint scores the code {score:.2f} out of 10, under the {SCORE[0]:g} it's held to (fail-under)", "fail-under"))
    return Outcome("pylint", version, found)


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
    run = checks.call([*cmd, "--check", "--diff", "--quiet", *LAID.get("black", []), "."], cwd=ROOT, capture_output=True, text=True, timeout=checks.TIMEOUT, stdin=subprocess.DEVNULL)
    if run.returncode not in (0, 1):
        return Outcome("black", version, None, f"black didn't run: {checks.last_line(run)}")
    return Outcome("black", version, diff_findings(run.stdout, "black"))


def isort() -> Outcome:
    """isort in check mode: each file whose imports it would sort a finding, nothing changed."""
    version = said_version("isort")
    cmd, why = checks.command("isort", *theirs("isort"))
    if not cmd:
        return Outcome("isort", version, None, why)
    run = checks.call([*cmd, "--check-only", "--diff", "--quiet", *LAID.get("isort", []), "."], cwd=ROOT, capture_output=True, text=True, timeout=checks.TIMEOUT, stdin=subprocess.DEVNULL)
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
    run = checks.call([*cmd, *LAID.get("pydocstyle", []), *files], cwd=ROOT, capture_output=True, text=True, timeout=checks.TIMEOUT, stdin=subprocess.DEVNULL)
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
    if LAID_FILES.get("bandit"):   # (the project's settings with callboard's layers laid over them: a file of the run's)
        config = ["-c" if LAID_FILES["bandit"].endswith(".toml") else "--ini", LAID_FILES["bandit"]]
    got, run = checks.json_out([*cmd, "-f", "json", "-q", *config, *LAID.get("bandit", []), *files])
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


def govet(over: dict | None = None) -> Outcome:
    """go vet run over the project's Go packages; ``over``: its settings from callboard's files (it has no file of its
    own), as its flags: the build tags, and each analyzer left out."""
    version = checks.version("govet")
    cmd, why = checks.command("govet")
    if not cmd:
        return Outcome("go vet", version, None, why)
    over = over or {}
    flags = [*([f"-tags={','.join(over['tags'])}"] if over.get("tags") else []), *(f"-{name}=false" for name in over.get("skip") or [] if re.fullmatch(r"[a-z][a-z0-9]*", name))]
    run = checks.call([*cmd, *flags, "./..."], cwd=ROOT, capture_output=True, text=True, timeout=checks.TIMEOUT, stdin=subprocess.DEVNULL)
    found = govet_findings((run.stderr or "") + "\n" + (run.stdout or ""))
    if run.returncode != 0 and not found:
        return Outcome("go vet", version, None, f"go vet didn't run: {checks.last_line(run)}")
    return Outcome("go vet", version, found)


def govet_files() -> list[str]:
    """What go vet reads: the project's Go."""
    return checks.project_files("*.go")


GOSEC_SEVERITY = {"HIGH": "error", "MEDIUM": "warning", "LOW": "information"}


def gosec_findings(got: object) -> list[Finding]:
    """gosec's JSON issues as findings: a high severity an error, a medium a warning, a low information; its path from
    the project's root, its line the first where it names a range ("12-14")."""
    def first(said: object) -> int:
        m = re.match(r"\d+", str(said or ""))
        return int(m.group()) if m else 0
    return [Finding("gosec", checks.rel(str(r.get("file", ""))), first(r.get("line")), first(r.get("column")),
                    GOSEC_SEVERITY.get(str(r.get("severity", "")).upper(), "warning"), str(r.get("details", "")), str(r.get("rule_id", "")))
            for r in (got.get("Issues") if isinstance(got, dict) else None) or []]


def gosec(flags: list[str] | None = None) -> Outcome:
    """gosec's security scan run over the project's Go packages; ``flags``: its settings from callboard's files (it has
    no file of its own), as its own flags: the rules left out, the lowest severity and confidence reported."""
    version = checks.version("gosec")
    cmd, why = checks.command("gosec")
    if not cmd:
        return Outcome("gosec", version, None, why)
    got, run = checks.json_out([*cmd, "-quiet", "-fmt=json", *(flags or []), "./..."])
    if not isinstance(got, dict):   # (-quiet: nothing found is nothing printed, and it ends 0)
        if run.returncode == 0 and not (run.stdout or "").strip():
            return Outcome("gosec", version, [])
        return Outcome("gosec", version, None, f"gosec didn't run: {checks.last_line(run)}")
    if got.get("Golang errors") and not got.get("Issues"):   # (code it couldn't build: said, not passed over)
        first = next(iter(got["Golang errors"].values()), [{}])
        return Outcome("gosec", version, None, f"gosec couldn't read the code: {str((first or [{}])[0].get('error', 'it does not build'))[:200]}")
    return Outcome("gosec", version, gosec_findings(got))


# ---------------------------------------------------------------- each language's own linter
# (callboard/languages.toml's validation: one for every language callboard runs tests for. Each is a toggle of [types],
# on where the project has that language's tests set up, run through checks.command as every tool here is: a
# toolchain's own at the project's version (checks.TOOLCHAIN), the rest at their pins in tools.toml.)

def _here(path: str) -> str:
    """A path a tool said, from the project's root; "" where it's outside the project (a dependency's, the system's)."""
    full = os.path.realpath(path if os.path.isabs(path) else os.path.join(ROOT, path))
    root = os.path.realpath(ROOT)
    return os.path.relpath(full, root) if full.startswith(root + os.sep) else ""


def _once(found: list[Finding]) -> list[Finding]:
    """Each finding once (a tool that checks a file for two targets says it twice), in the order said."""
    seen, out = set(), []
    for f in found:
        k = (f.path, f.line, f.col, f.message)
        if k not in seen:
            seen.add(k)
            out.append(f)
    return out


def _lint_run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    """A linter's run in the project (its own settings found there), within the tools' timeout."""
    try:
        return checks.call(cmd, cwd=ROOT, capture_output=True, text=True, timeout=kw.pop("timeout", checks.TIMEOUT), stdin=subprocess.DEVNULL, **kw)
    except subprocess.TimeoutExpired as e:
        return subprocess.CompletedProcess(cmd, 124, "", checks.no_answer(e))


def _vendored(rel: str) -> bool:
    return rel.split("/", 1)[0] in ("vendor", "node_modules", "target", "build", ".build", "bin", "obj", "lua_modules", "local")


def clippy_findings(out: str) -> list[Finding]:
    """cargo clippy's JSON messages (--message-format=json: one a line) as findings, at each one's primary span: the
    project's own files only, each once (a file of two targets is linted twice)."""
    found = []
    for line in out.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        msg = d.get("message") if isinstance(d, dict) and d.get("reason") == "compiler-message" else None
        if not isinstance(msg, dict) or msg.get("level") not in ("error", "warning"):
            continue
        span = next((s for s in msg.get("spans") or [] if isinstance(s, dict) and s.get("is_primary")), None)
        path = _here(str(span.get("file_name") or "")) if span else ""
        if span is None or not path:
            continue
        code = str((msg.get("code") or {}).get("code") or "") if isinstance(msg.get("code"), dict) else ""
        found.append(Finding("Clippy", path, int(span.get("line_start") or 0), int(span.get("column_start") or 0), msg["level"], str(msg.get("message") or ""), code))
    return _once(found)


def clippy() -> Outcome:
    """cargo clippy over the project's crates, its tests too (its settings: clippy.toml, Cargo.toml's [lints])."""
    version = checks.version("clippy")
    cmd, why = checks.command("clippy")
    if not cmd:
        return Outcome("Clippy", version, None, why)
    run = _lint_run([*cmd, "--quiet", "--all-targets", "--message-format=json"])
    found = clippy_findings(run.stdout or "")
    if run.returncode != 0 and not found:
        return Outcome("Clippy", version, None, f"cargo clippy didn't run: {checks.last_line(run)}")
    return Outcome("Clippy", version, found)


DOTNET_LINE = re.compile(r"^(?P<path>.+?)\((?P<line>\d+),(?P<col>\d+)\): (?P<sev>error|warning|info) (?P<code>[A-Za-z]+\d*): (?P<msg>.*?)(?: \[[^\]]*\])?$")
DOTNET_LAYOUT = {"WHITESPACE", "FINALNEWLINE", "CHARSET", "ENDOFLINE", "IMPORTS"}   # (its layout's: a warning, as black's are)


def dotnetformat_findings(out: str) -> list[Finding]:
    """dotnet format's lines (path(line,col): severity CODE: message [project]) as findings: its layout's warnings, an
    analyzer's at its own severity."""
    found = []
    for line in out.splitlines():
        m = DOTNET_LINE.match(line.strip())
        path = _here(m.group("path")) if m else ""
        if not m or not path:
            continue
        sev = "warning" if m.group("code") in DOTNET_LAYOUT else {"info": "information"}.get(m.group("sev"), m.group("sev"))
        found.append(Finding("dotnet format", path, int(m.group("line")), int(m.group("col")), sev, m.group("msg"), m.group("code")))
    return _once(found)


def dotnetformat() -> Outcome:
    """dotnet format --verify-no-changes over the project's solution (the one at its root, else the one dotnet finds):
    checked, never written."""
    version = checks.version("dotnetformat")
    cmd, why = checks.command("dotnetformat")
    if not cmd:
        return Outcome("dotnet format", version, None, why)
    sln = sorted(f for f in os.listdir(ROOT) if f.endswith((".sln", ".slnx")))
    run = _lint_run([*cmd, *sln[:1], "--verify-no-changes", "--verbosity", "quiet"])
    found = dotnetformat_findings((run.stdout or "") + "\n" + (run.stderr or ""))
    if run.returncode not in (0, 2) or (run.returncode == 2 and not found):
        return Outcome("dotnet format", version, None, f"dotnet format didn't run: {checks.last_line(run)}")
    return Outcome("dotnet format", version, found)


PHP_LINE = re.compile(r"^(?:PHP )?(?P<kind>Parse error|Fatal error|Warning|Deprecated|Notice):\s+(?P<msg>.+?) in (?P<path>.+?) on line (?P<line>\d+)$")


def phplint_findings(out: str) -> list[Finding]:
    """php -l's lines (PHP Parse error: … in file on line N) as findings: a parse or fatal error an error, the rest warnings."""
    found = []
    for line in out.splitlines():
        m = PHP_LINE.match(line.strip())
        path = _here(m.group("path")) if m else ""
        if m and path:
            sev = "error" if m.group("kind").endswith("error") else "warning"
            found.append(Finding("php -l", path, int(m.group("line")), 1, sev, m.group("msg"), m.group("kind").replace(" ", "")))
    return _once(found)


def phplint_files() -> list[str]:
    """The PHP php -l reads: the project's own, not what it vendors."""
    return [f for f in checks.project_files("*.php") if not _vendored(f)]


def phplint() -> Outcome:
    """php -l on each of the project's PHP files: each one parses."""
    version = checks.version("phplint")
    cmd, why = checks.command("phplint")
    if not cmd:
        return Outcome("php -l", version, None, why)
    found: list[Finding] = []
    for f in phplint_files():
        run = _lint_run([*cmd, "-d", "display_errors=stderr", "-d", "log_errors=0", f])
        got = phplint_findings((run.stdout or "") + "\n" + (run.stderr or ""))
        if run.returncode != 0 and not got:
            return Outcome("php -l", version, None, f"php -l didn't run on {f}: {checks.last_line(run)}")
        found += got
    return Outcome("php -l", version, found)


PERL_LINE = re.compile(r"^(?P<msg>.+?) at (?P<path>\S+) line (?P<line>\d+)(?:, (?:near|at) .*)?\.?$")
PERL_ERROR = re.compile(r"syntax error|Global symbol|Can't locate|BEGIN failed|Missing right|Unmatched|Bareword .* not allowed|compilation (?:error|aborted)")


def perlwarn_findings(out: str) -> list[Finding]:
    """perl -cw's lines (message at file line N.) as findings: what stops it compiling an error, a warning a warning."""
    found = []
    for line in out.splitlines():
        m = PERL_LINE.match(line.strip())
        path = _here(m.group("path")) if m else ""
        if m and path:
            found.append(Finding("perl -cw", path, int(m.group("line")), 1, "error" if PERL_ERROR.search(m.group("msg")) else "warning", m.group("msg")))
    return _once(found)


def perlwarn_files() -> list[str]:
    """The Perl perl -cw reads: its scripts, modules and tests."""
    return [f for f in checks.project_files("*.pl", "*.pm", "*.t") if not _vendored(f)]


def perlwarn() -> Outcome:
    """perl -cw on each of the project's Perl files: each compiles, with Perl's warnings on (its lib and local/lib on
    the path, as prove has them)."""
    version = checks.version("perlwarn")
    cmd, why = checks.command("perlwarn")
    if not cmd:
        return Outcome("perl -cw", version, None, why)
    inc = [f"-I{d}" for d in ("lib", os.path.join("local", "lib", "perl5")) if os.path.isdir(os.path.join(ROOT, d))]
    found: list[Finding] = []
    for f in perlwarn_files():
        run = _lint_run([*cmd, *inc, f])
        got = perlwarn_findings(run.stderr or "")
        if run.returncode != 0 and not got:
            return Outcome("perl -cw", version, None, f"perl -cw didn't run on {f}: {checks.last_line(run)}")
        found += got
    return Outcome("perl -cw", version, found)


LINT_LINE = re.compile(r"^(?P<path>[^:\s][^:]*?):(?P<line>\d+):(?P<col>\d+): (?:(?P<sev>error|warning|note|info)(?:\[[^\]]*\])?: )?(?:\[(?P<rule>[\w-]+)\] )?(?P<msg>.+?)(?: \[(?P<check>[\w.,-]+)\]| \((?P<paren>[\w:.-]+)\))?$")


def line_findings(tool: str, out: str, severity: str = "warning") -> list[Finding]:
    """A linter's path:line:col: lines (swift-format's, clang-tidy's, ktlint's) as findings, the project's own only: its
    severity where it says one (a note left out: it's the finding above it, said more), else ``severity``; its rule
    where it says one, in brackets or parentheses."""
    found = []
    for line in out.splitlines():
        m = LINT_LINE.match(line.rstrip())
        path = _here(m.group("path")) if m else ""
        if not m or not path or m.group("sev") == "note":
            continue
        sev = {"info": "information"}.get(m.group("sev") or "", m.group("sev") or severity)
        found.append(Finding(tool, path, int(m.group("line")), int(m.group("col")), sev, m.group("msg"), m.group("rule") or m.group("check") or m.group("paren") or ""))
    return _once(found)


def swiftformat_files() -> list[str]:
    """The Swift swift-format reads: the project's own, not what's built."""
    return [f for f in checks.project_files("*.swift") if not _vendored(f)]


def swiftformat() -> Outcome:
    """swift-format's lint of the project's Swift (swift format lint; its settings: .swift-format), never written."""
    version = checks.version("swiftformat")
    cmd, why = checks.command("swiftformat")
    if not cmd:
        return Outcome("swift-format", version, None, why)
    files = swiftformat_files()
    run = _lint_run([*cmd, "--parallel", *files])
    found = line_findings("swift-format", (run.stderr or "") + "\n" + (run.stdout or ""))
    if run.returncode != 0 and not found:
        return Outcome("swift-format", version, None, f"swift-format didn't run: {checks.last_line(run)}")
    return Outcome("swift-format", version, found)


RUBOCOP_SEVERITY = {"fatal": "error", "error": "error", "warning": "warning", "convention": "warning", "refactor": "warning", "info": "information"}


def rubocop_findings(got: object) -> list[Finding]:
    """RuboCop's JSON (--format json) as findings: each file's offenses, at their severity (a convention's or refactor's
    a warning); one it can correct said so."""
    found = []
    for f in (got.get("files") or []) if isinstance(got, dict) else []:
        path = _here(str(f.get("path") or ""))
        for o in f.get("offenses") or [] if path else []:
            loc = o.get("location") or {}
            found.append(Finding("RuboCop", path, int(loc.get("start_line") or loc.get("line") or 0), int(loc.get("start_column") or loc.get("column") or 0),
                                 RUBOCOP_SEVERITY.get(str(o.get("severity")), "warning"), str(o.get("message") or ""), str(o.get("cop_name") or ""), fixable=bool(o.get("correctable"))))
    return found


def rubocop() -> Outcome:
    """RuboCop over the project's Ruby, as it finds it (its settings: .rubocop.yml), never correcting."""
    version = checks.version("rubocop")
    cmd, why = checks.command("rubocop")
    if not cmd:
        return Outcome("RuboCop", version, None, why)
    got, run = checks.json_out([*cmd, "--format", "json", "--no-color", "--cache", "false"])
    if not isinstance(got, dict) or run.returncode not in (0, 1):
        return Outcome("RuboCop", version, None, f"RuboCop didn't run: {checks.last_line(run)}")
    return Outcome("RuboCop", version, rubocop_findings(got))


def rubocop_files() -> list[str]:
    """The Ruby RuboCop reads, as it finds it: the project's own, its Gemfile and Rakefile too."""
    return [f for f in checks.project_files("*.rb", "*.rake", "Gemfile", "Rakefile", "*.gemspec") if not _vendored(f)]


LUACHECK_LINE = re.compile(r"^(?P<path>.+?):(?P<line>\d+):(?P<col>\d+): \((?P<code>[EW]\d+)\) (?P<msg>.+)$")


def luacheck_findings(out: str) -> list[Finding]:
    """luacheck's plain lines (path:line:col: (W211) message) as findings: an E code an error, a W a warning."""
    found = []
    for line in out.splitlines():
        m = LUACHECK_LINE.match(line.strip())
        path = _here(m.group("path")) if m else ""
        if m and path:
            found.append(Finding("luacheck", path, int(m.group("line")), int(m.group("col")), "error" if m.group("code")[0] == "E" else "warning", m.group("msg"), m.group("code")))
    return found


def luacheck_files() -> list[str]:
    """The Lua luacheck reads (and its rockspecs, for the bar)."""
    return [f for f in checks.project_files("*.lua", "*.rockspec") if not _vendored(f)]


def luacheck() -> Outcome:
    """luacheck over the project's Lua (its settings: .luacheckrc)."""
    version = checks.version("luacheck")
    cmd, why = checks.command("luacheck")
    if not cmd:
        return Outcome("luacheck", version, None, why)
    files = [f for f in luacheck_files() if f.endswith(".lua")]
    run = _lint_run([*cmd, "--formatter", "plain", "--codes", "--no-color", *files])
    found = luacheck_findings(run.stdout or "")
    if run.returncode not in (0, 1, 2) or (run.returncode and not found):
        return Outcome("luacheck", version, None, f"luacheck didn't run: {checks.last_line(run)}")
    return Outcome("luacheck", version, found)


C_SOURCES = ("*.c", "*.cc", "*.cpp", "*.cxx")
CLANG_TIDY_CHECKS = "-*,clang-analyzer-*,bugprone-*"   # (where the project keeps no .clang-tidy: the analyzer's and bugprone's)


def clangtidy_files() -> list[str]:
    """The C and C++ sources clang-tidy reads (their headers through them)."""
    return [f for f in checks.project_files(*C_SOURCES) if not _vendored(f)]


def compile_db() -> str:
    """The folder of the project's compile_commands.json (its own, at its root or in build/; else CMake's, made in the
    cache by configuring it there), "" where there's none: clang-tidy is then told the files alone."""
    for d in ("", "build"):
        if os.path.isfile(os.path.join(ROOT, d, "compile_commands.json")):
            return os.path.join(ROOT, d)
    if not os.path.isfile(os.path.join(ROOT, "CMakeLists.txt")) or not shutil.which("cmake"):
        return ""
    folder = os.path.join(home.cache(ROOT), "clang-tidy")
    run = _lint_run(["cmake", "-S", ROOT, "-B", folder, "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON"])
    return folder if run.returncode == 0 and os.path.isfile(os.path.join(folder, "compile_commands.json")) else ""


def clangtidy() -> Outcome:
    """clang-tidy on the project's C and C++ sources, as they're built (compile_db), with the project's .clang-tidy or
    the analyzer's and bugprone's checks."""
    version = checks.version("clangtidy")
    cmd, why = checks.command("clangtidy")
    if not cmd:
        return Outcome("clang-tidy", version, None, why)
    files = clangtidy_files()
    db = compile_db()
    own = any(os.path.isfile(os.path.join(ROOT, n)) for n in (".clang-tidy", "_clang-tidy"))
    run = _lint_run([*cmd, "--quiet", *([] if own else [f"--checks={CLANG_TIDY_CHECKS}"]), *(["-p", db] if db else []), *files, *([] if db else ["--"])])
    found = line_findings("clang-tidy", run.stdout or "")
    if run.returncode != 0 and not found:
        return Outcome("clang-tidy", version, None, f"clang-tidy didn't run: {checks.last_line(run)}")
    return Outcome("clang-tidy", version, found)


def ktlint_files() -> list[str]:
    """The Kotlin ktlint reads, its build scripts too."""
    return [f for f in checks.project_files("*.kt", "*.kts") if not _vendored(f)]


def ktlint() -> Outcome:
    """ktlint over the project's Kotlin (its settings: .editorconfig), never formatting."""
    version = checks.version("ktlint")
    cmd, why = checks.command("ktlint")
    if not cmd:
        return Outcome("ktlint", version, None, why)
    run = _lint_run([*cmd, "--relative", "--reporter=plain", *ktlint_files()])
    found = line_findings("ktlint", run.stdout or "")
    if run.returncode not in (0, 1) or (run.returncode and not found):
        return Outcome("ktlint", version, None, f"ktlint didn't run: {checks.last_line(run)}")
    return Outcome("ktlint", version, found)


PMD_RULESETS = ("pmd.xml", "pmd-ruleset.xml", "ruleset.xml", "config/pmd/pmd.xml", "config/pmd/ruleset.xml")   # (the project's own, where it keeps one)
PMD_DEFAULT = "rulesets/java/quickstart.xml"   # (PMD's own: the rules it recommends to start with)


def pmd_findings(got: object) -> list[Finding]:
    """PMD's JSON report (-f json) as findings: each file's violations, by priority (1 an error, 2 and 3 warnings, the
    rest information); a file it couldn't read an error."""
    found = []
    if not isinstance(got, dict):
        return found
    for f in got.get("files") or []:
        path = _here(str(f.get("filename") or ""))
        for v in f.get("violations") or [] if path else []:
            p = int(v.get("priority") or 3)
            found.append(Finding("PMD", path, int(v.get("beginline") or 0), int(v.get("begincolumn") or 0), "error" if p == 1 else "warning" if p <= 3 else "information",
                                 str(v.get("description") or "").strip(), str(v.get("rule") or "")))
    for e in got.get("processingErrors") or []:
        path = _here(str(e.get("filename") or ""))
        if path:
            found.append(Finding("PMD", path, 1, 1, "error", str(e.get("message") or "PMD couldn't read it").splitlines()[0]))
    return found


def pmd_files() -> list[str]:
    """The Java PMD reads."""
    return [f for f in checks.project_files("*.java") if not _vendored(f)]


def pmd() -> Outcome:
    """PMD's check of the project's Java (its own ruleset, else PMD's quickstart rules)."""
    import tempfile
    version = checks.version("pmd")
    cmd, why = checks.command("pmd")
    if not cmd:
        return Outcome("PMD", version, None, why)
    rules = next((r for r in PMD_RULESETS if os.path.isfile(os.path.join(ROOT, r))), PMD_DEFAULT)
    with tempfile.NamedTemporaryFile("w", suffix=".txt", encoding="utf-8") as listed:
        listed.write(",".join(os.path.join(ROOT, f) for f in pmd_files()))
        listed.flush()
        got, run = checks.json_out([*cmd, "check", "--no-progress", "--no-cache", "-f", "json", "-R", rules, "--file-list", listed.name])
    if not isinstance(got, dict) or run.returncode not in (0, 4, 5):
        return Outcome("PMD", version, None, f"PMD didn't run: {checks.last_line(run)}")
    return Outcome("PMD", version, pmd_findings(got))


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
    run = checks.call([*cmd, "-O", "json", "--python-executable", sys.executable, *LAID.get("mypy", []), *([] if mypy_targets() else ["."])],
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


def editorconfig_files() -> list[str]:
    """The files the project's .editorconfig names (callboard/editorconfig.py's), from its root."""
    from callboard import editorconfig as ec
    return ec.files(ROOT, checks.project_files("*"))


def editorconfig() -> Outcome:
    """The EditorConfig standard's check (standards.toml's [editorconfig]: callboard/standards.py's editorconfig): each
    file held to what the project's .editorconfig asks of an editor saving it, each finding a warning, as a formatter's
    layout is (black's)."""
    found = [Finding("EditorConfig", path, line, col, "warning", message, code) for path, line, col, message, code in standards.editorconfig(ROOT, checks.project_files("*"))]
    return Outcome("EditorConfig", "", found)


PRETTIER_READS = ("*.js", "*.mjs", "*.cjs", "*.jsx", "*.ts", "*.mts", "*.cts", "*.tsx", "*.json", "*.json5", "*.css", "*.scss", "*.less", "*.html", "*.vue",
                  "*.md", "*.mdx", "*.yaml", "*.yml", "*.graphql", "*.gql", "*.hbs", "*.handlebars")   # (the languages Prettier lays out)
PRETTIER_ERROR = re.compile(r"^\[error\] (.+?): (.*?) \((\d+):(\d+)\)")


def prettier_files() -> list[str]:
    """The files Prettier may lay out (from the root): those of its languages, git's."""
    return checks.project_files(*PRETTIER_READS)


def prettier() -> Outcome:
    """Prettier's check, as ``prettier --check .`` runs in the project (its config, its .prettierignore and .gitignore),
    never writing: each file it would change a warning, as black's are; one it can't read an error. The project's own
    install where its package.json names it, else callboard's at its pin."""
    try:
        with open(os.path.join(ROOT, "package.json"), encoding="utf-8") as fh:
            package = json.load(fh)
    except (OSError, ValueError):
        package = {}
    named = {**(package.get("dependencies") or {}), **(package.get("devDependencies") or {})} if isinstance(package, dict) else {}
    if "prettier" in named:
        where: str | None = ROOT
        if not os.path.isfile(os.path.join(ROOT, "node_modules", "prettier", "package.json")):
            return Outcome("Prettier", "", None, "prettier isn't installed: 'npm ci'")
    else:
        where, why = checks.packages("prettier")
        if not where:
            return Outcome("Prettier", "", None, why)
    if not shutil.which("node"):
        return Outcome("Prettier", "", None, "Prettier needs Node, which isn't installed")
    home_ = os.path.join(where, "node_modules", "prettier")
    try:
        with open(os.path.join(home_, "package.json"), encoding="utf-8") as fh:
            version = str(json.load(fh).get("version") or "")
    except (OSError, ValueError):
        version = ""
    run = checks.call(["node", os.path.join(home_, "bin", "prettier.cjs"), "--list-different", "--no-error-on-unmatched-pattern", "."], cwd=ROOT,
                      capture_output=True, text=True, timeout=checks.TIMEOUT, stdin=subprocess.DEVNULL)
    found = [Finding("Prettier", checks.rel(os.path.join(ROOT, line.strip())), 1, 1, "warning", "Prettier would change this file ('npx prettier --write' it to see how)", "format")
             for line in run.stdout.splitlines() if line.strip()]
    for line in run.stderr.splitlines():
        m = PRETTIER_ERROR.match(line)
        if m:
            found.append(Finding("Prettier", checks.rel(os.path.join(ROOT, m.group(1))), int(m.group(3)), int(m.group(4)), "error", m.group(2), "syntax"))
    if run.returncode not in (0, 1) and not found:
        return Outcome("Prettier", version, None, f"Prettier didn't run: {checks.last_line(run)}")
    return Outcome("Prettier", version, found)


# Each language's linter as main runs it: its toggle, its name on the board, its run, and the files it reads.
LANG_LINTERS = (("clippy", "Clippy", clippy, lambda: checks.project_files("*.rs")),
                ("dotnetformat", "dotnet format", dotnetformat, lambda: checks.project_files("*.cs")),
                ("phplint", "php -l", phplint, phplint_files), ("perlwarn", "perl -cw", perlwarn, perlwarn_files),
                ("swiftformat", "swift-format", swiftformat, swiftformat_files), ("rubocop", "RuboCop", rubocop, rubocop_files),
                ("luacheck", "luacheck", luacheck, luacheck_files), ("clangtidy", "clang-tidy", clangtidy, clangtidy_files),
                ("ktlint", "ktlint", ktlint, ktlint_files), ("pmd", "PMD", pmd, pmd_files))


def main() -> int:
    """``callboard tool typecheck``: the tools and standards the project has on, run, and the result said."""
    from callboard import cli  # (callboard/cli.py: the version every tool says)
    ap = argparse.ArgumentParser(prog="callboard tool typecheck", description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--version", action="version", version=f"callboard typecheck {cli.version()}")
    ap.add_argument("--fix", action="store_true", help="make Ruff's safe fixes first (in the files), then check")
    args = ap.parse_args()
    rules = checks.tool_rules("typecheck")
    # (the tools the project has on: pyright and Ruff unless it turned one off, mypy where it ticked it; each a check of
    # its own, run at once with the others. pyright, the slow one, is under way while Ruff is installed the first time
    # and runs; Ruff's fixes land before pyright reads the files only when asked for, so --fix runs them first)
    on = {"pyright": checks.ticked(rules, "pyright"), "ruff": checks.ticked(rules, "ruff"), "mypy": checks.ticked(rules, "mypy"),
          "govet": checks.ticked(rules, "govet"), "gosec": checks.ticked(rules, "gosec"), "flake8": checks.ticked(rules, "flake8"), "pylint": checks.ticked(rules, "pylint"),
          "black": checks.ticked(rules, "black"), "isort": checks.ticked(rules, "isort"), "pydocstyle": checks.ticked(rules, "pydocstyle"),
          "bandit": checks.ticked(rules, "bandit"),
          # each other language's linter: on where its tests are set up, run where it has files to read
          "clippy": checks.ticked(rules, "clippy"), "dotnetformat": checks.ticked(rules, "dotnetformat"), "phplint": checks.ticked(rules, "phplint"),
          "perlwarn": checks.ticked(rules, "perlwarn"), "swiftformat": checks.ticked(rules, "swiftformat"), "rubocop": checks.ticked(rules, "rubocop"),
          "luacheck": checks.ticked(rules, "luacheck"), "clangtidy": checks.ticked(rules, "clangtidy"), "ktlint": checks.ticked(rules, "ktlint"),
          "pmd": checks.ticked(rules, "pmd"), "prettier": checks.ticked(rules, "prettier")}
    # (the standards on: those Ruff has rules for, in Ruff's run — in place of its own lint where that's turned off — and
    # the rest the Standards check's, PEP 561 pyright's)
    held = standards_on(rules)
    extra = standards.ruff_args(held, ROOT, only=not on["ruff"])
    # (the tools' own settings mine and my standard's set, over the project's files for them: Ruff's as --config, its
    # rules only where its own lint is on; pyright's in a settings file of the run's)
    tool_layers = own_layers(rules)
    for k, v in toolsettings.overrides("ruff", tool_layers).items():
        if k != "lint.extend-select":
            extra += ["--config", f"{k} = {toolsettings.toml_value(v)}"]
        elif on["ruff"] and "--extend-select" in extra:   # (with the standards' rules, in the one flag: Ruff takes the last it's given)
            at = extra.index("--extend-select") + 1
            extra[at] = ",".join(dict.fromkeys([*extra[at].split(","), *(str(x) for x in v)]))  # type: ignore[union-attr]
        elif on["ruff"]:
            extra += ["--extend-select", ",".join(str(x) for x in v)]  # type: ignore[union-attr]
    # (pyright's: the standards' rules, those its own settings don't set, then what the layers set, over them)
    pyright_over_ = {**standards.pyright_rules(held, pyright_config()), **toolsettings.overrides("pyright", tool_layers)}
    govet_over = toolsettings.overrides("govet", tool_layers)
    gosec_flags = toolsettings.flags("gosec", tool_layers)
    LAID.clear()
    LAID.update({t: toolsettings.flags(t, tool_layers) for t in LINTERS})
    LAID_FILES.clear()
    SCORE.clear()
    SKIPPED.clear()
    effect = toolsettings.in_effect(tool_layers)
    SKIPPED["flake8"] = [str(x) for x in (effect.get("flake8_skip") or {}).get("value") or []]
    # (a folder a layer takes off Ruff's skip list: Ruff adds what it's told to skip to its file's, so each of its files
    # is named outright — one named is read whatever is skipped)
    back = list((effect.get("ruff_skip") or {}).get("removed") or [])
    still = [str(x) for x in (effect.get("ruff_skip") or {}).get("value") or []]
    if back and on["ruff"]:
        extra += [f for f in checks.project_files("*.py") if any(skipped_by(checks.rel(f), p) for p in back) and not any(skipped_by(checks.rel(f), p) for p in still)]
    for t in LINTERS:
        if on[t] and (laid := toolsettings.laid_file(ROOT, t, tool_layers)):
            LAID_FILES[t] = laid
            if toolsettings.LAID_FILE[t]:
                LAID[t].append(toolsettings.LAID_FILE[t].format(laid))
    bar = (effect.get("pylint_score") or {}).get("value")
    if isinstance(bar, (int, float)):
        SCORE.append(float(bar))
    lint = on["ruff"] or bool(extra)
    fixed = ruff(True, extra) if args.fix and lint else None
    by_check = [c for c in held if standards.catalog()[c].get("check") and c not in ("pep561", "editorconfig")]   # (each of those a check of its own)
    ran = [*([Check("pyright", (lambda: pyright(pyright_over_)) if pyright_over_ else pyright, pyright_files)] if on["pyright"] else []),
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
           *([Check("go vet", (lambda: govet(govet_over)) if govet_over else govet, govet_files)] if on["govet"] else []),
           *([Check("gosec", (lambda: gosec(gosec_flags)) if gosec_flags else gosec, govet_files)] if on["gosec"] else []),
           *[Check(name, run, files) for key, name, run, files in LANG_LINTERS if on[key] and files()],
           *([Check("EditorConfig", editorconfig, editorconfig_files)] if "editorconfig" in held and editorconfig_files() else []),
           *([Check("Prettier", prettier, prettier_files)] if on["prettier"] and prettier_files() else [])]
    if not ran:
        print("Validation: every tool is turned off, or has nothing here to read ([types] pyright, ruff, mypy, govet, gosec, each language's linter, the Python linters, "
              "the standards, editorconfig and prettier): nothing to check")
        return 0
    try:
        return checks.run(ran, bar="types", rules=rules)
    finally:
        for laid in LAID_FILES.values():
            try:
                os.unlink(os.path.join(ROOT, laid))
            except OSError:
                pass


if __name__ == "__main__":
    sys.exit(main())
