#!/usr/bin/env python3
"""``callboard setup``: what the Environment block (callboard/envcheck.py) says is missing, put here — only when asked
(by hand, or i on the board), never by a run of the checks on its own: it asks the internet and installs packages.

    callboard setup             # the project's .venv made (or made again), its development packages and what the tests were missing installed
    callboard setup --dry-run   # what it would do, and what it can't, said with nothing changed (exit 3: nothing missing; 4: only what you install)

Everything it would do is worked out first (plan_here), so a dry run (and the board's question after a run) says
exactly what a real one then does, and what it can't do, which is the person's to install.

* .venv: made from the Python running this (``python3 -m venv``, which writes a .gitignore of its own into it) where the
  project has packages to install and no .venv, or its own can't run (made again even with nothing to install); a Python older than the project supports stops here (it's the computer's to
  install).
* Packages: pyproject.toml's [dependency-groups] dev (PEP 735), and any package the last whole run of the tests was
  missing (callboard/needs.py), installed into .venv by its pip. One the tests needed that the group doesn't list is said:
  it belongs in the group.
* Tools: the pinned check tools the tests were missing (callboard/tools.toml), fetched as a check run fetches them
  (callboard/checks.py).
* Commands: on a Mac with Homebrew, installed with it (docker as Colima, docker and Compose: a Docker that runs with no
  app to install, and starts from the command line); elsewhere, said, with the integration or test that needs it.

Then the Environment check again, as the board shows it. Exit 0 when nothing's left missing, 1 when something is.
"""

import os
import subprocess
import sys
from collections.abc import Callable

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the code a check reads)
from callboard import checks, envcheck, plan, policy  # noqa: E402 — the tools' fetching; what's missing; .venv; callboard.toml

VENV = ".venv"
TIMEOUT = 900   # (pip, with the internet: a big package on a slow line)


NOTHING_MISSING, YOURS_ONLY = 3, 4   # (a dry run's exit when it has nothing it would do: nothing's missing at all, or only what's the person's to install; the board then asks nothing)


def step(text: str) -> None:
    """One thing done (or to be done), said as it starts."""
    print(f"  {text}", flush=True)


def tilde(path: str) -> str:
    """A path said as the person would type it: one in the project from its folder, else their home folder as ~."""
    if path.startswith(ROOT + os.sep):   # (in the project: from its folder)
        return os.path.relpath(path, ROOT)
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path == home or path.startswith(home + os.sep) else path


class Plan:
    """What callboard setup would do here, worked out before anything is done, so a dry run (and the board's question)
    says exactly what answering y does: ``steps``, each said and then done (its ``do`` gives "" when it worked, else why
    not); ``yours``, what it can't do (the person's to install); ``notes``, worth knowing but nothing to do here."""

    def __init__(self) -> None:
        """An empty plan: nothing to do, nothing of the person's, nothing to note, until ``plan_here`` fills them."""
        self.steps: list[tuple[str, Callable[[], str]]] = []
        self.yours: list[str] = []
        self.notes: list[str] = []


def make_venv(where: str) -> Callable[[], str]:
    """The project's .venv made (again) at ``where``, from the Python running this."""
    def do() -> str:
        got = subprocess.run([sys.executable, "-m", "venv", "--clear", where], capture_output=True, text=True, timeout=TIMEOUT)
        return "" if got.returncode == 0 else f"{os.path.basename(where)} couldn't be made: {checks.last_line(got)}"
    return do


def pip_install(exe: str, todo: list[str]) -> Callable[[], str]:
    """Packages installed by that Python's pip."""
    def do() -> str:
        if not os.path.exists(exe):
            return f"{tilde(os.path.dirname(os.path.dirname(exe)))} isn't there to install into"
        got = subprocess.run([exe, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *todo],
                             capture_output=True, text=True, timeout=TIMEOUT)
        return "" if got.returncode == 0 else f"pip couldn't install them: {checks.last_line(got)}"
    return do


def fetch_tool(what: str) -> Callable[[], str]:
    """A check tool fetched at its pin, as a check run fetches it."""
    def do() -> str:
        known = checks.tools()
        if what not in known:
            return f"{what} has no pin in {checks.rel(checks.TOOLS)}: add its [{what}] there (as callboard/tools.toml has it), then run callboard setup again"
        got, why = checks.packages(what) if known[what].get("get") == "npm" else checks.command(what)
        return "" if got else why
    return do


def tool_home(what: str) -> str:
    """Where a fetched tool goes: npm's own cache for one npx runs, else callboard's tools folder."""
    get = checks.tools().get(what, {}).get("get")
    return f"npm's cache ({tilde(checks.npm_cache())})" if get == "npx" else tilde(checks.CACHE)


BREW = {"docker": ["colima", "docker", "docker-compose"]}   # (a command Homebrew installs as more than its own name: Docker with Colima to run it, and Compose)


def brew_install(cmd: str, system: str = sys.platform, brew: str | None = None) -> list[str] | None:
    """How Homebrew installs command ``cmd`` here (brew install …), or None where it can't: not a Mac, or no Homebrew."""
    import shutil
    brew = brew if brew is not None else shutil.which("brew") or ""
    if system != "darwin" or not brew:
        return None
    return [brew, "install", *BREW.get(cmd, [cmd])]


def brew_run(how: list[str]) -> Callable[[], str]:
    """That brew install run."""
    def do() -> str:
        got = subprocess.run(how, capture_output=True, text=True, timeout=TIMEOUT * 2, env=dict(os.environ, HOMEBREW_NO_AUTO_UPDATE="1"))
        return "" if got.returncode == 0 else f"brew couldn't install it: {checks.last_line(got)}"
    return do


def who_needs(whos: list[str]) -> str:
    """Who needs a command, said once each: "a test needs it", "Unit Tests and Code Validation need it"."""
    names = list(dict.fromkeys(whos))
    said = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return f"{said} {'needs' if len(names) == 1 and names[0] != 'the tests' else 'need'} it"


def add_command(p: Plan, cmd: str, whos: list[str]) -> None:
    """A command the tests or an integration need: installed with Homebrew where it can be, else the person's to do."""
    how = brew_install(cmd)
    words = " ".join(BREW.get(cmd, [cmd]))
    if how is None:
        p.yours.append(f"install {cmd} ({who_needs(whos)}). On a Mac: brew install {words}")
    else:
        p.steps.append((f"install {cmd} with Homebrew (brew install {words}): {who_needs(whos)}", brew_run(how)))


def wanted_packages() -> tuple[list[str], list[str]]:
    """The packages to install: (the dev group's requirements as written, the ones the tests needed that it doesn't list)."""
    reqs = [f"{n}{spec}" for n, spec, _ in envcheck.dev_requirements()]
    listed = {n.lower() for n, _, _ in envcheck.dev_requirements()}
    extra = [str(m["what"]) for m in envcheck.missing_last() if m.get("kind") == "package" and str(m["what"]).lower() not in listed
             and not envcheck.here_now(str(m["what"]), "package")]   # (here since: nothing to install)
    return reqs, extra


def plan_here() -> Plan:
    """Everything callboard setup would do in this project, and what it can't, worked out without changing anything."""
    p = Plan()
    spec, src, _ = envcheck.supported()
    here = ".".join(map(str, sys.version_info[:3]))
    if spec and not envcheck.satisfies(here, spec):   # (the computer's to install: nothing else is worth doing with this one)
        p.yours.append(f"install a newer Python: the project supports {spec} ({src}), and this is Python {here} ({tilde(sys.executable)}). "
                       f"On a Mac: brew install python@{spec.lstrip('>=~').split(',')[0].strip()}, then run callboard setup with it")
        return p
    reqs, extra = wanted_packages()
    where = plan.venv(ROOT)
    broken = bool(where) and bool(plan.venv_broken(where))   # (made again even with nothing to install: the Environment block holds it as an error)
    if broken or (not where and (reqs or extra)):
        where = where or os.path.join(ROOT, VENV)
        folder = f"{os.path.basename(ROOT)}/{os.path.basename(where)}"
        p.steps.append((f"make {folder} again, from {tilde(sys.executable)} (the Python it was made from is gone)" if broken else
                        f"make a Python environment for this project in {folder}, from {tilde(sys.executable)}", make_venv(where)))
    todo = reqs + extra
    if todo:
        p.steps.append((f"install {'this Python package' if len(todo) == 1 else 'these Python packages'} into "
                        f"{os.path.basename(where)} using its pip: {' '.join(todo)}", pip_install(os.path.join(where, "bin", "python"), todo)))
        for name in extra:
            p.notes.append(f"a test needs {name}, but pyproject.toml's [dependency-groups] dev doesn't list it: add it there, so everyone gets it")
    commands: dict[str, list[str]] = {}
    for m in envcheck.missing_last():
        what, kind = str(m["what"]), str(m.get("kind") or "")
        if kind == "tool" and not envcheck.here_now(what, kind):
            p.steps.append((f"download {what} (the version pinned in {tilde(checks.TOOLS)}) into {tool_home(what)}", fetch_tool(what)))
        elif kind == "command" and not envcheck.here_now(what, kind):
            commands.setdefault(what, []).append("tests")
    path = policy.find_file()
    if path:
        try:
            for i in policy.Config(path).integrations():
                for cmd in i.get("missing") or []:
                    commands.setdefault(cmd, []).append(i["title"])
        except policy.ConfigError as e:
            p.yours.append(f"fix callboard.toml: {e}")
    for cmd, whos in commands.items():
        add_command(p, cmd, ["the tests" if w == "tests" else w for w in whos])
    return p


def show(p: Plan, done: bool = False) -> None:
    """The plan, said: what it would do (left out once ``done``: each step was said as it ran), what's the person's to
    do, and what's worth knowing."""
    if not done and p.steps:
        print("What it would do:")
        for text, _ in p.steps:
            step(f"- {text}")
    elif not done:
        why = "" if envcheck.dev_requirements() else f": {os.path.basename(ROOT)} lists no Python development packages, so it needs no .venv"
        print(f"Nothing for it to install here{why}.")
    if p.yours:
        print("What it can't do for you (install these yourself):")
        for text in p.yours:
            step(f"- {text}")
    if p.notes:
        print("Worth knowing:")
        for text in p.notes:
            step(f"- {text}")


def main(argv: list[str] | None = None) -> int:
    """``callboard setup``: what it would do worked out, then each step done (or, in a dry run, only said), what it can't
    do said, then the Environment check."""
    args = list(sys.argv[1:] if argv is None else argv)
    dry = "--dry-run" in args or "-n" in args
    print(f"Setting up {os.path.basename(ROOT)}{' (dry run: nothing changed)' if dry else ''}")
    p = plan_here()
    if dry:
        show(p)
        return 0 if p.steps else YOURS_ONLY if p.yours else NOTHING_MISSING
    left = list(p.yours)
    if p.steps:
        print("Doing:")
    for text, do in p.steps:
        step(f"- {text}")
        why = do()
        if why:
            step(f"  didn't work: {why}")
            left.append(text)
    show(p, done=True)
    print("\nThe Environment check, now (the tests say for themselves on their next run):")
    rc = envcheck.main()
    return 1 if left or rc not in (0, policy.INFO) else 0


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool setup", options=("--dry-run", "-n"))
    sys.exit(main() if _rc is None else _rc)
