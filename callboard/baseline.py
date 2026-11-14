"""The baseline: what the project's own tools already hold, read from their config files.

A project that had tests and checks before callboard has standards of its own: a failing test fails, coverage's
``fail_under``, pytest told to make a warning an error. callboard never holds the code to less: these are the floor
under callboard.toml's rules (callboard/policy.py lays them under every gate an integration runs at), as
callboard.toml's are the floor under callboard.local.toml's. Nothing here is set in callboard: a row goes when its
tool, or the tool's setting, goes from the project.

    rows(root)   {kind: [{"name", "level", "n"?, "source"}]}: by kind of integration, a row per rule the tools hold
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
    out: dict[str, list[dict]] = {"tests": tests, "checks": [{"name": "errors", "level": "fail", "source": "the tools, always"}]}
    bar = fail_under(root)
    if bar:
        out["coverage"] = [{"name": "every_line", "level": "fail", "n": bar[0], "source": f"{bar[1]} · fail_under = {bar[0]:g}"}]
    return out


def table(found: list[dict]) -> dict:
    """The rows as a gate's table says them."""
    out: dict = {}
    for r in found:
        if "n" in r:
            out.setdefault(r["name"], {})[r["level"]] = r["n"]
        else:
            out[r["name"]] = r["level"]
    return out
