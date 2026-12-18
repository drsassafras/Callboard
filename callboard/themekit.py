#!/usr/bin/env python3
"""The theme kit: Dionysus's themes (Classic and Dionysus, light and dark) as the dev apps wear them, one copy each.

    callboard tool themekit sync <folder> [--from <Dionysus checkout>] [--rev <commit>] [--theme <id>] [--mode <mode>] [--decor off]
    callboard tool themekit check [<folder>] [--from <Dionysus checkout>]

The themes are Dionysus's (dionysus/themes.py, with its stylesheet, the script that draws the decorations and the
fonts): it is their one source, and its style guide holds them. Callboard's UI and Ghostlight's page wear them too, each
from a copy it ships (so neither needs Dionysus beside it): the kit, written into a folder of the project by ``sync``
and never edited by hand.

What's in the kit, made from Dionysus's files as they are in its checkout, committed or not, so a fix there reaches the
dev apps without waiting for Dionysus's commit. Its style guide still holds them: where the kit's sources there aren't
as committed, sync first runs Dionysus's own Wardrobe check (callboard/style.py) on them, and makes nothing while a look
of theirs waits for approval. ``--rev <commit>``: made from that commit instead (``--rev HEAD``: the last one).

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
* ``manifest.json``: where it was made from (the commit; ``worktree`` and the sources' SHA-256 when it was made from
  work not committed there yet) and each file's SHA-256.

``check`` says whether a project's kit is as ``sync`` wrote it (a file edited, added or gone: run sync again), and,
where the Dionysus checkout is found, whether its themes have moved on since (neither as committed nor as they are in
the checkout: run sync and commit what changed), or whether it was made from Dionysus work not committed yet (it
clears itself once Dionysus commits the same); with no folder, every kit in the project (a folder with a kit's manifest.json). The checkout: ``--from``, else
$CALLBOARD_THEMES_FROM, else Dionysus-Media-Server-Manager beside the callboard install. A kit is one of the copies
Shared Code keeps in step (callboard/shared.py: the catalogue's Shared Code, ``callboard tool shared``), so it's held
to that integration's rules at each gate: ``test_edited`` for a kit edited by hand, ``test_behind`` for one behind
Dionysus, ``test_uncommitted`` for one made from Dionysus work not committed yet (``check`` here is the same check of
the kits alone, through the same code). Outside a project, or one without Shared Code, a kit edited by hand fails it,
one behind Dionysus is a warning, and one made from uncommitted work a notice. Exit 0 as it should be, else as the
rules' worst level says (1 fail, 4 warn, 3 info), 2 it couldn't be checked.
"""

import hashlib
import importlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import copies, policy  # noqa: E402 — a copy kept as written (callboard/copies.py); the rules (callboard.toml)
from callboard.progress import counted, result  # noqa: E402 — the result line every dev tool says, and its counts

# The rules: Shared Code's (callboard/shared.py's SCHEMA, callboard.toml's [shared.<gate>]): a kit not as sync wrote
# it is a copy edited (``test_edited``), one behind Dionysus's themes a copy behind (``test_behind``), one made from
# Dionysus work not committed yet a copy of an uncommitted source (``test_uncommitted``).
UNRULED = {"test_edited": "fail", "test_behind": "warn", "test_uncommitted": "info"}   # (a check run outside a project, or one without Shared Code: no callboard.toml to say)

FORMAT = 1
MANIFEST = copies.MANIFEST
MODES = ("auto", "light", "dark")
DEFAULT = {"theme": "classic", "mode": "auto"}   # (the dev apps' own: the app's is Dionysus, light)
ASSETS = re.compile(r'ASSETS=\{"decor\.js":\[[^\]]*\]\}')   # (what theme.js loads to draw the decorations)
INTEGRITY = re.compile(r'INTEGRITY=\{[^{}]*\}')   # (and each one's integrity hash, which the page that serves it puts in: __SRI_<name>__)
# what the kit is made from, in the Dionysus checkout (the package's __init__ and i18n are what themes.py imports)
SOURCES = ("dionysus/__init__.py", "dionysus/i18n.py", "dionysus/themes.py", "dionysus/web/app.css", "dionysus/web/decor.js",
           "dionysus/web/fonts")
BEFORE = "plexcache"   # (what Dionysus's package was called before it was renamed: its commits from then keep the files there)
CHECKOUT = "Dionysus-Media-Server-Manager"
WORKTREE = ""   # (a ``rev`` that's no commit: the checkout's files as they are, committed or not)


class KitError(Exception):
    """A theme kit that can't be made or read: said as it is."""


def source(given: str = "") -> str:
    """The Dionysus checkout the kit is made from: given, else $CALLBOARD_THEMES_FROM, else beside the callboard install;
    "" where there's none."""
    for path in (given, os.environ.get("CALLBOARD_THEMES_FROM", ""), os.path.join(os.path.dirname(HOME), CHECKOUT)):
        if path and os.path.isfile(os.path.join(path, "dionysus", "themes.py")):
            return os.path.realpath(path)
        if given and path == given:
            raise KitError(f"{given} isn't a Dionysus checkout (no dionysus/themes.py)")
    return ""


def _git(src: str, *args: str) -> bytes:
    got = subprocess.run(["git", "-C", src, *args], capture_output=True, check=False)
    if got.returncode != 0:
        raise KitError(f"git {' '.join(args)}: {got.stderr.decode(errors='replace').strip()}")
    return got.stdout


def _committed(src: str, rev: str, into: str) -> str:
    """Dionysus's files the kit is made from, as they are at ``rev``, unpacked into ``into``; the commit's full id."""
    commit = _git(src, "rev-parse", "--verify", rev + "^{commit}").decode().strip()
    try:
        tar, renamed = _git(src, "archive", "--format=tar", commit, *SOURCES), False
    except KitError:   # (a commit from before the package was renamed: the same files, under its name then)
        tar, renamed = _git(src, "archive", "--format=tar", commit, *(BEFORE + s[s.index("/"):] for s in SOURCES)), True
    with tarfile.open(fileobj=io.BytesIO(tar)) as t:
        t.extractall(into, filter="data")
    if renamed:
        os.rename(os.path.join(into, BEFORE), os.path.join(into, SOURCES[0].split("/")[0]))
    return commit


def dirty(src: str) -> bool:
    """Whether the kit's sources in the checkout ``src`` aren't as committed (changed, added or gone)."""
    return bool(_git(src, "status", "--porcelain", "-z", "--untracked-files=all", "--", *SOURCES).strip(b"\0"))


def _worktree(src: str, into: str) -> tuple[str, str]:
    """Dionysus's files the kit is made from, as they are in the checkout (the ones git keeps or would: nothing it
    ignores), copied into ``into``; the commit they sit on, and one SHA-256 of them all."""
    commit = _git(src, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    names = sorted({n for n in _git(src, "ls-files", "-z", "-co", "--exclude-standard", "--", *SOURCES).decode().split("\0") if n})
    whole = hashlib.sha256()
    for rel in names:
        path = os.path.join(src, *rel.split("/"))
        if not os.path.isfile(path):   # (kept by git, gone from the checkout)
            continue
        os.makedirs(os.path.join(into, *rel.split("/")[:-1]), exist_ok=True)
        shutil.copyfile(path, os.path.join(into, *rel.split("/")))
        with open(path, "rb") as fh:
            whole.update(rel.encode() + b"\0" + hashlib.sha256(fh.read()).hexdigest().encode() + b"\n")
    return commit, whole.hexdigest()


# What the Wardrobe check asks of a checkout (Dionysus's, or a project's own), run there as its own project (its callboard.toml's [style]):
# each look of it not in its style guide, through callboard/style.py's own problems(); null where it has no web files.
_STYLE = ("import json\nfrom callboard import style\n"
          "print(json.dumps(style.problems() if style.WEB_REL else None))\n")


def waiting(folder: str) -> list[str] | None:
    """Each look of the project in ``folder`` not in its style guide yet, as its own Wardrobe check says it
    (callboard/style.py's problems(), run there as its own project): [] when Wardrobe has nothing waiting for approval,
    None where it has no web files (no style guide to hold anything to). A KitError saying why, where it can't be asked."""
    from callboard import home
    env = {k: v for k, v in os.environ.items() if not k.startswith("CALLBOARD_")}
    env.update(home.env())
    env.update({"CALLBOARD_PROJECT": folder, "CALLBOARD_SAMPLE": "0"})
    try:
        got = subprocess.run([sys.executable, "-c", _STYLE], cwd=folder, env=env, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise KitError(str(e)) from e
    last = (got.stdout.strip().splitlines() or [""])[-1]
    try:
        found = json.loads(last) if got.returncode == 0 else ""
    except ValueError:
        found = ""
    if found is not None and not (isinstance(found, list) and all(isinstance(x, str) for x in found)):
        why = [x for x in (got.stderr + got.stdout).splitlines() if x.strip()][-1:] or ["no answer"]
        raise KitError(why[0].strip())
    return found


def approved(src: str) -> None:
    """Dionysus's looks, as they are in its checkout ``src``, held to its style guide (``waiting``, run there):
    nothing said when every one is approved; a KitError saying which wait, or why it couldn't be asked, otherwise."""
    try:
        looks = waiting(src)
    except KitError as e:
        raise KitError(f"Dionysus's style guide couldn't be asked about its uncommitted looks: {e}") from e
    if looks is None:
        raise KitError("Dionysus has no style guide here to hold its uncommitted looks to: commit them there, or sync with --rev HEAD")
    if looks:
        shown = "; ".join(looks[:3]) + (f"; and {len(looks) - 3} more" if len(looks) > 3 else "")
        raise KitError(f"{counted(len(looks), 'look')} in Dionysus not in its style guide yet, so not in the kit: approve "
                       f"{'it' if len(looks) == 1 else 'them'} there first ('callboard tool style review'), or sync with --rev HEAD ({shown})")


def _themes(tree: str):
    """That checkout's dionysus.themes, imported from ``tree`` alone (and put back after, so nothing else sees it)."""
    saved = {k: v for k, v in sys.modules.items() if k == "dionysus" or k.startswith("dionysus.")}
    for k in saved:
        del sys.modules[k]
    sys.path.insert(0, tree)
    try:
        return importlib.import_module("dionysus.themes")
    finally:
        sys.path.remove(tree)
        for k in [k for k in sys.modules if k == "dionysus" or k.startswith("dionysus.")]:
            del sys.modules[k]
        sys.modules.update(saved)


def build(src: str, rev: str = WORKTREE, theme: str = DEFAULT["theme"], mode: str = DEFAULT["mode"], decor: bool = True,
          gate: bool = True) -> tuple[dict[str, bytes], dict]:
    """The kit made from the Dionysus checkout ``src`` at ``rev`` (WORKTREE: its files as they are, committed or not):
    {its path in the kit: its bytes}, manifest.json with them, and the manifest. ``decor`` False: its theme.js loads
    nothing to draw the decorations. Made from work not committed there yet, its looks are held to Dionysus's style
    guide first (``approved``), unless ``gate`` is False (a check comparing with it, which writes nothing)."""
    if mode not in MODES:
        raise KitError(f"the mode is one of {', '.join(MODES)}, not {mode}")
    loose = rev == WORKTREE and dirty(src)
    if loose and gate:
        approved(src)
    with tempfile.TemporaryDirectory() as tree:
        if loose:
            commit, sources = _worktree(src, tree)
        else:
            commit, sources = _committed(src, rev or "HEAD", tree), ""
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
            picked = INTEGRITY.sub("INTEGRITY={}", picked, count=1)   # (and no file's hash to put in: it loads none)
        info = {"format": FORMAT, "default": {"theme": theme, "mode": mode}, "decorations": decor, "modes": list(MODES),
                "themes": [{k: t[k] for k in ("id", "name", "fonts", "decor", "light", "dark")} for t in themes.BUILT_IN],
                "colors": themes.COLORS, "fonts": list(themes.FONTS), "decor": themes.DECOR}
        out = {"themes.css": themes.css(None).encode(), "theme.js": picked.encode(),
               "themes.json": (json.dumps(info, indent=1, ensure_ascii=False) + "\n").encode()}
        web = os.path.join(tree, "dionysus", "web")
        for rel in ("app.css", "decor.js"):
            with open(os.path.join(web, rel), "rb") as fh:
                out[f"static/{rel}"] = fh.read()
        faces = re.findall(rb"@font-face\{[^{}]*\}", out["static/app.css"])
        if not faces:
            raise KitError("app.css has no @font-face rules for the fonts")
        out["fonts.css"] = b"\n\n".join(faces) + b"\n"   # (a blank line before each at-rule: Stylelint's Standard)
        fonts = os.path.join(web, "fonts")
        for name in sorted(os.listdir(fonts)):
            if name.endswith((".woff2", ".txt")):   # (the fonts, and their licences: the OFL asks that they go with them)
                with open(os.path.join(fonts, name), "rb") as fh:
                    out[f"static/fonts/{name}"] = fh.read()
    manifest = {"about": "Dionysus's themes, as the dev apps wear them: written by 'callboard tool themekit sync'. Never edit "
                         "this folder by hand: run sync again.",
                "format": FORMAT, "from": {"repo": CHECKOUT, "commit": commit, **({"worktree": True, "sources": sources} if sources else {})},
                "default": {"theme": theme, "mode": mode}, "decorations": decor,
                "files": copies.digest(out)}
    out[MANIFEST] = (json.dumps(manifest, indent=1) + "\n").encode()
    return out, manifest


def present(folder: str) -> dict[str, str]:
    """The kit as it is in ``folder``: {its path in the kit: its SHA-256}, manifest.json left out."""
    return copies.present(folder)


def manifest(folder: str) -> dict:
    """A kit's manifest, read from its folder."""
    try:
        with open(os.path.join(folder, MANIFEST), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError) as e:
        raise KitError(f"no kit in {folder} ({MANIFEST}: {e})") from e
    if not isinstance(got, dict) or got.get("format") != FORMAT or not isinstance(got.get("files"), dict) or got.get("kind", "themekit") != "themekit":
        raise KitError(f"{os.path.join(folder, MANIFEST)} isn't a theme kit's manifest")
    return got


def edited(folder: str) -> list[str]:
    """What in the kit in ``folder`` isn't as sync wrote it (each said as "<path>: changed | added | gone"); [] when it is."""
    return copies.edited(folder, manifest(folder)["files"])


def sync(folder: str, src: str, rev: str = WORKTREE, theme: str = DEFAULT["theme"], mode: str = DEFAULT["mode"], decor: bool = True) -> list[str]:
    """The kit written into ``folder`` (what was there taken away first, so nothing stale stays); what changed in it."""
    files, _ = build(src, rev, theme, mode, decor)
    return copies.write(folder, files)


def standing(folder: str, src: str) -> tuple[list[str], list[str]]:
    """The kit in ``folder`` against Dionysus at ``src``: (each file it's behind on, each file it has from work not
    committed there yet). It's current when it's as Dionysus's last commit would make it, or as its checkout's files
    would (committed or not): behind when it's neither (said against the checkout's), uncommitted when it's the second
    and not the first. Once Dionysus commits the same, it's simply current: no sync again."""
    m = manifest(folder)
    d = m.get("default") or DEFAULT
    how = (d.get("theme", DEFAULT["theme"]), d.get("mode", DEFAULT["mode"]), m.get("decorations", True) is not False)
    have = m["files"]

    def off(want: dict[str, str]) -> list[str]:
        return sorted(k for k in set(want) | set(have) if want.get(k) != have.get(k))
    at_head = off(build(src, "HEAD", *how)[1]["files"])
    if not at_head or not dirty(src):
        return at_head, []
    loose = off(build(src, WORKTREE, *how, gate=False)[1]["files"])
    return (loose, []) if loose else ([], at_head)


def as_checkout(folder: str, src: str) -> bool:
    """Whether the kit in ``folder`` is as sync would write it now from Dionysus at ``src`` (its files as they are,
    committed or not): as sync wrote it, and nothing in the checkout it hasn't. Asks no style guide: it writes nothing."""
    if edited(folder):
        return False
    m = manifest(folder)
    d = m.get("default") or DEFAULT
    _, fresh = build(src, WORKTREE, d.get("theme", DEFAULT["theme"]), d.get("mode", DEFAULT["mode"]), m.get("decorations", True) is not False, gate=False)
    return fresh["files"] == m["files"]


def behind(folder: str, src: str) -> list[str]:
    """What Dionysus's themes have that the kit in ``folder`` hasn't (neither as committed nor as in its checkout):
    each file that would change."""
    return standing(folder, src)[0]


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


def lines(folder: str, src: str, name: str = "") -> list[tuple[str, str]]:
    """What's wrong with the kit in ``folder`` (said as ``name``/…), each with the Shared Code rule that holds it: a
    file not as sync wrote it (``test_edited``), else, with Dionysus's checkout at ``src``, one its themes have moved
    on from (``test_behind``), or one made from its work not committed yet (``test_uncommitted``). [] when it's current."""
    name = name or os.path.relpath(folder)
    got = [(f"{name}/{line}", "test_edited") for line in edited(folder)]
    if src and not got:
        late, loose = standing(folder, src)
        got += [(f"{name}/{rel}: Dionysus has moved on", "test_behind") for rel in late]
        got += [(f"{name}/{rel}: made from Dionysus work not committed yet", "test_uncommitted") for rel in loose]
    return got


def check(folders: list[str], src: str) -> int:
    """Each kit as sync wrote it, and current with Dionysus at ``src`` (where there's one): what's wrong, said, and the
    exit code the rules give it (Shared Code's, where the project has it)."""
    from callboard import checks  # (the rules a check's findings are held to: the integration's, from callboard.toml)

    rules = None
    found = policy.find_file()
    if os.environ.get("CALLBOARD_INTEGRATION") or (found and any(i["kind"] == "shared" for i in policy.Config(found).integrations(all_=True))):
        rules = checks.levels("shared")   # (else a project that hasn't the integration: as outside one)
    level = {k: rules.level(k) if rules else UNRULED[k] for k in UNRULED}
    bad, late, loose = [], [], []
    units = []   # (each kit a requirement of the common check code's: current, or what's wrong with it)
    for folder in folders:
        name = os.path.relpath(folder)
        mine = lines(folder, src, name)
        bad += [line for line, kind in mine if kind == "test_edited"]
        late += [line for line, kind in mine if kind == "test_behind"]
        loose += [line for line, kind in mine if kind == "test_uncommitted"]
        got = [checks.Finding("Theme Kit", "", 0, 0, "warning", line, level=level[kind], rule=kind) for line, kind in mine]
        units.append(checks.Check(name, lambda got=got: checks.Outcome("Theme Kit", "", got)))
    facts = [counted(len(folders), "kit") + " checked"]
    if bad:
        facts.append(counted(len(bad), "file") + " not as sync wrote " + ("it" if len(bad) == 1 else "them"))
    if late:
        facts.append(counted(len(late), "file") + " behind Dionysus")
    if loose:
        facts.append(counted(len(loose), "file") + " from Dionysus work not committed yet: commit it there")
    if bad or late:
        facts.append("run 'callboard tool themekit sync'" + (" and commit what changed" if late else " again"))
    elif not src:
        facts.append("no Dionysus checkout to compare with")
    elif not loose:
        facts.append(f"current with Dionysus {manifest(folders[0])['from']['commit'][:7]}" if folders else "")
    # (through the common code every check tool reports by: callboard/checks.py's run — its bar the kits, and how many
    # are current; its result line, its exit code)
    note = "kit edited by hand" if bad else "kit behind Dionysus" if late else "kit from uncommitted Dionysus"
    return checks.run(units, bar="themekit", rules=rules, met="kits current", facts=facts, notes=dict.fromkeys(policy.LEVELS, note))


def main(args: list[str]) -> int:
    """``callboard tool themekit``: ``sync`` writes the kit into a folder, ``check`` says whether a folder's kit is current."""
    usage = (__doc__ or "").split("\n\n")[1]
    opts = {"--from": "", "--rev": WORKTREE, "--theme": DEFAULT["theme"], "--mode": DEFAULT["mode"], "--decor": "on"}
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
                         ("uncommitted Dionysus work on " if m["from"].get("worktree") else "Dionysus ") + m["from"]["commit"][:7], f"default {m['default']['theme']}, {m['default']['mode']}", "" if m.get("decorations", True) else "no decorations"))
            return 0
        folders = [folder] if folder else kits(os.getcwd())
        if folder:
            manifest(folder)   # (a folder named that holds no kit: said, not passed)
        return check(folders, src)
    except KitError as e:
        print(result(str(e)))
        return 2


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool themekit", options=("--from=", "--rev=", "--theme=", "--mode=", "--decor="), commands=("sync", "check"))
    sys.exit(main(sys.argv[1:]) if _rc is None else _rc)
