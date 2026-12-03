#!/usr/bin/env python3
"""What the project depends on, kept current: each dependency's version as the project pins it, against the newest
release upstream (looked up once a day; callboard runs it at the end of every run), and the known vulnerabilities in
them (callboard/cves.py).

    callboard tool upkeep              # the report; a pin a minor or patch release behind is moved to it
    callboard tool upkeep --fresh      # asks upstream again rather than using the day's answers
    callboard tool upkeep --report     # looks, changes nothing
    callboard tool upkeep --callboard  # the same, as the box callboard shows at the end of a run
    callboard tool upkeep --cves IMAGE # GitHub's: the CVEs to act on in that image, as warnings; never fails
    callboard tool upkeep --hashes     # every pinned download hash and base-image digest worked out again

The dependencies it finds by itself:

  - the npm packages each package.json pins (the project's own and one folder down; [upkeep] packages names them
    instead), moved with npm so the lock moves too;
  - the Python packages pinned with == in requirements*.txt and pyproject.toml ([upkeep] requirements names the files
    instead), moved in the file (one pinned with hashes is a prompt: its hashes move with it, by hand);
  - the check tools the project pins in its own dev/tools.toml (callboard/pins.py moves them: tried first, then taken);
  - the base images of the Dockerfile ([upkeep] dockerfile; "Dockerfile" by default): each FROM's image against its
    newest release cycle (endoflife.date; the newest LTS where it has them). A new one is a prompt, never moved; an
    image pinned by digest has its digest moved to its tag's current one.

Anything else is listed in callboard.toml, a line each ([upkeep] also):

    also = [
      "ffmpeg: ARG FFMPEG from page:https://ffmpeg.org/releases/ /ffmpeg-(\\d+(?:\\.\\d+)+)\\.tar\\.xz/; cve=cpe:ffmpeg:ffmpeg",
      "oxipng: ARG OXIPNG from github:oxipng/oxipng; cve=osv:crates.io:oxipng",
      "Schema: app/schema.py /SCHEMA_CHECKED = \\"([^\\"]+)\\"/ from pypi:homeassistant; major=0; check=python3 dev/keys.py {version}",
    ]

    <name>: <where its pin is> from <where its releases are>[; <option>=<value>]...

Where the pin is: ``ARG <NAME>`` (in the Dockerfile), or a file and a pattern whose first group is the version
(``<path> /<pattern>/``). Where its releases are: ``github:<owner>/<repo>``, ``npm:<package>``, ``pypi:<package>``,
``endoflife:<product>`` or ``page:<url> /<pattern>/`` (the greatest version the pattern finds on that page). Options:
``major=<n>`` (how many leading numbers make a major release: 1; 0 takes every release), ``built=<url>`` (moved only
once that URL exists), ``check=<command>`` (run first; the pin moves only when it exits 0), ``sum=<ARG>@<url>`` (a
Dockerfile ARG holding the SHA-256 of that download, moved with the version; more than once for more), ``cve=cpe:
<vendor>:<product>`` or ``cve=osv:<ecosystem>:<name>`` (where its CVEs are looked up), ``repo=<owner>/<repo>`` and
``tag=<its tags' name>`` (when a release was made), ``manual`` (never moved here: a prompt), ``todo=<what moving it
takes>``. ``{version}`` in a URL, a command or a tag's name is the new version.

A dependency meant to stay where it is: [upkeep] hold = ["<name>: <the newest version the choice covers>"].

Pins are moved only where the checkout's branch says so ([upkeep] move, as the gate that branch belongs to holds it):
all (minor and patch releases moved, majors a prompt), minor (a major is a line, not a prompt: it comes with the
development branch) or none (reported only).
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import queue
import re
import shlex
import socket
import ssl
import subprocess
import sys
import threading
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import checks, home, policy, schemas  # noqa: E402 — the check tools' shared code, the cache, the rules (callboard.toml)

if TYPE_CHECKING:
    from callboard.cves import Judged

ROOT = checks.ROOT
SCHEMA = schemas.UPKEEP
A_DAY = 24 * 3600
TIMEOUT = 20   # an answer waited on (each read)
CONNECT = 5    # a connection to one of a host's addresses
DEADLINE = 45  # one dependency's whole look (its requests, every address tried): past it, not reached this time
WIDTH = 66  # callboard's box: the lines --callboard prints fit it
AGENT = "callboard-upkeep"
SKIP = (".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build")   # (folders nothing of the project's own is read from)


def _slug(root: str) -> str:
    """A project's own name for its saved answers: its folder's, and a few letters of its path (two of a name apart)."""
    real = os.path.realpath(root)
    return re.sub(r"[^a-z0-9]+", "-", os.path.basename(real).lower()).strip("-") + "-" + hashlib.sha256(real.encode()).hexdigest()[:8]


def saved(name: str, root: str | None = None) -> str:
    """Where a look's answers are kept for the project: the cache's ``upkeep`` folder, a file of its own."""
    return os.path.join(home.cache(root or ROOT), "upkeep", f"{_slug(root or ROOT)}-{name}")


def rules_now() -> policy.Rules | None:
    """[upkeep]'s rules at the gate whose rules hold; None without a callboard.toml, or in a project whose file has no
    Dependencies integration (the tool run by hand there: every setting as it is by default)."""
    path = policy.find_file()
    if not path:
        return None
    try:
        if not any(i["kind"] == "upkeep" for i in policy.Config(path).integrations(all_=True)):
            return None
    except policy.ConfigError:
        pass   # (said by levels(), as every tool says a file it can't read)
    return checks.levels("upkeep")


def said(name: str) -> list[str]:
    """A list setting of [upkeep] as callboard.toml says it ([] when it doesn't)."""
    r = rules_now()
    try:
        return r.items(name) if r else []
    except (KeyError, policy.ConfigError):
        return []


def text_of(name: str) -> str:
    """A text setting of [upkeep] as callboard.toml says it ("" when it doesn't)."""
    r = rules_now()
    try:
        return (r.text(name) if r else "") or ""
    except (KeyError, policy.ConfigError):
        return ""


# A dependency meant to stay where it is, by choice: its name -> the newest version the choice covers (it prompts again
# once upstream passes that): [upkeep] hold. Empty: nothing is held.
HOLD: dict[str, str] = {}
DOCKERFILE = os.path.join(ROOT, "Dockerfile")   # ([upkeep] dockerfile: _setup)


def _move_on(cfg: policy.Config, id_: str, branch: str) -> str:
    """What upkeep moves itself in a checkout of that branch: ``move`` as the gate that branch belongs to says it
    ([upkeep.<gate>] over [upkeep]), since the pins a branch takes are the ones merged into it."""
    ctx = policy.Context(root=cfg.root, config=cfg.path, branch=branch, rules=policy.stage_of_branch(cfg.own, branch))
    return cfg.rules(id_, ctx).text("move") or "none"


def moves() -> str:
    """What this checkout's branch lets upkeep move: all, minor or none (_move_on(); none without a callboard.toml)."""
    r = rules_now()
    if not r:
        return "none"
    if not r.ctx.branch:
        return r.text("move") or "none"
    return _move_on(policy.Config(r.ctx.config or policy.find_file()), r.id, r.ctx.branch)


def moves_on() -> str:
    """The branch a pin behind is moved on by itself: of callboard.toml's gates' branches (dev's, then release's), the
    first whose checkout moves every pin (_move_on() "all"); "" when neither does (or there's no callboard.toml)."""
    path = policy.find_file()
    if not path:
        return ""
    cfg = policy.Config(path)
    id_ = next((i["id"] for i in cfg.integrations(all_=True) if i["kind"] == "upkeep"), "")
    if not id_:
        return ""
    for name in dict.fromkeys((cfg.development_branch(), cfg.release_branch())):
        if name and _move_on(cfg, id_, name) == "all":
            return name
    return ""


class Offline(Exception):
    """Upstream couldn't be reached (and there's no answer from the last day to go by)."""


_asking = threading.local()   # the dependency this thread is looking up (lookup)
WHERE: dict[str, str] = {}    # dependency -> the host it's waiting on now, for the bar


def _connect(address, timeout=None, source_address=None, **kw):
    """socket.create_connection, but IPv4 addresses first and CONNECT seconds for each: a network whose IPv6 goes nowhere
    (or a dead address of the many a registry lists) is passed over in seconds, not TIMEOUT for every address in turn.
    The answer is then waited on for TIMEOUT."""
    host, port = address
    infos = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
    infos.sort(key=lambda i: i[0] != socket.AF_INET)
    err: OSError | None = None
    for family, kind, proto, _, addr in infos:
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(CONNECT)
            if source_address:
                sock.bind(source_address)
            sock.connect(addr)
            sock.settimeout(timeout)
            return sock
        except OSError as e:
            err = e
            sock.close()
    raise err or OSError(f"no address for {host}")


class _HTTPS(http.client.HTTPSConnection):
    def connect(self):
        self._create_connection = _connect  # (http.client's hook: the proxy's address too, when there is one)
        super().connect()


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self):
        self.tls = ssl.create_default_context()  # (as urllib's own: the system's certificates, the host name checked)
        super().__init__(context=self.tls)

    def https_open(self, req):
        return self.do_open(_HTTPS, req, context=self.tls)


_OPENER = urllib.request.build_opener(_HTTPSHandler())


def _open(req):
    name = getattr(_asking, "name", None)
    if name:
        WHERE[name] = urllib.parse.urlsplit(req.full_url).hostname or ""
    return _OPENER.open(req, timeout=TIMEOUT)


def _get(url: str, accept: str = "*/*") -> str:
    headers = {"User-Agent": AGENT, "Accept": accept}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token and url.startswith("https://api.github.com/"):   # (GitHub's API answers 60 times an hour without one)
        headers["Authorization"] = f"Bearer {token}"
    with _open(urllib.request.Request(url, headers=headers)) as r:
        return r.read().decode("utf-8", "replace")


def _json(url: str):
    return json.loads(_get(url, "application/json"))


def parse(version: str) -> tuple[int, ...]:
    """A version's numbers: "v3.2.1", "99.0-r1", "3.15-slim-trixie" → (3, 2, 1), (99, 0), (3, 15)."""
    m = re.match(r"v?(\d+(?:\.\d+)*)", version.strip())
    if not m:
        raise ValueError(f"not a version: {version!r}")
    return tuple(int(x) for x in m.group(1).split("."))


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _pin(path: str, pattern: str) -> str:
    m = re.search(pattern, _read(path))
    if not m:
        raise ValueError(f"no {pattern!r} in {os.path.relpath(path, ROOT)}")
    return m.group(1)


def _repin(path: str, pattern: str, new: str) -> str:
    """The pin ``pattern`` (its group 1) in ``path`` set to ``new``; what changed."""
    text = _read(path)
    m = re.search(pattern, text)
    if not m:
        raise ValueError(f"no {pattern!r} in {os.path.relpath(path, ROOT)}")
    _write(path, text[:m.start(1)] + new + text[m.end(1):])
    return f"{os.path.relpath(path, ROOT)}: {m.group(1)} → {new}"


# ---------------------------------------------------------------- upstream
def _exists(url: str) -> bool:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": AGENT})
    try:
        with _open(req):
            return True
    except urllib.error.HTTPError as e:
        e.close()
        return False


def _sha256_of(url: str) -> str:
    """The SHA-256 of what ``url`` serves, streamed: what a Dockerfile checks a download against."""
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    h = hashlib.sha256()
    with _open(req) as r:
        while chunk := r.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def github_release(repo: str) -> Callable[[], str]:
    """What asks a GitHub repo for its latest release's version."""
    return lambda: _json(f"https://api.github.com/repos/{repo}/releases/latest")["tag_name"].lstrip("v")


def npm_latest(package: str) -> Callable[[], str]:
    """What asks npm for a package's latest version."""
    return lambda: _json(f"https://registry.npmjs.org/{urllib.parse.quote(package, safe='@')}/latest")["version"]


def pypi_latest(package: str) -> Callable[[], str]:
    """What asks PyPI for a package's newest release (a pre-release, or one taken back, is not one to pin)."""
    def newest() -> str:
        got = _json(f"https://pypi.org/pypi/{urllib.parse.quote(package)}/json")
        stable = [v for v, files in (got.get("releases") or {}).items()
                  if re.fullmatch(r"v?\d+(?:\.\d+)*", v) and files and not all(f.get("yanked") for f in files)]
        return max(stable, key=parse) if stable else str(got["info"]["version"])
    return newest


# ---------------------------------------------------------------- the dependencies
@dataclass
class Dep:
    """A dependency: the version the project pins and upstream's newest, and how its pin is moved."""
    name: str
    have: Callable[[], str]  # the version the project pins
    newest: Callable[[], str]  # upstream's newest release
    where: str  # where the project's version is held
    major: int = 1  # how many leading numbers make the major version (a base image: all of them; 0: every release taken)
    bump: Callable[[str], str] | None = None  # moves the pin to a version; what changed. None: a prompt whatever the release
    cant: str = ""  # what moving it takes, for the prompt
    package: str = ""  # an npm package of a package.json: moved with that folder's others in one npm install (check)
    folder: str = ""   # (npm) its package.json's folder, from the project
    prefix: str = ""   # (npm) how its pin is written: "" exact, ^ or ~ (kept when it's moved)
    kind: str = "listed"  # npm, python, tool, image or listed: how it was found
    pypi: str = ""     # (python) its name on PyPI
    cve: tuple[str, ...] = ()   # (listed) where its CVEs are looked up: ("cpe", vendor, product) or ("osv", ecosystem, name)
    repo: str = ""     # the GitHub repository its releases are in (when the last came out)
    tag: str = ""      # its tags' name there ("v{version}"): when the release we have was made


KINDS = {"image": ("base image", "base images"), "npm": ("npm package", "npm packages"), "python": ("Python package", "Python packages"),
         "tool": ("check tool", "check tools"), "listed": ("listed in callboard.toml", "listed in callboard.toml")}


def kinds(deps: list[Dep]) -> str:
    """What the dependencies are, in a few words: "2 base images, 14 npm packages, 5 listed in callboard.toml"."""
    return ", ".join(f"{n} {KINDS[k][n != 1]}" for k in KINDS if (n := sum(d.kind == k for d in deps)))


def _folders(root: str) -> list[str]:
    """The project's folder and those one down, as paths from it ("" first): where its own files are looked for."""
    try:
        down = sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)) and d not in SKIP and not d.startswith("."))
    except OSError:
        down = []
    return ["", *down]


# ---- npm: every package a package.json pins
WEB_SECTIONS = ("devDependencies", "dependencies")  # (npm ci installs both; each package stays in its own when moved)
PINNED = re.compile(r"^([~^]?)v?(\d+(?:\.\d+)*)$")   # (a version, exact or with npm's ^ / ~; a range, a tag or a URL is npm's to resolve)
NPM_TIMEOUT = 300


def package_files(root: str, named: list[str] | None = None) -> list[str]:
    """The package.json files kept, as paths from the project: those [upkeep] packages names, else each one found in the
    project's folder and one down."""
    found = named or [os.path.join(f, "package.json") for f in _folders(root)]
    return [p for p in found if os.path.isfile(os.path.join(root, p))]


def packages_of(path: str) -> dict[str, str]:
    """Every package a package.json pins, either section: name → version as written."""
    got = json.loads(_read(path))
    return {name: version for section in WEB_SECTIONS for name, version in (got.get(section) or {}).items() if isinstance(version, str)}


def npm_install(folder: str, pins: dict[str, str], prefix: str = "") -> None:
    """Moves pins in ``folder``'s package.json with npm, every one in one install (npm resolves them together, once), so
    its package-lock.json moves with them (and node_modules). ValueError (npm's own words) or TimeoutExpired."""
    how = ["--save-exact"] if not prefix else [f"--save-prefix={prefix}"]
    got = subprocess.run(["npm", "install", "--prefix", folder, *how, "--no-audit", "--no-fund",
                          *(f"{p}@{v}" for p, v in pins.items())], capture_output=True, text=True, timeout=NPM_TIMEOUT)
    if got.returncode:
        lines = [ln.removeprefix("npm error ").strip() for ln in (got.stderr or got.stdout).splitlines()]
        lines = [ln for ln in lines if ln and not ln.startswith(("A complete log", "/", "In most cases"))]
        raise ValueError(f"npm couldn't install {', '.join(f'{p}@{v}' for p, v in pins.items())}: " + " ".join(lines)[:300])


def npm_deps(root: str, files: list[str]) -> list[Dep]:
    """The npm packages pinned in those package.json files (paths from ``root``), each a Dep moved by npm with its lock."""
    out = []
    for rel in files:
        path, folder = os.path.join(root, rel), os.path.dirname(rel)
        try:
            pinned = packages_of(path)
        except (OSError, ValueError):
            continue
        for package, version in pinned.items():
            m = PINNED.match(version)
            if not m:
                continue
            prefix = m.group(1)

            def have(path=path, package=package) -> str:
                return packages_of(path)[package].lstrip("^~v")

            def bump(new: str, path=path, package=package, rel=rel, prefix=prefix, have=have) -> str:
                old = have()
                npm_install(os.path.dirname(path), {package: new}, prefix)
                return f"{rel} (and its lock): {package} {old} → {new}"
            how = "--save-exact" if not m.group(1) else f"--save-prefix={m.group(1)}"
            out.append(Dep(package, have, npm_latest(package), f"its pin in {rel}", bump=bump, package=package, folder=folder,
                           prefix=m.group(1), kind="npm",
                           cant=f"{package} in {rel} (npm install --prefix {folder or '.'} {how} {package}@<version>); "
                                "the project's tests then say whether everything still builds and passes."))
    return out


# ---- Python: the packages pinned with ==
REQUIREMENT = re.compile(r"(?m)^[ \t]*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]\n]*\])?[ \t]*==[ \t]*([0-9][^\s;#\\,]*)")
QUOTED = re.compile(r"""["']([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]\n"']*\])?[ \t]*==[ \t]*([0-9][^\s;#"',]*)""")


def requirement_files(root: str, named: list[str] | None = None) -> list[str]:
    """The files Python's pins are read from, as paths from the project: those [upkeep] requirements names, else each
    requirements*.txt in the project's folder and one down, and its pyproject.toml."""
    if named:
        return [p for p in named if os.path.isfile(os.path.join(root, p))]
    out = []
    for f in _folders(root):
        try:
            names = sorted(os.listdir(os.path.join(root, f)))
        except OSError:
            continue
        out += [os.path.join(f, n) for n in names if re.fullmatch(r"requirements[\w.-]*\.txt", n)]
    return out + (["pyproject.toml"] if os.path.isfile(os.path.join(root, "pyproject.toml")) else [])


def python_deps(root: str, files: list[str]) -> list[Dep]:
    """The Python packages pinned with == in those requirements files and pyproject.toml (paths from ``root``), each a Dep
    moved in its file (by hand where the file keeps their hashes)."""
    out = []
    for rel in files:
        path = os.path.join(root, rel)
        try:
            text = _read(path)
        except OSError:
            continue
        toml = rel.endswith(".toml")
        hashed = "--hash" in text   # (pinned with its files' hashes: they move with the version, by hand or the tool that wrote them)
        for name, _ in (QUOTED if toml else REQUIREMENT).findall(text):
            lead = r"""["']""" if toml else r"(?m)^[ \t]*"
            pattern = lead + re.escape(name) + r"(?:\[[^\]\n]*\])?[ \t]*==[ \t]*" + (r"""([0-9][^\s;#"',]*)""" if toml else r"([0-9][^\s;#\\,]*)")
            out.append(Dep(name, (lambda path=path, pattern=pattern: _pin(path, pattern)), pypi_latest(name), f"its pin in {rel}",
                           bump=None if hashed else (lambda new, path=path, pattern=pattern: _repin(path, pattern, new)), kind="python", pypi=name,
                           cant=f"{name} in {rel}" + (", and its hashes there" if hashed else "") + "; the project's tests then say whether it still passes."))
    return out


# ---- the check tools the project pins itself (dev/tools.toml)
def tool_deps(root: str) -> list[Dep]:
    """The check tools' pins as dependencies, where the project keeps its own (dev/tools.toml): asked and moved by
    callboard/pins.py, as the Integrations page does (each new version tried with the project's settings first). A tool
    the project installs itself (its package.json's) is among the npm packages."""
    own = os.path.join(root, "dev", "tools.toml")
    if not os.path.isfile(own):
        return []
    from callboard import catalog, pins
    with open(own, "rb") as fh:
        table = tomllib.load(fh)
    out = []
    for key, t in catalog.tool_pins(root).items():
        if t.get("own") or not t.get("upstream") or not isinstance(table.get(key), dict):
            continue

        def have(key=key) -> str:
            with open(own, "rb") as fh:
                return str(tomllib.load(fh)[key]["version"])

        def bump(new: str, key=key, t=t, have=have) -> str:
            old = have()
            pins.move(root, key, new)
            return f"dev/tools.toml: {t['name']} {old} → {new}"
        cant = str(table[key].get("cant") or f"A new {t['name']} major: its version in dev/tools.toml, then what its check finds now "
                                             "(fixed in the code, or its settings tuned with your say).")
        up = str(t["upstream"])   # (asked as every dependency is, over this tool's own connections; Maven's by callboard/pins.py)
        newest = (upstream(f"{up}:{t['package']}") if up in ("npm", "pypi") else upstream(up) if up.startswith("github:")
                  else (lambda t=t: pins.newest(t)))
        out.append(Dep(t["name"], have, newest, "its version in dev/tools.toml", major=int(t.get("major") or 1),
                       bump=bump, cant=cant, kind="tool"))
    return out


# ---- the Dockerfile's base images
# A library image -> its product at endoflife.date (the first that answers), where the name isn't the same.
PRODUCTS = {"node": ("nodejs",), "golang": ("go",), "postgres": ("postgresql",), "mongo": ("mongodb",), "alpine": ("alpine-linux", "alpine"),
            "httpd": ("apache-http-server", "apache"), "amazoncorretto": ("amazon-corretto",)}
# A release's code name as its number, for a tag that names it (trixie-slim): those known here, and each one endoflife.date
# has told since (kept with the day's answers).
CODENAMES: dict[str, str] = {"bullseye": "11", "bookworm": "12", "trixie": "13", "forky": "14", "duke": "15",
                             "focal": "20.04", "jammy": "22.04", "noble": "24.04"}
FROM = re.compile(r"(?im)^[ \t]*FROM[ \t]+(?:--\S+[ \t]+)*(\S+)(?:[ \t]+AS[ \t]+(\S+))?")
ARG = re.compile(r"(?m)^[ \t]*ARG[ \t]+(\w+)=(\S+)")


def base_images(dockerfile: str) -> list[dict]:
    """Each image the Dockerfile builds on (a FROM that isn't an earlier stage, or scratch), once: {"image", "tag",
    "digest", "arg": the ARG its tag is in ("" when it's on the FROM line)}."""
    try:
        text = _read(dockerfile)
    except OSError:
        return []
    args = {name: value.strip("\"'") for name, value in reversed(ARG.findall(text))}   # (the first of a name: its default)
    out: list[dict] = []
    stages: set[str] = set()
    for raw, alias in FROM.findall(text):
        named = re.search(r"\$\{?(\w+)", raw)
        ref = re.sub(r"\$\{?(\w+)\}?", lambda m: args.get(m.group(1), ""), raw)
        mine = ref.lower() in stages
        if alias:
            stages.add(alias.lower())
        if mine or ref == "scratch" or not ref:
            continue
        image, _, digest = ref.partition("@")
        last = image.rsplit("/", 1)[-1]
        name, tag = (image.rsplit(":", 1) if ":" in last else (image, ""))
        if not any(o["image"] == name and o["tag"] == tag for o in out):
            out.append({"image": name, "tag": tag, "digest": digest, "arg": named.group(1) if named else ""})
    return out


def _library(image: str) -> str:
    """A Docker Hub library image's name (python, library/python, docker.io/library/python); "" for any other."""
    parts = image.removeprefix("docker.io/").removeprefix("library/").split("/")
    return parts[0] if len(parts) == 1 else ""


def cycles(product: str) -> list[dict]:
    """A product's release cycles at endoflife.date, newest first: [{"cycle": "3.15", "releaseDate": …, "lts": …, "codename": …}]."""
    names = PRODUCTS.get(product, (product,))
    for n, name in enumerate(names):
        try:
            return _json(f"https://endoflife.date/api/{name}.json")
        except urllib.error.HTTPError as e:
            e.close()
            if e.code != 404 or n == len(names) - 1:
                raise ValueError(f"endoflife.date has no {name}" if e.code == 404 else f"endoflife.date: {e.code}") from None
    raise ValueError(f"endoflife.date has no {product}")


def newest_cycle(product: str, today: str = "") -> str:
    """The newest release cycle of a product that's out: its newest LTS where it has them (Node), else its newest."""
    today = today or time.strftime("%Y-%m-%d")
    got = [c for c in cycles(product) if isinstance(c, dict) and re.match(r"\d", str(c.get("cycle") or ""))]
    for c in got:   # (each code name it tells, for a tag that names one)
        if c.get("codename"):
            CODENAMES[str(c["codename"]).split()[0].lower()] = str(c["cycle"])
    out = [c for c in got if str(c.get("releaseDate") or "") <= today]
    lts = [c for c in out if c.get("lts") and (c["lts"] is True or str(c["lts"]) <= today)]
    best = max(lts or out, key=lambda c: parse(str(c["cycle"])), default=None)
    if best is None:
        raise ValueError(f"endoflife.date lists no release of {product}")
    return str(best["cycle"])


def tag_version(tag: str) -> str:
    """The version a tag names: its leading numbers (3.15-slim-trixie → 3.15), else its code name's (trixie-slim → 13)."""
    m = re.match(r"v?(\d+(?:\.\d+)*)", tag)
    if m:
        return m.group(1)
    for word in re.split(r"[-_.]", tag.lower()):
        if word in CODENAMES:
            return CODENAMES[word]
    raise ValueError(f"the tag {tag!r} names no version")


def image_deps(root: str, dockerfile: str) -> list[Dep]:
    """The base images that Dockerfile builds on: each Docker Hub library image with a version tag, a Dep moved by hand."""
    rel = os.path.relpath(dockerfile, root)
    out = []
    for img in base_images(dockerfile):
        product = _library(img["image"])
        if not product or not img["tag"]:
            continue   # (another registry's, or no tag: nowhere to ask by itself; listed in [upkeep] also when it's wanted)
        try:
            tag_version(img["tag"])
        except ValueError:
            continue   # (latest, a name of its own: nothing to compare)

        def have(image=img["image"]) -> str:
            now = next((i for i in base_images(dockerfile) if i["image"] == image), None)
            if now is None:
                raise ValueError(f"no {image} image in {rel}")
            return tag_version(now["tag"])

        def newest(product=product, have=have) -> str:
            width = len(parse(have()))   # (as exact as the tag: 3 is current while Python is 3.x; 3.15 until 3.16)
            return ".".join(str(x) for x in parse(newest_cycle(product))[:width])
        title = product.title() if product.islower() else product
        where = f"ARG {img['arg']} in {rel}" if img["arg"] else f"its FROM line in {rel}"
        out.append(Dep(title, have, newest, where, major=9, kind="image",
                       cant=f"A new {title}: {where}, once the image builds on it and the project's tests pass in it."))
    return out


def refresh_digests(root: str | None = None, dockerfile: str | None = None) -> list[str]:
    """Each base image pinned by digest (image:tag@sha256:…) moved to its tag's current digest (Docker Hub): how a base
    image's patch releases reach an image built from a digest, not a tag someone could re-push. What changed, a line each."""
    dockerfile = dockerfile or DOCKERFILE
    out = []
    for img in base_images(dockerfile):
        if not img["digest"].startswith("sha256:") or not img["tag"]:
            continue
        name = img["image"].removeprefix("docker.io/")
        if "." in name.split("/")[0] or name.count("/") > 1:
            continue   # (another registry's: not asked)
        repo = name if "/" in name else f"library/{name}"
        got = str(_json(f"https://hub.docker.com/v2/repositories/{repo}/tags/{urllib.parse.quote(img['tag'])}").get("digest") or "")
        if got.startswith("sha256:") and got != img["digest"]:
            _write(dockerfile, _read(dockerfile).replace(img["digest"], got))
            out.append(f"{img['image']}:{img['tag']}: its digest moved to the tag's current ({got[:19]}…)")
    return out


# ---- the ones callboard.toml lists ([upkeep] also)
# The hash each download ARG in the Dockerfile is checked against, and the file it's of, by version (a listed
# dependency's sum=<ARG>@<url>): moved with its version (bump), and worked out afresh by --hashes.
SUMS: dict[str, dict[str, str]] = {}


def _sum_pattern(arg: str) -> str:
    return rf'ARG {re.escape(arg)}="?([0-9a-f]*)"?'


def _resum(name: str, version: str) -> list[str]:
    """Dependency ``name``'s download hashes (SUMS) set to the files ``version``'s URLs serve; what changed."""
    out = []
    for arg, url in SUMS.get(name, {}).items():
        got = _sha256_of(url.replace("{version}", version))
        if _pin(DOCKERFILE, _sum_pattern(arg)) != got:
            _repin(DOCKERFILE, _sum_pattern(arg), got)
            out.append(f"{arg} with it ({got[:12]}…)")
    return out


def fill_hashes() -> list[str]:
    """Each download hash pin that's still empty set to what its version's file hashes to, at every run that moves pins
    — so no pin waits on someone running --hashes. A pin that's set is left as it is (its version's bump moves it).
    What changed, a line each."""
    out = []
    by = {d.name: d for d in DEPS}
    for name, sums in SUMS.items():
        version = by[name].have()
        for arg, url in sums.items():
            if not _pin(DOCKERFILE, _sum_pattern(arg)):
                got = _sha256_of(url.replace("{version}", version))
                _repin(DOCKERFILE, rf'ARG {re.escape(arg)}=("?[0-9a-f]*"?)', got)
                out.append(f"{arg}: pinned to {name} {version}'s download ({got[:12]}…)")
    return out


def refresh_hashes() -> list[str]:
    """Every pinned hash worked out again from the versions as they stand (--hashes): the downloads' (fetched and hashed
    afresh) and the base images' digests. What changed; nothing means every pin already matches."""
    out = []
    by = {d.name: d for d in DEPS}
    for name in SUMS:
        out += _resum(name, by[name].have())
    return out + refresh_digests()


def page_latest(url: str, pattern: str) -> Callable[[], str]:
    """What asks a page for the greatest version ``pattern`` (its first group) finds on it."""
    def newest() -> str:
        found = {parse(v): v for v in re.findall(pattern, _get(url), re.M) if re.match(r"v?\d", v)}
        if not found:
            raise ValueError(f"no version found at {urllib.parse.urlsplit(url).hostname}")
        return found[max(found)].lstrip("v")
    return newest


def upstream(spec: str) -> Callable[[], str]:
    """What asks where a listed dependency's releases are: github:<owner>/<repo>, npm:<package>, pypi:<package>,
    endoflife:<product> or page:<url> /<pattern>/."""
    how, _, rest = spec.partition(":")
    rest = rest.strip()
    if how == "github" and rest:
        return github_release(rest)
    if how == "npm" and rest:
        return npm_latest(rest)
    if how == "pypi" and rest:
        return pypi_latest(rest)
    if how == "endoflife" and rest:
        return lambda: newest_cycle(rest)
    m = re.fullmatch(r"(\S+)\s+/(.+)/", rest) if how == "page" else None
    if m:
        return page_latest(m.group(1), m.group(2))
    raise ValueError(f"{spec!r} isn't a place to ask: github:<owner>/<repo>, npm:<package>, pypi:<package>, endoflife:<product> or page:<url> /<pattern>/")


OPTIONS = ("major", "built", "check", "sum", "cve", "repo", "tag", "todo", "manual")


def listed(line: str, root: str, dockerfile: str) -> Dep:
    """A dependency as [upkeep] also lists it (the module's docstring has the line's form). ValueError: what's wrong with it."""
    # (an option starts at "; <its name>=": a command or a pattern may hold a ";" of its own)
    head, *rest = [p.strip() for p in re.split(r";\s+(?=(?:" + "|".join(OPTIONS) + r")(?:=|\s*$|;))", line)]
    name, colon, body = head.partition(": ")
    pin, came, source = body.rpartition(" from ")
    if not colon or not came or not name.strip() or not pin.strip():
        raise ValueError(f"[upkeep] also: {line!r} isn't \"<name>: <where its pin is> from <where its releases are>\"")
    name, pin = name.strip(), pin.strip()
    opts: dict[str, list[str]] = {}
    for part in rest:
        key, _, value = part.partition("=")
        if key not in OPTIONS:
            raise ValueError(f"[upkeep] also: {name}: {key!r} isn't an option ({', '.join(OPTIONS)})")
        opts.setdefault(key, []).append(value)
    one = lambda key: (opts.get(key) or [""])[-1]   # noqa: E731
    if m := re.fullmatch(r"ARG (\w+)", pin):
        path, pattern, where = dockerfile, rf"ARG {m.group(1)}=(\S+)", f"ARG {m.group(1)} in {os.path.relpath(dockerfile, root)}"
    elif m := re.fullmatch(r"(\S+)\s+/(.+)/", pin):
        path, pattern, where = os.path.join(root, m.group(1)), m.group(2), m.group(1)
        if re.compile(pattern).groups < 1:
            raise ValueError(f"[upkeep] also: {name}: its pin's pattern needs a group around the version")
    else:
        raise ValueError(f"[upkeep] also: {name}: {pin!r} isn't where a pin is: ARG <NAME>, or <file> /<pattern>/")
    sums = {}
    for s in opts.get("sum", []):
        arg, at, url = s.partition("@")
        if not at or not re.fullmatch(r"\w+", arg):
            raise ValueError(f"[upkeep] also: {name}: sum={s!r} isn't <ARG>@<url>")
        sums[arg] = url
    cve = tuple(one("cve").split(":", 2)) if one("cve") else ()
    if cve and (len(cve) != 3 or cve[0] not in ("cpe", "osv")):
        raise ValueError(f"[upkeep] also: {name}: cve={one('cve')!r} isn't cpe:<vendor>:<product> or osv:<ecosystem>:<name>")
    repo = one("repo") or (source.strip().removeprefix("github:") if source.strip().startswith("github:") else "")
    built, test = one("built"), one("check")

    def bump(new: str) -> str:
        if built and not _exists(built.replace("{version}", new)):
            raise ValueError(f"{new} has no build yet at {built.replace('{version}', new)}")
        if test:
            got = subprocess.run(["bash", "-c", test.replace("{version}", shlex.quote(new))], cwd=root, capture_output=True, text=True, timeout=NPM_TIMEOUT)
            if got.returncode:
                lines = [ln.strip() for ln in (got.stdout + got.stderr).splitlines() if ln.strip()]
                raise ValueError("; ".join(lines[-3:])[:300] or f"{test.split()[0]}: exit {got.returncode}")
        return "; ".join([_repin(path, pattern, new), *(_resum(name, new) if root == ROOT else [])])
    if sums and root == ROOT:
        SUMS[name] = sums
    return Dep(name, (lambda: _pin(path, pattern)), upstream(source.strip()), where, major=int(one("major") or 1),
               bump=None if "manual" in opts else bump, cant=one("todo") or f"{where}; the project's tests then say whether it still passes.",
               kind="listed", cve=cve, repo=repo, tag=one("tag"))


def discover(root: str, problems: list[str] | None = None) -> list[Dep]:
    """Every dependency of the project at ``root``: the base images, the listed ones, the check tools, the Python and
    the npm packages. A line of [upkeep] also that can't be read is said in ``problems`` (and left out)."""
    dockerfile = os.path.join(root, text_of("dockerfile") or "Dockerfile")
    out = image_deps(root, dockerfile)
    for line in said("also"):
        try:
            out.append(listed(line, root, dockerfile))
        except (ValueError, re.error) as e:
            if problems is not None:
                problems.append(str(e))
    out += tool_deps(root)
    out += python_deps(root, requirement_files(root, said("requirements")))
    out += npm_deps(root, package_files(root, said("packages")))
    seen: set[str] = set()
    for d in out:   # (two of a name: the later one says where it is)
        if d.name in seen:
            d.name = f"{d.name} ({d.where.removeprefix('its pin in ').removeprefix('its version in ')})"
        seen.add(d.name)
    return out


DEPS: list[Dep] = []
PROBLEMS: list[str] = []   # what [upkeep] also says that couldn't be read


def _setup() -> None:
    """What the project depends on, found now (discover) and held (HOLD): the tool's globals, set before it looks."""
    global DOCKERFILE
    DOCKERFILE = os.path.join(ROOT, text_of("dockerfile") or "Dockerfile")
    SUMS.clear()
    PROBLEMS.clear()
    DEPS[:] = discover(ROOT, PROBLEMS)
    HOLD.clear()
    for line in said("hold"):
        name, _, version = line.partition(":")
        if name.strip() and version.strip():
            HOLD[name.strip()] = version.strip()
    try:
        with open(saved("codenames.json"), encoding="utf-8") as fh:
            CODENAMES.update({str(k): str(v) for k, v in json.load(fh).items()})
    except (OSError, ValueError):
        pass


def inventory(src: str | None = None) -> dict:
    """What callboard/cves.py looks up for the copy at ``src`` (this checkout when None), as it pins them: {"locks":
    [(package-lock.json, its package.json)], "osv": [(dependency, ecosystem, name, version)], "cpe": [(dependency,
    vendor, product, version)], "repos": {dependency: its GitHub repository}, "tags": {dependency: (repository, its
    tags' name)}, "pypi": the Python packages' names, "dockerfile": its path ("" when it has none)}."""
    root = src or ROOT
    deps = DEPS if os.path.realpath(root) == os.path.realpath(ROOT) and DEPS else discover(root)
    out: dict = {"locks": [], "osv": [], "cpe": [], "repos": {}, "tags": {}, "pypi": [], "dockerfile": ""}
    for d in deps:
        if d.repo:
            out["repos"][d.name] = d.repo
            if d.tag:
                out["tags"][d.name] = (d.repo, d.tag)
        if d.kind not in ("python", "listed") or (d.kind == "listed" and not d.cve):
            continue
        try:
            have = d.have()
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if d.kind == "python":
            out["osv"].append((d.name, "PyPI", d.pypi, have))
            out["pypi"].append(d.pypi)
        elif d.cve[0] == "osv":
            out["osv"].append((d.name, d.cve[1], d.cve[2], have))
        else:
            out["cpe"].append((d.name, d.cve[1], d.cve[2], have))
    for folder in dict.fromkeys(d.folder for d in deps if d.kind == "npm"):
        lock = os.path.join(root, folder, "package-lock.json")
        if os.path.isfile(lock):
            out["locks"].append((lock, os.path.join(root, folder, "package.json")))
    dockerfile = os.path.join(root, text_of("dockerfile") or "Dockerfile")
    out["dockerfile"] = dockerfile if os.path.isfile(dockerfile) else ""
    return out


# ---------------------------------------------------------------- the check
# ---------------------------------------------------------------- the check
@dataclass
class Report:
    """What upkeep found: each dependency as it stands, and the pins it moved."""
    lines: list[str] = field(default_factory=list)  # one per dependency, as it stands
    bumped: list[str] = field(default_factory=list)  # pins moved, what changed
    moved: list[str] = field(default_factory=list)  # the same, short: name, from → to
    prompts: list[str] = field(default_factory=list)  # what's left to you
    stale: bool = False  # upstream not reached: the last day's answers used
    news: list[tuple[str, str, str, str, str]] = field(default_factory=list)  # what's left to you: name, have, newest, level, what to do
    moves_on: str = ""      # the branch a pin behind is moved on by itself (moves_on()), "" when none
    cves: Judged | None = None  # callboard/cves.py's Judged: the CVEs that need doing (a warning, never a prompt); None when not looked at
    deps: list[dict] = field(default_factory=list)  # each dependency as a row: name, have, newest, state, level, where — for its page


def _load_cache() -> dict:
    try:
        with open(saved("upkeep.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _save_cache(found: dict) -> None:
    os.makedirs(os.path.dirname(saved("upkeep.json")), exist_ok=True)
    with open(saved("upkeep.json"), "w", encoding="utf-8") as fh:
        json.dump({"at": time.time(), "found": found}, fh)
    with open(saved("codenames.json"), "w", encoding="utf-8") as fh:   # (each release's code name told this time: a tag that names one is read without asking)
        json.dump(CODENAMES, fh)


def _pins_now(found: dict) -> dict:
    """The day's answers with each pin as it is now: the pins are read here (the files), only upstream's newest is the
    day's — a pin moved since (npm, a commit, another branch) is seen at once, not a day later."""
    out = {}
    for d in DEPS:
        have, newest = found[d.name]
        try:
            have = d.have()
        except (OSError, ValueError, KeyError, TypeError):
            pass   # (one that can't be read now: as it was)
        out[d.name] = [have, newest]
    return out


def lookup(fresh: bool = False, saved: bool = False, progress=None, extra: int = 0,
           ready: threading.Event | None = None) -> tuple[dict, bool]:
    """Every dependency's (have, newest), from upstream — or, within a day, from the last look. (found, stale).
    ``saved``: the last look's answers only, however old (stale past a day), upstream never asked — Offline when there's
    none for every dependency yet (the suite's test: callboard's box, or this script, does the looking). ``extra``: more
    steps on the bar, by another thread (the CVEs looked up alongside, a worker more), which waits for ``ready``: set once
    the bar is counting."""
    ready = ready or threading.Event()
    cache = _load_cache()
    whole = bool(cache.get("found")) and {d.name for d in DEPS} <= set(cache["found"])  # (a dependency added since: asked again)
    if saved:
        if not whole:
            ready.set()
            raise Offline("no saved answers for every dependency yet. To look them up: callboard tool upkeep")
        ready.set()
        return _pins_now(cache["found"]), time.time() - cache.get("at", 0) >= A_DAY
    if not fresh and whole and time.time() - cache.get("at", 0) < A_DAY:
        if progress is not None:   # (its bar all the same: every one known, from the day's answers, by this process alone)
            progress.workers = 1 + bool(extra)
            progress.busy, progress.has = int(bool(extra)), progress.workers   # (the day's answers read: the CVEs' look alone still at work, where there is one)
            progress.finished = "dependencies · the day's answers from upstream"
            progress.at(len(DEPS), len(DEPS) + extra, progress.finished)
        ready.set()
        return _pins_now(cache["found"]), False
    found, failed = {}, []
    if progress is not None:
        progress.reset(len(DEPS) + extra, "looked up")
        progress.workers = len(DEPS) + bool(extra)   # (a thread for each, below: all asked at once; the CVEs' one more)
        progress.finished = "dependencies · checked against upstream"
    ready.set()

    # every one asked at once, each in a thread of its own: the look takes about as long as the slowest answer, and one
    # that hasn't answered by DEADLINE is left (not reached this time: its last answer is used, when there is one)
    answers: queue.Queue = queue.Queue()

    def look(d):
        _asking.name = d.name
        try:
            answers.put((d, [d.have(), d.newest()], None))
        except (OSError, ValueError, KeyError, TypeError) as e:
            answers.put((d, None, f"{d.name}: {getattr(e, 'reason', e)}"))
    WHERE.clear()
    for d in DEPS:
        threading.Thread(target=look, args=(d,), name=f"upkeep {d.name}", daemon=True).start()
    pending, started = {d.name: d for d in DEPS}, time.time()
    while pending:
        if progress is not None:
            waiting = [n for n in pending]
            at = sorted({WHERE[n] for n in waiting if WHERE.get(n)})
            # (those still asking, of the threads started: the row's "3/9 workers"; the CVEs' one, where there is one, counted at work until the end)
            progress.busy, progress.has = min(len(waiting) + bool(extra), progress.workers or 1), progress.workers or 1
            progress.show(f"waiting on {len(waiting)}: {', '.join(waiting)}" + (f" ({', '.join(at)})" if at and len(at) <= 2 else ""), ticking=True)
        try:
            d, got, why = answers.get(timeout=max(0.1, started + DEADLINE - time.time()))
        except queue.Empty:  # past the deadline: the rest are left to their threads (daemons: they end with the process)
            for name in list(pending):
                failed.append(f"{name}: no answer in {DEADLINE} s" + (f" from {WHERE[name]}" if WHERE.get(name) else ""))
                if progress is not None:
                    progress.draw(f"{name}: not reached", warned=len(failed))   # (its last answer used: a warning)
                pending.pop(name)
            break
        pending.pop(d.name, None)
        if got is not None:
            found[d.name] = got
        else:
            failed.append(why)
        if progress is not None:
            progress.draw(f"{d.name}: " + (f"{got[1]} upstream" if got is not None else "not reached"), warned=len(failed))
    if progress is not None:   # (every one answered, or left: of its workers the CVEs' look alone still at work, where there is one)
        progress.busy, progress.has = int(bool(extra)), progress.workers or 1
    failed.sort(key=lambda f: [d.name for d in DEPS].index(f.split(":")[0]))  # (in DEPS' order, however they came back)
    if failed:
        old = cache.get("found") or {}
        missing = [f for f in failed if f.split(":")[0] not in old]
        if not missing:  # each one not reached now from the last look, however old: better than nothing (and not saved as new)
            return _pins_now({d.name: found.get(d.name) or old[d.name] for d in DEPS}), True
        raise Offline("; ".join(failed))
    _save_cache(found)
    return found, False


def branch() -> str | None:
    """The branch checked out in the project; None when it isn't a git checkout (an export, an image)."""
    try:
        got = subprocess.run(["git", "-C", ROOT, "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    name = got.stdout.strip()
    return name if got.returncode == 0 and name and name != "HEAD" else None


def may_move() -> bool:
    """Whether pins may be moved here: the branch's ``move`` (callboard.toml) all or minor."""
    return moves() != "none"


def _why(e: BaseException) -> str:
    return f"took longer than {e.timeout:.0f} s" if isinstance(e, subprocess.TimeoutExpired) else str(getattr(e, "reason", e))


class _Since(threading.Event):
    """An event that knows when it was set (the bar's seconds count from then)."""

    since: float | None = None

    def set(self) -> None:
        self.since = time.time()
        super().set()


def check(apply: bool = True, fresh: bool = False, saved: bool = False, progress=None, where: str | None = None,
          cves: bool = False, images: list[str] | None = None, local: bool = False, move: str | None = None) -> Report:
    """The report: each dependency as it stands; with ``apply``, pins a minor or patch behind moved. ``saved``: from the
    last look's answers only (see lookup). ``progress`` (callboard/progress.py's bar): each dependency as it's looked up, then
    each pin as it's moved (npm's installs can take a while), so the look is seen to be going. ``where``: the branch it's
    for (said in the box). A major release is for the branch whose checkout moves every pin ([upkeep] move = "all",
    moves_on()): where the branch moves less, it's a line, not a prompt; a minor or patch one moves by itself wherever the
    branch moves at all.
    ``cves``: the CVEs looked up too (callboard/cves.py, alongside the versions; ``images``/``local`` what Trivy looks at), and
    judged against what's moving — r.cves; a warning, never a prompt. ``move``: all, minor or none (moves(): the branch's)."""
    from callboard import cves as cve_check
    looked: dict = {}
    looking = None
    deps_done = _Since()   # (the versions looked up: from then the bar says what the CVEs' look is doing)
    ready = threading.Event()   # (the bar counting the dependencies and the CVEs' steps: the CVEs' told on it from then)
    steps = cve_check.parts(images, cve_check.source()) if cves and progress is not None else 0
    if cves:

        def step(what: str) -> None:
            if progress is not None:
                ready.wait(10)
                progress.draw(what, warned=progress.warned)

        def status(what: str) -> None:   # (what the CVEs' look is doing, once it's all that's left: the image's build step…)
            if progress is not None and deps_done.is_set():
                progress.show(what, ticking=True, since=deps_done.since)

        def cve_look():
            try:
                # (the copy callboard is checking: its pins, its npm locks, its image)
                looked["got"] = cve_check.look(inventory(cve_check.source()), images, local, fresh, saved, step, status)
            except (OSError, ValueError, KeyError) as e:
                looked["got"] = ([], {}, [f"CVEs not checked: {getattr(e, 'reason', e)}"])
        looking = threading.Thread(target=cve_look, name="upkeep CVEs", daemon=True)
        looking.start()
    found, stale = lookup(fresh, saved, progress, steps, ready)
    move = moves() if move is None else move
    majors = move == "all"
    out = Report(stale=stale, moves_on=(where if move != "none" and where else moves_on()) or "no branch")
    plan = []  # (dep, have, newest, what): what is current, held, move, report or behind
    for d in DEPS:
        have, newest = found[d.name]
        h, n = parse(have), parse(newest)
        held = HOLD.get(d.name)
        if n <= h:
            plan.append((d, have, newest, "current", ""))
        elif held and parse(held) >= n:
            plan.append((d, have, newest, "held", ""))
        else:
            level = "major" if n[:d.major] != h[:d.major] else "minor"
            if level == "major" and not majors:
                plan.append((d, have, newest, "for dev", level))
            else:
                plan.append((d, have, newest, ("move" if apply else "report") if level == "minor" and d.bump else "behind", level))
    moving = [p for p in plan if p[3] == "move"]
    groups: dict[tuple[str, str], dict[str, Dep]] = {}   # (a package.json's folder, how its pins are written) -> package -> its dependency
    for d, _, _, _, _ in moving:
        if d.package:
            groups.setdefault((d.folder, d.prefix), {})[d.package] = d
    steps = len([p for p in moving if not p[0].package]) + len(groups)
    if progress is not None and steps:
        progress.more(steps, "done")   # (on the look's count: one bar, the dependencies then the moves)
        progress.alone()   # (one at a time)
        progress.finished = f"pins · moved on {where or 'this branch'}"
    failed: dict[str, str] = {}  # dependency -> why it wasn't moved
    olds = {d.name: have for d, have, _, _, _ in moving}
    news = {d.name: newest for d, _, newest, _, _ in moving}
    for (folder, prefix), group in groups.items():  # a package.json's packages: one npm install for all of them (npm's slow part is once, not each time)
        rel = os.path.join(folder, "package.json")
        npm = {p: news[d.name] for p, d in group.items()}

        def took(p: str, group=group, rel=rel) -> None:
            d = group[p]
            out.bumped.append(f"{d.name}: {rel} (and its lock): {p} {olds[d.name]} → {news[d.name]}")
            out.moved.append(f"{d.name} {olds[d.name]} → {news[d.name]}")
        if progress is not None:
            progress.show(f"npm install {' '.join(f'{p}@{v}' for p, v in npm.items())}", ticking=True)
        try:
            npm_install(os.path.join(ROOT, folder), npm, prefix)
            for p in npm:
                took(p)
        except (OSError, ValueError, subprocess.TimeoutExpired) as e:
            why = _why(e)
            if len(npm) > 1 and not isinstance(e, subprocess.TimeoutExpired):  # (one of them holds the others up: each alone, to say which)
                for p, v in npm.items():
                    if progress is not None:
                        progress.show(f"npm install {p}@{v} (alone: the install of them all failed)", ticking=True)
                    try:
                        npm_install(os.path.join(ROOT, folder), {p: v}, prefix)
                        took(p)
                    except (OSError, ValueError, subprocess.TimeoutExpired) as e1:
                        failed[group[p].name] = _why(e1)
            else:
                failed.update({d.name: why for d in group.values()})
        if progress is not None:
            # (a count as every dev tool says it)
            from callboard.progress import counted
            lost = sum(d.name in failed for d in group.values())
            progress.draw(f"{counted(len(npm) - lost, 'package', of=len(npm))} moved with npm", bad=progress.bad + bool(lost))
    for d, have, newest, what, level in plan:
        row = {"name": d.name, "have": have, "newest": newest, "state": what, "level": level, "where": d.where, "package": d.package, "kind": d.kind}
        out.deps.append(row)
        if what == "current":
            out.lines.append(f"{d.name} {have}: current")
        elif what == "held":
            out.lines.append(f"{d.name} {have}: {newest} is out, held by choice ({d.where})")
        elif what == "for dev":
            out.lines.append(f"{d.name} {have}: {newest} is out — a major release, for {moves_on() or 'no branch'} (never moved here)")
        elif what == "move":
            if not d.package and d.bump is None:   # (planned only with one: a move with nothing to make it, not moved)
                failed[d.name] = "nothing here moves it"
            elif not d.package and d.bump is not None:
                if progress is not None:
                    progress.show(f"moving {d.name} {have} → {newest}", ticking=True)
                try:
                    out.bumped.append(f"{d.name}: " + d.bump(newest))
                    out.moved.append(f"{d.name} {have} → {newest}")
                except (OSError, ValueError, subprocess.TimeoutExpired) as e:
                    failed[d.name] = _why(e)
                if progress is not None:
                    progress.draw(f"{d.name} {newest}", bad=progress.bad + (d.name in failed))
            if d.name in failed:  # (not moved now: said, and tried again next time)
                why = failed[d.name]
                row["state"] = "failed"
                out.lines.append(f"{d.name} {have} → {newest}: couldn't be moved — {why}")
                todo = f"Not moved by itself this time ({why}); tried again at the next look. " + (d.cant or f"By hand: {d.where}.")
                out.prompts.append(f"{d.name} {have} → {newest}: {todo}")
                out.news.append((d.name, have, newest, "new", todo))
            else:
                row["state"] = "moved"
                out.lines.append(f"{d.name} {have} → {newest}: moved")
        elif what == "report":
            out.lines.append(f"{d.name} {have} → {newest}: to be moved")
            on = out.moves_on
            out.prompts.append(f"{d.name} {have} → {newest}: moved on {on} by itself (callboard does it, with {on} checked out). To move it now, on {on}: callboard tool upkeep")
            out.news.append((d.name, have, newest, "minor", f"Moves on {on} by itself: at the next callboard (or callboard tool upkeep) with {on} checked out."))
        else:
            why = f"a {level} release behind ({d.where})" if d.bump else f"behind ({d.where})"
            out.lines.append(f"{d.name} {have}: {newest} is out — {why}")
            out.prompts.append(f"{d.name} {have} → {newest}: {d.cant}")
            out.news.append((d.name, have, newest, level if d.bump else "new", d.cant))
    if looking is not None:
        if looking.is_alive() and progress is not None:
            progress.show("looking up CVEs (OSV, NVD, Trivy)", ticking=True)
        deps_done.set()
        looking.join()
        vulns, released, notes = looked["got"]
        out.cves = cve_check.judge(vulns, {d.name: (have, newest, what) for d, have, newest, what, _ in plan}, released)
        out.cves.notes += notes
    if progress is not None:
        progress.clear()
    return out


def _fixes(r: Report, name: str) -> str:
    """What a move fixes, said on its line: " (fixes CVE-…)"; "" when nothing."""
    got = getattr(r.cves, "handled", {}).get(name) if r.cves is not None else None
    return f" (fixes {', '.join(got)})" if got else ""


def _cve_tally(j: Judged) -> str:
    """The CVEs left alone, in a line: someone else's to fix, Debian's call, decided."""
    from callboard.progress import counted
    parts = [f"{counted(j.quiet, 'CVE')} being fixed upstream" if j.quiet else "",
             f"{counted(j.debian, 'Debian CVE')} with no fix (Debian's call)" if j.debian else "",
             f"{j.decided} decided ([upkeep] decisions)" if j.decided else ""]
    return ", ".join(p for p in parts if p)


def _wrap(text: str, indent: str = "") -> list[str]:
    import textwrap
    return textwrap.wrap(text, WIDTH, initial_indent=indent, subsequent_indent=indent, break_on_hyphens=False, break_long_words=False) or [indent]


def verdict(state: str) -> int:
    """The box's exit code (callboard/policy.py's), from its first line and what [upkeep] holds that as: current 0; behind, cves
    their level (4 a warning, 3 a note, 1 a failure); anything else (not checked) a note. The note beside the block's
    title is the state's word."""
    from callboard.progress import status
    r = rules_now()

    def by(rules) -> int:   # (the box's state as those rules hold it: this run's exit code, and every gate's light)
        return 0 if state == "current" else policy.exit_code([rules.level(state) if state in ("behind", "cves") else "info"])
    if r is not None:
        policy.lit(r.id, by, by(r), r)
    if state == "current":
        return 0
    level = (r.level(state) if r and state in ("behind", "cves") else "info") if r is not None else "warn"
    if state in ("behind", "cves"):
        status({"behind": "new versions upstream", "cves": "CVEs to act on"}[state])
    else:
        status("not checked")
    return policy.exit_code([level])


def box(r: Report | None, where: str | None, error: str = "") -> list[str]:
    """What callboard shows: a first line it reads — current (a green box), behind (yellow: new versions upstream), cves
    (yellow: every one current, but CVEs to act on), unknown (grey) — then the box's
    lines, each fitting it. Behind: what moved here (to test and commit), then what's left to you, each with what to do;
    then the CVEs to act on (callboard/cves.py: a warning, nothing fails), and what was left alone."""
    if r is None:
        return ["unknown", "DEPENDENCIES NOT CHECKED  -  UPSTREAM NOT REACHED", "", *_wrap(error or "no answer"),
                "Nothing is known from this run; callboard looks again next time."]
    old = ["", "(Upstream not reached now: these are the last look's answers.)"] if r.stale else []
    j = r.cves
    acts = list(j.act) if j is not None else []
    shown = counted_cves(j.shown if j is not None else 0)
    cve_lines: list[str] = []
    if acts:
        cve_lines += ["", f"{shown} to act on (a warning: nothing fails):"]
        for what, todo in acts:
            cve_lines += ["", *_wrap(what, "  "), *_wrap(todo, "    ")]
    if j is not None and j.waiting:   # (fixed here already: said, not counted, not orange)
        cve_lines += ["", f"Fixed here, waiting on the release ({counted_cves(j.waited)}, not counted):"]
        for what, why in j.waiting:
            cve_lines += ["", *_wrap(what, "  "), *_wrap(why, "    ")]
    if j is not None and (tally := _cve_tally(j)):
        cve_lines += ["", *_wrap(f"Left alone: {tally}.")]
    for note in j.notes if j is not None else []:
        cve_lines += ["", *_wrap(f"({note})")]
    if not r.bumped and not r.news:
        head = "DEPENDENCIES  -  ALL UP TO DATE" + (f", {shown.upper()} TO ACT ON" if acts else "")
        return ["cves" if acts else "current", head, "",
                *_wrap(f"Each of the {len(DEPS)} dependencies kept here ({kinds(DEPS)}) is at upstream's newest release." if DEPS else
                       "No dependencies found here: [upkeep] also in callboard.toml lists what isn't found by itself."),
                *[ln for p in PROBLEMS for ln in ("", *_wrap(f"({p})"))],
                *cve_lines, *old]
    majors = sum(1 for n in r.news if n[3] != "minor")
    title = "NEW VERSIONS UPSTREAM  -  " + ", ".join(x for x in (f"{len(r.bumped)} MOVED" if r.bumped else "",
                                                                 f"{majors} FOR YOU" if majors else "",
                                                                 f"{len(r.news) - majors} TO MOVE ON {r.moves_on.upper()}" if len(r.news) > majors else "",
                                                                 shown.upper() if acts else "") if x)
    out = ["behind", title]
    if r.bumped:
        out += ["", f"Moved here ({where or 'not a checkout'}): run the tests, then commit them."]
        for b in r.bumped:
            out += _wrap(b + _fixes(r, b.split(":")[0]), "  ")
    for name, have, newest, level, todo in r.news:
        out += ["", f"{name} {have} → {newest}" + {"major": "  (a major release)", "minor": "", "new": ""}[level] + _fixes(r, name)]
        out += _wrap(todo if level == "minor" else f"To do: {todo}", "  ")
    return out + [ln for p in PROBLEMS for ln in ("", *_wrap(f"({p})"))] + cve_lines + old


def page(r: Report | None, where: str | None, error: str = "", step: str = "") -> dict:
    """The Dependencies page in the callboard UI (callboard/progress.py's detail): the box's first word and its lines, each
    dependency as a row, what moved and what's left to you, the CVEs as judged, and the Issues as the board has them.
    ``step``: the board's look or move (CALLBOARD_UPKEEP), "" for a plain --callboard run."""
    from dataclasses import asdict
    lines = box(r, where, error)
    j = r.cves if r is not None else None
    return {"kind": "upkeep", "state": lines[0], "head": lines[1], "lines": lines[2:], "where": where or "", "step": step,
            "stale": bool(r and r.stale), "moves_on": r.moves_on if r is not None else moves_on(), "error": error if r is None else "",
            "deps": [dict(d) for d in r.deps] if r is not None else [], "bumped": list(r.bumped) if r is not None else [],
            "moved": list(r.moved) if r is not None else [], "prompts": list(r.prompts) if r is not None else [],
            "news": [{"name": n, "have": have, "newest": newest, "level": level, "todo": todo} for n, have, newest, level, todo in r.news] if r is not None else [],
            "cves": {**asdict(j), "act": [list(x) for x in j.act], "waiting": [list(x) for x in j.waiting]} if j is not None else None,
            "future": None,
            "issues": [{"level": lv, "text": text, "fix": fix} for lv, text, fix in found(r, error)]}


def counted_cves(n: int) -> str:
    """A count of CVEs, as the result line says it."""
    from callboard.progress import counted
    return counted(n, "CVE")


def found(r: Report | None, error: str = "") -> list[tuple[str, str, str]]:
    """What the look found, as the board's Issues have it: (level, what, the command that fixes it, or ""). An error:
    upstream not reached; a warning: a release you move yourself (a major, or one with no pin to move); a notice: a pin
    moved here (to test and commit), a minor release that moves by itself, or the last day's answers used. A CVE to act on
    (callboard/cves.py) is a warning."""
    if r is None:
        return [("error", f"upstream not reached: {error or 'no answer'}", "callboard tool upkeep")]
    out = [("notice", f"moved {m}: test it, then commit", "") for m in r.moved]
    by = {d.name: d for d in DEPS}
    for n, have, newest, level, _ in r.news:
        d = by.get(n)
        fix = (f"npm install --prefix {d.folder or '.'} {'--save-exact' if not d.prefix else '--save-prefix=' + d.prefix} {d.package}@{newest}"
               if d is not None and d.package else "")
        what = f"{n} {have} → {newest}" + (" (major)" if level == "major" else "")
        out.append(("notice", what + ": moves by itself", fix) if level == "minor" else ("warning", what, fix))
    if r.stale:
        out.append(("notice", "upstream not reached now: the last day's answers", ""))
    if r.cves is not None:   # (callboard/cves.py: each CVE to act on a warning — never an error — and what it couldn't look at)
        out += [("warning", f"{what}: {todo}", "") for what, todo in r.cves.act]
        out += [("notice", f"{what}: fixed here, waiting on the release", "") for what, _ in r.cves.waiting]
        out += [("notice", note, "") for note in r.cves.notes]
    out += [("warning", p, "") for p in PROBLEMS]
    return out


def summary(r: Report | None, error: str = "") -> str:
    """The box in a line, for the board's Dependencies block (under its bar): how many errors, warnings and notices,
    then what moved and what's new, each from → to, and the CVEs to act on."""
    from callboard.progress import LEVELS, counted, result, tally  # (the result line every dev tool says)
    got = found(r, error)
    counts = [counted(n, lv) for lv in LEVELS if (n := sum(f[0] == lv for f in got))]
    if r is None:
        return result(*counts, "upstream not reached", error or "no answer")
    acts = [f"{counted_cves(r.cves.shown)} to act on"] if r.cves is not None and r.cves.act else []
    if not r.bumped and not r.news:
        return result(*counts, tally(len(DEPS), "dependency", "up to date", "dependencies"), *acts)
    said = [f"moved {m}" for m in r.moved] + [f"{n} {have} → {newest}" + (" (major)" if level == "major" else "")
                                              for n, have, newest, level, _ in r.news]
    return result(*counts, *said, *acts)


def _progress(callboard: bool):
    """Where the bar goes while it looks (callboard/progress.py): on callboard's board, its Dependencies section (to
    stdout, where the board takes it from the box's lines); else the terminal — under callboard without its board, which
    keeps this tool's output for its box, straight to it (/dev/tty); else stderr, when that's one. None: nowhere to show
    it (CI, a log)."""
    from callboard.progress import Progress, feeding
    if feeding():
        return Progress(len(DEPS), stream=sys.stdout, unit="looked up", bar="upkeep")
    if callboard:
        try:
            stream = open("/dev/tty", "w", encoding="utf-8")  # noqa: SIM115 — (kept open for the run)
        except OSError:
            return None
    elif sys.stderr.isatty():
        stream = sys.stderr
    else:
        return None
    return Progress(len(DEPS), tty=True, stream=stream, unit="looked up")


def main(argv: list[str] | None = None) -> int:
    """``callboard tool upkeep``: each dependency against its newest release, the pins moved where they can be."""
    ap = argparse.ArgumentParser(prog="callboard tool upkeep", description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--fresh", action="store_true", help="ask upstream again rather than using the day's answers")
    ap.add_argument("--report", action="store_true", help="look, but move no pin")
    ap.add_argument("--callboard", action="store_true", help="the result as callboard's box: a first line it reads, then the box (moves pins where the branch does, as without it)")
    ap.add_argument("--cves", metavar="IMAGE", help="GitHub's look: the CVEs to act on in this image docker has (and in what it's built with), "
                                                    "as warnings; moves nothing, and never fails")
    ap.add_argument("--hashes", action="store_true", help="work every pinned download hash and base-image digest out again "
                                                          "from the versions as they stand, and move what differs (the Dockerfile's checks)")
    args = ap.parse_args((sys.argv if argv is None else argv)[1:])
    _setup()
    if args.cves:
        return github_cves(args.cves)
    if args.hashes:
        changed = refresh_hashes()
        print("\n".join(changed) if changed else "every pinned hash and digest already matches")
        return 0
    where = branch()
    # (callboard's board looks while the tests run, CALLBOARD_UPKEEP=look, and moves pins only once they're done: =move)
    allowed = moves()
    move = not args.report and allowed != "none" and os.environ.get("CALLBOARD_UPKEEP") != "look"
    bar = _progress(args.callboard)
    from callboard.progress import (  # (on the board: the box in a line, under its bar, and what it found)
        detail,
        issue,
        said,
    )
    step = os.environ.get("CALLBOARD_UPKEEP", "") if args.callboard else ""
    try:
        r = check(apply=move, fresh=args.fresh, progress=bar, where=where, cves=True)
        if move:  # the base images' digests follow their tags (how a base image's patch releases reach a pinned image)
            try:
                for line in refresh_digests():
                    r.bumped.append(line)
                    r.moved.append(line.split(":", 1)[0] + " (digest)")
            except (OSError, ValueError) as e:
                r.lines.append(f"base image digests: not looked at now ({_why(e)})")
            try:  # a download hash not pinned yet is pinned now (tried again at the next run when upstream isn't reached)
                for line in fill_hashes():
                    r.bumped.append(line)
                    r.moved.append(line.split(":", 1)[0])
            except (OSError, ValueError) as e:
                r.lines.append(f"download hashes: not pinned now ({_why(e)})")
    except Offline as e:
        if bar is not None:
            bar.clear()
        if args.callboard:
            print("\n".join(box(None, where, str(e))))
            detail(page(None, where, str(e), step))
            if os.environ.get("CALLBOARD_UPKEEP") == "look":   # (nothing to move: the board's second step isn't run)
                from callboard.progress import then
                then(0)
            said(summary(None, str(e)))
            for f in found(None, str(e)):
                issue(*f)
            return verdict("not checked")
        print(f"Upstream not reached: {e}")
        return 2
    if args.callboard:
        print("\n".join(box(r, where)))
        detail(page(r, where, "", step))
        if os.environ.get("CALLBOARD_UPKEEP") == "look":   # (the board's first step: what its second, once the checks pass, has to move)
            from callboard.progress import result, tally, then
            to_move = len([n for n in r.news if n[3] == "minor"]) if allowed != "none" and not args.report else 0
            then(to_move)
            if to_move:
                said(result(tally(len(DEPS), "dependency", "looked up", "dependencies", of=len(DEPS)), f"{to_move} to move once the checks pass"))
                return 0
        said(summary(r))
        for f in found(r):   # (what's left, once: the board's Issues — the look's, when there's nothing to move after it)
            issue(*f)
        return verdict(box(r, where)[0])
    if not args.report and not move:
        print(f"(on {where or 'a copy that is not a checkout'}: reported only; this branch moves nothing — callboard.toml's [upkeep] move)")
    if r.stale:
        print("(upstream not reached now: the last look's answers)")
    print("\n".join(r.lines) if r.lines else "No dependencies found here ([upkeep] also in callboard.toml lists what it can't find by itself).")
    for p in PROBLEMS:
        print(f"({p})")
    if r.bumped:
        print("\nMoved:\n  " + "\n  ".join(r.bumped))
    if r.prompts:
        print("\nFor you:\n  " + "\n  ".join(r.prompts))
    if r.cves is not None:
        for what, todo in r.cves.act:
            print(f"\nCVE to act on (a warning): {what}\n  {todo}")
        for what, why in r.cves.waiting:
            print(f"\nCVE fixed here, waiting on the release: {what}\n  {why}")
        if tally := _cve_tally(r.cves):
            print(f"\nCVEs left alone: {tally}")
        for note in r.cves.notes:
            print(f"({note})")
    return 1 if r.prompts else 0


def github_cves(image: str) -> int:
    """--cves: on GitHub, after the image is built: each CVE to act on, as a warning annotation (::warning, on the run's
    summary); what was left alone in a line. Exit 0 whatever is found: a CVE is never a failure."""
    try:
        r = check(apply=False, fresh=True, where=branch(), cves=True, images=[image], local=True)
    except Offline as e:
        print(f"::warning title=CVEs not checked::Upstream not reached: {e}")
        return 0
    j = r.cves
    if j is None:   # (asked for, so check looked: no answer is one not checked)
        print("::warning title=CVEs not checked::No answer from the look")
        return 0
    for what, todo in j.act:
        print(f"::warning title=CVE to act on: {what}::{todo}")
    for what, why in j.waiting:
        print(f"::notice title=CVE fixed, waiting on the release: {what}::{why}")
    for note in j.notes:
        print(f"::warning title=CVEs not checked::{note}")
    from callboard.progress import counted, result
    print(result(f"{counted(j.shown, 'CVE')} to act on", _cve_tally(j)))
    return 0


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _answered = cli.front(sys.argv[1:], __doc__, "callboard tool upkeep", options=("--fresh", "--report", "--callboard", "--cves=", "--hashes"))
    sys.exit(main(sys.argv) if _answered is None else _answered)
