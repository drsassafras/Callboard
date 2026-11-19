#!/usr/bin/env python3
"""Previews: the project's own tests on what comes next — the next Python, and the pre-releases of the packages it names
— with every deprecation an error, so what the next releases remove shows up here before it reaches the code that
ships. One bar, the Unit Tests' own runner (callboard/unittests.py) run in an environment made for it; nothing of the
project's own .venv is touched.

    callboard tool previews              # the suite on the next Python (3.16 beside a 3.15), the named packages at their
                                         # newest pre-release
    callboard tool previews --fresh      # the environment made again, upstream asked again (else kept for the day)
    callboard tool previews -k export    # what follows is the runner's own (pytest's -k, -x…)
    callboard tool previews -- python3 dev/future.py   # the project's own route in place of all this: what follows --
                                         # is run as it is (a project whose previews are an image built, say), its
                                         # arguments after it; its result is this block's

Its settings (callboard.toml's [<id>], the integration that runs it):

    interpreter    the Python it runs on: "next" (the minor after the one the project runs: the default), "current"
                   (the project's own: only its packages move ahead), or a version ("3.16")
    prereleases    the packages taken at their newest pre-release (a Home Assistant integration's: homeassistant,
                   pytest-homeassistant-custom-component), installed over the project's requirements
    strict         deprecation warnings are errors (on unless the file says not)

The interpreter is python3.<n> on this computer, else uv's (which fetches pre-release builds). The environment is a
.venv of its own in the project's cache (previews/<version>), made from the project's development requirements
(pyproject.toml's [dependency-groups] dev, else its requirements_test.txt and the like), then the pre-releases over
them; kept for the day while those stay the same. An interpreter that isn't here, or an environment that can't be made
(a package with no build for the next Python yet), is said as it is and the block not run (exit 5): nothing is known,
which is not a failure of the code.

What a failure, a warning and a skipped test are held as is the integration's rules ([<id>] failures, warnings,
skipped, missing), as for any run of tests.
"""

import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the tests it runs)
# (the runner the tests share, callboard/unittests.py, is imported as a run starts: this file is read for its SCHEMA
# wherever a callboard.toml has a previews integration)
from callboard import policy  # noqa: E402 — the rules
from callboard.policy import Schema, Setting  # noqa: E402
from callboard.progress import Progress, feeding, result, said  # noqa: E402 — the bar the dev tools share

SCHEMA = Schema("previews", "Previews", {
    "failures": Setting("level", "a test that failed (or errored) on what comes next", label="A test fails on what comes next"),
    "warnings": Setting("level", "a warning the run printed", label="The run prints a warning"),
    "skipped": Setting("level", "a test skipped", label="A test is skipped"),
    "missing": Setting("level", "a test not run because something it needs isn't in the previews' environment", label="A test is missing what it needs"),
    "interpreter": Setting("text", "the Python the tests run on: next (the minor after the project's: the default), current, or a version (3.16)", tool="previews"),
    "prereleases": Setting("list", "the packages taken at their newest pre-release, over the project's requirements", tool="previews"),
    "strict": Setting("toggle", "deprecation warnings are errors", tool="previews", on=True),
}, "The project's tests on what comes next: the next Python, and the pre-releases it names.")
BAR = "future"
# Every deprecation an error: what the next release removes fails here first (-X dev: the interpreter's own checks on).
WARN = ("-X", "dev", "-W", "error::DeprecationWarning", "-W", "error::PendingDeprecationWarning", "-W", "error::SyntaxWarning")
TIMEOUT = 1800   # (pip, with the internet: a package built from source for a Python it has no wheel for yet)
REQUIREMENTS = ("requirements_test.txt", "requirements-test.txt", "requirements_dev.txt", "requirements-dev.txt", "test-requirements.txt",
                "dev-requirements.txt", os.path.join("tests", "requirements.txt"))


def rules() -> policy.Rules | None:
    """The rules the run is held to: its block's integration (CALLBOARD_INTEGRATION) where that's a previews one, else,
    run by hand, the first that runs this tool. None without one (a failure fails it, and the settings are their defaults)."""
    path = policy.find_file()
    if not path:
        return None
    try:
        cfg = policy.Config(path)
        every = cfg.integrations(all_=True)
        id_ = os.environ.get("CALLBOARD_INTEGRATION", "")
        if not any(i["id"] == id_ and i["kind"] == "previews" for i in every):
            id_ = next((i["id"] for i in every if policy.runs_tool(i["cmd"], "previews")), "")
        return policy.rules(id_, cfg=cfg) if id_ else None
    except policy.ConfigError as e:
        raise SystemExit(f"callboard.toml: {e}") from None


def version_of(exe: str) -> str:
    """That interpreter's version ("3.16.0a2"), "" when it won't say."""
    try:
        got = subprocess.run([exe, "-c", "import platform; print(platform.python_version())"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return got.stdout.strip() if got.returncode == 0 else ""


def interpreter(want: str) -> tuple[str, str, str]:
    """The Python the previews run on: (its command, its version, "") — or ("", "", why there's none). ``want``: next,
    current, or a version (3.16)."""
    want = (want or "next").strip().lower()
    if want == "current":
        return sys.executable, version_of(sys.executable), ""
    if want == "next":
        want = f"{sys.version_info[0]}.{sys.version_info[1] + 1}"
    if not all(p.isdigit() for p in want.split(".")) or len(want.split(".")) != 2:
        return "", "", f"interpreter = {want!r}: next, current, or a version (3.16)"
    exe = shutil.which(f"python{want}") or ""
    if not exe and shutil.which("uv"):   # (uv's own: found, or fetched — it has the pre-release builds)
        for cmd in (["uv", "python", "find", want], ["uv", "python", "install", want], ["uv", "python", "find", want]):
            try:
                got = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT)
            except (OSError, subprocess.TimeoutExpired):
                break
            if cmd[2] == "find" and got.returncode == 0 and os.path.isfile(got.stdout.strip()):
                exe = got.stdout.strip()
                break
    version = version_of(exe) if exe else ""
    if not version:
        return "", "", f"Python {want} isn't on this computer: install it (macOS: brew install python@{want}), or uv, which fetches it"
    return exe, version, ""


def requirements() -> list[str]:
    """What the project's tests need, as pip is told it: pyproject.toml's [dependency-groups] dev as written, else its
    requirements files for the tests (-r each), and its requirements.txt beside them; pytest alone where it uses pytest
    and says no more."""
    from callboard import envcheck
    out = [f"{n}{spec}" for n, spec, _ in envcheck.dev_requirements()]
    if not out:
        for name in REQUIREMENTS:
            if os.path.isfile(os.path.join(ROOT, name)):
                out += ["-r", name]
    if os.path.isfile(os.path.join(ROOT, "requirements.txt")):
        out += ["-r", "requirements.txt"]
    if not out:
        from callboard import install
        out = ["pytest"] if install.uses_pytest(ROOT) else []
    return out


def last_line(got: subprocess.CompletedProcess) -> str:
    """What a command that failed said last (pip's error, in a line)."""
    lines = [x.strip() for x in (got.stderr or "").splitlines() + (got.stdout or "").splitlines() if x.strip()]
    errors = [x for x in lines if x.startswith("ERROR:")]
    return (errors[-1] if errors else lines[-1] if lines else f"exit {got.returncode}")[:300]


def environment(exe: str, version: str, pre: list[str], fresh: bool, progress: Progress) -> tuple[str, list[str], str]:
    """The previews' environment for that interpreter, made or still good: (its python, each pre-release as installed
    — "homeassistant 2026.12.0b3" —, "") or ("", [], why it couldn't be made). Kept in the project's cache for the day,
    while the requirements and the pre-releases named stay the same."""
    where = os.path.join(home.cache(ROOT), "previews", version)
    python = os.path.join(where, "bin", "python")
    reqs = requirements()
    texts = []
    for name in reqs:   # (a requirements file: what it says, not only its name)
        try:
            with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
                texts.append(fh.read())
        except OSError:
            texts.append(name)
    sig = hashlib.sha256(json.dumps([version, texts, sorted(pre), datetime.date.today().isoformat()]).encode()).hexdigest()
    made = os.path.join(where, "callboard-previews.json")
    if not fresh and os.path.isfile(python):
        try:
            with open(made, encoding="utf-8") as fh:
                kept = json.load(fh)
            if kept.get("sig") == sig:
                return python, list(kept.get("pre") or []), ""
        except (OSError, ValueError):
            pass
    pip = [python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check"]
    steps = [(f"making the environment on Python {version}", [exe, "-m", "venv", "--clear", where])]
    if reqs:
        steps.append(("installing the project's requirements", [*pip, *reqs]))
    if pre:
        steps.append((f"installing the pre-releases of {', '.join(pre)}", [*pip, "--upgrade", "--pre", *pre]))
    progress.reset(len(steps), "steps")
    for n, (label, cmd) in enumerate(steps):
        progress.at(n, len(steps), label, ticking=True)
        try:
            got = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as e:
            return "", [], f"{label} didn't finish: {e}"
        if got.returncode != 0:
            shutil.rmtree(where, ignore_errors=True)   # (half made: made again next time)
            return "", [], f"{label} failed: {last_line(got)}"
    said_pre = []
    if pre:   # (what each came to: the version the run was on)
        got = subprocess.run([python, "-m", "pip", "list", "--format=json", "--disable-pip-version-check"], capture_output=True, text=True, timeout=TIMEOUT)
        try:
            have = {str(p["name"]).lower().replace("_", "-"): str(p["version"]) for p in json.loads(got.stdout or "[]")}
        except (ValueError, KeyError, TypeError):
            have = {}
        said_pre = [f"{name} {have[name.lower().replace('_', '-')]}" for name in pre if name.lower().replace("_", "-") in have]
    try:
        with open(made, "w", encoding="utf-8") as fh:
            json.dump({"sig": sig, "pre": said_pre, "at": time.time()}, fh)
    except OSError:
        pass
    return python, said_pre, ""


def not_run(why: str) -> int:
    """The previews couldn't be set up: said, and nothing known (grey on the board, not a failure of the code)."""
    line = result(f"not run: {why}")
    print(line)
    said(line)
    return policy.NOTRUN


def main(argv: list[str] | None = None) -> int:
    """``callboard tool previews``: the environment for what comes next made (or kept), the project's tests run in it."""
    args = list(sys.argv[1:] if argv is None else argv)
    if "--" in args:   # (the project's own route: run as it is, its result this block's)
        own = args[args.index("--") + 1:]
        if not own:
            print("callboard tool previews -- <the project's own command>", file=sys.stderr)
            return policy.BROKEN
        try:
            return subprocess.call(own, cwd=ROOT)
        except OSError as e:
            return not_run(f"{own[0]} couldn't be run: {e}")
    from callboard import unittests
    unittests.BAR = BAR   # (the tests' bar this block's own, after its environment's steps)
    fresh = "--fresh" in args
    args = [a for a in args if a != "--fresh"]
    held = rules()
    setting = lambda name: held is not None and name in held.schema.settings   # noqa: E731
    n, args = unittests.workers(None, args)
    feed = feeding()
    started = time.monotonic()
    exe, version, why = interpreter(held.text("interpreter") if held is not None and setting("interpreter") else "")
    if why:
        return not_run(why)
    pre = held.items("prereleases") if held is not None and setting("prereleases") else []
    strict = held.on("strict") if held is not None and setting("strict") else True
    progress = Progress(1, bar=BAR, unit="steps")
    python, said_pre, why = environment(exe, version, pre, fresh, progress)
    progress.clear()
    if why:
        return not_run(why)
    t = unittests.Tally()
    with unittests.linked_tmp():   # (its temp folders reached through a symlink, as Unit Tests' are)
        unittests.run_python(t, args, False, n, python=python, flags=WARN if strict else (), on=f"Python {version}")
    t.ran += said_pre
    return unittests.conclude(t, held, started, feed)


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool previews", options=("--fresh", "--workers="), runner=True)
    sys.exit(main() if _rc is None else _rc)
