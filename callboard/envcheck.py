#!/usr/bin/env python3
"""Environment: whether this computer has what the project's checks and tests need, each gap said with what fixes it,
so a test never comes back inconclusive for want of something nobody was told about.

    callboard tool envcheck

Through callboard/checks.py, as every check says it: what's missing or the wrong version one line each, then the result line.

* Python: the project's Python (its .venv's, where it has one; else the one running this) against the version the project
  supports (pyproject.toml's [project] requires-python, else pyrightconfig.json's pythonVersion). Older is an error (the
  code is written for a newer one); a .venv that can't run is an error.
* Packages: the project's development packages (pyproject.toml's [dependency-groups] dev, PEP 735) in that Python, each at
  a version its requirement takes. One missing or the wrong version is a warning: ``callboard install-missing`` installs them into
  .venv (making it where there's none).
* Node: the Node the project asks for (.nvmrc, .node-version, .tool-versions, package.json's volta or engines:
  callboard/nodever.py), and which Node on this computer its Node code runs on. None here that it takes is a warning,
  with what installs one (Homebrew's node@N, else nvm's).
* Commands: each integration's ``requires`` (callboard.toml) on the PATH: a warning for each that isn't (a command is the
  computer's to install: callboard install-missing can't).
* Test needs: what the last whole run of the tests was missing (callboard/needs.py, kept by callboard/unittests.py): a
  warning each, with what installs it.

Exit codes are callboard/policy.py's, through checks.run (0 all here, 4 warnings, 1 an error held as fail).
"""

import json
import os
import re
import subprocess
import sys
import tomllib

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the code a check reads)
from callboard import checks, needs, nodever, plan, policy  # noqa: E402 — the check tools' shared code; what the tests were missing; the Node asked for; .venv; callboard.toml
from callboard.checks import Check, Finding, Outcome  # noqa: E402
from callboard.progress import counted  # noqa: E402 — the dev tools' words for a count

PYPROJECT = "pyproject.toml"
PYRIGHT = "pyrightconfig.json"
FIX = "callboard install-missing"
UNTOUCHED = "nothing else changes"   # (what the fix leaves alone, said so a warning's fix is never a fright: callboard, its settings and your code)


# ---------------------------------------------------------------- versions and requirements
def vt(version: str) -> tuple[int, ...]:
    """A version's release numbers ("3.15.0rc1" → (3, 15, 0)): enough to compare a requirement's."""
    out = []
    for part in version.strip().split("."):
        m = re.match(r"\d+", part)
        if not m:
            break
        out.append(int(m.group()))
        if m.end() < len(part):
            break
    return tuple(out)


def _cmp(a: tuple[int, ...], b: tuple[int, ...]) -> int:
    n = max(len(a), len(b))
    a, b = a + (0,) * (n - len(a)), b + (0,) * (n - len(b))
    return (a > b) - (a < b)


def satisfies(version: str, spec: str) -> bool:
    """Whether ``version`` meets a requirement's specifier (PEP 440's: ``>=9``, ``==3.15.*``, ``~=1.4``, ``!=2.0``,
    several with commas); an empty one takes any version."""
    have = vt(version)
    for clause in (c.strip() for c in spec.split(",") if c.strip()):
        m = re.match(r"(~=|===|==|!=|>=|<=|>|<)\s*(\S+)$", clause)
        if not m:
            continue
        op, want = m.groups()
        if want.endswith(".*"):
            pre = vt(want[:-2])
            same = have[:len(pre)] == pre
            if (op == "==" and not same) or (op == "!=" and same):
                return False
            continue
        w, c = vt(want), _cmp(have, vt(want))
        if op == "~=":
            ok = c >= 0 and have[:max(1, len(w) - 1)] == w[:max(1, len(w) - 1)]
        else:
            ok = {"==": c == 0, "===": version.strip() == want, "!=": c != 0, ">=": c >= 0, "<=": c <= 0, ">": c > 0, "<": c < 0}[op]
        if not ok:
            return False
    return True


def _line(path: str, needle: str) -> int:
    """The line of ``path`` (from the project's root) where ``needle`` first is; 0 where it isn't."""
    try:
        with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
            return next((n for n, x in enumerate(fh, 1) if needle in x), 0)
    except OSError:
        return 0


def pyproject() -> dict:
    """The project's pyproject.toml, {} where it has none (or it can't be read)."""
    try:
        with open(os.path.join(ROOT, PYPROJECT), "rb") as fh:
            return tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def supported() -> tuple[str, str, int]:
    """The Python version the project supports, as a specifier, with where it says so (file, line): pyproject.toml's
    requires-python, else pyrightconfig.json's pythonVersion (the version its code is checked as: that one or newer).
    ("", "", 0) where neither says."""
    spec = str((pyproject().get("project") or {}).get("requires-python") or "")
    if spec:
        return spec, PYPROJECT, _line(PYPROJECT, "requires-python")
    try:
        with open(os.path.join(ROOT, PYRIGHT), encoding="utf-8") as fh:
            text = re.sub(r"^\s*//.*$", "", fh.read(), flags=re.M)   # (pyright's JSON takes // comments)
        version = str(json.loads(text).get("pythonVersion") or "")
    except (OSError, ValueError, AttributeError):
        version = ""
    return (f">={version}", PYRIGHT, _line(PYRIGHT, "pythonVersion")) if version else ("", "", 0)


def dev_requirements() -> list[tuple[str, str, int]]:
    """The development packages, pyproject.toml's [dependency-groups] dev (PEP 735, its include-groups followed): each
    (name, specifier, line). A requirement whose marker is for another platform or Python is still listed: pip judges it."""
    groups = pyproject().get("dependency-groups") or {}
    out: list[tuple[str, str, int]] = []
    seen: set[str] = set()

    def walk(group: str):
        if group in seen:
            return
        seen.add(group)
        for item in groups.get(group) or []:
            if isinstance(item, dict) and item.get("include-group"):
                walk(str(item["include-group"]))
            elif isinstance(item, str):
                m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*([^;]*)", item)
                if m:
                    out.append((m.group(1), m.group(3).strip().strip("()"), _line(PYPROJECT, item)))
    walk("dev")
    return out


def python() -> tuple[str, str, str]:
    """The project's Python: (its command, its .venv folder or "", what's wrong with that .venv or "")."""
    where = plan.venv(ROOT)
    if where:
        broken = plan.venv_broken(where)
        return os.path.join(where, "bin", "python"), where, broken
    return sys.executable, "", ""


def installed(exe: str, names: list[str]) -> dict[str, str]:
    """The version of each package installed in that Python ("" where it isn't)."""
    code = ("import importlib.metadata as m, json, sys\nout = {}\nfor n in sys.argv[1:]:\n    try:\n        out[n] = m.version(n)\n"
            "    except m.PackageNotFoundError:\n        out[n] = ''\nprint(json.dumps(out))")
    try:
        got = subprocess.run([exe, "-c", code, *names], capture_output=True, text=True, timeout=60)
        return json.loads(got.stdout) if got.returncode == 0 else dict.fromkeys(names, "")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return dict.fromkeys(names, "")


def version_of(exe: str) -> str:
    """That Python's version ("" where it can't run)."""
    if exe == sys.executable:
        return ".".join(map(str, sys.version_info[:3]))
    try:
        got = subprocess.run([exe, "-c", "import sys; print('.'.join(map(str, sys.version_info[:3])))"], capture_output=True, text=True, timeout=60)
        return got.stdout.strip() if got.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def missing_last() -> list[dict]:
    """What the last whole run of the tests was missing (this project's own record, callboard/needs.py's saved_path):
    each {"what", "kind", "tests"}."""
    try:
        with open(needs.saved_path(ROOT), encoding="utf-8") as fh:
            got = json.load(fh).get("missing") or []
        return [m for m in got if isinstance(m, dict) and m.get("what")]
    except (OSError, ValueError, AttributeError):
        return []


# ---------------------------------------------------------------- the checks
def python_check() -> Outcome:
    """The project's Python, against the version it supports."""
    exe, where, broken = python()
    name = os.path.basename(where)
    if broken:
        return Outcome("Python", "", [Finding("Python", where and os.path.relpath(os.path.join(where, "pyvenv.cfg"), ROOT), 0, 0, "error",
                                              f"{broken} ('{FIX}' makes it again)", "venv")], facts=[f"{name} can't run"])
    have = version_of(exe)
    spec, src, line = supported()
    found = []
    if spec and have and not satisfies(have, spec):
        found.append(Finding("Python", src, line, 0, "error", f"Python {have} runs the project here ({name or sys.executable}), "
                             f"but it supports {spec}: install a Python that does, then '{FIX}'", "version"))
    return Outcome("Python", have, found, facts=[f"Python {have or '?'}" + (f" in {name}" if where else "") + (f" (supports {spec})" if spec else "")])


def packages_check() -> Outcome:
    """The development packages, in the project's Python."""
    reqs = dev_requirements()
    if not reqs:
        return Outcome("Packages", "", [], facts=["no development packages listed"])
    exe, where, broken = python()
    if broken:
        return Outcome("Packages", "", None, "the project's .venv can't run: see Python")
    have = installed(exe, [n for n, _, _ in reqs])
    found = []
    for name, spec, line in reqs:
        got = have.get(name, "")
        if not got:
            found.append(Finding("Packages", PYPROJECT, line, 0, "warning", f"{name} isn't installed in {os.path.basename(where) or 'this Python'}: '{FIX}' installs it"
                                 + ("" if where else " into a .venv of the project's"), "missing"))
        elif spec and not satisfies(got, spec):
            found.append(Finding("Packages", PYPROJECT, line, 0, "warning", f"{name} {got} is installed, but the project wants {name}{spec}: '{FIX}' installs it", "version"))
    return Outcome("Packages", "", found, facts=[f"{len(reqs) - len(found)} of {counted(len(reqs), 'development package')} here"])


def node_check() -> Outcome:
    """The Node the project asks for (callboard/nodever.py: .nvmrc, .node-version, .tool-versions, package.json's volta
    and engines), against the Nodes on this computer: the one its Node code runs on, or what installs one."""
    node, why = nodever.path_broken()
    broken = [Finding("Node", "", 0, 0, "warning", f"This computer's Node ({node}) can't run ({why}): {nodever.repair(node)}"
                      + (", or 'callboard install-missing' does" if nodever.brew_formula(node) else ""), "version")] if node else []
    got = nodever.pick(ROOT)
    if got is None:
        return Outcome("Node", "", broken, facts=["no Node version asked for"])
    w = got.wanted
    src = "package.json" if w.source.startswith("package.json") else w.source
    if not got.ok:
        return Outcome("Node", "", [Finding("Node", src, _line(src, '"node"' if src == "package.json" else "node") or 1, 0, "warning",
                                            f"{got.why[0].upper()}{got.why[1:]}", "version"), *broken], facts=[f"no Node {w.spec} here ({w.source})"])
    where = f" from {got.folder}" if got.folder else ""
    return Outcome("Node", nodever.dotted(got.version), broken, facts=[f"Node {nodever.dotted(got.version)}{where} ({w.source}: {w.spec})"])


def commands_check() -> Outcome:
    """Each integration's commands, on the PATH."""
    path = policy.find_file()
    if not path:
        return Outcome("Commands", "", [], facts=["no callboard.toml"])
    try:
        ints = policy.Config(path).integrations()
    except policy.ConfigError as e:
        return Outcome("Commands", "", None, f"callboard.toml: {e}")
    found = []
    for i in ints:
        for cmd in i.get("missing") or []:
            found.append(Finding("Commands", os.path.relpath(path, ROOT), _line(os.path.relpath(path, ROOT), f"[integrations.{i['id']}]"), 0, "warning",
                                 f"{i['title']} needs {cmd}, which isn't installed on this computer", "requires"))
    wanted = {c for i in ints for c in i.get("requires") or []}
    gone = {c for i in ints for c in i.get("missing") or []}
    return Outcome("Commands", "", found, facts=[f"{len(wanted - gone)} of {counted(len(wanted), 'command')} here"] if wanted else ["no commands required"])


def needs_check() -> Outcome:
    """What the last whole run of the tests was missing."""
    gone = missing_last()
    found = []
    for m in gone:
        what, kind, tests = str(m["what"]), str(m.get("kind") or ""), list(m.get("tests") or [])
        if here_now(what, kind):
            continue   # (put here since: the next run of the tests says so for itself)
        fix = "install it on this computer" if kind == "command" else f"'{FIX}' {'downloads' if kind == 'tool' else 'installs'} it ({UNTOUCHED})"
        found.append(Finding("Test needs", "", 0, 0, "warning",
                             f"{counted(len(tests), 'test')} didn't run: {'they need' if len(tests) != 1 else 'it needs'} {what} ({kind}): {fix}", kind))
    return Outcome("Test needs", "", found, facts=[counted(len(found), "test need") + " missing" if found else "every test's needs met"])


def here_now(what: str, kind: str) -> bool:
    """Whether a need the tests were missing is met now: a package in the project's Python, a tool fetched, a command on
    the PATH."""
    if kind == "package":   # (a test's package is named as it's imported: found as the test finds it, in the project's Python)
        exe, _, broken = python()
        if broken:
            return False
        try:
            return subprocess.run([exe, "-c", "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec(sys.argv[1]) else 1)", what],
                                  capture_output=True, timeout=60).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False
    return not needs.met(tool=what) if kind == "tool" else not needs.met(command=what) if kind == "command" else False


def main() -> int:
    """``callboard tool envcheck``: each check, and the result said."""
    todo = [Check("Python", python_check), Check("Packages", packages_check), *([Check("Node", node_check)] if nodever.wanted(ROOT) or nodever.path_broken()[0] else []),   # (Node: where the project asks for one, or the PATH's can't run)
            Check("Commands", commands_check), Check("Test needs", needs_check)]
    return checks.run(todo, bar="env")


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool envcheck", options=())
    sys.exit(main() if _rc is None else _rc)
