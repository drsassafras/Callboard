"""Known vulnerabilities (CVEs) in what the project runs and is built with: a part of the dependency check
(callboard/upkeep.py, callboard's Dependencies block), looked up once a day with the versions.

It says only what needs doing. A CVE someone else is already fixing stays quiet; one is shown when there's something for
us to do — always as a warning (the block orange), never a failure:

  - fixed in a patch or minor release upkeep moves by itself: nothing asked; the move's line says what it fixes;
  - fixed in an OS package or the base image's own Python packages: nothing, unless the image still lacks the fix
    debian_grace_days after it was first seen (the next rebuild takes it; shown only when it didn't);
  - fixed only in a major release, or in a version held by choice ([upkeep] hold): shown — moving is yours;
  - fixed, but in a package pulled in by another (npm's) that still asks for the old one: quiet for stale_days, then
    shown, with the choices (an npm override, a newer parent, replacing it);
  - fixed in upstream's git only, on a date (NVD's range for a git snapshot, with no release named): quiet when the
    release we have was made after that date (its tag: the listed dependency's repo= and tag=), so has it; shown when
    it's older or can't be dated;
  - no fix: quiet while upstream is at it; shown once there's been none for stale_days, or upstream has made no release
    in dormant_days — "no fix coming": replace it, patch it ourselves, or move to a maintained fork.
    An OS package's CVE with no fix is its distribution's call (it maintains them, and says which it will fix): counted,
    not shown.

One fixed here already, that only waits for the image's next build, is said apart: "fixed here, waiting on the
release", not counted and not orange.

What's shown can be decided (callboard.toml's [upkeep] decisions, the maintainer's only), a line each:

    decisions = ["CVE-2026-1234: not reachable, 2026-03-01, the parser is never given untrusted input"]

    <the CVE's ID>: <the choice: replace, patch, fork or not reachable>, <the date>, <why>

A decided CVE goes quiet; it's looked at again review_days on, and as soon as a fix comes out for one decided with
none (replace, patch, fork); a "not reachable" one stays decided with a fix.

Where the CVEs come from: OSV (osv.dev) for the npm packages of each package-lock.json, the Python packages the project
pins, the Go modules its go.mod requires and Go's own standard library at its version, and a listed dependency that says cve=osv:<ecosystem>:<name>; NVD (nvd.nist.gov, by its CPE) for a listed
dependency that says cve=cpe:<vendor>:<product>; Trivy (the check tools', through callboard/checks.py) for the image
of a project with a Dockerfile — the copy being checked (source(): callboard's, else this checkout), built here from it
(build_local): its OS packages, and the Python packages the base image carries. Docker not running, or the build
failing: the image that copy's branch publishes instead ([upkeep] images = ["<branch>: <image>"]), said in a note.
NVD answers 5 requests in 30 s without a key; NVD_API_KEY in the environment raises it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import checks  # noqa: E402 — the check tools' shared code (the rules, Trivy)

ROOT = checks.ROOT
DAY = 24 * 3600
CHOICES = ("replace", "patch", "fork", "not reachable")


def _saved(name: str) -> str:
    """Where the look keeps a file for the project (callboard/upkeep.py's saved)."""
    from callboard import upkeep
    return upkeep.saved(name)


def decisions() -> dict[str, tuple[str, str, str]]:
    """The CVEs decided ([upkeep] decisions, a line each): its ID → (the choice, the date, why). A line that isn't one
    is left out."""
    from callboard import upkeep
    out = {}
    for line in upkeep.said("decisions"):
        cve, _, rest = line.partition(":")
        parts = [p.strip() for p in rest.split(",", 2)]
        if cve.strip() and len(parts) >= 2 and parts[0] in CHOICES:
            out[cve.strip()] = (parts[0], parts[1], parts[2] if len(parts) > 2 else "")
    return out


def windows() -> dict[str, float]:
    """The CVE windows, in days (callboard.toml's [upkeep], through callboard/policy.py — nothing here decides them): stale, how long
    a CVE may go without a fix (or a fix without reaching us) before it's ours to act on; dormant, how long upstream may make
    no release before no fix is coming; debian_grace, how long after a Debian fix an image without it waits (the next
    rebuild takes it); review, how long a decision stands before the CVE is shown again. One not set is no limit."""
    from callboard import upkeep
    r = upkeep.rules_now()
    inf = float("inf")
    if r is None:
        return {"stale": inf, "dormant": inf, "debian_grace": inf, "review": inf}
    return {k: (inf if r.value(k + "_days") is None else float(r.value(k + "_days") or 0)) for k in ("stale", "dormant", "debian_grace", "review")}


DATED = re.compile(r"\d{4}-\d{2}-\d{2}$")   # a fix given as a date: NVD's versionEndExcluding for a git snapshot (git-master)


@dataclass
class Vuln:
    """One vulnerability: its id, the package and version that has it, and how bad."""
    id: str               # the CVE's ID (or the advisory's, where it has no CVE)
    package: str          # what has it
    version: str          # the version we have
    kind: str             # npm (a package of a package.json), npm-via (one another pulls in), pin (a Python package, a listed dependency), debian (an OS package), base (the base image's Python packages)
    fixed: str = ""       # the first version without it; "" none known
    published: float = 0  # when it was made known
    severity: str = ""
    summary: str = ""
    dep: str = ""         # upkeep's dependency it belongs to (npm, pin); for npm-via, the packages that pull it in
    image: str = ""       # the image it's in (debian, base)
    built: float = 0      # when that image was built
    seen: float = 0       # (debian, base) when this fix was first seen missing from the image (mark_seen); 0 not known
    distro: str = ""      # (debian) the image's OS as Trivy names it: "debian", or another for one built from an older Dockerfile


@dataclass
class Judged:
    """The CVEs judged: those to act on, and those a dependency's move already fixes."""
    act: list[tuple[str, str]] = field(default_factory=list)   # (what, what to do): shown, orange
    shown: int = 0        # the CVEs in act (an image's package's are one line)
    handled: dict[str, list[str]] = field(default_factory=dict)  # upkeep's dependency → the CVEs its move fixes
    quiet: int = 0        # CVEs left to someone already at it
    debian: int = 0       # Debian's with no fix: its call
    decided: int = 0
    notes: list[str] = field(default_factory=list)   # what couldn't be looked at this time
    waiting: list[tuple[str, str]] = field(default_factory=list)   # (what, why): fixed here, waiting on the image's next build
    waited: int = 0       # the CVEs in waiting: said, not counted


def _open(url: str, body: bytes | None = None, headers: dict | None = None):
    req = urllib.request.Request(url, data=body, headers={"User-Agent": "callboard-upkeep", "Accept": "application/json",
                                                           **({"Content-Type": "application/json"} if body else {}), **(headers or {})})
    from callboard import upkeep  # (its connections: every address tried, the proxy's settings)
    return upkeep._open(req)


def get_json(url: str, body: dict | None = None, headers: dict | None = None):
    """A URL's JSON answer (POSTing ``body`` where it's given)."""
    with _open(url, json.dumps(body).encode() if body is not None else None, headers) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _when(stamp: str) -> float:
    """An ISO time (2026-01-02T03:04:05.678Z, 2026-01-02) as seconds since the epoch; 0 when there's none."""
    if not stamp:
        return 0
    import datetime as dt
    try:
        got = dt.datetime.fromisoformat(stamp)
    except ValueError:
        return 0
    return (got if got.tzinfo else got.replace(tzinfo=dt.UTC)).timestamp()


def parse(version: str) -> tuple[int, ...]:
    """A version's numbers, or () where it isn't one."""
    from callboard import upkeep
    return upkeep.parse(version) if re.match(r"v?\d", version.strip()) else ()


# ---------------------------------------------------------------- npm: OSV over the lock
# ---------------------------------------------------------------- npm: OSV over the lock
def lock_packages(lock: dict, direct: set[str]) -> list[tuple[str, str, str]]:
    """Each package the lock installs: (name, version, the packages of its package.json that pull it in; "" when it's one)."""
    pkgs = lock.get("packages") or {}
    needs: dict[str, set[str]] = {}   # name → who needs it
    for path, meta in pkgs.items():
        if not path:
            continue
        owner = path.rsplit("node_modules/", 1)[-1]
        for dep in {**(meta.get("dependencies") or {}), **(meta.get("optionalDependencies") or {})}:
            needs.setdefault(dep, set()).add(owner)
    out = []
    for path, meta in pkgs.items():
        if not path or "version" not in meta:
            continue
        name = path.rsplit("node_modules/", 1)[-1]
        if name in direct:
            out.append((name, meta["version"], ""))
            continue
        tops, seen, todo = set(), {name}, [name]
        while todo:
            for parent in needs.get(todo.pop(), ()):
                if parent in direct:
                    tops.add(parent)
                elif parent not in seen:
                    seen.add(parent)
                    todo.append(parent)
        out.append((name, meta["version"], ", ".join(sorted(tops)) or "?"))
    return out


def _cve_id(v: dict) -> str:
    return next((a for a in v.get("aliases") or [] if a.startswith("CVE-")), v.get("id", "?"))


def _osv_fixed(v: dict, ecosystem: str, name: str, have: str = "") -> str:
    """The release an advisory says fixes ``name``: with several (a fix in each line still kept up, as Go's own are), the
    lowest above ``have``, so the one the pinned version moves to; the first named when none is above it or ``have`` isn't said."""
    fixes = [str(e["fixed"]) for a in v.get("affected") or []
             if (a.get("package") or {}).get("ecosystem") == ecosystem and (a.get("package") or {}).get("name") == name
             for r in a.get("ranges") or [] for e in r.get("events") or [] if e.get("fixed")]
    above = sorted((f for f in fixes if have and parse(f) > parse(have)), key=parse)
    return above[0] if above else (fixes[0] if fixes else "")


def _osv_severity(v: dict) -> str:
    return str((v.get("database_specific") or {}).get("severity") or "").upper()


def osv(queries: list[tuple[str, str, str]]) -> dict[int, list[dict]]:
    """OSV's advisories for each (ecosystem, name, version): by the query's place in the list."""
    if not queries:
        return {}
    got = get_json("https://api.osv.dev/v1/querybatch",
                   {"queries": [{"package": {"ecosystem": e, "name": n}, "version": v} for e, n, v in queries]})
    out: dict[int, list[dict]] = {}
    full: dict[str, dict] = {}
    for i, res in enumerate(got.get("results") or []):
        for brief in res.get("vulns") or []:
            vid = brief.get("id", "")
            if vid not in full:
                full[vid] = get_json(f"https://api.osv.dev/v1/vulns/{vid}")
            out.setdefault(i, []).append(full[vid])
    return out


def npm_vulns(lock_path: str, package_json: str) -> list[Vuln]:
    """The vulnerabilities of a package.json's npm packages, from their lock file."""
    if not os.path.exists(lock_path):   # (no lock: none to look at)
        return []
    with open(lock_path, encoding="utf-8") as fh:
        lock = json.load(fh)
    with open(package_json, encoding="utf-8") as fh:
        pkg = json.load(fh)
    direct = {n for s in ("devDependencies", "dependencies") for n in (pkg.get(s) or {})}
    pkgs = lock_packages(lock, direct)
    seen, out = set(), []
    for i, found in osv([("npm", n, v) for n, v, _ in pkgs]).items():
        name, version, via = pkgs[i]
        for v in found:
            key = (_cve_id(v), name, version)
            if key in seen:
                continue
            seen.add(key)
            out.append(Vuln(_cve_id(v), name, version, "npm" if not via else "npm-via", _osv_fixed(v, "npm", name),
                            _when(v.get("published", "")), _osv_severity(v), str(v.get("summary") or "")[:120], via or name))
    return out


def osv_vulns(wanted: list[tuple[str, str, str, str]]) -> list[Vuln]:
    """The vulnerabilities of what the project pins, from OSV: each (upkeep's dependency, ecosystem, name, version)."""
    out = []
    for i, found in osv([(eco, name, v) for _, eco, name, v in wanted]).items():
        dep, eco, name, version = wanted[i]
        for v in found:
            out.append(Vuln(_cve_id(v), dep, version, "pin", _osv_fixed(v, eco, name, version), _when(v.get("published", "")),
                            _osv_severity(v), str(v.get("summary") or "")[:120], dep))
    return out


# ---------------------------------------------------------------- the listed tools: NVD by CPE
# ---------------------------------------------------------------- the image's tools: NVD by CPE
def _release(version: str) -> tuple[int, ...]:
    """A release's numbers, trailing zeros cut (9.1 and 9.1.0 alike), for comparing; () where it isn't one."""
    got = parse(version)
    while got and not got[-1]:
        got = got[:-1]
    return got


def _nvd_match(cve: dict, vendor: str, product: str, version: str) -> str | None:
    """Whether NVD's ``cve`` names ``version`` of the vendor's product, and its fix: None when none of its vulnerable CPEs
    covers it (NVD's virtualMatchString doesn't weigh the version: it answers with the product's every CVE); "" when one
    does and names no fix; else the first version without it (or the DATED day upstream's git has it). A version or bound
    that isn't a release number (a snapshot) is taken as covering it: a CVE too many, never one missed."""
    have = _release(version) if parse(version) else None
    fixes = []
    for conf in cve.get("configurations") or []:
        for node in conf.get("nodes") or []:
            for m in node.get("cpeMatch") or []:
                part = str(m.get("criteria", "")).split(":")
                if not m.get("vulnerable") or part[3:5] != [vendor, product]:
                    continue
                named = part[5] if len(part) > 5 else "*"
                if named != "*":   # (one version; "-" is none, and one that isn't a release ("cvs") none of ours)
                    if named == version or (have is not None and parse(named) and _release(named) == have) or (have is None and named != "-"):
                        fixes.append("")
                    continue
                low_in, low_ex = m.get("versionStartIncluding"), m.get("versionStartExcluding")
                top_in, top_ex = m.get("versionEndIncluding"), m.get("versionEndExcluding")
                if top_ex and DATED.match(str(top_ex)):   # (nvd_vulns weighs our release's day against it)
                    fixes.append(str(top_ex))
                    continue
                if have is None or any(b and not parse(str(b)) for b in (low_in, low_ex, top_in, top_ex)):
                    fixes.append(str(top_ex or ""))
                    continue
                if ((low_in and have < _release(str(low_in))) or (low_ex and have <= _release(str(low_ex)))
                        or (top_in and have > _release(str(top_in))) or (top_ex and have >= _release(str(top_ex)))):
                    continue
                fixes.append(str(top_ex or ""))
    return next((f for f in fixes if f), "") if fixes else None


def _nvd_severity(cve: dict) -> str:
    for key in ("cvssMetricV40", "cvssMetricV31", "cvssMetricV30", "cvssMetricV2"):
        for m in (cve.get("metrics") or {}).get(key) or []:
            sev = (m.get("cvssData") or {}).get("baseSeverity") or m.get("baseSeverity")
            if sev:
                return str(sev).upper()
    return ""


def tagged_at(dep: str, version: str, tags: dict) -> float:
    """When ``dep``'s release ``version`` was made: its tag's commit (``tags``: the dependency → its repository and its tags' name). 0 when it can't be told."""
    if dep not in tags:
        return 0
    repo, tag = tags[dep]
    try:
        got = get_json(f"https://api.github.com/repos/{repo}/commits/{tag.replace('{version}', version)}")
    except (OSError, ValueError):
        return 0
    return _when(((got.get("commit") or {}).get("committer") or {}).get("date", ""))


def nvd_vulns(wanted: list[tuple[str, str, str, str]], tags: dict | None = None, pause: float | None = None) -> list[Vuln]:
    """NVD's CVEs for each listed tool at its version (``wanted``: upkeep's dependency, its CPE's vendor and product, the version pinned):
    those whose CPEs cover that version (_nvd_match), NVD's answer naming the product's every one. A CVE fixed
    in upstream's git on a date (DATED: NVD names no release) is left out when our release was made a day or more after
    it: NVD can't compare a date with a release number, so it matches every release, those with the fix too."""
    key = os.environ.get("NVD_API_KEY", "")
    pause = (0.7 if key else 6.5) if pause is None else pause   # (NVD: 5 requests in 30 s without a key, 50 with one)
    out = []
    made: dict[str, float] = {}   # (each tool's release: when it was made, looked up once, only when needed)
    for n, (dep, vendor, product, version) in enumerate(wanted):
        if n and pause:
            time.sleep(pause)
        got = get_json(f"https://services.nvd.nist.gov/rest/json/cves/2.0?virtualMatchString=cpe:2.3:a:{vendor}:{product}:{version}",
                       headers={"apiKey": key} if key else None)
        for item in got.get("vulnerabilities") or []:
            cve = item.get("cve") or {}
            if cve.get("vulnStatus") == "Rejected":
                continue
            text = next((d.get("value", "") for d in cve.get("descriptions") or [] if d.get("lang") == "en"), "")
            fixed = _nvd_match(cve, vendor, product, version)
            if fixed is None:   # (another version's: NVD answers with the product's every CVE)
                continue
            if DATED.match(fixed):
                if dep not in made:
                    made[dep] = tagged_at(dep, version, tags or {})
                if made[dep] and made[dep] >= _when(fixed) + DAY:   # (made after the fix: it has it)
                    continue
            out.append(Vuln(cve.get("id", "?"), dep, version, "pin", fixed, _when(cve.get("published", "")),
                            _nvd_severity(cve), text[:120], dep))
    return out


# ---------------------------------------------------------------- the images: Trivy
def images(where: str | None = None) -> list[str]:
    """The image the branch checked out here is published as ([upkeep] images = ["<branch>: <image>"]): each branch's
    look is of its own image only. All of them on a branch that has none of its own, or a copy that isn't a checkout
    (``where`` None: the branch looked up here); [] when the project names none."""
    from callboard import upkeep
    named = [(b.strip(), i.strip()) for b, _, i in (line.partition(":") for line in upkeep.said("images")) if b.strip() and i.strip()]
    if where is None:
        where = source_branch()
    mine = [i for b, i in named if b == where]
    return mine or list(dict.fromkeys(i for _, i in named))


def source() -> str:
    """The copy whose CVEs are looked at: the one callboard is checking (CALLBOARD_COPY: the folder for callboard local,
    an export of the branch or tag otherwise), else this checkout."""
    return os.environ.get("CALLBOARD_COPY") or ROOT


def source_branch() -> str:
    """The branch that copy is of: the one callboard worked out for the code it's checking (callboard/policy.py's
    context: CALLBOARD_BRANCH), else (no callboard) the branch checked out here; "" when it's neither."""
    from callboard import policy, upkeep
    if policy.find_file():
        try:
            return policy.context().branch or upkeep.branch() or ""
        except policy.ConfigError:
            pass
    return upkeep.branch() or ""


LOCAL_LABEL = "this copy's image"
STEP_LEGACY = re.compile(r"^Step (\d+)/(\d+) : (.*)")
STEP_BUILDKIT = re.compile(r"^#(\d+) \[([^\]]+)\] (.*)")


def local_image() -> str:
    """The copy's image as docker names it, built for its look (never pushed): <the project's folder>:cves."""
    return (re.sub(r"[^a-z0-9]+", "-", os.path.basename(os.path.realpath(ROOT)).lower()).strip("-") or "project") + ":cves"


def docker_up() -> str:
    """Docker's engine answering: "" when it does; otherwise why not, to say."""
    try:
        got = subprocess.run(["docker", "info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    except FileNotFoundError:
        return "no docker here"
    except (OSError, subprocess.TimeoutExpired):
        return "Docker's engine didn't answer"
    return "" if got.returncode == 0 else "Docker's engine isn't running"


def has_buildkit() -> bool:
    """Whether this Docker builds with BuildKit (the buildx plugin)."""
    try:
        return subprocess.run(["docker", "buildx", "version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def build_local(src: str, dockerfile: str, status: Callable[[str], None] | None = None) -> tuple[str, str]:
    """The copy's image built here (local_image()), with BuildKit when Docker has it, the base image pulled (its newest
    patches, as a rebuild takes them); its build cache makes it seconds when only the project's own files changed.
    ``status``: told each build step as it starts, so a long build is seen going. (its image ID, "") built; ("", why
    not) otherwise."""
    tell = status or (lambda text: None)
    why = docker_up()
    if why:
        return "", why
    buildkit = has_buildkit()
    cmd = ["docker", "buildx", "build", "--load", "--progress=plain"] if buildkit else ["docker", "build"]
    tell(f"building {LOCAL_LABEL}")
    log_path = _saved("cves-build.log")
    try:
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, "w", encoding="utf-8") as log:
            proc = subprocess.Popen([*cmd, "--pull", "-t", local_image(), "-f", dockerfile, src], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, errors="replace", env=dict(os.environ, DOCKER_BUILDKIT="1" if buildkit else "0"))
            lines: list[str] = []
            for raw in proc.stdout or []:
                log.write(raw)
                s = raw.rstrip()
                if s:
                    lines = [*lines[-39:], s]
                if m := STEP_BUILDKIT.match(s):
                    tell(f"building {LOCAL_LABEL} · {m.group(2)}: {m.group(3)[:50]}")
                elif m := STEP_LEGACY.match(s):
                    tell(f"building {LOCAL_LABEL} · step {m.group(1)}/{m.group(2)}: {m.group(3)[:50]}")
            rc = proc.wait(timeout=60)
        if rc != 0:
            return "", (lines[-1].strip()[:160] if lines else f"docker build: exit {rc}") + f"; {log_path}"
        iid = subprocess.run(["docker", "image", "inspect", "-f", "{{.Id}}", local_image()], capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        return "", "no docker here"
    except (OSError, subprocess.TimeoutExpired) as e:
        return "", f"docker didn't answer: {e}"
    return (iid.stdout.strip(), "") if iid.returncode == 0 and iid.stdout.strip() else ("", "docker built it, but has no such image")


def _dockerfile() -> str:
    """The copy's Dockerfile ([upkeep] dockerfile), as a path."""
    from callboard import upkeep
    return os.path.join(source(), upkeep.text_of("dockerfile") or "Dockerfile")


def copy_os() -> str:
    """The OS the copy's Dockerfile builds on, as Trivy names it: "alpine" for an Alpine base, else "debian"."""
    try:
        with open(_dockerfile(), encoding="utf-8") as fh:
            return "alpine" if re.search(r"(?m)^(FROM|ARG)\b.*alpine", fh.read()) else "debian"
    except OSError:
        return "debian"


def trivy_vulns(got: dict, image: str) -> list[Vuln]:
    """Trivy's scan of an image as vulnerabilities."""
    built = _when(((got.get("Metadata") or {}).get("ImageConfig") or {}).get("created", ""))
    distro = str(((got.get("Metadata") or {}).get("OS") or {}).get("Family") or "").lower()
    out = []
    for res in got.get("Results") or []:
        kind = "debian" if res.get("Class") == "os-pkgs" else "base"
        for v in res.get("Vulnerabilities") or []:
            if v.get("Status") in ("not_affected", "end_of_life"):
                continue
            out.append(Vuln(v.get("VulnerabilityID", "?"), v.get("PkgName", "?"), v.get("InstalledVersion", ""), kind,
                            v.get("FixedVersion", "").split(",")[0].strip(), _when(v.get("PublishedDate", "")),
                            str(v.get("Severity", "")).upper(), str(v.get("Title") or "")[:120], image=image, built=built,
                            distro=distro if kind == "debian" else ""))
    return out


def scan(image: str, local: bool = False) -> list[Vuln]:
    """Trivy's look at an image: published (from its registry, not pulled), or one docker has here (``local``)."""
    cmd, why = checks.command("trivy")
    if not cmd:
        raise OSError(why)
    got = checks.call([*cmd, "image", "--quiet", "--scanners", "vuln", "--format", "json", "--image-src", "docker" if local else "remote",
                          "--cache-dir", os.path.join(os.path.dirname(_saved("cves.json")), "trivy"), image],
                         capture_output=True, text=True, timeout=900)
    if got.returncode != 0:
        lines = (got.stderr or got.stdout).strip().splitlines()
        tail = next((ln for ln in reversed(lines) if ln.strip()), f"exit {got.returncode}")
        if "DENIED" in tail or "UNAUTHORIZED" in tail or "denied" in tail:
            tail = "the registry wants a sign-in ('docker login')"
        raise OSError(f"{image}: {tail[:160]}")
    return trivy_vulns(json.loads(got.stdout), image)


# ---------------------------------------------------------------- when upstream last made a release
def released_at(vulns: list[Vuln], inv: dict | None = None) -> dict[str, float]:
    """When each package with a CVE that has no fix last had a release upstream (npm's registry, PyPI, GitHub's
    releases): what tells "no fix yet" from "no fix coming". A package not found here is left out (the stale_days rule
    still holds for it)."""
    inv = inv or {}
    repos, pypi = inv.get("repos") or {}, {dep for dep, eco, _, _ in inv.get("osv") or [] if eco == "PyPI"}
    names = {dep: name for dep, _, name, _ in inv.get("osv") or []}
    out: dict[str, float] = {}
    for v in sorted({(v.package, v.kind) for v in vulns if not v.fixed and v.kind in ("npm", "npm-via", "pin")}):
        name, kind = v
        try:
            if name in repos:
                got = get_json(f"https://api.github.com/repos/{repos[name]}/releases/latest")
                out[name] = _when(got.get("published_at", ""))
            elif name in pypi:
                got = get_json(f"https://pypi.org/pypi/{urllib.parse.quote(names[name])}/json")
                out[name] = max((_when(f.get("upload_time_iso_8601", "")) for f in got.get("urls") or []), default=0)
            elif kind != "pin":   # (an npm package)
                got = get_json(f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}")
                out[name] = _when((got.get("time") or {}).get((got.get("dist-tags") or {}).get("latest", ""), ""))
        except (OSError, ValueError, KeyError):
            continue
    return {k: v for k, v in out.items() if v}


def mark_seen(vulns: list[Vuln], now: float | None = None) -> None:
    """Each image fix (debian, base) given when it was first seen missing (kept from look to look; a fix no longer
    missing is dropped). With no record yet — the first look, or GitHub's, where nothing is kept — when the CVE came out."""
    now = time.time() if now is None else now
    seen_path = _saved("cves-seen.json")
    try:
        with open(seen_path, encoding="utf-8") as fh:
            known: dict[str, float] | None = json.load(fh)
    except (OSError, ValueError):
        known = None
    kept: dict[str, float] = {}
    for v in vulns:
        if v.kind in ("debian", "base") and v.fixed:
            key = f"{v.id}|{v.package}|{v.fixed}"
            v.seen = kept[key] = (known or {}).get(key) or (now if known is not None else (v.published or now))
    try:
        os.makedirs(os.path.dirname(seen_path), exist_ok=True)
        with open(seen_path, "w", encoding="utf-8") as fh:
            json.dump(kept, fh)
    except OSError:
        pass


# ---------------------------------------------------------------- the look, once a day
def code_sig() -> str:
    """This file as it asks for the CVEs and reads the answers: part of the day's answers' key, so a change to the code
    asks again the same day, not a day later."""
    try:
        with open(os.path.abspath(__file__), "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        return ""


PARTS = ("the npm packages (OSV)", "the pinned packages (OSV)", "the listed tools (NVD)")   # what look() asks, then each image (Trivy)


def has_image(src: str | None = None) -> bool:
    """Whether the copy has an image of its own to look at: a Dockerfile."""
    from callboard import upkeep
    return os.path.isfile(os.path.join(src or source(), upkeep.text_of("dockerfile") or "Dockerfile"))


def parts(scan_images: list[str] | None = None, src: str | None = None) -> int:
    """How many steps look() takes (its ``step`` called once each): the parts asked, then the images Trivy looks at (with
    none named: the copy's image built, then looked at; none of either for a project with no Dockerfile)."""
    return len(PARTS) + (len(scan_images) if scan_images is not None else 2 if has_image(src) else 0)


# what names the packages an image is built with, beside its Dockerfile: the files a build installs from
NAMES_PACKAGES = re.compile(r"^(requirements.*\.(txt|in)|constraints.*\.txt|pyproject\.toml|setup\.(py|cfg)|Pipfile(\.lock)?|poetry\.lock|uv\.lock"
                            r"|package(-lock)?\.json|yarn\.lock|pnpm-lock\.yaml|go\.(mod|sum)|Cargo\.(toml|lock)|Gemfile(\.lock)?|\.dockerignore)$")


def made_of(dockerfile: str) -> str:
    """What the copy's image is made of, as far as its packages go, in one word: its Dockerfile (``dockerfile``, a path) and
    every file of the copy that names packages (NAMES_PACKAGES), as they are now. "" when the Dockerfile can't be read."""
    src = source()
    try:
        listed = subprocess.run(["git", "-C", src, "ls-files", "-co", "--exclude-standard"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if listed.returncode != 0:
        return ""
    said = hashlib.sha256(code_sig().encode())
    try:
        with open(dockerfile, "rb") as fh:
            said.update(hashlib.sha256(fh.read()).digest())
    except OSError:
        return ""
    for rel in sorted(f for f in listed.stdout.splitlines() if NAMES_PACKAGES.match(os.path.basename(f))):
        try:
            with open(os.path.join(src, rel), "rb") as fh:
                said.update(rel.encode() + b"\0" + hashlib.sha256(fh.read()).digest())
        except OSError:
            continue
    return said.hexdigest()


def built_before(made: str) -> str:
    """The copy's image as the day's look built it, when it was made of the same (``made``: made_of) and its answers
    are still the day's: its image ID, the build not run again. "" otherwise (never built, made of something else
    since, a day old, or a look that had a part missing)."""
    try:
        with open(_saved("cves.json"), encoding="utf-8") as fh:
            was = json.load(fh)
    except (OSError, ValueError):
        return ""
    if not isinstance(was, dict) or was.get("made") != made or not was.get("built") or time.time() - float(was.get("at") or 0) >= DAY:
        return ""
    return str(was["built"])


def look(inv: dict, scan_images: list[str] | None = None, local: bool = False, fresh: bool = False, saved: bool = False,
         step: Callable[[str], None] | None = None,
         status: Callable[[str], None] | None = None) -> tuple[list[Vuln], dict[str, float], list[str]]:
    """Every CVE known in what we run and build with — from the day's answers, when there are some for these versions — when
    each package with one unfixed last had a release, and what couldn't be looked at. ``inv``: what the copy pins
    (callboard/upkeep.py's inventory). ``scan_images``: the images Trivy looks at (``local``: ones docker has here);
    None: the copy's own image, built here (build_local), else the one its branch publishes (images(), from its
    registry, said in a note); nothing for a project with no Dockerfile. ``saved``: the last look's answers only,
    however old; nothing asked. ``step``: told as each of its parts() is done (the bar), all at once when the day's
    answers are used; ``status``: what it's doing meanwhile (the image's build step, Trivy at work), the count unmoved."""
    told = step or (lambda what: None)
    doing = status or (lambda what: None)
    dockerfile = inv.get("dockerfile") or ""
    steps = len(scan_images) if scan_images is not None else 2 if dockerfile else 0
    noted: list[str] = []   # (what the look says of itself: not a part missing)
    built = ""
    made = made_of(dockerfile) if scan_images is None and dockerfile and not saved else ""
    again = "" if fresh or not made else built_before(made)
    if again:   # (built within the day from this Dockerfile and these packages: the same image, not built again)
        built, scan_images, local = again, [local_image()], True
        told(f"{LOCAL_LABEL} built")
    elif scan_images is None and dockerfile and not saved:
        built, why = build_local(source(), dockerfile, doing)
        told(f"{LOCAL_LABEL} built" if built else f"{LOCAL_LABEL} not built")
        if built:
            scan_images, local = [local_image()], True
        else:
            scan_images, local = images(), False
            noted.append(f"{LOCAL_LABEL} not built ({why}): " + (f"the published {', '.join(scan_images)} looked at instead" if scan_images
                                                                 else "no image looked at ([upkeep] images names the published one)"))
    scan_images = scan_images or []
    locks = {}
    for lock, _ in inv.get("locks") or []:
        try:
            with open(lock, "rb") as fh:
                locks[os.path.relpath(lock, source())] = hashlib.sha256(fh.read()).hexdigest()
        except OSError:
            continue
    sig = json.dumps({"osv": inv.get("osv") or [], "cpe": inv.get("cpe") or [], "locks": locks, "images": scan_images, "local": local,
                      "built": built, "code": code_sig()}, sort_keys=True)
    cache = _saved("cves.json")
    try:
        with open(cache, encoding="utf-8") as fh:
            saved_look = json.load(fh)
    except (OSError, ValueError):
        saved_look = {}
    if saved or (not fresh and saved_look.get("sig") == sig and time.time() - saved_look.get("at", 0) < DAY):
        for what in PARTS:
            told(f"CVEs in {what}: the day's answers")
        for _ in range(steps - (1 if built or noted else 0)):
            told("CVEs in the image: the day's answers")
        if not saved_look.get("vulns") and saved_look.get("sig") is None:
            return [], {}, ["CVEs not looked up yet ('callboard tool upkeep' does it)"]
        return ([Vuln(**v) for v in saved_look.get("vulns", [])], dict(saved_look.get("released", {})),
                list(saved_look.get("notes", [])))
    vulns: list[Vuln] = []
    notes: list[str] = []

    def npm() -> list[Vuln]:
        return [v for lock, package in inv.get("locks") or [] for v in npm_vulns(lock, package)]
    for what, fn in zip(PARTS, (npm, lambda: osv_vulns(list(inv.get("osv") or [])),
                                lambda: nvd_vulns(list(inv.get("cpe") or []), dict(inv.get("tags") or {}))), strict=True):
        doing(f"looking up CVEs in {what}")
        try:
            vulns += fn()
        except (OSError, ValueError, KeyError) as e:
            notes.append(f"{what} not checked: {getattr(e, 'reason', e)}")
        told(f"CVEs in {what}")
    for image in scan_images:
        doing(f"Trivy looking at {LOCAL_LABEL if built else image}")
        try:
            found = scan(image, local)
        except (OSError, ValueError, subprocess.TimeoutExpired) as e:
            notes.append(f"image not checked: {e}")
            found = []
        for v in found if built else []:
            v.image = LOCAL_LABEL
        vulns += found
        if not built or image == scan_images[-1]:
            told(f"CVEs in {LOCAL_LABEL if built else image} (Trivy)")
    for _ in range(steps - (1 if built or noted else 0) - (1 if built else len(scan_images))):
        told("CVEs in the image")   # (the bar's steps all told, however many images were looked at)
    released = released_at(vulns, inv)
    mark_seen(vulns)
    if not notes:   # (a look with a part missing is asked again next time, not kept for the day)
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(cache, "w", encoding="utf-8") as fh:
            json.dump({"at": time.time(), "sig": sig, "vulns": [asdict(v) for v in vulns], "released": released,
                       "notes": noted, "made": made if built else "", "built": built}, fh)
    return vulns, released, noted + notes


# ---------------------------------------------------------------- what needs doing
# ---------------------------------------------------------------- what needs doing
def _days(seconds: float) -> int:
    return int(seconds // DAY)


def drops_pip() -> bool:
    """Whether the Dockerfile takes pip out of the image (its final stage): then the base image's Python packages (pip's
    own copies) leave with the image's next build."""
    try:
        with open(_dockerfile(), encoding="utf-8") as fh:
            return bool(re.search(r"pip uninstall\b.*\bpip\b", fh.read()))
    except OSError:
        return False


def judge(vulns: list[Vuln], plan: dict[str, tuple[str, str, str]], released: dict[str, float] | None = None,
          now: float | None = None) -> Judged:
    """What of ``vulns`` needs doing. ``plan``: upkeep's dependencies as it found them — name → (have, newest, what: current,
    move, report, behind, for dev or held); ``released``: when each package's newest release came out, where known (released_at)."""
    now = time.time() if now is None else now
    released = released or {}
    w = windows()
    stale, dormant, debian_grace, review = w["stale"], w["dormant"], w["debian_grace"], w["review"]   # (the windows: callboard.toml's [upkeep] *_days)
    out = Judged()
    decided = decisions()
    seen: set[tuple[str, str]] = set()
    image_fixes: dict[tuple[str, str, str, str], list[Vuln]] = {}   # (kind, package, version, image) → its CVEs: one line each
    for v in sorted(vulns, key=lambda v: (v.package, v.id)):
        if (v.id, v.package) in seen:   # (the same in both images, or OSV and NVD both)
            continue
        seen.add((v.id, v.package))
        dated = v.kind == "pin" and bool(DATED.match(v.fixed))   # (fixed in upstream's git on a date, no release named)
        fixed = parse(v.fixed) if v.fixed and not dated else ()
        decision = decided.get(v.id)
        if decision:
            since = _when(decision[1])
            if now - since < review * DAY and (decision[0] == "not reachable" or not fixed):   # (a fix since a no-fix choice: as any fix)
                out.decided += 1
                continue
        where = f"{v.package} {v.version}"
        if v.kind in ("debian", "base"):
            if not v.fixed:
                out.debian += 1 if v.kind == "debian" else 0
                out.quiet += 0 if v.kind == "debian" else 1
                continue
            since = v.seen or v.published
            if now - since < debian_grace * DAY:   # (a fix this new: the next rebuild takes it)
                out.quiet += 1
                continue
            image_fixes.setdefault((v.kind, v.package, v.version, v.image), []).append(v)
            continue
        if dated:   # (nvd_vulns left it in: our release is older than the fix, or couldn't be dated)
            out.act.append((f"{v.id} in {where}", (f"Fixed in {v.package}'s git on {v.fixed} (NVD names no release), and "
                                                   f"{v.version} is older or couldn't be dated: check whether it has the fix "
                                                   "(a newer release, if not); or record the choice in callboard.toml ([upkeep] decisions).")))
            continue
        dep = v.dep
        have, newest, state = plan.get(dep, ("", "", ""))
        if fixed and newest and parse(newest) >= fixed and v.kind != "npm-via":
            if state in ("move", "report"):
                out.handled.setdefault(dep, []).append(v.id)
            elif state == "held":
                out.act.append((f"{v.id} in {where}", (f"Fixed in {v.fixed}, but {dep} is held at {have} by choice ([upkeep] hold): "
                                                       "weigh the hold against it.")))
            else:   # (behind or for dev: a major release, or one upkeep can't move)
                out.act.append((f"{v.id} in {where}", (f"Fixed in {v.fixed}: {dep} {newest} is a major release, yours to move "
                                                       "(it fixes this).")))
            continue
        if fixed and v.kind == "pin" and dep not in plan:   # (a Go module, or Go itself: go.mod's, which upkeep doesn't move)
            from callboard import upkeep
            how = "a newer Go in go.mod (its go or toolchain line)" if dep == upkeep.GO_STDLIB else f"go get {dep}@v{v.fixed}"
            out.act.append((f"{v.id} in {where}", f"Fixed in {v.fixed}: yours to move, with {how}."))
            continue
        age = _days(now - v.published) if v.published else 0
        if v.kind == "npm-via" and fixed:
            if age < stale:
                out.quiet += 1
                continue
            out.act.append((f"{v.id} in {where} (pulled in by {dep})",
                            (f"Fixed in {v.fixed} {age} days ago, but {dep} still asks for {v.version}: an npm override "
                             f"(\"overrides\" in its package.json), a newer {dep.split(', ')[0]}, or replacing it.")))
            continue
        quiet_for = _days(now - released[v.package]) if released.get(v.package) else 0
        if age < stale and quiet_for < dormant:
            out.quiet += 1
            continue
        why = f"no fix after {age} days" if age >= stale else f"no fix, and no release of {v.package} in {quiet_for} days"
        out.act.append((f"{v.id} in {where}" + (f" (pulled in by {dep})" if v.kind == "npm-via" else ""),
                        (f"No fix coming ({why}): replace it, patch it ourselves, or move to a maintained fork; then record "
                         "the choice in callboard.toml ([upkeep] decisions).")))
    out.shown = len(out.act)
    no_pip = drops_pip()
    own_os = copy_os()
    for (kind, package, version, image), found in image_fixes.items():
        ids = ", ".join(v.id for v in found)
        fixed = max((v.fixed for v in found), key=lambda f: parse(f) or (0,))
        days = _days(now - min(v.seen or v.published for v in found))
        built = found[0].built
        distro = found[0].distro or "debian"
        if kind == "debian" and distro != own_os and image != LOCAL_LABEL:   # (a published image, from an older Dockerfile on another OS)
            out.waiting.append((f"{ids} in {package} {version} ({distro.title()}, in {image})",
                                (f"Fixed in {fixed}. A {distro.title()} image, built from an older Dockerfile than this "
                                 f"copy's ({own_os.title()}): its next build from this one replaces it.")))
            out.waited += len(found)
            continue
        out.shown += 0 if kind == "base" and no_pip else len(found)
        if kind == "debian":
            todo = (f"Fixed in {fixed}, but the image still has {version} {days} days on: "
                    + (f"it was last built {_days(now - built)} days ago, so rebuild it; "
                       if built and now - built >= debian_grace * DAY else "the base image hasn't taken it; ")
                    + (f"an apk upgrade {package}" if distro == "alpine" else f"an apt-get install --only-upgrade {package}")
                    + " in the Dockerfile's final stage takes it now.")
            out.act.append((f"{ids} in {package} {version} ({distro.title()}, in {image})", todo))
        elif no_pip:
            out.waiting.append((f"{ids} in {package} {version} (the base image's Python packages, in {image})",
                                (f"Fixed in {fixed}. pip's own copy: the Dockerfile now takes pip out, so the image's next "
                                 "build drops it.")))
            out.waited += len(found)
        else:
            out.act.append((f"{ids} in {package} {version} (the base image's Python packages, in {image})",
                            (f"Fixed in {fixed}, but the base image still ships {version} {days} days on (pip's own copy, when "
                             "the image installs nothing with pip): remove pip from the Dockerfile's final stage, or upgrade "
                             "it there; or record the choice in callboard.toml ([upkeep] decisions).")))
    return out
