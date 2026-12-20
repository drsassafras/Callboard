"""What every check tool shares (callboard/typecheck.py's Python Validation, callboard/buildcheck.py's Build Validation): each tool
fetched at its version in dev/tools.toml, what it finds said one way, the board's bar and the result line.

    from callboard import checks
    exe, why = checks.command("ruff")          # the command at its pin (fetched the first time), or None and why
    sys.exit(checks.run([Check("Ruff", ruff), Check("pyright", pyright)], bar="types"))

A finding is said as ``  path:line:col - severity: message (Tool CODE)``, `` [*]`` after it when the tool's own --fix
makes it; on GitHub it's annotated on its line too (an error, a warning or a notice). Then the result line every dev
tool says (callboard/progress.py: "0 errors · 0 warnings · 0 Ruff findings"): each tool's own facts, in the order the checks
are given. On callboard's board (CALLBOARD_PROGRESS=feed) the bar is the files checked (what each check says it reads:
``files``, from project_files; a file counted once every check that reads it is done), each check named as it ends.

The exit code: 0 clean, 1 something found, 2 a tool couldn't run (not installed, no network for its download…). In
guest mode (a project with neither callboard.toml nor callboard.local.toml: nothing of the project's asks for the tool) a
tool that couldn't run is a notice instead (``unchecked``): that part of the project's status isn't known, and how to fix
that — never a failure. Where either file is there, it fails as before. With no callboard.toml nothing a tool finds
fails either: it's said as information (callboard/baseline.py's measured rows), and each tool's own settings are measured
against the code as it stands — the strictest of each it meets already, kept as the tool's baseline and said by the run
(callboard/measure.py, from ``run``: the one way every check tool is measured).
"""

import contextlib
import errno
import glob
import hashlib
import io
import json
import os
import platform as _platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Generator
from dataclasses import asdict, dataclass, field, replace
from typing import Any

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the code a check reads)
from callboard import budget, memo, policy, settingcheck, standards, toolsettings  # noqa: E402 — what each finding is held to (callboard.toml), each tool's saved settings held up against it (a setting it doesn't take said, never a crash), and the PEPs the Python is held to (standards.toml)
from callboard.progress import Progress, counted, detail, feeding, issue, result, said, share_bar, shared_bar, status  # noqa: E402 — the dev tools' bar and result line

# The checks (DHTML, Python Validation, Build Validation: callboard/typecheck.py, callboard/buildcheck.py…): what a finding of each
# severity is held as. Every check's tool follows this one schema; its rules are the integration's in callboard.toml.
SCHEMA = policy.Schema("checks", "Checks", {
    "errors": policy.Setting("level", "a finding the tool calls an error", label="A tool reports an error"),
    "warnings": policy.Setting("level", "a finding the tool calls a warning", label="A tool reports a warning"),
    "information": policy.Setting("level", "a finding the tool calls information (a note)", label="A tool reports a note"),
    # each tool's options, only where that tool runs: the checks it runs, each one a project may turn off (pyright and
    # Ruff, on unless the file says false) or tick on (mypy, off unless it says true)
    "pyright": policy.Setting("toggle", "pyright's type check: wrong types, missing attributes, bad calls (its settings: pyrightconfig.json)", tool="typecheck", needs=("Python",), on=True),
    "ruff": policy.Setting("toggle", "Ruff's lint: unused code, likely bugs, risky patterns, the import order (its settings: ruff.toml)", tool="typecheck", needs=("Python",), on=True),
    "mypy": policy.Setting("toggle", "mypy's type check too, a second type checker beside pyright (its settings: mypy.ini, or pyproject.toml's [tool.mypy])", tool="typecheck", needs=("Python",)),
    "govet": policy.Setting("toggle", "go vet's checks of the Go code: suspicious calls, bad format strings, unreachable code (it comes with Go)", tool="typecheck", needs=("Go",), lang="gomod"),
    "gosec": policy.Setting("toggle", "gosec's security scan of the Go code too: paths and commands built from what's sent, weak randomness and hashes, files left open to others (its settings are kept here)", tool="typecheck", needs=("Go",), lang="gomod"),
    # each other language's linter (callboard/languages.toml's validation): on where the project has that language's tests set up
    "clippy": policy.Setting("toggle", "Clippy's lints of the Rust: likely bugs, needless work, unidiomatic code (it comes with Rust; its settings: clippy.toml, Cargo.toml's [lints])", tool="typecheck", needs=("Rust",), lang="rust"),
    "dotnetformat": policy.Setting("toggle", "dotnet format's check of the C#: its layout and the analyzers' rules the project's .editorconfig turns on, checked, never written (it comes with the .NET SDK)", tool="typecheck", needs=("C#",), lang="dotnet"),
    "phplint": policy.Setting("toggle", "php -l on every PHP file: each one parses (it comes with PHP)", tool="typecheck", needs=("PHP",), lang="php"),
    "perlwarn": policy.Setting("toggle", "perl -cw on every Perl file: each one compiles, with Perl's warnings on (it comes with Perl)", tool="typecheck", needs=("Perl",), lang="perl"),
    "swiftformat": policy.Setting("toggle", "swift-format's lint of the Swift, never written (it comes with Swift 6; its settings: .swift-format). On wherever there's Swift, an Xcode project's too", tool="typecheck", needs=("Swift",), lang="swiftcode"),
    "rubocop": policy.Setting("toggle", "RuboCop's lint and style checks of the Ruby, never corrected (its settings: .rubocop.yml)", tool="typecheck", needs=("Ruby",), lang="ruby"),
    "luacheck": policy.Setting("toggle", "luacheck's lint of the Lua: unused and undefined variables, shadowing, unreachable code (its settings: .luacheckrc)", tool="typecheck", needs=("Lua",), lang="lua"),
    "clangtidy": policy.Setting("toggle", "clang-tidy's checks of the C and C++, as they're built: the static analyzer's and bugprone's, or the project's own .clang-tidy", tool="typecheck", needs=("C/C++",), lang="c"),
    "ktlint": policy.Setting("toggle", "ktlint's lint of the Kotlin, never formatted (its settings: .editorconfig)", tool="typecheck", needs=("Kotlin",), lang="jvm"),
    "pmd": policy.Setting("toggle", "PMD's checks of the Java: its quickstart rules, or the project's own ruleset (pmd.xml)", tool="typecheck", needs=("Java",), lang="jvm"),
    # the linters a project may keep beside Ruff, each run as it is, with the project's own settings: on where it keeps
    # them (callboard/standards.py's found), so its conventions hold here as they do in its own runs
    "flake8": policy.Setting("toggle", "flake8's lint with the project's settings and plugins (on where it keeps them: .flake8, setup.cfg, tox.ini, a pre-commit hook)", tool="typecheck", needs=("Python",), found="flake8"),
    "pylint": policy.Setting("toggle", "pylint with the project's settings (on where it keeps them: .pylintrc, pyproject.toml's [tool.pylint], a pre-commit hook)", tool="typecheck", needs=("Python",), found="pylint"),
    "black": policy.Setting("toggle", "black's layout, checked, never written: a file it would change is a finding (on where the project keeps [tool.black] or its hook)", tool="typecheck", needs=("Python",), found="black"),
    "isort": policy.Setting("toggle", "isort's import order, checked, never written (on where the project keeps its settings or its hook)", tool="typecheck", needs=("Python",), found="isort"),
    "pydocstyle": policy.Setting("toggle", "pydocstyle's docstring checks with the project's settings (on where it keeps them)", tool="typecheck", needs=("Python",), found="pydocstyle"),
    "bandit": policy.Setting("toggle", "bandit's security checks with the project's settings (on where it keeps them: .bandit, pyproject.toml's [tool.bandit])", tool="typecheck", needs=("Python",), found="bandit"),
    # the layout the project keeps a Prettier config for: checked, never written
    "prettier": policy.Setting("toggle", "Prettier's layout, with the project's config, checked, never written: a file it would change is a finding (on where the project keeps a .prettierrc, "
                               "a prettier.config.* or the package.json's \"prettier\")", tool="typecheck", needs=("Prettier",), found="prettier"),
    # DHTML's (callboard/webcheck.py): each of its tools, run where the project has files for it, and where it looks
    "stylelint": policy.Setting("toggle", "Stylelint on the CSS: as written (its recommended checks, or the project's own stylelint settings) and as the oldest target browsers get it (no feature a target lacks)", tool="webcheck", needs=("CSS",), on=True),
    "eslint": policy.Setting("toggle", "ESLint on the pages' scripts: its recommended checks (or the project's own eslint settings), and no feature a target browser lacks (eslint-plugin-compat); "
                              "where the project keeps its own eslint.config.*, every script it targets too, as the project runs it, with the standards that are on over it", tool="webcheck", needs=("JavaScript",), on=True),
    "typescript": policy.Setting("toggle", "TypeScript's check of the scripts, where the project keeps a jsconfig.json or tsconfig.json for them", tool="webcheck", needs=("a jsconfig.json or tsconfig.json",), on=True),
    "htmlvalidate": policy.Setting("toggle", "html-validate on the pages: its standard checks (or the project's own htmlvalidate settings), and no element, attribute or input type a target browser lacks (MDN's data)", tool="webcheck", needs=("HTML",), on=True),
    "axe": policy.Setting("toggle", "axe-core's accessibility check of each page, drawn in Chromium by Playwright (a browser of some 150 MB the first time; the pages: the project's plan, else each .html file)", tool="webcheck", needs=("HTML",)),
    "pages": policy.Setting("toggle", "the page checks: each page used as a person would (what's clicked stays put, what's open stays open, nothing typed or selected is lost, a reload keeps your place, every setting has an info and a revert button). "
                            "In a project of yours, its own tests run them from a copy of the template (your MyStandards', else callboard's); elsewhere, they're run here on the pages", tool="webcheck", needs=("HTML",)),
    "folders": policy.Setting("list", "the folders the web's files are in (their .css, .html and .js); not set: every .css and .html the project has, and the scripts beside them", tool="webcheck"),
    "browsers": policy.Setting("list", "the browsers the web's code must work in, as Browserslist queries (\"defaults\", \"not op_mini all\"), added to the ones the project's package.json names: "
                               "every layer's count together, so one can add a browser and never drop another's; not set anywhere: Browserslist's defaults", tool="webcheck", grade="union"),
    "package": policy.Setting("text", "the folder of the package.json the web checks read: their settings (browserslist, graceful, stylelint, eslint, htmlvalidate) and, where it names a tool, the project's own install of it; not set: the project's root, else dev", tool="webcheck"),
    # (each outside tool's own settings, as callboard/toolsettings.py has them: shown under the tool, read layer by layer)
    **{o["name"]: policy.Setting("list" if o["kind"] == "list" else "text", o["label"] + ": " + o["sub"], tool=toolsettings.RUNNER[t], grade="union", of=t)
       for t, options in toolsettings.OPTIONS.items() if toolsettings.RUNNER[t] != "unittests" for o in options},   # (the test runners': the tests' schema's)
    # (and what a layer over the project's takes away from each of their lists of what's left out: <name>_drop)
    **{o["name"] + toolsettings.DROP: policy.Setting("list", o["label"] + ": taken away from the project's", tool=toolsettings.RUNNER[t], grade="union", of=t)
       for t, options in toolsettings.OPTIONS.items() if toolsettings.RUNNER[t] != "unittests" for o in options if o["rule"] == "skips"},
    "tsconfig": policy.Setting("text", "the TypeScript config the web checks read the scripts with (tsconfig.server.json), from the project's root; not set: a jsconfig.json or tsconfig.json, "
                               "else the one the package.json's own scripts build with (tsc -p)", tool="webcheck"),
    "plan": policy.Setting("text", "a command of the project's that says what else to check, as JSON: files it makes (a page as the app draws it) and the pages the accessibility check draws", tool="webcheck"),
    # the standards (callboard/standards.toml): the PEPs the Python is held to, the recommended ones on
    **standards.settings(),
    # any check's: run by hand too, only what changed since a push's base is looked at (as a gate's diff mode)
    "changed_only": policy.Setting("toggle", "only the lines changed since a push's base (the branch's upstream, else the default branch) are held to the checks, by hand too: "
                                   "for working in someone else's code, whose own lines aren't yours to answer for (a gate's run holds its own: a push and a pull request the change, a tag the whole)", label="Changed lines only"),
}, "What each finding's severity is held as: fail (red), warn (orange), info (grey) or off (not shown); and the checks a tool runs that are a project's to tick.")

# The check tools' versions: the project's own pins when it keeps some (dev/tools.toml, which its dependency check
# moves), else the ones this install ships (callboard/tools.toml).
PROJECT_TOOLS = os.path.join(ROOT, "dev", "tools.toml")
TOOLS = PROJECT_TOOLS if os.path.isfile(PROJECT_TOOLS) else os.path.join(home.LIB, "tools.toml")
CACHE = os.path.join(home.cache(ROOT, own=False), "tools")
ON_GITHUB = os.environ.get("GITHUB_ACTIONS") == "true"
TIMEOUT = 300   # a download or an install


# The check tools that come with a language's own toolchain (go vet, with Go): no pin in tools.toml, since their version
# is the project's toolchain, but run, said and counted through this same code as every pinned one (command, version).
TOOLCHAIN: dict[str, dict[str, Any]] = {"govet": {"name": "go vet", "requires": "go", "cmd": ["go", "vet"], "version": ["go", "env", "GOVERSION"],
                       "how": "comes with Go: the project's own Go runs it, at its version"},
             "clippy": {"name": "Clippy", "requires": "cargo", "cmd": ["cargo", "clippy"], "version": ["cargo", "clippy", "--version"],
                        "how": "comes with Rust (rustup's clippy): the project's own cargo runs it, at its version"},
             "dotnetformat": {"name": "dotnet format", "requires": "dotnet", "cmd": ["dotnet", "format"], "version": ["dotnet", "--version"],
                              "how": "comes with the .NET SDK: the project's own dotnet runs it, at its version"},
             "phplint": {"name": "php -l", "requires": "php", "cmd": ["php", "-l"], "version": ["php", "-r", "echo PHP_VERSION;"],
                         "how": "comes with PHP: the project's own php runs it, at its version"},
             "perlwarn": {"name": "perl -cw", "requires": "perl", "cmd": ["perl", "-cw"], "version": ["perl", "-e", "print substr($^V, 1)"],
                          "how": "comes with Perl: the project's own perl runs it, at its version"},
             "swiftformat": {"name": "swift-format", "requires": "swift", "cmd": ["swift", "format", "lint"], "version": ["swift", "format", "--version"],
                             "how": "comes with Swift 6: the project's own swift runs it, at its version"}}


def beside(pins: dict[str, Any]) -> dict[str, Any]:
    """The pins with each package that's installed beside other tools (get = "beside": the browser data, caniuse-lite)
    put among those tools' own (``with``), at its version: one pin, every tool that reads it at the same one."""
    for t in list(pins.values()):
        if isinstance(t, dict) and t.get("get") == "beside" and t.get("package") and t.get("version"):
            for key in t.get("beside") or []:
                if isinstance(pins.get(key), dict) and pins[key].get("get") == "npm":
                    pins[key] = dict(pins[key], **{"with": dict(pins[key].get("with") or {}, **{str(t["package"]): str(t["version"])})})
    return pins


def tools() -> dict[str, Any]:
    """dev/tools.toml: each check tool by its key."""
    return beside(memo.toml(TOOLS))   # (read once a command)


def own_packages(name: str, root: str = ROOT) -> str:
    """The project's own folder whose node_modules has npm package ``name`` installed, when its package.json names it:
    the root's, else dev's (where the DHTML checks look for a project's own install too); "" when it keeps none. What a
    test that needs the package runs on, before callboard's own at its pin."""
    for folder in (root, os.path.join(root, "dev")):
        try:
            with open(os.path.join(folder, "package.json"), encoding="utf-8") as fh:
                package = json.load(fh)
        except (OSError, ValueError):
            continue
        named = {**(package.get("dependencies") or {}), **(package.get("devDependencies") or {})} if isinstance(package, dict) else {}
        if name in named and os.path.isfile(os.path.join(folder, "node_modules", *name.split("/"), "package.json")):
            return folder
    return ""


def version(key: str) -> str:
    """The version of a check tool that runs here: its pin, or the toolchain's own ("" where it isn't installed, or
    doesn't answer: the tool's own run then says it didn't run, never a crash). Its time is the computer's (``call``)."""
    if key in TOOLCHAIN:   # (the toolchain's own version: what the project's Go says it is)
        if not shutil.which(TOOLCHAIN[key]["requires"]):
            return ""
        try:
            got = call(TOOLCHAIN[key]["version"], cwd=ROOT, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            return ""
        return got.stdout.strip() if got.returncode == 0 else ""
    return str(tools()[key]["version"])


def platform() -> str:
    """This computer as dev/tools.toml's ``assets`` and ``sha256`` name it: darwin-arm64, linux-x86_64, linux-arm64…"""
    machine = _platform.machine().lower()
    machine = {"aarch64": "arm64", "amd64": "x86_64"}.get(machine, machine)
    return f"{sys.platform}-{machine}"


def _whole(tmp: str, final: str, exe: str) -> None:
    """``tmp`` made ``final``, whole or not at all (a run stopped halfway leaves nothing to trust)."""
    try:
        os.rename(tmp, final)
    except OSError:
        if not os.path.exists(exe):   # (another run got there first: its copy will do)
            raise


def _scratch(final: str) -> str:
    """A folder of this fetch's own beside ``final`` (on its disk, so _whole's rename is whole): not the process's id alone,
    which two threads of one run share (actionlint fetching ShellCheck as ShellCheck's own check does)."""
    os.makedirs(CACHE, exist_ok=True)
    return tempfile.mkdtemp(prefix=f"{os.path.basename(final)}.", dir=CACHE)


_FETCHING: dict[str, threading.Lock] = {}   # one lock per tool: a run's checks wait on its one fetch, then use it
_FETCHING_LOCK = threading.Lock()


def _one_fetch(key: str) -> threading.Lock:
    with _FETCHING_LOCK:
        return _FETCHING.setdefault(key, threading.Lock())


_BAR: list[Progress] = []   # the bar run() draws, while it runs: a tool fetched the first time says so on it
_READY: dict[str, Progress] = {}   # (a tool's bar opened before its checks run, by its name: getting_ready)
_HERE = threading.local()   # (the check a thread is running inside run(): what seen and part move)


def getting_ready(bar: str, label: str, done: int = 0, of: int = 0) -> None:
    """On callboard's board, a check tool's bar opened at once, before its checks run, so its block is never blank while
    the tool gets going: what it's doing (``label``: "building the page plan"), counted where it goes in steps (``done``
    of ``of``: a release's requirements, each as it's looked at); with nothing to count, the board's sweep. The checks
    the tool then runs (``run``, the same ``bar``) carry on on it. Nothing off the board: there a tool says its own way."""
    if not feeding():
        return
    with _FETCHING_LOCK:
        got = _READY.get(bar)
        if got is None:
            got = _READY[bar] = Progress(0, bar=bar, unit="steps done")
            got.alone()   # (getting ready is one thing at a time: its row's "1/1 worker", as every row at work says)
    got.at(done, of, label, ticking=True)


def seen(path: str) -> None:
    """A check at work, inside ``run`` (in its own thread), done with one of the files it reads: the bar moves as it
    reads them, not only once the check ends. Anywhere else nothing."""
    mark = getattr(_HERE, "mark", None)
    if mark is not None:
        mark(path, None)


def part(done: int, of: int) -> None:
    """A check at work, inside ``run``, ``done`` of ``of`` of its own steps through (the pages axe-core has drawn, of the
    plan's): its share of the bar moved to that. Anywhere else nothing."""
    mark = getattr(_HERE, "mark", None)
    if mark is not None and of > 0:
        mark(None, min(1.0, max(0.0, done / of)))


def heard(line: str, bar: str = "") -> bool:
    """A line of a check's command's errors (its stderr), as ``json_out`` reads it while it runs: a progress record
    (FEED, then {"seen": a file} or {"part": [done, of]}: what callboard/webcheck.js says as it goes) passed to ``seen``
    or ``part``; with ``bar``, a step of the tool's own before its checks run ({"step": what, "done", "of"}: Ghostlight's)
    to ``getting_ready``. Returns whether it was one (not kept with the command's errors)."""
    from callboard.progress import record
    rec = record(line.rstrip("\n"))
    if rec is None:
        return False
    if isinstance(rec.get("seen"), str):
        seen(rec["seen"])
    got = rec.get("part")
    if isinstance(got, list) and len(got) == 2 and all(isinstance(x, int) for x in got):
        part(got[0], got[1])
    if bar and isinstance(rec.get("step"), str):
        done, of = rec.get("done"), rec.get("of")
        getting_ready(bar, rec["step"], done if isinstance(done, int) else 0, of if isinstance(of, int) else 0)
    return True


def _fetching(tool: dict) -> None:
    """A tool fetched (or installed) the first time, its run waiting on that: said on the bar, so a slow first run says why."""
    for bar in _BAR:
        bar.show(f"fetching {tool['name']} {tool['version']} (the first run only)", ticking=True)


def _venv(key: str, tool: dict, cache: str) -> tuple[str, str]:
    """A pip tool's venv in ``cache`` and the command in it. (A tool written in Python, ``module``: run as its venv's
    python -m, since the scripts pip writes name the folder the venv was built in, and it's moved into place whole once
    it's ready.) A venv of its own for each version and set of plugins (``with``: the packages installed beside it)."""
    venv = os.path.join(cache, f"{key}-{tool['version']}" + "".join(f"+{p}" for p in tool.get("with") or []))
    return venv, os.path.join(venv, "bin", "python" if tool.get("module") or tool.get("entry") else tool.get("binary") or tool["package"])


def _binary(key: str, tool: dict, cache: str, plat: str) -> tuple[str, str, str]:
    """A release tool's folder in ``cache`` for ``plat``, the file in its archive, and the command once it's there."""
    folder = os.path.join(cache, f"{key}-{tool['version']}-{plat}")
    inside = str(tool.get("binary", "")).format(version=tool["version"])
    return folder, inside, os.path.join(folder, os.path.basename(inside) or key)


def npm_cache() -> str:
    """npm's own cache, where npx keeps a package it ran (npm_config_cache, else ~/.npm)."""
    return os.environ.get("npm_config_cache") or os.environ.get("NPM_CONFIG_CACHE") or os.path.expanduser("~/.npm")


_NPM_GLOBAL: list[str] = []


def npm_global() -> str:
    """npm's global node_modules (npm root -g), where npx takes a package installed there at the version asked for before
    its own cache: "" where there's no npm. Asked once."""
    if not _NPM_GLOBAL:
        root = ""
        if shutil.which("npm"):
            try:
                got = subprocess.run(["npm", "root", "-g"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
                root = got.stdout.strip() if got.returncode == 0 else ""
            except (OSError, subprocess.TimeoutExpired):
                root = ""
        _NPM_GLOBAL.append(root)
    return _NPM_GLOBAL[0]


def _npx_cached(tool: dict) -> list[str]:
    """Where npx keeps the package of a tool it ran (npm's cache: _npx/<hash>/node_modules), each folder there may be."""
    return glob.glob(os.path.join(npm_cache(), "_npx", "*", "node_modules", str(tool["package"])))


def _npx_kept(tool: dict, folders: list[str]) -> tuple[str, dict]:
    """The first of ``folders`` that holds the tool's package at its pin, and its package.json: ("", {}) where none does."""
    for folder in folders:
        try:
            with open(os.path.join(folder, "package.json"), encoding="utf-8") as fh:
                said = json.load(fh)
            if str(said.get("version")) == str(tool["version"]):
                return folder, said
        except (OSError, ValueError, AttributeError):
            continue
    return "", {}


def npx_direct(tool: dict) -> list[str]:
    """A tool npx runs, as Node's own command where its package is on this computer at its pin already — the script its
    package.json names as its command, run by node: what npx would start, without npx's own start before it (over half
    a second a run, on a Mac). Looked for where npx keeps it and in the global tree beside this node (found in the
    folders, npm never asked); [] where it isn't there or names no command of that name: npx's to run, as ever."""
    node = shutil.which("node")
    if not node:
        return []
    beside = os.path.join(os.path.dirname(os.path.dirname(node)), "lib", "node_modules", str(tool["package"]))
    folder, said = _npx_kept(tool, [*_npx_cached(tool), beside])
    named = said.get("bin")
    script = named if isinstance(named, str) else (named or {}).get(str(tool["package"]).rsplit("/", 1)[-1]) if isinstance(named, dict) else None
    path = os.path.join(folder, script) if folder and isinstance(script, str) else ""
    return [node, path] if path and os.path.isfile(path) else []


def fetched(key: str, tool: dict, cache: str | None = None) -> bool:
    """Whether tool ``key`` (its dev/tools.toml table) is on this computer at its pin already, so its next run neither
    fetches it nor asks the internet: pip's venv or a release's binary where _pip and _release put them (``cache``: the
    project's tools cache, CACHE when not given), npx's package where npx keeps it (npm's cache: _npx/<hash>/node_modules).
    A tool that isn't fetched (a toolchain's own, go vet) is always here, as far as this goes."""
    cache = cache or CACHE
    get = tool.get("get") or ""
    if get == "npx":
        return bool(_npx_kept(tool, [*_npx_cached(tool), *([os.path.join(g, str(tool["package"]))] if (g := npm_global()) else [])])[0])
    if get == "maven" and not tool.get("main"):   # (a plugin the build tool puts on: in its own cache at the pin)
        return _build_cached(tool)
    if get == "release":
        plat = platform()
        if plat not in tool.get("assets", {}):
            return False
        folder, _, exe = _binary(key, tool, cache, plat)
    elif get in ("pip", "npm", "gem", "maven"):   # (maven: a tool's classpath)
        folder, exe = {"pip": _venv, "npm": _npm_folder, "gem": _gem_folder, "maven": _jars_folder}[get](key, tool, cache)
    elif get == "luarocks":
        folder, _, exe = _rocks_folder(key, tool, cache)
    else:
        return True
    return os.path.exists(exe) or _arriving(folder, exe)


def _arriving(folder: str, exe: str) -> bool:
    """Whether a tool that's being fetched right now, by another run or another block of this one (_scratch's folder of
    its own beside ``folder``, made within the longest a fetch takes), is here once that fetch ends: waited on, then
    looked for again. A run's blocks start together, so a test that needs a tool may look for it while Code Validation is
    fetching it the first time: it waits, as a run's own checks wait on _one_fetch, instead of finding it missing.
    Nothing under way (or left behind by a fetch long gone): False at once."""
    longest = 2 * TIMEOUT   # (a fetch's two steps, each at most TIMEOUT: _pip's venv and its install)
    deadline = time.monotonic() + longest
    mine = re.compile(re.escape(os.path.basename(folder)) + r"\.[A-Za-z0-9_]{8}$")   # (tempfile.mkdtemp's: prefix, then 8)
    while not os.path.exists(exe):
        try:
            names = os.listdir(os.path.dirname(folder))
        except OSError:
            return False
        under_way = False
        for name in names:
            path = os.path.join(os.path.dirname(folder), name)
            with contextlib.suppress(OSError):
                under_way = under_way or (bool(mine.match(name)) and os.path.isdir(path) and time.time() - os.stat(path).st_mtime < longest)
        if not under_way or time.monotonic() > deadline:
            return False
        time.sleep(0.25)
    return True


def _pip(key: str, tool: dict) -> tuple[list[str] | None, str]:
    venv, exe = _venv(key, tool, CACHE)
    module, _, func = str(tool.get("entry") or "").partition(":")   # (a package with no python -m: its entry point called)
    run = [exe, "-m", tool["module"]] if tool.get("module") else [exe, "-c", f"import sys; from {module} import {func}; sys.exit({func}())"] if func else [exe]
    if os.path.exists(exe):
        return run, ""
    tmp = ""
    _fetching(tool)
    try:
        tmp = _scratch(venv)
        subprocess.run([sys.executable, "-m", "venv", tmp], check=True, capture_output=True, text=True, timeout=TIMEOUT)
        subprocess.run([os.path.join(tmp, "bin", "python"), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                        f"{tool['package']}=={tool['version']}", *(tool.get("with") or [])], check=True, capture_output=True, text=True, timeout=TIMEOUT)
        _whole(tmp, venv, exe)
    except subprocess.CalledProcessError as e:
        lines = (e.stderr or e.stdout or "").strip().splitlines()
        return None, f"{tool['name']} {tool['version']} couldn't be installed: {lines[-1] if lines else e}"
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, f"{tool['name']} {tool['version']} couldn't be installed: {e}"
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    return run, ""


def _failed(tool: dict, e: Exception) -> str:
    """Why an install of a tool's failed: its installer's last line."""
    lines = (getattr(e, "stderr", "") or getattr(e, "stdout", "") or "").strip().splitlines()
    return f"{tool['name']} {tool['version']} couldn't be installed: {lines[-1] if lines else e}"


def _gem_folder(key: str, tool: dict, cache: str) -> tuple[str, str]:
    """A gem tool's folder in ``cache`` (its own GEM_HOME) and its command there."""
    folder = os.path.join(cache, f"{key}-{tool['version']}")
    return folder, os.path.join(folder, "bin", tool.get("binary") or tool["package"])


RUBIES = ("/opt/homebrew/opt/ruby/bin", "/usr/local/opt/ruby/bin")   # (Homebrew's Ruby, kept off the PATH: brew install ruby)


def gem_command() -> str:
    """The gem a Ruby tool is installed with: Homebrew's Ruby where it's there, else the PATH's — but never macOS's own
    (/usr/bin: Ruby 2.6, too old for today's gems); "" when there's none of those."""
    for folder in RUBIES:
        if os.access(os.path.join(folder, "gem"), os.X_OK):
            return os.path.join(folder, "gem")
    found = shutil.which("gem") or ""
    return "" if not found or (sys.platform == "darwin" and os.path.realpath(found).startswith("/usr/bin/")) else found


def prerequisite(key: str) -> str:
    """The command tool ``key`` needs before it can be fetched or run that isn't on this computer ("" when there's none
    missing): node for npx and npm, ruby for a gem (a current one), luarocks (and the Lua a tool's pinned to: lua@5.4),
    Maven for one fetched from Maven Central (Gradle does too), java to run a JVM tool."""
    tool = tools().get(key) or {}
    get = tool.get("get") or ""
    if get in ("npx", "npm"):
        return "" if shutil.which(get) else "node"
    if get == "gem":
        return "" if gem_command() else "ruby"
    if get == "luarocks":
        if not shutil.which("luarocks"):
            return "luarocks"
        lua = str(tool.get("lua") or "")
        return f"lua@{lua}" if lua and not lua_command(lua) else ""
    if get == "maven":
        if not (shutil.which("mvn") or shutil.which("gradle")):
            return "mvn"
        return "java" if tool.get("main") and not shutil.which("java") else ""
    return ""


def fetch_tool(key: str) -> str:
    """Tool ``key`` put on this computer at its pin, as its first run would ("" when it's here, else why not), for
    callboard install-missing: one npx runs, into npm's cache; a build tool's plugin (JaCoCo), into Maven's own repository."""
    known = tools()
    tool = known.get(key)
    if tool is None:
        return f"{key} has no version in {rel(TOOLS)}: add its [{key}] (as callboard/tools.toml has it)"
    if fetched(key, tool):
        return ""
    if tool["get"] == "npx":
        if not shutil.which("npm"):
            return f"{tool['name']} needs npx (Node), which isn't installed"
        cmd = ["npm", "exec", "--ignore-scripts", "--yes", f"--package={tool['package']}@{tool['version']}", "--", "node", "-e", ""]   # (no install script runs: F-4-2026-003)
    elif tool["get"] == "maven" and not tool.get("main"):
        mvn = shutil.which("mvn")
        if not mvn:
            return f"{tool['name']} needs Maven to fetch it, and it isn't installed"
        resolver = tool.get("resolver") or next((t["resolver"] for t in known.values() if t.get("resolver")), "")
        cmd = [mvn, "-B", "-q", f"{resolver}:get", f"-Dartifact={tool['package']}:{tool['version']}"]
    elif tool["get"] == "npm":
        got, why = packages(key)
        return "" if got else why
    else:
        got, why = command(key)
        return "" if got else why
    _fetching(tool)
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        return _failed(tool, e)
    return "" if fetched(key, tool) else f"{tool['name']} {tool['version']} was fetched, but isn't where its checks look for it"


def _gem(key: str, tool: dict) -> tuple[list[str] | None, str]:
    """A Ruby tool (get = "gem"): installed by the project's own gem into a folder of its own, run with that folder as
    its gems' home (nothing goes into the Ruby's own)."""
    folder, exe = _gem_folder(key, tool, CACHE)
    run = ["env", f"GEM_HOME={folder}", f"GEM_PATH={folder}", exe]
    if os.path.exists(exe):
        return run, ""
    gem = gem_command()
    if not gem:
        return None, f"{tool['name']} needs gem (a current Ruby: macOS's own is too old), which isn't installed"
    tmp = ""
    _fetching(tool)
    try:
        tmp = _scratch(folder)
        subprocess.run([gem, "install", "--install-dir", tmp, "--bindir", os.path.join(tmp, "bin"), "--no-document", tool["package"], "-v", tool["version"]],
                       check=True, capture_output=True, text=True, timeout=TIMEOUT)
        _whole(tmp, folder, exe)
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        return None, _failed(tool, e)
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    return run, ""


def _rocks_folder(key: str, tool: dict, cache: str) -> tuple[str, str, str]:
    """A LuaRocks tool's tree in ``cache``, its command there, and the mark its whole install leaves (a tool pinned to a
    Lua, ``lua``: a tree of that Lua's, as its command names the Lua it runs on)."""
    lua = str(tool.get("lua") or "")
    folder = os.path.join(cache, f"{key}-{tool['version']}" + (f"-lua{lua}" if lua else ""))
    return folder, os.path.join(folder, "bin", tool.get("binary") or tool["package"]), os.path.join(folder, ".installed")


LUAS = ("/opt/homebrew/opt/lua@{v}/bin", "/usr/local/opt/lua@{v}/bin")   # (Homebrew's older Luas, kept off the PATH: brew install lua@5.4)


def lua_command(version: str) -> str:
    """A Lua of ``version`` (5.4) to run a tool pinned to it on: Homebrew's lua@<version>, else the PATH's lua<version>
    (Linux's lua5.4); "" when there's none. (Homebrew's luarocks runs on its newest Lua, which a tool may not run on yet.)"""
    for folder in LUAS:
        for name in (f"lua{version}", "lua"):
            if os.access(os.path.join(folder.format(v=version), name), os.X_OK):
                return os.path.join(folder.format(v=version), name)
    return shutil.which(f"lua{version}") or shutil.which(f"lua-{version}") or ""


def _rocks(key: str, tool: dict) -> tuple[list[str] | None, str]:
    """A Lua tool (get = "luarocks"): installed by luarocks into a tree of its own, in place (its commands name the tree
    they're in, so it can't be moved there whole: the mark says it's whole, and a tree without one is begun again). One
    pinned to a Lua (``lua``: luacheck's 5.4, as Lua 5.5 won't load it) is installed for that Lua, so its command runs on it."""
    folder, exe, mark = _rocks_folder(key, tool, CACHE)
    if os.path.exists(mark):
        return [exe], ""
    if not shutil.which("luarocks"):
        return None, f"{tool['name']} needs luarocks (Lua), which isn't installed"
    lua = str(tool.get("lua") or "")
    on = lua_command(lua) if lua else ""
    if lua and not on:
        return None, f"{tool['name']} needs Lua {lua}, which isn't installed (brew install lua@{lua})"
    _fetching(tool)
    shutil.rmtree(folder, ignore_errors=True)
    try:
        os.makedirs(folder)
        subprocess.run(["luarocks", *(["--lua-dir", os.path.dirname(os.path.dirname(on)), "--lua-version", lua] if lua else []),
                        "--tree", folder, "install", tool["package"], tool["version"]], check=True, capture_output=True, text=True, timeout=TIMEOUT)
        with open(mark, "w", encoding="utf-8") as fh:
            fh.write(tool["version"] + "\n")
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        shutil.rmtree(folder, ignore_errors=True)
        return None, _failed(tool, e)
    return [exe], ""


def _build_cached(tool: dict) -> bool:
    """Whether Maven's local repository or Gradle's cache has a plugin's artifact at its pin (``package``: group:artifact)."""
    group, _, artifact = str(tool.get("package") or "").partition(":")
    version = str(tool.get("version") or "")
    m2 = os.path.join(os.path.expanduser("~"), ".m2", "repository", *group.split("."), artifact, version)
    gradle = os.path.join(os.path.expanduser("~"), ".gradle", "caches", "modules-2", "files-2.1", group, artifact, version)
    return bool(group and artifact and version) and (os.path.isdir(m2) or os.path.isdir(gradle))


def _jars_folder(key: str, tool: dict, cache: str) -> tuple[str, str]:
    """A JVM tool's folder in ``cache`` and the classpath file in it (its jars, where the build tool keeps them)."""
    folder = os.path.join(cache, f"{key}-{tool['version']}")
    return folder, os.path.join(folder, "classpath.txt")


def _jars(key: str, tool: dict) -> tuple[list[str] | None, str]:
    """A JVM tool (get = "maven" with a ``main``): its jars at the pin (``package`` and each of ``with``, group:artifact)
    fetched from Maven Central by the project's own build tool — Maven (its ``resolver`` plugin, at its pin), else Gradle
    — and run by java with them as its classpath. A tool with no ``main`` is put on by the build tool itself (JaCoCo)."""
    if not tool.get("main"):
        return None, f"{tool['name']} is put on by the project's own build tool (Maven or Gradle), not run alone"
    if not shutil.which("java"):
        return None, f"{tool['name']} needs java, which isn't installed"
    folder, there = _jars_folder(key, tool, CACHE)
    try:
        with open(there, encoding="utf-8") as fh:
            cp = fh.read().strip()
        if cp and all(os.path.exists(p) for p in cp.split(os.pathsep)):
            return ["java", "-cp", cp, tool["main"]], ""
    except OSError:
        pass
    shutil.rmtree(folder, ignore_errors=True)   # (its jars gone from the build tool's cache: fetched again)
    coords = [f"{c}:{tool['version']}" for c in [tool["package"], *(tool.get("with") or [])]]
    mvn = shutil.which("mvn") or next((p for p in [os.path.join(ROOT, "mvnw")] if os.access(p, os.X_OK)), "")
    gradle = shutil.which("gradle") or next((p for p in [os.path.join(ROOT, "gradlew")] if os.access(p, os.X_OK)), "")
    if not (mvn or gradle):
        return None, f"{tool['name']} needs Maven or Gradle to fetch it, and neither is installed"
    tmp = ""
    _fetching(tool)
    try:
        tmp = _scratch(folder)
        out = os.path.join(tmp, "classpath.txt")
        if mvn:
            deps = "".join(f"<dependency><groupId>{g}</groupId><artifactId>{a}</artifactId><version>{v}</version></dependency>" for g, a, v in (c.split(":") for c in coords))
            with open(os.path.join(tmp, "pom.xml"), "w", encoding="utf-8") as fh:
                fh.write('<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion><groupId>callboard</groupId>'
                         f'<artifactId>{key}</artifactId><version>0</version><dependencies>{deps}</dependencies></project>\n')
            cmd = [mvn, "-B", "-q", "-f", os.path.join(tmp, "pom.xml"), f"{tool['resolver']}:build-classpath", f"-Dmdep.outputFile={out}"]
        else:
            with open(os.path.join(tmp, "settings.gradle"), "w", encoding="utf-8") as fh:
                fh.write(f"rootProject.name = 'callboard-{key}'\n")
            with open(os.path.join(tmp, "build.gradle"), "w", encoding="utf-8") as fh:
                fh.write("repositories { mavenCentral() }\nconfigurations { tool }\ndependencies {\n" + "".join(f"    tool '{c}'\n" for c in coords)
                         + "}\ntasks.register('classpath') { doLast { file('classpath.txt').text = configurations.tool.files.join(File.pathSeparator) } }\n")
            cmd = [gradle, "-q", "--no-daemon", "-p", tmp, "classpath"]
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL)
        with open(out, encoding="utf-8") as fh:
            cp = fh.read().strip()
        if not cp:
            raise OSError("the build tool said no jars")
        _whole(tmp, folder, there)
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        return None, _failed(tool, e)
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    return ["java", "-cp", cp, tool["main"]], ""


def _npm_folder(key: str, tool: dict, cache: str) -> tuple[str, str]:
    """An npm tool's folder in ``cache`` (its node_modules: the package and the ones it's installed with, ``with``) and the
    package's own package.json once it's there. A folder of its own for each version and set of packages beside it."""
    beside = sorted(f"{p}@{v}" for p, v in (tool.get("with") or {}).items())
    mark = "-" + hashlib.sha256(" ".join(beside).encode()).hexdigest()[:8] if beside else ""
    folder = os.path.join(cache, f"{key}-{tool['version']}{mark}")
    return folder, os.path.join(folder, "node_modules", *str(tool["package"]).split("/"), "package.json")


def _npm(key: str, tool: dict) -> tuple[str | None, str]:
    folder, there = _npm_folder(key, tool, CACHE)
    if os.path.exists(there):
        return folder, ""
    if not shutil.which("npm"):
        return None, f"{tool['name']} needs npm (Node), which isn't installed"
    tmp = ""
    _fetching(tool)
    try:
        tmp = _scratch(folder)
        with open(os.path.join(tmp, "package.json"), "w", encoding="utf-8") as fh:   # (a folder npm installs into, not above it)
            json.dump({"name": f"callboard-{key}", "private": True}, fh)
        subprocess.run(["npm", "install", "--prefix", tmp, "--ignore-scripts", "--no-audit", "--no-fund", "--save-exact", "--loglevel=error",
                        f"{tool['package']}@{tool['version']}", *(f"{p}@{v}" for p, v in sorted((tool.get("with") or {}).items()))],
                       check=True, capture_output=True, text=True, timeout=TIMEOUT * 2)
        _whole(tmp, folder, there)
    except subprocess.CalledProcessError as e:
        lines = (e.stderr or e.stdout or "").strip().splitlines()
        return None, f"{tool['name']} {tool['version']} couldn't be installed: {lines[-1] if lines else e}"
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, f"{tool['name']} {tool['version']} couldn't be installed: {e}"
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    return folder, ""


def packages(key: str) -> tuple[str | None, str]:
    """The folder whose node_modules has tool ``key`` (get = "npm": a package Node loads, with the ones it's used with) at
    its pin, installed the first time; or None and why not."""
    known = tools()
    if key not in known or known[key].get("get") != "npm":
        return None, f"{key} has no npm pin in {rel(TOOLS)}: add its [{key}] (as callboard/tools.toml has it)"
    with _one_fetch(key):
        return _npm(key, known[key])


def fetch(url: str) -> bytes:
    """The bytes at a release URL, fetched within the timeout."""
    import urllib.request  # (here, not as the module's read: only a tool to fetch asks for it, and every tool's start would pay for it)
    with urllib.request.urlopen(url, timeout=TIMEOUT) as r:   # (dev/tools.toml's own release URLs)
        return r.read()


def unpack(data: bytes, inside: str) -> bytes:
    """The file ``inside`` an archive (.tar.xz, .tar.gz, .zip), or the download itself when ``inside`` is empty."""
    if not inside:
        return data
    import tarfile  # (here, as fetch's: only a tool just fetched is unpacked)
    import zipfile
    try:
        if data[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                return z.read(inside)
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            got = t.extractfile(inside)
            if got is None:
                raise OSError(f"no {inside} in the archive")
            return got.read()
    except (tarfile.TarError, zipfile.BadZipFile) as e:   # (an archive that isn't one: said as any file that can't be read is)
        raise OSError(str(e)) from e


def asset_url(tool: dict, plat: str, version: str | None = None) -> str:
    """A tool's release download for a platform, at its pinned version unless ``version`` is given."""
    v = version or str(tool["version"])
    return tool["url"].format(version=v, asset=tool["assets"][plat])


def _release(key: str, tool: dict) -> tuple[list[str] | None, str]:
    plat = platform()
    if plat not in tool.get("assets", {}):
        return None, f"{tool['name']} has no release for {plat} in dev/tools.toml"
    folder, inside, exe = _binary(key, tool, CACHE, plat)
    if os.path.exists(exe):
        return [exe], ""
    tmp = ""
    _fetching(tool)
    try:
        data = fetch(asset_url(tool, plat))
        got = hashlib.sha256(data).hexdigest()
        want = tool.get("sha256", {}).get(plat, "")
        if got != want:
            return None, f"{tool['name']} {tool['version']}'s download for {plat} isn't the one dev/tools.toml names (sha256 {got[:12]}…)"
        tmp = _scratch(folder)
        path = os.path.join(tmp, os.path.basename(exe))
        with open(path, "wb") as fh:
            fh.write(unpack(data, inside))
        os.chmod(path, 0o700)   # (a command, its owner's: the cache is theirs)
        _whole(tmp, folder, exe)
    except (OSError, KeyError) as e:   # (an archive that won't unpack among them: unpack says it as an OSError)
        return None, f"{tool['name']} {tool['version']} couldn't be fetched: {e}"
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    return [exe], ""


def command(key: str, version: str = "", plugins: tuple[str, ...] = ()) -> tuple[list[str] | None, str]:
    """The command that runs tool ``key`` at its version (fetched or installed the first time), or None and why not; a
    toolchain's own (TOOLCHAIN) as the toolchain has it, or None where it isn't installed. A pip tool may be run at
    another ``version`` (the one a project pins for itself), and with ``plugins``: each one of its tools.toml table's
    [<key>.plugins], installed beside it at the version pinned there (never a package that isn't named there)."""
    if key in TOOLCHAIN:
        t = TOOLCHAIN[key]
        if not shutil.which(t["requires"]):
            return None, f"{t['name']} needs {t['requires']}, which isn't installed"
        return list(t["cmd"]), ""
    known = tools()
    if key not in known:
        return None, f"{key} has no version in {rel(TOOLS)}: add its [{key}] (as callboard/tools.toml has it)"
    tool = known[key]
    if version or plugins:
        if tool["get"] != "pip":
            return None, f"{tool['name']} is fetched at its own pin only"
        pins = tool.get("plugins") or {}
        if any(p not in pins for p in plugins):
            return None, f"{tool['name']}'s plugins {', '.join(p for p in plugins if p not in pins)} aren't pinned in {rel(TOOLS)}"
        if version and not re.fullmatch(r"[0-9][0-9A-Za-z.+!-]*", version):
            return None, f"{tool['name']} {version!r} isn't a version pip can install"
        tool = dict(tool, version=version or tool["version"], **({"with": [f"{p}=={pins[p]}" for p in sorted(plugins)]} if plugins else {}))
    if tool["get"] == "npm":
        return None, f"{tool['name']} is a package Node loads, not a command: checks.packages"
    if tool["get"] == "npx":
        if not shutil.which("npx"):
            return None, f"{tool['name']} needs npx (Node), which isn't installed"
        # (on this computer at its pin already: Node's own start of it, npx's start saved — npx_direct)
        # (else npx fetches it, no install script of it or what it brings run: --ignore-scripts, F-4-2026-003)
        return npx_direct(tool) or ["npx", "--ignore-scripts", "--yes", f"{tool['package']}@{tool['version']}"], ""
    with _one_fetch(key):   # (two checks wanting one tool: the second waits for the first's fetch, then finds it there)
        if tool["get"] == "pip":
            return _pip(key, tool)
        if tool["get"] == "gem":
            return _gem(key, tool)
        if tool["get"] == "luarocks":
            return _rocks(key, tool)
        if tool["get"] == "maven":
            return _jars(key, tool)
        return _release(key, tool)


TICK = 1.0          # how often a running tool's time is counted (seconds)
BUSY_MOST = 6       # the longest a busy computer stretches a tool's time to: this many times its timeout, on the clock


def share() -> float:
    """The part of a second a tool gets now: 1 on a computer with a core free for it, less as more is asked of its
    cores than they have (the last minute's load over the cores: 0.25 with four times as much running as it has cores)."""
    try:
        load = os.getloadavg()[0]
    except (AttributeError, OSError):   # (Windows: no load to read; every second counts)
        return 1.0
    return min(1.0, (os.cpu_count() or 1) / load) if load > 0 else 1.0


class Patient:
    """A tool's time, as the computer had it to give: each second on the clock counted as the part of it the tool could
    have had (``share``), so other work on the computer (a build, the tests, another app) stretches its timeout rather
    than ending a tool that was only kept waiting; a tool stuck on a quiet computer is ended at its timeout as ever, and
    on a busy one by ``BUSY_MOST`` times it."""

    def __init__(self, timeout: float) -> None:
        """Its timeout, in seconds of the time it had; the clock started."""
        self.timeout, self.used, self.start, self.last = timeout, 0.0, time.monotonic(), time.monotonic()

    def up(self) -> bool:
        """Whether its time is up: the time it had reaches its timeout, or the clock BUSY_MOST times it."""
        now = time.monotonic()
        self.used += (now - self.last) * share()
        self.last = now
        return self.used >= self.timeout or now - self.start >= self.timeout * BUSY_MOST

    def said(self) -> str:
        """Its timeout in words: the seconds it had, and the clock's where a busy computer made them longer. The clock
        is the one its time was last counted at (``up``), and it's said only where the computer's load stretched it: a
        count that came late with every second its own (a tick that overslept, the tool's ending) isn't a busy computer's."""
        clock = self.last - self.start
        return f"{self.timeout:g} seconds" + (f" ({clock:.0f} on the clock: the computer was busy)" if clock >= max(self.timeout, self.used) * 1.5 else "")


def patient_run(cmd: list[str], timeout: float, check: bool = False, capture_output: bool = False, **kw) -> subprocess.CompletedProcess:
    """subprocess.run, its ``timeout`` the time the computer had for it (``Patient``) rather than the clock's: past it,
    the tool is ended and subprocess.TimeoutExpired raised, its message the seconds it had (``Patient.said``)."""
    if capture_output:
        kw["stdout"] = kw["stderr"] = subprocess.PIPE
    data = kw.pop("input", None)
    if data is not None:
        kw["stdin"] = subprocess.PIPE
    watch = Patient(timeout)
    with subprocess.Popen(cmd, **kw) as proc:
        while True:
            try:
                out, err = proc.communicate(data, timeout=TICK)
                break
            except subprocess.TimeoutExpired:
                if watch.up():
                    proc.kill()
                    proc.communicate()
                    raise subprocess.TimeoutExpired(cmd, timeout, output=watch.said()) from None
    got = subprocess.CompletedProcess(cmd, proc.returncode, out, err)
    if check:
        got.check_returncode()
    return got


def no_answer(e: subprocess.TimeoutExpired) -> str:
    """A timeout said: within its seconds, and the clock's where the computer was busy."""
    return f"no answer within {e.output if isinstance(e.output, str) and e.output else f'{e.timeout:g} seconds'}"


def call(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    """subprocess.run for a check tool's command, its timeout the time the computer had for it (``patient_run``). A
    tool just fetched can be 'Text file busy' (ETXTBSY) for a moment: a subprocess another check's thread started while
    the download was being written holds the file open for writing until it execs its own program, and Linux won't run a
    file that's open for writing. That's waited out, not said as a failure."""
    run = (lambda: patient_run(cmd, **kw)) if kw.get("timeout") else (lambda: subprocess.run(cmd, **kw))
    for wait in (0.05, 0.1, 0.2, 0.4, 0.8, 1.6):
        try:
            return run()
        except OSError as e:
            if e.errno != errno.ETXTBSY:
                raise
            time.sleep(wait)
    return run()


# ---------------------------------------------------------------- what they find, said one way
SEVERITIES = ("error", "warning", "information")


@dataclass
class Finding:
    """One thing a check tool found: where, how bad, what it says, and the rule that said it."""
    tool: str          # who found it, as the result line names it ("Ruff")
    path: str          # the file, from the project's root
    line: int
    col: int
    severity: str      # error, warning or information
    message: str
    code: str = ""     # the tool's own name for the rule (F401, SC2034, reportArgumentType)
    fixable: bool = False   # the tool's --fix makes it
    level: str = ""    # what it's held as (callboard.toml: fail, warn, info, off); "" until run() sets it from its severity
    rule: str = ""     # the level rule of its integration that holds it, where ``level`` is that rule's (themekit's "edited"):
                       # named, every gate's light is that gate's level for the rule (``as_held``); "" a level that's the same at every gate


def rel(path: str) -> str:
    """A path from the project's root (as the tools are run there), however the tool said it."""
    r = os.path.relpath(path, ROOT) if os.path.isabs(path) else path
    return r if not r.startswith("..") else path


WORD_OF = {"fail": "error", "warn": "warning", "info": "information"}   # (a finding's word, from what it's held as)
ISSUE_OF = {"fail": "error", "warn": "warning", "info": "notice"}   # (and what it is among the board's issues: progress.LEVELS)


def said_of(f: Finding) -> str:
    """A finding as the board's issues say it: where, its message and its rule — its level is the issue's own."""
    code = f" ({f.tool} {f.code})" if f.code else f" ({f.tool})"
    where = f"{rel(f.path)}:{f.line}:{f.col} - " if f.path else ""
    return f"{where}{f.message}{code}{' [*]' if f.fixable else ''}"


def say(f: Finding) -> str:
    """A finding as its result line says it: where, its word for how bad, its message and its rule."""
    code = f" ({f.tool} {f.code})" if f.code else f" ({f.tool})"
    where = f"{rel(f.path)}:{f.line}:{f.col} - " if f.path else ""
    word = WORD_OF.get(f.level, f.severity) if f.level else f.severity   # (as the rules hold it: a preview's error is a warning)
    return f"  {where}{word}: {f.message}{code}{' [*]' if f.fixable else ''}"


def annotate(f: Finding) -> str:
    """The line GitHub reads as an annotation on the finding's line."""
    word = WORD_OF.get(f.level, f.severity) if f.level else f.severity
    kind = {"error": "error", "warning": "warning"}.get(word, "notice")
    msg = f.message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    title = f"{f.tool} {f.code}".strip()
    return f"::{kind} file={rel(f.path)},line={f.line},col={f.col},title={title}::{msg}"


@dataclass
class Outcome:
    """What one check tool's run came to: its findings, or why it couldn't say (``findings`` None)."""
    tool: str
    version: str
    findings: list[Finding] | None = None   # None: it couldn't say (``why``)
    why: str = ""
    facts: list[str] = field(default_factory=list)   # its part of the result line; empty: "N <tool> findings"
    # its part of the result line counted from its findings as each is held, and so as each is printed ("error:" for one
    # held as fail): "2 errors · 1 warning" — never its tool's own count by severity, which says "0 errors · 11 warnings"
    # over eleven lines that each say error when the rules fail a warning. ``facts`` follow it.
    by_level: bool = False
    fix: str = ""   # (guest mode's notice for a tool that couldn't run: how to fix it — ``unchecked``)
    # what it found as the code stands, before the rules and the change narrow it: {"errors": the findings it calls an
    # error, "findings": all of them} — what a measure is made from (callboard/measure.py); {} where it couldn't say
    counts: dict = field(default_factory=dict)
    # its findings as the tool found them, before the rules gave each its level and the change narrowed them: what every
    # gate's light is judged from (``as_held``)
    raw: list[Finding] = field(default_factory=list, repr=False)

    def said(self) -> list[str]:
        """Its part of the result line: what it found, by level where it counts them so, or that it didn't run."""
        if self.findings is None:
            return [f"{self.tool} didn't run"]
        if self.fix:
            return [f"{self.tool} not checked"]
        if self.by_level:
            def n(level: str) -> int:
                return sum(1 for f in self.findings or [] if f.level == level)
            return [counted(n("fail"), "error"), counted(n("warn"), "warning"), *([counted(n("info"), "information note")] if n("info") else []), *self.facts]
        return self.facts or [counted(len(self.findings), f"{self.tool} finding")]

    def level(self) -> str:
        """The worst level among what it found ("off" of nothing)."""
        return policy.worst([f.level for f in self.findings or [] if f.level])

    def bad(self) -> bool:
        """Whether what it found fails the check: a finding held as fail."""
        if self.findings is None:
            return False
        return self.level() == "fail"


@dataclass
class Check:
    """One check of a run: its name, what runs it, and the files it reads."""
    name: str
    run: Callable[[], Outcome]
    files: Callable[[], list[str]] | None = None   # what it reads (project_files): the bar counts them; None: the checks


def project_files(*patterns: str, under: tuple[str, ...] = ("",), skip: tuple[str, ...] = ()) -> list[str]:
    """The project's files (from its root) whose names match one of ``patterns`` (fnmatch: "*.py", "Dockerfile"), in the
    folders ``under`` ("" the whole project), none in ``skip``: what git keeps or would (not what it ignores — a file it
    ignores that was committed anyway included: made output such as Wardrobe's sample, which ignores itself, is never
    the project's code, kept by mistake or not), or, with no git, every file but .git, node_modules and __pycache__."""
    import fnmatch
    try:
        got = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "-co", "--exclude-standard"], capture_output=True, timeout=30)
        listed = [p for p in got.stdout.decode("utf-8", "replace").split("\0") if p] if got.returncode == 0 else None
        if listed:
            kept = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "-ci", "--exclude-standard"], capture_output=True, timeout=30)
            ignored = {p for p in kept.stdout.decode("utf-8", "replace").split("\0") if p} if kept.returncode == 0 else set()
            listed = [p for p in listed if p not in ignored]
    except (OSError, subprocess.TimeoutExpired):
        listed = None
    if listed is None:
        listed = []
        for dirpath, dirs, names in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__")]
            listed += [os.path.relpath(os.path.join(dirpath, n), ROOT).replace(os.sep, "/") for n in names]

    def within(path: str, folders: tuple[str, ...]) -> bool:
        return any(not f or path == f or path.startswith(f.rstrip("/") + "/") for f in folders)
    return sorted(p for p in listed if within(p, under) and not within(p, skip) and os.path.isfile(os.path.join(ROOT, p))
                  and any(fnmatch.fnmatch(os.path.basename(p), pat) for pat in patterns))


def levels(integration: str = "", rules: policy.Rules | None = None) -> policy.Rules | None:
    """The rules a tool's findings are held to: ``rules`` as given, else the integration's (CALLBOARD_INTEGRATION, what
    callboard names each block's command; ``integration`` when the tool knows its own), from the project's callboard.toml.
    None when there's no file (a tool run outside a project: every finding as its severity says)."""
    if rules is not None:
        return rules
    id_ = os.environ.get("CALLBOARD_INTEGRATION", "") or integration
    if not id_ or not policy.find_file():
        return None
    try:
        cfg = policy.Config(policy.find_file())
        if integration and id_ != integration and cfg.integration(id_)["kind"] != integration:
            # the block's integration is another tool's (this tool run from inside it, as the unit tests run the others):
            # its own rules, not the block's — the first integration of its kind, else the one named like it
            id_ = next((i["id"] for i in cfg.integrations(all_=True) if i["kind"] == integration), integration)
        return policy.rules(id_, cfg=cfg)
    except policy.ConfigError as e:
        raise SystemExit(f"callboard.toml: {e}") from None


def tool_rules(tool: str) -> policy.Rules | None:
    """The rules of the integration a check tool runs as (levels()), else, run by hand, of the first integration whose
    command runs it (``callboard tool <tool>``): what its options say either way. None outside a project."""
    rules = levels()
    if rules is not None or not policy.find_file():
        return rules
    try:
        cfg = policy.Config(policy.find_file())
        id_ = next((i["id"] for i in cfg.integrations(all_=True) if policy.runs_tool(i["cmd"], tool)), "")
        return policy.rules(id_, cfg=cfg) if id_ else None
    except policy.ConfigError as e:
        raise SystemExit(f"callboard.toml: {e}") from None


def ticked(rules: policy.Rules | None, option: str) -> bool:
    """Whether a tool's option is on in these rules (a toggle of the checks schema's): as the file sets it, else as the
    schema has it where nothing is set (no rules, or a schema of the project's own without the option: pyright and Ruff
    on, mypy off)."""
    if rules is None or option not in rules.schema.settings:
        s = SCHEMA.settings.get(option)
        return bool(s and policy.toggle_default(s))
    return rules.on(option)


def setting(rules: policy.Rules | None, name: str) -> str:
    """A tool's own text setting (one of the checks schema's that isn't a toggle: the folder DHTML's package.json is in),
    as the file says it: "" where it doesn't, or there are no rules (a tool run outside a project)."""
    if rules is None or name not in rules.schema.settings:
        return ""
    return rules.text(name)


def listed(rules: policy.Rules | None, name: str) -> list[str]:
    """A tool's own list setting (where DHTML's files are), as the file says it: [] where it doesn't, or with no rules."""
    if rules is None or name not in rules.schema.settings:
        return []
    return rules.items(name)


SEVERITY_RULE = {"error": "errors", "warning": "warnings", "information": "information"}


def held(f: Finding, rules: policy.Rules | None) -> str:
    """What a finding is held as: its own level when the tool set one (a rule's), else its severity's rule in the
    integration's config (the checks schema); with no config, as its severity says (error fail, warning warn, else info)."""
    if f.level:
        return f.level
    if rules is not None and rules.schema.kind == "checks":
        return rules.level(SEVERITY_RULE.get(f.severity, "information"))
    return {"error": "fail", "warning": "warn"}.get(f.severity, "info")


def changed_for(rules: policy.Rules | None, seen: dict[str, dict[str, set[int]]]) -> dict[str, set[int]] | None:
    """The lines a run by those rules is held to, per file, None when it's the whole code: a gate's diff mode (the lines
    changed since its base), or by hand with changed_only on (a push's diff). ``seen``: each base's, asked of git once."""
    if rules is None or rules.schema.kind != "checks":
        return None
    if rules.ctx.diff and rules.ctx.base:
        base = rules.ctx.base
    elif not rules.ctx.gate and "changed_only" in rules.schema.settings and rules.on("changed_only"):
        base = changed_base()   # (by hand, held to the change alone: as a push's diff)
    else:
        return None
    if base not in seen:
        seen[base] = policy.changed_lines(base, ROOT)
    return seen[base]


def untaken(here: policy.Rules, there: policy.Rules) -> set[str]:
    """The tools this run ran that that gate's settings tick off (its judgment leaves what they found out): every other
    setting the same, and no tool ticked on there that's off here. ValueError where they'd run another way — another
    setting, or a tool this run didn't run (nothing it found is known)."""
    a, b = here.settings(), there.settings()
    out: set[str] = set()
    for k in sorted(set(a) | set(b)):
        if a.get(k) == b.get(k):
            continue
        s = here.schema.settings.get(k)
        if s is None or s.kind != "toggle":
            raise ValueError("another gate's settings: its tools would run another way")
        if ticked(there, k) and not ticked(here, k):
            raise ValueError(f"another gate's settings: {k} is on there, and this run didn't run it")
        if not ticked(there, k):
            out.add(k)
    return out


def as_held(done: list[Outcome], rules: policy.Rules, seen: dict[str, dict[str, set[int]]]) -> int:
    """The exit code of what the checks found (``done``: each one's ``raw`` findings) as those rules hold it: each finding
    at its level there (its rule's where it names one, else ``held``), none held off, and in a mode that looks at the
    change alone only the ones on a changed line. What a run's own exit code is, and every other gate's light
    (callboard/policy.py's lights): the one judgment, with each gate's rules."""
    changed = changed_for(rules, seen)
    levels: list[str] = []
    for o in done:
        if o.findings is None:
            return policy.BROKEN
        for f in o.raw:
            level = rules.level(f.rule) if f.rule and f.rule in rules.schema.settings else held(f, rules)
            if level == "off" or (changed is not None and f.line != 0 and f.line not in changed.get(rel(f.path), set())):
                continue
            levels.append(level)
    return policy.exit_code(levels)


def unchecked(o: Outcome) -> Outcome:
    """Guest mode's notice for a check tool that couldn't run: the project hasn't asked for the tool (no callboard.toml,
    no callboard.local.toml), so not knowing that part of its status is said, with how to fix it (policy.fix_for) —
    information, never a failure."""
    fix = policy.fix_for(o.why)
    said = f"not checked: {o.why}, so this part of the project's status isn't known. To check it: {fix}"
    return Outcome(o.tool, o.version, [Finding(o.tool, "", 0, 0, "information", said, "not-checked", level="info")], why=o.why, fix=fix)


def changed_base() -> str:
    """What a change is against, run by hand with changed_only on: a push's base (the branch's upstream, else the
    default branch), as the gate's diff mode has it."""
    return policy.gate_base(ROOT, policy.Config(policy.find_file()), "push", "")


def run(checks: list[Check], bar: str = "main", stream=None, more: dict | None = None, rules: policy.Rules | None = None,
        notes: dict[str, str] | None = None, met: str = "", facts: list[str] | None = None,
        judge: Callable[[policy.Rules], int] | None = None, others: list[Outcome] | None = None, same_everywhere: bool = False,
        clean: tuple[str, str, Callable[[], str]] | None = None) -> int:
    """Every check at once; what each found, in their order, then the result line. The exit code: callboard/policy.py's, from
    the level each finding is held at (``held``: a level the tool set on it, else its severity's rule in the integration's
    config, ``rules`` or levels()) — 0 nothing, 1 a fail, 2 a check couldn't run, 3 only notes, 4 warnings; a finding held
    off isn't shown. ``notes``: the note the board shows beside the title per level ({"warn": "tests to add"}); else a
    count. ``more``: what the tool adds to its page's detail beyond the checks (callboard/coverage.py's files; its "kind"
    names the page). ``met``: each check is a requirement (callboard/release.py's, a language of callboard/i18n.py's), and once they're
    done the bar counts the ones met, in that unit ("requirements met"): a check that found nothing is met, one whose miss
    is held as fail counts failed, as warn a warning, as info neither (the bar's grey rest). ``facts``: the result line's
    facts, in place of each check's own (each requirement's own line is its finding). ``judge``: for a tool whose
    findings' levels come of its own reading of the rules (Coverage's bars), its verdict by other rules as an exit code —
    what each gate's light is judged with (callboard/policy.py's lights); without one, the lights are judged here, from
    each finding's severity or the rule it names. ``others``: what was run only for the other gates' lights (a rule this
    gate holds off that another holds): never shown, never part of this run's result — this gate's is as if it hadn't
    run. ``same_everywhere``: a finding without a rule has a level the tool gave it, the same at every gate (Ghostlight's
    own), so the other gates can be judged from it.
    ``clean``: the tool's name, the word for all its run reads as it began (``reads``: before its own steps, the
    plan it builds) and what gives that word again: a run in which every check ran and found nothing, with nothing it
    reads changed meanwhile, is kept (``keep_clean``) for the next to say again without running (``clean_before``).
    A gate whose settings differ only in tools ticked off there (a tool run here it doesn't run) is judged from what the
    others found, that tool's left out: one run says every gate that runs no more than it did."""
    stream = stream or sys.stdout
    others = list(others or [])
    for o in others:   # (as found: what every gate's light is judged from)
        o.raw = [replace(f) for f in o.findings or []]
    rules = levels(rules=rules)
    only = [k for k in os.environ.get("CALLBOARD_ONLY_TOOL", "").split(",") if k]   # (one tool's checks alone: a new pin's trial run, callboard/pins.py)
    if only:
        checks = [c for c in checks if tool_key(c.name) in only]
    held_up = settingcheck.context(rules)   # (the tools' saved settings, held up against each tool: said with what it found)
    from callboard import measure
    trying = bool(toolsettings.trial())   # (a trial run, measuring what the code meets with a setting: the whole code, every finding counted)
    measuring = measure.wanted(rules)
    seen: dict[str, dict[str, set[int]]] = {}
    # (diff mode, for the checks: the lines changed since the gate's base, per file; a trial run reads the whole code)
    changed = None if trying else changed_for(rules, seen)
    # what the bar counts: the files the checks read (each once), when every check says which; else the checks
    readers = _readers(checks) if feeding() else {}
    # (a tool run as a command, with several checks: its checks among the computer's workers, one pool with the tests'
    # and every other tool's — callboard/budget.py; a single check, or the code called from another program, as ever)
    places = budget.Places(len(checks)) if len(checks) > 1 and memo.command() else None
    progress = _bar(checks, readers, places, bar, stream)
    working: set[int] = set()   # (the checks in a place now)
    outcomes: list[Outcome | None] = [None] * len(checks)
    told = [False] * len(checks)   # (what a check found, said as it came: ``report``)
    lock = threading.Lock()
    # how far each check has got while it runs: the files it said it's done with (``seen``) and its share of its own
    # steps (``part``). The count is the files every check that reads them is done with; the bar is filled by the work
    # done — each check's share of the files it reads — so it moves as each tool reads, and as each ends, not only once
    # the slowest is done with every file
    marked: list[set[str]] = [set() for _ in checks]
    parts = [0.0] * len(checks)
    sent = [0.0]   # (when the bar was last sent for a mark: no more than a few times a second)
    own = [sum(1 for who in readers.values() if j in who) for j in range(len(checks))]   # (the files each reads)
    pairs = sum(own)

    def moved(label: str | None = None) -> None:
        """The bar as the checks stand (``lock`` held): the files done, and the work done; ``label`` a check that ended."""
        if progress is None:
            return
        # (the checks at work now, of them all: the row's "2/4 workers" — with a place among the computer's workers,
        # those in one; the rest wait for room, or are done)
        if places is not None:
            progress.busy, progress.has = len(working), min(places.asked, max(1, places.may))
        else:
            progress.busy, progress.has = sum(1 for o in outcomes if o is None), len(checks)
        if readers:
            def has(j: int, f: str) -> bool:
                return outcomes[j] is not None or f in marked[j]
            done = sum(1 for f, who in readers.items() if all(has(j, f) for j in who))
            work = 0.0
            for j, n in enumerate(own):   # (each check's share of its own files: all of them once it's ended)
                if outcomes[j] is not None:
                    work += n
                elif n:
                    work += n * max(parts[j], sum(1 for f in marked[j] if j in readers.get(f, ())) / n)
            progress.share = work / pairs if pairs else None
            progress.at(done, len(readers), progress.label if label is None else label)
        else:
            progress.share = (sum(1 for o in outcomes if o is not None) + sum(p for p, o in zip(parts, outcomes, strict=True) if o is None)) / len(checks) if checks else None
            if label is not None:
                progress.draw(label)
            else:
                progress.show(progress.label, ticking=progress.since is not None)

    def report(o: Outcome) -> bool:
        """What a check found, said as it ends — every finding, whatever its level, through the one way a finding is
        reported (progress.issue: on the board, above it at once under the section's title and with its level, once,
        and counted in its Issues at the end); never only what fails, and never once the slowest check is done. Returns whether it was
        said (False off the board: printed with the rest, at the end)."""
        if o.findings is None:   # (it couldn't run: an error, said as that)
            return issue("error", o.why.strip() or f"{o.tool} didn't run", stream=stream, log=_found(o))
        # (each one said first, every one of them: all() over a generator would stop saying them at the first one not said)
        said = [issue(ISSUE_OF.get(f.level, "notice"), said_of(f), stream=stream, log=say(f) + ("\n" + annotate(f) if ON_GITHUB else "")) for f in o.findings]
        return bool(said) and all(said)

    def judgeable(done: list[Outcome]) -> bool:
        """Whether every gate's light can be judged from what these checks found (the same test as at the end)."""
        return rules is not None and not trying and not only and (judge is not None or rules.schema.kind == "checks" or same_everywhere or
                                                                    all(f.rule or not f.level for o in [*done, *others] for f in o.raw))

    def by_gate(done: list[Outcome]) -> Callable[[policy.Rules], int]:
        """How another gate's rules hold what these checks found: the run's own judgment made again with them (with
        what ran for the other gates alone, ``others``), each tool that gate doesn't run left out."""
        def by(r: policy.Rules) -> int:
            if rules is None:   # (judgeable's test: only a run with rules of its own judges another gate's)
                raise ValueError("another gate's settings: this run has no rules of its own to judge them by")
            left_out = untaken(rules, r)
            if left_out and judge is not None:
                raise ValueError("another gate's settings: its tools would run another way")
            use = [o for o in [*done, *others] if tool_key(o.tool) not in left_out]
            return judge(r) if judge is not None else as_held(use, r, seen)
        return by

    def lit_early() -> None:
        """As each check ends (``lock`` held), every gate what the checks have found so far already settles lit now —
        a finding there a failure, a warning or a note, which the checks still running can only make worse
        (policy.lit's early). Not with a ``judge`` of the tool's own: its verdict is on the whole, not a part."""
        so_far = [o for o in outcomes if o is not None]
        if judge is None and rules is not None and judgeable(so_far) and any(o.findings for o in so_far):
            policy.lit(rules.id, by_gate(so_far), as_held(so_far, rules, seen), rules, stream, early=True)

    def one(i: int, c: Check):
        def mark(path: str | None, share: float | None) -> None:
            with lock:
                if path is not None:
                    marked[i].update({path, rel(path)})
                if share is not None:
                    parts[i] = max(parts[i], share)
                if time.time() - sent[0] >= 0.2:
                    sent[0] = time.time()
                    moved()
        _HERE.mark = mark
        got = _ran(c, held_up, rules, changed)
        with lock:
            outcomes[i] = got
            # what it found (or that it couldn't run), said now, not once the slowest is done: on the board, above it
            # as it comes, as the tests' failures are — its warnings and notes as its errors
            told[i] = report(got)
            lit_early()
            bad = sum(1 for o in outcomes if o and (o.bad() or o.findings is None))
            name = f"{c.name} {got.version}".strip()
            if progress:   # (a file is checked once every check that reads it is done with it)
                progress.bad = bad
                moved(name)

    def placed(i: int, c: Check) -> None:
        """A check run in a place of the computer's workers (budget.Places): at once where there's room for it, else
        once another check, here or in another run, is done."""
        if places is None:
            return one(i, c)
        with places:
            with lock:
                working.add(i)
                moved()
            try:
                return one(i, c)
            finally:
                with lock:   # (its place given back: no longer among those at work — the last to end leaves none)
                    working.discard(i)
                    moved()

    threads = [threading.Thread(target=placed, args=(i, c), name=c.name) for i, c in enumerate(checks)]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        if places is not None:
            places.close()
    done = [o for o in outcomes if o is not None]
    for i, o in enumerate(outcomes):
        if o is not None and not told[i]:
            stream.write(_found(o))
    # (no callboard.toml asks anything of the code: each tool's settings measured against it as it stands, and kept —
    # callboard/measure.py, the one way every check tool is measured)
    measured = _measured(checks, outcomes, rules, held_up.found or [], progress, stream) if measuring and rules is not None else {}
    if progress and met:   # (each requirement: met, or missed at its level)
        missed = [o.level() if o.findings else ("fail" if o.findings is None else "") for o in done]
        progress.unit = met
        # (the bar: every requirement looked at, so it ends full; the counts: those met, and those missed at each level —
        # one only noted in the grey count with what's skipped, neither passed nor failed)
        kept = sum(1 for lv in missed if not lv)
        progress.judged(missed, kept)
        # (its label says how many are met where one isn't — "112/113 web security checks held" — never "… checks held"
        # bare above a line naming one that isn't: the bar never says the opposite of the result line)
        progress.at(len(done), len(checks), met if kept == len(checks) else counted(kept, met, met, of=len(checks)))
    if progress:
        _BAR.remove(progress)
        progress.finished = (progress.label if met else "") or " · ".join(f"{o.tool} {o.version}".strip() for o in done)
        progress.clear()
    if clean is not None:   # (a whole clean run, kept for the next of the same; anything else: none kept)
        keep_clean(clean[0], clean[1] if clean[1] and len(done) == len(checks) and not others and clean[1] == clean[2]() else "", list(zip(checks, done, strict=False)))
    line = result(*(facts if facts is not None else [fact for o in done for fact in o.said()]))
    stream.write(line + "\n")
    stream.flush()
    said(line, stream)
    findings = [f for o in done for f in o.findings or []]
    rc = policy.exit_code([f.level for f in findings], broken=any(o.findings is None for o in done))
    worst = policy.worst([f.level for f in findings])
    note = _note(notes, worst, done, findings)
    if note:
        status(note, stream)
    # how every gate holds what was found here (the board's letters, the UI's dots): the run's own judgment made again
    # with each gate's rules. Only where that judgment is this code's whole (a checks integration's severities, or the
    # tool's own ``judge``), and the gate would have run the same tools (its settings the same); else that gate's isn't known
    gates: dict[str, str] = {}
    if rules is not None and judgeable(done):
        gates = policy.lit(rules.id, by_gate(done), rc, rules, stream)
    # (its page in the callboard UI: each tool, what it found, and the files the checks read)
    detail({"kind": "checks", "result": line, "files": sorted(readers), "level": worst, "rc": rc, "note": note, **({"gates": gates} if gates else {}),   # (every gate's light, where there are any to say)
            "context": _context(rules),
            "rules": rules.said() if rules is not None else [], "skipped": list(rules.skipped_rules) if rules is not None else [],
            "tools": [_tool_detail(checks[i], o, trying, measured) for i, o in enumerate(outcomes) if o is not None], **(more or {})})
    return rc


def _bar(checks: list[Check], readers: dict[str, set[int]], places: budget.Places | None, bar: str, stream) -> Progress | None:
    """run()'s bar, shown as its checks start (none off the board): the files the checks read, when every check says
    which; else the checks."""
    _READY.pop(bar, None)   # (its bar as it got ready: these checks carry on on it)
    if not feeding():
        return None
    progress = Progress(len(readers), unit="files checked", bar=bar, stream=stream) if readers else \
        Progress(len(checks), unit="checks done", bar=bar, stream=stream)
    # (its workers: its checks — with a place among the computer's workers, no more than one tool has (budget.each):
    # the row's "16 workers" for 52 small checks; those at work, of them, as they go — run()'s ``moved``)
    progress.workers = places.asked if places is not None else len(checks)
    progress.has = progress.workers
    progress.busy = 0 if places is not None else progress.workers   # (with places, none at work until one takes its place: the row's count once done is the most that were)
    progress.show(", ".join(c.name for c in checks), ticking=True)
    _BAR.append(progress)
    return progress


def _note(notes: dict[str, str] | None, worst: str, done: list[Outcome], findings: list[Finding]) -> str:
    """The note the board shows beside the title: the one ``notes`` gives the worst level, else a count of what's at
    it (or, in guest mode, of the tools not checked: what's missing here, not a finding)."""
    note = (notes or {}).get(worst, "")
    if not note and worst == "info" and any(o.fix for o in done) and all(o.fix for o in done if o.findings):
        note = counted(sum(1 for o in done if o.fix), "tool") + " not checked"
    if not note and worst in ("warn", "info"):
        note = counted(sum(1 for f in findings if f.level == worst), "warning" if worst == "warn" else "note")
    return note


def _tool_detail(c: Check, o: Outcome, trying: bool, measured: dict) -> dict:
    """A check as its page in the callboard UI shows it: the tool, what it found, and why it didn't run."""
    key = tool_key(c.name)
    return {"name": c.name, "tool": o.tool, "version": o.version, "ran": o.findings is not None and not o.fix, "why": o.why, "fix": o.fix,
            "facts": [f for f in o.said() if f.strip()],
            "failed": o.bad(), "level": o.level(), "findings": [{k: v for k, v in asdict(f).items() if k != "rule" or v} | ({"where": rel(f.path)} if f.path else {})
                                                                for f in o.findings or []],   # (the rule it names, where it names one; where: its path from the project's root)
            # (only where there's one to say, so every other run's detail is as its page has always read it: a trial run's
            # whole count — what callboard/measure.py reads —, and the tool's measure in the run that measured it)
            **({"counts": o.counts} if trying else {}), **({"measured": measured[key]} if key in measured else {})}


def _found(o: Outcome) -> str:
    """What a check found, as the log says it (each finding, and on GitHub its annotation), or why it couldn't run."""
    if o.findings is None:
        return f"  {o.why}\n"
    return "".join(say(f) + "\n" + (annotate(f) + "\n" if ON_GITHUB else "") for f in o.findings)


def _readers(checks: list[Check]) -> dict[str, set[int]]:
    """What the bar counts: each file the checks read, and which of them read it — when every check says which; else
    none (the bar counts the checks)."""
    read = [c.files() if c.files else None for c in checks]
    readers: dict[str, set[int]] = {}
    if read and all(r is not None for r in read):
        for i, r in enumerate(read):
            for f in r or []:
                readers.setdefault(f, set()).add(i)
    return readers


def _ran(c: Check, held_up, rules: policy.Rules | None, changed: dict[str, set[int]] | None) -> Outcome:
    """A check run, and what it found as the run holds it: a setting it doesn't take (``held_up``: the tools' saved
    settings) said as that setting and its fix, each finding held at its level (_hold)."""
    try:
        got = c.run()
    except Exception as e:   # noqa: BLE001 — one tool falling over is said as that, the others still report
        got = Outcome(c.name, "", None, f"{c.name} fell over: {e!r}")
    got = settingcheck.review(got, held_up)
    if got.findings is None and rules is not None and getattr(rules, "guest", False):
        got = unchecked(got)   # (guest mode: nothing of the project's asks for the tool — a notice, never a failure)
    if got.findings is not None:   # (each finding held at its level; one held off isn't a finding)
        _hold(got, rules, changed)
    return got


def _hold(got: Outcome, rules: policy.Rules | None, changed: dict[str, set[int]] | None) -> None:
    """A check's findings each held at its level (one held off isn't a finding), and in diff mode (``changed``: the
    lines changed, per file) only those on a line that changed: what the tool itself found counted first, and kept as
    found for every gate's light (``raw``)."""
    findings = got.findings or []
    # (what the tool itself found: not callboard's word on a saved setting, nor one it held off itself — kept for
    # another gate's light, never this gate's)
    own = [f for f in findings if f.code != "settings" and f.level != "off"]
    got.counts = {"errors": sum(1 for f in own if f.severity == "error"), "findings": len(own)}
    got.raw = [replace(f) for f in findings]   # (as found, before the rules: every gate's light is judged from these)
    for f in findings:
        f.level = held(f, rules)
    got.findings = [f for f in findings if f.level != "off"]
    if changed is not None:   # (diff mode: a finding on a line that didn't change isn't this change's)
        kept = [f for f in got.findings if f.line == 0 or f.line in changed.get(rel(f.path), set())]
        if len(kept) != len(got.findings):
            got.facts = [*got.facts, f"{len(got.findings) - len(kept)} outside the change"]
        got.findings = kept


def _measured(checks: list[Check], outcomes: list[Outcome | None], rules: policy.Rules, found: list, progress: Progress | None, stream) -> dict:
    """No callboard.toml asks anything of the code: each tool's settings measured against it as it stands, and kept
    (callboard/measure.py, the one way every check tool is measured) — each one said. {} where the tools aren't measured."""
    from callboard import measure
    runner = next((toolsettings.RUNNER[k] for k in (tool_key(c.name) for c in checks) if k in toolsettings.RUNNER), "")
    if runner not in measure.RUNNERS:
        return {}

    def measuring_now(name: str) -> None:
        if progress:
            progress.show(f"measuring what the code meets: {name}", ticking=True)
    ran = [(tool_key(c.name), o, list(c.files()) if c.files else []) for c, o in zip(checks, outcomes, strict=True) if o is not None]
    try:
        measured = measure.run(ROOT, runner, rules.id, ran, found, tell=measuring_now)
    except (OSError, ValueError):
        measured = {}
    for key, _, _ in ran:
        if key in measured:
            stream.write(f"  measured: {measure.said(measured[key])}\n")
    return measured


def _context(rules: policy.Rules | None) -> dict:
    """The context a run's page says it ran in: the run's own (policy.context), else, where no callboard.toml is found
    (rules given as they are, a project on the defaults), the one its rules were resolved for."""
    if rules is None:
        return {}
    try:
        return policy.context().__dict__
    except policy.ConfigError:
        return dict(rules.ctx.__dict__)


def repo_at() -> tuple[str, str] | None:
    """Where git knows the project's lines, for a check that asks git about them (dev/audit.py's blame): this folder when
    it's a checkout (its working tree, so uncommitted lines count as not committed yet), else the repository callboard copied
    it from, at the commit it copied (CALLBOARD_REPO, CALLBOARD_COMMIT); None: no history here."""
    try:
        got = subprocess.run(["git", "-C", ROOT, "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=10)
        if got.returncode == 0 and os.path.realpath(got.stdout.strip()) == os.path.realpath(ROOT):
            return ROOT, ""
    except (OSError, subprocess.TimeoutExpired):
        return None
    repo, commit = os.environ.get("CALLBOARD_REPO", ""), os.environ.get("CALLBOARD_COMMIT", "")
    return (repo, commit) if repo and commit else None


def streamed(cmd: list[str], timeout: float, bar: str = "", **kw) -> subprocess.CompletedProcess:
    """``call`` with its output captured, its errors read as they come: each progress record in them (``heard``; its
    steps on ``bar``) moves the bar while it runs; the rest kept, as ``call`` keeps them. subprocess.TimeoutExpired
    past ``timeout`` seconds."""
    def start() -> subprocess.Popen:   # (a tool just fetched can be busy a moment: ``call``'s waits)
        for wait in (0.05, 0.1, 0.2, 0.4, 0.8, 1.6):
            try:
                return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **kw)
            except OSError as e:
                if e.errno != errno.ETXTBSY:
                    raise
                time.sleep(wait)
        return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **kw)
    proc = start()
    out: list[str] = []
    reader = threading.Thread(target=lambda: out.append(proc.stdout.read() if proc.stdout else ""), daemon=True)
    reader.start()
    killed: list[bool] = []
    done = threading.Event()
    watch = Patient(timeout)

    def watching() -> None:   # (the time the computer had for it: ``Patient``)
        while not done.wait(TICK):
            if watch.up():
                killed.append(True)
                proc.kill()
                return
    threading.Thread(target=watching, daemon=True).start()
    err: list[str] = []
    try:
        for line in proc.stderr or ():
            if not heard(line, bar):
                err.append(line)
        reader.join()
        rc = proc.wait()
    finally:
        done.set()
        for pipe in (proc.stdout, proc.stderr):   # (its pipes closed with it: never left to the collector)
            if pipe is not None and not killed:
                pipe.close()
    if killed:
        raise subprocess.TimeoutExpired(cmd, timeout, output=watch.said())
    return subprocess.CompletedProcess(cmd, rc, "".join(out), "".join(err))


FRESH_VAR = "CALLBOARD_FRESH"   # (callboard --fresh: every tool run, whatever answer is kept — callboard/unittests.py's too)
READS_MOST = 20000   # the most files looked at to know a run would say the same: past it, the tool is simply run


def reads(said: list[object], files: list[str], seen: list[str] | None = None) -> str:
    """Everything a run of a tool reads, as one word (a SHA-256): two runs with the same word say the same. ``said``:
    what it's told (its command with its version in it, its settings, what of the environment it reads); ``files``:
    the files it reads, each by what's in it; ``seen``: files it might read (a script another sources), each by its size
    and when it was last written. Paths from the project's root, or whole. "" where that can't be known — a file of
    ``files`` that can't be read, more files than are worth it — and the tool is run."""
    import hashlib
    if len(files) + len(seen or []) > READS_MOST:
        return ""
    h = hashlib.sha256()

    def add(*words: object) -> None:
        for w in words:
            h.update(repr(w).encode("utf-8", "replace") + b"\0")
    add("said", *said)
    for f in files:
        try:
            with open(os.path.join(ROOT, f), "rb") as fh:
                add("file", f, hashlib.sha256(fh.read()).hexdigest())
        except OSError:
            return ""
    for f in seen or []:
        try:
            st = os.stat(os.path.join(ROOT, f))
            add("seen", f, st.st_size, st.st_mtime_ns)
        except OSError:
            add("seen", f, None)
    return h.hexdigest()


def answer_file(tool: str) -> str:
    """Where ``tool``'s last answer over this project is kept, with the word for what it read (``reads``): the
    project's cache, one file a tool and a project."""
    import hashlib
    return os.path.join(home.cache(ROOT), "answers", f"{tool}-{hashlib.sha256(os.path.realpath(ROOT).encode()).hexdigest()[:12]}.json")


def answered(tool: str, word: str, cmd: list[str]) -> subprocess.CompletedProcess | None:
    """``tool``'s last run here, where it read just what ``word`` says (``reads``): what it said then, as that run's
    own; None where there's none kept, or it read something else."""
    try:
        with open(answer_file(tool), encoding="utf-8") as fh:
            kept = json.load(fh)
    except (OSError, ValueError):
        return None
    if not (isinstance(kept, dict) and word and kept.get("inputs") == word and isinstance(kept.get("rc"), int) and isinstance(kept.get("stdout"), str)):
        return None
    return subprocess.CompletedProcess(cmd, kept["rc"], kept["stdout"], str(kept.get("stderr") or ""))


def answer_kept(tool: str, word: str, got: subprocess.CompletedProcess) -> None:
    """``tool``'s run kept as its answer for ``word``: written whole, or not at all."""
    where = answer_file(tool)
    try:
        os.makedirs(os.path.dirname(where), exist_ok=True)
        with open(f"{where}.{os.getpid()}.new", "w", encoding="utf-8") as fh:
            json.dump({"inputs": word, "rc": got.returncode, "stdout": got.stdout, "stderr": got.stderr or ""}, fh)
        os.replace(f"{where}.{os.getpid()}.new", where)
    except OSError:
        pass


def json_out(cmd: list[str], streaming: bool = False, kept: tuple[str, Callable[[], str]] | None = None, unless: str = "",
             **kw) -> tuple[object | None, subprocess.CompletedProcess]:
    """A tool's JSON output (its findings), or None when it didn't give any (``timeout``: a slow tool's own, in seconds).
    ``streaming``: its errors read as they come, its progress records moving the bar (``streamed``). ``kept``: the
    tool's name and what gives the word for all this run reads (``reads``; "" where that can't be known): where its
    last run here read the same, what that run said is said again, the tool not run; else it's run, and its answer kept
    for the next — only one it gave as JSON, and only where nothing it read changed while it ran (a fix, an edit); never
    one that says it couldn't run (an object with an ``error``), nor one that names ``unless`` (a folder of this run
    alone: the next run's is another). With FRESH_VAR set (callboard --fresh) the tool is run whatever is kept."""
    kw.setdefault("timeout", TIMEOUT)
    word = kept[1]() if kept else ""
    if kept and word and not os.environ.get(FRESH_VAR):
        got = answered(kept[0], word, cmd)
        if got is not None:
            try:
                return json.loads(got.stdout), got
            except ValueError:
                pass
    try:
        got = streamed(cmd, cwd=ROOT, **kw) if streaming else call(cmd, cwd=ROOT, capture_output=True, text=True, **kw)
    except subprocess.TimeoutExpired as e:
        return None, subprocess.CompletedProcess(cmd, 124, "", no_answer(e))
    try:
        said = json.loads(got.stdout)
    except ValueError:
        return None, got
    couldnt = isinstance(said, dict) and bool(said.get("error"))
    if kept and word and isinstance(got.stdout, str) and not couldnt and not (unless and unless in got.stdout) and word == kept[1]():
        answer_kept(kept[0], word, got)
    return said, got


CLEAN_DAYS = 1.0   # how long a tool's whole clean run stands for the same code, tools and settings (days): then it runs


def python_packages(root: str) -> list[object] | None:
    """The packages this Python runs a project's own code with, as far as a look tells: each folder of them on its
    path, with what's in it — a file by its size and when it was last written, an install by its own record (an
    install, an upgrade or a removal changes one).
    None where one is installed from a folder outside the project ``root`` (pip install -e, a .pth naming it): its
    code can change with nothing here to say so."""
    import site
    out: list[object] = []
    folders = [*site.getsitepackages(), site.getusersitepackages()]
    for folder in folders:
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for name in names:
            path = os.path.join(folder, name)
            try:
                st = os.stat(path)
            except OSError:
                continue
            if os.path.isdir(path):
                # (a package's folder: that it's there — when it was written changes as Python keeps what it compiled
                # of it; an install's own record, in its .dist-info, is what an install, an upgrade or a removal changes)
                try:
                    record = os.stat(os.path.join(path, "RECORD")) if name.endswith(".dist-info") else None
                except OSError:
                    record = None
                out.append((path, None, None) if record is None else (path, record.st_size, record.st_mtime_ns))
                continue
            out.append((path, st.st_size, st.st_mtime_ns))
            if not name.endswith(".pth"):
                continue
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    lines = [x.strip() for x in fh if x.strip() and not x.startswith(("#", "import ", "import\t"))]
            except OSError:
                return None
            for line in lines:
                named = os.path.realpath(os.path.join(folder, line))
                inside = any(named == r or named.startswith(r + os.sep) for r in (os.path.realpath(root), *(os.path.realpath(f) for f in folders)))
                if os.path.isdir(named) and not inside:
                    return None
    return out


def project_reads(said: list[object], seen: list[str] | None = None, packages: bool = False) -> str:
    """Everything a run over the whole project reads, as one word (``reads``): every file of the project git doesn't
    ignore, by what's in it (one that's a link, or gone, by that); callboard's own files where the project isn't
    callboard; ``said`` and ``seen`` as ``reads`` takes them; with ``packages``, this Python and its packages (a run
    of the project's own code). "" where that can't be known (no git, a package installed from another folder)."""
    try:
        got = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "-co", "--exclude-standard"], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    if got.returncode != 0:
        return ""
    names = sorted(n for n in got.stdout.decode("utf-8", "replace").split("\0") if n)
    files = [n for n in names if os.path.isfile(os.path.join(ROOT, n)) and not os.path.islink(os.path.join(ROOT, n))]
    plain = set(files)
    others = [(n, os.readlink(os.path.join(ROOT, n)) if os.path.islink(os.path.join(ROOT, n)) else os.path.lexists(os.path.join(ROOT, n))) for n in names if n not in plain]
    with_: list[object] | None = []
    if packages:
        with_ = python_packages(ROOT)
        if with_ is None:
            return ""
        with_ = [sys.version, os.path.realpath(sys.executable), *with_]
    own: list[str] = []
    install = os.path.dirname(home.LIB)
    if os.path.realpath(install) != os.path.realpath(ROOT):   # (callboard's own code does the run: a new install is another run)
        for folder in (home.LIB, os.path.join(install, "bin")):
            for dirpath, dirs, found_ in os.walk(folder):
                dirs[:] = sorted(d for d in dirs if d != "__pycache__")
                own += [os.path.join(dirpath, f) for f in sorted(found_)]
    return reads([os.path.realpath(ROOT), *said, others, with_], files, [*own, *(seen or [])])


@contextlib.contextmanager
def under_way(kept: str, word: str, wait: bool = True, waiting: Callable[[], None] | None = None, days: float = 1.0, shared: bool = False,
              bar: str = "", follow: Callable[[dict], None] | None = None) -> Generator[bool]:
    """A run's turn at the whole of what ``word`` says (the code and settings it reads), beside the answer it keeps in
    ``kept`` (a file of the project's cache): where another run is at the very same — two boards started on one
    folder, a gate beside a board — this one waits for it to end, holding none of the computer's workers meanwhile
    (``waiting``: called as the wait starts, to say so), and is told (True): what the other kept is then this one's to
    say again, the work done once for both. Its turn is its own until it ends, however it ends (a lock on a file
    beside ``kept``, let go with the process; the files of turns more than ``days`` old swept). ``wait`` False (a run
    told to run: --fresh): its turn taken where it's free, for the runs that start beside it, and none waited for.
    ``shared``: a turn others like it share — a run of some of a tool's tools waits for the whole run (whose answer
    is then its to say), never for another run of some of them: neither keeps the answer the other could say, so the
    one waiting would only have run after the other, its time both of theirs (a project's two tests of one check tool,
    each on a worker of its own). False: none was under way, or it can't be known here (no lock to take): the run runs.
    ``bar``: the run's bar (progress.Progress's name), shared beside the turn while it holds it (progress.share_bar); a run
    waiting its turn is given it as it changes (``follow``), to show the other's work as it goes."""
    try:
        import fcntl
    except ImportError:   # (no such lock on this system: each run runs its own)
        yield False
        return
    path = f"{kept}.{hashlib.sha256(word.encode()).hexdigest()[:16]}.running"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        for old in os.listdir(os.path.dirname(path)):   # (turns long over: their files swept)
            was = os.path.join(os.path.dirname(path), old)
            if old.endswith(".running") and was != path and time.time() - os.stat(was).st_mtime > days * 86400:
                os.remove(was)
        fh = open(path, "w", encoding="utf-8")   # noqa: SIM115 — held for the run's whole turn, closed below
    except OSError:
        yield False
        return
    waited = sharing = False
    kind = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
    try:
        try:
            fcntl.flock(fh, kind | fcntl.LOCK_NB)
        except OSError:
            if not wait:   # (told to run: its own run, beside the other)
                yield False
                return
            waited = True
            if waiting is not None:
                waiting()
            try:
                if follow is None:
                    fcntl.flock(fh, kind)
                else:   # (its turn looked for every FOLLOW_EVERY seconds, the other's bar given on meanwhile)
                    last = None
                    while not _locked(fh, kind):
                        rec = shared_bar(path + ".bar")
                        if rec is not None and rec != last:
                            follow(rec)
                            last = rec
                        time.sleep(FOLLOW_EVERY)
            except OSError:
                waited = False
        if bar and not waited:   # (its turn its own: its bar shared, for a run that waits behind it)
            with contextlib.suppress(OSError):   # (one a run left that ended without its turn's end: not this run's)
                os.remove(path + ".bar")
            share_bar(path + ".bar", bar)
            sharing = True
        yield waited
    finally:
        if sharing:
            share_bar("")
            with contextlib.suppress(OSError):
                os.remove(path + ".bar")
        fh.close()


FOLLOW_EVERY = 0.5   # how often a run following another's (under_way) looks for its turn, and the other's bar (seconds)


def _locked(fh, kind: int) -> bool:
    """Whether the lock on ``fh`` was taken now (without waiting for it)."""
    import fcntl
    try:
        fcntl.flock(fh, kind | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def clean_before(tool: str, word: str, now: float | None = None) -> dict | None:
    """``tool``'s last whole run here where every check ran and found nothing, kept for just what ``word`` says
    (``project_reads``) and no older than CLEAN_DAYS: {"at": when, "checks": each check as it was}; None — the tool
    runs — where there's none, with FRESH_VAR set (callboard --fresh), or with no word."""
    if not word or os.environ.get(FRESH_VAR):
        return None
    try:
        with open(answer_file(f"clean-{tool}"), encoding="utf-8") as fh:
            kept = json.load(fh)
    except (OSError, ValueError):
        return None
    now = time.time() if now is None else now
    ok = isinstance(kept, dict) and kept.get("inputs") == word and isinstance(kept.get("at"), (int, float)) and 0 <= now - kept["at"] <= CLEAN_DAYS * 86400 \
        and isinstance(kept.get("checks"), list) and kept["checks"] and all(isinstance(c, dict) and isinstance(c.get("name"), str) for c in kept["checks"])
    return kept if ok else None


def keep_clean(tool: str, word: str, ran: list[tuple[Check, Outcome]]) -> None:
    """``tool``'s whole run kept as clean for ``word`` — only where every check ran and found nothing at all, before
    any rule or change narrowed it; else (or with no word) what was kept is gone: the next run runs."""
    where = answer_file(f"clean-{tool}")
    if not word or not ran or any(o.findings is None or o.raw or o.findings or o.fix or o.why for _, o in ran):
        with contextlib.suppress(OSError):
            os.remove(where)
        return
    kept = {"inputs": word, "at": time.time(),
            "checks": [{"name": c.name, "tool": o.tool, "version": o.version, "facts": list(o.facts), "by_level": o.by_level} for c, o in ran]}
    try:
        os.makedirs(os.path.dirname(where), exist_ok=True)
        with open(f"{where}.{os.getpid()}.new", "w", encoding="utf-8") as fh:
            json.dump(kept, fh)
        os.replace(f"{where}.{os.getpid()}.new", where)
    except OSError:
        pass


def clean_also(tool: str, word: str, also: str, also_word: str, again: Callable[[], str]) -> None:
    """``tool``'s clean run just kept for ``word`` (``keep_clean``), kept under ``also`` for ``also_word`` as well — a
    second word for the same run, one that runs of a part of it have too (``again``: gives it again now; kept only
    where it's the same as the run began with). Where the run wasn't kept clean, what ``also`` held is gone."""
    where = answer_file(f"clean-{also}")
    try:
        with open(answer_file(f"clean-{tool}"), encoding="utf-8") as fh:
            kept = json.load(fh)
    except (OSError, ValueError):
        kept = None
    if not isinstance(kept, dict) or kept.get("inputs") != word or not word or not also_word or again() != also_word:
        with contextlib.suppress(OSError):
            os.remove(where)
        return
    try:
        with open(f"{where}.{os.getpid()}.new", "w", encoding="utf-8") as fh:
            json.dump(dict(kept, inputs=also_word), fh)
        os.replace(f"{where}.{os.getpid()}.new", where)
    except OSError:
        pass


def ago(seconds: float) -> str:
    """How long ago, as a result line says it: "40 s ago", "12 min ago", "3 h ago"."""
    return f"{seconds:.0f} s ago" if seconds < 90 else f"{seconds / 60:.0f} min ago" if seconds < 5400 else f"{seconds / 3600:.0f} h ago"


def clean_again(kept: dict, runs: str) -> list[Check]:
    """A kept clean run's checks (``clean_before``), each saying again what it said then — nothing found — and the
    last that the tool wasn't run again, since when, and the command that runs it (``runs``)."""
    out = []
    for c in kept["checks"]:
        got = Outcome(str(c.get("tool") or c["name"]), str(c.get("version") or ""), [], facts=[str(f) for f in c.get("facts") or []], by_level=bool(c.get("by_level")))
        out.append(Check(c["name"], lambda got=got: got))
    last = out[-1].run()
    note = f"not run again: nothing has changed since it passed {ago(time.time() - kept['at'])} ('{runs}' runs it)"
    last.facts = [*(last.facts or ([] if last.by_level else [counted(0, f"{last.tool} finding")])), note]
    return out


def last_line(got: subprocess.CompletedProcess) -> str:
    """The last line a command said (its errors first, else its output), or its exit code where it said nothing; where
    a line says its settings stopped it (settingcheck.told), that line: the reason, not the usage text after it."""
    text = (got.stderr or got.stdout or "").strip()
    lines = text.splitlines()
    return settingcheck.told(text) or (lines[-1] if lines else f"exit {got.returncode}")


def tool_key(name: str) -> str:
    """A check's tool id, from the name it's run as ("Ruff", "go vet", "Page checks"): as settingcheck names the tools
    with settings, else as the pins file names it. "" for a check that isn't one tool's (Standards)."""
    got = settingcheck.tool_of(name)
    if got:
        return got
    lower = name.strip().lower()
    got = next((k for k, t in TOOLCHAIN.items() if t["name"].lower() == lower), "")
    if got:   # (a toolchain's own: Clippy, php -l)
        return got
    try:
        pinned = tools()
    except (OSError, ValueError):
        return ""
    return next((k for k, t in pinned.items() if isinstance(t, dict) and (k == lower or str(t.get("name") or "").lower().split(" (")[0] == lower)), "")
