"""The Node a project asks for, and where on this computer one is: what callboard runs the project's own Node code with
(callboard/unittests.py's npm test) instead of whatever Node is first on the PATH, and what the Environment block
(callboard/envcheck.py) says of it.

A project asks in the files Node's version managers read, the first found taken:

* ``.nvmrc`` (nvm, fnm): "24", "v24.11.1", "lts/krypton"…
* ``.node-version`` (fnm, nodenv, n, asdf with legacy files): the same
* ``.tool-versions`` (asdf, mise): its ``nodejs`` (or ``node``) line
* package.json's ``volta.node`` (Volta): a version
* package.json's ``engines.node``: a semver range, ">=24", "^24.1", "22 || 24"…

A bare version is that version and any later one of its line ("24": 24.x; "24.11": 24.11.x; "24.11.1": that one, else
the newest 24.x, said as near). "lts/*", "node", "stable" and the like ask for no line in particular: no pin.

The Nodes looked for: the PATH's, then each version manager's installs (nvm, fnm, Volta, asdf, mise, n, nodenv) and
Homebrew's (node, node@N). The PATH's wins wherever it does; else the newest that does. Its folder (node, and npm
beside it) goes first on the PATH the project's code runs with (``env``).

    from callboard import nodever
    got = nodever.pick(root)      # None: the project asks for no Node
    got.ok, got.version, got.said, got.fix
"""

import functools
import glob
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field

Version = tuple[int, int, int]

# (Node's LTS lines by codename, as nvm's lts/<name> says one: the lines that have one so far)
LTS = {"argon": 4, "boron": 6, "carbon": 8, "dubnium": 10, "erbium": 12, "fermium": 14, "gallium": 16, "hydrogen": 18, "iron": 20, "jod": 22, "krypton": 24}
FILES = (".nvmrc", ".node-version", ".tool-versions")


@dataclass
class Wanted:
    """What a project asks for: ``spec`` as written ("24", ">=24"), where (``source``: ".nvmrc", "package.json engines"),
    and the ranges it takes (each [low, high): any one of them)."""
    spec: str
    source: str
    ranges: list[tuple[Version, Version]]
    exact: Version | None = None   # (a whole version named alone: that one first, else its line's newest — said as near)


@dataclass
class Picked:
    """The Node for a project: ``version`` and ``folder`` (its bin: "" where it's the PATH's own already, or none does),
    whether one does (``ok``), and ``near`` where it's of the line of an exact version asked for and not that one."""
    wanted: Wanted
    version: Version | None = None
    folder: str = ""
    ok: bool = False
    near: bool = False
    path_version: Version | None = None   # (the PATH's Node, what runs without this)
    found: list[tuple[Version, str]] = field(default_factory=list)
    path_broken: str = ""   # (the PATH's Node where it's there and can't run: why, as it said it)

    @property
    def said(self) -> str:
        """What it runs on, as a result line says it: "Node 24.11.1 (.nvmrc: 24)"."""
        if not self.version:
            return ""
        return f"Node {dotted(self.version)} ({self.wanted.source}: {self.wanted.spec}" + (", the nearest here" if self.near else "") + ")"

    @property
    def why(self) -> str:
        """Where none does: why, with what to install ("" where one does)."""
        if self.ok:
            return ""
        have = (f"this computer's Node is {dotted(self.path_version)}" if self.path_version else
                f"this computer's Node can't run ({self.path_broken})" if self.path_broken else "Node isn't on the PATH")
        others = sorted({dotted(v) for v, _ in self.found if v != self.path_version})
        also = f" (also here: {', '.join(others)})" if others else ""
        return f"the project asks for Node {self.wanted.spec} ({self.wanted.source}), and {have}{also}: {self.fix}"

    @property
    def fix(self) -> str:
        """What installs a Node the project takes: callboard install-missing, with Homebrew's node@N, where there's
        Homebrew (callboard/setup.py), else nvm's."""
        line = major_of(self.wanted)
        if shutil.which("brew"):
            return f"'callboard install-missing' puts it here (Homebrew's node@{line})" if line else "install a Node it takes"
        return f"'nvm install {line}' puts it here" if line else "install a Node it takes"


def dotted(v: Version | None) -> str:
    """A version as it's written ("24.11.1"); "?" where there's none."""
    return ".".join(map(str, v)) if v else "?"


def parse_version(text: str) -> tuple[int, ...]:
    """A version's numbers as written ("v24.11" → (24, 11)); () where it isn't one."""
    m = re.fullmatch(r"\s*[v=]?\s*(\d+)(?:\.(\d+|[xX*]))?(?:\.(\d+|[xX*]))?(?:[-+][\w.]*)?\s*", text)
    if not m:
        return ()
    out: list[int] = []
    for part in m.groups():
        if part is None or not part.isdigit():
            break
        out.append(int(part))
    return tuple(out)


def _bounds(parts: tuple[int, ...]) -> tuple[Version, Version]:
    """The versions a partial version covers: (24,) → [24.0.0, 25.0.0); () → all."""
    if not parts:
        return (0, 0, 0), (sys.maxsize, 0, 0)
    p = (*parts, 0, 0)
    low: Version = (p[0], p[1], p[2])
    if len(parts) >= 3:
        return low, (p[0], p[1], p[2] + 1)
    up = list(parts)
    up[len(up) - 1] += 1   # (the last part said, one on: 24 → 25, 24.11 → 24.12)
    up += [0, 0]
    return low, (up[0], up[1], up[2])


def _comparator(op: str, parts: tuple[int, ...]) -> tuple[Version, Version]:
    low, high = _bounds(parts)
    top: Version = (sys.maxsize, 0, 0)
    if op in ("", "="):
        return low, high
    if op == ">=":
        return low, top
    if op == ">":
        return high, top
    if op == "<":
        return (0, 0, 0), low
    if op == "<=":
        return (0, 0, 0), high
    if op == "~":   # (~24.1.2: 24.1.x from it; ~24: 24.x)
        return low, (_bounds(parts[:2])[1] if len(parts) >= 2 else high)
    if op == "^":   # (^24.1.2: 24.x from it; ^0.3.1: 0.3.x from it)
        lead = next((i for i, n in enumerate(parts) if n != 0), len(parts) - 1)
        return low, _bounds(parts[:lead + 1])[1]
    return low, high


def semver_ranges(spec: str) -> list[tuple[Version, Version]] | None:
    """npm's semver range (``engines.node``'s) as [low, high) ranges, any one of them taking a version; None where it
    can't be read."""
    out: list[tuple[Version, Version]] = []
    for said_alt in spec.split("||"):
        alt = said_alt.strip()
        if alt in ("", "*", "x", "X", "latest"):
            out.append(_bounds(()))
            continue
        hyphen = re.fullmatch(r"(\S+)\s+-\s+(\S+)", alt)
        if hyphen:
            a, b = parse_version(hyphen.group(1)), parse_version(hyphen.group(2))
            if not a or not b:
                return None
            out.append((_bounds(a)[0], _bounds(b)[1]))
            continue
        low, high = (0, 0, 0), (sys.maxsize, 0, 0)
        said = re.findall(r"(>=|<=|>|<|=|\^|~>?|)\s*(v?[\dxX*][\w.*+-]*)", alt)
        if not said:
            return None
        for op, ver in said:
            parts = parse_version(ver)
            if not parts and ver not in ("x", "X", "*"):
                return None
            lo, hi = _comparator("~" if op == "~>" else op, parts)
            low, high = max(low, lo), min(high, hi)
        out.append((low, high))
    return out


def _alias(text: str) -> tuple[int, ...] | None:
    """A version manager's file's version: its numbers, (N,) for an LTS codename, () for one that pins no line
    ("lts/*", "node", "stable", "system"); None where it isn't one at all."""
    word = text.strip().lower()
    if word.startswith("lts/"):
        line = LTS.get(word[4:])
        return (line,) if line else ()
    if word in ("node", "stable", "latest", "current", "system", "lts", "*"):
        return ()
    parts = parse_version(word)
    return parts or None


def _first_line(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as fh:
            for raw in fh:
                line = raw.split("#", 1)[0].strip()
                if line:
                    return line
    except (OSError, UnicodeDecodeError):
        pass
    return ""


def _package(root: str) -> dict:
    try:
        with open(os.path.join(root, "package.json"), encoding="utf-8") as fh:
            got = json.load(fh)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError, UnicodeDecodeError):
        return {}


def _pinned(spec: str, source: str) -> Wanted | None:
    parts = _alias(spec)
    if not parts:
        return None
    exact = parts if len(parts) == 3 else None
    return Wanted(spec, source, [_bounds(parts if not exact else parts[:1])], exact=(exact[0], exact[1], exact[2]) if exact else None)


def wanted(root: str) -> Wanted | None:
    """The Node the project at ``root`` asks for, the first of its files that says one (the order above); None where none does."""
    for name in FILES:
        path = os.path.join(root, name)
        if not os.path.isfile(path):
            continue
        if name == ".tool-versions":
            try:
                with open(path, encoding="utf-8") as fh:
                    lines = [x.split("#", 1)[0].split() for x in fh]
            except (OSError, UnicodeDecodeError):
                lines = []
            spec = next((x[1] for x in lines if len(x) >= 2 and x[0] in ("nodejs", "node")), "")
        else:
            spec = _first_line(path)
        if spec and (got := _pinned(spec, name)):
            return got
    pkg = _package(root)
    volta = pkg.get("volta")
    if isinstance(volta, dict) and isinstance(volta.get("node"), str) and (got := _pinned(volta["node"], "package.json volta")):
        return got
    engines = pkg.get("engines")
    spec = engines.get("node") if isinstance(engines, dict) else None
    if isinstance(spec, str) and spec.strip():
        ranges = semver_ranges(spec)
        if ranges and ranges != [_bounds(())]:
            return Wanted(spec.strip(), "package.json engines", ranges)
    return None


def takes(w: Wanted, v: Version) -> bool:
    """Whether a Node of version ``v`` is one the project asks for."""
    return any(low <= v < high for low, high in w.ranges)


def major_of(w: Wanted) -> int:
    """The line to install for it: the newest line a range takes that's bounded, else the lowest it takes."""
    lines = [high[0] - (1 if high[1:] == (0, 0) else 0) for _, high in w.ranges if high[0] != sys.maxsize]
    if lines:
        return max(lines)
    return min((low[0] for low, _ in w.ranges), default=0)


def run_version(node: str) -> Version | None:
    """A Node's version, as it says it; None where it can't run."""
    return probe(node)[0]


@functools.cache
def probe(node: str) -> tuple[Version | None, str]:
    """A Node run and asked its version: (the version, "") where it runs; (None, why it couldn't: the first thing it
    said, "Library not loaded: …/libsimdjson.36.dylib" for a Homebrew Node whose libraries were taken from under it)."""
    from callboard import checks  # (the check tools' shared way to run a command: it only asks the Node its version)
    try:
        got = checks.call([node, "--version"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, str(e) or type(e).__name__
    parts = parse_version(got.stdout.strip()) if got.returncode == 0 else ()
    if not parts:
        said = next((x.strip() for x in (got.stderr or got.stdout or "").splitlines() if x.strip()), "")
        return None, re.sub(r"^dyld\[\d+\]:\s*", "", said)[:200] or f"exit {got.returncode}"
    p = (*parts, 0, 0)
    return (p[0], p[1], p[2]), ""


def path_broken() -> tuple[str, str]:
    """The PATH's Node where it's there and can't run: (its path, why); ("", "") where it runs, or there's none."""
    on_path = shutil.which("node")
    if not on_path:
        return "", ""
    v, why = probe(on_path)
    return ("", "") if v else (on_path, why)


def brew_formula(node: str) -> str:
    """The Homebrew formula a Node is from ("node", "node@24"), read from where it really is (its Cellar); "" where
    it isn't Homebrew's."""
    m = re.search(r"/Cellar/(node(?:@\d+)?)/", os.path.realpath(node))
    return m.group(1) if m else ""


def repair(node: str) -> str:
    """What makes a Node that can't run run again: Homebrew's reinstall of its formula where it's Homebrew's, else
    "reinstall it"."""
    formula = brew_formula(node)
    return f"'brew reinstall {formula}' mends it" if formula else "reinstall it, or take it off the PATH"


def clear() -> None:
    """Forget what's been found (after an install): the next pick looks again."""
    installs.cache_clear()
    probe.cache_clear()


def _named(folder: str) -> Version | None:
    """The version a version manager's folder is named for ("v24.11.1", "24.11.1"); None where it names no whole one."""
    parts = parse_version(os.path.basename(folder.rstrip(os.sep)))
    return (parts[0], parts[1], parts[2]) if len(parts) == 3 else None


def _homes() -> list[tuple[str, str]]:
    """Where each version manager and Homebrew keep their Nodes: (a glob of the folders named by version, the bin under
    one), from their own settings where they're set, else their defaults."""
    home = os.path.expanduser("~")
    env = os.environ.get
    xdg = env("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    fnm = [env("FNM_DIR") or "", os.path.join(xdg, "fnm"), os.path.join(home, "Library", "Application Support", "fnm"), os.path.join(home, ".fnm")]
    out = [(os.path.join(env("NVM_DIR") or os.path.join(home, ".nvm"), "versions", "node", "*"), "bin"),
           *[(os.path.join(f, "node-versions", "*"), os.path.join("installation", "bin")) for f in fnm if f],
           (os.path.join(env("VOLTA_HOME") or os.path.join(home, ".volta"), "tools", "image", "node", "*"), "bin"),
           (os.path.join(env("ASDF_DATA_DIR") or os.path.join(home, ".asdf"), "installs", "nodejs", "*"), "bin"),
           (os.path.join(env("MISE_DATA_DIR") or os.path.join(xdg, "mise"), "installs", "node", "*"), "bin"),
           (os.path.join(env("NODENV_ROOT") or os.path.join(home, ".nodenv"), "versions", "*"), "bin"),
           (os.path.join(env("N_PREFIX") or "/usr/local", "n", "versions", "node", "*"), "bin")]
    brews = [env("HOMEBREW_PREFIX") or "", "/opt/homebrew", "/usr/local", "/home/linuxbrew/.linuxbrew"]
    out += [(os.path.join(b, "opt", n), "bin") for b in dict.fromkeys(x for x in brews if x) for n in ("node", "node@*")]
    return out


@functools.cache
def installs() -> tuple[tuple[Version, str], ...]:
    """Every Node found on this computer: (version, its bin folder), the PATH's first, each folder once."""
    seen: dict[str, Version] = {}
    on_path = shutil.which("node")
    if on_path and (v := run_version(on_path)):
        seen[os.path.dirname(on_path)] = v
    for pattern, sub in _homes():
        for folder in sorted(glob.glob(pattern)):
            binary = os.path.join(folder, sub, "node")
            bin_ = os.path.dirname(binary)
            if bin_ in seen or not os.access(binary, os.X_OK):
                continue
            v = _named(folder) or run_version(binary)   # (Homebrew's node@24 names only its line: asked)
            if v:
                seen[bin_] = v
    return tuple((v, f) for f, v in seen.items())


def pick(root: str) -> Picked | None:
    """The Node for the project at ``root``: None where it asks for none (the PATH's runs, as ever)."""
    w = wanted(root)
    if w is None:
        return None
    found = list(installs())
    on_path = shutil.which("node")
    path_bin = os.path.dirname(on_path) if on_path else ""
    path_v = next((v for v, f in found if f == path_bin), None) if path_bin else None
    got = Picked(w, path_version=path_v, found=found, path_broken=path_broken()[1])
    if w.exact:
        same = [(v, f) for v, f in found if v == w.exact and (f == path_bin or _runs(f))]
        if same:
            v, f = next(((v, f) for v, f in same if f == path_bin), same[0])
            got.version, got.folder, got.ok = v, "" if f == path_bin else f, True
            return got
    found = [(v, f) for v, f in found if f == path_bin or _runs(f)]   # (one named for its version but that can't run: none)
    fits = [(v, f) for v, f in found if takes(w, v)]
    if not fits:
        return got
    if path_v and path_v in [v for v, _ in fits] and not w.exact:
        got.version, got.ok = path_v, True
        return got
    v, f = max(fits, key=lambda x: (x[0], x[1] == path_bin))
    got.version, got.folder, got.ok, got.near = v, "" if f == path_bin else f, True, bool(w.exact)
    return got


def _runs(folder: str) -> bool:
    """Whether the Node in ``folder`` (its bin) runs: asked, not taken from its folder's name."""
    return probe(os.path.join(folder, "node"))[0] is not None


def on(cmd: list[str], got: Picked | None) -> list[str]:
    """A command that starts with Node's own node, npm or npx (a check tool's, c8's: found on callboard's own PATH),
    started with the picked Node's instead, so the project's Node runs it and not whatever Node is first on the PATH."""
    if not got or not got.folder or not cmd or os.path.basename(cmd[0]) not in ("node", "npm", "npx"):
        return cmd
    return [os.path.join(got.folder, os.path.basename(cmd[0])), *cmd[1:]]


def env(base: dict[str, str], got: Picked | None) -> dict[str, str]:
    """``base`` with the picked Node's folder first on its PATH (as it is where there's none to put there)."""
    if not got or not got.folder:
        return base
    out = dict(base)
    out["PATH"] = os.pathsep.join([got.folder, *[p for p in (base.get("PATH") or "").split(os.pathsep) if p and p != got.folder]])
    return out
