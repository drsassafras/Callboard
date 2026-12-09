#!/usr/bin/env python3
"""Test coverage, held by how settled the code is (callboard's Coverage block): nothing to install (sys.monitoring).

    callboard tool coverage              # run the suite (saving_cmd: callboard tool unittests, or tests/run.py --coverage), then the table and the checks
    callboard tool coverage --missing    # the table with the lines that never ran
    callboard tool coverage --callboard     # the checks, from the coverage the last run of the tests saved
    callboard tool coverage --callboard     # (as callboard runs it: CALLBOARD_RULES, the gate whose rules, the bars among them)

What counts: every line of the package that holds code — not a docstring, nor a ``def`` or ``class`` line (they run on
import, whatever the tests do), nor the ``if __name__ == "__main__":`` tail a test imports rather than runs. Nothing is
left out beyond that: a line no test can reach is a test to write, or the maintainer's say. A line counts as run whether
the tests run it themselves or a Python program they start does (a tool tested as a program of its own, the board, a
worker: callboard/children/sitecustomize.py counts in each, while the tracer here counts).

git says how long each line has stood (``git blame``), so nobody marks code fresh or settled:

  - fresh: not committed, or changed in the last fresh_days days — while it's moving, one test at its seam is enough:
    each function (or server route) with a fresh line has to be reached by a test; no line target;
  - settled: unchanged for fresh_days days or more — settled % of its lines run by the tests, the lines that don't listed
    by file when it's under;
  - the bars (a release's, as callboard.toml sets them at its gate): every_line % of every line, each file at each_file % or more;
    in diff mode, changed % of the lines changed since the gate's base. Each bar is a number with what missing it is — a
    failure's, a warning's, or both ({fail = 90, warn = 95}).

The suite's run saves what it reached (in the project's cache, coverage.json): callboard tool unittests saves it whenever
callboard.toml has a Coverage block (``measured``), a runner of the project's own with --coverage (tests/run.py --coverage,
every worker's). So the checks don't run it again; the coverage of other code (a change since) isn't used. Through callboard/checks.py, as every check says it: what's missing one line each (file:line -
warning: …), then the result line. The exit code is callboard/policy.py's: 0 every rule met, 4 something to add (callboard's block
orange), 1 a rule held as fail not met (red), 3 only notes, 2 no coverage saved for this code.
"""

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the code a check reads)
from callboard import checks, policy, unedited  # noqa: E402 — the check tools' shared code, the rules (callboard.toml), the unedited code's shares
from callboard.checks import Check, Finding, Outcome  # noqa: E402

# The code measured: the project's package, the folder callboard.toml's [config] package names ("src" when it doesn't say).
# (a run of the tests is told it, as they run with none of callboard's settings: callboard/unittests.py)
PKG_NAME = os.environ.pop("CALLBOARD_COVERAGE_PACKAGE", "") or home.setting("package", ROOT) or "src"
PKG = os.path.join(ROOT, PKG_NAME)
SAVED = os.path.join(home.cache(ROOT), "coverage.json")
# Each other language's coverage, as its run of the tests saved it (callboard/unittests.py, through callboard/covreport.py's
# readers: one shape whatever wrote it), {lang} its id.
SAVED_LANG = os.path.join(home.cache(ROOT), "coverage-{lang}.json")
READERS = ("python", "go", "node", "jvm", "dotnet", "ruby", "php", "rust", "swift", "c", "perl", "lua", "shell")   # (callboard/languages.toml's, every one)
UNEDITED = unedited.path(ROOT)   # (the code before any edit: its shares, by commit — callboard/unedited.py)
DAY = 24 * 3600
# The rules (callboard.toml's [coverage], read through callboard/policy.py: nothing here decides a number or a level).
SCHEMA = policy.Schema("coverage", "Coverage", {
    "fresh_days": policy.Setting("window", "a line changed within this many days (or not committed) is fresh", unit="days"),
    "fresh": policy.Setting("level", "a fresh function or route no test reaches", label="Coverage misses new code"),
    "settled": policy.Setting("threshold", "the share of the settled lines the tests must run", unit="%", label="Coverage of settled lines"),
    "every_line": policy.Setting("threshold", "the share of every line the tests must run", full_only=True, unit="%", label="Coverage of every line"),
    "each_file": policy.Setting("threshold", "the share of each file's lines the tests must run", full_only=True, unit="%", label="Coverage of each file"),
    "changed": policy.Setting("threshold", "the share of the changed lines the tests must run (diff mode)", unit="%", label="Coverage of changed lines"),
    "unedited_every_line": policy.Setting("level", "edited code whose tests run a smaller share of every line than the unedited code's did",
                                          label="Coverage as found: every line"),
    "unedited_each_file": policy.Setting("level", "a file whose tests run a smaller share of it than they did before the edits (a new file: than the unedited code's lowest)",
                                         label="Coverage as found: each file"),
    "not_measured": policy.Setting("level", "the tests saved no coverage (not run yet, or a runner of the project's own run without --coverage)", label="Coverage wasn't measured"),
}, "What of the code the tests reach, from the coverage the last test run saved.")
TOOL = sys.monitoring.COVERAGE_ID
# The Python programs the tests start count too (a tool run as a program of its own, as most of callboard's are tested):
# while a Tracer counts, CHILDREN tells each one where to leave what it ran, read by the sitecustomize in CHILDREN_PATH,
# put first on PYTHONPATH. (Not a CALLBOARD_ name: tests start their tools with none of callboard's own settings, and
# this one has to reach them all the same.)
CHILDREN = "CB_COVERAGE_CHILDREN"
CHILDREN_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "children")


# ---------------------------------------------------------------- what's code
def _body_start(node) -> int:
    return node.body[0].lineno if node.body else node.end_lineno + 1


def code_lines(path: str) -> set[int]:
    """Every line that holds code (from the compiled file), but docstrings, ``def``/``class`` lines (to the first line of
    the body: a signature over several lines, its decorators) and the run-as-a-script tail."""
    with open(path, encoding="utf-8") as fh:
        source = fh.read()
    lines: set[int] = set()
    todo = [compile(source, path, "exec")]
    while todo:
        code = todo.pop()
        lines.update(line for _, _, line in code.co_lines() if line)
        todo.extend(c for c in code.co_consts if hasattr(c, "co_lines"))
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            lines -= set(range(first, _body_start(node)))
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            doc = node.body[0]
            if isinstance(doc, ast.Expr) and isinstance(doc.value, ast.Constant) and isinstance(doc.value.value, str):
                lines -= set(range(doc.lineno, (doc.end_lineno or doc.lineno) + 1))
        if (isinstance(node, ast.If) and isinstance(node.test, ast.Compare) and isinstance(node.test.left, ast.Name)
                and node.test.left.id == "__name__" and node.col_offset == 0):
            lines -= set(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    return lines


@dataclass
class Unit:
    """A function, or a route of the server (an ``if path == "/…"`` branch): what a fresh line needs a test to reach."""
    kind: str        # function, route
    name: str
    line: int
    lines: set[int]  # its own code lines (not those of a function inside it)


def _route(test) -> str:
    """The path an ``if`` picks, when it's a route: ``path == "/x"``, ``path in ("/x", …)``, ``path.startswith("/x")``."""
    if isinstance(test, ast.Compare) and isinstance(test.left, ast.Name) and test.left.id == "path" and test.comparators:
        c = test.comparators[0]
        if isinstance(c, ast.Constant) and isinstance(c.value, str):
            return c.value
        if isinstance(c, (ast.Tuple, ast.List, ast.Set)) and c.elts and isinstance(c.elts[0], ast.Constant):
            return str(c.elts[0].value)
    if (isinstance(test, ast.Call) and isinstance(test.func, ast.Attribute) and test.func.attr == "startswith"
            and isinstance(test.func.value, ast.Name) and test.func.value.id == "path" and test.args
            and isinstance(test.args[0], ast.Constant)):
        return f"{test.args[0].value}…"
    return ""


def units(path: str, code: set[int]) -> list[Unit]:
    """The units of a file the tests should reach (its functions, and the routes a handler serves), each with its lines
    of code (``code``: the file's)."""
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    out: list[Unit] = []

    def span(node) -> set[int]:
        return set(range(node.lineno, (node.end_lineno or node.lineno) + 1))

    def visit(node, owner: str):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = f"{owner}.{child.name}" if owner else child.name
                inner = set().union(*(span(n) for n in ast.walk(child) if n is not child
                                      and isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda))))
                out.append(Unit("function", name, child.lineno, (span(child) - inner) & code))
                visit(child, name)
            elif isinstance(child, ast.ClassDef):
                visit(child, f"{owner}.{child.name}" if owner else child.name)
            else:
                if isinstance(child, ast.If) and (route := _route(child.test)):
                    out.append(Unit("route", route, child.lineno, set().union(*(span(n) for n in child.body)) & code))
                visit(child, owner)
    visit(tree, "")
    return out


# ---------------------------------------------------------------- what the tests ran
class Tracer:
    """Every line of the package that runs, in every thread (the app does much in background threads): each line seen once,
    then no longer watched (sys.monitoring's DISABLE), so the tests run at nearly their own speed."""

    def __init__(self, tool: int = TOOL, children: bool = True):
        """A tracer that counts the package's lines as they run, on sys.monitoring's ``tool`` id; ``children``: in the
        Python programs started while it counts as well (a tool a test runs as a program of its own)."""
        self.hit: dict[str, set[int]] = {}
        self.lock = threading.Lock()
        self.tool = tool
        self.children = children
        self.parts = ""   # (where the programs started meanwhile leave what they ran: callboard/children/sitecustomize.py)
        self.before: dict[str, str | None] = {}   # (the environment as it was, put back when the counting stops)

    def start(self) -> Tracer:
        """Counting begun: every line of the package that runs, on every thread, noted once."""
        mon = sys.monitoring
        pkg = PKG + os.sep

        def on_line(code, line):
            if code.co_filename.startswith(pkg):
                with self.lock:
                    self.hit.setdefault(code.co_filename, set()).add(line)
            return mon.DISABLE
        mon.use_tool_id(self.tool, "callboard-coverage")
        mon.register_callback(self.tool, mon.events.LINE, on_line)
        mon.set_events(self.tool, mon.events.LINE)
        if self.children:   # (every Python started from here on counts its own lines of the package, and leaves them in parts)
            self.parts = tempfile.mkdtemp(prefix="callboard-coverage-children-")
            self.before = {k: os.environ.get(k) for k in (CHILDREN, "PYTHONPATH")}
            os.environ[CHILDREN] = json.dumps({"parts": self.parts, "package": PKG, "root": ROOT})
            os.environ["PYTHONPATH"] = os.pathsep.join([CHILDREN_PATH, *([self.before["PYTHONPATH"]] if self.before["PYTHONPATH"] else [])])
        return self

    def from_children(self) -> list[dict[str, list[int]]]:
        """What the programs started while counting ran of the package, each one's as it left it; the environment put
        back as it was, their folder gone."""
        got: list[dict[str, list[int]]] = []
        if not self.parts:
            return got
        for k, v in self.before.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        for name in sorted(os.listdir(self.parts)):
            if name.endswith(".json"):
                try:
                    with open(os.path.join(self.parts, name), encoding="utf-8") as fh:
                        part = json.load(fh)
                except (OSError, ValueError):
                    continue
                if isinstance(part, dict):
                    got.append({str(rel): [n for n in lines if isinstance(n, int)] for rel, lines in part.items() if isinstance(lines, list)})
        shutil.rmtree(self.parts, ignore_errors=True)
        self.parts = ""
        return got

    def stop(self) -> dict[str, list[int]]:
        """Counting stopped and the tool id given back: the lines that ran, per file from the project's root."""
        mon = sys.monitoring
        mon.set_events(self.tool, 0)
        mon.register_callback(self.tool, mon.events.LINE, None)
        mon.free_tool_id(self.tool)
        return merge([{os.path.relpath(f, ROOT): sorted(lines) for f, lines in self.hit.items()}, *self.from_children()])


def merge(parts: list[dict[str, list[int]]]) -> dict[str, list[int]]:
    """Several runs' lines as one: each file's lines that ran in any of them."""
    out: dict[str, set[int]] = {}
    for part in parts:
        for rel, lines in part.items():
            out.setdefault(rel, set()).update(lines)
    return {rel: sorted(lines) for rel, lines in out.items()}


def measured(run: Callable[[], int], into: str = "") -> int:
    """``run`` (a test runner, in this process: callboard/unittests.py's) with the tracer on, and what it reached saved
    for the checks, its exit code said back (``into``: a worker of several, its part written there as JSON for the run to
    merge and save). The package's modules already imported (callboard's own, when these are callboard's tests: this one
    among them) are imported again under the tracer, so their top lines count as well."""
    tracer = Tracer().start()
    for name, mod in list(sys.modules.items()):
        if (getattr(mod, "__file__", None) or "").startswith(PKG + os.sep):
            del sys.modules[name]
            parent, _, child = name.rpartition(".")
            if parent in sys.modules and getattr(sys.modules[parent], child, None) is mod:   # (or ``from pkg import m`` finds the old one)
                delattr(sys.modules[parent], child)
    rc = run()
    if into:
        with open(into, "w", encoding="utf-8") as fh:
            json.dump(tracer.stop(), fh)
    else:
        save(tracer.stop(), "passed" if rc == 0 else "failed")
    return rc


def saving_cmd() -> str:
    """The run of the tests that saves their coverage here: the project's own runner (tests/run.py --coverage) where it
    has one, else callboard's (callboard tool unittests, which saves it while callboard.toml has a Coverage block)."""
    return "python3 tests/run.py --coverage" if os.path.isfile(os.path.join(ROOT, "tests", "run.py")) else "callboard tool unittests"


def save(hit: dict[str, list[int]], tests: str) -> None:
    """What the suite reached (``measured``, or tests/run.py --coverage), for the checks: where it ran, when, and on what code."""
    os.makedirs(os.path.dirname(SAVED), exist_ok=True)
    with open(SAVED, "w", encoding="utf-8") as fh:
        json.dump({"at": time.time(), "code": code_signature(), "tests": tests, "hit": hit}, fh)


def code_signature() -> str:
    """The code measured, as a whole: every file of the package, by what's in it (callboard's copy of the same code, wherever
    it is, is the same code)."""
    import hashlib
    h = hashlib.sha256()
    for rel in package_files():
        with open(os.path.join(ROOT, rel), "rb") as fh:
            h.update(rel.encode() + b"\0" + hashlib.sha256(fh.read()).digest())
    return h.hexdigest()


def load() -> tuple[dict | None, str]:
    """The last saved coverage of this code, and why there's none when there isn't (a package with no Python files:
    nothing measured, whatever the tests saved — never a share of no lines)."""
    py, others = bool(package_files()), here()
    if not py and not others:
        return None, (f"nothing here to measure: no Python files in {PKG_NAME}/ (the package callboard.toml's [config] "
                      f"package names, \"src\" when it doesn't say), and no tests in another language callboard measures")
    got: dict = {"hit": {}, "langs": {}, "missing": {}, "tests": "passed"}
    whys = []
    if py:
        try:
            with open(SAVED, encoding="utf-8") as fh:
                saved = json.load(fh)
        except (OSError, ValueError):
            saved, why = None, f"no coverage saved yet: the unit tests save it as they run ('{saving_cmd()}'): run them once"
        else:
            why = "" if saved.get("code") == code_signature() else \
                f"{PKG_NAME}/ has changed since the coverage was saved: run the unit tests again ({saving_cmd()})"
        if saved is None or why:
            got["missing"]["python"] = why
            whys.append(why)
        else:
            got.update(hit=saved.get("hit") or {}, at=saved.get("at"), tests=saved.get("tests", ""))
    for lang in others:
        files, why, tests = load_lang(lang)
        if files is None:
            got["missing"][lang] = why
            whys.append(why)
        else:
            got["langs"][lang] = files
            got["tests"] = "failed" if "failed" in (got["tests"], tests) else "passed"
    if len(got["missing"]) == int(py) + len(others):   # (nothing measured at all: not measured, and why)
        return None, "; ".join(dict.fromkeys(whys))
    return got, ""


def here() -> list[str]:
    """The languages besides Python this project has tests in that callboard runs (callboard/install.py's unit_found),
    with code of that language to measure."""
    from callboard import install
    found = install.unit_found(ROOT)
    return [lang for lang in READERS if lang != "python" and lang in found and lang_files(lang)]


def load_lang(lang: str) -> tuple[dict | None, str, str]:
    """A language's saved coverage (its files' lines), why there's none when there isn't, and how its tests went."""
    from callboard import languages
    name = languages.languages()[lang]["name"]
    try:
        with open(SAVED_LANG.format(lang=lang), encoding="utf-8") as fh:
            saved = json.load(fh)
    except (OSError, ValueError):
        return None, f"no {name} coverage saved yet: the unit tests save it as they run ('callboard tool unittests'): run them once", ""
    if saved.get("why"):   # (its tests ran, and said why they couldn't measure: a tool that isn't here)
        return None, f"{name}: {saved['why']}", str(saved.get("tests") or "")
    if saved.get("code") != lang_signature(lang):
        return None, f"the {name} code has changed since its coverage was saved: run the unit tests again ('callboard tool unittests')", ""
    return saved.get("files") or {}, "", str(saved.get("tests") or "")


def package_files() -> list[str]:
    """The package's Python files, from the project's root, in order."""
    out = []
    for dirpath, dirs, files in os.walk(PKG):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        out += [os.path.relpath(os.path.join(dirpath, f), ROOT) for f in sorted(files) if f.endswith(".py")]
    return out


# ---------------------------------------------------------------- Go: go test -coverprofile, read as lines
def go_module(root: str = "") -> str:
    """The Go module at the project's root (go.mod's ``module``), "" where there's none."""
    try:
        with open(os.path.join(root or ROOT, "go.mod"), encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("module "):
                    return line.split()[1].strip('"')
    except OSError:
        pass
    return ""


def template_copy(folder: str) -> bool:
    """Whether a folder is a shared template's copy (callboard/templates.py: tests/callboard_<name>/, with its manifest):
    MyStandards' code, kept in step with it and never edited in a project, so no project's tests can raise it — not
    the project's code, and not measured as it."""
    from callboard import templates
    return templates._manifest(folder) is not None


def go_files(root: str = "") -> list[str]:
    """The module's Go code (not its tests), from the project's root, in order: the folders go itself skips (``_x``,
    ``.x``, testdata), vendor and the shared templates' copies left out."""
    root = root or ROOT
    if not go_module(root):
        return []
    out = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith((".", "_")) and d not in ("testdata", "vendor", "node_modules")
                         and not template_copy(os.path.join(dirpath, d)))
        out += [os.path.relpath(os.path.join(dirpath, f), root) for f in sorted(files) if f.endswith(".go") and not f.endswith("_test.go")]
    return out


def lang_files(lang: str, root: str = "") -> list[str]:
    """A language's code (not its tests: callboard/covreport.py's is_test), from the project's root, in order: its files
    by callboard/languages.toml's globs, the folders of what's built or fetched, hidden and _ ones, and the shared templates'
    copies, left out."""
    import fnmatch

    from callboard import covreport, languages
    root = root or ROOT
    if lang == "go":
        return go_files(root)
    globs = languages.languages()[lang].get("files") or []
    out = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith((".", "_")) and d not in covreport.SKIP_DIRS and not template_copy(os.path.join(dirpath, d)))
        for f in sorted(files):
            rel = os.path.relpath(os.path.join(dirpath, f), root).replace(os.sep, "/")
            if any(fnmatch.fnmatch(f, g) for g in globs) and not covreport.is_test(rel):
                out.append(rel)
    return out


def lang_signature(lang: str, root: str = "") -> str:
    """A language's code measured, as a whole (as code_signature is the Python package's)."""
    import hashlib
    root = root or ROOT
    h = hashlib.sha256()
    for rel in lang_files(lang, root):
        with open(os.path.join(root, rel), "rb") as fh:
            h.update(rel.encode() + b"\0" + hashlib.sha256(fh.read()).digest())
    return h.hexdigest()


def go_signature(root: str = "") -> str:
    """The Go code measured, as a whole."""
    return lang_signature("go", root)


def go_profile(path: str, root: str = "") -> dict[str, dict[str, list[int]]]:
    """A cover profile (go test -coverprofile, every test binary's blocks) as lines: {file from the root: {"code": its
    lines in a block with statements, "ran": those in a block that ran}}. A line two blocks share ran when either did."""
    module = go_module(root)
    code: dict[str, set[int]] = {}
    ran: dict[str, set[int]] = {}
    with open(path, encoding="utf-8") as fh:
        for row in fh:
            name, _, rest = row.strip().rpartition(":")
            parts = rest.split()
            if not name or len(parts) != 3 or not name.startswith(module + "/"):
                continue
            try:
                span, stmts, count = parts[0], int(parts[1]), int(parts[2])
                start, end = (int(x.split(".")[0]) for x in span.split(","))
            except ValueError:
                continue
            if stmts <= 0:
                continue
            rel = name[len(module) + 1:]
            lines = set(range(start, end + 1))
            code.setdefault(rel, set()).update(lines)
            if count > 0:
                ran.setdefault(rel, set()).update(lines)
    return {rel: {"code": sorted(lines), "ran": sorted(ran.get(rel, set()) & lines)} for rel, lines in code.items()}


def save_lang(lang: str, files: dict[str, dict[str, list[int]]] | None, tests: str, root: str = "", why: str = "") -> None:
    """What a language's tests reached (a report read by callboard/covreport.py, or go_profile's), for the checks: when,
    and on what code; or, where they couldn't measure it (``files`` None), why — said by the Coverage block as not
    measured, the language's tests still run."""
    path = SAVED_LANG.format(lang=lang)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    got = {"at": time.time(), "code": lang_signature(lang, root), "tests": tests, "files": files or {}}
    if files is None:
        got["why"] = why or "its tests saved no coverage"
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(got, fh)


def save_go(files: dict[str, dict[str, list[int]]], tests: str, root: str = "") -> None:
    """What the Go tests reached (``go_profile``'s)."""
    save_lang("go", files, tests, root)


def go_units(path: str, code: set[int]) -> list[Unit]:
    """A Go file's functions (gofmt's layout: ``func`` at the line's start, its closing brace alone at the start of a
    line), each with its lines of code (``code``: the file's) — what a fresh line needs a test to reach."""
    import re
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()
    out: list[Unit] = []
    for i, line in enumerate(lines):
        m = re.match(r"func\s+(?:\(\s*\w*\s*\*?\s*(\w+)[^)]*\)\s*)?(\w+)", line)
        if not m:
            continue
        end = i if line.rstrip().endswith("}") else next((j for j in range(i + 1, len(lines)) if lines[j].startswith("}")), len(lines) - 1)
        name = f"{m.group(1)}.{m.group(2)}" if m.group(1) else m.group(2)
        out.append(Unit("function", name, i + 1, set(range(i + 1, end + 2)) & code))
    return out


def lang_units(lang: str, path: str, code: set[int]) -> list[Unit]:
    """A file's functions in that language (callboard/languages.toml's ``functions``: the line one starts on), each with
    its lines of code to the next one's start: what a fresh line needs a test to reach. Go's by gofmt's layout."""
    import re

    from callboard import languages
    if lang == "go":
        return go_units(path, code)
    said = languages.languages()[lang].get("functions") or ""
    if not said:
        return []
    pattern = re.compile(said)
    keywords = {"if", "for", "while", "switch", "catch", "return", "else", "elif", "do", "when", "until", "unless", "foreach", "sizeof", "new", "using", "lock", "fixed", "match"}
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()
    starts = []
    for i, line in enumerate(lines, 1):
        m = pattern.search(line)
        if m:
            name = next((g for g in m.groups() if g), "") if m.groups() else m.group(0).strip()
            if name and name not in keywords:
                starts.append((i, name))
    out = []
    for k, (line, name) in enumerate(starts):
        end = starts[k + 1][0] - 1 if k + 1 < len(starts) else len(lines)
        out.append(Unit("function", name, line, set(range(line, end + 1)) & code))
    return out


def lang_measured(lang: str, files: dict[str, dict[str, list[int]]], root: str = "") -> list[File]:
    """A language's files as Coverage measures them: each of its files its report has, its lines from the report (a file
    the report hasn't, its tests never loaded or it isn't built here: _windows.go, not counted)."""
    if lang == "go":
        return go_measured(files, root)
    root = root or ROOT
    out = []
    for rel in lang_files(lang, root):
        got = files.get(rel) or {}
        code = set(got.get("code") or ())
        if code:
            out.append(File(rel, code, set(got.get("ran") or ()) & code, units=lang_units(lang, os.path.join(root, rel), code)))
    return out


def go_measured(files: dict[str, dict[str, list[int]]], root: str = "") -> list[File]:
    """The Go files as Coverage measures them: each of the module's in the profile, its lines from it (-coverpkg=./...
    puts every package of the module there; a file that isn't has no statements, or isn't built here: _windows.go)."""
    root = root or ROOT
    out = []
    for rel in go_files(root):
        got = files.get(rel) or {}
        code = set(got.get("code") or ())
        if code:
            out.append(File(rel, code, set(got.get("ran") or ()) & code, units=go_units(os.path.join(root, rel), code)))
    return out


# ---------------------------------------------------------------- fresh and settled: git blame
def blame(rel: str, where: tuple[str, str]) -> dict[int, float | None]:
    """Each line's last change: when it was committed, or None when it isn't (a file git doesn't have yet: every line)."""
    repo, commit = where
    got = subprocess.run(["git", "-C", repo, "blame", "--line-porcelain", *([commit] if commit else []), "--", rel],
                         capture_output=True, text=True, timeout=120)
    if got.returncode != 0 and "no such path" in got.stderr:   # (new, not committed: fresh, as a line changed and not committed is)
        with open(os.path.join(repo, rel) if os.path.isfile(os.path.join(repo, rel)) else os.path.join(ROOT, rel), encoding="utf-8") as fh:
            return {n: None for n in range(1, sum(1 for _ in fh) + 1)}
    if got.returncode != 0:
        raise OSError(got.stderr.strip().splitlines()[-1] if got.stderr.strip() else f"git blame {rel}: exit {got.returncode}")
    out: dict[int, float | None] = {}
    line, sha = 0, ""
    for row in got.stdout.splitlines():
        if row.startswith("\t"):
            continue
        parts = row.split(" ")
        if len(parts) >= 3 and len(parts[0]) == 40 and parts[1].isdigit() and parts[2].isdigit():
            sha, line = parts[0], int(parts[2])
            out[line] = None if set(sha) == {"0"} else out.get(line)
        elif parts[0] == "committer-time" and set(sha) != {"0"}:
            out[line] = float(parts[1])
    return out


@dataclass
class File:
    """One file of the package as Coverage measures it: its lines of code, those that ran, those that are fresh, and its
    units."""
    rel: str
    code: set[int]
    ran: set[int]
    fresh: set[int] = field(default_factory=set)
    units: list[Unit] = field(default_factory=list)

    @property
    def settled(self) -> set[int]:
        """Its code that isn't fresh: unchanged for the window or longer."""
        return self.code - self.fresh


def measure(hit: dict[str, list[int]], now: float | None = None, fresh_days: float | None = None,
            langs: dict[str, dict[str, dict[str, list[int]]]] | None = None) -> tuple[list[File], str]:
    """Every file of the package (and of each other language's, ``langs``: what its tests saved), its code, what ran, and
    which lines are fresh (changed within ``fresh_days``, or not committed; None: nothing is fresh); and what git
    couldn't say."""
    now = time.time() if now is None else now
    where = checks.repo_at()
    files = []
    for rel in package_files():
        path = os.path.join(ROOT, rel)
        code = code_lines(path)
        files.append(File(rel, code, set(hit.get(rel, ())) & code, units=units(path, code)))
    for lang, got in (langs or {}).items():
        files += lang_measured(lang, got)
    if where is None:
        return files, "no git history here: every line counted as settled"
    if fresh_days is None:
        return files, ""

    def one(f: File):
        when = blame(f.rel, where)
        f.fresh = {n for n in f.code if when.get(n, now) is None or now - (when.get(n) or now) < fresh_days * DAY}
    try:
        from concurrent.futures import ThreadPoolExecutor  # (here: only this asks for it, and every start of the tool would pay for it)
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(one, files))
    except (OSError, subprocess.TimeoutExpired) as e:
        for f in files:
            f.fresh = set()
        return files, f"git blame didn't run ({e}): every line counted as settled"
    return files, ""


def _pct(n: int, of: int) -> float:
    return 100.0 * n / of if of else 100.0


def _ranges(nums: list[int]) -> str:
    out, start, prev = [], None, None
    for n in [*nums, None]:
        if start is None:
            start = prev = n
        elif n is not None and prev is not None and n == prev + 1:
            prev = n
        else:
            out.append(f"{start}-{prev}" if prev != start else str(start))
            start = prev = n
    return ", ".join(out)


# ---------------------------------------------------------------- the rules
def fresh_check(files: list[File], level: str = "warn") -> Outcome:
    """Fresh code: each function or route changed within the window that no test reached, a finding at ``level``."""
    found = []
    fresh_units = 0
    for f in files:
        for u in f.units:
            if u.lines & f.fresh:
                fresh_units += 1
                if not u.lines & f.ran:
                    what = f"no test reaches the fresh {u.kind} {u.name}" if u.kind == "function" else f"no test reaches the fresh route {u.name}"
                    found.append(Finding("Coverage", f.rel, u.line, 0, "warning", what, "fresh", level=level))
    from callboard.progress import counted
    facts = [f"{counted(len(found), 'fresh function')} no test reaches" if found else f"{counted(fresh_units, 'fresh function')} reached"]
    return Outcome("Fresh code", "", found, facts=facts)


def not_measured(missing: dict[str, str], level: str = "warn") -> Outcome:
    """The languages whose tests ran here but couldn't say what they reached (a coverage tool that isn't here, a report
    that wasn't written), each a finding at ``level`` with why: the rest are measured, these aren't."""
    from callboard import languages
    from callboard.progress import counted
    names = languages.languages()
    found = [Finding("Coverage", "", 0, 0, "warning", why, "not_measured", level=level) for _, why in sorted(missing.items())]
    return Outcome("Not measured", "", found,
                   facts=[f"{counted(len(missing), 'language')} not measured: {', '.join(names[k]['name'] if k in names else k for k in sorted(missing))}"])


def shares(files: list[File]) -> Outcome:
    """What the tests ran, with no bar to hold it to (none set: a project with no callboard.toml that sets no
    fail_under of its own is never held to callboard's): every line's share and the settled lines', as facts alone."""
    total, ran = sum(len(f.code) for f in files), sum(len(f.ran) for f in files)
    settled, settled_ran = sum(len(f.settled) for f in files), sum(len(f.settled & f.ran) for f in files)
    facts = [f"every line {_pct(ran, total):.1f}%"] + ([f"settled {_pct(settled_ran, settled):.1f}%"] if settled else []) + ["no bar set"]
    return Outcome("Coverage", "", [], facts=facts)


# ---------------------------------------------------------------- the unedited code's shares
# A project that sets no bar has still shown what it keeps to: the shares its own tests reached before anyone edited it.
# Each run on unedited code (no .py file changed from its commit) keeps them, by commit; a run on edited code is held to
# the newest kept for a commit it's built on (``unedited`` rule): every line's share no lower, and each file's no lower
# than it was (a new file: no lower than the unedited code's lowest file). A clean run on a later commit of your own
# doesn't move the bar: only the branch's base (its upstream, else the default branch), or a first run, keeps a new one.
def _shares(files: list[File]) -> dict:
    total, ran = sum(len(f.code) for f in files), sum(len(f.ran) for f in files)
    return {"every_line": round(_pct(ran, total), 1), "files": {f.rel: round(_pct(len(f.ran), len(f.code)), 1) for f in files if f.code}}


def unedited_commit() -> str:
    """The commit this code is, when no Python file differs from it; "" when it's edited (callboard/unedited.py)."""
    return unedited.clean(ROOT)


def keep_unedited(files: list[File], base: str = "") -> None:
    """This code's shares kept as the unedited code's, when it is unedited and it's where the work begins: the first kept
    for its history, or the branch's base (``base``) itself."""
    head = unedited_commit()
    if not head:
        return
    kept = unedited.kept(UNEDITED)
    at_base = bool(base) and policy.git(["rev-parse", base], ROOT) == head
    if head in kept and not at_base:
        return
    if not at_base and any(unedited.built_on(ROOT, c, head) for c in kept):
        return
    keep_measured(head, {"at": time.time(), **_shares(files)})


def unedited_before() -> tuple[str, dict] | None:
    """The unedited code's shares this code is held to (the newest kept for a commit it's built on), with that commit;
    None when this is that code itself, or none is kept."""
    got = unedited.newest(ROOT, UNEDITED)
    if not got or (got[0] == unedited.head(ROOT) and unedited_commit()):
        return None
    return got


def measure_unedited(commit: str) -> dict | None:
    """The unedited code's shares, measured now (none kept: the tests weren't run on it before the edits): ``commit``'s
    files copied out of git (git archive: the project's folder and its .git untouched) into a temporary folder, its
    tests run there once with the tracer, the copy gone after. None when that can't be done."""
    import tarfile
    # (the system's temporary folder: nowhere under a callboard.toml — the cache holds defaults mode's — that the copy's
    # tests would take for their project's)
    if not package_files() and not here():   # (nothing to measure here: no copy's tests run for nothing)
        return None
    work = os.path.realpath(tempfile.mkdtemp(prefix="callboard-unedited-"))
    try:
        src, cache = os.path.join(work, "src"), os.path.join(work, "cache")
        os.makedirs(src)
        archive = subprocess.run(["git", "archive", "--format=tar", commit], cwd=ROOT, capture_output=True, timeout=300)
        if archive.returncode != 0:
            return None
        import io
        with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
            tar.extractall(src, filter="data")
        env = {k: v for k, v in os.environ.items() if not k.startswith("CALLBOARD_") or k == "CALLBOARD_HOME"}
        env.update(CALLBOARD_PROJECT=src, CALLBOARD_CACHE=cache, CALLBOARD_COVERAGE_PACKAGE=PKG_NAME)
        # (on the board, its tests' bar is Coverage's own while they run: fed, and passed on — nothing else of theirs said)
        from callboard.progress import MODE_VAR, feeding, relay
        if feeding():
            env[MODE_VAR] = "feed"
        with subprocess.Popen([sys.executable, os.path.join(HOME, "callboard", "unittests.py"), "--coverage"], cwd=src, env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace") as proc:
            timer = threading.Timer(3600, proc.kill)   # (as long as a run of the tests may take: an hour)
            timer.start()
            try:
                for line in proc.stdout or []:
                    relay(line.rstrip("\n"), "coverage")
            finally:
                timer.cancel()
        hit: dict | None = None
        try:
            with open(os.path.join(cache, "coverage.json"), encoding="utf-8") as fh:
                hit = json.load(fh)["hit"]
        except (OSError, ValueError, KeyError):
            pass
        files = []
        for lang in here():   # (the copy's other languages' coverage, saved in its cache as here)
            try:
                with open(os.path.join(cache, f"coverage-{lang}.json"), encoding="utf-8") as fh:
                    saved = json.load(fh)
            except (OSError, ValueError):
                continue
            if not saved.get("why"):
                files += lang_measured(lang, saved.get("files") or {}, src)
        if hit is None and not files:
            return None
        hit = hit or {}
        for dirpath, dirs, names in os.walk(os.path.join(src, PKG_NAME)):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for n in names:
                if n.endswith(".py"):
                    path = os.path.join(dirpath, n)
                    rel = os.path.relpath(path, src)
                    code = code_lines(path)
                    files.append(File(rel, code, code & set(hit.get(rel, []))))
        return {"at": time.time(), **_shares(files)} if files else None
    except (OSError, subprocess.TimeoutExpired, tarfile.TarError):
        return None
    finally:
        shutil.rmtree(work, ignore_errors=True)


def unedited_base(base: str) -> str:
    """The commit the edits began from: where HEAD meets the branch's base (``base``), else HEAD itself."""
    return (policy.git(["merge-base", "HEAD", base], ROOT) if base else "") or policy.git(["rev-parse", "HEAD"], ROOT)


def keep_measured(commit: str, got: dict) -> None:
    """``got`` (measure_unedited's) kept as ``commit``'s unedited shares."""
    unedited.keep(UNEDITED, commit, got)


def unedited_every_line(files: list[File], commit: str, before: dict, level: str = "warn") -> Outcome:
    """Edited code against the unedited code's (``before``, kept at ``commit``): every line's share, before → after."""
    now = _shares(files)
    found = []
    if now["every_line"] < before.get("every_line", 0):
        found.append(Finding("Coverage", "", 0, 0, "warning",
                             f"every line {now['every_line']:.1f}%: the unedited code's was {before['every_line']:.1f}%", "unedited_every_line", level=level))
    return Outcome("Unedited: every line", "", found,
                   facts=[f"every line {before.get('every_line', 0):.1f}% → {now['every_line']:.1f}% (before: {commit[:7]})"])


def unedited_each_file(files: list[File], commit: str, before: dict, level: str = "warn") -> Outcome:
    """Edited code against the unedited code's (``before``, kept at ``commit``): each file's share no lower than it was
    (a new file: than the unedited code's lowest), the lowest before → after."""
    now = _shares(files)
    found = []
    was = before.get("files") or {}
    lowest = min(was.values()) if was else 0.0
    for f in sorted(files, key=lambda f: f.rel):
        pct = now["files"].get(f.rel)
        bar = was.get(f.rel, lowest)
        if pct is not None and pct < bar:
            missing = sorted(f.code - f.ran)
            whose = "it had" if f.rel in was else "the unedited code's lowest file had"
            found.append(Finding("Coverage", f.rel, missing[0] if missing else 0, 0, "warning",
                                 f"{pct:.1f}% of its lines run: {whose} {bar:.1f}% (not run: {_ranges(missing)})", "unedited_each_file", level=level))
    low_now = min(now["files"].values()) if now["files"] else 0.0
    from callboard.progress import counted
    facts = [f"lowest file {lowest:.1f}% → {low_now:.1f}%"] + ([f"{counted(len(found), 'file')} under {'its' if len(found) == 1 else 'their'} own"] if found else [])
    return Outcome("Unedited: each file", "", found, facts=facts)


def _missed(pct: float, bar: float | None, level: str, judge) -> str:
    """What that share is against a bar: the rule's own word (``judge``: a failure's bar and a warning's), else
    ``level`` when it's under ``bar``; "off" when it's met."""
    if judge is not None:
        return judge(pct)
    return level if bar is not None and pct < bar else "off"


def settled_check(files: list[File], settled: float, level: str = "warn", judge=None) -> Outcome:
    """Settled code: the share of it the tests ran against ``settled`` %, the files with the most not run named when
    it's short."""
    total = sum(len(f.settled) for f in files)
    ran = sum(len(f.settled & f.ran) for f in files)
    pct = _pct(ran, total)
    found = []
    level = _missed(pct, settled, level, judge)
    if level != "off":
        for f in sorted(files, key=lambda f: -len(f.settled - f.ran)):
            missing = sorted(f.settled - f.ran)
            if missing:
                found.append(Finding("Coverage", f.rel, missing[0], 0, "warning",
                                     f"{len(missing)} settled lines no test runs: {_ranges(missing)}", "settled", level=level))
    return Outcome("Settled code", "", found, facts=[f"settled {pct:.1f}% (of {settled:g}%)"])


def release_check(files: list[File], every_line: float | None, each_file: float | None, level: str = "fail", judge_every=None, judge_each=None) -> Outcome:
    """The bars of the whole codebase: ``every_line`` % of every line run, and each file at ``each_file`` % (None: not asked)."""
    total = sum(len(f.code) for f in files)
    ran = sum(len(f.ran) for f in files)
    pct = _pct(ran, total)
    found = []
    missed = _missed(pct, every_line, level, judge_every) if every_line is not None else "off"
    if missed != "off":
        found.append(Finding("Coverage", PKG_NAME, 0, 0, "error", f"{pct:.1f}% of every line run, under the bar's {every_line:g}%", "every_line", level=missed))
    for f in files:
        mine = _pct(len(f.ran), len(f.code))
        missed = _missed(mine, each_file, level, judge_each) if each_file is not None else "off"
        if missed != "off":
            found.append(Finding("Coverage", f.rel, 0, 0, "error",
                                 f"{mine:.1f}% of its lines run, under the bar's {each_file:g}% for each file", "each_file", level=missed))
    bars = [f"{every_line:g}% of every line" if every_line is not None else "", f"each file {each_file:g}%" if each_file is not None else ""]
    return Outcome("Bar", "", found, facts=[f"overall {pct:.1f}% (bar: {', '.join(b for b in bars if b)})" if any(bars) else f"overall {pct:.1f}%"])


def changed_check(files: list[File], base: str, changed: float | None, level: str = "warn", judge=None) -> Outcome:
    """Diff mode: ``changed`` % of the lines changed since ``base`` run by the tests (None: no bar set, the lines no test
    runs told as information: what an edit added that the tests don't reach, against where the work began)."""
    lines = policy.changed_lines(base, ROOT)
    total = ran = 0
    found = []
    for f in files:
        mine = f.code & lines.get(f.rel, set())
        if not mine:
            continue
        total += len(mine)
        ran += len(mine & f.ran)
        missing = sorted(mine - f.ran)
        if missing:
            found.append(Finding("Coverage", f.rel, missing[0], 0, "warning",
                                 f"{len(missing)} changed lines no test runs: {_ranges(missing)}", "changed", level=level))
    pct = _pct(ran, total) if total else 100.0
    if changed is None:
        from callboard.progress import counted
        return Outcome("Changed code", "", [replace(f, level="info") for f in found],
                       facts=[f"changed {pct:.1f}% (of {counted(total, 'line')} since {base})"])
    missed = _missed(pct, changed, level, judge)
    found = [] if missed == "off" else [replace(f, level=missed) for f in found]
    return Outcome("Changed code", "", found, facts=[f"changed {pct:.1f}% (of {changed:g}%, {total} lines since {base})"])


def table(files: list[File], missing: bool) -> None:
    """The table by hand: each file's lines, those that ran, its share and its fresh lines (``missing``: the lines not
    run too)."""
    print(f"{'file':38} {'lines':>6} {'ran':>6} {'cover':>7} {'fresh':>6}")
    for f in sorted(files, key=lambda f: f.rel):
        print(f"{f.rel:38} {len(f.code):6} {len(f.ran):6} {_pct(len(f.ran), len(f.code)):6.1f}% {len(f.fresh):6}")
        if missing and f.code - f.ran:
            print("    not run:", _ranges(sorted(f.code - f.ran)))
    total, ran = sum(len(f.code) for f in files), sum(len(f.ran) for f in files)
    print(f"{'TOTAL':38} {total:6} {ran:6} {_pct(ran, total):6.1f}% {sum(len(f.fresh) for f in files):6}\n")


def main(argv: list[str] | None = None) -> int:
    """``callboard tool coverage``: the tests run with the tracer (or what they saved, --callboard), then the bars
    checked through the shared code."""
    args = list(sys.argv[1:] if argv is None else argv)
    r = checks.levels("coverage")
    if "--callboard" not in args and "--saved" not in args:
        own = os.path.join(ROOT, "tests", "run.py")
        cmd = [own, "--coverage"] if os.path.isfile(own) else [os.path.join(HOME, "callboard", "unittests.py"), "--coverage"]
        run = subprocess.run([sys.executable, *cmd], cwd=ROOT)
        if run.returncode not in (0, 1, policy.INFO, policy.WARN):
            return 2
    from callboard.progress import Progress, feeding
    # (on the board, its bar from here, as every block has one: what it's doing until its checks count — the shared bar,
    # empty with its total "-" while there's nothing to count yet)
    waiting = Progress(0, bar="coverage", tests=True, unit="not measured").alone() if feeding() else None
    if waiting:
        waiting.show("reading the coverage the tests saved", ticking=True)
    saved, why = load()
    if saved is None:
        from callboard.progress import result, status
        if waiting:
            waiting.clear()
        print(result("coverage not measured", why))   # (on the board, its last line: why, and what to do)
        if "--callboard" not in args:
            return 2
        level = r.level("not_measured") if r else "warn"
        status("not measured")
        if r is not None:   # (every gate's light: what not measuring is, there)
            policy.lit(r.id, lambda other: policy.exit_code([other.level("not_measured")]), policy.exit_code([level]), r)
        return policy.exit_code([level])
    if r is None:   # (no callboard.toml: the numbers as they're told, the levels as the severities say)
        files, note = measure(saved["hit"], fresh_days=14, langs=saved.get("langs"))
        rules = [Check("Fresh code", lambda: fresh_check(files, "")), Check("Settled code", lambda: settled_check(files, 98, ""))]
        return checks.run(rules, bar="coverage", more=page(files, note, {}, saved.get("tests", "")))
    files, note = measure(saved["hit"], fresh_days=r.value("fresh_days"), langs=saved.get("langs"))
    if "--callboard" not in args:
        table(files, "--missing" in args)
    if note:
        print(f"  ({note})")
    try:
        base = r.ctx.base or checks.changed_base()
    except (policy.ConfigError, OSError):
        base = ""
    keep_unedited(files, base)
    before = None
    if r.level("unedited_every_line") != "off" or r.level("unedited_each_file") != "off":
        before = unedited_before()
        if not before and not unedited_commit():   # (edited, and nothing kept from before: the unedited code measured once now)
            # (where the branch began, else the last commit: one the tests couldn't run on — none yet — gives way to it)
            head = policy.git(["rev-parse", "HEAD"], ROOT)
            for commit in dict.fromkeys(c for c in (unedited_base(base), head) if c):
                print(f"  (no coverage kept of the code before the edits: its tests run once on a copy of {commit[:7]})", flush=True)
                if feeding():
                    Progress(0, bar="coverage", tests=True, unit="tests").alone().show(f"copying {commit[:7]} to run its tests", ticking=True)
                got = measure_unedited(commit)
                if got:
                    keep_measured(commit, got)
                    before = commit, got
                    break

    def bars(r: policy.Rules, before: tuple | None) -> list[Check]:
        """The bars' checks as those rules hold what was measured (``before``: the unedited code's measure, where the
        run compared one): this run's own, and each gate's again for its light."""
        rules = []
        if r.value("fresh_days") is not None and r.level("fresh") != "off":
            rules.append(Check("Fresh code", lambda: fresh_check(files, r.level("fresh"))))
        if r.value("settled") is not None:
            rules.append(Check("Settled code", lambda: settled_check(files, r.value("settled") or 0, judge=lambda pct: r.judge("settled", pct))))
        if r.value("every_line") is not None or r.value("each_file") is not None:
            rules.append(Check("Bar", lambda: release_check(files, r.value("every_line"), r.value("each_file"),
                                                           judge_every=lambda pct: r.judge("every_line", pct), judge_each=lambda pct: r.judge("each_file", pct))))
        if r.value("changed") is not None and r.ctx.base:
            rules.append(Check("Changed code", lambda: changed_check(files, r.ctx.base, r.value("changed") or 0, judge=lambda pct: r.judge("changed", pct))))
        elif r.ctx.diff and r.ctx.base:   # (diff mode with no bar: what the change's lines the tests run, as information)
            rules.append(Check("Changed code", lambda: changed_check(files, r.ctx.base, None)))
        lines_level, files_level = r.level("unedited_every_line"), r.level("unedited_each_file")
        if lines_level == "off" and files_level == "off":
            before = None
        elif before:   # (an edit compared: each its own check, the numbers before and after, in place of the shares alone)
            if lines_level != "off":
                rules.append(Check("Unedited: every line", lambda: unedited_every_line(files, before[0], before[1], lines_level)))
            if files_level != "off":
                rules.append(Check("Unedited: each file", lambda: unedited_each_file(files, before[0], before[1], files_level)))
        elif not unedited_commit():
            rules.append(Check("Unedited code", lambda: Outcome("Unedited code", "", [], facts=["the code before the edits couldn't be measured"])))
        if r.value("settled") is None and r.value("every_line") is None and not before:   # (no bar: the shares told, as information only)
            rules.insert(1 if rules and rules[0].name == "Fresh code" else 0, Check("Coverage", lambda: shares(files)))
        if saved.get("missing") and r.level("not_measured") != "off":   # (a language its tests couldn't measure: said, the rest held)
            rules.append(Check("Not measured", lambda: not_measured(saved["missing"], r.level("not_measured"))))
        return rules

    compared = r.level("unedited_every_line") != "off" or r.level("unedited_each_file") != "off"

    def judge(other: policy.Rules) -> int:
        """What was measured here, as another gate's rules hold it (its light): the same bars' checks, by its rules."""
        if other.value("fresh_days") != r.value("fresh_days"):
            raise ValueError("another gate's window of fresh code: measured another way")
        if not compared and (other.level("unedited_every_line") != "off" or other.level("unedited_each_file") != "off"):
            raise ValueError("this run didn't measure the unedited code")
        got = [c.run() for c in bars(other, before)]
        return policy.exit_code([f.level for o in got for f in o.findings or []], broken=any(o.findings is None for o in got))

    shown = {n: r.value(n) for n in ("fresh_days", "settled", "every_line", "each_file", "changed")}
    return checks.run(bars(r, before), bar="coverage", rules=r, notes={"warn": "tests to add", "fail": "under the bar"},
                      more=page(files, note, shown, saved.get("tests", "")), judge=judge)


def page(files: list[File], note: str, shown: dict, tests: str) -> dict:
    """What the Coverage page in the callboard UI shows beyond the rules' findings (callboard/checks.py's detail): each file's
    lines, what ran, its fresh lines and the ranges no test runs; the rules' thresholds as they stand (``shown``); the totals."""
    total, ran = sum(len(f.code) for f in files), sum(len(f.ran) for f in files)
    settled, settled_ran = sum(len(f.settled) for f in files), sum(len(f.settled & f.ran) for f in files)
    fresh_units = [u for f in files for u in f.units if u.lines & f.fresh]
    return {"kind": "coverage", "note": note, "tests": tests,
            "rules": shown,
            "totals": {"lines": total, "ran": ran, "pct": round(_pct(ran, total), 1), "settled": settled, "settled_ran": settled_ran,
                       "settled_pct": round(_pct(settled_ran, settled), 1), "fresh": sum(len(f.fresh) for f in files),
                       "fresh_units": len(fresh_units), "fresh_reached": sum(1 for f in files for u in f.units if u.lines & f.fresh and u.lines & f.ran)},
            "files": [{"path": f.rel, "lines": len(f.code), "ran": len(f.ran), "pct": round(_pct(len(f.ran), len(f.code)), 1),
                       "fresh": len(f.fresh), "fresh_ran": len(f.fresh & f.ran), "missing": _ranges(sorted(f.code - f.ran)),
                       "units": [{"kind": u.kind, "name": u.name, "line": u.line, "fresh": bool(u.lines & f.fresh), "ran": bool(u.lines & f.ran)}
                                 for u in f.units if u.lines & f.fresh]}
                      for f in sorted(files, key=lambda f: f.rel)]}


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool coverage", options=("--callboard", "--saved", "--missing"))
    sys.exit(main() if _rc is None else _rc)
