#!/usr/bin/env python3
"""Previews: the project's own tests on what comes next — the next Python, and the pre-releases of the packages it names
— with every deprecation an error, so what the next releases remove shows up here before it reaches the code that
ships. One bar, the Unit Tests' own runner (callboard/unittests.py) run in an environment made for it; nothing of the
project's own .venv is touched.

    callboard tool previews              # the suite on the next Python (3.16 beside a 3.15), the named packages at their
                                         # newest pre-release
    callboard tool previews --fresh      # the environment made again, upstream asked again (else kept for the day)
                                         # (an image's: built and run again, whatever build or clean pass is kept)
    callboard tool previews -k export    # what follows is the runner's own (pytest's -k, -x…)
    callboard tool previews --stable     # (an image's) built on its pins as they are: what a failure is the next
                                         # releases' and what is the code's own
    callboard tool previews --tag 3.16.0a2-slim-trixie <test id>   # (an image's) that python image by name, and only
                                         # the tests named: a failure run again where it failed
    callboard tool previews --python 3.17   # (an image's) another Python than the next
    callboard tool previews -- <command>   # the project's own route in place of all this: what follows -- is run as
                                         # it is, its arguments after it; its result is this block's

A project whose product is an image names its Dockerfile ([<id>] image): its previews are then that image built on the
next Python and its tools' newest pre-releases, the tests run inside it (callboard/previewsimage.py, which says the
rest of its settings and its own options: --stable, --tag, --python, --verbose).

A Home Assistant integration (a custom_components/<domain>/manifest.json) that names no pre-releases of its own has
its previews on Home Assistant itself: its tests on the newest release, the beta ahead of it and the oldest it says it
works with, each with the test kit made for it, then in Home Assistant's own beta and dev images, where Home Assistant
is started with the integration too (callboard/previewsha.py, which says the rest: --row, and the ``entry`` setting).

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
import re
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
    "prereleases": Setting("list", "the packages taken at their newest pre-release, over the project's requirements", tool="previews", detect="prereleases"),
    "strict": Setting("toggle", "deprecation warnings are errors", tool="previews", on=True),
    # (a Home Assistant integration: its previews are Home Assistant's own releases, beta and images — callboard/previewsha.py)
    "entry": Setting("text", "the file of the config entry Home Assistant is started with in its images, for a Home Assistant integration (not set: tests/fixtures/config_entry.json)", tool="previews", needs=("Home Assistant",)),
    # (a project whose product is an image: its previews are that image built on what comes next — callboard/previewsimage.py)
    "image": Setting("text", "the Dockerfile the previews build the project's image from, on the next Python and each tool's newest pre-release, to run the tests in (not set: an environment on this computer)", tool="previews", needs=("Docker",), detect="image"),
    "python_arg": Setting("text", "the Dockerfile's ARG that holds the Python image's tag (not set: PYTHON_TAG)", tool="previews", needs=("Docker",), detect="python_arg"),
    "node_arg": Setting("text", "the Dockerfile's ARG that pins Node, where the tests need node: its newest pre-release is fetched for the run", tool="previews", needs=("Docker",), detect="node_arg"),
    "web_packages": Setting("text", "the folder whose package.json's packages the tests use, each taken at npm's newest pre-release", tool="previews", needs=("package.json",), detect="web_packages"),
    "image_tests": Setting("list", "the test classes that need what the image builds: the rest run on the plain Python image while it builds", tool="previews", needs=("Docker",), detect="image_tests"),
    "host_tests": Setting("list", "the test classes run on this computer after the image's", tool="previews", needs=("Docker",), detect="host_tests"),
    "image_imports": Setting("list", "the modules the image's Python must have", tool="previews", needs=("Docker",), detect="image_imports"),
    "image_packages": Setting("list", "the Debian packages a container is given for the tests", tool="previews", needs=("Docker",), detect="image_packages"),
    "image_env": Setting("list", "what the tests are told beside, NAME=value each", tool="previews", needs=("Docker",), detect="image_env"),
    "snapshots": Setting("list", "a tool built from its source's snapshot in place of its release: \"<name>: ARG <NAME> from <url>; stamp=<ARG>\"", tool="previews", needs=("Docker",), detect="snapshots"),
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
    return in_a_line(errors[-1] if errors else lines[-1] if lines else f"exit {got.returncode}")


LONG_URL = re.compile(r"\b([a-z][a-z0-9+.-]*://[^/\s]+)/\S{24,}")


def in_a_line(text: str, most: int = 300) -> str:
    """An installer's error, short enough for a line, its reason kept: each long address said by its site alone (pip
    names the one it fetched up to three times — "Could not install requirement x @ <url> from <url> because of HTTP
    error … for URL <url>" — and the reason, at the end, was what a cut lost), then cut where it's still too long."""
    return LONG_URL.sub(r"\1/…", text)[:most]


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
    held = rules()
    if held is not None and "image" in held.schema.settings and held.text("image").strip():
        # (the project's image built on what comes next, the tests run in it: callboard/previewsimage.py)
        from callboard import previewsimage
        return previewsimage.main(args, held)
    if not (held is not None and "prereleases" in held.schema.settings and held.items("prereleases")):
        # (a Home Assistant integration that names no pre-releases of its own: Home Assistant's releases, beta and images)
        from callboard import previewsha
        if previewsha.integration()[0]:
            return previewsha.main(args, held)
    from callboard import unittests
    unittests.BAR = BAR   # (the tests' bar this block's own, after its environment's steps)
    fresh = "--fresh" in args
    args = [a for a in args if a != "--fresh"]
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
    progress.alone()   # (its environment made a step at a time: the row's "1/1 worker" until the tests' own)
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
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool previews", options=("--fresh", "--workers=", "--stable", "--verbose", "--tag=", "--python=", "--exclude=", "--row="), runner=True)
    sys.exit(main() if _rc is None else _rc)
