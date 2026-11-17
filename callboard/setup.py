#!/usr/bin/env python3
"""``callboard setup``: what the Environment block (callboard/envcheck.py) says is missing, put here — only when asked
(by hand, or i on the board), never by a run of the checks on its own: it asks the internet and installs packages.

    callboard setup             # the project's .venv made (or made again), its development packages and what the tests were missing installed
    callboard setup --dry-run   # what it would do, done to nothing

* .venv: made from the Python running this (``python3 -m venv``, which writes a .gitignore of its own into it) where the
  project has none, or its own can't run; a Python older than the project supports stops here (it's the computer's to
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

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the code a check reads)
from callboard import checks, envcheck, plan, policy  # noqa: E402 — the tools' fetching; what's missing; .venv; callboard.toml

VENV = ".venv"
TIMEOUT = 900   # (pip, with the internet: a big package on a slow line)


def step(text: str) -> None:
    """One thing done (or to be done), said as it starts."""
    print(f"  {text}", flush=True)


def make_venv(dry: bool) -> tuple[str, bool]:
    """The project's .venv, made where there's none or its own can't run: (its python, whether it's whole)."""
    where = plan.venv(ROOT)
    if where and not plan.venv_broken(where):
        return os.path.join(where, "bin", "python"), True
    where = where or os.path.join(ROOT, VENV)
    name = os.path.basename(where)
    step(f"{'making ' + name + ' again (its Python is gone)' if os.path.isdir(where) else 'making ' + name}: {sys.executable} -m venv --clear {name}")
    if dry:
        return os.path.join(where, "bin", "python"), True
    got = subprocess.run([sys.executable, "-m", "venv", "--clear", where], capture_output=True, text=True, timeout=TIMEOUT)
    if got.returncode != 0:
        print(f"  {name} couldn't be made: {checks.last_line(got)}")
        return "", False
    return os.path.join(where, "bin", "python"), True


BREW = {"docker": ["colima", "docker", "docker-compose"]}   # (a command Homebrew installs as more than its own name: Docker with Colima to run it, and Compose)


def brew_install(cmd: str, system: str = sys.platform, brew: str | None = None) -> list[str] | None:
    """How Homebrew installs command ``cmd`` here (brew install …), or None where it can't: not a Mac, or no Homebrew."""
    import shutil
    brew = brew if brew is not None else shutil.which("brew") or ""
    if system != "darwin" or not brew:
        return None
    return [brew, "install", *BREW.get(cmd, [cmd])]


def install_command(cmd: str, who: str, dry: bool, left: list[str]) -> None:
    """A command the tests or an integration need, put on the computer with Homebrew where it can be, else said."""
    how = brew_install(cmd)
    if how is None:
        print(f"  {cmd} isn't on this computer, and {who} needs it: install it (macOS: brew install {' '.join(BREW.get(cmd, [cmd]))})")
        left.append(cmd)
        return
    step(f"{cmd} isn't on this computer, and {who} needs it: installing it with Homebrew (brew install {' '.join(how[2:])})")
    if dry:
        return
    got = subprocess.run(how, capture_output=True, text=True, timeout=TIMEOUT * 2, env=dict(os.environ, HOMEBREW_NO_AUTO_UPDATE="1"))
    if got.returncode != 0:
        print(f"  brew couldn't install it: {checks.last_line(got)}")
        left.append(cmd)


def wanted_packages() -> tuple[list[str], list[str]]:
    """The packages to install: (the dev group's requirements as written, the ones the tests needed that it doesn't list)."""
    reqs = [f"{n}{spec}" for n, spec, _ in envcheck.dev_requirements()]
    listed = {n.lower() for n, _, _ in envcheck.dev_requirements()}
    extra = [str(m["what"]) for m in envcheck.missing_last() if m.get("kind") == "package" and str(m["what"]).lower() not in listed
             and not envcheck.here_now(str(m["what"]), "package")]   # (here since: nothing to install)
    return reqs, extra


def main(argv: list[str] | None = None) -> int:
    """``callboard setup``: each gap filled where it can be, the rest said, then the Environment check."""
    args = list(sys.argv[1:] if argv is None else argv)
    dry = "--dry-run" in args or "-n" in args
    print(f"Setting up {os.path.basename(ROOT)}{' (dry run: nothing changed)' if dry else ''}")
    left: list[str] = []
    spec, src, _ = envcheck.supported()
    here = ".".join(map(str, sys.version_info[:3]))
    if spec and not envcheck.satisfies(here, spec):
        print(f"  Python {here} ({sys.executable}) is older than the project supports ({spec}, {src}): install one that does "
              f"(macOS: brew install python@{spec.lstrip('>=~').split(',')[0].strip()}), then run callboard setup with it")
        return 1
    reqs, extra = wanted_packages()
    if reqs or extra:
        exe, ok = make_venv(dry)
        if not ok:
            left.append(".venv")
        else:
            todo = reqs + extra
            step(f"installing into {VENV}: {' '.join(todo)}")
            for name in extra:
                step(f"({name}: a test needs it, but pyproject.toml's [dependency-groups] dev doesn't list it: add it there)")
            if not dry:
                got = subprocess.run([exe, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *todo],
                                     capture_output=True, text=True, timeout=TIMEOUT)
                if got.returncode != 0:
                    print(f"  pip couldn't install them: {checks.last_line(got)}")
                    left.append("packages")
    else:
        step("no development packages listed (pyproject.toml's [dependency-groups] dev): no .venv needed")
    for m in envcheck.missing_last():
        what, kind = str(m["what"]), str(m.get("kind") or "")
        if kind == "tool" and not envcheck.here_now(what, kind):
            step(f"fetching {what} at its pin (callboard/tools.toml)")
            if dry:
                continue
            known = checks.tools()
            got, why = (checks.packages(what) if known.get(what, {}).get("get") == "npm" else checks.command(what)) if what in known \
                else (None, f"{what} has no pin in {checks.rel(checks.TOOLS)}")
            if not got:
                print(f"  {why}")
                left.append(what)
        elif kind == "command" and not envcheck.here_now(what, kind):
            install_command(what, "a test", dry, left)
    path = policy.find_file()
    if path:
        try:
            for i in policy.Config(path).integrations():
                for cmd in i.get("missing") or []:
                    install_command(cmd, i["title"], dry, left)
        except policy.ConfigError as e:
            print(f"  callboard.toml: {e}")
    if dry:
        return 0
    print("\nThe Environment check, now (the tests say for themselves on their next run):")
    rc = envcheck.main()
    return 1 if left or rc not in (0, policy.INFO) else 0


if __name__ == "__main__":
    sys.exit(main())
