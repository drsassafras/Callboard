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

The exit code: 0 clean, 1 something found, 2 a tool couldn't run (not installed, no network for its download…).
"""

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
import tarfile
import tempfile
import threading
import time
import tomllib
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the code a check reads)
from callboard import policy, standards  # noqa: E402 — what each finding is held to (callboard.toml), and the PEPs the Python is held to (standards.toml)
from callboard.progress import Progress, counted, detail, feeding, result, said, status, tell  # noqa: E402 — the dev tools' bar and result line

# The checks (DHTML, Python Validation, Build Validation: callboard/typecheck.py, callboard/buildcheck.py…): what a finding of each
# severity is held as. Every check's tool follows this one schema; its rules are the integration's in callboard.toml.
SCHEMA = policy.Schema("checks", "Checks", {
    "errors": policy.Setting("level", "a finding the tool calls an error", label="A tool reports an error"),
    "warnings": policy.Setting("level", "a finding the tool calls a warning", label="A tool reports a warning"),
    "information": policy.Setting("level", "a finding the tool calls information (a note)", label="A tool reports a note"),
    # each tool's options, only where that tool runs: the checks it runs, each one a project may turn off (pyright and
    # Ruff, on unless the file says false) or tick on (mypy, off unless it says true)
    "pyright": policy.Setting("toggle", "pyright's type check: wrong types, missing attributes, bad calls (its settings: pyrightconfig.json)", tool="typecheck", on=True),
    "ruff": policy.Setting("toggle", "Ruff's lint: unused code, likely bugs, risky patterns, the import order (its settings: ruff.toml)", tool="typecheck", on=True),
    "mypy": policy.Setting("toggle", "mypy's type check too, a second type checker beside pyright (its settings: mypy.ini, or pyproject.toml's [tool.mypy])", tool="typecheck"),
    "govet": policy.Setting("toggle", "go vet's checks of the Go code: suspicious calls, bad format strings, unreachable code (it comes with Go)", tool="typecheck", lang="go"),
    # the linters a project may keep beside Ruff, each run as it is, with the project's own settings: on where it keeps
    # them (callboard/standards.py's found), so its conventions hold here as they do in its own runs
    "flake8": policy.Setting("toggle", "flake8's lint with the project's settings and plugins (on where it keeps them: .flake8, setup.cfg, tox.ini, a pre-commit hook)", tool="typecheck", found="flake8"),
    "pylint": policy.Setting("toggle", "pylint with the project's settings (on where it keeps them: .pylintrc, pyproject.toml's [tool.pylint], a pre-commit hook)", tool="typecheck", found="pylint"),
    "black": policy.Setting("toggle", "black's layout, checked, never written: a file it would change is a finding (on where the project keeps [tool.black] or its hook)", tool="typecheck", found="black"),
    "isort": policy.Setting("toggle", "isort's import order, checked, never written (on where the project keeps its settings or its hook)", tool="typecheck", found="isort"),
    "pydocstyle": policy.Setting("toggle", "pydocstyle's docstring checks with the project's settings (on where it keeps them)", tool="typecheck", found="pydocstyle"),
    "bandit": policy.Setting("toggle", "bandit's security checks with the project's settings (on where it keeps them: .bandit, pyproject.toml's [tool.bandit])", tool="typecheck", found="bandit"),
    # DHTML's (callboard/webcheck.py): each of its tools, run where the project has files for it, and where it looks
    "stylelint": policy.Setting("toggle", "Stylelint on the CSS: as written (its recommended checks, or the project's own stylelint settings) and as the oldest target browsers get it (no feature a target lacks)", tool="webcheck", on=True),
    "eslint": policy.Setting("toggle", "ESLint on the pages' scripts: its recommended checks (or the project's own eslint settings), and no feature a target browser lacks (eslint-plugin-compat)", tool="webcheck", on=True),
    "typescript": policy.Setting("toggle", "TypeScript's check of the scripts, where the project keeps a jsconfig.json or tsconfig.json for them", tool="webcheck", on=True),
    "htmlvalidate": policy.Setting("toggle", "html-validate on the pages: its standard checks (or the project's own htmlvalidate settings), and no element, attribute or input type a target browser lacks (MDN's data)", tool="webcheck", on=True),
    "axe": policy.Setting("toggle", "axe-core's accessibility check of each page, drawn in Chromium by Playwright (a browser of some 150 MB the first time; the pages: the project's plan, else each .html file)", tool="webcheck"),
    "pages": policy.Setting("toggle", "the page checks: each page used as a person would (what's clicked stays put, what's open stays open, nothing typed or selected is lost, a reload keeps your place, every setting has an info and a revert button). "
                            "In a project of yours, its own tests run them from a copy of the template (your MyStandards', else callboard's); elsewhere, they're run here on the pages", tool="webcheck"),
    "folders": policy.Setting("list", "the folders the web's files are in (their .css, .html and .js); not set: every .css and .html the project has, and the scripts beside them", tool="webcheck"),
    "package": policy.Setting("text", "the folder of the package.json the web checks read: their settings (browserslist, graceful, stylelint, eslint, htmlvalidate) and, where it names a tool, the project's own install of it; not set: the project's root, else dev", tool="webcheck"),
    "plan": policy.Setting("text", "a command of the project's that says what else to check, as JSON: files it makes (a page as the app draws it) and the pages the accessibility check draws", tool="webcheck"),
    # the standards (callboard/standards.toml): the PEPs the Python is held to, the recommended ones on
    **standards.settings(),
    # any check's: run by hand too, only what changed since the push gate's base is looked at (as a gate's diff mode)
    "changed_only": policy.Setting("toggle", "only the lines changed since the push gate's base (the branch's upstream, else the default branch) are held to the checks, by hand too: "
                                   "for working in someone else's code, whose own lines aren't yours to answer for (a gate holds its own: push and merge the change, release the whole)", label="Changed lines only"),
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
TOOLCHAIN = {"govet": {"name": "go vet", "requires": "go", "cmd": ["go", "vet"], "version": ["go", "env", "GOVERSION"],
                       "how": "comes with Go: the project's own Go runs it, at its version"}}


def tools() -> dict[str, dict]:
    """dev/tools.toml: each check tool by its key."""
    with open(TOOLS, "rb") as fh:
        return tomllib.load(fh)


def version(key: str) -> str:
    """The version of a check tool that runs here: its pin, or the toolchain's own ("" where it isn't installed)."""
    if key in TOOLCHAIN:   # (the toolchain's own version: what the project's Go says it is)
        if not shutil.which(TOOLCHAIN[key]["requires"]):
            return ""
        got = subprocess.run(TOOLCHAIN[key]["version"], cwd=ROOT, capture_output=True, text=True, timeout=60)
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


def _fetching(tool: dict) -> None:
    """A tool fetched (or installed) the first time, its run waiting on that: said on the bar, so a slow first run says why."""
    for bar in _BAR:
        bar.show(f"fetching {tool['name']} {tool['version']} (the first run only)", ticking=True)


def _venv(key: str, tool: dict, cache: str) -> tuple[str, str]:
    """A pip tool's venv in ``cache`` and the command in it. (A tool written in Python, ``module``: run as its venv's
    python -m, since the scripts pip writes name the folder the venv was built in, and it's moved into place whole once
    it's ready.) A venv of its own for each version and set of plugins (``with``: the packages installed beside it)."""
    venv = os.path.join(cache, f"{key}-{tool['version']}" + "".join(f"+{p}" for p in tool.get("with") or []))
    return venv, os.path.join(venv, "bin", "python" if tool.get("module") else tool.get("binary") or tool["package"])


def _binary(key: str, tool: dict, cache: str, plat: str) -> tuple[str, str, str]:
    """A release tool's folder in ``cache`` for ``plat``, the file in its archive, and the command once it's there."""
    folder = os.path.join(cache, f"{key}-{tool['version']}-{plat}")
    inside = str(tool.get("binary", "")).format(version=tool["version"])
    return folder, inside, os.path.join(folder, os.path.basename(inside) or key)


def npm_cache() -> str:
    """npm's own cache, where npx keeps a package it ran (npm_config_cache, else ~/.npm)."""
    return os.environ.get("npm_config_cache") or os.environ.get("NPM_CONFIG_CACHE") or os.path.expanduser("~/.npm")


def fetched(key: str, tool: dict, cache: str | None = None) -> bool:
    """Whether tool ``key`` (its dev/tools.toml table) is on this computer at its pin already, so its next run neither
    fetches it nor asks the internet: pip's venv or a release's binary where _pip and _release put them (``cache``: the
    project's tools cache, CACHE when not given), npx's package where npx keeps it (npm's cache: _npx/<hash>/node_modules).
    A tool that isn't fetched (a toolchain's own, go vet) is always here, as far as this goes."""
    cache = cache or CACHE
    get = tool.get("get") or ""
    if get == "npx":
        for path in glob.glob(os.path.join(npm_cache(), "_npx", "*", "node_modules", str(tool["package"]), "package.json")):
            try:
                with open(path, encoding="utf-8") as fh:
                    if str(json.load(fh).get("version")) == str(tool["version"]):
                        return True
            except (OSError, ValueError, AttributeError):
                continue
        return False
    if get == "pip":
        return os.path.exists(_venv(key, tool, cache)[1])
    if get == "npm":
        return os.path.exists(_npm_folder(key, tool, cache)[1])
    if get == "release":
        plat = platform()
        return plat in tool.get("assets", {}) and os.path.exists(_binary(key, tool, cache, plat)[2])
    return True


def _pip(key: str, tool: dict) -> tuple[list[str] | None, str]:
    venv, exe = _venv(key, tool, CACHE)
    run = [exe, "-m", tool["module"]] if tool.get("module") else [exe]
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
        subprocess.run(["npm", "install", "--prefix", tmp, "--no-audit", "--no-fund", "--save-exact", "--loglevel=error",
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
    with urllib.request.urlopen(url, timeout=TIMEOUT) as r:   # (dev/tools.toml's own release URLs)
        return r.read()


def unpack(data: bytes, inside: str) -> bytes:
    """The file ``inside`` an archive (.tar.xz, .tar.gz, .zip), or the download itself when ``inside`` is empty."""
    if not inside:
        return data
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return z.read(inside)
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        got = t.extractfile(inside)
        if got is None:
            raise OSError(f"no {inside} in the archive")
        return got.read()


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
    except (OSError, KeyError, tarfile.TarError, zipfile.BadZipFile) as e:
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
        return ["npx", "--yes", f"{tool['package']}@{tool['version']}"], ""
    with _one_fetch(key):   # (two checks wanting one tool: the second waits for the first's fetch, then finds it there)
        if tool["get"] == "pip":
            return _pip(key, tool)
        return _release(key, tool)


def call(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    """subprocess.run for a check tool's command. A tool just fetched can be 'Text file busy' (ETXTBSY) for a moment: a
    subprocess another check's thread started while the download was being written holds the file open for writing until
    it execs its own program, and Linux won't run a file that's open for writing. That's waited out, not said as a failure."""
    for wait in (0.05, 0.1, 0.2, 0.4, 0.8, 1.6):
        try:
            return subprocess.run(cmd, **kw)
        except OSError as e:
            if e.errno != errno.ETXTBSY:
                raise
            time.sleep(wait)
    return subprocess.run(cmd, **kw)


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


def rel(path: str) -> str:
    """A path from the project's root (as the tools are run there), however the tool said it."""
    r = os.path.relpath(path, ROOT) if os.path.isabs(path) else path
    return r if not r.startswith("..") else path


WORD_OF = {"fail": "error", "warn": "warning", "info": "information"}   # (a finding's word, from what it's held as)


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
    failed: bool | None = None   # (no longer read: what fails is each finding's level, callboard.toml's; kept for callers)
    # its part of the result line counted from its findings as each is held, and so as each is printed ("error:" for one
    # held as fail): "2 errors · 1 warning" — never its tool's own count by severity, which says "0 errors · 11 warnings"
    # over eleven lines that each say error when the rules fail a warning. ``facts`` follow it.
    by_level: bool = False

    def said(self) -> list[str]:
        """Its part of the result line: what it found, by level where it counts them so, or that it didn't run."""
        if self.findings is None:
            return [f"{self.tool} didn't run"]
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
    folders ``under`` ("" the whole project), none in ``skip``: what git keeps or would (not what it ignores), or, with
    no git, every file but .git, node_modules and __pycache__."""
    import fnmatch
    try:
        got = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "-co", "--exclude-standard"], capture_output=True, timeout=30)
        listed = [p for p in got.stdout.decode("utf-8", "replace").split("\0") if p] if got.returncode == 0 else None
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


def changed_base() -> str:
    """What a change is against, run by hand with changed_only on: the push gate's base (the branch's upstream, else the
    default branch), as the gate's diff mode has it."""
    return policy.gate_base(ROOT, policy.Config(policy.find_file()), "push", "")


def run(checks: list[Check], bar: str = "main", stream=None, more: dict | None = None, rules: policy.Rules | None = None,
        notes: dict[str, str] | None = None, met: str = "", facts: list[str] | None = None) -> int:
    """Every check at once; what each found, in their order, then the result line. The exit code: callboard/policy.py's, from
    the level each finding is held at (``held``: a level the tool set on it, else its severity's rule in the integration's
    config, ``rules`` or levels()) — 0 nothing, 1 a fail, 2 a check couldn't run, 3 only notes, 4 warnings; a finding held
    off isn't shown. ``notes``: the note the board shows beside the title per level ({"warn": "tests to add"}); else a
    count. ``more``: what the tool adds to its page's detail beyond the checks (callboard/coverage.py's files; its "kind"
    names the page). ``met``: each check is a requirement (dev/release.py's, a language of dev/i18n.py's), and once they're
    done the bar counts the ones met, in that unit ("requirements met"): a check that found nothing is met, one whose miss
    is held as fail counts failed, as warn a warning, as info neither (the bar's grey rest). ``facts``: the result line's
    facts, in place of each check's own (each requirement's own line is its finding)."""
    stream = stream or sys.stdout
    rules = levels(rules=rules)
    changed = None   # (diff mode, for the checks: the lines changed since the gate's base, per file)
    if rules is not None and rules.ctx.diff and rules.ctx.base and rules.schema.kind == "checks":
        changed = policy.changed_lines(rules.ctx.base, ROOT)
    elif rules is not None and rules.schema.kind == "checks" and not rules.ctx.gate and "changed_only" in rules.schema.settings and rules.on("changed_only"):
        changed = policy.changed_lines(changed_base(), ROOT)   # (by hand, held to the change alone: as the push gate's diff)
    # what the bar counts: the files the checks read (each once), when every check says which; else the checks
    read = [c.files() if c.files else None for c in checks] if feeding() else []
    readers: dict[str, set[int]] = {}
    if read and all(r is not None for r in read):
        for i, r in enumerate(read):
            for f in r or []:
                readers.setdefault(f, set()).add(i)
    progress = None
    if feeding():
        progress = Progress(len(readers), unit="files checked", bar=bar, stream=stream) if readers else \
            Progress(len(checks), unit="checks done", bar=bar, stream=stream)
        progress.workers = len(checks)
        progress.show(", ".join(c.name for c in checks), ticking=True)
        _BAR.append(progress)
    outcomes: list[Outcome | None] = [None] * len(checks)
    told = [False] * len(checks)   # (what a check found, told as it came: progress.tell)
    lock = threading.Lock()

    def found(o: Outcome) -> str:
        if o.findings is None:
            return f"  {o.why}\n"
        return "".join(say(f) + "\n" + (annotate(f) + "\n" if ON_GITHUB else "") for f in o.findings)

    def one(i: int, c: Check):
        try:
            got = c.run()
        except Exception as e:   # noqa: BLE001 — one tool falling over is said as that, the others still report
            got = Outcome(c.name, "", None, f"{c.name} fell over: {e!r}")
        if got.findings is not None:   # (each finding held at its level; one held off isn't a finding)
            for f in got.findings:
                f.level = held(f, rules)
            got.findings = [f for f in got.findings if f.level != "off"]
            if changed is not None:   # (diff mode: a finding on a line that didn't change isn't this change's)
                kept = [f for f in got.findings if f.line == 0 or f.line in changed.get(rel(f.path), set())]
                if len(kept) != len(got.findings):
                    got.facts = [*got.facts, f"{len(got.findings) - len(kept)} outside the change"]
                got.findings = kept
        with lock:
            outcomes[i] = got
            # a check that failed (or couldn't run) says what it found now, not once the slowest is done: on the board,
            # above it as it comes, as the tests' failures are
            if got.bad() or got.findings is None:
                told[i] = tell(found(got), stream)
            bad = sum(1 for o in outcomes if o and (o.bad() or o.findings is None))
            name = f"{c.name} {got.version}".strip()
            if progress and readers:   # (a file is checked once every check that reads it is done)
                done = sum(1 for who in readers.values() if all(outcomes[j] is not None for j in who))
                progress.bad = bad
                progress.at(done, len(readers), name)
            elif progress:
                progress.draw(name, bad=bad)

    threads = [threading.Thread(target=one, args=(i, c), name=c.name) for i, c in enumerate(checks)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    done = [o for o in outcomes if o is not None]
    for i, o in enumerate(outcomes):
        if o is not None and not told[i]:
            stream.write(found(o))
    if progress and met:   # (each requirement: met, or missed at its level)
        missed = [o.level() if o.findings else ("fail" if o.findings is None else "") for o in done]
        progress.warned = sum(1 for lv in missed if lv == "warn")
        progress.bad = sum(1 for lv in missed if lv == "fail")
        progress.unit = met
        progress.at(sum(1 for lv in missed if not lv) + progress.bad, len(checks), met)
    if progress:
        _BAR.remove(progress)
        progress.finished = met or " · ".join(f"{o.tool} {o.version}".strip() for o in done)
        progress.clear()
    line = result(*(facts if facts is not None else [fact for o in done for fact in o.said()]))
    stream.write(line + "\n")
    stream.flush()
    said(line, stream)
    findings = [f for o in done for f in o.findings or []]
    rc = policy.exit_code([f.level for f in findings], broken=any(o.findings is None for o in done))
    worst = policy.worst([f.level for f in findings])
    note = (notes or {}).get(worst, "")
    if not note and worst in ("warn", "info"):
        note = counted(sum(1 for f in findings if f.level == worst), "warning" if worst == "warn" else "note")
    if note:
        status(note, stream)
    # (its page in the callboard UI: each tool, what it found, and the files the checks read)
    detail({"kind": "checks", "result": line, "files": sorted(readers), "level": worst, "rc": rc, "note": note,
            "context": _context(rules),
            "rules": rules.said() if rules is not None else [], "skipped": list(rules.skipped_rules) if rules is not None else [],
            "tools": [
        {"name": checks[i].name, "tool": o.tool, "version": o.version, "ran": o.findings is not None, "why": o.why, "facts": [f for f in o.said() if f.strip()],
         "failed": o.bad(), "level": o.level(), "findings": [asdict(f) for f in o.findings or []]}
        for i, o in enumerate(outcomes) if o is not None], **(more or {})})
    return rc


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


def json_out(cmd: list[str], **kw) -> tuple[object | None, subprocess.CompletedProcess]:
    """A tool's JSON output (its findings), or None when it didn't give any (``timeout``: a slow tool's own, in seconds)."""
    kw.setdefault("timeout", TIMEOUT)
    try:
        got = call(cmd, cwd=ROOT, capture_output=True, text=True, **kw)
    except subprocess.TimeoutExpired:
        return None, subprocess.CompletedProcess(cmd, 124, "", f"no answer within {kw['timeout']} seconds")
    try:
        return json.loads(got.stdout), got
    except ValueError:
        return None, got


def last_line(got: subprocess.CompletedProcess) -> str:
    """The last line a command said (its errors first, else its output), or its exit code where it said nothing."""
    lines = (got.stderr or got.stdout or "").strip().splitlines()
    return lines[-1] if lines else f"exit {got.returncode}"
