"""The standards (callboard/standards.toml): the PEPs Code Validation can hold a project's Python to, which of them the
project's own tools already hold it to, and the checks for the ones Ruff has no rule for; and the rule sets DHTML can hold
the web's code to.

    catalog(tool)             the standards, by key, in the page's order (``tool``: the ones that check tool holds)
    settings()                each one's toggle, for the checks' SCHEMA (callboard/checks.py): [types] or [dhtml] <key> = true/false
    found(root)               {key: where}: the standards and the linters the project's own settings say it keeps
    uses(root, key)           where one of them is said ("" none): a toggle's default where the file doesn't set it
    ruff_args(on, root)       Ruff's arguments for the standards that are on (--extend-select, --preview…)
    pyright_rules(on, own)    pyright's rules the standards that are on turn on, those its own settings don't already set
    rules_of(on, tool, own)   the same for any tool's rules (eslint: DHTML's); eslint_plugins(on) the plugins they're from,
                              eslint_typed(on) whether one reads the scripts' types
    pep440(root, cfg) …       a Standards check's findings: [(path, line, col, message, code)]

A standard's toggle is on where callboard.toml doesn't say for the recommended ones (``on``: held where there's Python);
the rest are a project's (or a person's, in callboard.local.toml: more on, never off) to tighten with. Those the project's
own settings already hold it to are found (a linter's settings, its pre-commit hooks, a py.typed file…) and said on the
Integrations page; they hold through the project's own tools, which callboard runs as they are: Ruff with its settings,
mypy where it's set up, and the other linters a project may keep (flake8, pylint, black, isort, pydocstyle, bandit), each
on where it's found (callboard/typecheck.py), at the version the project pins (its pre-commit hooks, its requirements),
else callboard/tools.toml's. So working in someone else's project holds your code to their conventions. Nothing here needs anything from PyPI: the
PEP 440 and PEP 508 grammars are the PEPs' own, read with re.
"""

from __future__ import annotations

import configparser
import json
import os
import re
import tomllib
from typing import TypedDict

from callboard import home, memo

CATALOG = os.path.join(home.LIB, "standards.toml")


class Linter(TypedDict):
    """A linter a project may keep beside Ruff, each run as it is where it's found: its pre-commit hook's repository,
    and the settings files and tables it reads its own settings from."""

    repo: str
    files: tuple[str, ...]
    ini: tuple[str, ...]
    pyproject: tuple[str, ...]


LINTERS: dict[str, Linter] = {
    "flake8": {"repo": "pycqa/flake8", "files": (".flake8",), "ini": ("setup.cfg:flake8", "tox.ini:flake8"), "pyproject": ()},
    "pylint": {"repo": "pylint-dev/pylint", "files": (".pylintrc", "pylintrc"), "ini": ("setup.cfg:pylint.main", "tox.ini:pylint"), "pyproject": ("pylint",)},
    "black": {"repo": "psf/black", "files": (), "ini": (), "pyproject": ("black",)},
    "isort": {"repo": "pycqa/isort", "files": (".isort.cfg",), "ini": ("setup.cfg:isort", "tox.ini:isort"), "pyproject": ("isort",)},
    "pydocstyle": {"repo": "pycqa/pydocstyle", "files": (".pydocstyle", ".pydocstyle.ini", ".pydocstylerc", ".pydocstylerc.ini"),
                   "ini": ("setup.cfg:pydocstyle", "tox.ini:pydocstyle"), "pyproject": ("pydocstyle",)},
    "bandit": {"repo": "pycqa/bandit", "files": (".bandit",), "ini": (), "pyproject": ("bandit",)},
}
# flake8's plugins callboard runs where the project uses them (each pinned in tools.toml's [flake8.plugins]): a plugin
# the project names that isn't one of these isn't installed (a package named by someone else's settings is never fetched),
# and that's said
FLAKE8_PLUGINS = ("flake8-docstrings", "pep8-naming", "flake8-bugbear")


def catalog(tool: str = "") -> dict[str, dict]:
    """The standards, by key, in the page's order: ``tool``'s alone where it's named (typecheck: Code Validation's, the
    ones that don't say; webcheck: DHTML's)."""
    with open(CATALOG, "rb") as fh:
        cat = tomllib.load(fh)
    return {k: s for k, s in cat.items() if s.get("tool", "typecheck") == tool} if tool else cat


def settings() -> dict:
    """Each standard's toggle, for callboard/checks.py's SCHEMA (Code Validation's options, callboard tool typecheck's;
    or DHTML's, callboard tool webcheck's: as its ``tool`` says)."""
    from callboard import policy
    out = {}
    for key, s in catalog().items():
        peps = ", ".join(str(n) for n in s.get("pep") or [])
        where = f"PEP {peps}" if peps else s.get("source", "")   # (one that's no PEP's: the rule sets it's drawn from)
        # (what it needs here: Code Validation's, Python where it doesn't say, else the file it reads — DHTML's, what it
        # says; and pyright on, where pyright's rules are all it has: Ruff's run with Ruff's own lint off too, the
        # Standards check's always)
        tool = s.get("tool", "typecheck")
        through = ("pyright",) if s.get("pyright") and not s.get("ruff") and not s.get("check") else ()
        out[key] = policy.Setting("toggle", f"{s['about']} ({where}{': recommended' if s.get('on') else ''})", tool=tool,
                                  on=bool(s.get("on")), label=s["title"], needs=tuple(s.get("needs") or (("Python",) if tool == "typecheck" else ())), through=through)
    return out


# ---------------------------------------------------------------- what the project's own settings say
def _text(root: str, name: str) -> str:
    try:
        with open(os.path.join(root, name), encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _toml(root: str, name: str) -> dict:
    try:
        with open(os.path.join(root, name), "rb") as fh:
            return tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def _ini(root: str, name: str) -> configparser.ConfigParser:
    got = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        got.read(os.path.join(root, name), encoding="utf-8")
    except configparser.Error:
        pass
    return got


def ruff_config(root: str) -> tuple[dict, str]:
    """Ruff's settings as Ruff finds them at the project's root (ruff.toml, .ruff.toml, pyproject.toml's [tool.ruff]),
    and the file: ({}, "") with none."""
    for name in ("ruff.toml", ".ruff.toml"):
        if os.path.isfile(os.path.join(root, name)):
            return _toml(root, name), name
    got = _toml(root, "pyproject.toml").get("tool", {}).get("ruff")
    return (got, "pyproject.toml [tool.ruff]") if isinstance(got, dict) else ({}, "")


def _ruff_selects(cfg: dict, prefix: str) -> bool:
    """Whether Ruff's settings select all the rules under ``prefix`` (D2: D2, D or ALL; one rule of them, D205, isn't)."""
    got = cfg.get("lint")
    lint: dict = got if isinstance(got, dict) else {}
    picked = [str(c) for k in ("select", "extend-select") for c in (lint.get(k) or cfg.get(k) or [])]

    def linter(code: str) -> str:   # (a code's linter, its letters: F is pyflakes, FURB another, so F doesn't cover FURB167)
        return code.rstrip("0123456789")
    return any(c == "ALL" or (prefix.startswith(c) and linter(c) == linter(prefix)) for c in picked)


def _ruff_sets(cfg: dict, key: str) -> bool:
    """Whether the project's Ruff settings (``cfg``) set this one ("lint.mccabe.max-complexity"): in [lint] or, as
    Ruff still reads them, at the top."""
    def found(table: object, parts: list[str]) -> bool:
        for part in parts:
            if not isinstance(table, dict) or part not in table:
                return False
            table = table[part]
        return True
    parts = key.split(".")
    return found(cfg, parts) or (parts[0] == "lint" and found(cfg, parts[1:]))


def docstring_convention(root: str) -> str:
    """The docstring convention the project's Ruff settings name (pep257, google, numpy), "" none."""
    cfg, _ = ruff_config(root)
    got = cfg.get("lint")
    lint: dict = got if isinstance(got, dict) else cfg
    doc = lint.get("pydocstyle")
    return str(doc.get("convention") or "") if isinstance(doc, dict) else ""


def precommit(root: str) -> str:
    """The project's pre-commit config, as text ("" where it hasn't one)."""
    return _text(root, ".pre-commit-config.yaml") or _text(root, ".pre-commit-config.yml")


def _hook_repo(text: str, repo: str) -> str:
    """The block of a pre-commit config for a hook's repository (its URL ends in ``repo``), "" none: read as text, a
    "- repo:" line to the next one (no YAML reader: callboard needs nothing from PyPI)."""
    blocks = re.split(r"(?m)^\s*-\s*repo:\s*", text)
    for b in blocks[1:]:
        url = b.split(None, 1)[0].strip("'\"").rstrip("/").lower() if b.strip() else ""
        if url.removesuffix(".git").endswith(repo) or url.removesuffix(".git").endswith(repo + "-pre-commit-mirror"):
            return b
    return ""


@memo.kept
def linter_setting(root: str, key: str) -> str:
    """Where the project keeps that linter's settings ("" none): its own file, a section of setup.cfg or tox.ini, a
    pyproject.toml table, or its pre-commit hook."""
    spec = LINTERS[key]
    for name in spec["files"]:
        if os.path.isfile(os.path.join(root, name)):
            return name
    for where in spec["ini"]:
        name, section = where.split(":")
        if os.path.isfile(os.path.join(root, name)) and _ini(root, name).has_section(section):
            return f"{name} [{section}]"
    tool = _toml(root, "pyproject.toml").get("tool", {})
    for table in spec["pyproject"]:
        if isinstance(tool.get(table), dict):
            return f"pyproject.toml [tool.{table}]"
    if _hook_repo(precommit(root), spec["repo"]):
        return ".pre-commit-config.yaml"
    return ""


_PIN = r"[\s'\"]*v?([0-9][0-9A-Za-z.+!-]*)"


def their_version(root: str, key: str) -> str:
    """The version of that linter the project pins (its pre-commit hook's rev, or name==version in a requirements file
    or pyproject.toml's dependency groups), "" none: run at that one, so what it finds is what their own run finds."""
    block = _hook_repo(precommit(root), LINTERS[key]["repo"])
    m = re.search(r"(?m)^\s*rev:" + _PIN, block)
    if m:
        return m.group(1)
    for name in requirement_files(root) + ["pyproject.toml"]:
        m = re.search(rf"(?mi)^[\s'\"]*{re.escape(key)}\s*==\s*([0-9][0-9A-Za-z.+!-]*)", _text(root, name))
        if m:
            return m.group(1)
    return ""


def flake8_plugins(root: str) -> tuple[list[str], list[str]]:
    """The flake8 plugins the project uses (its pre-commit hook's additional_dependencies, its requirements files):
    those callboard runs (FLAKE8_PLUGINS), and those it doesn't."""
    block = _hook_repo(precommit(root), LINTERS["flake8"]["repo"])
    named = set(re.findall(r"(?mi)['\"]?\b(flake8-[a-z0-9-]+|pep8-naming)\b", block))
    for name in requirement_files(root):
        named |= set(re.findall(r"(?mi)^\s*(flake8-[a-z0-9-]+|pep8-naming)\b", _text(root, name)))
    named = {n.lower() for n in named}
    return sorted(named & set(FLAKE8_PLUGINS)), sorted(named - set(FLAKE8_PLUGINS))


def requirement_files(root: str) -> list[str]:
    """The project's requirements files: requirements*.txt (and *-requirements.txt, requirements/*.txt), from its root."""
    out = []
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__", "venv", "env", "site-packages")]
        rel = os.path.relpath(dirpath, root)
        for n in names:
            low = n.lower()
            if low.endswith(".txt") and ("requirements" in low or os.path.basename(rel) == "requirements"):
                out.append(os.path.normpath(os.path.join(rel, n)).replace(os.sep, "/"))
    return sorted(out)


@memo.kept
def found(root: str) -> dict[str, str]:
    """{key: where}: the standards (standards.toml's keys) the project's own settings already hold its code to, and the
    linters it keeps (LINTERS' keys) — each with what says so, as the Integrations page shows it."""
    out: dict[str, str] = {}
    ruff, rname = ruff_config(root)
    flake8 = linter_setting(root, "flake8")
    plugins, _ = flake8_plugins(root) if flake8 else ([], [])
    pydocstyle = linter_setting(root, "pydocstyle")
    pyproject = _toml(root, "pyproject.toml")
    mypy = pyproject.get("tool", {}).get("mypy") if isinstance(pyproject.get("tool", {}).get("mypy"), dict) else {}
    ini = _ini(root, "mypy.ini") if os.path.isfile(os.path.join(root, "mypy.ini")) else None
    if ini is not None and ini.has_section("mypy"):
        mypy = {k: v.strip().lower() == "true" for k, v in ini["mypy"].items()}
    if rname and _ruff_selects(ruff, "D2"):
        out["pep257_wording"] = rname + " (Ruff's D rules)"
    elif pydocstyle:
        out["pep257_wording"] = pydocstyle
    elif "flake8-docstrings" in plugins:
        out["pep257_wording"] = flake8 + " (flake8-docstrings)"
    if rname and _ruff_selects(ruff, "N8"):
        out["pep8_naming"] = rname + " (Ruff's N rules)"
    elif "pep8-naming" in plugins:
        out["pep8_naming"] = flake8 + " (pep8-naming)"
    if rname and _ruff_selects(ruff, "E1"):
        out["pep8_strict"] = rname + " (Ruff's E1, E2, E3 rules)"
    elif flake8:   # (pycodestyle's layout rules are on in flake8 unless its settings turn them off)
        out["pep8_strict"] = flake8
    if mypy.get("strict") is True or mypy.get("disallow_untyped_defs") is True:
        out["pep484"] = "mypy strict" if mypy.get("strict") is True else "mypy disallow_untyped_defs"
    elif rname and _ruff_selects(ruff, "ANN"):
        out["pep484"] = rname + " (Ruff's ANN rules)"
    if isinstance(pyproject.get("project"), dict) and (pyproject["project"].get("classifiers") or pyproject["project"].get("readme")):
        out["pep621_complete"] = "pyproject.toml [project]"
    typed = []   # (a hidden folder, an install's packages and node_modules aren't looked in: not walked at all)
    for d, dirs, names in os.walk(root):
        dirs[:] = sorted(x for x in dirs if not x.startswith(".") and x not in ("node_modules", "site-packages"))
        if "py.typed" in names and d != root and "site-packages" not in d and "node_modules" not in d:
            typed.append(os.path.relpath(os.path.join(d, "py.typed"), root))
    if typed:
        out["pep561"] = typed[0]
    for key in LINTERS:
        where = linter_setting(root, key)
        if where:
            out[key] = where
    if os.path.isfile(os.path.join(root, ".editorconfig")):   # (the editors' settings the project keeps: Code Validation's EditorConfig check)
        out["editorconfig"] = ".editorconfig"
    where = prettier_config(root)
    if where:   # (the layout it keeps a Prettier config for: Code Validation's Prettier check)
        out["prettier"] = where
    return out


PRETTIER_FILES = tuple(f".prettierrc{ext}" for ext in ("", ".json", ".json5", ".yaml", ".yml", ".toml", ".js", ".cjs", ".mjs", ".ts", ".cts", ".mts")) + \
    tuple(f"prettier.config.{ext}" for ext in ("js", "cjs", "mjs", "ts", "cts", "mts"))


def prettier_config(root: str) -> str:
    """Where the project keeps its Prettier config, as Prettier finds it at the root ("" none): a .prettierrc (any of
    its kinds), a prettier.config.*, or the package.json's "prettier" key."""
    for name in PRETTIER_FILES:
        if os.path.isfile(os.path.join(root, name)):
            return name
    try:
        with open(os.path.join(root, "package.json"), encoding="utf-8") as fh:
            package = json.load(fh)
    except (OSError, ValueError):
        return ""
    return 'package.json "prettier"' if isinstance(package, dict) and "prettier" in package else ""


_FOUND: dict[str, dict[str, str]] = memo.cleared({})   # (read anew at each of the page's reads)


def uses(root: str, key: str) -> str:
    """Where the project's settings say that standard or linter ("" none), read once a run."""
    if root not in _FOUND:
        _FOUND[root] = found(root)
    return _FOUND[root].get(key, "")


def ruff_args(on: list[str], root: str, only: bool = False) -> list[str]:
    """Ruff's arguments for these standards (their keys): their rules added to the project's own (``only``: in their place,
    where the project has Ruff's own lint turned off), the rules some leave out ignored (unless the project's own settings
    select them), a docstring convention where the layout's on and the project names none, the settings their rules
    run at (a complexity cap's limits) where the project's own don't set them, and preview, each preview rule named
    outright, where one of them needs it."""
    cat = catalog()
    rules = [r for k in on for r in cat[k].get("ruff") or []]
    if not rules:
        return []
    args = ["--select" if only else "--extend-select", ",".join(rules)]
    own, _ = ruff_config(root)
    ignore = [r for k in on for r in cat[k].get("ignore") or [] if not _ruff_selects(own, r)]
    if ignore:
        args += ["--extend-ignore", ",".join(ignore)]
    if "pep257_wording" in on and not docstring_convention(root):
        args += ["--config", 'lint.pydocstyle.convention = "pep257"']
    for k in on:   # (the settings its rules run at, where the project's own don't set them: a complexity cap's limits)
        for key, value in (cat[k].get("limits") or {}).items():
            if not _ruff_sets(own, key):
                args += ["--config", f"{key} = {json.dumps(value)}"]
    if any(cat[k].get("preview") for k in on):
        args += ["--preview", "--config", "lint.explicit-preview-rules = true"]
    return args


def rules_of(on: list[str], tool: str, own: dict) -> dict:
    """A tool's rules these standards (their keys) turn on (``tool``: their key in standards.toml, pyright or eslint), {rule: level}, for its settings laid over the project's for the run: each one the project's own settings
    (``own``, the rules they set) don't set already, since those hold as the project set them."""
    cat = catalog()
    return {rule: level for k in on for rule, level in (cat[k].get(tool) or {}).items() if rule not in own}


def pyright_rules(on: list[str], own: dict) -> dict[str, str | bool]:
    """pyright's rules these standards (their keys) turn on, {rule: level} (or {setting: True}, a strict inference one), for its settings laid over the project's for
    the run (callboard/typecheck.py's pyright_over): each one the project's own settings (``own``) don't set already,
    since those hold as the project set them."""
    return rules_of(on, "pyright", own)


def eslint_plugins(on: list[str]) -> dict[str, str]:
    """The ESLint plugins these standards' rules are from, {prefix: npm package}."""
    cat = catalog()
    return {p: pkg for k in on for p, pkg in (cat[k].get("eslint_plugins") or {}).items()}


def eslint_typed(on: list[str]) -> bool:
    """Whether one of these standards' ESLint rules reads the scripts' types (``eslint_typed``: typescript-eslint's
    parser, with the project's jsconfig.json or tsconfig.json)."""
    cat = catalog()
    return any(cat[k].get("eslint_typed") for k in on)


# ---------------------------------------------------------------- the Standards check: what Ruff has no rule for
# PEP 440's version, as the PEP's appendix gives it (a leading v allowed, any case: what pip normalises)
VERSION = re.compile(r"""
    v?
    (?:
        (?:(?P<epoch>[0-9]+)!)?
        (?P<release>[0-9]+(?:\.[0-9]+)*)
        (?P<pre>[-_.]?(?P<pre_l>a|b|c|rc|alpha|beta|pre|preview)[-_.]?(?P<pre_n>[0-9]+)?)?
        (?P<post>(?:-(?P<post_n1>[0-9]+))|(?:[-_.]?(?P<post_l>post|rev|r)[-_.]?(?P<post_n2>[0-9]+)?))?
        (?P<dev>[-_.]?(?P<dev_l>dev)[-_.]?(?P<dev_n>[0-9]+)?)?
    )
    (?:\+(?P<local>[a-z0-9]+(?:[-_.][a-z0-9]+)*))?
""", re.VERBOSE | re.IGNORECASE)


def is_version(text: str) -> bool:
    """A version PEP 440 reads (as pip normalises it: 1.2.3, v1.2.3, 1.2.3-beta.1, 2!1.0.post1.dev2+local.7)."""
    return bool(VERSION.fullmatch(text.strip()))


_NAME = r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"
_OPS = ("===", "~=", "==", "!=", "<=", ">=", "<", ">")


def specifier_problem(spec: str) -> str:
    """What's wrong with a version specifier set (">=1.2,<2", "==1.*"), "" nothing: each clause an operator and a PEP 440
    version (a .* only after == or !=; ~= needs two release numbers)."""
    for clause in spec.split(","):
        c = clause.strip()
        if not c:
            return "an empty version clause"
        op = next((o for o in _OPS if c.startswith(o)), "")
        if not op:
            return f"{c!r} has no operator (==, >=, ~=…)"
        v = c[len(op):].strip()
        if op == "===":
            if not v:
                return f"{c!r} has no version"
            continue
        if v.endswith(".*"):
            if op not in ("==", "!="):
                return f"{c!r}: a .* is only for == and !="
            v = v[:-2]
        if not is_version(v):
            return f"{v!r} isn't a PEP 440 version"
        m = VERSION.fullmatch(v)
        if op == "~=" and m and "." not in m.group("release"):
            return f"{c!r}: ~= needs at least two release numbers (~=1.2)"
    return ""


def requirement_problem(line: str) -> str:
    """What's wrong with a PEP 508 requirement ("requests[socks]>=2.31; python_version < '3.13'"), "" nothing."""
    text = line.strip()
    marker = ""
    if ";" in text:
        text, marker = (p.strip() for p in text.split(";", 1))
        if not marker:
            return "an empty environment marker after ;"
    m = re.match(rf"({_NAME})\s*", text)
    if not m:
        return f"{line.strip()!r} doesn't start with a package's name"
    rest = text[m.end():]
    if rest.startswith("["):
        end = rest.find("]")
        if end < 0:
            return "an extras list with no closing ]"
        extras = [e.strip() for e in rest[1:end].split(",") if e.strip()]
        if any(not re.fullmatch(_NAME, e) for e in extras):
            return f"{rest[:end + 1]!r} isn't a list of extras' names"
        rest = rest[end + 1:].strip()
    if rest.startswith("@"):
        return "" if rest[1:].strip() and " " not in rest[1:].strip() else "a URL requirement with no URL after @"
    if rest.startswith("(") and rest.endswith(")"):
        rest = rest[1:-1].strip()
    return specifier_problem(rest) if rest else ""


def _line_of(text: str, pattern: str) -> int:
    for n, line in enumerate(text.splitlines(), 1):
        if re.search(pattern, line):
            return n
    return 1


Problem = tuple[str, int, int, str, str]   # (path, line, col, message, code)


def pep440(root: str, version: str = "", version_file: str = "", tags: dict[str, str] | None = None, pyproject: bool = True) -> list[Problem]:
    """PEP 440: the project's version (its version file's, ``version``), each release tag's pattern ({version} on, as
    the tag says the version: v{version}-beta.{n} says 1.2.3-beta.1), and pyproject.toml's [project] version (``pyproject``:
    unless Ruff's RUF200 reads it already)."""
    out: list[Problem] = []
    if version and not is_version(version):
        out.append((version_file, _line_of(_text(root, version_file), re.escape(version)), 1,
                    f"the version {version!r} isn't a PEP 440 version (1.2.3, 1.2.3rc1, 1.2.3.post1…)", "PEP440"))
    for phase, pattern in (tags or {}).items():
        if "{version}" not in pattern:
            continue
        said = pattern[pattern.index("{version}"):].format(version="1.2.3", n=1)
        if not is_version(said):
            out.append(("callboard.toml", _line_of(_text(root, "callboard.toml"), rf"^\s*{re.escape(phase)}\s*="), 1,
                        f"[tags] {phase} = {pattern!r} says a version as {said!r}, which isn't PEP 440's (pip can't read or sort it)", "PEP440"))
    if pyproject:
        text = _text(root, "pyproject.toml")
        v = _toml(root, "pyproject.toml").get("project", {}).get("version")
        if isinstance(v, str) and not is_version(v):
            out.append(("pyproject.toml", _line_of(text, r"^\s*version\s*="), 1, f"[project] version {v!r} isn't a PEP 440 version", "PEP440"))
    return out


def pep508(root: str, files: list[str] | None = None) -> list[Problem]:
    """PEP 508: each requirement line of the requirements files (pip's own options, -r, -e, --hash…, and paths and URLs
    pip reads that aren't requirements, left alone)."""
    out: list[Problem] = []
    for name in requirement_files(root) if files is None else files:
        joined = ""
        start = 0
        for n, raw in enumerate(_text(root, name).splitlines(), 1):
            line = re.sub(r"(^|\s)#.*$", "", raw).rstrip()
            if not joined:
                start = n
            if line.endswith("\\"):
                joined += line[:-1] + " "
                continue
            line, joined = (joined + line).strip(), ""
            if not line or line.startswith(("-", ".", "/", "~")) or re.match(r"^[a-z+]+://", line) or line.endswith((".whl", ".tar.gz", ".zip")):
                continue
            line = re.split(r"\s+--", line, maxsplit=1)[0]   # (a per-requirement option: --hash=…)
            why = requirement_problem(line)
            if why:
                out.append((name, start, 1, f"{why} (PEP 508: what pip reads)", "PEP508"))
    return out


SCRIPT = re.compile(r"(?m)^# /// (?P<type>[a-zA-Z0-9-]+)$\s(?P<content>(^#(| .*)$\s)+)^# ///$")


def editorconfig(root: str, files: list[str]) -> list[Problem]:
    """The project's .editorconfig (callboard/editorconfig.py): each of ``files`` held to what it asks of an editor
    saving it."""
    from callboard import editorconfig as ec
    return [(name, line, col, message, code) for name in ec.files(root, files) for line, col, message, code in ec.check(root, name)]


def pep723(root: str, files: list[str]) -> list[Problem]:
    """PEP 723: each script's metadata block (# /// script … # ///): one at most, closed, valid TOML, its fields the
    PEP's (requires-python a specifier set, dependencies PEP 508 requirements, [tool])."""
    out: list[Problem] = []
    for name in files:
        text = _text(root, name)
        if not re.search(r"(?m)^# /// script$", text):
            continue
        blocks = [m for m in SCRIPT.finditer(text) if m.group("type") == "script"]
        opened = _line_of(text, r"^# /// script$")
        if not blocks:
            out.append((name, opened, 1, "a # /// script block that isn't closed by a # /// line (or a line in it that isn't a comment)", "PEP723"))
            continue
        if len(blocks) > 1:
            out.append((name, text.count("\n", 0, blocks[1].start()) + 1, 1, "a second # /// script block: a script has one", "PEP723"))
        m = blocks[0]
        line = text.count("\n", 0, m.start()) + 1
        body = "".join(ln[2:] if ln.startswith("# ") else ln[1:] for ln in m.group("content").splitlines(keepends=True))
        try:
            meta = tomllib.loads(body)
        except tomllib.TOMLDecodeError as e:
            out.append((name, line, 1, f"the script's metadata isn't valid TOML: {e}", "PEP723"))
            continue
        for key in meta:
            if key not in ("requires-python", "dependencies", "tool"):
                out.append((name, line, 1, f"{key!r} isn't a field of a script's metadata (requires-python, dependencies, [tool])", "PEP723"))
        rp = meta.get("requires-python")
        if rp is not None and (not isinstance(rp, str) or specifier_problem(rp)):
            out.append((name, line, 1, f"requires-python {rp!r}: {specifier_problem(rp) if isinstance(rp, str) else 'a string'}", "PEP723"))
        deps = meta.get("dependencies", [])
        if not isinstance(deps, list):
            out.append((name, line, 1, "dependencies isn't a list of requirements", "PEP723"))
            deps = []
        for d in deps:
            why = requirement_problem(d) if isinstance(d, str) else "not a string"
            if why:
                out.append((name, line, 1, f"dependency {d!r}: {why}", "PEP723"))
    return out


COMPLETE = ("name", "version", "requires-python", "readme", "license")


def pep621_complete(root: str) -> list[Problem]:
    """PEP 621, complete: pyproject.toml's [project] names the project, its version (or dynamic), the Python it needs,
    its readme and its license (``license``, or PEP 639's license-files)."""
    data = _toml(root, "pyproject.toml")
    project = data.get("project")
    if not isinstance(project, dict):
        return []
    line = _line_of(_text(root, "pyproject.toml"), r"^\s*\[project\]")
    dynamic = set(project.get("dynamic") or [])
    missing = [k for k in COMPLETE if k not in project and k not in dynamic and not (k == "license" and "license-files" in project)]
    return [("pyproject.toml", line, 1, f"[project] has no {k} (PEP 621: {'what pip and PyPI need to describe it' if k != 'requires-python' else 'the Python versions pip may install it on'})", "PEP621")
            for k in missing]


def typed_packages(root: str) -> list[str]:
    """The packages that ship their types (PEP 561: a py.typed file), as importable names from the project's root."""
    out = []
    for d, dirs, names in os.walk(root):
        dirs[:] = [x for x in dirs if not x.startswith(".") and x not in ("node_modules", "__pycache__", "venv", "env", "build", "dist")]
        if "py.typed" in names and "__init__.py" in names:
            rel = os.path.relpath(d, root)
            parts = rel.split(os.sep)
            if parts[0] == "src":
                parts = parts[1:]
            if parts and all(p.isidentifier() for p in parts):
                out.append(".".join(parts))
    return sorted(set(out))
