"""Previews of a Home Assistant integration: its tests run on each Home Assistant that counts — the newest release, the
beta ahead of it while there's one, and the oldest it says it works with (hacs.json's "homeassistant") — then, in Home
Assistant's own images (its beta, and dev: the nightly build, which is nowhere else), the tests again and Home
Assistant itself started with the integration in it. What a project with a custom_components/<domain>/manifest.json has
for its Previews (callboard/previews.py runs this for one that names no image and no route of its own); nothing of it
is set: the versions are asked of PyPI and of the images each day.

    callboard tool previews              # every row: the tests on each Home Assistant, then the images
    callboard tool previews --row beta   # one row alone: stable, beta, minimum, image (Home Assistant's beta image) or dev
    callboard tool previews --fresh      # the versions asked again, each environment made again, the images pulled again
    callboard tool previews -k export    # what follows is the runner's own (pytest's -k, -x…), on every row

A row (``rows``):

    stable     PyPI's newest release of homeassistant
    beta       its newest pre-release, while that's ahead of the release
    minimum    the version the project says it needs (hacs.json's "homeassistant"), where it's behind the release
    image      Home Assistant's own image at its beta tag (the beta, else the release it stands for), as it ships
    dev        its dev tag: the nightly build of what comes after the beta

Each of the first three is an environment of its own in the project's cache (previews/ha-<version>, kept for the day):
that Home Assistant on the Python it asks for (the oldest it runs on: the one it's made for), with the test kit made for
it — Home Assistant's own pytest-homeassistant where it has one for that version (2026.11 and later; a release of it
for every release and beta), else the pytest-homeassistant-custom-component release that pins that version, which is
then installed as PyPI stood when it came out (pip's --uploaded-prior-to: an old Home Assistant doesn't run on what its
dependencies have become since). The project's tests run in it by the Unit Tests' own runner (callboard/unittests.py),
a deprecation warning raised in the integration's own modules an error (``strict``; one of Home Assistant's own, or
of what it's built on, is not the integration's to fix).

The images' rows need Docker (started where it isn't running: callboard/previewsimage.py's docker_up). Each image is
pulled once a day, the kit made for its version added in an image of its own (the dev image's from Home Assistant's dev
branch), the tests run in a container of it, and then Home Assistant is started as the image ships it, with the
integration in its config and the config entry the project keeps for that (``entry``: tests/fixtures/config_entry.json
where not said — {"title", "data", "options", "unique_id", "version"}; without one Home Assistant starts and finds the
integration, and nothing sets it up). What its log says of the integration is the row's: an error a failed test, a
warning (a deprecation Home Assistant reports of it) a warning, and an entry that wasn't set up a failure.

A row that couldn't be set up (no such Python here and no uv to fetch it, a package with no build, no Docker) is said
as not run and held as a test missing what it needs ([<id>] missing); every row not run, and nothing is known (exit 5).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
from dataclasses import asdict, dataclass

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml and the integration)
from callboard import haquality, policy  # noqa: E402 — the integration's folder; the exit codes
from callboard.progress import feeding, issue, result, said  # noqa: E402 — the bar the dev tools share

BAR = "future"
A_DAY = 24 * 3600
PYPI = "https://pypi.org/pypi/{}/json"
CORE = "homeassistant"
KIT = "pytest-homeassistant"   # (Home Assistant's own test kit: a release for every release and beta, from 2026.11)
OLD_KIT = "pytest-homeassistant-custom-component"   # (the community's before it: each release pins one Home Assistant)
KIT_DEV = "https://github.com/home-assistant/core/archive/refs/heads/dev.tar.gz#subdirectory=packages/pytest-homeassistant"
IMAGE = "ghcr.io/home-assistant/home-assistant"
TAGS = {"image": "beta", "dev": "dev"}   # (the images' rows, and the tag each is)
KINDS = ("stable", "beta", "minimum", "image", "dev")
ENTRY = os.path.join("tests", "fixtures", "config_entry.json")   # (the config entry Home Assistant is started with, where [<id>] entry names none)
TIMEOUT = 1800   # (pip, a pull or an image's build, with the internet)
START = 180      # (s: how long Home Assistant is given to start in a container)
STARTED = "Home Assistant initialized"   # (its log's line once it has: homeassistant.bootstrap's)
DEPRECATIONS = ("DeprecationWarning", "PendingDeprecationWarning")


@dataclass
class Row:
    """A Home Assistant the integration is tried on: which (``kind``: one of KINDS), its version, the test kit made
    for it as pip is asked for it, the Python it asks for ("3.14": the oldest it runs on), the moment PyPI is taken as
    of (an old kit's: when it came out, a day on) and, an image's, its tag."""
    kind: str
    version: str
    kit: str = ""
    python: str = ""
    before: str = ""
    tag: str = ""

    @property
    def name(self) -> str:
        """The row as it's said: "Home Assistant 2026.12.1 (stable)", "Home Assistant 2027.1.0.dev202612090216 (dev image)"."""
        what = {"image": "beta image", "dev": "dev image"}.get(self.kind, self.kind)
        return f"Home Assistant {self.version or self.tag} ({what})"


# ---------------------------------------------------------------- the integration
def integration(root: str = "") -> tuple[str, str]:
    """The project's integration: (its folder from the root, its domain); ("", "") where it has none."""
    root = root or ROOT
    found = policy.find_file()
    named = ""
    if found and os.path.dirname(os.path.realpath(found)) == os.path.realpath(root):
        try:
            named = str(policy.Config(found).table("config").get("package") or "")
        except policy.ConfigError:
            named = ""
    pkg = haquality.integration(root, named)
    return (pkg, str(haquality.manifest(os.path.join(root, pkg))["domain"])) if pkg else ("", "")


def minimum(root: str = "") -> str:
    """The oldest Home Assistant the project says it works with (hacs.json's "homeassistant"); "" where it says none."""
    try:
        with open(os.path.join(root or ROOT, "hacs.json"), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return ""
    v = got.get("homeassistant") if isinstance(got, dict) else None
    return v.strip() if isinstance(v, str) and VERSION.fullmatch(v.strip()) else ""


def modules(pkg: str, root: str = "") -> list[str]:
    """The integration's own modules, as Python names them (custom_components.<domain>, and each file under it)."""
    out = []
    base = os.path.join(root or ROOT, pkg)
    for folder, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        rel = os.path.relpath(folder, root or ROOT).replace(os.sep, ".")
        for f in sorted(files):
            if f.endswith(".py"):
                out.append(rel if f == "__init__.py" else f"{rel}.{f[:-3]}")
    return out


def strict(pkg: str) -> tuple[str, ...]:
    """Python's options that make a deprecation warning raised in the integration's own modules an error: one filter
    for each module, by its whole name (a filter's module is matched whole, never a package's every module)."""
    return tuple(a for m in modules(pkg) for w in DEPRECATIONS for a in ("-W", f"error::{w}:{m}"))


# ---------------------------------------------------------------- the versions
VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:\.?(dev|a|b|rc)(\d+))?")
STAGES = {"dev": 0, "a": 1, "b": 2, "rc": 3, None: 4}


def key(version: str) -> tuple[int, ...]:
    """A Home Assistant version as it sorts: 2026.12.0b3 before 2026.12.0, a dev build before its betas; (0,) what isn't one."""
    m = VERSION.fullmatch(version.strip())
    return (int(m[1]), int(m[2]), int(m[3]), STAGES[m[4]], int(m[5] or 0)) if m else (0,)


def released(version: str) -> bool:
    """Whether a version is a release (2026.12.1), not a beta or a dev build."""
    return len(k := key(version)) == 5 and k[3] == STAGES[None]


def _json(url: str):
    """That page's JSON (the Dependencies' own way of asking: callboard/upkeep.py's)."""
    from callboard import upkeep
    return upkeep._json(url)


def kept_file() -> str:
    """Where the day's answers are kept, in the project's cache."""
    return os.path.join(home.cache(ROOT), "previews", "homeassistant.json")


def kept() -> dict:
    """What's kept (``kept_file``): {} where nothing is."""
    try:
        with open(kept_file(), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def keep(**what) -> None:
    """Those answers kept beside the rest."""
    got = {**kept(), **what}
    try:
        os.makedirs(os.path.dirname(kept_file()), exist_ok=True)
        with open(kept_file() + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(got, fh)
        os.replace(kept_file() + ".tmp", kept_file())
    except OSError:
        pass


def files_of(package: str) -> dict[str, dict]:
    """PyPI's releases of a package that have a file not taken back: {version: its first file (when it came out, the
    Python it asks for)}."""
    got = _json(PYPI.format(urllib.parse.quote(package)))
    return {v: next(f for f in files if not f.get("yanked")) for v, files in (got.get("releases") or {}).items()
            if files and not all(f.get("yanked") for f in files)}


def floor(requires: str) -> str:
    """The oldest Python a requires-python allows (">=3.14.2" → "3.14"); "" where it names none."""
    m = re.search(r">=\s*(\d+)\.(\d+)", requires or "")
    return f"{m[1]}.{m[2]}" if m else ""


def pinned(kit_version: str) -> str:
    """The Home Assistant a release of the old kit pins; "" where it pins none."""
    info = _json(f"https://pypi.org/pypi/{OLD_KIT}/{urllib.parse.quote(kit_version)}/json").get("info") or {}
    for req in info.get("requires_dist") or []:
        m = re.match(r"homeassistant\s*==\s*([^\s;]+)", req)
        if m:
            return m[1]
    return ""


def old_kit(version: str, kits: dict[str, dict], pin=pinned) -> tuple[str, str]:
    """The old kit's release made for a Home Assistant version: (its version, the Home Assistant it pins) — the first
    whose pin isn't behind ``version`` (its releases pin one Home Assistant each, in order: looked for by halves);
    ("", "") where every one of them is behind it."""
    order = sorted(kits, key=lambda v: tuple(int(x) for x in re.findall(r"\d+", v)))
    lo, hi = 0, len(order)
    while lo < hi:
        mid = (lo + hi) // 2
        if key(pin(order[mid])) < key(version):
            lo = mid + 1
        else:
            hi = mid
    return (order[lo], pin(order[lo])) if lo < len(order) else ("", "")


def day_after(stamp: str) -> str:
    """A day after a moment PyPI gives ("2024-11-07T05:05:11.113115Z"), as pip is told it; "" where it isn't one."""
    try:
        at = datetime.datetime.fromisoformat(stamp)
    except ValueError:
        return ""
    if at.tzinfo is None:
        at = at.replace(tzinfo=datetime.UTC)
    return (at + datetime.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


def kit_for(version: str, own: dict[str, dict], old: dict[str, dict] | None = None, pin=pinned) -> tuple[str, str, str]:
    """The test kit for a Home Assistant version: (what pip is asked for, the moment PyPI is taken as of, the version
    it's really for) — Home Assistant's own where it has that release, else the old kit's that pins it, as PyPI stood a
    day after it came out; ("", "", "") where neither has one."""
    if version in own:
        return f"{KIT}=={version}", "", version
    old = files_of(OLD_KIT) if old is None else old
    kit, pins = old_kit(version, old, pin)
    if not kit:
        return "", "", ""
    return f"{OLD_KIT}=={kit}", day_after(str(old[kit].get("upload_time_iso_8601") or old[kit].get("upload_time") or "")), pins


def looked_up(root: str = "") -> list[Row]:
    """The rows as PyPI has them now (asked): the release, the beta ahead of it, the minimum the project names."""
    core, own = files_of(CORE), files_of(KIT)
    releases = [v for v in core if released(v)]
    if not releases:
        return []
    stable = max(releases, key=key)
    betas = [v for v in core if not released(v) and key(v) > key(stable)]
    want = [("stable", stable)] + ([("beta", max(betas, key=key))] if betas else [])
    least = minimum(root)
    if least and key(least) < key(stable):
        want.append(("minimum", least))
    out = []
    for kind, wanted in want:
        kit, before, real = kit_for(wanted, own)
        # (the minimum between two of the old kit's: the one it has)
        version = real if real and real != wanted and real in core else wanted
        out.append(Row(kind, version, kit, floor(str((core.get(version) or {}).get("requires_python") or "")), before))
    return out


def rows(fresh: bool = False, now: float | None = None) -> list[Row]:
    """The rows whose environment is made here (stable, beta, minimum): the day's (kept), asked again after a day, with
    ``fresh``, or when the minimum the project names has changed. PyPI not reached: the last answer, however old."""
    now = time.time() if now is None else now
    got = kept()
    least = minimum()
    have = [Row(**r) for r in got.get("rows") or [] if isinstance(r, dict) and set(r) <= set(Row.__dataclass_fields__)]
    if have and not fresh and got.get("minimum") == least and now - float(got.get("at") or 0) < A_DAY:
        return have
    try:
        found = looked_up()
    except Exception as e:   # (PyPI not reached, or an answer that isn't its: the last one stands, said)
        if have:
            return have
        raise LookupError(f"PyPI couldn't be asked for Home Assistant's releases ({str(e) or type(e).__name__})") from e
    keep(rows=[asdict(r) for r in found], at=now, minimum=least)
    return found


# ---------------------------------------------------------------- a row's environment
def others(root: str = "") -> list[str]:
    """What the project's tests need beside Home Assistant and its kit, a requirement each (pyproject.toml's dev group,
    else its requirements files for the tests): the kit itself and homeassistant left out — each row installs its own."""
    from callboard import envcheck, previews
    root = root or ROOT
    lines = [f"{n}{spec}" for n, spec, _ in envcheck.dev_requirements()]
    if not lines:
        for name in (*previews.REQUIREMENTS, "requirements.txt"):
            try:
                with open(os.path.join(root, name), encoding="utf-8") as fh:
                    lines += fh.read().splitlines()
            except OSError:
                continue
    out = []
    for raw in lines:
        line = raw.split(" #")[0].strip()
        m = re.match(r"([A-Za-z0-9][A-Za-z0-9._-]*)", line)
        if not m or line.startswith(("#", "-")):
            continue
        if re.sub(r"[-_.]+", "-", m[1]).lower() in (CORE, KIT, OLD_KIT):
            continue
        if line not in out:
            out.append(line)
    return out


def names_old_kit(root: str = "") -> str:
    """The file of the project's that asks for the old kit by name ("" where none does): its tests' own environment
    stays on the last Home Assistant that kit was made for."""
    from callboard import previews
    root = root or ROOT
    for name in ("pyproject.toml", *previews.REQUIREMENTS, "requirements.txt"):
        try:
            with open(os.path.join(root, name), encoding="utf-8") as fh:
                text = fh.read()
        except OSError:
            continue
        if re.search(r"(?mi)^\s*[\"']?pytest[-_.]homeassistant[-_.]custom[-_.]component\b", text):
            return name
    return ""


def python_for(row: Row) -> tuple[str, str, str]:
    """The Python a row runs on: (its command, its version, "") — the one its Home Assistant asks for (python3.<n>
    here, else uv's), else the next one up that's on this computer, no further than the one running this; or
    ("", "", why there's none)."""
    from callboard import previews
    want = row.python or f"{sys.version_info[0]}.{sys.version_info[1]}"
    exe, version, why = previews.interpreter(want)
    if exe:
        return exe, version, ""
    major, minor = (int(x) for x in want.split("."))
    for n in range(minor + 1, sys.version_info[1] + 1):
        found = sys.executable if (major, n) == sys.version_info[:2] else shutil.which(f"python{major}.{n}") or ""
        version = previews.version_of(found) if found else ""
        if version:
            return found, version, ""
    return "", "", why


def signature(row: Row, version: str, rest: list[str]) -> str:
    """What a row's environment is made of, as one word: the row, its Python, the project's other requirements, the day."""
    return hashlib.sha256(json.dumps([asdict(row), version, rest, datetime.date.today().isoformat()]).encode()).hexdigest()


def environment(row: Row, fresh: bool, say=None) -> tuple[str, str]:
    """A row's environment, made or still good: (its python, "") or ("", why it couldn't be made). Kept in the project's
    cache for the day, while the row, its Python and the project's other requirements stay the same. ``say``: told each
    step as it starts."""
    from callboard import previews
    say = say or (lambda text: None)
    exe, version, why = python_for(row)
    if why:
        return "", why
    where = os.path.join(home.cache(ROOT), "previews", f"ha-{row.version}")
    python = os.path.join(where, "bin", "python")
    rest = others()
    sig = signature(row, version, rest)
    made = os.path.join(where, "callboard-previews.json")
    if not fresh and os.path.isfile(python):
        try:
            with open(made, encoding="utf-8") as fh:
                if json.load(fh).get("sig") == sig:
                    return python, ""
        except (OSError, ValueError):
            pass
    pip = [python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check"]
    steps = [(f"making the environment for {row.name} on Python {version}", [exe, "-m", "venv", "--clear", where])]
    if row.before:   # (PyPI as it stood then: asked of a pip that can — 26 and later)
        steps.append((f"getting the pip that installs {row.name} as PyPI stood then", [*pip, "--upgrade", "pip"]))
    steps.append((f"installing {row.name} and its test kit", [*pip, *(["--uploaded-prior-to", row.before] if row.before else []),
                                                             row.kit, f"{CORE}=={row.version}", *rest]))
    for label, cmd in steps:
        say(label)
        try:
            got = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as e:
            return "", f"{label} didn't finish: {e}"
        if got.returncode != 0:
            shutil.rmtree(where, ignore_errors=True)   # (half made: made again next time)
            return "", f"{label} failed: {previews.last_line(got)}"
    try:
        with open(made, "w", encoding="utf-8") as fh:
            json.dump({"sig": sig, "at": time.time()}, fh)
    except OSError:
        pass
    return python, ""


# ---------------------------------------------------------------- the tests of a row
def run_tests(t, row: Row, python: str, args: list[str], flags: tuple[str, ...], n: int) -> None:
    """The project's tests run for a row, into the run's one tally: counted as that row's, each failure said with the
    Home Assistant it's on. Tests that couldn't start there at all (the kit not loading, a module that doesn't import)
    are that row's failure, not a run that didn't run."""
    from callboard import unittests
    broken, ran = list(t.broken), list(t.ran)
    t.begin(row.name)
    t.where = row.name
    try:
        unittests.run_python(t, args, False, n, python=python, flags=flags, on=row.name)
    finally:
        t.settle(row.name)
        new = t.broken[len(broken):]
        t.broken, t.ran = broken, [*ran, *([] if row.name in ran else [row.name])]
        for why in new:
            t.grow(1)
            t.end("the tests start", True, False, f"The tests didn't start on {row.name}: {why}")
        t.where = ""


# ---------------------------------------------------------------- Home Assistant's images
def docker(*args: str, timeout: float = TIMEOUT, **kw) -> subprocess.CompletedProcess:
    """A docker command run, its output kept (exit 127 and why, where it couldn't be run or didn't end)."""
    try:
        return subprocess.run(["docker", *args], capture_output=True, text=True, errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, **kw)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(["docker", *args], 127, "", str(e))


def last_of(got: subprocess.CompletedProcess) -> str:
    """What a docker command that failed said last, in a line."""
    lines = [x.strip() for x in ANSI.sub("", (got.stderr or "") + "\n" + (got.stdout or "")).splitlines() if x.strip()]
    # (a build that failed: what the step itself said — pip's error — not Docker's line about the step)
    own = [x[x.index("ERROR:"):] for x in lines if "ERROR:" in x and not re.search(r"ERROR: failed to (build|solve)", x)]
    from callboard import previews
    return previews.in_a_line(own[-1] if own else lines[-1] if lines else f"exit {got.returncode}")


def image_id(ref: str) -> str:
    """That image's id here; "" where it isn't here."""
    got = docker("image", "inspect", "--format", "{{.Id}}", ref, timeout=60)
    return got.stdout.strip() if got.returncode == 0 else ""


def image_version(ref: str) -> str:
    """The Home Assistant an image is, as its label says it (io.hass.version); "" where it doesn't."""
    got = docker("image", "inspect", "--format", '{{index .Config.Labels "io.hass.version"}}', ref, timeout=60)
    v = got.stdout.strip() if got.returncode == 0 else ""
    return v if VERSION.fullmatch(v) else ""


def pulled(tag: str, fresh: bool = False, now: float | None = None) -> tuple[str, str]:
    """Home Assistant's image at that tag, here and the day's: (its name, "") — pulled once a day (or with ``fresh``),
    the one before it taken away when the tag has moved on; one that can't be pulled now stays the one here. Or
    ("", why) where it isn't here and couldn't be pulled."""
    now = time.time() if now is None else now
    ref = f"{IMAGE}:{tag}"
    at = (kept().get("pulled") or {}).get(tag) or 0
    had = image_id(ref)
    if had and not fresh and now - float(at) < A_DAY:
        return ref, ""
    got = docker("pull", "--quiet", ref)
    if got.returncode != 0:
        return (ref, "") if had else ("", f"{ref} couldn't be pulled: {last_of(got)}")
    keep(pulled={**(kept().get("pulled") or {}), tag: now})
    if had and had != image_id(ref):   # (the tag moved on: yesterday's image, and the kit's image made of it, are no one's)
        docker("rmi", ready_name(tag), timeout=120)
        docker("rmi", had, timeout=120)
    return ref, ""


def ready_name(tag: str) -> str:
    """The name of the image the kit is added in, for that tag: the project's own."""
    from callboard import previewsimage
    return f"{previewsimage.NAME}:previews-ha-{tag}"


def ready(ref: str, tag: str, kit: str, rest: list[str]) -> tuple[str, str]:
    """The image the tests run in: Home Assistant's, with the test kit made for it and the project's other requirements
    added (a build of one step, which Docker keeps while the image and the step stay the same; the dev kit's, from a
    branch that moves, made again each day): (its name, "") or ("", why it couldn't be made)."""
    name = ready_name(tag)
    day = f"# {datetime.date.today().isoformat()}\n" if "://" in kit else ""
    what = " ".join(shlex.quote(x) for x in (kit, *rest))
    text = f"FROM {ref}\n{day}RUN pip install --quiet --disable-pip-version-check --root-user-action ignore {what}\n"
    got = _build(name, text)
    return (name, "") if got.returncode == 0 else ("", f"the test kit couldn't be added to {ref}: {last_of(got)}")


def _build(name: str, text: str) -> subprocess.CompletedProcess:
    """docker build of a Dockerfile given as text (no context: nothing of the project's goes into it)."""
    try:
        return subprocess.run(["docker", "build", "--progress", "plain", "-t", name, "-"], input=text, capture_output=True, text=True, errors="replace", timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(["docker", "build"], 127, "", str(e))


def kit_of_image(version: str, own: dict[str, dict]) -> str:
    """The test kit for an image's Home Assistant, as pip in it is asked for it: its own release for that version, the
    one on Home Assistant's dev branch for a dev build; "" where there's neither (an image from before it had one)."""
    if version in own:
        return f"{KIT}=={version}"
    return f"{KIT} @ {KIT_DEV}" if key(version)[3:4] == (STAGES["dev"],) else ""


def wrapper(part: str, image: str) -> str:
    """A command that stands for the Python of a container of ``image``: run with Python's arguments, it runs them in a
    new container (the project and the callboard install mounted where they are here, read only), the tests' events
    (the runner's CALLBOARD_TESTS_FD) passed back out through the container's standard output and all it prints through
    its standard error — so the Unit Tests' runner runs a container's tests as it runs another Python's. Its path."""
    from callboard import previewsimage as pi
    path = os.path.join(pi.made(pi.KEPT), f"ha-python-{os.getpid()}-{part}.sh")
    named = " ".join(shlex.quote(a) for a in pi.container(part))
    mounts = " ".join(f"-v {shlex.quote(f'{p}:{p}:ro')}" for p in dict.fromkeys((os.path.realpath(ROOT), ROOT, os.path.realpath(HOME), HOME)))
    inside = 'exec python "$@" 3>&1 1>&2'
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("#!/bin/sh\n# (callboard's previews: the tests of a row run in a container, as another Python's — callboard/previewsha.py)\n"
                 f"exec docker run --rm --init {named} -e CI=1 -e CALLBOARD_TESTS_FD=3 -e CALLBOARD_TESTS_EXCLUDE -e CALLBOARD_TESTS_ONLY "
                 f"-e PYTHONDONTWRITEBYTECODE=1 {mounts} -w {shlex.quote(ROOT)} --entrypoint sh {shlex.quote(image)} "
                 f"-c {shlex.quote(inside)} sh \"$@\" 2>&1 1>&\"$CALLBOARD_TESTS_FD\"\n")
    os.chmod(path, 0o700)   # (a command, its owner's: the cache is theirs)
    return path


# ---------------------------------------------------------------- Home Assistant started
LOGGED = re.compile(r"^\S+ \S+ (DEBUG|INFO|WARNING|ERROR|CRITICAL) \(([^)]*)\) \[([^\]]*)\] (.*)$")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
UNTESTED = "which has not been tested by Home Assistant"   # (what it says of every custom integration: not a finding)


def entry_file(held: policy.Rules | None) -> str:
    """The file of the config entry Home Assistant is started with, from the project: the one its settings name
    ([<id>] entry), else tests/fixtures/config_entry.json where that's there; "" where there's none."""
    named = held.text("entry").strip() if held is not None and "entry" in held.schema.settings else ""
    rel = named or ENTRY
    return rel if os.path.isfile(os.path.join(ROOT, rel)) else ""


def stored(domain: str, entry: dict) -> dict:
    """Home Assistant's own file of config entries (.storage/core.config_entries) with that one entry of the
    integration's in it, written as its first version of the file had them: every Home Assistant since brings it up to
    its own as it starts."""
    return {"version": 1, "minor_version": 1, "key": "core.config_entries", "data": {"entries": [{
        "entry_id": "callboardpreviews000000000000001", "version": int(entry.get("version") or 1), "domain": domain,
        "title": str(entry.get("title") or domain), "data": entry.get("data") or {}, "options": entry.get("options") or {},
        "pref_disable_new_entities": False, "pref_disable_polling": False, "source": "user",
        "unique_id": entry.get("unique_id"), "disabled_by": None}]}}


def config(folder: str, pkg: str, domain: str, entry: dict | None) -> None:
    """A config folder for Home Assistant written in ``folder``: its log at info (what's set up is said), the
    integration under custom_components, and its entry where there's one."""
    with open(os.path.join(folder, "configuration.yaml"), "w", encoding="utf-8") as fh:
        fh.write("# callboard's previews: Home Assistant started with the integration (callboard/previewsha.py)\nlogger:\n  default: info\n")
    shutil.copytree(os.path.join(ROOT, pkg), os.path.join(folder, "custom_components", domain), ignore=shutil.ignore_patterns("__pycache__"))
    if entry is not None:
        os.makedirs(os.path.join(folder, ".storage"))
        with open(os.path.join(folder, ".storage", "core.config_entries"), "w", encoding="utf-8") as fh:
            json.dump(stored(domain, entry), fh)


def records(log: str) -> list[tuple[str, str, str]]:
    """Home Assistant's log as what it logged: (its level, its logger, the message with the lines under it — a
    traceback's) each; the lines that aren't its own (the container's start) left out."""
    out: list[tuple[str, str, str]] = []
    for line in ANSI.sub("", log).splitlines():
        m = LOGGED.match(line)
        if m:
            out.append((m[1], m[3], m[4]))
        elif out and line.strip() and not line.startswith(("s6-", "[", "/package/")):
            out[-1] = (out[-1][0], out[-1][1], out[-1][2] + "\n" + line)
    return out


def findings(log: str, domain: str, entry: bool) -> tuple[list[str], list[str], bool]:
    """What Home Assistant's log says of the integration: (its errors, its warnings, whether it started). An error is
    one logged of the integration (by its own loggers, or naming it), and with an entry to set up, that entry not set
    up; a warning the same at that level — but for the one Home Assistant gives every custom integration."""
    errors, warnings = [], []
    own = re.compile(rf"\b{re.escape(domain)}\b")
    for level, logger, text in records(log):
        if level not in ("WARNING", "ERROR", "CRITICAL") or not (own.search(logger) or own.search(text)):
            continue
        if level == "WARNING" and UNTESTED in text:
            continue
        # (an entry Home Assistant couldn't set up is said as a warning where it'll try again: not set up all the same)
        failed = level != "WARNING" or "not ready yet" in text or "Setup failed" in text
        (errors if failed else warnings).append(f"{level} [{logger}] {text}")
    started = STARTED in log
    if started and entry and not errors and not re.search(rf"Setup of domain {re.escape(domain)} took", log):
        errors.append(f"Home Assistant started, and never set up {domain}: its log says nothing of its setup")
    return errors, warnings, started


def start(ref: str, part: str, pkg: str, domain: str, entry: dict | None, wait: float = START, step: float = 2.0) -> tuple[str, str]:
    """Home Assistant started in a container of its image as it ships, with the integration in its config (and its
    entry), given until it says it has started, then stopped: (its log, "") or ("", why it couldn't be tried)."""
    from callboard import previewsimage as pi
    name = pi.container(part)[1]
    folder = tempfile.mkdtemp(prefix="callboard-ha-config-")
    try:
        config(folder, pkg, domain, entry)
        for cmd in (("create", "--name", name, ref), ("cp", f"{folder}/.", f"{name}:/config"), ("start", name)):
            got = docker(*cmd, timeout=300)
            if got.returncode != 0:
                return "", f"Home Assistant couldn't be started in a container of {ref}: {last_of(got)}"
        end = time.monotonic() + wait
        log = ""
        while time.monotonic() < end:
            got = docker("logs", name, timeout=60)
            log = (got.stdout or "") + (got.stderr or "")
            if STARTED in log or docker("inspect", "--format", "{{.State.Running}}", name, timeout=60).stdout.strip() != "true":
                break
            time.sleep(step)
        docker("stop", "--time", "20", name, timeout=60)
        got = docker("logs", name, timeout=60)
        return (got.stdout or "") + (got.stderr or "") or log, ""
    finally:
        docker("rm", "-f", name, timeout=60)
        pi.stopped(part)
        shutil.rmtree(folder, ignore_errors=True)


def started(t, row: Row, ref: str, pkg: str, domain: str, held: policy.Rules | None) -> str:
    """Home Assistant started with the integration, for an image's row, as one more test of the run: failed with what
    its log says of the integration where that's an error (or its entry wasn't set up), each warning of it one of the
    run's. "" or why it couldn't be tried (the row's start not run)."""
    rel = entry_file(held)
    entry = None
    if rel:
        try:
            with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
                entry = json.load(fh)
        except (OSError, ValueError) as e:
            return f"{rel} couldn't be read as a config entry: {e}"
        if not isinstance(entry, dict):
            return f"{rel} isn't a config entry: a table of title, data and options"
    if t.progress is not None:
        t.progress.show(f"starting {row.name} with {domain}", ticking=True)
    log, why = start(ref, f"start-{row.kind}", pkg, domain, entry)
    if why:
        return why
    errors, warnings, up = findings(log, domain, entry is not None)
    if not up and not errors:
        return f"{row.name} didn't start within {START} seconds, and its log says nothing of {domain}"
    t.begin(f"{row.name} started")
    t.where = row.name
    if row.name not in t.ran:
        t.ran.append(row.name)
    try:
        t.grow(1)
        t.settle()
        for text in dict.fromkeys(warnings):
            t.warn(1, f"{row.name}, started with {domain}, logged: {text}")
        name = f"Home Assistant starts with {domain}" + (" and sets up its entry" if entry is not None else "")
        t.end(name, bool(errors), False, "\n\n".join(dict.fromkeys(errors)))
        if entry is None and not errors:
            note = (f"{row.name} started and found {domain}, but nothing set it up: there's no config entry to start it with "
                    f"({ENTRY}, or [{held.id if held is not None else BAR}] entry)")
            if not issue("notice", note, where=row.name):
                print(note)
    finally:
        t.where = ""
    return ""


# ---------------------------------------------------------------- the run
def chosen(args: list[str]) -> tuple[set[str], bool, list[str], str]:
    """The run's own options taken from its arguments: (the rows asked for — all where none is, whether --fresh, the
    rest: the runner's own, "" or what's wrong with them)."""
    only: set[str] = set()
    fresh, rest, i = False, [], 0
    while i < len(args):
        a = args[i]
        if a == "--fresh":
            fresh = True
        elif a == "--row" or a.startswith("--row="):
            value = a.split("=", 1)[1] if "=" in a else (args[i + 1] if i + 1 < len(args) else "")
            i += 0 if "=" in a else 1
            if value not in KINDS:
                return only, fresh, rest, f"--row {value}: one of {', '.join(KINDS)}"
            only.add(value)
        else:
            rest.append(a)
        i += 1
    return only or set(KINDS), fresh, rest, ""


def not_run(why: str) -> int:
    """The previews couldn't be set up at all: said, and nothing known (grey on the board, not a failure of the code)."""
    line = result(f"not run: {why}")
    print(line)
    said(line)
    return policy.NOTRUN


def main(argv: list[str], held: policy.Rules | None) -> int:
    """``callboard tool previews`` for a Home Assistant integration: each row's tests, then Home Assistant started in
    its images, one tally and one result for all of it."""
    from callboard import unittests
    only, fresh, args, wrong = chosen(list(argv))
    if wrong:
        print(wrong, file=sys.stderr)
        return policy.BROKEN
    pkg, domain = integration()
    unittests.BAR = BAR   # (the tests' bar this block's own)
    n, args = unittests.workers(None, args)
    feed = feeding()
    began = time.monotonic()
    flags = strict(pkg) if held is None or "strict" not in held.schema.settings or held.on("strict") else ()
    try:
        listed = [r for r in rows(fresh) if r.kind in only]
    except LookupError as e:
        return not_run(str(e))
    t = unittests.Tally()
    t.held = held
    if held is not None:   # (what a warning is among the board's issues, as [<id>] warnings holds it)
        t.warn_level = unittests.SKIP_ISSUE.get(held.level("warnings"), "")
    ran = 0

    def skipped(row: Row, why: str) -> None:
        t.notrun.append(f"{row.name} not run: {why}")

    with unittests.linked_tmp():   # (its temp folders reached through a symlink, as Unit Tests' are)
        for row in listed:
            if not row.kit:
                skipped(row, f"there's no test kit for it on PyPI ({KIT}, or a {OLD_KIT} that pins it)")
                continue
            python, why = environment(row, fresh, t.waiting)
            if why:
                skipped(row, why)
                continue
            run_tests(t, row, python, args, flags, n)
            ran += 1
        images = [k for k in ("image", "dev") if k in only]
        if images:
            ran += in_images(t, images, pkg, domain, held, args, flags, fresh)
    old = names_old_kit()
    newest = next((r for r in listed if r.kind == "stable" and r.kit.startswith(f"{KIT}==")), None)
    if old and newest is not None:   # (the project's own environment can't follow Home Assistant: said, as a note)
        note = (f"{old} asks for {OLD_KIT}, whose last release is for an older Home Assistant than {newest.version}: "
                f"the project's own tests stay on that one until it asks for {KIT} (Home Assistant's own kit, a release for each of its)")
        if not issue("notice", note):
            print(note)
    if not ran:
        for line in t.notrun:
            print(line)
        return not_run("; ".join(t.notrun) or "no row of Home Assistant to run")
    return unittests.conclude(t, held, began, feed)


def in_images(t, kinds: list[str], pkg: str, domain: str, held: policy.Rules | None, args: list[str], flags: tuple[str, ...], fresh: bool) -> int:
    """The images' rows: each image pulled, the tests run in a container of it with its kit, Home Assistant started in
    another. How many of the rows ran; what couldn't is said as not run (``Tally.notrun``)."""
    from callboard import previewsimage as pi
    ran = 0
    t.waiting("asking Docker")
    why = pi.docker_up(say=lambda text: None) if shutil.which("docker") else "Docker isn't on this computer (the images of Home Assistant run in it)"
    if why:
        t.notrun.extend(f"{Row(k, '', tag=TAGS[k]).name} not run: {why}" for k in kinds)
        return 0
    try:
        own = files_of(KIT)
    except (OSError, ValueError, LookupError):   # (PyPI not reached: only what's a dev build has a kit to ask for)
        own = {}
    with pi.stopping():   # (its containers stop with it, however it ends)
        pi.sweep()
        for kind in kinds:
            row = Row(kind, "", tag=TAGS[kind])
            t.waiting(f"pulling {IMAGE}:{row.tag}")
            ref, why = pulled(row.tag, fresh)
            if not why:
                row.version = image_version(ref)
                row.kit = kit_of_image(row.version, own) if row.version else ""
                why = "" if row.kit else f"there's no test kit for the Home Assistant in {ref} ({row.version or 'it names no version'})"
            if why:
                t.notrun.append(f"{row.name} not run: {why}")
                continue
            t.waiting(f"adding the test kit to {row.name}")
            image, why = ready(ref, row.tag, row.kit, others())
            if why:
                t.notrun.append(f"{row.name}'s tests not run: {why}")
            else:
                exe = wrapper(f"tests-{kind}", image)
                try:
                    run_tests(t, row, exe, [*args, "-p", "no:cacheprovider"], flags, 1)
                finally:
                    pi.stopped(f"tests-{kind}")
                    try:
                        os.unlink(exe)
                    except OSError:
                        pass
            why = started(t, row, ref, pkg, domain, held)
            if why:
                t.notrun.append(f"{row.name}'s start not run: {why}")
            ran += 1
    return ran
