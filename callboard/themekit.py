#!/usr/bin/env python3
"""The theme kit: Dionysus's themes (Classic and Dionysus, light and dark) as the dev apps wear them, one copy each.

    callboard tool themekit sync <folder> [--from <Dionysus checkout>] [--rev <commit>] [--theme <id>] [--mode <mode>] [--decor off]
    callboard tool themekit check [<folder>] [--from <Dionysus checkout>]

The themes are Dionysus's (plexcache/themes.py, with its stylesheet, the script that draws the decorations and the
fonts): it is their one source, and its style guide holds them. Callboard's UI and Ghostlight's page wear them too, each
from a copy it ships (so neither needs Dionysus beside it): the kit, written into a folder of the project by ``sync``
and never edited by hand.

What's in the kit, made from Dionysus's committed code (``--rev``, HEAD unless said: work not yet committed there, and
so not yet through its style guide, stays out):

* ``themes.css``: every theme's colours and fonts (themes.py's css()), each look under
  ``:root[data-theme="<id>"][data-mode="light" | "dark"]``;
* ``theme.js``: the script that picks the look before the page draws (themes.py's script()), its default the dev apps'
  (``--theme`` classic, ``--mode`` auto) where the app's is Dionysus and light; a choice made on the page still wins.
  ``--decor off``: it loads nothing to draw the Dionysus theme's decorations (vines, film, grapes, spots), for a page
  that doesn't wear the app's stylesheet they're drawn with (Ghostlight's): that theme is its colours and fonts there;
* ``fonts.css``: the fonts' @font-face rules (app.css's), for a page that doesn't wear the app's stylesheet;
* ``themes.json``: the same themes as data (each look's every colour, the fonts, the decorations, the defaults), for a
  page that builds its own picker or a project in another language;
* ``static/``: the app's stylesheet (app.css, for a page that wears the app's parts as well as its colours), decor.js
  and the fonts with their licences (web/fonts);
* ``manifest.json``: where it was made from (the commit) and each file's SHA-256.

``check`` says whether a project's kit is as ``sync`` wrote it (a file edited, added or gone: run sync again), and,
where the Dionysus checkout is found, whether its committed themes have moved on since (run sync and commit what
changed); with no folder, every kit in the project (a folder with a kit's manifest.json). The checkout: ``--from``, else
$CALLBOARD_THEMES_FROM, else Dionysus-Media-Server-Manager beside the callboard install. It's an integration of its own
(the catalogue's Theme Kit), held to callboard.toml's rules (SCHEMA: ``edited``, ``behind``) at each gate; outside a
project, a kit edited by hand fails it and one behind Dionysus is a warning. Exit 0 as it should be, else as the
rules' worst level says (1 fail, 4 warn, 3 info), 2 it couldn't be checked.
"""

import hashlib
import importlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import policy  # noqa: E402 — the rules (callboard.toml): what a kit edited by hand or behind is held to
from callboard.progress import counted, result, said, status  # noqa: E402 — the result line every dev tool says, and its counts

# The rules (callboard.toml's [themekit.push] and the other gates): what a kit not as sync wrote it, and one behind
# Dionysus's committed themes, are held as.
SCHEMA = policy.Schema("themekit", "Theme Kit", {
    "edited": policy.Setting("level", "a kit file edited, added or gone by hand since sync wrote it", label="The theme kit was edited by hand"),
    "behind": policy.Setting("level", "Dionysus's committed themes have moved on since the kit was synced", label="The theme kit is behind Dionysus"),
}, "The copies of Dionysus's themes the project ships, as sync wrote them and current with Dionysus.")
UNRULED = {"edited": "fail", "behind": "warn"}   # (a check run outside a project: no callboard.toml to say)

FORMAT = 1
MANIFEST = "manifest.json"
MODES = ("auto", "light", "dark")
DEFAULT = {"theme": "classic", "mode": "auto"}   # (the dev apps' own: the app's is Dionysus, light)
ASSETS = re.compile(r'ASSETS=\{"decor\.js":\[[^\]]*\]\}')   # (what theme.js loads to draw the decorations)
# what the kit is made from, in the Dionysus checkout (the package's __init__ and i18n are what themes.py imports)
SOURCES = ("plexcache/__init__.py", "plexcache/i18n.py", "plexcache/themes.py", "plexcache/web/app.css", "plexcache/web/decor.js",
           "plexcache/web/fonts")
CHECKOUT = "Dionysus-Media-Server-Manager"


class KitError(Exception):
    """A theme kit that can't be made or read: said as it is."""
    pass


def source(given: str = "") -> str:
    """The Dionysus checkout the kit is made from: given, else $CALLBOARD_THEMES_FROM, else beside the callboard install;
    "" where there's none."""
    for path in (given, os.environ.get("CALLBOARD_THEMES_FROM", ""), os.path.join(os.path.dirname(HOME), CHECKOUT)):
        if path and os.path.isfile(os.path.join(path, "plexcache", "themes.py")):
            return os.path.realpath(path)
        if given and path == given:
            raise KitError(f"{given} isn't a Dionysus checkout (no plexcache/themes.py)")
    return ""


def _git(src: str, *args: str) -> bytes:
    got = subprocess.run(["git", "-C", src, *args], capture_output=True, check=False)
    if got.returncode != 0:
        raise KitError(f"git {' '.join(args)}: {got.stderr.decode(errors='replace').strip()}")
    return got.stdout


def _committed(src: str, rev: str, into: str) -> str:
    """Dionysus's files the kit is made from, as they are at ``rev``, unpacked into ``into``; the commit's full id."""
    commit = _git(src, "rev-parse", "--verify", rev + "^{commit}").decode().strip()
    tar = _git(src, "archive", "--format=tar", commit, *SOURCES)
    with tarfile.open(fileobj=io.BytesIO(tar)) as t:
        t.extractall(into, filter="data")
    return commit


def _themes(tree: str):
    """That checkout's plexcache.themes, imported from ``tree`` alone (and put back after, so nothing else sees it)."""
    saved = {k: v for k, v in sys.modules.items() if k == "plexcache" or k.startswith("plexcache.")}
    for k in saved:
        del sys.modules[k]
    sys.path.insert(0, tree)
    try:
        return importlib.import_module("plexcache.themes")
    finally:
        sys.path.remove(tree)
        for k in [k for k in sys.modules if k == "plexcache" or k.startswith("plexcache.")]:
            del sys.modules[k]
        sys.modules.update(saved)


def build(src: str, rev: str = "HEAD", theme: str = DEFAULT["theme"], mode: str = DEFAULT["mode"], decor: bool = True) -> tuple[dict[str, bytes], dict]:
    """The kit made from the Dionysus checkout ``src`` at ``rev``: {its path in the kit: its bytes}, manifest.json
    with them, and the manifest. ``decor`` False: its theme.js loads nothing to draw the decorations."""
    if mode not in MODES:
        raise KitError(f"the mode is one of {', '.join(MODES)}, not {mode}")
    with tempfile.TemporaryDirectory() as tree:
        commit = _committed(src, rev, tree)
        themes = _themes(tree)
        if theme not in themes.BUILT_IN_IDS:
            raise KitError(f"the theme is one of {', '.join(themes.BUILT_IN_IDS)}, not {theme}")
        script = themes.script(None)
        sel = json.dumps({"theme": theme, "mode": mode}, separators=(",", ":"))
        picked, n = re.subn(r"SEL=\{[^{}]*\}", lambda _m: "SEL=" + sel, script, count=1)
        if n != 1:
            raise KitError("themes.py's script() has no SEL={…} to give the kit's default theme and mode")
        if not decor:
            picked, n = ASSETS.subn("ASSETS={}", picked, count=1)
            if n != 1:
                raise KitError("themes.py's script() has no ASSETS={\"decor.js\": …} to leave the decorations out of")
        info = {"format": FORMAT, "default": {"theme": theme, "mode": mode}, "decorations": decor, "modes": list(MODES),
                "themes": [{k: t[k] for k in ("id", "name", "fonts", "decor", "light", "dark")} for t in themes.BUILT_IN],
                "colors": themes.COLORS, "fonts": list(themes.FONTS), "decor": themes.DECOR}
        out = {"themes.css": themes.css(None).encode(), "theme.js": picked.encode(),
               "themes.json": (json.dumps(info, indent=1, ensure_ascii=False) + "\n").encode()}
        web = os.path.join(tree, "plexcache", "web")
        for rel in ("app.css", "decor.js"):
            with open(os.path.join(web, rel), "rb") as fh:
                out[f"static/{rel}"] = fh.read()
        faces = re.findall(rb"@font-face\{[^{}]*\}", out["static/app.css"])
        if not faces:
            raise KitError("app.css has no @font-face rules for the fonts")
        out["fonts.css"] = b"\n".join(faces) + b"\n"
        fonts = os.path.join(web, "fonts")
        for name in sorted(os.listdir(fonts)):
            if name.endswith((".woff2", ".txt")):   # (the fonts, and their licences: the OFL asks that they go with them)
                with open(os.path.join(fonts, name), "rb") as fh:
                    out[f"static/fonts/{name}"] = fh.read()
    manifest = {"about": "Dionysus's themes, as the dev apps wear them: written by callboard tool themekit sync. Never edit "
                         "this folder by hand: run sync again.",
                "format": FORMAT, "from": {"repo": CHECKOUT, "commit": commit}, "default": {"theme": theme, "mode": mode}, "decorations": decor,
                "files": {k: hashlib.sha256(v).hexdigest() for k, v in sorted(out.items())}}
    out[MANIFEST] = (json.dumps(manifest, indent=1) + "\n").encode()
    return out, manifest


def present(folder: str) -> dict[str, str]:
    """The kit as it is in ``folder``: {its path in the kit: its SHA-256}, manifest.json left out."""
    out = {}
    for dirpath, dirs, names in os.walk(folder):
        dirs.sort()
        for n in sorted(names):
            if n == ".DS_Store":
                continue
            full = os.path.join(dirpath, n)
            rel = os.path.relpath(full, folder).replace(os.sep, "/")
            if rel != MANIFEST:
                with open(full, "rb") as fh:
                    out[rel] = hashlib.sha256(fh.read()).hexdigest()
    return out


def manifest(folder: str) -> dict:
    """A kit's manifest, read from its folder."""
    try:
        with open(os.path.join(folder, MANIFEST), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError) as e:
        raise KitError(f"no kit in {folder} ({MANIFEST}: {e})") from e
    if not isinstance(got, dict) or got.get("format") != FORMAT or not isinstance(got.get("files"), dict):
        raise KitError(f"{os.path.join(folder, MANIFEST)} isn't a theme kit's manifest")
    return got


def edited(folder: str) -> list[str]:
    """What in the kit in ``folder`` isn't as sync wrote it (each said as "<path>: changed | added | gone"); [] when it is."""
    want, have = manifest(folder)["files"], present(folder)
    return ([f"{k}: changed" for k in sorted(want) if k in have and have[k] != want[k]]
            + [f"{k}: added" for k in sorted(have) if k not in want] + [f"{k}: gone" for k in sorted(want) if k not in have])


def sync(folder: str, src: str, rev: str = "HEAD", theme: str = DEFAULT["theme"], mode: str = DEFAULT["mode"], decor: bool = True) -> list[str]:
    """The kit written into ``folder`` (what was there taken away first, so nothing stale stays); what changed in it."""
    files, _ = build(src, rev, theme, mode, decor)
    before = present(folder) if os.path.isfile(os.path.join(folder, MANIFEST)) else {}
    for rel in before:
        if rel not in files:
            os.remove(os.path.join(folder, rel))
    for rel, data in files.items():
        path = os.path.join(folder, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
    for dirpath, dirs, names in sorted(os.walk(folder), key=lambda w: -len(w[0])):
        if dirpath != folder and not dirs and not names:
            os.rmdir(dirpath)
    after = {k: hashlib.sha256(v).hexdigest() for k, v in files.items() if k != MANIFEST}
    return sorted(k for k in after if before.get(k) != after[k]) + sorted(k for k in before if k not in after)


def behind(folder: str, src: str) -> list[str]:
    """What Dionysus's committed themes (HEAD) have that the kit in ``folder`` hasn't: each file that would change."""
    m = manifest(folder)
    d = m.get("default") or DEFAULT
    _, fresh = build(src, "HEAD", d.get("theme", DEFAULT["theme"]), d.get("mode", DEFAULT["mode"]), m.get("decorations", True) is not False)
    want, have = fresh["files"], m["files"]
    return sorted(k for k in set(want) | set(have) if want.get(k) != have.get(k))


def kits(root: str) -> list[str]:
    """Every theme kit in the project at ``root``: each folder with a kit's manifest.json, in order."""
    out = []
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__"))
        if MANIFEST in names:
            try:
                manifest(dirpath)
            except KitError:
                continue
            out.append(dirpath)
    return out


def check(folders: list[str], src: str) -> int:
    """Each kit as sync wrote it, and current with Dionysus at ``src`` (where there's one): what's wrong, said, and the
    exit code the rules give it."""
    from callboard import checks  # (the rules a check's findings are held to: the integration's, from callboard.toml)

    rules = None
    found = policy.find_file()
    if os.environ.get("CALLBOARD_INTEGRATION") or (found and any(i["kind"] == "themekit" for i in policy.Config(found).integrations(all_=True))):
        rules = checks.levels("themekit")   # (else a project that hasn't the integration: as outside one)
    level = {k: rules.level(k) if rules else UNRULED[k] for k in UNRULED}
    bad, late = [], []
    for folder in folders:
        name = os.path.relpath(folder)
        bad += [f"{name}/{line}" for line in edited(folder)]
        if src and not edited(folder):
            late += [f"{name}/{rel}: Dionysus has moved on" for rel in behind(folder, src)]
    for line in bad + late:
        print(f"  {line}")
    facts = [counted(len(folders), "kit") + " checked"]
    if bad:
        facts.append(counted(len(bad), "file") + " not as sync wrote " + ("it" if len(bad) == 1 else "them"))
    if late:
        facts.append(counted(len(late), "file") + " behind Dionysus")
    if bad or late:
        facts.append("run callboard tool themekit sync" + (" and commit what changed" if late else " again"))
    elif not src:
        facts.append("no Dionysus checkout to compare with")
    else:
        facts.append(f"current with Dionysus {manifest(folders[0])['from']['commit'][:7]}" if folders else "")
    line = result(*facts)
    print(line)
    said(line)
    levels = ([level["edited"]] if bad else []) + ([level["behind"]] if late else [])
    rc = policy.exit_code(levels)
    if rc != policy.PASS:
        status("kit edited by hand" if bad else "kit behind Dionysus")
    return rc


def main(args: list[str]) -> int:
    """``callboard tool themekit``: ``sync`` writes the kit into a folder, ``check`` says whether a folder's kit is current."""
    usage = (__doc__ or "").split("\n\n")[1]
    opts = {"--from": "", "--rev": "HEAD", "--theme": DEFAULT["theme"], "--mode": DEFAULT["mode"], "--decor": "on"}
    pos = []
    it = iter(args)
    for a in it:
        if a in opts:
            opts[a] = next(it, "")
        elif a.startswith("-"):
            print(usage)
            return 2
        else:
            pos.append(a)
    if not pos or pos[0] not in ("sync", "check") or len(pos) not in ((2,) if pos[0] == "sync" else (1, 2)) or opts["--decor"] not in ("on", "off"):
        print(usage)
        return 2
    verb, folder = pos[0], (pos[1] if len(pos) > 1 else "")
    try:
        src = source(opts["--from"])
        if verb == "sync":
            if not src:
                raise KitError(f"no Dionysus checkout to make the kit from: give --from, or set CALLBOARD_THEMES_FROM ({CHECKOUT} isn't beside the callboard install)")
            changed = sync(folder, src, opts["--rev"], opts["--theme"], opts["--mode"], opts["--decor"] == "on")
            m = manifest(folder)
            for rel in changed:
                print(f"  {rel}")
            print(result(counted(len(changed), "file") + " changed",
                         f"Dionysus {m['from']['commit'][:7]}", f"default {m['default']['theme']}, {m['default']['mode']}", "" if m.get("decorations", True) else "no decorations"))
            return 0
        folders = [folder] if folder else kits(os.getcwd())
        if folder:
            manifest(folder)   # (a folder named that holds no kit: said, not passed)
        return check(folders, src)
    except KitError as e:
        print(result(str(e)))
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
