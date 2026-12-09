"""What a setting can be, found in the project: the values a setting tagged ``detect`` (callboard/policy.py's Setting)
is offered on the Integrations page, each with where it was found, so it's picked rather than typed. One style for
every such setting, the same detectors for every kind that has them.

    finds(cfg, root)    {integration id: {setting: Finds as JSON}}, for each integration's settings that say ``detect``
                        and that its command runs (a tool's option only where that tool runs)
    DETECTORS           the detectors by name: each (root, table) → Finds (``table``: the integration's settings as its
                        file says them, for a detector that reads another one: the previews' Dockerfile)

A value found is ``strong`` where it's very likely one the setting wants (a test class that skips without a tool the
image builds): the page raises it as new until it's used or ignored ([ignored] in callboard.toml: ``ignored``). A weak
one is only offered. ``known`` is every value the project has of the kind (every test class, every ARG): a value the
setting uses that isn't among them is said to be gone (a class renamed, a typo). ``unset`` is what the tool takes by
itself where the setting isn't said: nothing found among it is new.

Nothing here writes anything, runs anything or asks the network: the files are read as they are, once a read
(callboard/memo.py).
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from callboard import memo

SKIP = (".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build")   # (folders nothing of the project's own is read from)
IGNORED = "ignored"   # (callboard.toml's table of what each integration's settings were offered and turned down: [ignored.<id>] <setting> = [...])


@dataclass(frozen=True)
class Found:
    """A value a setting could take, and where it was found."""
    value: str           # the value as the setting is matched on ("rsync", "LiveSyncthingTests", "NODE_TAG", "SYNCTHING_LIVE")
    why: str             # where it was found, in a few words
    strong: bool = True  # raised as new until it's used or ignored; weak: offered only
    use: str = ""        # what the setting is given when it's picked, where that isn't the value ("NAME=", "ffmpeg: ARG … from <url>")


@dataclass
class Finds:
    """What a detector found for one setting."""
    found: list[Found] = field(default_factory=list)
    known: list[str] | None = None   # every value of the kind in the project: a used one outside it is gone; None: can't be told
    unset: list[str] = field(default_factory=list)   # what holds where the setting isn't said (found by the tool itself, or its default)
    match: str = "item"   # how a used item is matched with a value: item (the whole of it), name (what's before its = or :)
    says: str = ""        # one line under the field: what was looked at ("3 classes that skip without ffmpeg or MKVToolNix")


def key_of(item: str, match: str) -> str:
    """What of a setting's item a value is matched with: the item itself, or its name (NAME=value, "name: …")."""
    return re.split(r"[=:]", item, maxsplit=1)[0].strip() if match == "name" else item.strip()


def plural(n: int, one: str, many: str = "") -> str:
    """A count with its noun: "1 class", "2 classes"."""
    return f"{n} {one if n == 1 else (many or one + 's')}"


# ---------------------------------------------------------------- the project's files
def _walk(root: str, depth: int = 3):
    """The project's folders (``depth`` down at most), each (path from the root, its files): never what's skipped or hidden."""
    for base, dirs, files in os.walk(root):
        rel = os.path.relpath(base, root).replace(os.sep, "/")
        level = 0 if rel == "." else rel.count("/") + 1
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith(".")) if level < depth else []
        yield ("" if rel == "." else rel), sorted(files)


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


@memo.kept
def dockerfiles(root: str) -> list[str]:
    """The project's Dockerfiles, as paths from it: Dockerfile, Dockerfile.<x>, <x>.Dockerfile (two folders down at most)."""
    return [f"{rel}/{f}" if rel else f for rel, files in _walk(root, 2) for f in files
            if f == "Dockerfile" or f.startswith("Dockerfile.") or f.lower().endswith(".dockerfile")]


@dataclass
class Stage:
    """One stage of a Dockerfile: the image it's FROM, its name, and its instructions (continued lines joined)."""
    image: str
    name: str
    lines: list[str] = field(default_factory=list)


def _instructions(text: str) -> list[str]:
    """A Dockerfile's instructions, each on one line (a line ending in \\ joined with the next; comments dropped)."""
    out, cur = [], ""
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        cur += line.rstrip()
        if cur.endswith("\\"):
            cur = cur[:-1] + " "
            continue
        if cur.strip():
            out.append(cur.strip())
        cur = ""
    if cur.strip():
        out.append(cur.strip())
    return out


@memo.kept
def parsed(path: str) -> tuple[dict[str, str], list[Stage]]:
    """A Dockerfile read: its ARGs (each name and default, every stage's and the global ones) and its stages in order."""
    args: dict[str, str] = {}
    stages: list[Stage] = []
    for ins in _instructions(_read(path)):
        word, _, rest = ins.partition(" ")
        word = word.upper()
        if word == "FROM":
            parts = [p for p in rest.split() if not p.startswith("--")]
            stages.append(Stage(parts[0] if parts else "", parts[2] if len(parts) > 2 and parts[1].lower() == "as" else ""))
        elif word == "ARG":
            for a in rest.split():
                name, _, default = a.partition("=")
                if re.fullmatch(r"\w+", name) and (name not in args or default):
                    args[name] = default.strip("\"'")
        if stages:
            stages[-1].lines.append(ins)
    return args, stages


def _arg_of(image: str, repo: str) -> str:
    """The ARG an image's tag is taken from where it's ``repo``:${ARG} (python:${PYTHON_TAG} → PYTHON_TAG); "" otherwise."""
    m = re.fullmatch(rf"(?:docker\.io/)?(?:library/)?{re.escape(repo)}:\$\{{?(\w+)\}}?(?:@.*)?", image)
    return m.group(1) if m else ""


@memo.kept
def image_tools(path: str) -> tuple[set[str], set[str]]:
    """What the image a Dockerfile makes has that its base hasn't, by name, lower case: (what it builds or pins — the
    programs its last stage copies in from another stage or installs into a bin folder, and the tools pinned by an ARG
    it reads: ARG MKVTOOLNIX → mkvtoolnix —, and every package it installs besides). The packages it takes out again
    aren't among them."""
    _, stages = parsed(path)
    if not stages:
        return set(), set()
    built: set[str] = set()
    installed: set[str] = set()
    gone: set[str] = set()
    for ins in stages[-1].lines:
        word, _, rest = ins.partition(" ")
        word = word.upper()
        if word == "COPY" and "--from=" in rest:
            paths = [p for p in rest.split() if not p.startswith("--")][:-1]
            built |= {os.path.basename(p.rstrip("/")).lower() for p in paths if p}
        elif word == "ARG":
            built |= {a.partition("=")[0].lower() for a in rest.split()}
        elif word == "RUN":
            for m in re.finditer(r"apt-get (?:-\S+ )*install\s+([^;&|]+)", rest):
                installed |= {w.split("=")[0].strip("\"'").lower() for w in m.group(1).split() if not w.startswith("-")}
            for m in re.finditer(r"apt-get (?:-\S+ )*(?:purge|remove)\s+([^;&|]+)", rest):
                gone |= {w.lower() for w in m.group(1).split() if not w.startswith("-")}
            for m in re.finditer(r"(?:^|[;&|]\s*)install\s+((?:[^\s;&|]+\s+){1,6}?)/usr/(?:local/)?bin/", rest):
                built |= {os.path.basename(w.strip("\"'")).lower() for w in m.group(1).split() if not w.startswith("-") and not w.isdigit()}
    keep = lambda names: {t for t in names - gone if t and "$" not in t}   # noqa: E731
    return keep(built), keep(installed | built)


# ---------------------------------------------------------------- the tests
@memo.kept
def test_files(root: str) -> list[str]:
    """The project's Python test files, as paths from it: test*.py in its tests folders and at its top (the shared
    tests callboard copies in, tests/callboard_*, aren't the project's own)."""
    return [f"{rel}/{f}" if rel else f for rel, files in _walk(root, 3)
            if (rel == "" or rel.split("/")[0] in ("tests", "test")) and not re.search(r"(^|/)callboard_", rel)
            for f in files if f.startswith("test") and f.endswith(".py")]


@dataclass
class TestClass:
    """A test class, and what it skips on: each skip's condition and what it says."""
    name: str
    skips: list[str] = field(default_factory=list)


SKIP_CALL = re.compile(r"(?:unittest\.)?skip(?:If|Unless)\((.{0,240}?)\)\s*$|self\.skipTest\((.{0,240}?)\)\s*$|pytest\.mark\.skipif\((.{0,240}?)\)\s*$", re.M)


@memo.kept
def test_classes(root: str) -> list[TestClass]:
    """Every test class of the project's tests (a top-level class whose name ends or starts with Test), with its skips:
    the decorators and skipTest calls in it, and a guard just before a skipTest (``if not shutil.which("ffmpeg"):``)."""
    out = []
    for rel in test_files(root):
        parts = re.split(r"(?m)^class (\w+)\b", _read(os.path.join(root, rel)))
        for i in range(1, len(parts), 2):
            name, body = parts[i], parts[i + 1]
            if not (name.endswith("Tests") or name.endswith("Test") or name.startswith("Test")):
                continue
            # (the decorators just above the class are the end of the part before it)
            above = parts[i - 1][-600:].rsplit("\n\n", 1)[-1]
            skips = [next(g for g in m.groups() if g is not None) for m in SKIP_CALL.finditer(above + "\n" + body)]
            for m in re.finditer(r"(?m)^\s*if\b(.{0,200}):\s*\n\s*self\.skipTest\(", body):
                skips.append(m.group(1))
            out.append(TestClass(name, skips))
    return out


ENV_READ = re.compile(r"""os\.(?:environ\.get|getenv)\(\s*["'](\w+)["']|os\.environ\[\s*["'](\w+)["']\s*\]""")
NOT_ENV = {"PATH", "HOME", "TMPDIR", "TMP", "TEMP", "PWD", "USER", "LANG", "LC_ALL", "SHELL", "TERM", "CI", "PYTHONPATH", "VIRTUAL_ENV"}


@memo.kept
def test_env(root: str) -> list[str]:
    """The environment variables the project's tests read, in the order first read (never the computer's own: PATH, HOME…)."""
    seen: dict[str, None] = {}
    for rel in test_files(root):
        for m in ENV_READ.finditer(_read(os.path.join(root, rel))):
            name = m.group(1) or m.group(2)
            if name not in NOT_ENV:
                seen[name] = None
    return list(seen)


# ---------------------------------------------------------------- the previews (callboard/previews.py, previewsimage.py)
def _image(root: str, table: dict) -> str:
    """The previews' Dockerfile, as its file says it, where that's there; "" otherwise."""
    rel = str(table.get("image") or "").strip()
    return rel if rel and os.path.isfile(os.path.join(root, rel)) else ""


def found_image(root: str, table: dict) -> Finds:
    """The image setting's values: the project's Dockerfiles, a python one's last stage the likeliest."""
    files = dockerfiles(root)
    out = []
    for rel in files:
        _, stages = parsed(os.path.join(root, rel))
        last = stages[-1].image if stages else ""
        py = last.startswith(("python:", "docker.io/library/python:", "library/python:"))
        out.append(Found(rel, f"its last stage is FROM {last}" if last else "no FROM", strong=py))
    return Finds(out, known=files, says=plural(len(files), "Dockerfile") + " in the project" if files else "no Dockerfile in the project")


def _from_arg(root: str, table: dict, repo: str, default: str = "") -> Finds:
    rel = _image(root, table)
    if not rel:
        return Finds(says="the image's Dockerfile isn't set")
    args, stages = parsed(os.path.join(root, rel))
    out = []
    for st in stages:
        a = _arg_of(st.image, repo)
        if a and a not in {f.value for f in out}:
            out.append(Found(a, f"FROM {repo}:${{{a}}}" + (f", now {args.get(a, '').split('@')[0]}" if args.get(a) else ""), strong=True))
    return Finds(out, known=sorted(args), unset=[default] if default else [],
                 says=(f"in {rel}: " + ", ".join(f"FROM {repo}:${{{f.value}}}" for f in out)) if out else f"no FROM {repo}:${{…}} in {rel}")


def found_python_arg(root: str, table: dict) -> Finds:
    """The python_arg setting's values: the ARGs the image's Dockerfile puts in a FROM python:${…}."""
    return _from_arg(root, table, "python", "PYTHON_TAG")


def found_node_arg(root: str, table: dict) -> Finds:
    """The node_arg setting's values: the ARGs the image's Dockerfile puts in a FROM node:${…}."""
    return _from_arg(root, table, "node")


def found_web_packages(root: str, table: dict) -> Finds:
    """The web_packages setting's values: the folders with a package.json, those the image's build copies the likeliest."""
    rel = _image(root, table)
    text = _read(os.path.join(root, rel)) if rel else ""
    folders = [r for r, files in _walk(root, 2) if "package.json" in files]
    out = [Found(f or ".", "its package.json is copied into the image's build" if re.search(rf"(?m)^COPY\b.*\b{re.escape((f + '/') if f else '')}package\.json", text)
                 else "has a package.json", strong=bool(rel) and bool(re.search(rf"(?m)^COPY\b.*\b{re.escape((f + '/') if f else '')}package\.json", text)))
           for f in folders]
    return Finds(out, known=[f or "." for f in folders], says=plural(len(folders), "folder") + " with a package.json")


def found_prereleases(root: str, table: dict) -> Finds:
    """The prereleases setting's values: the packages the tests' requirements and pyproject.toml's dev group name."""
    names: dict[str, str] = {}
    try:
        import tomllib
        with open(os.path.join(root, "pyproject.toml"), "rb") as fh:
            groups = (tomllib.load(fh).get("dependency-groups") or {})
        for item in groups.get("dev") or []:
            m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", item) if isinstance(item, str) else None
            if m:
                names.setdefault(m.group(1), "pyproject.toml's dev group")
    except (OSError, ValueError):
        pass
    from callboard import previews
    for rel in (*previews.REQUIREMENTS, "requirements.txt"):
        for line in _read(os.path.join(root, rel)).splitlines():
            m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", line)
            if m and not line.lstrip().startswith(("#", "-")):
                names.setdefault(m.group(1), rel)
    out = [Found(n, f"in {where}", strong=False) for n, where in names.items()]
    return Finds(out, says=plural(len(out), "package") + " the tests' requirements name")


def _image_has(root: str, table: dict, every: bool = False) -> set[str]:
    """What the previews' image builds or pins (``every``: and every package it installs besides); nothing where it isn't set."""
    rel = _image(root, table)
    return image_tools(os.path.join(root, rel))[1 if every else 0] if rel else set()


def _words(text: str) -> set[str]:
    return {w.lower() for w in re.findall(r"[A-Za-z][\w.+-]*", text)}


def found_image_tests(root: str, table: dict) -> Finds:
    """The image_tests setting's values: the test classes that skip without a tool the image has."""
    tools = _image_has(root, table)
    classes = test_classes(root)
    out, why = [], set()
    for c in classes:
        hit = sorted({t for s in c.skips for t in _words(s) & tools})
        if hit:
            out.append(Found(c.name, "skips without " + " or ".join(hit)))
            why |= set(hit)
    return Finds(out, known=[c.name for c in classes],
                 says=(plural(len(out), "class", "classes") + (" that skips" if len(out) == 1 else " that skip") + " without " + ", ".join(sorted(why)) + ", which the image has") if out
                 else "no test class skips without a tool the image has" if tools else "the image's Dockerfile isn't set")


def found_host_tests(root: str, table: dict) -> Finds:
    """The host_tests setting's values: the test classes that skip without a service the tests are pointed at."""
    tools = _image_has(root, table)
    env = set(test_env(root))
    classes = test_classes(root)
    out = []
    for c in classes:
        if any(_words(s) & tools for s in c.skips):
            continue   # (one the image has what it needs for: an image test)
        names = sorted({n for s in c.skips for n in re.findall(r"\b[A-Z][A-Z0-9_]{2,}\b", s) if n in env})
        if names:
            out.append(Found(c.name, "skips without " + ", ".join(names) + " (a service on this computer)"))
    return Finds(out, known=[c.name for c in classes], says=plural(len(out), "class", "classes") + (" that skips" if len(out) == 1 else " that skip") + " without a service the tests are pointed at")


OPTIONAL = {   # (the standard library's modules that are there only where Python was built with a library for them)
    "compression.zstd": True, "_zstd": True, "lzma": False, "bz2": False, "zlib": False, "sqlite3": False, "ssl": False, "ctypes": False,
    "readline": False, "curses": False, "tkinter": False, "dbm.gnu": False, "dbm.ndbm": False, "uuid": False,
}


IMPORTS = re.compile(r"(?m)^[ \t]*(?:from[ \t]+([\w.]+)[ \t]+import[ \t]+\(?([\w \t,]+)|import[ \t]+([\w., \t]+))")


def imported(text: str) -> set[str]:
    """The modules a Python file imports, by name (from a import b: a, and a.b)."""
    out: set[str] = set()
    for m in IMPORTS.finditer(text):
        if m.group(1):
            out.add(m.group(1))
            out |= {f"{m.group(1)}.{n.split()[0]}" for n in m.group(2).split(",") if n.strip()}
        else:
            out |= {n.split()[0] for n in m.group(3).split(",") if n.strip()}
    return out


def found_image_imports(root: str, table: dict) -> Finds:
    """The image_imports setting's values: Python's optional modules the project's files import."""
    seen: dict[str, str] = {}
    for rel, files in _walk(root, 3):
        for f in files:
            if f.endswith(".py"):
                for mod in sorted(imported(_read(os.path.join(root, rel, f))) & set(OPTIONAL)):
                    seen.setdefault(mod, f"{rel}/{f}" if rel else f)
    out = [Found(m, f"imported in {where}", strong=OPTIONAL[m]) for m, where in seen.items()]
    return Finds(out, says=plural(len(out), "of Python's optional modules", "of Python's optional modules") + " imported (each needs a library Python is built with)")


DEBIAN = {"mkvmerge": "mkvtoolnix", "mkvextract": "mkvtoolnix", "mkvinfo": "mkvtoolnix", "mkvpropedit": "mkvtoolnix", "ffprobe": "ffmpeg", "ssh": "openssh-client", "xz": "xz-utils", "7z": "p7zip-full", "convert": "imagemagick", "magick": "imagemagick", "dig": "dnsutils"}
NOT_PACKAGES = {"sh", "bash", "python", "python3", "pip", "pip3", "env", "true", "false", "ls", "cat", "tar", "gzip", "perl", "node", "npm", "npx",
                "docker", "colima", "podman", "brew", "uv", "go", "cargo", "swift", "xcrun", "open", "osascript"}


def found_image_packages(root: str, table: dict) -> Finds:
    """The image_packages setting's values: the commands the tests look for that the image hasn't."""
    has = _image_has(root, table, every=True)
    cmds: dict[str, None] = {}
    for rel in test_files(root):
        for m in re.finditer(r"""shutil\.which\(\s*["']([\w.+-]+)["']""", _read(os.path.join(root, rel))):
            cmds[m.group(1)] = None
    out = [Found(DEBIAN.get(c, c), f"the tests look for {c}" + (f" (Debian's {DEBIAN[c]})" if c in DEBIAN else ""))
           for c in cmds if c not in NOT_PACKAGES and c.lower() not in has and DEBIAN.get(c, c) not in has]
    return Finds(out, says=plural(len(out), "command") + " the tests look for that the image hasn't" if _image(root, table) else "the image's Dockerfile isn't set")


def found_image_env(root: str, table: dict) -> Finds:
    """The image_env setting's values: the environment names the tests read."""
    names = test_env(root)
    out = [Found(n, "the tests read it", strong=False, use=n + "=") for n in names]
    return Finds(out, match="name", says=plural(len(out), "name") + " the tests read; picking one asks for its value")


def found_snapshots(root: str, table: dict) -> Finds:
    """The snapshots setting's values: the tools the image's Dockerfile builds from an empty ARG <TOOL>_SOURCE."""
    rel = _image(root, table)
    if not rel:
        return Finds(says="the image's Dockerfile isn't set")
    args, _ = parsed(os.path.join(root, rel))
    out = []
    for a, default in args.items():
        if a.endswith("_SOURCE") and not default:
            tool = a[: -len("_SOURCE")].lower()
            stamp = a[: -len("_SOURCE")] + "_STAMP"
            out.append(Found(tool, f"an empty ARG {a}" + (f" beside {stamp}" if stamp in args else "") + f" in {rel}",
                             use=f"{tool}: ARG {a} from <its snapshot's address>" + (f"; stamp={stamp}" if stamp in args else "")))
    return Finds(out, match="name", says=(plural(len(out), "tool") + " the Dockerfile can build from a source it's given; the address is yours to give") if out
                 else f"no empty ARG <TOOL>_SOURCE in {rel}")


# ---------------------------------------------------------------- the dependencies (callboard/upkeep.py)
def found_requirements(root: str, table: dict) -> Finds:
    """The requirements setting's values: the project's requirements files and pyproject.toml."""
    from callboard import upkeep
    files = upkeep.requirement_files(root)
    return Finds([Found(f, "found by itself", strong=False) for f in files], known=files, unset=files,
                 says=("found: " + ", ".join(files)) if files else "no requirements file or pyproject.toml")


def found_package_files(root: str, table: dict) -> Finds:
    """The package_files setting's values: the project's package.json files."""
    from callboard import upkeep
    files = upkeep.package_files(root)
    return Finds([Found(f, "found by itself", strong=False) for f in files], known=files, unset=files,
                 says=("found: " + ", ".join(files)) if files else "no package.json in the project or one down")


def found_dockerfile(root: str, table: dict) -> Finds:
    """The dockerfile setting's values: the project's Dockerfiles."""
    files = dockerfiles(root)
    return Finds([Found(f, "a Dockerfile", strong=False) for f in files], known=files, unset=["Dockerfile"] if "Dockerfile" in files else [],
                 says=plural(len(files), "Dockerfile") + " in the project")


def found_hold(root: str, table: dict) -> Finds:
    """The hold setting's values: the dependencies the project pins, with what each is pinned at."""
    from callboard import upkeep
    out = []
    for d in upkeep.discover(root):
        try:
            have = d.have()
        except (OSError, ValueError, KeyError, TypeError):
            have = ""
        out.append(Found(d.name, f"pinned at {have}" if have else d.where, strong=False, use=f"{d.name}: {have}" if have else f"{d.name}: "))
    return Finds(out, known=[f.value for f in out], match="name", says=plural(len(out), "dependency", "dependencies") + " the project pins")


# ---------------------------------------------------------------- the translations (callboard/i18n.py)
def found_catalogs(root: str, table: dict) -> Finds:
    """The catalogs setting's values: the folders named i18n or locales that hold .json catalogs."""
    from callboard import i18n
    folders = [rel for rel, files in _walk(root, 4) if os.path.basename(rel) in ("i18n", "locales") and any(f.endswith(".json") for f in files)]
    first = i18n.find_catalogs(root)
    return Finds([Found(f, "a folder of .json catalogs", strong=False) for f in folders], known=folders, unset=[first] if first else [],
                 says=(f"found: {first}" if first else "no folder named i18n or locales with catalogs"))


def found_variants(root: str, table: dict) -> Finds:
    """The variants setting's values: the catalogs of the base language's regions, from the catalogs' folder."""
    from callboard import i18n
    rel = str(table.get("catalogs") or "").strip("/") or i18n.find_catalogs(root)
    base = str(table.get("base") or "en")
    try:
        codes = sorted(f[:-5] for f in os.listdir(os.path.join(root, rel)) if f.endswith(".json")) if rel else []
    except OSError:
        codes = []
    regions = [c for c in codes if c.startswith(base + "-")]
    return Finds([Found(c, f"a catalog of {base}'s", strong=False) for c in regions], known=codes, unset=regions,
                 says=(f"the {base}-… catalogs in {rel}: {', '.join(regions)}" if regions else f"no {base}-… catalog in {rel}") if rel else "no catalogs' folder")


def found_languages(root: str, table: dict) -> Finds:
    """The languages setting's values: the languages the catalogs' folder has a catalog for, the base language first."""
    from callboard import i18n
    rel = str(table.get("catalogs") or "").strip("/") or i18n.find_catalogs(root)
    base = str(table.get("base") or "en")
    try:
        codes = sorted(f[:-5] for f in os.listdir(os.path.join(root, rel)) if f.endswith(".json")) if rel else []
    except OSError:
        codes = []
    offered = [base, *[c for c in codes if c != base]]
    return Finds([Found(c, "the base language" if c == base else f"has a catalog in {rel}", strong=False) for c in offered], unset=offered,
                 says=(f"the catalogs in {rel}: {plural(len(codes), 'language')}" if codes else f"no catalog in {rel}") if rel else "no catalogs' folder")


def found_leftover_scripts(root: str, table: dict) -> Finds:
    """The leftover_scripts setting's values: the scripts the texts are read from that have texts to translate."""
    from callboard import i18n
    rel = str(table.get("catalogs") or "").strip("/") or i18n.find_catalogs(root)
    globs = [str(g) for g in table.get("sources") or []]
    calls = tuple(tuple(str(c) for c in (table.get(name) or default))
                  for name, default in (("text_calls", i18n.TEXT_CALLS), ("marker_calls", i18n.MARKER_CALLS), ("plural_calls", i18n.PLURAL_CALLS)))
    files = i18n.sources(globs, root, os.path.join(root, rel) if rel else "")
    scripts = [os.path.relpath(p, root).replace(os.sep, "/") for p in i18n.text_scripts(files, calls)]
    where = "the sources" if globs else (os.path.dirname(rel) or "the project's top")
    return Finds([Found(s, "has texts to translate", strong=False) for s in scripts], known=scripts, unset=scripts,
                 says=(f"the scripts with texts in {where}: {len(scripts)}" if scripts else f"no script with texts in {where}") if globs or rel else "no catalogs' folder")


# ---------------------------------------------------------------- the looks (callboard/style.py)
def _web(root: str, table: dict) -> str:
    from callboard import style
    return (str(table.get("web") or "").strip("/") or style.find_web(root))


def found_web(root: str, table: dict) -> Finds:
    """The web setting's values: the folders that hold both stylesheets and pages."""
    from callboard import style
    folders = [rel for rel, files in _walk(root, 3) if rel and any(f.endswith(".css") for f in files) and any(f.endswith(".html") for f in files)]
    first = style.find_web(root)
    return Finds([Found(f, "has stylesheets and pages", strong=False) for f in folders], known=folders, unset=[first] if first else [],
                 says=f"found: {first}" if first else "no folder with a stylesheet and a page")


def _web_files(ext: str, what: str) -> Callable[[str, dict], Finds]:
    def found(root: str, table: dict) -> Finds:
        web = _web(root, table)
        try:
            names = sorted(f for f in os.listdir(os.path.join(root, web)) if f.endswith(ext)) if web else []
        except OSError:
            names = []
        return Finds([Found(n, f"in {web}", strong=False) for n in names], known=names, unset=names,
                     says=(f"every {ext} of {web}: {len(names)}" if names else f"no {ext} in {web}") if web else "no web folder")
    found.__doc__ = f"The {what} of the web folder."
    return found


def found_playwright(root: str, table: dict) -> Finds:
    """The playwright setting's values: the folders whose node_modules has Playwright."""
    folders = [rel or "." for rel, _ in _walk(root, 2) if os.path.isdir(os.path.join(root, rel, "node_modules", "playwright"))]
    return Finds([Found(f, "its node_modules has Playwright", strong=False) for f in folders], known=folders, unset=folders[:1],
                 says=plural(len(folders), "folder") + " with Playwright installed")


# ---------------------------------------------------------------- the release (callboard/release.py)
def found_version_also(root: str, table: dict) -> Finds:
    """The version_also setting's values: the files besides the version file that say the project's version."""
    from callboard import policy, release
    try:
        vfile = release.version_file()
        version = release.version_of(_read(vfile)) or ""
    except (OSError, ValueError, policy.ConfigError):
        vfile, version = "", ""
    if not version:
        return Finds(says="the project's version isn't found")
    out = []
    own = os.path.relpath(vfile, root) if vfile else ""
    for rel, files in _walk(root, 3):
        for f in files:
            path = f"{rel}/{f}" if rel else f
            if path == own or not f.endswith((".py", ".js", ".json", ".toml", ".txt", ".cfg", ".yaml", ".yml", ".plist", ".xml", ".gradle", ".swift")):
                continue
            if f in ("package-lock.json", "callboard.toml", "callboard.local.toml") or os.path.getsize(os.path.join(root, path)) > 256_000:
                continue
            if re.search(rf"""(?i)version\W{{0,12}}{re.escape(version)}\b""", _read(os.path.join(root, path))):
                out.append(Found(path, f"says {version}", strong=False))
    return Finds(out, says=plural(len(out), "file") + f" besides {own or 'the version file'} that say {version}")


DETECTORS: dict[str, Callable[[str, dict], Finds]] = {
    "image": found_image, "python_arg": found_python_arg, "node_arg": found_node_arg, "web_packages": found_web_packages,
    "prereleases": found_prereleases, "image_tests": found_image_tests, "host_tests": found_host_tests,
    "image_imports": found_image_imports, "image_packages": found_image_packages, "image_env": found_image_env,
    "snapshots": found_snapshots,
    "requirements": found_requirements, "package_files": found_package_files, "dockerfile": found_dockerfile, "hold": found_hold,
    "catalogs": found_catalogs, "variants": found_variants, "languages": found_languages, "leftover_scripts": found_leftover_scripts,
    "web": found_web, "stylesheets": _web_files(".css", "stylesheets"), "scripts": _web_files(".js", "scripts"),
    "pages": _web_files(".html", "pages"), "playwright": found_playwright,
    "version_also": found_version_also,
}


def finds(cfg: Any, root: str) -> dict[str, dict[str, dict]]:
    """For the page: {integration id: {setting: Finds as JSON}}, each integration's settings that say ``detect``, where
    its command runs their tool. A detector that fails says so in its line, and finds nothing."""
    from callboard import policy
    out: dict[str, dict[str, dict]] = {}
    for i in cfg.integrations(all_=True):
        try:
            sch = policy.options_for(policy.schema(i["kind"]), i["cmd"])
        except (policy.ConfigError, KeyError, ValueError):
            continue
        table = cfg.table(i["id"])
        for name, s in sch.settings.items():
            if not s.detect or s.detect not in DETECTORS:
                continue
            try:
                got = DETECTORS[s.detect](root, table)
            except (OSError, ValueError, KeyError, TypeError, re.error) as e:
                got = Finds(says=f"couldn't be looked for: {e}")
            out.setdefault(i["id"], {})[name] = asdict(got)
    return out


def ignored(data: dict) -> dict[str, dict[str, list[str]]]:
    """[ignored] as a file says it: {integration id: {setting: [values turned down]}}."""
    got = data.get(IGNORED)
    return got if isinstance(got, dict) else {}


def check_ignored(got: Any) -> str:
    """What's wrong with an [ignored] table as written ("" when nothing): a table per integration, each setting a list of words."""
    if not isinstance(got, dict):
        return f"[{IGNORED}]: a table for each integration, each of its settings a list of the values turned down"
    for id_, t in got.items():
        if not isinstance(t, dict) or any(not isinstance(v, list) or any(not isinstance(x, str) for x in v) for v in t.values()):
            return f"[{IGNORED}.{id_}]: each setting a list of the values turned down ([\"openssl\"])"
    return ""


def laid_ignored(under: Any, over: Any) -> dict:
    """Two files' [ignored] together: what either turned down."""
    out: dict[str, dict[str, list[str]]] = {}
    for got in (under, over):
        for id_, t in (got if isinstance(got, dict) else {}).items():
            for name, values in (t if isinstance(t, dict) else {}).items():
                have = out.setdefault(id_, {}).setdefault(name, [])
                have += [v for v in (values if isinstance(values, list) else []) if v not in have]
    return out
