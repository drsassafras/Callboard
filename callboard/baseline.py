"""The baseline: what the project's own tools already hold, read from their config files.

A project that had tests and checks before callboard has standards of its own: a failing test fails, coverage's
``fail_under``, pytest told to make a warning an error. callboard never holds the code to less: these are the floor
under callboard.toml's rules (callboard/policy.py lays them under every gate an integration runs at), as
callboard.toml's are the floor under callboard.local.toml's. The Previews have none: what fails on a release
the project doesn't ship on yet is held as each gate's table says. Nothing here is set in callboard: a row goes when its
tool, or the tool's setting, goes from the project.

    rows(root)   {kind: [{"name", "level", "n"?, "source", "tool"?, "unset"?}]}: by kind of integration, a row per rule the
                 tools hold, and per thing measured where no callboard.toml says (``unset``: coverage before the edits, a
                 check tool's findings as the code stands — callboard/measure.py)
    held(...)    the rows one integration is held to: the one list the page, the runs and guest mode all read
    table(rows)  the rows as a gate's table would say them ({"failures": "fail", "every_line": {"fail": 80}})
"""

from __future__ import annotations

import configparser
import json
import os
import tomllib

from callboard import memo


def _toml(root: str, name: str) -> dict:
    try:
        with open(os.path.join(root, name), "rb") as fh:
            return tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def _ini(root: str, name: str) -> configparser.ConfigParser:
    got = configparser.ConfigParser(interpolation=None)
    try:
        got.read(os.path.join(root, name), encoding="utf-8")
    except (OSError, configparser.Error):
        pass
    return got


def _table(data: object, *path: str) -> dict:
    for key in path:
        data = data.get(key) if isinstance(data, dict) else None
    return data if isinstance(data, dict) else {}


def fail_under(root: str) -> tuple[float, str] | None:
    """coverage.py's own bar (``fail_under``: the share of every line the tests must run), and where it's said."""
    v = _table(_toml(root, "pyproject.toml"), "tool", "coverage", "report").get("fail_under")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
        return float(v), "pyproject.toml"
    for name, section in ((".coveragerc", "report"), ("setup.cfg", "coverage:report"), ("tox.ini", "coverage:report")):
        ini = _ini(root, name)
        try:
            n = ini.getfloat(section, "fail_under")
        except (configparser.Error, ValueError):
            continue
        if n > 0:
            return n, name
    return None


def warnings_are_errors(root: str) -> str:
    """Where pytest is told a warning is an error (``filterwarnings``: an ``error`` of its own), "" where it isn't."""
    v = _table(_toml(root, "pyproject.toml"), "tool", "pytest", "ini_options").get("filterwarnings")
    if isinstance(v, str):
        v = v.splitlines()
    if isinstance(v, list) and any(str(x).strip() == "error" for x in v):
        return "pyproject.toml"
    for name, section in (("pytest.ini", "pytest"), ("tox.ini", "pytest"), ("setup.cfg", "tool:pytest")):
        ini = _ini(root, name)
        if ini.has_option(section, "filterwarnings") and any(x.strip() == "error" for x in ini.get(section, "filterwarnings").splitlines()):
            return name
    return ""


# The files that say a project keeps a check tool's settings of its own (beside tools.toml's ``config``, and a
# [tool.<id>] table in pyproject.toml or a key of that name in package.json): with one, the tool is the project's, and
# what it calls an error fails. A tool callboard brings on its own account holds nothing until a config says so.
OWN = {"ruff": (".ruff.toml",), "mypy": ("mypy.ini", ".mypy.ini"), "pyright": (), "flake8": ("tox.ini", "setup.cfg"),
       "eslint": ("eslint.config.js", "eslint.config.mjs", "eslint.config.cjs", "eslint.config.ts", "eslint.config.mts", "eslint.config.cts", ".eslintrc", ".eslintrc.json", ".eslintrc.js", ".eslintrc.cjs", ".eslintrc.yml"),
       "stylelint": (".stylelintrc", ".stylelintrc.json", ".stylelintrc.js", ".stylelintrc.cjs", ".stylelintrc.yml", "stylelint.config.js", "stylelint.config.mjs", "stylelint.config.cjs"),
       "htmlvalidate": (".htmlvalidate.json", ".htmlvalidate.js", ".htmlvalidate.cjs"), "typescript": ("tsconfig.json", "jsconfig.json"),
       "editorconfig": (".editorconfig",),
       "prettier": (".prettierrc", ".prettierrc.json", ".prettierrc.json5", ".prettierrc.yaml", ".prettierrc.yml", ".prettierrc.toml", ".prettierrc.js", ".prettierrc.cjs",
                    ".prettierrc.mjs", "prettier.config.js", "prettier.config.cjs", "prettier.config.mjs"),
       "shellcheck": (".shellcheckrc",), "actionlint": (".github/actionlint.yaml", ".github/actionlint.yml")}
PACKAGE_KEYS = {"prettier": ("prettier",), "eslint": ("eslintConfig",), "stylelint": ("stylelint",), "htmlvalidate": ("htmlvalidate", "html-validate")}   # (html-validate's: as callboard/webcheck.py reads it, and by the tool's own name)
SECTIONS = {"flake8": "flake8"}   # (in tox.ini or setup.cfg: only with its section)
REQUIRES = ("pyproject.toml", "requirements.txt", "requirements-dev.txt", "setup.cfg", "setup.py", "package.json", "go.mod")


def own_settings(root: str, tool: str, config: str = "") -> str:
    """The project file that holds that check tool's settings ("" where the project keeps none of its own)."""
    import json
    for name in dict.fromkeys([config, *OWN.get(tool, ())]):
        if not name or not os.path.isfile(os.path.join(root, name)):
            continue
        if name == "pyproject.toml":
            continue
        if name == "package.json":
            try:
                with open(os.path.join(root, name), encoding="utf-8") as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                data = {}
            if isinstance(data, dict) and any(key in data for key in PACKAGE_KEYS.get(tool, (tool,))):
                return name
            continue
        if name in ("tox.ini", "setup.cfg"):
            if _ini(root, name).has_section(SECTIONS.get(tool, tool)):
                return name
            continue
        return name
    if tool == "typescript":   # (a config named for what it builds: tsconfig.server.json, as callboard/webcheck.py finds it)
        from callboard import policy
        try:
            named = sorted(n for n in os.listdir(root) if policy.is_tsconfig(n))
        except OSError:
            named = []
        if named:
            return named[0]
    return "pyproject.toml" if _table(_toml(root, "pyproject.toml"), "tool", tool) else ""


def tools_held(root: str) -> dict[str, str]:
    """{a tool of callboard's that runs checks: the project files that hold its checkers' settings}: only those with any."""
    from callboard import catalog, checks
    pins, out = checks.tools(), {}
    for e in catalog.catalog().values():
        m = e.get("kind") == "checks" and __import__("re").search(r"callboard tool (\w+)", e.get("cmd") or "")
        if not m:
            continue
        said = [f"{w} ({(pins.get(t) or {}).get('name') or t})" for t in e.get("tools") or [] for w in [own_settings(root, t, (pins.get(t) or {}).get("config") or "")] if w]
        if said:
            out[m.group(1)] = " · ".join(said)
    return out


@memo.kept
def rows(root: str) -> dict[str, list[dict]]:
    """What the project itself holds, by kind of integration: a row per rule ({"name", "level", "n" (a number's),
    "source"}). Every row is read from the project (its tests, a tool's settings it keeps, a file of its requirements) or
    measured from it (``unset``); nothing holds on callboard's own say."""
    from callboard import install
    tests: list[dict] = []
    out: dict[str, list[dict]] = {"tests": tests, "checks": [], "previews": []}
    suites = install.unit_found(root)
    if suites:   # (tests the project set up are its own rule: they have to pass)
        said = "the project's tests · " + ", ".join(x["what"] for x in suites.values())
        tests.append({"name": "failures", "level": "fail", "source": said})
        # (nothing under the Previews: a test that fails on what comes next — a release the project doesn't ship on yet —
        # is held as each gate says, a failure at one, a note at another; never the project's own rule that its tests pass)
    where = warnings_are_errors(root)
    if where:
        tests.append({"name": "warnings", "level": "fail", "source": f"{where} · filterwarnings = error"})
    # (a tool of callboard's: a row for the integrations that run it alone — ``tool``)
    for tool, said in tools_held(root).items():
        out["checks"].append({"name": "errors", "level": "fail", "tool": tool, "source": said})
    needs = [n for n in REQUIRES if os.path.isfile(os.path.join(root, n))]
    if needs:   # (what the project says it needs to run: this computer without it is the project's own finding)
        out["checks"].append({"name": "errors", "level": "fail", "tool": "envcheck", "source": " · ".join(needs)})
        out["checks"].append({"name": "warnings", "level": "warn", "tool": "envcheck", "source": " · ".join(needs)})
    # a check tool's findings, for a project with no callboard.toml (``unset``): nothing asks them of the code, so they're
    # said, never failed — information, beside what its settings were measured to meet (callboard/measure.py). Only
    # where no settings of the project's own hold the tool's errors already
    from callboard import measure
    for tool in measure.RUNNERS:
        said = measure.summary(root, tool)
        for name in ("errors", "warnings", "information"):
            if not any(r["name"] == name and r.get("tool") == tool for r in out["checks"]):
                out["checks"].append({"name": name, "level": "info", "tool": tool, "source": said, "unset": True})
    # coverage: the project's own bar where it sets one; and, for a project with no callboard.toml (``unset``: one that
    # has it holds coverage to that file's rules, so its bar doesn't creep up with each run), edits never under what its
    # own tests reached before them (callboard/coverage.py's unedited: every line's share, and each file's)
    lines, each = unedited_said(root)
    out["coverage"] = [{"name": "unedited_every_line", "level": "warn", "source": lines, "unset": True},
                       {"name": "unedited_each_file", "level": "warn", "source": each, "unset": True}]
    bar = fail_under(root)
    if bar:
        out["coverage"].append({"name": "every_line", "level": "fail", "n": bar[0], "source": f"{bar[1]} · fail_under = {bar[0]:g}"})
    return out


def unedited_said(root: str) -> tuple[str, str]:
    """The unedited floors' numbers (callboard/unedited.py's, the same the Coverage block holds edits to): every line's
    share, and the lowest file's (each file is held to its own; a new one to the lowest)."""
    from callboard import unedited
    got = unedited.newest(root, unedited.path(root))
    if not got:
        said = unedited_why(root)
        return said, said
    files = got[1].get("files") or {}
    return f"{got[1].get('every_line', 0):.1f}%", (f"{min(files.values()):.1f}%" if files else "no files")


def unedited_why(root: str) -> str:
    """Why there's no number for the unedited code yet, as Baseline says it: "measured on the first run" where its tests
    have saved no coverage here; else what stood in the way — the tests failing (no coverage kept from a failed run), a
    language's tests that saved none and why, or no commit to measure; else that Coverage's next run measures it (on a
    copy of the commit before the edits, where the code is edited: callboard/coverage.py)."""
    from callboard import home, unedited
    folder = home.cache(root)
    saved = []
    try:
        names = sorted(n for n in os.listdir(folder) if n == "coverage.json" or (n.startswith("coverage-") and n.endswith(".json") and n != "coverage-unedited.json"))
    except OSError:
        names = []
    for name in names:
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as fh:
                one = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(one, dict):
            saved.append(one)
    if not saved:
        return "measured on the first run"
    if not any(x.get("hit") or x.get("files") for x in saved):   # (nothing reached was kept: why)
        if any(x.get("tests") == "failed" for x in saved):
            return "not yet: the tests failed on their last run, and a failed run keeps no coverage"
        why = next((str(x["why"]) for x in saved if x.get("why")), "")
        if why:
            return f"not yet: {why}"
    at = unedited.head(root)
    if not at:
        return "not yet: there's no commit to measure the code before the edits on"
    return f"not yet: Coverage runs the tests on {at[:7]}, the code before the edits, on its next run"


def held(found: dict[str, list[dict]], kind: str, cmd: str, settings: dict, configured: bool = False) -> list[dict]:
    """The rows that hold for one integration (of ``kind``, run by ``cmd``, its schema's ``settings``): its kind's, the
    ones for a tool only where it runs that tool, only rules its schema has, and those for a project with no
    callboard.toml (``unset``) only where it has none (``configured`` False: defaults mode, or the local file alone). What the Rules page's Baseline shows and
    what every run lays under the file's rules (callboard/policy.py), and guest mode's (callboard/install.py): one list."""
    from callboard import policy
    return [r for r in found.get(kind, []) if (not r.get("tool") or policy.runs_tool(cmd, r["tool"])) and not (configured and r.get("unset"))
            and r["name"] in settings and settings[r["name"]].kind in policy.RULE_KINDS]


def table(found: list[dict]) -> dict:
    """The rows as a gate's table says them."""
    out: dict = {}
    for r in found:
        if "n" in r:
            out.setdefault(r["name"], {})[r["level"]] = r["n"]
        else:
            out[r["name"]] = r["level"]
    return out
