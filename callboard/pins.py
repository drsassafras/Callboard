#!/usr/bin/env python3
"""The check tools' versions, kept current: each tool's pin (the project's dev/tools.toml, else the install's
callboard/tools.toml) beside the newest release where it comes from (its ``upstream``: npm, pypi, github:<owner>/<repo> or maven:<group>/<artifact>),
and a pin moved to it. The tools are the Integrations page's (callboard/catalog.py's tool_pins), every one: a package Node
loads that the project pins in its own package.json (DHTML's, its own install) is asked of npm like the rest, and moved
there with npm (npm install --save-exact in that folder), so its lock and node_modules move with it.

    callboard tool pins             # each tool: its pin, the newest release, and how big the step is (patch, minor, major)
    callboard tool pins --move      # the patch and minor steps moved (a major is a breaking release: named, not moved)
    callboard tool pins --move <id> # that one moved, a major too (read its changes first)

Before a pin is moved, the new version is tried: on a scratch copy of the project, with every setting saved for it (its
own files, callboard.toml, callboard.local.toml, my standard), run by the check tool that runs it. Only a version that
starts cleanly is taken; one that doesn't is left, and the setting it didn't take said with its fix (try_pin).

A step's size follows the tool's ``major``: how many leading numbers make a major release (1, the default: 2.x to 3.x;
Ruff's 2, its 0.x minors being its breaking ones). Moving a pin writes its ``version`` (and, for a release binary, each
platform's ``sha256`` of the new download) into the file in place, its comments kept; nothing is committed. The UI's
Integrations page shows the same, a tool's newer release on its row and an Update button (callboard/devui.py: /api/pins).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
import urllib.parse
import urllib.request

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import checks, home  # noqa: E402 — the pins' file, a download, its URL for a platform

ASK = 20   # seconds an upstream may take to answer
NPM_WAIT = 600   # seconds npm may take to move a project's own package (its install resolves the whole tree)
STABLE = re.compile(r"^v?(\d+(?:\.\d+)*)$")   # (a release: numbers only; a pre-release, -rc / b1 / .dev, is not one to pin)


def path(root: str) -> str:
    """The pins' file for the project at ``root``: its own dev/tools.toml, else the install's (as callboard/checks.py reads it)."""
    own = os.path.join(root, "dev", "tools.toml")
    return own if os.path.isfile(own) else os.path.join(home.LIB, "tools.toml")


def parse(version: str) -> tuple[int, ...] | None:
    """A stable version's numbers, or None where it isn't one (a pre-release, or not a version)."""
    m = STABLE.match(version.strip())
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


def step(pinned: str, newest: str, major: int = 1) -> str:
    """How big the move from the pin to the newest release is: "", "patch", "minor" or "major" ("" when it's no newer)."""
    a, b = parse(pinned), parse(newest)
    if a is None or b is None or b <= a:
        return ""
    width = max(len(a), len(b), major + 2)
    a, b = a + (0,) * (width - len(a)), b + (0,) * (width - len(b))
    if a[:major] != b[:major]:
        return "major"
    return "minor" if a[major] != b[major] else "patch"


def _json(url: str):
    headers = {"Accept": "application/json", "User-Agent": "callboard"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token and url.startswith("https://api.github.com/"):   # (GitHub's API answers 60 times an hour without one)
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    from callboard import upkeep  # (its opener: the token not carried to another host by a redirect, Redirects)
    with upkeep._OPENER.open(req, timeout=ASK) as r:   # (the package registries and GitHub's API: public facts)
        return json.loads(r.read(64 << 20))   # (PyPI's page of a package with many releases runs to megabytes)


def newest(tool: dict) -> str:
    """The newest release of the tool where its ``upstream`` says it comes from (pre-releases left out)."""
    up = str(tool.get("upstream") or "")
    pkg = str(tool.get("package") or "")
    if up == "npm":
        return str(_json(f"https://registry.npmjs.org/{urllib.parse.quote(pkg, safe='@')}/latest").get("version") or "")
    if up == "pypi":
        got = _json(f"https://pypi.org/pypi/{urllib.parse.quote(pkg)}/json")
        versions = [v for v, files in (got.get("releases") or {}).items() if parse(v) and files and not all(f.get("yanked") for f in files)]
        return max(versions, key=lambda v: parse(v) or ()) if versions else str((got.get("info") or {}).get("version") or "")
    if up.startswith("github:"):
        tag = str(_json(f"https://api.github.com/repos/{up[len('github:'):]}/releases/latest").get("tag_name") or "")
        return tag[1:] if tag[:1] == "v" else tag
    if up.startswith("maven:"):   # (Maven Central's metadata of the artifact: its <release>)
        import re
        group, _, artifact = up[len("maven:"):].partition("/")
        url = f"https://repo.maven.apache.org/maven2/{group.replace('.', '/')}/{artifact}/maven-metadata.xml"
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "callboard"}), timeout=ASK) as r:
            m = re.search(r"<release>([^<]+)</release>", r.read(1 << 20).decode("utf-8", "replace"))
        return m.group(1) if m else ""
    raise ValueError(f"no upstream to ask (upstream = {up!r}: npm, pypi, github:<owner>/<repo> or maven:<group>/<artifact>)")


def look(root: str, only: str = "") -> list[dict]:
    """Each tool (or ``only`` that one): {"id", "name", "version", "newest", "step", "error"} — asked of its upstream now.
    The tools are the page's (callboard/catalog.py's tool_pins): the pins file's, and the project's own installs at
    their package.json's pins."""
    from callboard import catalog  # (here, not at the top: catalog reads the project as checks finds it)
    out = []
    for key, t in catalog.tool_pins(root).items():
        if only and key != only:
            continue
        row = {"id": key, "name": t["name"], "version": t["version"], "newest": "", "step": "", "error": ""}
        try:
            row["newest"] = newest(t)
            row["step"] = step(row["version"], row["newest"], int(t.get("major") or 1))
        except (OSError, ValueError, KeyError) as e:
            row["error"] = str(getattr(e, "reason", "") or e)
        out.append(row)
    return out


def move(root: str, key: str, version: str, fetch=None, run=None, trial=None) -> str:
    """The pin of tool ``key`` moved to ``version`` in its file, in place (the file's comments and order kept): its
    ``version``, and for a release binary each platform's ``sha256`` of that version's download (fetched now and hashed,
    so the first run of it checks against what was seen here). A package the project pins in its own package.json is
    moved there with npm (_npm_move). Only once the new version has been tried with the project's saved settings
    (``trial``: try_pin's) and started cleanly; else a ValueError saying why, and the pin left as it was. The file's path."""
    fetch = fetch or checks.fetch
    trial = trial or try_pin
    if not parse(version):
        raise ValueError(f"{version!r} isn't a release's version")
    from callboard import catalog
    own = catalog.tool_pins(root).get(key) or {}
    if own.get("own"):
        why = trial(root, key, version, lambda scratch: _npm_move(scratch, own, version, run or subprocess.run))
        if why:
            raise ValueError(f"tried first with the project's settings, it didn't start: {why}")
        return _npm_move(root, own, version, run or subprocess.run, say=True)
    file = path(root)
    with open(file, encoding="utf-8") as fh:
        text = fh.read()
    with open(file, "rb") as fh:
        tool = tomllib.load(fh).get(key)
    if not isinstance(tool, dict):
        raise ValueError(f"no [{key}] in {file}")
    sums = {plat: hashlib.sha256(fetch(checks.asset_url(tool, plat, version))).hexdigest() for plat in tool.get("assets") or {}} \
        if tool.get("get") == "release" else {}
    text = _set(text, key, "version", version)
    for plat, got in sums.items():
        text = _set(text, f"{key}.sha256", f'"{plat}"', got)

    def pinned(scratch: str) -> None:   # (the trial's copy: the new pin in its own dev/tools.toml, which its checks read first)
        os.makedirs(os.path.join(scratch, "dev"), exist_ok=True)
        with open(os.path.join(scratch, "dev", "tools.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)
    why = trial(root, key, version, pinned)
    if why:
        raise ValueError(f"tried first with the project's settings, it didn't start: {why}")
    with open(file + ".tmp", "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(file + ".tmp", file)
    return file


TRIAL_WAIT = 900   # seconds a trial run may take (the tool fetched at its new version, then run over the project)
# Which of callboard's check tools runs each tool (its settings' runner, callboard/toolsettings.py's RUNNER; the web's
# tools that have none of their own settings, here): a tool none of them runs (Trivy, callboard/cves.py's) isn't tried.
RUNS = {"typescript": "webcheck", "tseslint": "webcheck", "axe": "webcheck", "pages": "webcheck", "caniuse": "webcheck",
        **dict.fromkeys(("rubocop", "luacheck", "clangtidy", "ktlint", "pmd"), "typecheck")}   # (each language's linter: Code Validation's)


def _copy(root: str, scratch: str) -> None:
    """The project's files (what git keeps or would, and callboard.local.toml: my settings) copied to ``scratch``."""
    try:
        got = subprocess.run(["git", "-C", root, "ls-files", "-z", "-co", "--exclude-standard"], capture_output=True, timeout=60)
        listed = [p for p in got.stdout.decode("utf-8", "replace").split("\0") if p] if got.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        listed = None
    if listed is None:
        listed = []
        for dirpath, dirs, names in os.walk(root):
            dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__", ".venv")]
            listed += [os.path.relpath(os.path.join(dirpath, n), root) for n in names]
    for rel in {*listed, "callboard.local.toml"}:
        src = os.path.join(root, rel)
        if os.path.isfile(src) and not os.path.islink(src):
            os.makedirs(os.path.dirname(os.path.join(scratch, rel)) or scratch, exist_ok=True)
            shutil.copy2(src, os.path.join(scratch, rel))


def try_pin(root: str, key: str, version: str, pinned) -> str:
    """Tool ``key`` tried at ``version`` before its pin is moved: on a scratch copy of the project with its saved settings
    (the tool's own files, callboard.toml, callboard.local.toml, my standard), ``pinned`` puts the new pin there, then
    the check tool that runs it runs it alone (CALLBOARD_ONLY_TOOL), as the project's integration would. Where nothing of
    the project's runs it (no check of callboard's does, the project's integrations don't, or it has nothing for it to
    read), it's still fetched at the new version and started (_start): no pin is ever moved untried. "" when it started
    cleanly (what it found doesn't matter: only that it ran); else why not — a setting it doesn't take said as that
    setting and its fix (callboard/settingcheck.py)."""
    import tempfile

    from callboard import policy, toolsettings
    runner = toolsettings.RUNNER.get(key) or RUNS.get(key)
    if not runner:
        return _start(key, pinned)
    found = policy.find_file(root)
    found = found if found and os.path.dirname(os.path.realpath(found)) == os.path.realpath(root) else ""
    id_ = ""
    if found:
        try:
            id_ = next((i["id"] for i in policy.Config(found).integrations(all_=True) if policy.runs_tool(i["cmd"], runner)), "")
        except policy.ConfigError as e:
            return f"callboard.toml couldn't be read to try it: {e}"
        if not id_:
            return _start(key, pinned)   # (nothing of the project's runs it: no settings of its to try, so started alone)
    else:   # (no callboard.toml: run as anyone's project is, where it keeps settings of the tool's own to try)
        from callboard import browsers
        own = toolsettings.files(root, browsers.package_of(root, None, "")).get(key) if key in toolsettings.OPTIONS else None
        if not (own and own[0]):
            return _start(key, pinned)
    with tempfile.TemporaryDirectory(prefix="callboard-trial-") as scratch:
        _copy(root, scratch)
        try:
            pinned(scratch)
        except (OSError, ValueError) as e:
            return f"it couldn't be put in place to try: {e}"
        detail = os.path.join(scratch, ".callboard-trial.json")
        env = {k: v for k, v in os.environ.items() if not k.startswith("CALLBOARD_") or k in ("CALLBOARD_HOME", "CALLBOARD_STANDARD", "CALLBOARD_CACHE", "CALLBOARD_CHROMIUM")}
        try:   # (a package installed beside other tools, the browser data: tried in theirs)
            beside = [str(b) for b in (checks.tools().get(key) or {}).get("beside") or []]
        except (OSError, ValueError):
            beside = []
        env.update(home.env(), CALLBOARD_ONLY_TOOL=",".join([key, *beside]), CALLBOARD_DETAIL=detail, CALLBOARD_PROGRESS="", CALLBOARD_INTEGRATION=id_, CALLBOARD_PROJECT=scratch)
        if found:
            env["CALLBOARD_CONFIG"] = os.path.join(scratch, os.path.basename(found))
        try:
            got = subprocess.run([sys.executable, os.path.join(home.LIB, runner + ".py")], cwd=scratch, env=env,
                                 capture_output=True, text=True, timeout=TRIAL_WAIT)
        except subprocess.TimeoutExpired:
            return f"its trial run took longer than {TRIAL_WAIT // 60} minutes"
        try:
            with open(detail, encoding="utf-8") as fh:
                ran = json.load(fh).get("tools") or []
        except (OSError, ValueError):
            return f"its trial run stopped before it said anything: {checks.last_line(got)}"
        for t in ran:   # (each check of the tool's: one that didn't start, for whatever reason, is the pin's to answer for)
            if not t.get("ran"):
                return str(t.get("why") or "it didn't start")
    return "" if ran else _start(key, pinned)   # (the project has nothing for it to read: started alone)


def _start(key: str, pinned) -> str:
    """Tool ``key`` at its new pin, started alone (no project's settings to try it with): ``pinned`` puts the pin in a
    scratch folder, where it's fetched as every run fetches it (its sha256 checked) and asked its version. "" when it
    starts; else why not."""
    import tempfile
    with tempfile.TemporaryDirectory(prefix="callboard-start-") as scratch:
        try:
            pinned(scratch)
        except (OSError, ValueError) as e:
            return f"it couldn't be put in place to try: {e}"
        env = {k: v for k, v in os.environ.items() if not k.startswith("CALLBOARD_") or k in ("CALLBOARD_HOME", "CALLBOARD_CACHE")}
        env.update(home.env(), CALLBOARD_PROJECT=scratch)
        try:
            got = subprocess.run([sys.executable, os.path.abspath(__file__), "--start", key], cwd=scratch, env=env,
                                 capture_output=True, text=True, timeout=TRIAL_WAIT)
        except subprocess.TimeoutExpired:
            return f"it took longer than {TRIAL_WAIT // 60} minutes to start"
        return "" if got.returncode == 0 else f"it didn't start: {checks.last_line(got)}"


def started(key: str) -> int:
    """``pins.py --start <key>``, in a folder whose dev/tools.toml has the new pin (_start's): the tool fetched there as a
    run fetches it, and asked its version (a package Node loads: installed, with what goes with it; a project's own,
    moved by npm into the folder already). 0 when it starts, else 1 and why."""
    from callboard import catalog
    if (catalog.tool_pins(os.getcwd()).get(key) or {}).get("own"):
        return 0   # (moved by npm into the folder already: _npm_move, which stops on a version npm can't install)
    tool = checks.tools().get(key)
    if not isinstance(tool, dict):
        print(f"no [{key}] in the pins")
        return 1
    if tool.get("get") in ("npm", "beside"):   # (a package Node loads, or one installed beside such: their install)
        for k in [key] if tool.get("get") == "npm" else [str(b) for b in tool.get("beside") or []]:
            where, why = checks.packages(k)
            if not where:
                print(why)
                return 1
        return 0
    if tool.get("get") == "maven" and not tool.get("main"):   # (a plugin the project's own build tool fetches: in its cache, else there on Maven Central at the pin)
        if checks.fetched(key, tool):
            return 0
        group, _, artifact = str(tool.get("package") or "").partition(":")
        url = f"https://repo.maven.apache.org/maven2/{group.replace('.', '/')}/{artifact}/{tool.get('version')}/{artifact}-{tool.get('version')}.pom"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "callboard"}), timeout=ASK):
                return 0
        except OSError as e:
            print(f"{tool.get('package')} {tool.get('version')} isn't on Maven Central: {e}")
            return 1
    cmd, why = checks.command(key)
    if not cmd:
        print(why)
        return 1
    try:
        got = subprocess.run([*cmd, "--version"], capture_output=True, text=True, timeout=TRIAL_WAIT)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(e)
        return 1
    if got.returncode != 0:
        print(checks.last_line(got))
    return got.returncode


def _npm_move(root: str, tool: dict, version: str, run, say: bool = False) -> str:
    """A package the project pins in its own package.json (``own``: its folder) moved to ``version`` there with npm, as
    the project's own upkeep moves it: npm install --save-exact in that folder, so its package-lock.json and node_modules
    move with it, the package kept in the section it's in. No install script runs (--ignore-scripts); with ``say``, the
    packages it put in that have one are named on stderr, with the npm rebuild that runs them. The package.json's path."""
    folder = os.path.join(root, tool["own"])
    if not shutil.which("npm"):
        raise ValueError(f"npm isn't installed: {tool['package']} is pinned in {os.path.join(tool['own'], 'package.json')}, moved with npm")
    want = f"{tool['package']}@{version}"
    from callboard import upkeep  # (what an install with no scripts left for npm rebuild: upkeep's own moves say it too)
    before = upkeep._locked(folder)
    try:   # (--ignore-scripts: no install script of the package or what it brings runs here; npm rebuild, where one's wanted)
        got = run(["npm", "install", "--prefix", folder, "--ignore-scripts", "--save-exact", "--no-audit", "--no-fund", want],
                  capture_output=True, text=True, timeout=NPM_WAIT)
    except subprocess.TimeoutExpired:
        raise ValueError(f"npm took longer than {NPM_WAIT // 60} minutes to install {want}") from None
    if got.returncode:
        said = [ln.removeprefix("npm error ").strip() for ln in (got.stderr or got.stdout or "").splitlines() if ln.strip()]
        raise ValueError(f"npm couldn't install {want}: " + " ".join(said)[:300])
    skipped = upkeep.scripts_not_run(before, upkeep._locked(folder))
    if say and skipped:
        print(upkeep.rebuild_hint(tool["own"], skipped), file=sys.stderr)
    return os.path.join(folder, "package.json")


def _set(text: str, table: str, name: str, value: str) -> str:
    """``name = "…"`` in [table] set to ``value``, the rest of the file as it was."""
    lines = text.split("\n")
    head = re.compile(r"^\s*\[([^\]]+)\]\s*(#.*)?$")
    inside = False
    for n, line in enumerate(lines):
        m = head.match(line)
        if m:
            inside = m.group(1).strip() == table
            continue
        if inside and re.match(rf"^\s*{re.escape(name)}\s*=", line):
            lines[n] = re.sub(r'=\s*"[^"]*"', f'= "{value}"', line, count=1)
            return "\n".join(lines)
    raise ValueError(f"no {name} in [{table}]")


_SEEN: dict[str, tuple[float, list[dict]]] = {}


def cached(root: str, keep: float = 3600.0, fresh: bool = False) -> list[dict]:
    """look(), asked once an hour at most (the UI's Integrations page, opened again and again), unless ``fresh``."""
    got = _SEEN.get(root)
    if got and not fresh and time.time() - got[0] < keep:
        return got[1]
    rows = look(root)
    _SEEN[root] = (time.time(), rows)
    return rows


def main(args: list[str]) -> int:
    """``callboard tool pins``: each pin against its newest release, and with --move the pins moved up to them."""
    root = home.on_path()
    if args[:1] not in ([], ["--move"]) or len(args) > 2:
        print("usage: callboard tool pins [--move [<tool>]]", file=sys.stderr)
        return 2
    only = args[1] if len(args) == 2 else ""
    rows = look(root, only)
    if only and not rows:
        print(f"no [{only}] in {path(root)}", file=sys.stderr)
        return 2
    moved = 0
    for r in rows:
        said = (r["error"] and f"couldn't ask: {r['error']}") or (f"{r['newest']} out ({r['step']})" if r["step"] else "current")
        print(f"  {r['name']:<12} {r['version']:<10} {said}")
        if args[:1] == ["--move"] and r["step"] and (only or r["step"] != "major"):
            try:
                file = move(root, r["id"], r["newest"])
            except (OSError, ValueError) as e:   # (a new version that doesn't start with the project's settings: left, and why said)
                print(f"    not moved to {r['newest']}: {e}")
                continue
            print(f"    moved to {r['newest']} in {os.path.relpath(file, root)}")
            moved += 1
    if args[:1] == ["--move"]:
        print(f"{moved} moved" + ("" if only else " (a major release is moved by name: --move <tool>)"))
    return 0


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool pins", options=("--move", "--start="))
    sys.exit(started(sys.argv[2]) if sys.argv[1:2] == ["--start"] and len(sys.argv) == 3 else main(sys.argv[1:]) if _rc is None else _rc)
