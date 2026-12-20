#!/usr/bin/env python3
"""``callboard install-missing``: what the Environment block (callboard/envcheck.py) says is missing, put here — only when asked
(by hand, or i on the board), never by a run of the checks on its own: it asks the internet and installs packages.
Only what's missing: callboard itself, its settings (callboard.toml) and the project's code are never touched.

    callboard install-missing             # the project's .venv made (or made again), its development packages and what the tests were missing installed
    callboard install-missing --dry-run   # what it would do, and what it can't, said with nothing changed (exit 3: nothing missing; 4: only what you install)
    callboard install-missing --retry     # each step that didn't work before tried again, though nothing it depends on has changed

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
* Node: the one the project asks for (.nvmrc, .node-version, engines…: callboard/nodever.py) where none here takes it,
  as Homebrew's node@N beside the PATH's own; without Homebrew, said as the person's to install (nvm's words).
  Once installed, it's run (node --version, npm --version) before the step is said to have worked. A PATH's Node that
  can't run at all (a Homebrew Node whose libraries were taken from under it) is mended with Homebrew's reinstall.
* Commands: on a Mac with Homebrew, installed with it (docker as Colima, docker and Compose: a Docker that runs with no
  app to install, and starts from the command line); elsewhere, said, with the integration or test that needs it.

A step that didn't work is remembered, with why (the project's cache, setup/<project>.json), and isn't offered again
while nothing it depends on has changed (the commands and Ruby it could use, the PATH, the version it's for): it's
said, with its reason, as one tried before; --retry tries it anyway. So the board never asks the same question twice
for nothing.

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
from callboard import checks, envcheck, nodever, plan, policy  # noqa: E402 — the tools' fetching; what's missing; the Node the project asks for; .venv; callboard.toml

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
    """What callboard install-missing would do here, worked out before anything is done, so a dry run (and the board's question)
    says exactly what answering y does: ``steps``, each said and then done (its ``do`` gives "" when it worked, else why
    not); ``yours``, what it can't do (the person's to install); ``notes``, worth knowing but nothing to do here."""

    def __init__(self) -> None:
        """An empty plan: nothing to do, nothing of the person's, nothing to note, until ``plan_here`` fills them."""
        self.steps: list[tuple[str, Callable[[], str]]] = []
        self.yours: list[str] = []
        self.notes: list[str] = []
        self.held: list[tuple[str, str]] = []   # (each step that didn't work before, nothing changed since: its text, and why)


WATCHED = ("brew", "apt-get", "dnf", "pacman", "mvn", "gradle", "java", "luarocks", "gem", "ruby", "node", "npm", "npx", "cargo", "docker")


def tried_path() -> str:
    """Where the steps that didn't work are remembered: the project's cache, setup/<project>.json."""
    from callboard import needs
    return os.path.join(home.cache(ROOT), "setup", needs.saved_name(ROOT))


def fingerprint() -> str:
    """What a step that didn't work depends on, as it stands here: the PATH, where each command it could use is, and the
    Ruby a gem is installed with, and each Lua a tool's pinned to. A change to any of them is a reason to try it again."""
    import hashlib
    import shutil
    said = [os.environ.get("PATH", ""), *(f"{c}={shutil.which(c) or ''}" for c in WATCHED), f"gem={checks.gem_command()}",
            *(f"lua{v}={checks.lua_command(v)}" for v in sorted({str(t["lua"]) for t in checks.tools().values() if t.get("lua")}))]
    return hashlib.sha1("\n".join(said).encode("utf-8"), usedforsecurity=False).hexdigest()[:16]


def tried() -> dict[str, dict]:
    """The steps that didn't work, by their text: {"why", "fingerprint"}."""
    import json
    try:
        with open(tried_path(), encoding="utf-8") as fh:
            got = json.load(fh).get("failed") or {}
        return {k: v for k, v in got.items() if isinstance(v, dict)}
    except (OSError, ValueError, AttributeError):
        return {}


def remember(results: dict[str, str]) -> None:
    """Each step's outcome kept: ``results`` {text: why it didn't work, "" when it did}, one that worked forgotten."""
    import json
    failed = tried()
    now = fingerprint()
    for text, why in results.items():
        if why:
            failed[text] = {"why": why, "fingerprint": now}
        else:
            failed.pop(text, None)
    path = tried_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump({"failed": failed}, fh, indent=1)
        os.replace(path + ".tmp", path)
    except OSError:
        pass   # (not remembered: it's offered again, nothing worse)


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
            return f"{what} has no pin in {checks.rel(checks.TOOLS)}: add its [{what}] there (as callboard/tools.toml has it), then run 'callboard install-missing' again"
        return checks.fetch_tool(what)
    return do


def tool_home(what: str) -> str:
    """Where a fetched tool goes: npm's own cache for one npx runs, else callboard's tools folder."""
    get = checks.tools().get(what, {}).get("get")
    return f"npm's cache ({tilde(checks.npm_cache())})" if get == "npx" else tilde(checks.CACHE)


BREW = {"docker": ["colima", "docker", "docker-compose"],   # (a command Homebrew installs as more than its own name, or by another's: Docker with Colima to run it, and Compose;
        "cargo": ["rust"], "mvn": ["maven"], "java": ["openjdk"], "npx": ["node"], "npm": ["node"]}   # cargo with Rust; Maven; Node's npm and npx)
# (lua@5.4, a Lua a tool's pinned to: Homebrew's own name; Linux's, with its headers for luarocks to build against)


# Each Linux package manager's names for them, where they differ from the command's (what the person runs: it needs sudo)
LINUX = {"apt-get": {"docker": ["docker.io", "docker-compose"], "cargo": ["cargo"], "mvn": ["maven"], "java": ["default-jdk"], "npx": ["nodejs", "npm"],
                     "npm": ["nodejs", "npm"], "node": ["nodejs", "npm"], "ruby": ["ruby-full"], "luarocks": ["luarocks"], "lua@5.4": ["lua5.4", "liblua5.4-dev"]},
         "dnf": {"docker": ["moby-engine", "docker-compose"], "cargo": ["cargo"], "mvn": ["maven"], "java": ["java-latest-openjdk"], "npx": ["nodejs", "npm"],
                 "npm": ["nodejs", "npm"], "node": ["nodejs", "npm"], "ruby": ["ruby"], "luarocks": ["luarocks"], "lua@5.4": ["lua", "lua-devel"]},
         "pacman": {"docker": ["docker", "docker-compose"], "cargo": ["rust"], "mvn": ["maven"], "java": ["jdk-openjdk"], "npx": ["nodejs", "npm"],
                    "npm": ["nodejs", "npm"], "node": ["nodejs", "npm"], "ruby": ["ruby"], "luarocks": ["luarocks"], "lua@5.4": ["lua54"]}}
BREW["node"] = ["node"]


def brew_install(cmd: str, system: str = sys.platform, brew: str | None = None) -> list[str] | None:
    """How Homebrew installs command ``cmd`` here (brew install …), or None where it can't: no Homebrew (on a Mac, or on
    Linux where it's installed), or another system."""
    import shutil
    brew = brew if brew is not None else shutil.which("brew") or ""
    if system not in ("darwin", "linux") or not brew:
        return None
    return [brew, "install", *BREW.get(cmd, [cmd])]


def install_hint(cmd: str, system: str = sys.platform, which: Callable[[str], str | None] | None = None) -> str:
    """How the person installs command ``cmd`` here, when setup can't: Linux's package manager (apt-get, dnf or pacman,
    with sudo), else Homebrew's words."""
    import shutil
    which = which or shutil.which
    if system == "linux":
        for manager, names in LINUX.items():
            if which(manager):
                verb = {"apt-get": "install", "dnf": "install", "pacman": "-S"}[manager]
                return f"sudo {manager} {verb} {' '.join(names.get(cmd, [cmd]))}"
    return f"brew install {' '.join(BREW.get(cmd, [cmd]))}"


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
        p.yours.append(f"install {cmd} ({who_needs(whos)}): {install_hint(cmd)}")
    else:
        p.steps.append((f"install {cmd} with Homebrew (brew install {words}): {who_needs(whos)}", brew_run(how)))


def add_node(p: Plan) -> None:
    """The Node the project asks for (callboard/nodever.py: .nvmrc, .node-version, engines…) where none here takes it:
    Homebrew's node@N, beside the PATH's Node (keg-only: found by its opt folder, the PATH left as it is), where there's
    Homebrew, else the person's to install."""
    add_node_repair(p)
    got = nodever.pick(ROOT)
    if got is None or got.ok:
        return
    line = nodever.major_of(got.wanted)
    if not line:
        p.yours.append(f"install a Node the project takes: it asks for Node {got.wanted.spec} ({got.wanted.source})")
        return
    asked = f"Node {line}, which the project asks for in {got.wanted.source}"
    how = brew_install(f"node@{line}")
    if how is None:
        p.yours.append(f"install {asked}: {got.fix}")
        return
    run = brew_run(how)

    def do() -> str:
        why = run()
        nodever.clear()   # (the Environment check after it looks again, and finds it)
        return why or node_works(line)
    p.steps.append((f"install {asked} (Homebrew's node@{line}; your PATH's Node stays as it is)", do))


def node_works(line: int) -> str:
    """After Node ``line`` is installed: "" where the project now has a Node it takes, and that Node and its npm run;
    else what's wrong, so the install isn't said to have worked when the tests would still fail."""
    import shutil
    got = nodever.pick(ROOT)
    if got is None:
        return ""
    if not got.ok:
        return f"Homebrew installed node@{line}, but no Node here that the project takes runs: {got.why}"
    node = os.path.join(got.folder, "node") if got.folder else (shutil.which("node") or "node")
    v, why = nodever.probe(node)
    if not v:
        return f"Homebrew installed node@{line}, but {node} doesn't run: {why}"
    npm = subprocess.run(["npm", "--version"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                         env=nodever.env(dict(os.environ), got))
    if npm.returncode != 0:
        return f"Homebrew installed node@{line}, but its npm doesn't run: {checks.last_line(npm)}"
    return ""


def add_node_repair(p: Plan) -> None:
    """The PATH's Node where it's there and can't run (a Homebrew Node whose libraries were taken from under it): it's
    what npm, npx and the check tools that run on Node start, so mended (Homebrew's reinstall), else the person's to do."""
    import shutil
    node, why = nodever.path_broken()
    if not node:
        return
    formula = nodever.brew_formula(node)
    brew = shutil.which("brew") if formula else None
    said = f"this computer's Node ({tilde(node)}) can't run ({why})"
    if not brew:
        p.yours.append(f"{said}: {nodever.repair(node)}")
        return
    how = [brew, "reinstall", formula]

    def do() -> str:
        got = subprocess.run(how, capture_output=True, text=True, timeout=TIMEOUT * 2, env=dict(os.environ, HOMEBREW_NO_AUTO_UPDATE="1"))
        nodever.clear()
        if got.returncode != 0:
            return f"brew couldn't reinstall {formula}: {checks.last_line(got)}"
        still, why_now = nodever.path_broken()
        return f"Homebrew reinstalled {formula}, but {tilde(still)} still can't run: {why_now}" if still else ""
    p.steps.append((f"mend Homebrew's {formula} (brew reinstall {formula}): {said}", do))


def wanted_packages() -> tuple[list[str], list[str]]:
    """The packages to install: (the dev group's requirements as written that the project's Python hasn't got at the
    version asked for, the ones the tests needed that it doesn't list)."""
    exe, _, broken = envcheck.python()
    have = {} if broken else envcheck.installed(exe, [n for n, _, _ in envcheck.dev_requirements()])
    reqs = [f"{n}{spec}" for n, spec, _ in envcheck.dev_requirements() if not have.get(n) or (spec and not envcheck.satisfies(have[n], spec))]
    listed = {n.lower() for n, _, _ in envcheck.dev_requirements()}
    extra = [str(m["what"]) for m in envcheck.missing_last() if m.get("kind") == "package" and str(m["what"]).lower() not in listed
             and not envcheck.here_now(str(m["what"]), "package")]   # (here since: nothing to install)
    return reqs, extra


def plan_here(retry: bool = False) -> Plan:
    """Everything callboard install-missing would do in this project, and what it can't, worked out without changing anything; a
    step that didn't work before, with nothing changed since, held back (``retry``: tried again all the same)."""
    p = Plan()
    spec, src, _ = envcheck.supported()
    here = ".".join(map(str, sys.version_info[:3]))
    if spec and not envcheck.satisfies(here, spec):   # (the computer's to install: nothing else is worth doing with this one)
        p.yours.append(f"install a newer Python: the project supports {spec} ({src}), and this is Python {here} ({tilde(sys.executable)}). "
                       f"On a Mac: 'brew install python@{spec.lstrip('>=~').split(',')[0].strip()}', then run 'callboard install-missing' with it")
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
        p.steps.append(((f"install {'this Python package' if len(todo) == 1 else 'these Python packages'} into "
                         f"{os.path.basename(where)} using its pip: {' '.join(todo)}"), pip_install(os.path.join(where, "bin", "python"), todo)))
        for name in extra:
            p.notes.append(f"a test needs {name}, but pyproject.toml's [dependency-groups] dev doesn't list it: add it there, so everyone gets it")
    commands: dict[str, list[str]] = {}
    fetches: list[tuple[str, Callable[[], str]]] = []
    for m in envcheck.missing_last():
        what, kind = str(m["what"]), str(m.get("kind") or "")
        if kind == "tool" and not envcheck.here_now(what, kind):
            first = checks.prerequisite(what)   # (what it needs first: installed before it, by Homebrew where it can be)
            if first and brew_install(first) is None:
                p.yours.append(f"install {first}, which {what} needs (for the tests): {install_hint(first)}; 'callboard install-missing' then fetches {what}")
                continue
            if first:
                commands.setdefault(first, []).append(what)
            fetches.append((f"download {what} (the version pinned in {tilde(checks.TOOLS)}) into {tool_home(what)}", fetch_tool(what)))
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
    add_node(p)
    p.steps += fetches   # (after the commands they need)
    if not retry:
        before, now = tried(), fingerprint()
        p.held = [(text, before[text].get("why", "")) for text, _ in p.steps if text in before and before[text].get("fingerprint") == now]
        p.steps = [(text, do) for text, do in p.steps if text not in dict(p.held)]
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
    if p.held:
        print("Tried before and didn't work, and nothing it needs has changed since ('callboard install-missing --retry' tries again):")
        for text, why in p.held:
            step(f"- {text}")
            step(f"  {why}")
    if p.yours:
        print("What it can't do for you (install these yourself):")
        for text in p.yours:
            step(f"- {text}")
    if p.notes:
        print("Worth knowing:")
        for text in p.notes:
            step(f"- {text}")


def main(argv: list[str] | None = None) -> int:
    """``callboard install-missing``: what it would do worked out, then each step done (or, in a dry run, only said), what it can't
    do said, then the Environment check."""
    args = list(sys.argv[1:] if argv is None else argv)
    dry = "--dry-run" in args or "-n" in args
    print(f"Setting up {os.path.basename(ROOT)}{' (dry run: nothing changed)' if dry else ''}")
    p = plan_here(retry="--retry" in args)
    if dry:
        show(p)
        return 0 if p.steps else YOURS_ONLY if p.yours or p.held else NOTHING_MISSING
    left = list(p.yours) + [text for text, _ in p.held]
    if p.steps:
        print("Doing:")
    results: dict[str, str] = {}
    for text, do in p.steps:
        step(f"- {text}")
        why = do()
        results[text] = why
        if why:
            step(f"  didn't work: {why}")
            left.append(text)
    remember(results)
    show(p, done=True)
    print("\nThe Environment check, now (the tests say for themselves on their next run):")
    rc = envcheck.main()
    return 1 if left or rc not in (0, policy.INFO) else 0


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool setup", options=("--dry-run", "-n", "--retry"))
    sys.exit(main() if _rc is None else _rc)
