"""The baseline: what the project's own tools already hold, read from their config files.

A project that had tests and checks before callboard has standards of its own: a failing test fails, coverage's
``fail_under``, pytest told to make a warning an error. callboard never holds the code to less: these are the floor
under callboard.toml's rules (callboard/policy.py lays them under every gate an integration runs at), as
callboard.toml's are the floor under callboard.local.toml's. Nothing here is set in callboard: a row goes when its
tool, or the tool's setting, goes from the project.

    rows(root)   {kind: [{"name", "level", "n"?, "source", "tool"?}]}: by kind of integration, a row per rule the tools hold
    held(...)    the rows one integration is held to: the one list the page, the runs and guest mode all read
    table(rows)  the rows as a gate's table would say them ({"failures": "fail", "every_line": {"fail": 80}})
"""

from __future__ import annotations

import configparser
import os
import tomllib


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


def _table(data: dict, *path: str) -> dict:
    for key in path:
        data = data.get(key) if isinstance(data, dict) else None   # type: ignore[assignment]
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


def rows(root: str) -> dict[str, list[dict]]:
    """What the project's tools hold, by kind of integration: a row per rule ({"name", "level", "n" (a number's), "source"})."""
    tests: list[dict] = [{"name": "failures", "level": "fail", "source": "the test runner, always"}]
    where = warnings_are_errors(root)
    if where:
        tests.append({"name": "warnings", "level": "fail", "source": f"{where} · filterwarnings = error"})
    out: dict[str, list[dict]] = {"tests": tests, "checks": [{"name": "errors", "level": "fail", "source": "the tools, always"}],
                                  "previews": [{"name": "failures", "level": "fail", "source": "the test runner, always"}]}
    # (a tool of callboard's: a row for the integrations that run it alone — ``tool``. What the project needs to run its
    # own tests at all, and a test that couldn't run: neither is a pass, the run can't say)
    tests.append({"name": "missing", "level": "warn", "tool": "unittests", "source": "a test that can't run here, always"})
    out["checks"].append({"name": "warnings", "level": "warn", "tool": "envcheck", "source": "the project's own requirements, always"})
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
        said = "measured on the first run"
        return said, said
    files = got[1].get("files") or {}
    return f"{got[1].get('every_line', 0):.1f}%", (f"{min(files.values()):.1f}%" if files else "no files")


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
