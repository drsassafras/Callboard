#!/usr/bin/env python3
"""Build Validation, as GitHub runs it: what builds and ships the app, checked — the shell script (ShellCheck on
bin/callboard), the workflows (actionlint on .github/workflows, with ShellCheck on each step's script) and the Dockerfile
(hadolint, .hadolint.yaml), each at its version in dev/tools.toml; and callboard's own Install scripts check: each npm,
pnpm, yarn or npx install the build files or the code run, held to --ignore-scripts (install_scripts).

    callboard tool buildcheck

All three run through callboard/checks.py, the code every check tool shares: each fetched at its version the first time (into
~/.cache/dionysus/tools/), what they find said one way (file:line:column - severity: message (Tool CODE)), then the
result line every dev tool says ("0 ShellCheck findings · 0 actionlint findings · 0 hadolint findings"). On callboard's board
(CALLBOARD_PROGRESS=feed: its Build Validation section) its bar is the files checked. Every finding counts, ShellCheck's
and hadolint's notes and style too: they're kept at zero, fixed in the code; a rule wrong for a line says so there
(``# shellcheck disable=SC… — why``), and a rule is only turned off (.hadolint.yaml) with the maintainer's say. Exit 0
clean, 1 something found, else one of them couldn't run.
"""

import json
import os
import re
import sys

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the code a check reads)
from callboard import checks, toolsettings  # noqa: E402 — the check tools' shared code, and the tools' own settings layer by layer
from callboard.checks import Check, Finding, Outcome  # noqa: E402


def shell_scripts() -> list[str]:
    """Every shell script the project has: a file named .sh or .bash, or one whose first line says sh or bash runs it."""
    out = []
    for f in checks.project_files("*"):
        try:
            with open(os.path.join(ROOT, f), "rb") as fh:
                first = fh.readline(80)
        except OSError:
            continue
        if f.endswith((".sh", ".bash")) or re.match(rb"#!.*\b(ba)?sh\b", first):
            out.append(f)
    return out


SCRIPTS = shell_scripts()   # (the project's shell scripts, every one there is)
WORKFLOWS = os.path.join(".github", "workflows")
DOCKERFILES = checks.project_files("Dockerfile*")
HADOLINT_CONFIG = ".hadolint.yaml"
LEVELS = {"error": "error", "warning": "warning", "info": "information", "style": "information"}


def shellcheck_findings(got: dict) -> list[Finding]:
    """ShellCheck's json1 output as findings: each comment, at its level."""
    return [Finding("ShellCheck", c.get("file", ""), int(c.get("line") or 0), int(c.get("column") or 0),
                    LEVELS.get(c.get("level", ""), "warning"), str(c.get("message", "")), f"SC{c.get('code')}")
            for c in got.get("comments") or []]


ELSEWHERE = re.compile(rb"""^\s*(?:(?:source|\.)\s+["']?|\#\s*shellcheck\s[^\n]*\bsource(?:-path)?=["']?)(?!/dev/null\b)(?:/|~|\.\./|\.\.["'\s])""", re.M)   # (source=/dev/null: no file at all, ShellCheck's own way to say don't look)
RC_NAMES = (".shellcheckrc", "shellcheckrc")


def shellcheck_reads(cmd: list[str], laid: list[str]) -> str:
    """Everything a run of ShellCheck over the project's scripts reads, as one word (checks.reads): its command (its
    version in it), the flags laid over (a settings file of the run's by what's in it, not its name), SHELLCHECK_OPTS,
    each script by what's in it, every other file of the project a script might source and each .shellcheckrc it
    could find (the scripts' folders and those above them, the user's own) by size and time. "" where a script names
    a file outside the project to source or to look in (a path from the root, the home folder, or the folder above;
    not /dev/null, which is none): what's there isn't known from here, and ShellCheck is run."""
    import hashlib
    said: list[object] = [cmd, "--format=json1", "--external-sources", os.environ.get("SHELLCHECK_OPTS", "")]
    for flag in laid:   # (a file of the run's own, named anew each run: what it holds)
        name = flag.partition("=")[2]
        try:
            with open(os.path.join(ROOT, name), "rb") as fh:
                said.append((flag.partition("=")[0], hashlib.sha256(fh.read()).hexdigest()) if name else flag)
        except OSError:
            said.append(flag)
    for f in SCRIPTS:
        try:
            with open(os.path.join(ROOT, f), "rb") as fh:
                if ELSEWHERE.search(fh.read()):
                    return ""
        except OSError:
            return ""
    folders = {os.path.dirname(os.path.join(os.path.realpath(ROOT), f)) for f in SCRIPTS}
    above: set[str] = set()
    for start in folders:
        folder = start
        while folder not in above:
            above.add(folder)
            folder = os.path.dirname(folder)
    config = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    rcs = [os.path.join(d, n) for d in sorted(above) for n in RC_NAMES] + [os.path.expanduser("~/.shellcheckrc"), os.path.join(config, "shellcheckrc")]
    return checks.reads(said, list(SCRIPTS), [f for f in checks.project_files("*") if f not in SCRIPTS and not os.path.basename(f).startswith(".callboard-")] + rcs)   # (not a settings file of a run's own: toolsettings.laid_file)


def shellcheck(laid: list[str] | None = None) -> Outcome:
    """ShellCheck run over the project's shell scripts; ``laid``: what callboard's layers change of its settings, as
    its own flags (a .shellcheckrc of the run's, the project's with the layers laid over it; its severity)."""
    version = checks.version("shellcheck")
    cmd, why = checks.command("shellcheck")
    if not cmd:
        return Outcome("ShellCheck", version, None, why)
    got, run = checks.json_out([*cmd, "--format=json1", "--external-sources", *(laid or []), *SCRIPTS],
                               kept=("shellcheck", lambda: shellcheck_reads(cmd, laid or [])))
    if not isinstance(got, dict) or run.returncode not in (0, 1):
        return Outcome("ShellCheck", version, None, f"ShellCheck didn't run: {checks.last_line(run)}")
    return Outcome("ShellCheck", version, shellcheck_findings(got))


def actionlint_findings(got: list) -> list[Finding]:
    """actionlint's JSON output as findings, each an error."""
    return [Finding("actionlint", f.get("filepath", ""), int(f.get("line") or 0), int(f.get("column") or 0), "error",
                    str(f.get("message", "")), str(f.get("kind", ""))) for f in got]


def actionlint(over: dict | None = None) -> Outcome:
    """actionlint run over the project's GitHub workflows, each step's script checked by ShellCheck where it's there.
    ``over``: its settings callboard's layers set, laid over the project's .github/actionlint.yaml for this run."""
    version = checks.version("actionlint")
    cmd, why = checks.command("actionlint")
    if not cmd:
        return Outcome("actionlint", version, None, why)
    sc, why = checks.command("shellcheck")   # (each step's script checked as ShellCheck checks bin/callboard)
    if not sc:
        return Outcome("actionlint", version, None, why)
    laid = ""
    if over:   # (mine and my standard's, added to the project's own settings: a file of the run's, taken away after)
        import tempfile
        fd, laid = tempfile.mkstemp(prefix="callboard-actionlint-", suffix=".yaml")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(toolsettings.actionlint_laid(ROOT, over))
    try:
        got, run = checks.json_out([*cmd, "-format", "{{json .}}", "-shellcheck", sc[0], "-pyflakes", "", *(["-config-file", laid] if laid else [])])
    finally:
        if laid:
            os.unlink(laid)
    if not isinstance(got, list) or run.returncode not in (0, 1):
        return Outcome("actionlint", version, None, f"actionlint didn't run: {checks.last_line(run)}")
    return Outcome("actionlint", version, actionlint_findings(got))


HADOLINT_GRADES = ("error", "warning", "info", "style")   # (hadolint's own, most serious first)


def hadolint_findings(got: list, fails: str = "warning") -> list[Finding]:
    """hadolint's JSON output as findings. ``fails``: its failure-threshold, the least serious grade that counts
    against the Dockerfile — one at or above it is held as a warning (an error as an error), one below it only listed."""
    bar = HADOLINT_GRADES.index(fails) if fails in HADOLINT_GRADES else 1

    def level(grade: str) -> str:
        if grade not in HADOLINT_GRADES:
            return "warning"
        return "information" if HADOLINT_GRADES.index(grade) > bar else "error" if grade == "error" else "warning"
    return [Finding("hadolint", f.get("file", ""), int(f.get("line") or 0), int(f.get("column") or 0),
                    level(str(f.get("level", ""))), str(f.get("message", "")), str(f.get("code", ""))) for f in got]


def hadolint(laid: str = "", fails: str = "warning") -> Outcome:
    """hadolint run over the project's Dockerfiles, with the project's own config where it has one; ``laid``: a config
    of the run's in its place (the project's with callboard's layers laid over it); ``fails``: its failure-threshold,
    with the layers."""
    version = checks.version("hadolint")
    cmd, why = checks.command("hadolint")
    if not cmd:
        return Outcome("hadolint", version, None, why)
    config = ["--config", laid] if laid else ["--config", HADOLINT_CONFIG] if os.path.isfile(os.path.join(ROOT, HADOLINT_CONFIG)) else []
    got, run = checks.json_out([*cmd, *config, "--format", "json", "--no-color", *DOCKERFILES])
    if not isinstance(got, list) or run.returncode not in (0, 1):
        return Outcome("hadolint", version, None, f"hadolint didn't run: {checks.last_line(run)}")
    return Outcome("hadolint", version, hadolint_findings(got, fails))


# ---------------------------------------------------------------- install scripts: what an install of npm packages runs
# npm, pnpm and yarn run each package's preinstall, install and postinstall as it's installed, every package under it
# too, and npx installs what it runs the same way: a compromised or typosquatted dependency's code runs on whoever runs
# the install. Each install the project runs is held to --ignore-scripts (pnpm and yarn take it too), or to
# npm_config_ignore_scripts set for it, unless the project's own settings turn them off for every install.
# Only a command is read, never prose about one: in the build files (shell scripts, Dockerfiles, Makefiles, workflows)
# a command where a command starts, quoted text and comments left out; in package.json its scripts; in code a command
# as a list of its words (["npm", "install", …], as a subprocess runs it). The tests are left out: a test names the
# commands it checks.
TOOLS = r"(?:npm|pnpm)\s+(?:install|i|ci|add|update|up|exec|x|dlx)\b|yarn(?:\s+(?:install|add|dlx)\b|\s*$|\s*[;&|)])|npx\s"
AT_START = re.compile(r"(?:^|&&|\|\||[;|(`]|\$\(|\b(?:then|do|else|sudo|exec|RUN|run:)\s)\s*(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)*(" + TOOLS + ")")
IN_CODE = re.compile(r"""[\[(]\s*["'](npm|pnpm|yarn|npx)["']\s*,\s*+(?!["'](?:npm|pnpm|yarn|npx|node)["'])["']?([\w-]*)""")
OFF = re.compile(r"--ignore-scripts\b|npm_config_ignore_scripts|ignore-scripts\s*=\s*true|enableScripts\s*:\s*false", re.I)
RUNS_ONLY = re.compile(r"\bnpx\s+(?:--no-install|--no)\b|[\"']npx[\"']\s*,\s*[\"']--no(?:-install)?[\"']")   # (npx told to run only what's installed already)
INSTALLS = {"npm": ("install", "i", "ci", "add", "update", "up", "exec", "x"), "pnpm": ("install", "i", "add", "update", "up", "dlx"), "yarn": ("install", "add", "dlx", "")}   # (the words that install; npx installs whatever it runs)
SHELL_FILES = ("*.sh", "*.bash", "Dockerfile*", "Makefile", "*.mk")
CODE_FILES = ("*.py", "*.js", "*.mjs", "*.cjs", "*.ts", "*.rb")
TEST_FOLDERS = ("tests", "test", "__tests__", "spec")
TEST_NAME = re.compile(r"^test_.*\.py$|_test\.(?:py|rb)$|\.(?:test|spec)\.[cm]?[jt]s$")
SCRIPTS_OFF_FILES = (".npmrc", ".yarnrc.yml", ".yarnrc")


def scripts_off_everywhere() -> str:
    """The project's own settings file that turns install scripts off for every install made in it ("" none):
    .npmrc's ignore-scripts=true (npm's and pnpm's), .yarnrc.yml's enableScripts: false."""
    for name in SCRIPTS_OFF_FILES:
        try:
            with open(os.path.join(ROOT, name), encoding="utf-8", errors="replace") as fh:
                if any(OFF.search(line) and not line.lstrip().startswith(("#", ";")) for line in fh):
                    return name
        except OSError:
            continue
    return ""


def install_files() -> list[str]:
    """What the Install scripts check reads: the build files (shell scripts, Dockerfiles, Makefiles, package.json), the
    GitHub workflows and the code, the tests and node_modules left out."""
    def left_out(path: str) -> bool:
        parts = path.split("/")
        return any(p in TEST_FOLDERS or p == "node_modules" for p in parts[:-1]) or bool(TEST_NAME.search(parts[-1]))
    files = {*SCRIPTS, *checks.project_files(*SHELL_FILES, "package.json", *CODE_FILES), *checks.project_files("*.yml", "*.yaml", under=(WORKFLOWS,))}
    return sorted(f for f in files if not left_out(f))


def _bare(line: str) -> str:
    """A shell line as its commands: what's quoted blanked out (a message's words aren't a command), and a comment
    taken away."""
    out, quote = [], ""
    for n, c in enumerate(line):
        if quote:
            out.append(" ")
            if c == quote and not (quote == '"' and n and line[n - 1] == "\\"):
                quote = ""
        elif c in "'\"":
            quote = c
            out.append(" ")
        elif c == "#" and (not n or line[n - 1].isspace()):
            break
        else:
            out.append(c)
    return "".join(out)


def _statement(lines: list[str], at: int) -> str:
    """The line at ``at`` with what continues it: a line ending in \\, or a bracket left open (a list of a command's
    words over lines), ten lines at most."""
    out, depth, n = [], 0, at
    while n < len(lines) and n < at + 10:
        out.append(lines[n])
        depth += lines[n].count("[") + lines[n].count("(") - lines[n].count("]") - lines[n].count(")")
        if not lines[n].rstrip().endswith("\\") and depth <= 0:
            break
        n += 1
    return " ".join(out)


def _finding(path: str, line: int, col: int, tool: str) -> Finding:
    return Finding("Install scripts", path, line, col, "warning",
                   f"{tool} runs the install scripts of every package it installs (and of their dependencies): add --ignore-scripts, "
                   "or turn them off for the whole project (ignore-scripts=true in .npmrc)", "install-scripts")


def _shell(path: str, lines: list[str]) -> list[Finding]:
    found = []
    for n, line in enumerate(lines):
        m = AT_START.search(_bare(line))
        if m and not OFF.search(_statement(lines, n)) and not RUNS_ONLY.search(line):
            found.append(_finding(path, n + 1, m.start(1) + 1, m.group(1).split()[0]))
    return found


def _package_json(path: str, lines: list[str]) -> list[Finding]:
    try:
        scripts = json.loads("\n".join(lines)).get("scripts") or {}
    except (ValueError, AttributeError):
        return []
    found = []
    for name, cmd in scripts.items() if isinstance(scripts, dict) else ():
        m = AT_START.search(str(cmd))
        if m and not OFF.search(str(cmd)) and not RUNS_ONLY.search(str(cmd)):
            at = next((n for n, line in enumerate(lines) if f'"{name}"' in line), 0)
            found.append(_finding(path, at + 1, 1, m.group(1).split()[0]))
    return found


def _code(path: str, lines: list[str]) -> list[Finding]:
    found = []
    for n, line in enumerate(lines):
        if line.lstrip().startswith(("#", "//")):
            continue
        for m in IN_CODE.finditer(line):
            tool, word = m.group(1), m.group(2)
            if (tool not in INSTALLS or word in INSTALLS[tool]) and not OFF.search(_statement(lines, n)) and not RUNS_ONLY.search(line):
                found.append(_finding(path, n + 1, m.start(1) + 1, tool))
    return found


def install_scripts_findings(paths: list[str]) -> list[Finding]:
    """Each install of npm packages in ``paths`` that runs their install scripts: a warning on its line."""
    found = []
    for path in paths:
        try:
            with open(os.path.join(ROOT, path), encoding="utf-8", errors="replace") as fh:
                lines = fh.read().splitlines()
        except OSError:
            continue
        name = os.path.basename(path)
        if name == "package.json":
            found += _package_json(path, lines)
        elif name.endswith(tuple(p[1:] for p in CODE_FILES)):
            found += _code(path, lines)
        else:
            found += _shell(path, lines)
    return found


def install_scripts(paths: list[str]) -> Outcome:
    """The Install scripts check, callboard's own (no tool to fetch): nothing found where the project's own settings turn
    install scripts off for every install."""
    if scripts_off_everywhere():
        return Outcome("Install scripts", "", [])
    return Outcome("Install scripts", "", install_scripts_findings(paths))


def main() -> int:
    """``callboard tool buildcheck``: each check the project has files for, run, and the result said."""
    workflows = checks.project_files("*.yml", "*.yaml", under=(WORKFLOWS,))
    # (each check only where the project has something for it: a project without a Dockerfile has no hadolint to run)
    tool_layers = toolsettings.run_layers(checks.tool_rules("buildcheck"), ROOT) if SCRIPTS or workflows or DOCKERFILES else []
    # (what mine and my standard's change of each tool's settings, laid over the project's: ShellCheck's and hadolint's
    # as a settings file of the run's own — their flags only ever add to their files — taken away after)
    files = {t: toolsettings.laid_file(ROOT, t, tool_layers) for t in (*(["shellcheck"] if SCRIPTS else []), *(["hadolint"] if DOCKERFILES else []))}
    sc = [*([toolsettings.LAID_FILE["shellcheck"].format(files["shellcheck"])] if files.get("shellcheck") else []), *toolsettings.flags("shellcheck", tool_layers)]
    todo = [Check("ShellCheck", lambda: shellcheck(sc), lambda: list(SCRIPTS))] if SCRIPTS else []
    al = toolsettings.overrides("actionlint", tool_layers)
    todo += [Check("actionlint", (lambda: actionlint(al)) if al else actionlint, lambda: workflows)] if workflows else []
    fails = str((toolsettings.in_effect(tool_layers).get("hadolint_fails") or {}).get("value") or "warning")
    todo += [Check("hadolint", lambda: hadolint(files.get("hadolint", ""), fails), lambda: list(DOCKERFILES))] if DOCKERFILES else []
    reads = install_files()   # (callboard's own check, no tool to fetch: where the project installs npm packages)
    todo += [Check("Install scripts", lambda: install_scripts(reads), lambda: reads)] if reads else []
    try:
        return checks.run(todo, bar="build", facts=None if todo else ["no shell script, workflow or Dockerfile to check"])
    finally:
        for laid in files.values():
            if laid:
                try:
                    os.unlink(os.path.join(ROOT, laid))
                except OSError:
                    pass


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool buildcheck", options=())
    sys.exit(main() if _rc is None else _rc)
