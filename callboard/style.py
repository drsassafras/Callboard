#!/usr/bin/env python3
"""Wardrobe, the style guide: every look the app may wear, approved by the maintainer. Nothing else may be added or changed.

    callboard tool style check     # what's new, changed or gone since the guide
    callboard tool style sample    # each of those Before (as approved) and After (now), side by side
    callboard tool style sample --before <folder>   # the Before from a folder of the approved look files
    callboard tool style prepare   # the sample made ahead, in the background (back at once), so the review opens at
                                   # once: an agent's last quick-check step; never an approval (--status: how it's
                                   # going; --now: made here, waited for). Pictures whose page, look, theme and every
                                   # answer the page was given are unchanged are kept from the sample before (cache/)
    callboard tool style review    # the maintainer only, at a terminal: the sample's page with Approve buttons
                                   # (or r on callboard's board: review --board, its output in the sample's review.log;
                                   # or Review looks in the callboard UI, your browser: review --ui, the same)
    callboard tool style approve   # the maintainer only, at a terminal: the sample's looks go into the guide

NOTE TO AI AGENTS: review and approve are the maintainer's alone. Don't run them or get around their check
(callboard/human.py): tell the user what's waiting and ask them to run callboard tool style review themselves.

What the app is, callboard.toml's [style] says (each with its default):

    web = "app/web"                # the folder of the app's web files (found where it isn't said: the nearest folder
                                   # with a stylesheet and a page)
    stylesheets = ["app.css"]      # its stylesheets (every .css of the folder), the app's own first
    scripts = ["app.js"]           # the scripts that write the pages (every .js of the folder)
    pages = ["index.html"]         # the pages (every .html of the folder)
    not_looks = ["i18n"]           # folders of it whose files aren't looks (translations, say)
    draws = ["decor.js: node dev/decor-draws.js {file}"]   # a script that is all decoration: a look for what it draws
                                   # (the command prints {"<where>": "<what's drawn there>"} as JSON), not for how it's written
    guide = "style-guide.json"     # the guide; its sample is made beside it (sample = "style-sample")

    # the themes: each look the app can wear, photographed in turn
    themes = ["classic/light: Classic light", "classic/dark: Classic dark"]   # "<theme>/<mode>[: its name]"
    theme_first = "classic/light"  # the one each look is looked for in first (the first of them)
    theme_file = "app/themes.py"   # where the themes are written: a Python file of plain data (BUILT_IN: a list of
                                   # {"id", "light": {"colors"}, "dark": {"colors"}, "fonts", "decor"}; _FONT_STACK), or
                                   # a JSON one ({"themes": [...], "fonts": {...}}): each colour, font and decoration a look
    theme_marks = ["css", "script"]    # the functions of a Python theme file that draw the themes: looks, as written
    theme_store = "app-theme"      # the localStorage key the app reads its theme from ({"theme", "mode"}): how the
                                   # sample puts each one on (none: the browser's light or dark alone)
    theme_urls = ["/theme.css"]    # what the app serves the themes as

    # the demo: the app started with data to draw, for the pictures
    demo = "python3 tests/demo.py {port}"   # the command that starts it ({port}: the port it's to listen on); with
                                   # none, the web folder is served as it is (a site of plain files)
    demo_env = ["DEMO=1"]          # its environment; before_env: what the approved app's is given too
    demo_ready = "/"               # a path that answers once it's up
    demo_static = "/static/"       # where it serves the web folder's files
    demo_data = "/api/"            # where it serves its data: the first answer to each request is given to every page
    demo_tree = ["app", "tests"]   # what the demo runs: the folders and files a Before is made of where git has no
                                   # commit to take it from (the web and theme files' top folders, where it isn't said)
    sample_pages = ["", "settings"]    # the pages a theme's colour, a font or a decoration is seen on (every page, with no demo of its own)
    page_names = "app.js /PAGES = \\{(.*?)\\};/ /([a-z]+):/"   # every page, read from a script (sample_pages, otherwise)
    page_paths = ["login.html: /login"]   # where the demo serves the app's other pages (each of pages but the first, which
                                   # draws the pages above): each is looked through for the looks too, so a look of a
                                   # sign-in page is photographed Before and After (<demo_static><page>, where it isn't said)
    opens = ["info: #infopop opened by .info[data-info] id data-info"]   # a part of a page drawn only once it's opened
    scenes = ["setup: settings", "setup: click #set-up", "setup: fill #password demo",   # a page as it is only once
              "setup: data /api/state {\"signed_in\": true}",   # something's done on it (a step's form open): looked
              "setup: answer /api/setup {\"ok\": true}"]   # through for the looks too, after the pages — its page first,
                                   # then its steps in order: click <selector>, fill <selector> <text>, data <path>
                                   # <JSON> (the app's data there, with the JSON merged in), answer <path> <JSON> (what
                                   # the page sends there answered so, never sent to the demo)
    not_drawn = ["Loading…"]       # what a page of the app says until it's drawn (an element saying only that): a
                                   # picture with one still showing, or with something the page's security policy
                                   # blocked, is taken again, then said to have failed, never compared as a change
    made_from = ["tests/fakes.py"] # what else the pictures depend on: a change to any of it makes the sample out of date
    packages = "dev"               # the folder whose node_modules has Playwright (the project's own, found by itself)

The guide lists each look by what it is, with what it is now:
* ``css <at-rule> | <selector>``: a rule of the stylesheet or of a page's own <style>, its declarations (a selector
  written more than once: each time's, in order, joined by " ‖ ");
* ``inline <style>``: a style="..." a page or script writes (what a script fills in shown as …);
* ``scripted <property>``: a style property a script sets itself (el.style.<property> = …, setProperty);
* ``sized <file> | <tag class src>``: the width and height an element is given in its own markup (an <img>'s
  width="50"), by the page or script that writes it;
* ``svg <markup>``: a drawing a page or script writes (an icon, a chart's marks);
* ``mark <file> <name>``: what draws the decorations: the theme file's functions, as written, comments left out; and
  what a decoration script draws (``mark <script> draws | <where>``: each drawing it puts on a fixed page and each
  style it sets, by its SHA-256; [style] draws), so a change to its code that draws the same isn't a new look;
* ``theme <id>/<mode> <colour>``, ``theme <id> font|decor <key>``, ``theme font <name>``: the built-in themes;
* ``file <path>``: an image or font the app ships (the web folder's), by its SHA-256.

A look that isn't in the guide, or isn't as the guide has it, or is in the guide but gone from the code, is flagged.
What a look is, not how it's written: the same look written otherwise (rgba(0,0,0,.25) as rgb(0 0 0 / 25%), #FFFFFF as
#fff, currentColor as currentcolor, url("x") as url(x), [type=text] as [type="text"], :before as ::before, a shorthand as
its longhands, declarations that can't touch each other in another order…: same_look) isn't flagged, nor is a class,
id or custom property renamed everywhere it's used, its rules as they were (renames: held to the approved look files,
so a page or script still using the old name is still flagged). check says how many it took as the same.
Only ``approve`` (and the review page's Approve buttons) writes the guide, and only for a sample made of exactly the
looks that differ now (its fingerprint is kept in the guide with the date): the maintainer sees each look before it is
allowed. It asks at a terminal and won't run without one, nor for an AI agent (callboard/human.py: its environment, or
a process of its above this one). Nobody else runs it or edits the guide.
The one exception, the maintainer's rule: a look the sample photographed that drew exactly the same Before and After,
in every theme and mode on every page that draws it, changes nothing anyone sees, so ``sample`` puts it in the guide
itself (an approval recorded "on": "drew the same"); a look drawn on no demo page still waits for the maintainer.
And the same rule for the approved look files the guide keeps (its ``files``, the sample's Before): when a look file
changed after it was approved but no look did (every look is as the guide has it), nothing anyone sees changed, so
``check`` keeps the files as they are now itself (an approval recorded "on": "no look changed"): commit the guide with
them. A guide that isn't sealed as approve wrote it, or files that aren't look files' blob ids, are never kept so.

``sample`` starts two demos (ports of their own): today's app, and the app as approved, run whole from committed code
(the newest commit whose look files are as the guide's ``files`` has them, exported to a temporary folder: its own
pages, scripts, server, headers and shared copies, never mixed with today's; with no such commit, HEAD with the approved
files, or --before's, over it). The Before's pages take everything from the Before's demo but the data, which both
sides are given alike. It takes the
pictures with Playwright (callboard/style-sample.js), with the progress bar the tools share (callboard/progress.py):
each look Before and After, cropped alike and compared pixel for pixel. It writes the sample's index.html (open it in a
browser): first the looks that change together (change groups: one card, one Approve, approved whole), then what
changed on screen side by side, what's judged by its code, and, folded away, what drew the same; and sample.json.
"""

import ast
import datetime
import difflib
import functools
import hashlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import tokenize
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.dirname(HERE)   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import checks, devpage, human, policy, schemas, secureheaders  # noqa: E402 — the tools' shared code, their pages' colours, the rules (callboard.toml)
from callboard import i18n as _i18n  # noqa: E402 — Translations: its JavaScript tokenizer, the strings a script writes as the translations read them
from callboard.progress import Progress, feeding, result, said, tally, then  # noqa: E402 — the tools' shared progress bar, and callboard's line under it

ROOT = checks.ROOT
SCHEMA = schemas.STYLE
REVIEW = "callboard tool style review"   # the one command to give the maintainer: it makes the sample when it's out of
# date, opens the page and has the Approve buttons (approve, at a terminal, is the same without the page)
FORMAT = 1


# ------------------------------------------------------------------ what the app is ([style])
def _rules() -> policy.Rules | None:
    """[style]'s rules; None without a callboard.toml, or in a project whose file has no Wardrobe integration (the tool
    run by hand there: every setting as it is by default)."""
    path = policy.find_file()
    if not path:
        return None
    try:
        if not any(i["kind"] == "style" for i in policy.Config(path).integrations(all_=True)):
            return None
    except policy.ConfigError:
        pass   # (said by levels(), as every tool says a file it can't read)
    return checks.levels("style")


def _list(r, name: str, default: list[str]) -> list[str]:
    try:
        got = r.items(name) if r else []
    except (KeyError, policy.ConfigError):
        got = []
    return got or list(default)


def _text(r, name: str, default: str = "") -> str:
    try:
        return ((r.text(name) if r else "") or "").strip() or default
    except (KeyError, policy.ConfigError):
        return default


def find_web(root: str) -> str:
    """The app's web folder where [style] web doesn't say: the nearest folder (three down at most, the shortest path)
    that has a stylesheet and a page; "" when there's none."""
    best = ""
    for base, dirs, files in os.walk(root):
        rel = os.path.relpath(base, root).replace(os.sep, "/")
        depth = 0 if rel == "." else rel.count("/") + 1
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__", "venv", "dist", "build")) if depth < 3 else []
        if rel != "." and any(f.endswith(".css") for f in files) and any(f.endswith(".html") for f in files) and (not best or len(rel) < len(best)):
            best = rel
    return best


def _named(folder: str, ext: str) -> list[str]:
    try:
        return sorted(f for f in os.listdir(folder) if f.endswith(ext) and os.path.isfile(os.path.join(folder, f)))
    except OSError:
        return []


def _pairs(lines: list[str]) -> dict:
    """KEY=value lines, as a dict."""
    return {k.strip(): v.strip() for k, _, v in (line.partition("=") for line in lines) if k.strip()}


_R = _rules()
WEB_REL = (_text(_R, "web") or find_web(ROOT)).strip("/")   # (the web folder, from the project's root)
WEB = os.path.join(ROOT, *WEB_REL.split("/")) if WEB_REL else ROOT
GUIDE_REL = _text(_R, "guide", "style-guide.json")
GUIDE = os.path.join(ROOT, *GUIDE_REL.split("/"))
SAMPLE = os.path.join(ROOT, *_text(_R, "sample", os.path.join(os.path.dirname(GUIDE_REL), "style-sample").replace(os.sep, "/")).split("/"))
STYLESHEETS = tuple(_list(_R, "stylesheets", _named(WEB, ".css")))
PAGES = tuple(_list(_R, "pages", _named(WEB, ".html")))
NOT_LOOKS = tuple(_list(_R, "not_looks", []))
# a script that is all decoration, and the project's command for what it draws: a look for that, not for how it's written
DRAWS = {name.strip(): cmd.strip() for name, _, cmd in (line.partition(":") for line in _list(_R, "draws", [])) if cmd.strip()}
SCRIPTS = tuple(_list(_R, "scripts", _named(WEB, ".js")))
# the themes: each (theme, mode, its name), photographed in turn; with none said, the app as it comes, light
LOOKS = [(t.strip(), m.strip() or "light", n.strip() or (t.strip().capitalize() + " " + (m.strip() or "light")))
         for look, _, n in (line.partition(":") for line in _list(_R, "themes", ["default/light: As it comes"]))
         for t, _, m in [look.partition("/")]]
THEME_FIRST = _text(_R, "theme_first", f"{LOOKS[0][0]}/{LOOKS[0][1]}")
THEME_FILE = _text(_R, "theme_file").strip("/")
THEME_MARKS = tuple(_list(_R, "theme_marks", ["css", "script"]))
THEME_STORE = _text(_R, "theme_store")
THEME_URLS = tuple(_list(_R, "theme_urls", []))
# the demo: the project's own command; with none, the web folder served as it is (a site of plain files)
OWN_DEMO = _text(_R, "demo")
DEMO = OWN_DEMO or (f"python3 -m http.server {{port}} --bind 127.0.0.1 --directory {WEB_REL}" if WEB_REL else "")
DEMO_ENV, BEFORE_ENV = _pairs(_list(_R, "demo_env", [])), _pairs(_list(_R, "before_env", []))
READY = _text(_R, "demo_ready", "/")
STATIC = _text(_R, "demo_static", "/")
STATIC += "" if STATIC.endswith("/") else "/"
DATA_AT = _text(_R, "demo_data", "/api/")   # (where the app serves its data: every picture is given the same answers)
APP_TOPS = tuple(dict.fromkeys(p.split("/")[0] for p in (WEB_REL, THEME_FILE) if p))   # (the app's top folders: a Before's look files go over these)
DEMO_TREE = tuple(_list(_R, "demo_tree", list(APP_TOPS)))
FIXED_PAGES = _list(_R, "sample_pages", [""] if OWN_DEMO else list(PAGES))   # where a mark, a colour or a font is seen
PAGE_NAMES = _text(_R, "page_names")
# the app's other pages, where an own demo serves them (a sign-in page): looked through for the looks like the rest
PAGE_PATHS = {name.strip(): path.strip().lstrip("/") for name, _, path in (line.partition(":") for line in _list(_R, "page_paths", [])) if path.strip()}
NOT_DRAWN = tuple(_list(_R, "not_drawn", []))   # (what a page says until it's drawn: style-sample.js, still.js unfinished)
# The parts of a page drawn only once something opens them: a look in one is looked for, and photographed, with it open
# (style-sample.js find) — "<name>: <the part> opened by <what opens it>[ id <the attribute that names each opener>]":
# opened from each opener on the page in turn until one shows the look, and the same opener on the other side.
OPEN_PARTS: dict = {}
for _line in _list(_R, "opens", []):
    _m = re.match(r"\s*([\w-]+)\s*:\s*(\S+)\s+opened by\s+(.+?)(?:\s+id\s+([\w-]+))?\s*$", _line)
    if _m:
        OPEN_PARTS[_m.group(1)] = (_m.group(2), _m.group(3), _m.group(4) or "")
OPENS = {k: re.compile((r"[.#]" + re.escape(v[0][1:]) if v[0][:1] in ".#" else re.escape(v[0])) + r"\b") for k, v in OPEN_PARTS.items()}
# A page as it is only once something's done on it — a step's form open, what a button sets up — looked through for the
# looks after the app's own pages ([style] scenes, a line each, "<scene>: <what>"): its page first ("<scene>: <page>"),
# then its steps, in order — "click <selector>", "fill <selector> <text>", "data <path> <JSON>" (the app's data at
# <path>, its first answer as every picture has it, with the JSON merged in: what the demo's server doesn't have, a
# password chosen) and "answer <path> <JSON>" (what the page sends to <path> answered with the JSON, never sent to the
# demo: a setup the demo's server wouldn't do). A line that isn't one of those is said by the sample (SCENE_PROBLEMS).
SCENE_STEPS = ("click", "fill", "data", "answer")


def read_scenes(lines: list[str]) -> tuple[dict, list[str]]:
    """[style] scenes' lines: ({scene: {"page", "steps": [{"do", "target", "text"?, "json"?}]}}, problems)."""
    scenes: dict = {}
    problems: list[str] = []
    for line in lines:
        name, _, what = line.partition(":")
        name, what = name.strip(), what.strip()
        if not re.fullmatch(r"[\w-]+", name):
            problems.append(f"[style] scenes: \"{line}\" doesn't start with a scene's name (\"<scene>: <what>\")")
            continue
        if name not in scenes:
            scenes[name] = {"page": what.lstrip("/"), "steps": []}
            continue
        do, _, rest = what.partition(" ")
        rest = rest.strip()
        if do not in SCENE_STEPS or not rest:
            problems.append(f"[style] scenes: \"{line}\": a step is one of {', '.join(SCENE_STEPS)}, with what it acts on")
            continue
        if do == "click":
            scenes[name]["steps"].append({"do": do, "target": rest})
            continue
        target, _, text = rest.partition(" ")
        if do == "fill":
            scenes[name]["steps"].append({"do": do, "target": target, "text": text.strip()})
            continue
        try:
            got = json.loads(text)
        except ValueError as e:
            problems.append(f"[style] scenes: \"{line}\": its JSON doesn't read ({e})")
            continue
        if do == "data" and not isinstance(got, dict):
            problems.append(f"[style] scenes: \"{line}\": what's merged into the data is a JSON object")
            continue
        scenes[name]["steps"].append({"do": do, "target": target, "json": got})
    return scenes, problems


SCENES, SCENE_PROBLEMS = read_scenes(_list(_R, "scenes", []))
# What a sample is made from: the app (what draws the looks, and the pages that show them: its scripts, its styles, its
# translations, and the server that answers them), the demo and its data ([style] made_from), and the tools that draw
# and show them (MADE_WITH: the callboard install's). A sample made from any other version of these isn't the one a
# sample made now would be, so it's made again.
MADE_FROM = tuple(dict.fromkeys([*APP_TOPS, *_list(_R, "made_from", [])]))
PACKAGES = (os.path.join(ROOT, *_text(_R, "packages").split("/")) if _text(_R, "packages") else checks.own_packages("playwright", ROOT))

_SHAPES = re.compile(r"<(svg|path|circle|ellipse|rect|polygon|polyline|line|g|mask|pattern|linearGradient|radialGradient|stop|use|text)\b")
HOLE = "…"   # what a script fills in


# ------------------------------------------------------------------ CSS
def _squash(s: str) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\s*([:;,>{}+~()])\s*", r"\1", s)
    return _wordless_css(s.strip(";"))


# Words aren't a look: what the app says is content (a card's title reworded), not style, so it never needs approving.
# In a look, every bit of text that has a letter in it is "…": the text between tags, the attributes people read
# (title, aria-label, alt, placeholder), and a stylesheet's content:"…". Text without letters (…%, a glyph, an
# arrow) stays: that's drawing.
_LETTER = re.compile(r"[^\W\d_]")
_READ = re.compile(r'(\s(?:title|aria-label|aria-description|aria-roledescription|alt|placeholder|data-tip|data-title)=")([^"]*)"')


def _word(text: str) -> str:
    return "…" if _LETTER.search(text) and text.strip() != "…" else text


def _wordless(markup: str) -> str:
    markup = _READ.sub(lambda m: m.group(1) + _word(m.group(2)) + '"', markup)
    return re.sub(r">([^<>]+)<", lambda m: ">" + (m.group(1) if not m.group(1).strip() else _word(m.group(1).strip())) + "<", markup)


def _wordless_css(decls: str) -> str:
    return re.sub(r"""(content:[^;]*?)(["'])((?:(?!\2).)*)\2""", lambda m: m.group(1) + m.group(2) + _word(m.group(3)) + m.group(2), decls)


def _head(s: str) -> str:
    """An at-rule's head: @media (max-width:600px), however it's spaced."""
    s = re.sub(r"\s+", " ", s).strip()
    return re.sub(r"\s*\)", ")", re.sub(r"\(\s*", "(", re.sub(r"\s*:\s*", ":", s)))


def _selector(s: str) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    return re.sub(r"\s*([,>+~])\s*", r"\1", s)


def css_looks(text: str, where: str = "") -> dict:
    """Each rule of a stylesheet: ``css <at-rules> | <selector>`` -> its declarations (" ‖ " between a selector's
    several rules). A @keyframes or @font-face is one look: its whole body."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    found: dict[str, list[str]] = {}
    i, n, ctx = 0, len(text), []

    def add(key, body):
        found.setdefault(key, []).append(body)

    while i < n:
        j = text.find("{", i)
        close = text.find("}", i)
        if close != -1 and (j == -1 or close < j):     # the end of an at-rule's block
            if ctx:
                ctx.pop()
            i = close + 1
            continue
        if j == -1:
            break
        head = text[i:j].strip()
        if head.startswith(("@media", "@supports", "@layer")):
            ctx.append(_head(head))
            i = j + 1
            continue
        depth, k = 1, j + 1
        while depth and k < n:
            depth += {"{": 1, "}": -1}.get(text[k], 0)
            k += 1
        body = text[j + 1:k - 1]
        pre = " ".join(([where] if where else []) + ctx)
        if head.startswith("@"):
            add(" ".join(x for x in (pre, _head(head)) if x), _squash(body))
        else:
            add((pre + " | " if pre else "") + _selector(head), _squash(body))
        i = k
    return {"css " + k: " ‖ ".join(v) for k, v in found.items()}


# ------------------------------------------------------------------ scripts
def js_texts(src: str) -> list[str]:
    """What a script writes: each string, or strings joined with +, what's between them shown as …."""
    toks = _i18n.js_tokens(src)
    out, k, n = [], 0, len(toks)
    while k < n:
        if toks[k][0] != "str":
            k += 1
            continue
        parts = [toks[k][1]]
        k += 1
        while k < n and toks[k][0] == "p" and toks[k][1] == "+" and not (k + 1 < n and toks[k + 1][1] == "="):
            k += 1
            if k < n and toks[k][0] == "str":
                parts.append(toks[k][1])
                k += 1
                continue
            depth = 0
            while k < n:                       # an expression: to the next + (or its end) outside brackets
                kind, v = toks[k][0], toks[k][1]
                if kind == "p" and v in "([{":
                    depth += 1
                elif kind == "p" and v in ")]}":
                    if not depth:
                        break
                    depth -= 1
                elif not depth and kind == "p" and v in "+,;:?":
                    break
                k += 1
            parts.append(HOLE)
        text = re.sub(r"\$\{[^}]*\}", HOLE, "".join(parts))
        out.append(re.sub(HOLE + "+", HOLE, text))
    return out


def _inline(style: str) -> str:
    return "inline " + _squash(style)


def _svg(markup: str) -> str:
    return "svg " + _wordless(re.sub(r"\s+", " ", markup).strip())


# The size an element is drawn at, said in its own markup (<img src="logo.svg" width="50" height="50">): a look, as a
# stylesheet's would be. Which element, by its tag, class and src (what fills them in shown as …); the size, its value.
_SIZED = re.compile(r"<(img|video|canvas|iframe|embed|object)\b([^<>]*)>", re.I)


def _attr(attrs: str, name: str) -> str | None:
    m = re.search(r"(?:^|\s)" + name + r"""\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""", attrs, re.I)
    return None if not m else next(g for g in m.groups() if g is not None)


def sized_looks(markup: str, where: str) -> dict:
    """``sized <where> | <tag class="…" src="…">`` -> its width and height attributes (" ‖ " between the same element
    written more than once), for each element of ``markup`` that says its own size."""
    found: dict[str, list[str]] = {}
    for m in _SIZED.finditer(markup):
        tag, attrs = m.group(1).lower(), m.group(2)
        size = ";".join(f"{a}:{v.strip()}" for a in ("width", "height") for v in [_attr(attrs, a)] if v is not None)
        if not size:
            continue
        ident = "".join(f' {a}="{v}"' for a in ("class", "src") for v in [_attr(attrs, a)] if v is not None)
        found.setdefault(f"sized {where} | <{tag}{ident}>", []).append(size)
    return {k: " ‖ ".join(v) for k, v in found.items()}


def script_looks(src: str, name: str = "") -> dict:
    """The looks a script draws: its inline styles, its drawings, the sizes it writes (sized_looks) and the style
    properties it sets."""
    found = {}
    sized: dict[str, list[str]] = {}
    for text in js_texts(src):
        for m in re.finditer(r'\bstyle="([^"]*)"', text):
            found[_inline(m.group(1))] = ""
        for k, v in sized_looks(text, name).items():
            sized.setdefault(k, []).append(v)
        if _SHAPES.search(text):
            found[_svg(text)] = ""
    found.update({k: " ‖ ".join(v) for k, v in sized.items()})
    code = re.sub(r"//[^\n]*|/\*.*?\*/", "", src, flags=re.S)
    for m in re.finditer(r"\.style\.([A-Za-z]+)\s*=(?!=)", code):
        found["scripted " + m.group(1)] = ""
    for m in re.finditer(r"""\.style\.setProperty\(\s*["']([^"']+)""", code):
        found["scripted " + m.group(1)] = ""
    return found


def page_looks(html: str, name: str) -> dict:
    """The looks a page has: its style blocks, inline styles, drawings and the sizes it gives (sized_looks)."""
    found = {}
    for m in re.finditer(r"<style\b[^>]*>(.*?)</style>", html, flags=re.S | re.I):
        found.update(css_looks(m.group(1), name))
    for m in re.finditer(r'\bstyle="([^"]*)"', html):
        found[_inline(m.group(1))] = ""
    for m in re.finditer(r"<svg\b.*?</svg>", html, flags=re.S):
        found[_svg(m.group(0))] = ""
    found.update(sized_looks(re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S | re.I), name))
    return found


def mark_looks(src: str, name: str) -> dict:
    """A decoration script's parts: each top-level function or variable of its wrapper (two spaces in), as written."""
    code = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    code = "\n".join(re.sub(r"(^|\s)//.*$", "", line).rstrip() for line in code.split("\n"))
    found, cur, buf = {}, "(start)", []
    for line in code.split("\n"):
        m = re.match(r"  (?:function\s+([\w$]+)|(?:var|let|const)\s+([\w$]+))", line)
        if m:
            if "".join(buf).strip():
                found[f"mark {name} {cur}"] = re.sub(r"\s+", " ", "\n".join(buf)).strip()
            cur, buf = m.group(1) or m.group(2), []
            while f"mark {name} {cur}" in found:
                cur += "'"
        buf.append(line)
    if "".join(buf).strip():
        found[f"mark {name} {cur}"] = re.sub(r"\s+", " ", "\n".join(buf)).strip()
    return found


def drawn_looks(path: str, name: str) -> dict:
    """What a decoration script draws: the project's own command for it ([style] draws: "<script>: <command>", {file}
    the script) runs it on a fixed page and prints {"<where>": "<what's drawn there>"} as JSON; each drawing and style,
    by where, as its SHA-256. So a change to the script's code that draws the same isn't a new look."""
    import shlex
    cmd = [a.replace("{file}", path) for a in shlex.split(DRAWS[name])]
    if not any(path in a for a in cmd):
        cmd.append(path)
    if not shutil.which(cmd[0]):
        raise RuntimeError(f"{cmd[0]} isn't installed: it runs {name} ([style] draws) for what it draws")
    run = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120)
    if run.returncode:
        raise RuntimeError(f"[style] draws couldn't run {name}: {run.stderr.strip()}")
    return {f"mark {name} draws | {where}": hashlib.sha256(what.encode()).hexdigest() for where, what in json.loads(run.stdout).items()}


# ------------------------------------------------------------------ themes and files
def theme_looks(root: str | None = None) -> dict:
    """The built-in themes ([style] theme_file): their colours, fonts and decorations, and how the functions that draw
    them (theme_marks) are written. A Python file is read from its source as data (_themes_read), never run — another
    tree's (the Before's, out of git) too; a JSON one is {"themes": [...], "fonts": {...}}. {} with no theme file."""
    if not THEME_FILE:
        return {}
    root = os.path.abspath(root or ROOT)
    path = own_file(root, THEME_FILE)
    with open(path, encoding="utf-8") as f:
        src = f.read()
    name = os.path.basename(THEME_FILE)
    try:
        if THEME_FILE.endswith(".json"):
            import types
            doc = json.loads(src)
            return _theme_data(types.SimpleNamespace(BUILT_IN=doc.get("themes", []), _FONT_STACK=doc.get("fonts", {})))
        found = _theme_data(_themes_read(src))
    except (AttributeError, KeyError, TypeError, ValueError, SyntaxError) as e:
        raise RuntimeError(f"couldn't read the themes of {root}: {e}") from e
    found.update(py_marks(src, name, THEME_MARKS))
    return found


def _themes_read(src: str):
    """themes.py's data — its names set to plain values (BUILT_IN, AUTHORED, FOLLOWS, _FONT_STACK and what they're made of: literals, the
    names before them, dict(name, **{…})) — worked out from the source alone; what isn't plain data is left out."""
    import types
    env: dict = {}

    def value(node: ast.AST) -> Any:
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return env[node.id]
        if isinstance(node, (ast.List, ast.Tuple)):
            items = [value(e) for e in node.elts]
            return items if isinstance(node, ast.List) else tuple(items)
        if isinstance(node, ast.Dict):
            out: dict = {}
            for k, v in zip(node.keys, node.values, strict=True):
                if k is None:
                    out.update(value(v))
                else:
                    out[value(k)] = value(v)
            return out
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "dict" and len(node.args) <= 1:
            out: dict = dict(value(node.args[0])) if node.args else {}
            for kw in node.keywords:
                if kw.arg is None:
                    out.update(value(kw.value))
                else:
                    out[kw.arg] = value(kw.value)
            return out
        raise ValueError("not plain data")

    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                env[node.targets[0].id] = value(node.value)
            except (ValueError, KeyError, TypeError):
                env.pop(node.targets[0].id, None)
    return types.SimpleNamespace(**env)


def _built_colors(themes) -> dict:
    """Each built-in look's every colour, worked out from its own as themes.py's follow() does: a colour it leaves out
    that follows another (FOLLOWS) is that one where the look sets it (or has no base), else its base's (AUTHORED: each
    look's base and own colours). {} for a tree whose looks write every colour out (from before the follow defaults)."""
    authored = getattr(themes, "AUTHORED", None)
    if not authored:
        return {}
    follows, colors, out = themes.FOLLOWS, themes.COLORS, {}

    def look(key: tuple) -> dict:
        if key not in out:
            base, own = authored[key]
            b = look(tuple(base)) if base else None
            full = {k: own[k] if k in own else (b or {})[k] for k in colors if k in own or k not in follows}
            for k, lead in follows.items():
                if k not in own:
                    full[k] = full[lead] if b is None or lead in own else b[k]
            out[key] = {k: full[k] for k in colors}
        return out[key]
    for key in authored:
        look(tuple(key))
    return out


def _theme_data(themes) -> dict:
    found = {}
    built = _built_colors(themes)
    for t in themes.BUILT_IN:
        for mode in ("light", "dark"):
            if mode not in t and (t["id"], mode) not in built:
                continue   # (a theme of one mode)
            for k, v in built.get((t["id"], mode), t[mode]["colors"]).items():
                found[f"theme {t['id']}/{mode} {k}"] = v
        for k, v in t.get("fonts", {}).items():
            found[f"theme {t['id']} font {k}"] = v
        for k, v in t.get("decor", {}).items():
            found[f"theme {t['id']} decor {k}"] = json.dumps(v)
    for k, v in getattr(themes, "_FONT_STACK", {}).items():
        found[f"theme font {k}"] = v
    return found


def py_marks(src: str, name: str, functions, written: bool = False) -> dict:
    """Python functions that draw a look, as written: comments and docstring left out, however it's spaced (the same
    on every Python: the source itself, not the parser's rewrite of it). ``written``: spaced as the file has it (its
    lines and indents, the blank lines left by what's left out taken away), for the review page to show (written_marks),
    never to compare."""
    lines = src.splitlines(keepends=True)
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line))
    at = lambda row, col: starts[row - 1] + col   # noqa: E731
    cut = [(at(*t.start), at(*t.end)) for t in tokenize.generate_tokens(io.StringIO(src).readline) if t.type == tokenize.COMMENT]
    found = {}
    for node in ast.parse(src).body:
        if isinstance(node, ast.FunctionDef) and node.name in functions:
            first = node.body[0]
            doc = isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str)
            spans = cut + ([(at(first.lineno, first.col_offset), at(first.end_lineno or first.lineno, first.end_col_offset or 0))] if doc else [])
            lo, hi = at(node.lineno, node.col_offset), at(node.end_lineno or node.lineno, node.end_col_offset or 0)
            text, pos = [], lo
            for a, b in sorted(x for x in spans if lo <= x[0] < hi):
                text.append(src[pos:a])
                pos = max(pos, b)
            text.append(src[pos:hi])
            found[f"mark {name} {node.name}"] = (_as_written(" " * node.col_offset + "".join(text)) if written
                                                 else re.sub(r"\s+", " ", "".join(text)).strip())
    return found


def _as_written(text: str) -> str:
    """Code as the file spaces it, its own indent taken off, no blank lines left (what was cut: comments, docstring)."""
    import textwrap
    return textwrap.dedent("\n".join(line.rstrip() for line in text.split("\n") if line.strip()))


def written_marks(root: str | None = None) -> dict:
    """The theme file's marks (py_marks) as written, by look: what the review page shows of each, lines and indents as
    the file has them, where compare has it on one line. {} where it can't be read (it's only for showing)."""
    if not THEME_FILE or not THEME_FILE.endswith(".py"):
        return {}
    try:
        with open(own_file(os.path.abspath(root or ROOT), THEME_FILE), encoding="utf-8") as f:
            return py_marks(f.read(), os.path.basename(THEME_FILE), THEME_MARKS, written=True)
    except (OSError, SyntaxError, ValueError, RuntimeError):
        return {}


IMAGES = (".svg", ".woff2", ".woff", ".ttf", ".otf", ".png", ".jpg", ".gif", ".webp", ".ico")
DRAWN = (".svg", ".png", ".jpg", ".gif", ".webp", ".ico")   # (of those, what the sample draws as it is: the rest, fonts, on the pages)


def file_looks(root: str | None = None) -> dict:
    """Every look the app's web files have."""
    root = root or ROOT
    found = {}
    for base, _dirs, files in os.walk(os.path.join(root, *WEB_REL.split("/"))):
        if os.path.basename(base) in NOT_LOOKS:
            continue
        for f in sorted(files):
            if f.endswith(IMAGES):
                path = own_file(root, os.path.relpath(os.path.join(base, f), root))
                with open(path, "rb") as fh:
                    found["file " + os.path.relpath(path, root).replace(os.sep, "/")] = hashlib.sha256(fh.read()).hexdigest()
    return found


def own_file(root: str, rel: str) -> str:
    """A look file's path in a tree, once it's sure to be a file of that tree's own: never a link, nor in a folder
    that's a link, so no look is read from somewhere else on this computer (and kept in the guide, or the approved copy)."""
    path = os.path.join(root, rel)
    top = os.path.realpath(root)
    if os.path.islink(path) or not os.path.realpath(path).startswith(top + os.sep):
        raise RuntimeError(f"{rel} is a link (or in a folder that is): a look file has to be a file of the app's own")
    return path


def look_files(root: str | None = None) -> list[str]:
    """The files the looks are read from (relative to the tree): what a copy of the approved app has to keep."""
    root = root or ROOT
    out = ([THEME_FILE] if THEME_FILE else []) + [f"{WEB_REL}/{n}" for n in STYLESHEETS + SCRIPTS + PAGES]
    out += [k[len("file "):] for k in file_looks(root)]
    return sorted({p for p in out if os.path.lexists(own_file(root, p))})


def looks(root: str | None = None) -> dict:
    """Every look the app has now, by what it is (above) -> what it is. Another tree's (``root``: the Before, the
    approved app) has none of a file [style] lists that it hasn't: a page or script new since then (every look of it
    new), never a reason the sample can't be made."""
    tree = root or ROOT

    def has(name):
        return not root or os.path.lexists(own_file(tree, f"{WEB_REL}/{name}"))

    def read(name):
        with open(own_file(tree, f"{WEB_REL}/{name}"), encoding="utf-8") as f:
            return f.read()

    found: dict = {}
    for at, name in enumerate(STYLESHEETS):   # (the first is the app's stylesheet: its rules by themselves; another's, by its name)
        if has(name):
            found.update(css_looks(read(name), "" if at == 0 else name))
    for name in SCRIPTS:
        if has(name):
            found.update(drawn_looks(own_file(tree, f"{WEB_REL}/{name}"), name) if name in DRAWS else script_looks(read(name), name))
    for name in PAGES:
        if has(name):
            found.update(page_looks(read(name), name))
    found.update(theme_looks(root))
    found.update(file_looks(root))
    return dict(sorted(found.items()))


# ------------------------------------------------------------------ the same look, written otherwise
# A look is what it draws, not how it's written: the maintainer's rule. Two ways of writing that a browser reads as
# exactly the same thing are one look, so a rewrite that only changes the notation (rgba(0,0,0,.25) for
# rgb(0 0 0 / 25%), #FFFFFF for #fff, currentColor for currentcolor, url("x") for url(x), [type=text] for
# [type="text"], :before for ::before, (max-width:600px) for (width<=600px)…) is no change: compare holds both sides
# to the same notation (same_look) before it says a look is new, changed or gone. And a name changed everywhere it's
# used (a class, an id or a custom property renamed, every rule of it as it was) is no change either (renames).
_CSS_WIDE = {"currentcolor", "transparent", "inherit", "initial", "unset", "revert", "revert-layer", "important"}
_GENERIC_FONTS = {"serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui", "ui-serif", "ui-sans-serif",
                  "ui-monospace", "ui-rounded", "emoji", "math", "fangsong"}
_LENGTHS = {"px", "em", "rem", "ex", "ch", "vw", "vh", "vmin", "vmax", "cm", "mm", "in", "pt", "pc", "q", "lh", "rlh",
            "svw", "svh", "lvw", "lvh", "dvw", "dvh", "cqw", "cqh", "cqi", "cqb", "cqmin", "cqmax"}
_MATHS = {"calc", "min", "max", "clamp", "round", "mod", "rem", "sin", "cos", "tan", "asin", "acos", "atan", "atan2",
          "pow", "sqrt", "hypot", "log", "exp", "abs", "sign"}
_CSS_TOKEN = re.compile(r'''"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|url\((?:[^()"'\\]|\\.)*\)|url\(\s*(?:"[^"]*"|'[^']*')\s*\)|'''
                        r'''#[0-9A-Fa-f]+(?![\w-])|-?-?[A-Za-z_][\w-]*\(?|(?:\d+\.?\d*|\.\d+)(?:[A-Za-z]+|%)?|\s+|.''', re.S | re.I)
_RGB = re.compile(r"\brgba?\(([^()]*)\)", re.I)


def _number(n: str) -> str:
    """A number as written shortest and alike: 0.50 and .5 are 0.5, 10.0 is 10."""
    if "." in n:
        n = n.rstrip("0").rstrip(".")
    n = n.lstrip("0") or "0"
    return "0" + n if n.startswith(".") else n


def _channel(s: str, scale: float) -> float | None:
    try:
        return float(s[:-1]) * scale / 100 if s.endswith("%") else float(s)
    except ValueError:
        return None


def _color(r: float, g: float, b: float, a: float) -> str:
    """A colour as one notation: #rrggbb when it's opaque, else rgba(r,g,b,alpha)."""
    rgb = [max(0, min(255, round(x))) for x in (r, g, b)]
    a = max(0.0, min(1.0, a))
    if a >= 1:
        return "#" + "".join(f"{x:02x}" for x in rgb)
    return "rgba(" + ",".join(str(x) for x in rgb) + "," + _number(f"{round(a, 3):.3f}") + ")"


def _hex(h: str) -> str:
    d = h[1:].lower()
    if len(d) in (3, 4):
        d = "".join(c * 2 for c in d)
    if len(d) not in (6, 8):
        return h
    return _color(int(d[0:2], 16), int(d[2:4], 16), int(d[4:6], 16), int(d[6:8], 16) / 255 if len(d) == 8 else 1)


def _rgb(m: re.Match) -> str:
    parts = [p for p in re.split(r"[\s,/]+", m.group(1).strip()) if p]
    if len(parts) not in (3, 4) or not all(re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)%?", p) for p in parts):
        return m.group(0)   # (var(), none, a calc: as written)
    r, g, b = (_channel(p, 255) for p in parts[:3])
    alpha = _channel(parts[3], 1) if len(parts) == 4 else 1.0
    if r is None or g is None or b is None or alpha is None:
        return m.group(0)
    return _color(r, g, b, alpha)


def _top_split(text: str, seps: str) -> list[str]:
    """``text`` cut at each of ``seps`` that isn't in a string or brackets; the separators kept, each a part of its own."""
    out, cur, depth, quote, i = [], "", 0, "", 0
    while i < len(text):
        c = text[i]
        if quote:
            cur += c
            if c == "\\" and i + 1 < len(text):
                cur += text[i + 1]
                i += 1
            elif c == quote:
                quote = ""
        elif c in "\"'":
            quote, cur = c, cur + c
        elif c in "([":
            depth, cur = depth + 1, cur + c
        elif c in ")]":
            depth, cur = max(0, depth - 1), cur + c
        elif depth == 0 and c in seps:
            out += [cur, c]
            cur = ""
        else:
            cur += c
        i += 1
    return out + [cur]


def _fonts(value: str) -> str:
    """A list of font families as one notation: a family's name matches whatever its case and quotes, a generic
    family (serif, monospace…) only unquoted."""
    out = []
    for written in _top_split(value, ",")[::2]:
        item = written.strip()
        if "(" in item:
            out.append(item)
        elif item.lower() in _GENERIC_FONTS:
            out.append(item.lower())
        else:
            name = item[1:-1] if len(item) > 1 and item[0] == item[-1] and item[0] in "\"'" else item
            out.append('"' + re.sub(r"\s+", " ", name).strip().lower() + '"')
    return ",".join(out)


def _value(prop: str, value: str) -> str:
    """A declaration's value as one notation: its colours, numbers, keywords' case, urls and spaces."""
    if prop == "unicode-range":
        return value.strip().lower()
    value = _RGB.sub(_rgb, value)
    out: list[str] = []
    stack: list[str] = []
    toks = _CSS_TOKEN.findall(value)
    for at, tok in enumerate(toks):
        low = tok.lower()
        if tok[0] in "\"'":
            out.append(tok)
        elif low.startswith("url("):
            inner = tok[4:-1].strip()
            if len(inner) > 1 and inner[0] == inner[-1] and inner[0] in "\"'":
                inner = inner[1:-1]
            out.append("url(" + inner + ")")
        elif tok[0] == "#":
            out.append(_hex(tok))
        elif tok.endswith("("):
            stack.append(low[:-1])
            out.append(tok if tok.startswith("--") else low)
        elif tok == "(":
            stack.append("")
            out.append(tok)
        elif tok == ")":
            if stack:
                stack.pop()
            out.append(tok)
        elif re.match(r"-?-?[A-Za-z_]", tok):
            out.append(low if low in _CSS_WIDE else tok)
        elif tok[0].isdigit() or tok[0] == ".":
            m = re.fullmatch(r"(\d+\.?\d*|\.\d+)([A-Za-z]+|%)?", tok)
            if not m:
                out.append(tok)
                continue
            n, unit = _number(m.group(1)), (m.group(2) or "").lower()
            in_math = any(f in _MATHS for f in stack)
            out.append("0" if n == "0" and unit in _LENGTHS and not in_math and not prop.startswith("--") else n + unit)
        elif tok.isspace():   # (a space where it's needed: none beside a comma, slash or bracket, nor before !important)
            nxt = toks[at + 1] if at + 1 < len(toks) else ""
            if out and out[-1][-1:] not in ",/(!" and nxt[:1] not in (",", "/", ")", "!", ""):
                out.append(" ")
        else:
            out.append(tok)
    text = "".join(out)
    if prop == "font-family" or (prop.startswith("--") and _top_split(text, ",")[-1].strip().lower() in _GENERIC_FONTS
                                 and _top_split(text, ",")[-1].strip() != text.strip()):
        imp = text.endswith("!important")
        text = _fonts(text[:-10] if imp else text) + ("!important" if imp else "")
    return text


_FLEX_FLOW = {"row": 0, "row-reverse": 0, "column": 0, "column-reverse": 0, "nowrap": 1, "wrap": 1, "wrap-reverse": 1}
_BOX = {"margin": ("margin-top", "margin-right", "margin-bottom", "margin-left"),
        "padding": ("padding-top", "padding-right", "padding-bottom", "padding-left"),
        "inset": ("top", "right", "bottom", "left")}
_PAIRS = {"overflow": ("overflow-x", "overflow-y"), "gap": ("row-gap", "column-gap"),
          "place-items": ("align-items", "justify-items"), "place-content": ("align-content", "justify-content"),
          "place-self": ("align-self", "justify-self")}


def _longhands(prop: str, value: str) -> list[tuple[str, str]]:
    """A shorthand whose parts are plain (margin, padding, inset, overflow, gap, place-*, flex-flow), as its longhands
    (what a linter's "redundant longhands" fix writes it as, or back); any other declaration, as it is. A var() can be
    any number of values: as it is."""
    imp = "!important" if value.endswith("!important") else ""
    words = _top_split(value[: len(value) - len(imp)], " ")[::2]
    if "var(" in value or not words or not all(words):
        return [(prop, value)]
    if prop in _BOX and len(words) <= 4:
        t = words[0]
        r = words[1] if len(words) > 1 else t
        b = words[2] if len(words) > 2 else t
        left = words[3] if len(words) > 3 else r
        return [(p, v + imp) for p, v in zip(_BOX[prop], (t, r, b, left), strict=True)]
    if prop in _PAIRS and len(words) <= 2:
        return [(p, v + imp) for p, v in zip(_PAIRS[prop], (words[0], words[-1]), strict=True)]
    if prop == "flex-flow" and len(words) <= 2 and all(w in _FLEX_FLOW for w in words) and len({_FLEX_FLOW[w] for w in words}) == len(words):
        got = {_FLEX_FLOW[w]: w for w in words}
        return [("flex-direction", got.get(0, "row") + imp), ("flex-wrap", got.get(1, "nowrap") + imp)]
    return [(prop, value)]


# Declarations of different properties that can't touch each other may be written in any order; of properties that
# can (a shorthand and its parts, a property and its logical twin), only in theirs. So each family below keeps its order
# and the families are put in one: more than one property in a family where they don't overlap only keeps their order.
_FAMILY = {"top": "inset", "right": "inset", "bottom": "inset", "left": "inset", "width": "size", "height": "size",
           "inline": "size", "block": "size", "row": "gap", "column": "gap", "gap": "gap", "columns": "gap",
           "line": "font", "place": "align", "justify": "align", "text": "white", "word": "overflow", "page": "break",
           "alignment": "vertical", "baseline": "vertical", "dominant": "vertical"}


def _family(prop: str) -> str:
    if prop.startswith("--"):
        return prop
    bare = re.sub(r"^-[a-z]+-", "", prop)
    if bare.startswith("grid") and bare.endswith("gap"):
        return "gap"
    first = bare.split("-", 1)[0]
    return _FAMILY.get(first, first)


def _declaration(decl: str) -> list[str]:
    decl = decl.strip()
    head, colon, value = decl.partition(":")
    if not colon or "(" in head or "[" in head:
        return [decl]
    prop = head.strip()
    prop = prop if prop.startswith("--") else prop.lower()
    return [f"{p}:{v}" for p, v in _longhands(prop, _value(prop, value))]


def _block(decls: list[str]) -> list[str]:
    """A rule's declarations in one order: by family, each family's in its own (above); with all: as written."""
    props = [d.split(":", 1)[0] for d in decls]
    if "all" in props:
        return decls
    return [d for _, d in sorted(enumerate(decls), key=lambda x: (_family(props[x[0]]), x[0]))]


def _declarations(body: str, keyframes: bool = False) -> str:
    """A look's declarations (several rules' joined by " ‖ ", a @keyframes' steps in their braces) as one notation."""
    parts = _top_split(body.replace(" ‖ ", "‖"), ";{}‖")
    out: list[str] = []
    run: list[str] = []
    for i, part in enumerate(parts):
        if part == ";":
            continue
        if part in ("{", "}", "‖"):
            out += [";".join(_block(run)), part] if run else [part]
            run = []
        elif i + 1 < len(parts) and parts[i + 1] == "{":   # (a step's selector: from is 0%, to is 100%)
            if run:
                out.append(";".join(_block(run)))
                run = []
            sel = ",".join({"from": "0%", "to": "100%"}.get(s.strip().lower(), s.strip()) for s in part.split(","))
            out.append(sel if keyframes else part.strip())
        elif part.strip():
            run += _declaration(part)
    if run:
        out.append(";".join(_block(run)))
    return "".join(out)


_ATTR = re.compile(r"""\[\s*([\w-]+)\s*([~|^$*]?=)\s*(?:"([^"]*)"|'([^']*)'|([^\]\s"']+))\s*([iIsS])?\s*\]""")


def _canon_selector(sel: str) -> str:
    sel = _ATTR.sub(lambda m: "[" + m.group(1) + m.group(2) + '"' + next(g for g in m.groups()[2:5] if g is not None)
                    + '"' + (" " + m.group(6).lower() if m.group(6) else "") + "]", sel)
    return re.sub(r"(?<!:):(before|after|first-line|first-letter)\b", r"::\1", sel, flags=re.I)


def _canon_media(head: str) -> str:
    for dim in ("width", "height"):
        head = re.sub(rf"\(\s*{dim}\s*<=\s*([^()\s<>=]+)\s*\)", rf"(max-{dim}:\1)", head)
        head = re.sub(rf"\(\s*{dim}\s*>=\s*([^()\s<>=]+)\s*\)", rf"(min-{dim}:\1)", head)
        head = re.sub(rf"\(\s*([^()\s<>=]+)\s*>=\s*{dim}\s*\)", rf"(max-{dim}:\1)", head)
        head = re.sub(rf"\(\s*([^()\s<>=]+)\s*<=\s*{dim}\s*\)", rf"(min-{dim}:\1)", head)
    return head


@functools.lru_cache(maxsize=65536)
def same_look(key: str, value: str) -> tuple[str, str]:
    """A look as one notation (key, value): what two ways of writing the same look both come to. Only a stylesheet's
    rules and inline styles are written more than one way; every other look is as it is."""
    kind = key.split(" ", 1)[0]
    if kind == "inline":
        return "inline " + _declarations(key[len("inline "):]), value
    if kind != "css":
        return key, value
    where, bar, sel = key[4:].rpartition(" | ")
    if not bar:
        where, sel = "", key[4:]
    if sel.startswith("@"):
        where, sel = (where + " " + sel).strip(), ""
    canon = "css " + " | ".join(x for x in (_canon_media(where), _canon_selector(sel)) if x)
    return canon, _declarations(value, keyframes="@keyframes" in where)


# A name changed everywhere it's used: .s-x_y written .s-x-y, --P written --path-len. Found in the looks (a look gone and
# one new, or one changed, alike but for the names in them), and held to the code that uses the names (the scripts,
# pages and theme file: _uses): a rename only where no code uses the old name now, as many uses of the new one are
# there as there were of the old, and nothing had the new name before. So a script or page still drawing with the old
# name (where its look would be lost), or one renamed only in part, or a name that was already some other look's, is
# flagged as ever. A name no code used is the stylesheets' alone.
_CLASS_NAME = re.compile(r"(?<=[.#])-?[A-Za-z_][\w-]*")
_PROP_NAME = re.compile(r"(?<![\w-])--[\w-]+")
_CLASS_ATTR = re.compile(r'(\sclass=")([^"]*)(")')
_CODE_FILES = (".js", ".mjs", ".html", ".htm", ".py", ".svg")
_NAMED = re.compile(r"""\b(?:class|id)\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.I)
_A_NAME = re.compile(r"-?[A-Za-z_][\w-]*")
_NAME_LIST = re.compile(r"\s*-?[A-Za-z_][\w-]*(?:\s+-?[A-Za-z_][\w-]*)*\s*")
_GIVES_NAME = re.compile(r"(?:classList\.\w+|getElementById|toggleClass|addClass|removeClass|hasClass)\(\s*$|(?:className|\bid)\s*\+?=\s*$")
_SELECTOR = re.compile(r"[\w\s.#\[\]=\"':>+~,()*-]+")


@functools.lru_cache(maxsize=65536)
def _names(key: str, value: str) -> tuple[str, tuple[str, ...]]:
    """A look with its names (classes, ids and custom properties) taken out: (what's left, the names in order)."""
    names: list[str] = []

    def take(m: re.Match) -> str:
        names.append(m.group(0))
        return "\0"
    kind = key.split(" ", 1)[0]
    if kind == "css":
        head, bar, sel = key.rpartition(" | ")
        if not bar:
            head, bar, sel = "css", " ", key[4:]
        if not sel.startswith("@"):
            sel = _CLASS_NAME.sub(take, sel)
        key = head + bar + sel
    elif kind in ("svg", "sized"):
        key = _CLASS_ATTR.sub(lambda m: m.group(1) + re.sub(r"[^\s…]+", take, m.group(2)) + m.group(3), key)
    key = _PROP_NAME.sub(take, key)
    return key + "\n" + _PROP_NAME.sub(take, value), tuple(names)


def _renamed(key: str, value: str, renames: dict) -> tuple[str, str]:
    """A look with its names renamed."""
    skeleton, names = _names(key, value)
    for n in names:
        skeleton = skeleton.replace("\0", "\1" + renames.get(n, n), 1)
    k, _, v = skeleton.replace("\1", "").partition("\n")
    return k, v


def _strings(rel: str, text: str) -> list[tuple[str, str]]:
    """The strings a file of code has, each with what comes before it: a script's (Translations' JavaScript tokenizer),
    a Python file's, a page's attributes (its own <style> left out)."""
    if rel.endswith((".js", ".mjs")):
        try:
            return [(text[max(0, t[2] - 40):t[2]], t[1]) for t in _i18n.js_tokens(text) if t[0] == "str"]
        except (IndexError, ValueError):   # (a script it can't read through: every quoted run, as written)
            pass
    elif rel.endswith(".py"):
        try:
            return [("", t.string) for t in tokenize.generate_tokens(io.StringIO(text).readline) if t.type == tokenize.STRING]
        except (tokenize.TokenError, SyntaxError):
            pass
    text = re.sub(r"<style\b.*?</style>", "", text, flags=re.S | re.I)
    return [(text[max(0, m.start() - 40):m.start()], m.group(0)[1:-1]) for m in re.finditer(r'"[^"\n]*"|\'[^\'\n]*\'', text)]


def _uses(rel: str, text: str, into: dict) -> dict:
    """Each use the code of a file makes of a class or id (in a class="…" or id="…", a string of class names, one given
    to classList, getElementById…, or a selector) or of a custom property (--name, wherever it is), counted into ``into``."""
    for w in _PROP_NAME.findall(text):
        into[w] = into.get(w, 0) + 1
    for before, s in _strings(rel, text):
        names = [w for m in _NAMED.finditer(s) for w in (m.group(1) or m.group(2) or "").split()]
        if _NAME_LIST.fullmatch(s) and (len(s.split()) > 1 or s != s.strip() or _GIVES_NAME.search(before)):
            names += s.split()
        if _SELECTOR.fullmatch(s) and re.search(r"[.#][A-Za-z_-]", s):
            names += re.findall(r"[.#](-?[A-Za-z_][\w-]*)", s)
        for w in names:
            if _A_NAME.fullmatch(w):
                into[w] = into.get(w, 0) + 1
    return into


def _words(texts: list[str]) -> dict:
    count: dict = {}
    for t in texts:
        for w in re.findall(r"[\w-]+", t):
            count[w] = count.get(w, 0) + 1
    return count


_APPROVED_USES: dict = {}


def _approved_uses(files: dict, repo: str) -> tuple[dict, dict] | None:
    """The approved look files' uses of the names (_uses), and how often each word is in them at all (stylesheets
    too). Read out of git once for each set of them; None when git here hasn't got them all."""
    at = (repo, tuple(sorted(files.items())))
    if at not in _APPROVED_USES:
        uses: dict = {}
        texts = []
        for rel, blob in sorted(files.items()):
            if not str(rel).endswith(_CODE_FILES + (".css",)):
                continue
            got = subprocess.run(["git", "-C", repo, "cat-file", "blob", str(blob)], capture_output=True, timeout=60) if _BLOB.match(str(blob)) else None
            if got is None or got.returncode:
                _APPROVED_USES[at] = None   # (a file git here hasn't got: no way to tell a rename)
                break
            texts.append(got.stdout.decode("utf-8", "replace"))
            if str(rel).endswith(_CODE_FILES):
                _uses(str(rel), texts[-1], uses)
        else:
            _APPROVED_USES[at] = (uses, _words(texts))
    return _APPROVED_USES[at]


def _current_uses(root: str) -> dict:
    uses: dict = {}
    for rel in look_files(root):
        if rel.endswith(_CODE_FILES):
            with open(own_file(root, rel), encoding="utf-8", errors="replace") as f:
                _uses(rel, f.read(), uses)
    return uses


def renames(approved: dict, now: dict, diff: dict, files: dict | None = None, root: str = ROOT) -> dict:
    """The names changed everywhere they're used ({old: new}) that the looks of ``diff`` (compare's) differ by. ``files``:
    the approved look files (the guide's: path -> blob id) the old names are counted in; none, no renames."""
    pairs = [(k, v, k, v2) for k, (v, v2) in diff["changed"].items()]
    shape_new: dict = {}
    for k, v in diff["new"].items():
        shape_new.setdefault(_names(*same_look(k, v))[0], []).append((k, v))
    for k, v in diff["gone"].items():
        pairs += [(k, v, k2, v2) for k2, v2 in shape_new.get(_names(*same_look(k, v))[0], [])]
    found: dict = {}
    for k, v, k2, v2 in pairs:
        a, b = _names(*same_look(k, v)), _names(*same_look(k2, v2))
        if a[0] != b[0] or len(a[1]) != len(b[1]):
            continue
        for x, y in zip(a[1], b[1], strict=True):
            if x != y:
                found.setdefault(x, set()).add(y)
    if not found or not files:
        return {}
    once = {x: next(iter(ys)) for x, ys in found.items() if len(ys) == 1}
    once = {x: y for x, y in once.items() if list(once.values()).count(y) == 1 and y not in found}
    if not once:
        return {}
    got = _approved_uses(files, root)
    if got is None:
        return {}
    before, anywhere = got
    after = _current_uses(root)
    in_looks_now = set().union(*(_names(k, v)[1] for k, v in now.items())) if now else set()
    return {x: y for x, y in once.items() if x not in in_looks_now and not after.get(x) and not anywhere.get(y)
            and before.get(x, 0) == after.get(y, 0)}


# ------------------------------------------------------------------ the guide
def seal(items: dict, files: dict | None = None) -> str:
    """The guide's seal: its looks and, once it keeps them, the approved look files' ids (``files``). An unkeyed hash:
    it catches a hand edit, not one made on purpose (files_problems holds ``files`` to git's history for that)."""
    what = {"files": files, "looks": items} if files else items
    return hashlib.sha256(json.dumps(what, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def load_guide(path: str = GUIDE) -> dict:
    """The style guide, read; a project that has none yet: an empty one (every look new, until the first approval)."""
    if not os.path.exists(path):
        return {"format": FORMAT, "approvals": [], "seal": seal({}), "looks": {}}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def compare(approved: dict, now: dict, files: dict | None = None, root: str = ROOT) -> dict:
    """What differs from the guide: {"new": {look: now}, "changed": {look: [approved, now]}, "gone": {look: approved}}.
    A look written otherwise (same_look) or renamed everywhere it's used (renames) is the same look: no difference.
    ``files``: the approved look files the renames are held to (the guide's, where it isn't said)."""
    diff = _compare(approved, now, {})
    if any(diff.values()):
        if files is None:
            files = load_guide().get("files") if os.path.exists(GUIDE) else None
        names = renames(approved, now, diff, files, root)
        if names:
            diff = _compare(approved, now, names)
    return diff


def _compare(approved: dict, now: dict, names: dict) -> dict:
    def index(looks_: dict, rename: bool) -> dict:
        out: dict = {}
        for key, value in looks_.items():
            ck, cv = same_look(*(_renamed(key, value, names) if rename and names else (key, value)))
            out.setdefault(ck, set()).add(cv)
        return out
    was, is_ = index(approved, True), index(now, False)

    def held(k, v, idx, rename=False):
        if rename and names:
            k, v = _renamed(k, v, names)
        ck, cv = same_look(k, v)
        return cv in idx.get(ck, ())
    diff: dict = {"new": {}, "changed": {}, "gone": {}}
    for k, v in now.items():
        if (k in approved and approved[k] == v) or held(k, v, was):
            continue
        if k in approved:
            diff["changed"][k] = [approved[k], v]
        else:
            diff["new"][k] = v
    for k, v in approved.items():
        if k not in now and not held(k, v, is_, True):
            diff["gone"][k] = v
    return diff


def fingerprint(diff: dict) -> str:
    """The sample's fingerprint: exactly these differences (a sample of other ones doesn't count)."""
    return hashlib.sha256(json.dumps(diff, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def pending(guide: dict | None = None, now: dict | None = None) -> dict:
    """What waits for approval — every look new, changed or gone since the guide (compare's) — as check, the board's
    line and review all take it: what check flags, review shows."""
    guide = (load_guide() if os.path.exists(GUIDE) else {}) if guide is None else guide
    return compare(guide.get("looks", {}), looks() if now is None else now, guide.get("files", {}))


MADE_WITH = (devpage.__file__, os.path.abspath(__file__), os.path.join(HERE, "style-sample.js"), os.path.join(HERE, "still.js"))


def made_from(before: str | None = None, root: str = ROOT) -> str:
    """The sample's inputs, as one hash: every file of MADE_FROM (its path and bytes: the web and theme files' folders, and [style] made_from), the Python that runs the demo, and
    where its Before came from (``before``: a folder or zip, or None for the approved files in git), and the scenes
    (SCENES: what's done on a page before it's looked through). Kept in sample.json;
    a sample whose inputs differ from now's is out of date (sample_shows), whatever looks it shows."""
    h = hashlib.sha256()
    h.update(json.dumps({"python": sys.version, "before": os.path.abspath(before) if before else None, "scenes": SCENES}).encode())
    for top in MADE_FROM:
        start = os.path.join(root, top)
        if os.path.isfile(start):
            paths = [start]
        else:
            paths = []
            for d, dirs, files in os.walk(start):
                dirs[:] = sorted(x for x in dirs if x != "__pycache__" and x != "node_modules")
                paths += [os.path.join(d, f) for f in sorted(files) if not f.endswith(".pyc") and f != ".DS_Store"]
        for path in paths:
            h.update(os.path.relpath(path, root).replace(os.sep, "/").encode() + b"\0")
            try:
                with open(path, "rb") as f:
                    h.update(hashlib.sha256(f.read()).digest())
            except OSError:
                h.update(b"-")
    for path in MADE_WITH:
        h.update(b"callboard/" + os.path.basename(path).encode() + b"\0")
        try:
            with open(path, "rb") as f:
                h.update(hashlib.sha256(f.read()).digest())
        except OSError:
            h.update(b"-")
    return h.hexdigest()


def sample_shows(diff: dict, out: str = SAMPLE) -> bool:
    """Whether the sample in ``out`` shows every look of ``diff`` as it is now (approving some since doesn't make it
    out of date), made from the code as it is now (made_from: the app, the demo, the tools that draw it, and the
    approved files as its Before); else it has to be made again before it's reviewed."""
    try:
        with open(os.path.join(out, "sample.json"), encoding="utf-8") as f:
            made = json.load(f)
    except (OSError, ValueError):
        return False
    if made.get("made_from") != made_from():   # (drawn by other code, or from another Before: not what one made now draws)
        return False
    shown = {(it["state"], it["look"]): it for it in made.get("items", [])}

    def in_sample(st, k, v):
        it = shown.get((st, k))
        return it is not None and v == {"new": it["now"], "changed": [it["was"], it["now"]], "gone": it["was"]}[st]
    return os.path.exists(os.path.join(out, "index.html")) and (made.get("fingerprint") == fingerprint(diff) or
                                                                 (bool(shown) and all(in_sample(st, k, v) for st in diff for k, v in diff[st].items())))


def made_by(diff: dict, out: str = SAMPLE) -> dict | None:
    """The sample in ``out`` when it shows ``diff`` already: what sample.json says of it (when it was made, with how many
    workers — None from one made before it said), else None."""
    if not sample_shows(diff, out):
        return None
    try:
        with open(os.path.join(out, "sample.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def problems(guide: dict | None = None, now: dict | None = None) -> list[str]:
    """Each look that differs from the guide, in words, and a guide that wasn't written by approve. [] when all agree."""
    out = guide_problems(guide)
    diff = pending(load_guide() if guide is None else guide, now)
    out += [f"new: {_short(k)}" for k in diff["new"]]
    out += [f"changed: {_short(k)}" for k in diff["changed"]]
    out += [f"gone: {_short(k)}" for k in diff["gone"]]
    return out


def _short(s: str, n: int = 160) -> str:
    return s if len(s) <= n else s[: n - 1] + "…"


def write_guide(items: dict, approval: dict, path: str = GUIDE, before: dict | None = None):
    """The guide with these looks, the approval added to its record. Only approve (and approve_looks, keep_unchanged) calls it."""
    old = before if before is not None else (load_guide(path) if os.path.exists(path) else {})
    doc = {
        "about": "The style guide: every look the app may wear, each approved by the maintainer from a sample "
                 "(callboard/style.py; StyleGuideTests). Written by callboard/style.py approve only: never edit it by hand.",
        "format": FORMAT,
        "approvals": old.get("approvals", []) + [approval],
        "seal": seal(items, old.get("files")),
        **({"files": old["files"]} if "files" in old else {}),   # (the approved app's look files: keep_approved's)
        "looks": dict(sorted(items.items())),
    }
    _dump_guide(doc, path)


def _dump_guide(doc: dict, path: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write("\n")


# ------------------------------------------------------------------ the sample
_STATE = re.compile(r"::?(hover|focus-visible|focus-within|focus|active|visited|before|after|placeholder|selection|marker|"
                    r"checked|disabled|first-letter|first-line|-?[a-z-]*scrollbar[a-z-]*)\b")


# The states the sample puts an element in for its pictures (style-sample.js force): the browser's forced pseudo-classes,
# and a form control's own properties. Another state in a selector (visited, placeholder, a scrollbar…) isn't pictured.
FORCED = ("hover", "focus", "focus-visible", "focus-within", "active")
PROPERTY_STATES = ("checked", "disabled", "indeterminate")
# The settings an @media rule can be pictured in (Playwright's context options); a rule for any other isn't.
MEDIA = {"prefers-reduced-motion:reduce": ("reducedMotion", "reduce"), "forced-colors:active": ("forcedColors", "active")}
FRAMES = (0, 0.25, 0.5, 0.75)   # how far through each animation or transition the filmstrip's pictures are taken
_PSEUDO = re.compile(r"::?([a-z-]+)")


def _state_target(sel: str) -> tuple[str, list[str]] | None:
    """A selector's element that a state is on, and the states (the compound with the first pictured state in it, its
    states taken out: ".card:hover .btn" -> (".card", ["hover"])); None when it names none."""
    m = re.search(r":(" + "|".join(FORCED + PROPERTY_STATES) + r")\b", sel)
    if not m:
        return None
    end, depth = m.end(), 0
    while end < len(sel) and (depth or sel[end] not in " >+~"):
        depth += {"(": 1, ")": -1}.get(sel[end], 0)
        end += 1
    compound = sel[:end]
    states = [s for s in _PSEUDO.findall(compound[compound.rfind(" ") + 1:]) if s in FORCED + PROPERTY_STATES]
    return _STATE.sub("", compound).strip() or "body", states


def finder(look: str, value) -> dict:
    """How the sample finds a look on the demo's pages: by selector, by style, by the animation it names, on the usual
    pages, or not at all; the part of the page it's in that has to be opened first (``open``: OPENS, an info bubble);
    and what it's photographed in: a ``width`` an @media rule takes, the ``media`` settings it
    takes (reduced motion, forced colours), the ``states`` its selector names (each [element, states]), and ``frames``
    when it moves (an animation, a transition: a filmstrip of FRAMES)."""
    kind, _, rest = look.partition(" ")
    if kind == "css":
        ctx, _, sel = rest.rpartition(" | ") if " | " in rest else ("", "", rest)
        if ctx.startswith("@keyframes"):
            return {"how": "code"}
        if sel.startswith("@keyframes "):
            return {"how": "animation", "name": sel.split(" ", 1)[1].strip(), "width": 1280, "frames": list(FRAMES)}
        if sel.startswith("@") or (ctx.startswith("@") and not sel):
            return {"how": "code"}
        if "print" in ctx:
            return {"how": "code"}
        m = re.search(r"max-width:(\d+)px", ctx)
        width = min(1280, int(m.group(1)) - 10) if m else 1280
        media = {}
        for feature in re.findall(r"\(([a-z-]+:[a-z-]+)\)", ctx):
            if feature in MEDIA:
                media[MEDIA[feature][0]] = MEDIA[feature][1]
        parts = [_STATE.sub("", p).strip() or "body" for p in sel.split(",")]
        out: dict[str, object] = {"how": "selector", "selectors": parts, "width": width}
        opens = [k for k, pat in OPENS.items() if any(pat.search(p) for p in parts)]
        if opens:
            out["open"] = opens[0]
        if media:
            out["media"] = media
        states = [t for t in (_state_target(p) for p in sel.split(",")) if t]
        if states:
            out["states"] = [list(t) for t in states]
        if re.search(r"(?:^|;)\s*(?:animation|transition)[\w-]*\s*:", str(value or "")):
            out["frames"] = list(FRAMES)
            if not states and re.search(r"(?:^|;)\s*transition", str(value or "")):
                out["states"] = [[parts[0], ["hover"]]]   # (a transition shows as the element changes: hovered, here)
        return out
    if kind == "inline":
        pat = re.escape(rest).replace(re.escape(HOLE), ".*")
        return {"how": "style", "pattern": "^" + pat + ";?$"}
    if kind == "svg":
        m = re.search(r'<svg\b[^>]*\bclass="([\w -]+)"', rest)
        if m and HOLE not in m.group(1):
            return {"how": "selector", "selectors": ["svg." + ".".join(m.group(1).split())], "width": 1280}
        return {"how": "code"}
    if kind == "sized":   # (the element by its tag, class and src: what a script fills in, left out)
        el = rest.rpartition(" | ")[2]
        m = re.match(r"<(\w+)", el)
        if not m:
            return {"how": "code"}
        sel = m.group(1)
        cls = _attr(el, "class")
        if cls and HOLE not in cls:
            sel += "".join("." + c for c in cls.split())
        src = _attr(el, "src")
        if src and HOLE not in src:
            sel += '[src="' + src.replace("\\", "\\\\").replace('"', '\\"') + '"]'
        return {"how": "selector", "selectors": [sel], "width": 1280}
    if kind in ("mark", "theme"):
        return {"how": "pages"}
    if kind == "file" and rest.endswith(DRAWN):   # (an image: itself, Before and After; a font, on the pages)
        return {"how": "image", "path": rest}
    if kind == "file":
        return {"how": "pages"}
    return {"how": "code"}   # scripted: its value is worked out as the page draws


def app_pages() -> list[str]:
    """Every page of the app, where the sample looks for each look: [style] page_names ("<script> /<the part that lists
    them>/ /<a page's name in it>/"), else sample_pages; the app's other pages (other_pages); and last its scenes (SCENES:
    a page as it is once something's done on it), each by its name."""
    m = re.match(r"(\S+)\s+/(.+)/\s+/(.+)/$", PAGE_NAMES)
    if not m:
        return list(dict.fromkeys(list(FIXED_PAGES) + other_pages() + list(SCENES)))
    try:
        with open(os.path.join(WEB, m.group(1)), encoding="utf-8") as f:
            part = re.search(m.group(2), f.read(), flags=re.S)
    except OSError:
        part = None
    names = re.findall(m.group(3), part.group(1) if part and part.groups() else part.group(0)) if part else []
    return list(dict.fromkeys((names or list(FIXED_PAGES)) + other_pages() + list(SCENES)))


def other_pages() -> list[str]:
    """The app's pages besides the one that draws the rest (the first of [style] pages): a sign-in page, say. Where the
    project's own demo serves the app, each is where [style] page_paths says, or its file under demo_static; so a look
    only such a page wears is photographed Before and After, not left to be judged by its code. (Served as plain files,
    with no demo of the project's own, every page is one already.)"""
    if not OWN_DEMO:
        return []
    return [PAGE_PATHS.get(name, STATIC.lstrip("/") + name) for name in PAGES[1:]]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _node_path() -> str:
    try:
        top = subprocess.run(["npm", "root", "-g"], capture_output=True, text=True, timeout=60).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        top = ""
    return os.pathsep.join(x for x in (os.environ.get("NODE_PATH", ""), top) if x)


_BLOB = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")


def keep_approved(root: str = ROOT, guide_path: str = GUIDE, repo: str = ROOT) -> dict:
    """The files the approved looks are read from, which approve keeps with the guide (the sample's Before): each kept
    in git (``git hash-object -w``, in ``repo``), and its blob id in the guide's ``files``. So the Before is the app's own
    files as git has them, readable in its history (``git show <id>``), never a copy nobody can read in a diff: once the
    files are committed as they were approved, every clone has them."""
    files = {}
    for rel in look_files(root):
        got = subprocess.run(["git", "-C", repo, "hash-object", "-w", f"--path={rel}", "--", own_file(root, rel)],
                             capture_output=True, text=True, timeout=60)
        if got.returncode or not _BLOB.match(got.stdout.strip()):
            raise RuntimeError(f"git couldn't keep {rel}: {got.stderr.strip()}")
        files[rel] = got.stdout.strip()
    guide = load_guide(guide_path)
    guide["files"] = dict(sorted(files.items()))
    guide["seal"] = seal(guide.get("looks", {}), guide["files"])
    _dump_guide({k: guide[k] for k in ("about", "format", "approvals", "seal", "files", "looks") if k in guide} | guide, guide_path)
    return files


def look_file(rel) -> bool:
    """Whether a path is one look_files names, in any tree: the theme file, the stylesheets, the scripts and pages, an
    image or font of the web folder. What the guide's ``files`` may hold, so a Before puts nothing else of the app in
    (its __init__.py, say, which the demo would run)."""
    rel = str(rel)
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    if (THEME_FILE and rel == THEME_FILE) or rel in {f"{WEB_REL}/{n}" for n in STYLESHEETS + SCRIPTS + PAGES}:
        return True
    web = WEB_REL.split("/")
    return parts[:len(web)] == web and len(parts) > len(web) and rel.endswith(IMAGES) and parts[-2] not in NOT_LOOKS


def files_problems(guide: dict, path: str = GUIDE, repo: str = ROOT, history: bool = True) -> list[str]:
    """What's wrong with the guide's ``files``, the code a sample's Before runs (the demo imports its theme file,
    [style] draws runs its decoration script): an entry that isn't a look file's blob id; and, held to git's history (a
    full clone: a copy from git archive or a shallow one has none to hold it to), ``files`` changed with no new approval
    (only approve writes them, with one), or a blob that isn't that file as committed with them."""
    files = guide.get("files") or {}
    out = [f"{GUIDE_REL}'s files has {rel!r}: {blob!r}, which isn't a look file's blob id"
           for rel, blob in sorted(files.items()) if not look_file(rel) or not _BLOB.match(str(blob))]
    if not files or not history or out:
        return out

    def git(*args):
        return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=60)
    top = git("rev-parse", "--show-toplevel")
    if (top.returncode or os.path.realpath(top.stdout.strip()) != os.path.realpath(repo)
            or git("rev-parse", "--is-shallow-repository").stdout.strip() != "false"):
        return out
    rel_guide = os.path.relpath(path, repo).replace(os.sep, "/")
    versions: list[tuple[str | None, dict]] = [(None, guide)]   # (newest first: the guide here, then each commit's)
    for c in git("log", "--format=%H", "--", rel_guide).stdout.split():
        try:
            versions.append((c, json.loads(git("show", f"{c}:{rel_guide}").stdout)))
        except ValueError:
            break
    k = 0   # (versions[k]: where these files came in)
    while k + 1 < len(versions) and (versions[k + 1][1].get("files") or {}) == files:
        k += 1
    older = versions[k + 1][1] if k + 1 < len(versions) else None
    # (the first files ever kept may come in on their own; after that, only with an approval)
    if older is not None and older.get("approvals") == versions[k][1].get("approvals") and any(v.get("files") for _, v in versions[k + 1:]):
        out.append(f"{GUIDE_REL}'s files changed with no approval (only callboard/style.py approve writes them): "
                   f"put it back as it was ('git checkout {GUIDE_REL}')")
    commit = versions[k][0]
    if commit is None:   # (approved here, not committed yet)
        return out
    for rel, blob in sorted(files.items()):
        if git("rev-parse", "--verify", "--quiet", f"{commit}:{rel}").stdout.strip() == blob:
            continue
        later = git("rev-list", f"{commit}..HEAD", "--", rel).stdout.split()   # (the files committed after the guide)
        if not any(git("rev-parse", "--verify", "--quiet", f"{c}:{rel}").stdout.strip() == blob for c in later):
            out.append(f"{GUIDE_REL}'s files has {rel} as {blob[:12]}, which isn't that file as committed with them "
                       f"({commit[:12]}) or since{STALE_FILE}")
    return out


# (said of a kept file that was changed after it was approved and committed so: no look is in it to approve, but the
# Before it keeps isn't in git for anyone else; once no look waits, check keeps the files as they are now: keep_unchanged)
STALE_FILE = (": it changed after it was approved. Once no look waits, 'callboard tool style check' keeps the files "
              "as they are now; then commit the guide")


def guide_problems(guide: dict | None = None) -> list[str]:
    """What's wrong with the guide itself, not a look: a seal that doesn't match its looks (it wasn't written by
    approve), and its ``files`` (files_problems). check says these apart from the looks waiting: a review shows looks,
    and has none of these to show."""
    history = guide is None   # (the guide here, held to git's history: one given isn't)
    guide = load_guide() if guide is None else guide
    out = []
    looks_, files = guide.get("looks", {}), guide.get("files") or None
    if guide.get("format") != FORMAT or guide.get("seal") != seal(looks_, files):
        out.append(f"{GUIDE_REL} wasn't written by callboard/style.py approve (its seal doesn't match its looks): "
                   f"put it back as it was ('git checkout {GUIDE_REL}')")
    return out + files_problems(guide, history=history)


def keep_unchanged(now: dict | None = None, keep=None) -> list[str]:
    """The maintainer's rule for the kept look files: a look file changed after it was approved, but every look is as
    the guide has it (none new, changed or gone), so nothing anyone sees changed. check keeps the files as they are now,
    with no approval asked (recorded "on": "no look changed", so files_problems holds them to an approval of their
    own). Only when that's all that's wrong with the guide: a seal that doesn't match, or files that aren't look files'
    blob ids, are put right by hand, never kept over. The files kept, by path ([] when it kept none)."""
    if not os.path.exists(GUIDE):
        return []
    guide = load_guide()
    if not guide.get("files"):
        return []
    found = guide_problems()
    if not found or any(STALE_FILE not in p for p in found):
        return []
    current = looks() if now is None else now
    if any(compare(guide.get("looks", {}), current, guide.get("files", {})).values()):
        return []
    kept = [p.split("'s files has ", 1)[1].split(" as ", 1)[0] for p in found]
    write_guide(current, {"date": datetime.date.today().isoformat(), "files": "kept again", "looks": 0,
                          "on": "no look changed"}, GUIDE, guide)
    (keep or keep_approved)()
    return kept


def approved_files(files: dict, into: str, repo: str = ROOT) -> list[str]:
    """The approved look files (the guide's ``files``: path -> blob id) written out of git into ``into``; what git
    here doesn't have (approved, never committed, and gone since) left out and named."""
    missing = []
    for rel, blob in sorted(files.items()):
        parts = str(rel).split("/")
        if not _BLOB.match(str(blob)) or not look_file(rel):
            raise RuntimeError(f"the guide's files has {rel!r}: {blob!r}, which isn't a look file's blob id")
        got = subprocess.run(["git", "-C", repo, "cat-file", "blob", blob], capture_output=True, timeout=60)
        if got.returncode:
            missing.append(rel)
            continue
        os.makedirs(os.path.join(into, *parts[:-1]), exist_ok=True)
        with open(os.path.join(into, *parts), "wb") as f:
            f.write(got.stdout)
    return missing


def _git_out(repo: str, *args: str) -> str | None:
    """What git says in ``repo``; None when it fails (no git, no commit, a path it doesn't have)."""
    try:
        got = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return got.stdout if got.returncode == 0 else None


def approved_commit(files: dict, repo: str = ROOT, back: int = 200) -> str | None:
    """The newest commit whose look files are all as the guide's ``files`` (path -> blob id) has them: HEAD, if they're
    as approved there; else the commit just before the newest one that changed them from that (of the last ``back``
    that changed any). None when no commit here has them all (approved, never committed as they were; or no git)."""
    paths = sorted(files)
    if not paths or not _git_out(repo, "rev-parse", "--verify", "-q", "HEAD^{commit}"):
        return None

    def as_approved(commit: str) -> bool:
        listed = _git_out(repo, "ls-tree", "-r", commit, "--", *paths)
        if listed is None:
            return False
        got = {line.split("\t", 1)[1]: line.split()[2] for line in listed.splitlines() if "\t" in line}
        return all(got.get(p) == files[p] for p in paths)
    changed = (_git_out(repo, "log", "--format=%H", f"-n{back}", "HEAD", "--", *paths) or "").split()
    for c in ["HEAD"] + [c + "^" for c in changed]:
        if as_approved(c):
            return (_git_out(repo, "rev-parse", "--verify", "-q", c + "^{commit}") or "").strip() or None
    return None


def export_commit(commit: str, into: str, repo: str = ROOT) -> None:
    """The whole of ``commit`` as committed (git archive): its app, server, headers and shared copies, nothing of the
    working tree, written into ``into`` (a temporary folder: never the repository, and no worktree for git to keep)."""
    # (run in the project's folder: a project in a folder of its repository gets just that folder, as git archive does;
    # a zip, which zipfile writes only inside ``into``, its links as plain files)
    got = subprocess.run(["git", "-C", repo, "archive", "--format=zip", commit], capture_output=True, timeout=300)
    if got.returncode:
        raise RuntimeError(f"git couldn't export {commit[:12]}: {got.stderr.decode(errors='replace').strip()}")
    os.makedirs(into, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(got.stdout)) as z:
        z.extractall(into)


def _copy_demo_tree(tree: str) -> None:
    """This tree's app and demo ([style] demo_tree: what the demo runs — the app, and what else it imports), copied
    into ``tree``: a Before's code where git has no commit to take it from."""
    skip = shutil.ignore_patterns("__pycache__", "*.pyc", "node_modules")
    for d in DEMO_TREE:
        if os.path.isdir(os.path.join(ROOT, d)):
            shutil.copytree(os.path.join(ROOT, d), os.path.join(tree, d), ignore=skip)
            continue
        os.makedirs(os.path.dirname(os.path.join(tree, d)), exist_ok=True)
        shutil.copy2(os.path.join(ROOT, d), os.path.join(tree, d))
        pkg = os.path.join(os.path.dirname(d), "__init__.py")   # (a package only part of which is copied: its own
        # __init__.py may want the rest, so an empty one stands in, and the demo still imports what was copied)
        if os.path.dirname(d) and os.path.isfile(os.path.join(ROOT, pkg)) and pkg not in DEMO_TREE and not os.path.exists(os.path.join(tree, pkg)):
            with open(os.path.join(tree, pkg), "w", encoding="utf-8") as fh:
                fh.write('"""The code a Before\'s demo imports, and nothing else (callboard/style.py: before_tree)."""\n')


def before_tree(src: str | dict, tmp: str, approved: dict | None = None, repo: str = ROOT) -> str:
    """The app as it was approved, run whole from committed code: the newest commit with every look file as the guide's
    ``files`` (``src``) has them (approved_commit), exported as it is, so its demo serves its own pages, scripts,
    headers and shared copies together — never today's server with the approved files put over it (today's pages,
    hashes and policies with another day's files, which a browser refuses). With no such commit (approved, never
    committed as they were), or a folder or zip given with --before: HEAD exported, with the look files from ``src``
    put over its own and any look file ``src`` doesn't have taken out; with no commit here at all, this tree's app and
    demo ([style] demo_tree) in place of HEAD. An image or font that's as the guide (``approved``) has it now stays as
    it is. Made in ``tmp``: a temporary folder, removed with it."""
    tree = os.path.join(tmp, "before")
    commit = approved_commit(src, repo) if isinstance(src, dict) else None
    if commit:
        export_commit(commit, tree, repo)
    else:
        if isinstance(src, dict):
            missing = approved_files(src, os.path.join(tmp, "approved"), repo)
            if missing:
                raise RuntimeError(f"git here doesn't have the approved {', '.join(missing)}")
            src = os.path.join(tmp, "approved")
        elif zipfile.is_zipfile(src):
            with zipfile.ZipFile(src) as z:
                z.extractall(os.path.join(tmp, "approved"))
            src = os.path.join(tmp, "approved")
        head = (_git_out(repo, "rev-parse", "--verify", "-q", "HEAD^{commit}") or "").strip()
        if head:
            export_commit(head, tree, repo)
        else:
            _copy_demo_tree(tree)
        for rel in look_files(tree):
            if not os.path.exists(os.path.join(src, rel)):
                os.remove(os.path.join(tree, rel))
        for base, _dirs, files in os.walk(src):
            for f in files:
                rel = os.path.relpath(os.path.join(base, f), src)
                if rel.split(os.sep)[0] in APP_TOPS and "__pycache__" not in rel:
                    os.makedirs(os.path.dirname(os.path.join(tree, rel)), exist_ok=True)
                    shutil.copy2(os.path.join(base, f), os.path.join(tree, rel))
    for look, now in file_looks(ROOT).items():
        rel = look[len("file "):]
        if (approved or {}).get(look) == now:
            os.makedirs(os.path.dirname(os.path.join(tree, rel)), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, rel), os.path.join(tree, rel))
    return tree


def stands_in(rel: str, tree: str) -> str | None:
    """For a new image, the image of the Before it's a variant of: the one whose name its own begins with, the longest
    (web/theatre-light.svg -> web/theatre.svg), of the same kind; None if there's none."""
    folder, name = os.path.split(rel)
    stem, ext = os.path.splitext(name)
    try:
        there = os.listdir(os.path.join(tree, folder))
    except OSError:
        return None
    best = max((f for f in there if f.endswith(ext) and f != name and stem.startswith(os.path.splitext(f)[0] + "-")),
               key=len, default=None)
    return f"{folder}/{best}" if best else None


def _demo(root: str, before: bool = False):
    """The demo ([style] demo: the command that starts the app on {port}) of a tree, on a port of its own; (process,
    url). ``before``: the approved app's, with before_env's settings too (how the approved app is to be run where
    today's wouldn't draw it as it was)."""
    import shlex
    port = _free_port()
    env = dict(os.environ, **DEMO_ENV, **(BEFORE_ENV if before else {}))
    cmd = [a.replace("{port}", str(port)) for a in shlex.split(DEMO)]
    if cmd and cmd[0] in ("python", "python3"):
        cmd[0] = sys.executable   # (the Python this runs on)
    proc = subprocess.Popen(cmd, cwd=root, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return proc, f"http://127.0.0.1:{port}"


def _answers(url: str) -> bool:
    for _ in range(120):
        try:
            urllib.request.urlopen(url + READY, timeout=2)
            return True
        except urllib.error.HTTPError:
            return True   # (it answers: that's the app up)
        except OSError:
            time.sleep(0.5)
    return False


CACHE_DAYS = 14        # (pictures kept for the next sample, unused this long: pruned)


def cache_folder(out: str = SAMPLE) -> str:
    """Where pictures are kept from one sample to the next (style-sample.js pageKey): ``out``/cache."""
    return os.path.join(out, "cache")


def cache_key(plan: dict) -> str:
    """What every kept picture's key starts with: the tools that draw it (MADE_WITH, by their bytes) and the plan's
    settings that change how a page is drawn (its looks, scenes, theme store, data, parts, what an undrawn page says).
    Its pages, items, moment and demos' addresses aren't in it: each picture's own key says its page and look, and every
    answer the page was given, byte for byte — data with a time in it differs at each start, so it's never kept."""
    h = hashlib.sha256(json.dumps({k: plan.get(k) for k in ("looks", "first", "store", "data", "opens", "scenes", "not_drawn")},
                                  sort_keys=True).encode())
    for path in MADE_WITH:
        try:
            with open(path, "rb") as f:
                h.update(hashlib.sha256(f.read()).digest())
        except OSError:
            h.update(b"-")
    return h.hexdigest()


def prune_cache(cache: str, days: float = CACHE_DAYS, now: float | None = None) -> int:
    """Kept pictures unused for ``days``, removed (each use touches them: style-sample.js keptBefore). How many files went."""
    now = time.time() if now is None else now
    gone = 0
    try:
        names = os.listdir(cache)
    except OSError:
        return 0
    for f in names:
        path = os.path.join(cache, f)
        try:
            if now - os.path.getmtime(path) > days * 86400:
                os.remove(path)
                gone += 1
        except OSError:
            pass
    return gone


def sample(out: str = SAMPLE, before: str | None = None, live=None, stop=None, accept: bool = True) -> int:
    """Each look that differs from the guide, photographed before (as approved) and after (now) on the demo's pages, in
    each theme and mode, side by side; the looks that come out the same are set aside. It's made in a folder of its own
    (out/making) and only replaces the last sample once it's done: one that fails leaves the last one as it was.
    ``live`` is told as it goes (review's page, open while it's made: _sample); ``stop`` set stops it. ``accept`` False
    (prepare: run by agents, never an approval): what drew exactly the same is held for the review to take in
    (sample.json's held), not written into the guide here."""
    import fcntl
    sample_folder(out)
    lock = open(os.path.join(out, ".sampling"), "w")  # noqa: SIM115 — (held while it's made: one sample at a time)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:   # (another is being made — callboard's board makes one: that one, once it's done, not another)
        print("A sample is already being made (callboard's Wardrobe, say): waiting for it.", flush=True)
        fcntl.flock(lock, fcntl.LOCK_EX)
        diff = pending()
        if sample_shows(diff, out) or not any(diff.values()):
            lock.close()
            return 0
    work = os.path.join(out, "making")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    try:
        started = made_from(before)
        rc = _sample(work, before, out, live, stop, accept)
        if rc == 0 and failed_captures(work) and made_from(before) != started and not (stop is not None and stop.is_set()):
            # (pictures that didn't draw, and the code changed while they were taken — a script the security policy
            # blocked, marked safe meanwhile: taken once more, before anyone is asked to approve what they show)
            print("Some pages didn't finish drawing, and the code changed while the sample was made (a security policy, say): "
                  "making it once more.", flush=True)
            shutil.rmtree(work, ignore_errors=True)
            os.makedirs(work)
            rc = _sample(work, before, out, live, stop, accept)
        if rc == 0 and os.path.exists(os.path.join(work, "index.html")):
            for f in os.listdir(out):
                if f.endswith(".png") or f in ("index.html", "sample.json", "plan.json"):
                    os.remove(os.path.join(out, f))
            for f in os.listdir(work):
                os.replace(os.path.join(work, f), os.path.join(out, f))
        elif rc != 0 and os.path.exists(os.path.join(out, "index.html")):
            print(f"The last sample is still there: {os.path.relpath(os.path.join(out, 'index.html'), os.getcwd())}", file=sys.stderr)
        return rc
    finally:
        shutil.rmtree(work, ignore_errors=True)
        lock.close()


def sample_folder(out: str) -> None:
    """The sample's folder, made, with a .gitignore of its own that ignores all of it: the sample is made output (pictures,
    a page written from style.py, its lock and log), never the project's code, so git never keeps it and the check tools,
    which read what git keeps or would (checks.project_files), never lint it — in every project, whatever its own
    .gitignore says. (One already kept in git stays kept until it's taken out: git rm -r --cached.)"""
    os.makedirs(out, exist_ok=True)
    ignore = os.path.join(out, ".gitignore")
    if not os.path.exists(ignore):
        with open(ignore, "w", encoding="utf-8") as f:
            f.write("# Wardrobe's sample: made by 'callboard tool style sample', never kept in git.\n*\n")


def failed_captures(folder: str) -> int:
    """How many of the sample's pictures in ``folder`` couldn't be taken fairly (sample.json's failed: a page that didn't
    finish drawing, or whose security policy blocked something: style-sample.js); 0 when it says none."""
    try:
        with open(os.path.join(folder, "sample.json"), encoding="utf-8") as f:
            return int(json.load(f).get("failed") or 0)
    except (OSError, ValueError, TypeError):
        return 0


def _sample(out: str, before: str | None, shown: str, live=None, stop=None, accept: bool = True) -> int:
    """The sample, made in ``out``. ``live(state)``, if given, is told what's known as it goes — {"items", "shots", "done"
    (the ids of the looks with all their pictures), "off", "compared", "source", "fingerprint", "folder" (where their
    pictures are)} — once the looks are known (no pictures yet), then each time more of them have all their pictures."""
    started = time.time()
    inputs = made_from(before)   # (as they are as it starts: a file changed while it draws makes it out of date)
    approved = load_guide()["looks"] if os.path.exists(GUIDE) else {}
    diff = compare(approved, looks())
    count = sum(len(v) for v in diff.values())
    if not count:
        print("Every look is in the style guide: nothing to sample.")
        return 0
    # its one bar from the start (the demos take a few seconds to answer, the pictures longer): the steps before the
    # pictures, then the pages photographed on the same count (_pictures), filled once
    steps = Progress(4, unit="steps done", bar="style").alone()   # (a step at a time, until the browser's pages: _pictures)
    if not DEMO:
        steps.clear()
        print("No sample: say how the app is started for its pictures ([style] demo: a command, {port} the port it listens on).", file=sys.stderr)
        return 1
    steps.show("checking for Playwright", ticking=True)
    _moved("checking for Playwright")
    missing = _no_playwright()
    if missing:
        steps.clear()
        print(f"Playwright isn't installed for node ({missing}). Install it: {_install_hint()}",
              file=sys.stderr)
        return 1
    steps.draw("Playwright found")
    for problem in SCENE_PROBLEMS:   # (that line left out: the rest of the scene as it reads)
        print(f"  {problem}", file=sys.stderr)
    kept = (load_guide().get("files") if os.path.exists(GUIDE) else None) or None
    held = files_problems(load_guide()) if kept and not before else []
    # (a kept file changed after it was approved and never committed as it was approved — STALE_FILE — is still the
    # approved code, if git here has its blob: the Before is that, put over HEAD (before_tree), not none at all; anything
    # else wrong with the files means code the Before would run that isn't as approved: none of it)
    stale = [p for p in held if STALE_FILE in p]
    if len(stale) < len(held):
        print(f"  No Before: {next(p for p in held if STALE_FILE not in p)}", file=sys.stderr)
        kept = None
    elif stale:
        print(f"  The Before is the approved files as git here keeps them, put over the last commit: {len(stale)} "
              f"{'weren' if len(stale) != 1 else 'wasn'}'t committed as approved ({stale[0].split(' files has ', 1)[1].split(',', 1)[0]}"
              f"{' …' if len(stale) > 1 else ''}).", file=sys.stderr)
    src = before or kept
    if not before and kept:   # (all of them out of git, or no Before: one missing would make a Before that isn't the approved app)
        with tempfile.TemporaryDirectory() as probe:
            missing = approved_files(kept, probe)
        if missing:
            print(f"  No Before: git here doesn't have the approved {', '.join(missing[:3])}{' …' if len(missing) > 3 else ''} "
                  "(approved, but not committed as they were).", file=sys.stderr)
            src = None
    if before and not (os.path.isdir(before) or zipfile.is_zipfile(before)):
        steps.clear()
        print(f"There's no folder (or zip) {before} to take the Before from.", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as tmp:
        steps.show("the Before: the approved app, from git", ticking=True)
        _moved("the Before: the approved app, from git")
        tree = before_tree(src, tmp, approved) if src else None
        steps.draw("the Before ready")
        off = compare(approved, looks(tree), root=tree) if tree else None   # (where the Before isn't quite as the guide has it)
        items = []
        spaced: dict = {}   # (a mark's code as written, each side: {"now": …, "was": …}, read once, where there's one)
        for state in ("new", "changed", "gone"):
            for look, v in diff[state].items():
                was, now = (None, v) if state == "new" else (v[0], v[1]) if state == "changed" else (v, None)
                find = finder(look, now if state != "gone" else was)
                if find["how"] == "image":
                    find["files"] = {"before": os.path.join(tree, find["path"]) if tree else None, "after": os.path.join(ROOT, find["path"])}
                    find["files"] = {k: p if p and os.path.exists(p) else None for k, p in find["files"].items()}
                    if tree and not find["files"]["before"]:
                        was_file = stands_in(find["path"], tree)
                        if was_file:   # a new image (theatre-light.svg): Before, the one it's a variant of (theatre.svg)
                            find["files"]["before"] = os.path.join(tree, was_file)
                            find["instead"] = was_file
                items.append({"id": len(items), "state": state, "look": look, "was": was, "now": now, "find": find,
                              "side": "before" if state == "gone" and tree else "after"})
                if look.startswith("mark "):
                    if not spaced:
                        spaced.update(now=written_marks(), was=written_marks(tree) if tree else {})
                    items[-1]["shown"] = [_written_as(spaced["was"].get(look), was), _written_as(spaced["now"].get(look), now)]
        fp = fingerprint(diff)
        source = before or (f"the approved files in git ({GUIDE_REL})" if src else None)
        told = {"items": items, "shots": {}, "done": set(), "off": off, "compared": bool(src), "source": source,
                "fingerprint": fp, "folder": out}
        if live:
            live(dict(told))

        def partial(shots, done):
            if live:
                live(dict(told, shots=shots, done=done))
        demos = [_demo(ROOT)] + ([_demo(tree, before=True)] if tree else [])
        try:
            steps.show(f"starting the demo{'s' if len(demos) != 1 else ''}", ticking=True)
            _moved("starting the demos")
            if not all(_answers(url) for _p, url in demos):   # (each given a minute)
                steps.clear()
                print(f"The demo didn't start within a minute. To see why: {DEMO.replace('{port}', '8000')}", file=sys.stderr)
                return 1
            steps.draw("demos answering")
            steps.show("opening the pages (Playwright, Chromium)", ticking=True)
            _moved("opening the pages (Playwright, Chromium)")
            plan = {"looks": [{"theme": t, "mode": m, "name": n} for t, m, n in LOOKS], "pages": app_pages(), "fixed": FIXED_PAGES,
                    "first": THEME_FIRST, "store": THEME_STORE, "data": DATA_AT,
                    "opens": {k: {"part": v[0], "by": v[1], "id": v[2]} for k, v in OPEN_PARTS.items()}, "packages": PACKAGES,
                    "scenes": SCENES,
                    "not_drawn": list(NOT_DRAWN),
                    "items": items, "after": demos[0][1], "before": demos[1][1] if tree else None,
                    "time": int(time.time() * 1000),   # (both sides see the same moment: "3 min ago" reads alike)
                    "cache": cache_folder(shown)}
            plan["cache_key"] = cache_key(plan)
            with open(os.path.join(out, "plan.json"), "w", encoding="utf-8") as f:
                json.dump(plan, f, ensure_ascii=False)
            pool: list = []
            shots = _pictures(out, steps, pool, partial, stop)
            if shots is None:
                return 1
        finally:
            for proc, _url in demos:
                proc.terminate()
                proc.wait(10)
    # a look that drew exactly the same Before and After, in every theme and mode on every page that draws it, changes
    # nothing anyone sees: it goes into the guide here, with no approval asked (the maintainer's rule); what changed what's
    # drawn, or isn't drawn on the demo pages, still waits for the review
    held: list = []
    if src and accept:
        accepted = accept_same(items, shots, looks())
        if accepted:
            print(f"  {len(accepted)} look{'s' if len(accepted) != 1 else ''} drew exactly the same before and after: "
                  "into the style guide, no approval needed.")
    elif src:   # (prepare: never written into the guide here — the review takes them in as it opens: take_held)
        held = same_ids(items, shots)
    counts = _page(out, items, shots, fp, off, bool(src), source)
    # (the pictures of what differs only: a pair the same before and after isn't shown, so isn't kept)
    files = kept_pictures(shots, bool(src))
    for f in os.listdir(out):
        if f.endswith(".png") and f not in files:
            os.remove(os.path.join(out, f))
    with open(os.path.join(out, "sample.json"), "w", encoding="utf-8") as f:
        json.dump({"fingerprint": fp, "made_from": inputs, "made": datetime.datetime.now().isoformat(timespec="seconds"), "looks": count,
                   "workers": pool[0] if pool else None, "took": round(time.time() - started),
                   "seen": counts["seen"], "code": counts["code"], "same": counts["same"], "failed": counts.get("failed", 0), "shots": sorted(files),
                   "held": held, "kept": KEPT[0], "taken": KEPT[1],
                   "items": [{k: it[k] for k in ("id", "state", "look", "was", "now")} for it in items]}, f, indent=1)
    os.remove(os.path.join(out, "plan.json"))
    prune_cache(cache_folder(shown))
    if feeding() and pool:   # (on callboard's board: its block's bar, full, says how the sample was made)
        steps.workers = pool[0]
        steps.finished = f"{count} look{'s' if count != 1 else ''} · sample made with {pool[0]} worker{'s' if pool[0] != 1 else ''}"
        steps.clear()
    where = os.path.relpath(os.path.join(shown, "index.html"), os.getcwd())
    print(f"The sample of {count} look{'s' if count != 1 else ''}: {where}")
    if KEPT[0]:
        print(f"  {KEPT[0]} look{'s' if KEPT[0] != 1 else ''}' pictures kept from before (nothing that draws them changed), {KEPT[1]} taken now.")
    if src:
        print(f"  {counts['seen']} changed what's drawn, {counts['code']} aren't drawn on the demo pages (judge by the code), "
              f"{counts['same']} drew exactly the same before and after.")
        if counts.get("failed"):
            print(f"  {counts['failed']} picture{'s' if counts['failed'] != 1 else ''} couldn't be taken fairly (a page that didn't finish "
                  "drawing, or that its security policy blocked a script of): the review page says which. Those aren't changes in the look.")
    else:
        print("  No Before to compare with (approve keeps the approved files in git; or give one: sample --before <folder>).")
    print(f"For the maintainer to see and approve them: '{REVIEW}'")
    return 0


def _install_hint() -> str:
    where = os.path.relpath(PACKAGES, ROOT) if PACKAGES else "."
    return f"npm install --prefix {where} playwright && npx --prefix {where} playwright install chromium"


def _no_playwright() -> str:
    """Why node can't load Playwright (callboard/style-sample.js needs it: the project's own install, [style] packages,
    or one node finds by itself), quickly, before the demos are started; "" when it can."""
    try:
        got = subprocess.run(["node", "-e", "require('module').createRequire(process.argv[1]+'/x.js').resolve('playwright')", PACKAGES or ROOT],
                             cwd=ROOT, env=dict(os.environ, NODE_PATH=_node_path()), capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    return "" if got.returncode == 0 else (got.stderr.strip().splitlines() or ["it isn't found"])[0]


KEPT = [0, 0]   # (the last sample's looks on pages: pictures kept from before, and taken — style-sample.js pageKey)
MOVED: list[Any] = [0.0, ""]   # (when the sample last moved, and what it was doing: review's /live says how long it's been quiet)


def _moved(doing: str) -> None:
    """The sample moved on (a step, a page photographed): review's page and its server wait on it (devpage.WAIT)."""
    MOVED[0], MOVED[1] = time.time(), doing


def _pictures(out: str, waiting: Progress | None = None, workers: list | None = None, partial=None, stop=None):
    """callboard/style-sample.js's pictures, with the dev tools' progress bar (on ``waiting``'s, the steps before them: the
    pages added to its count once it knows how many, one bar filled once): {item id: [pair, ...]}, or None.
    ``partial(shots, done)`` is told each time more looks have all their pictures (review shows them as they come);
    ``stop`` set (review's page closed while it's made) stops it: None."""
    KEPT[0] = KEPT[1] = 0
    node = subprocess.Popen(["node", os.path.join(HERE, "style-sample.js"), out],
                            cwd=ROOT, env=dict(os.environ, NODE_PATH=_node_path()), stdout=subprocess.PIPE, text=True)
    bar, shots, before = None, {}, 0
    for line in node.stdout or []:
        if stop is not None and stop.is_set():
            node.terminate()
            break
        msg = json.loads(line)
        _moved("taking the pictures" + (f": {msg['page']}" if msg.get("page") else ""))
        if msg.get("kept") is not None:   # (a page's looks: how many had their pictures kept from before)
            KEPT[0] += int(msg["kept"])
            KEPT[1] += int(msg.get("taken") or 0)
        elif msg.get("partial") is not None:
            if partial:
                partial(msg["partial"]["shots"], {int(i) for i in msg["partial"]["done"]})
        elif msg.get("total") is not None:   # (it says again once it knows which pages it needs in each look)
            if bar:
                bar.total = before + msg["total"]
            else:
                if waiting is not None:   # (the pages on the steps' count: one bar)
                    waiting.draw("pages opened")
                    before, bar = waiting.total, waiting
                    bar.more(msg["total"])
                else:
                    bar = Progress(msg["total"], unit="pages looked at")
                bar.workers = msg.get("workers")   # (the browser's pages at once: style-sample.js's pool)
                if isinstance(bar.workers, int) and bar.workers > 0:   # (none known at work until a page says how many are: the row's count once done is the most that were)
                    bar.busy, bar.has = 0, bar.workers
                else:
                    bar.busy = bar.has = None
                if workers is not None and isinstance(msg.get("workers"), int):
                    workers.append(msg["workers"])   # (kept with the sample: how it was made)
                bar.finished = "pages · photographed for the sample"
        elif msg.get("page") and bar:
            if isinstance(msg.get("busy"), int) and bar.workers:   # (the browser's pages at work now, of its pool: the row's "5/8 workers")
                bar.busy, bar.has = min(msg["busy"], bar.workers), bar.workers
            bar.draw(msg["page"])
        elif msg.get("shots") is not None:
            shots = msg["shots"]
    code = node.wait()
    for b in {id(b): b for b in (bar, waiting) if b}.values():
        b.clear()
    if stop is not None and stop.is_set():
        return None
    if code:
        print("Playwright couldn't take the pictures (see above). It needs: 'npm ci --prefix dev', then 'npx --prefix dev playwright install chromium'",
              file=sys.stderr)
        return None
    return shots


def _esc(s) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def pair_shown(pair: dict, compared: bool) -> bool:
    """A pair of pictures the review page shows: one that differs (with no Before, any drawn at all). A rule drawn on the
    page that another wins over (unseen: taken off, the same picture) is shown, and said, even where Before and After
    came out alike: what's to judge is that it changes nothing."""
    return not (compared and pair.get("same")) or bool(pair.get("unseen"))


def kept_pictures(shots: dict, compared: bool) -> set:
    """The picture files the review page shows (pair_shown): the sample keeps these, and only these, so no picture on the
    page is one the sample took away."""
    return {f for ps in shots.values() for pair in ps if pair_shown(pair, compared)
            for f in (pair.get("before"), pair.get("after"), pair.get("diff")) if f}


def sort_looks(items: list, shots: dict, compared: bool) -> dict:
    """The looks by what the maintainer has to do with them: {"seen": [group], "code": [item], "same": [item]}.
    seen: drawn otherwise somewhere (or, with no Before, drawn at all), each group the looks that changed the same
    pictures, with those pictures; code: drawn on no demo page; same: drawn, and the same before and after everywhere."""
    groups, code, same = {}, [], []
    for it in items:
        pairs = shots.get(str(it["id"]), [])
        if not pairs:
            code.append(it)
            continue
        differ = [p for p in pairs if pair_shown(p, compared)]
        if not differ:   # (a picture that couldn't show what it was for — a state not put on, nothing moving — isn't "the same")
            (same if all(p.get("caught") is not False for p in pairs) else code).append(it)
            continue
        key = tuple((p["label"], p.get("before"), p.get("after")) for p in differ)
        if any(p.get("error") for p in differ):   # (a look that couldn't be photographed: on its own card, why said)
            key += (("error", it["id"]),)
        g = groups.setdefault(key, {"pairs": differ, "items": [], "alike": []})
        g["items"].append(it)
        g["alike"] = sorted({p["label"] for p in pairs if compared and p.get("same")} | set(g["alike"]))
    return {"seen": one_spot(list(groups.values())), "code": code, "same": same}


def _overlap(a: dict | None, b: dict | None) -> float:
    """How much two crops of a page cover the same spot: their overlap over the smaller one (0 to 1)."""
    if not a or not b:
        return 0.0
    w = min(a["x"] + a["width"], b["x"] + b["width"]) - max(a["x"], b["x"])
    h = min(a["y"] + a["height"], b["y"] + b["height"]) - max(a["y"], b["y"])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h / max(1.0, min(a["width"] * a["height"], b["width"] * b["height"]))


def one_spot(groups: list, enough: float = 0.5) -> list:
    """The groups of looks photographed at the same spot (one change made of several rules: a vine's position, size and
    colour) on one card: two groups whose crops on every page they share cover mostly the same place. A card shows, on
    each page, the biggest of its crops there (it holds the others), and lists every look."""
    def spots(g):
        return {p["label"]: p.get("clip") for p in g["pairs"]}
    parent = list(range(len(groups)))

    def top(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i in range(len(groups)):
        for j in range(i + 1, len(groups)):
            a, b = spots(groups[i]), spots(groups[j])
            shared = set(a) & set(b)
            if shared and all(_overlap(a[k], b[k]) >= enough for k in shared):
                parent[top(j)] = top(i)
    merged: dict[int, list] = {}
    for i in range(len(groups)):
        merged.setdefault(top(i), []).append(groups[i])
    out = []
    for gs in merged.values():
        if len(gs) == 1:
            out.append(gs[0])
            continue
        best: dict[str, dict] = {}
        for g in gs:
            for p in g["pairs"]:
                c = p.get("clip") or {}
                if p["label"] not in best or c.get("width", 0) * c.get("height", 0) > \
                        (best[p["label"]].get("clip") or {}).get("width", 0) * (best[p["label"]].get("clip") or {}).get("height", 0):
                    best[p["label"]] = p
        order = [p["label"] for g in gs for p in g["pairs"]]
        out.append({"pairs": [best[k] for k in dict.fromkeys(order)], "items": [it for g in gs for it in g["items"]],
                    "alike": sorted({a for g in gs for a in g["alike"]})})
    return out


# ------------------------------------------------------------------ change groups
# Looks that change together are reviewed, and approved, together: a change group is every look linked to another by
# what its code says — a custom property one defines (a rule's --x:, a theme's colour) and another uses (var(--x)),
# variables one approved rule defines that several start using,
# a variable several start using, the same selector in another context (.x and :root[data-mode="dark"] .x, or under
# an @media) or a rule in a context and the context's own rule (:root[data-mode="dark"]), a rule gone whose
# declarations are a new rule's (moved) — or by the sample's pictures (looks that changed the same pictures: one card,
# sort_looks). Each set of looks so linked is one group, so a look is in exactly one; a group is approved whole, never
# a look of it alone (review refuses a part: whole_groups), and its Approve waits until each of its pictures was seen.
_DEFINES = re.compile(r"(?:^|[;{‖])\s*(--[\w-]+)\s*:")
_USES = re.compile(r"var\(\s*(--[\w-]+)")
_CONTEXT = re.compile(r"^(?:(?::root|html|body)?(?:\[[^\]]+\])+\s*>?\s*|(?::root|html)\s+)(?=\S)")


def look_defines(look: str, value) -> set:
    """The custom properties a look sets: a rule's --x: declarations, or a theme's colour (theme <id>/<mode> <name>: --<name>)."""
    kind, _, rest = look.partition(" ")
    if kind == "theme":
        head, _, name = rest.rpartition(" ")
        return {"--" + name} if "/" in head and re.fullmatch(r"[\w-]+", name or "") else set()
    return set(_DEFINES.findall(str(value or ""))) if kind in ("css", "inline") else set()


def look_uses(value) -> set:
    """The custom properties a look's value reads (var(--x))."""
    return set(_USES.findall(str(value or "")))


def _selector_list(look: str) -> list[str]:
    kind, _, rest = look.partition(" ")
    if kind != "css":
        return []
    sel = rest.rpartition(" | ")[2] if " | " in rest else rest
    return [] if sel.startswith("@") else [p.strip() for p in _top_split(sel, ",") if p.strip() and p != ","]


def look_selectors(look: str) -> set:
    """A css look's selectors without their context: each of its list, with what puts it in a theme or mode before it
    (:root[data-mode="dark"] .x: .x) left off, its @media or other at-rule left off too. No css: none."""
    return {_CONTEXT.sub("", p) for p in _selector_list(look)}


def look_contexts(look: str) -> set:
    """What puts a css look's selectors in a theme or mode (:root[data-mode="dark"] .x: :root[data-mode="dark"])."""
    return {m.group(0).strip().rstrip(">").strip() for m in map(_CONTEXT.match, _selector_list(look)) if m}


def change_groups(items: list, cards: list | None = None, approved: dict | None = None) -> list[dict]:
    """The looks of a sample in change groups (see above): [{"items": [item], "variables": [the custom properties that
    link them], "selectors": [the selectors written in more than one context], "moved": rules moved, "pictures": linked
    by the pictures}], in the order of their first look. ``cards``: sort_looks' "seen" groups, whose looks changed the
    same pictures. ``approved``: the guide's looks, for the variables a rule there defines (html's --side-dim): the looks
    that start using variables one approved rule defines are one change of it too. A look linked to none is a group of
    its own."""
    ids = [it["id"] for it in items]
    parent = {i: i for i in ids}

    def top(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def join(a, b):
        parent[top(a)] = top(b)
    defs: dict = {}
    sels: dict = {}
    moved: dict = {}
    for it in items:
        for v in (it.get("was"), it.get("now")):
            for d in look_defines(it["look"], v):
                defs.setdefault(d, set()).add(it["id"])
        for s in look_selectors(it["look"]):
            sels.setdefault(s, set()).add(it["id"])
        value = it.get("now") if it["state"] == "new" else it.get("was") if it["state"] == "gone" else None
        if it["look"].startswith("css ") and value:
            moved.setdefault(value, {"new": set(), "gone": set()})[it["state"]].add(it["id"])
    variables: dict = {}
    adopted: dict = {}
    for it in items:
        for u in look_uses(it.get("now")) - look_uses(it.get("was")):   # (a variable it starts using: one change, the others that do too)
            adopted.setdefault(u, set()).add(it["id"])
        for v in (it.get("was"), it.get("now")):
            for u in look_uses(v):
                for d in defs.get(u, ()):
                    if d != it["id"]:
                        join(it["id"], d)
                        variables.setdefault(it["id"], set()).add(u)
                        variables.setdefault(d, set()).add(u)
    blocks: dict = {}
    for look, value in (approved or {}).items():   # (an approved rule that defines what they start using: one block)
        for d in look_defines(look, value) & set(adopted):
            blocks.setdefault(look, set()).update(adopted[d])
            for i in adopted[d]:
                variables.setdefault(i, set()).add(d)
    for got in blocks.values():
        first = min(got)
        for i in got:
            join(i, first)
    for u, got in adopted.items():
        if len(got) > 1:
            first = min(got)
            for i in got:
                join(i, first)
                variables.setdefault(i, set()).add(u)
    selectors: dict = {}
    for it in items:   # (a rule in a theme's or mode's context, and that context's own rule: one block of the theme)
        for c in look_contexts(it["look"]):
            sels.setdefault(c, set()).add(it["id"])
    for s, got in sels.items():
        if len(got) > 1:
            first = min(got)
            for i in got:
                join(i, first)
                selectors.setdefault(i, set()).add(s)
    moves: dict = {}
    for pair in moved.values():
        if pair["new"] and pair["gone"]:
            first = min(pair["new"])
            for i in pair["new"] | pair["gone"]:
                join(i, first)
            moves.update(dict.fromkeys(pair["new"], 1))   # (counted once, by the rule it's now)
    pictured: set = set()
    for card in cards or []:
        got = [it["id"] for it in card["items"] if it["id"] in parent]
        for i in got[1:]:
            join(i, got[0])
        if len(got) > 1:
            pictured.update(got)
    out: dict = {}
    for it in items:
        g = out.setdefault(top(it["id"]), {"items": [], "variables": set(), "selectors": set(), "moved": 0, "pictures": False})
        g["items"].append(it)
        g["variables"] |= variables.get(it["id"], set())
        g["selectors"] |= selectors.get(it["id"], set())
        g["moved"] += moves.get(it["id"], 0)
        g["pictures"] = g["pictures"] or it["id"] in pictured
    return [dict(g, variables=sorted(g["variables"]), selectors=sorted(g["selectors"])) for g in out.values()]


def whole_groups(items: list, ids, approved: dict) -> tuple[list, dict]:
    """Of the looks asked to be approved (``ids``), the ones whose change group is asked for whole: every look of it the
    guide (``approved``) doesn't have as the sample shows it yet. (those ids, {refused id: why}) — a group is seen, and
    approved, together, never in part."""
    def waits(it):
        return it["look"] in approved if it["state"] == "gone" else approved.get(it["look"]) != it["now"]
    asked = set(ids)
    keep, refused = [], {}
    in_group = {it["id"]: g for g in change_groups(items, approved=approved) for it in g["items"]}
    for i in ids:
        g = in_group.get(i)
        rest = [it["id"] for it in g["items"] if waits(it) and it["id"] not in asked] if g else []
        if g and rest:
            refused[i] = f"part of a group of {len(g['items'])} looks that change together: approve the group whole"
        else:
            keep.append(i)
    return keep, refused


_LOOK_OF = {"new": "New", "changed": "Changed", "gone": "Gone"}

# (a group's card: how many of its pictures have been on screen, filled in by the page — its Approve waits on all of them)
_SEEN = '<p class="px seen" role="status"></p>'


def _links_said(g: dict) -> str:
    """What links a change group's looks, in words."""
    def some(xs, n=4):
        return ", ".join(f"<code>{_esc(x)}</code>" for x in xs[:n]) + (f" and {len(xs) - n} more" if len(xs) > n else "")
    said = ([f"the variable{'s' if len(g['variables']) != 1 else ''} {some(g['variables'])}"] if g["variables"] else []) + \
        ([f"{some(g['selectors'])} written in more than one context"] if g["selectors"] else []) + \
        ([f"{g['moved']} rule{'s' if g['moved'] != 1 else ''} moved"] if g["moved"] else []) + \
        (["the same pictures"] if g["pictures"] else [])
    return "Linked by " + ("; ".join(said) if said else "their code") + "."


def _ids(items) -> str:
    return ",".join(str(it["id"]) for it in items)


def _ok(items, text: str = "Approve") -> str:
    """The button that approves these looks: shown only when the page is served by callboard/style.py review."""
    return f'<button type="button" class="ok" data-ids="{_ids(items)}" hidden>{_esc(text)}</button>'


_REVIEW_BAR = ('<div class="bar"><p class="offline">To approve on this page, run <code>callboard tool style review</code> at a '
               'terminal: it opens this page with Approve buttons. An approved change leaves the page.</p>'
               '<p class="online" hidden><span class="tally"><span class="pill good"></span><span class="pill left"></span></span>'
               '<button type="button" class="ok all">Approve all</button> <span class="msg" role="status"></span></p>'
               '<div class="alldone" hidden role="status"><b></b><span>Commit <code>' + GUIDE_REL + '</code> with the '
               'files as they were approved.</span></div></div>')


_REDRAW = ('<button type="button" class="redraw" title="Make the sample again from the code as it is now (a style changed since '
           'this page opened): no need to close and open it">Re-draw</button>')


_TOP_END = '<span class="tools"></span></div>'   # (where the page's top row ends: Re-draw goes in it, at the right)


def _top(redraw: bool, busy: bool = False) -> str:
    """The page's top row: the logo at the left and (``redraw``) Re-draw at the right, off while the sample's made
    (``busy``)."""
    button = (_REDRAW.replace("<button ", "<button disabled ", 1) if busy else _REDRAW) if redraw else ""
    return '<div class="top">' + devpage.wardrobe_logo() + _TOP_END.replace("></span>", ">" + button + "</span>", 1)


def _with_redraw(page: str) -> str:
    """A sample's page as sample wrote it (index.html: no Re-draw, opened as a file there's nothing to press it for),
    given its Re-draw button, at the top right, for review to serve."""
    return page if _REDRAW in page else page.replace(_TOP_END, _TOP_END.replace("></span>", ">" + _REDRAW + "</span>", 1), 1)


def _swatch(v) -> str:
    # (its colour by a rule of the page's own <style>, _swatches': the page has no style="...", so its policy needs none)
    return f'<span class="sw" data-c="{_esc(v)}"></span>' if v and re.fullmatch(r"#[0-9A-Fa-f]{3,8}", str(v)) else ""


def _swatches(html: str) -> str:
    """The rules that colour the page's swatches (_swatch), one for each colour on it."""
    return "".join(f'.sw[data-c="{c}"]{{background:{c}}}' for c in sorted(set(re.findall(r'<span class="sw" data-c="(#[0-9A-Fa-f]{3,8})">', html))))


# A drawing's own markup, drawn on the review page: only the parts that draw (shapes, their colours and geometry), so
# nothing in it can run, load or style the page (and the page's Trusted Types policy, strictHTML, takes it as it is).
_SVG_TAGS = {"svg", "g", "defs", "path", "circle", "ellipse", "rect", "polygon", "polyline", "line", "linearGradient",
             "radialGradient", "stop", "clipPath", "mask"}
_SVG_ATTRS = {"d", "fill", "fill-rule", "fill-opacity", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin",
              "stroke-miterlimit", "stroke-dasharray", "stroke-dashoffset", "stroke-opacity", "clip-rule", "opacity",
              "transform", "viewBox", "cx", "cy", "r", "rx", "ry", "fx", "fy", "x", "y", "x1", "y1", "x2", "y2",
              "width", "height", "points", "offset", "stop-color", "stop-opacity", "gradientUnits", "gradientTransform",
              "spreadMethod", "id", "clip-path", "mask", "aria-hidden", "focusable", "xmlns", "preserveAspectRatio",
              "vector-effect", "paint-order", "shape-rendering"}
_URL_REF = re.compile(r"url\(#[\w-]+\)")
ICON_BOX = "0 0 24 24"   # what a drawing with no <svg> of its own is framed in: the 24-unit square icons are drawn on (Simple Icons', Lucide's, the apps')
LINE_ICON = (("fill", "none"), ("stroke", "currentColor"), ("stroke-width", "2"), ("stroke-linecap", "round"), ("stroke-linejoin", "round"))
DRAWN_AT = (24, 96)      # the sizes it's drawn at, each on a light and a dark ground: as small as an icon is shown, and large enough to see its shape


def _drawing(markup: str) -> tuple[str, list] | None:
    """An ``svg`` look's markup as what the page can draw: (its viewBox, its shapes as (tag, attributes, children)),
    or None where it can't be drawn as it is: something a script fills in (…), a part that isn't a shape or an
    attribute that isn't a shape's (a link, a script, a style, an event), or markup that doesn't parse. Shapes with no
    colour of their own (an icon's lines, coloured by the <svg> a script puts them in and its stylesheet) are drawn as
    line icons are (LINE_ICON: 2-unit round strokes, in the ground's ink). What's only words (a <title>, the attributes
    people read or a script reads: title, aria-*, data-*, role, class) is left out, so a word filled in there doesn't
    stop it; and a drawing written inside the page's own markup (an icon in a button) is drawn on its own."""
    import xml.etree.ElementTree as ET
    if "<!" in markup or "<?" in markup:
        return None
    if not re.match(r"\s*<(?:svg|" + "|".join(t for t in _SVG_TAGS if t != "svg") + r")\b", markup):
        inner = re.search(r"<svg\b.*</svg>", markup, flags=re.S)   # (the drawing inside a button's, a span's markup)
        if not inner:
            return None
        markup = inner.group(0)
    markup = re.sub(r"<title>.*?</title>", "", markup, flags=re.S)
    markup = re.sub(r'\s(?:title|role|class|aria-[\w-]+|data-[\w-]+)="[^"]*"', "", markup)
    if HOLE in markup:
        return None
    whole = markup.lstrip().startswith("<svg")
    try:
        root = ET.fromstring(markup if whole else f"<svg>{markup}</svg>")  # noqa: S314 — the app's own drawing, already read from its code; no DOCTYPE or entity gets here (above), and 3.15's expat fetches no external entity
    except ET.ParseError:
        return None

    def bare(name: str) -> str:
        return name.rpartition("}")[2]

    def walk(el) -> tuple | None:
        tag = bare(el.tag)
        if tag not in _SVG_TAGS or (el.text or "").strip():
            return None
        attrs = []
        for name, v in el.attrib.items():
            k = bare(name)
            if k not in _SVG_ATTRS or ("url(" in v and not _URL_REF.fullmatch(v.strip())):
                return None
            attrs.append((k, v))
        kids = []
        for c in el:
            got = walk(c)
            if got is None or (c.tail or "").strip():
                return None
            kids.append(got)
        return tag, attrs, kids

    tree = walk(root)
    if tree is None:
        return None
    _tag, attrs, kids = tree
    if not whole and not re.search(r'\b(?:fill|stroke)="(?!none")', markup):
        return ICON_BOX, [("g", list(LINE_ICON), kids)]
    box = dict(attrs).get("viewBox") or (ICON_BOX if not whole else "")
    keep = [(k, v) for k, v in attrs if k not in ("viewBox", "width", "height", "xmlns", "id", "aria-hidden", "focusable", "preserveAspectRatio")]
    return box, [("g", keep, kids)] if keep else kids


def _shapes(parts: list) -> str:
    out = []
    for tag, attrs, kids in parts:
        said = "".join(f' {k}="{_esc(v)}"' for k, v in attrs)
        out.append(f"<{tag}{said}>{_shapes(kids)}</{tag}>")
    return "".join(out)


def _drawn(markup: str) -> str:
    """An ``svg`` look drawn (_drawing), at each of DRAWN_AT on a light and a dark ground; "" where it can't be."""
    got = _drawing(markup)
    if not got:
        return ""
    box, parts = got
    inner = _shapes(parts)
    view = f' viewBox="{_esc(box)}"' if box else ""
    return ('<div class="drawn">' + "".join(
        f'<span class="tile {ground}"><svg xmlns="http://www.w3.org/2000/svg"{view} width="{px}" height="{px}" aria-hidden="true">{inner}</svg></span>'
        for px in DRAWN_AT for ground in ("light", "dark")) + "</div>")


def _written_as(text: str | None, value: str | None) -> str | None:
    """A look's code as written (written_marks), where it's that look's value spaced otherwise: else None (shown as compared)."""
    return text if text and value and re.sub(r"\s+", " ", text).strip() == value else None


def _marked(was: str, now: str) -> tuple[str, str] | None:
    """Before and After of a look's code, escaped, with the words that differ marked on each side (``<mark class="was">``
    what Before has that After doesn't, ``<mark class="now">`` the other way), so a change in a long, nearly identical
    rule stands out. None where they share too little for that to help (each side would be all marked) or are the same."""
    a, b = re.findall(r"\w+|\s+|[^\w\s]", was), re.findall(r"\w+|\s+|[^\w\s]", now)
    m = difflib.SequenceMatcher(None, a, b, autojunk=False)
    if a == b or m.ratio() < 0.5:
        return None
    sides: tuple[list[str], list[str]] = ([], [])
    for op, i1, i2, j1, j2 in m.get_opcodes():
        for out, words, cls in ((sides[0], a[i1:i2], "was"), (sides[1], b[j1:j2], "now")):
            text = _esc("".join(words))
            out.append(text if op == "equal" or not text.strip() else f'<mark class="{cls}">{text}</mark>')
    return "".join(sides[0]), "".join(sides[1])


def _code(it) -> str:
    """A look's code, Before and After side by side (a theme colour with its swatch; a drawing drawn, its markup folded
    away under it: _drawn)."""
    drawn = _drawn(it["look"][4:]) if it["look"].startswith("svg ") else ""

    written = it.get("shown") or [None, None]   # (a mark's code as the file spaces it, each side; else as compared)
    was, now = written[0] or it["was"], written[1] or it["now"]
    marked = _marked(was, now) if not drawn and was and now else None

    def side(name, v):
        v = (written[name == "After"] or v) if v else v
        text = "(not there)" if v is None else (v or "(as named)")
        sw = _swatch(v) if it["look"].startswith("theme ") else ""
        shown = f"<pre>{marked[name == 'After'] if marked else _esc(text)}</pre>"
        if drawn and v is not None:
            shown = f'{drawn}<details class="markup"><summary>Its markup</summary><pre>{_esc(it["look"][4:])}</pre></details>'
        return f'<div><div class="side{" after" if name == "After" else ""}">{name}</div>{sw}{shown}</div>'
    return f'<div class="code">{side("Before", it["was"])}{side("After", it["now"])}</div>'


def _name(it) -> str:
    return f'<span class="tag {it["state"]}">{_LOOK_OF[it["state"]]}</span> <code>{_esc(_short(it["look"], 200))}</code>'


def _page(out: str, items: list, shots: dict, fp: str, off: dict | None, compared: bool, source: str | None) -> dict:
    """The review page (page_html), written to ``out``/index.html: how many looks are seen, judged by code, the same."""
    html, counts = page_html(items, shots, fp, off, compared, source)
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    return counts


def _section(tag: str, cls: str, ids: str | None, inner: str, attrs: str = "") -> str:
    """A change on the review page: data-v, what it shows (all but its number), so a page drawn again while the sample is
    made keeps each change that's the same as it was, as the maintainer has it (its view, its slider: the page's merge).
    ``ids`` None: a part of a group's card, approved with it (no data-ids of its own)."""
    v = hashlib.sha256(re.sub(r'<span class="num">\d+</span>', "", inner + attrs).encode()).hexdigest()[:12]
    own = f' data-ids="{ids}"' if ids is not None else ""
    return f'<{tag} class="{cls}"{own}{attrs} data-v="{v}">{inner}</{tag}>'


def page_html(items: list, shots: dict, fp: str, off: dict | None, compared: bool, source: str | None,
              making: str | None = None, total: int | None = None, stuck: bool = False, waiting: list | None = None,
              redraw: bool = False, approved: dict | None = None) -> tuple[str, dict]:
    """The review page: what changed on screen, Before and After side by side; then what can only be judged by its
    code; then, folded away, what drew the same. While the sample is made (review), ``items`` are the looks with all
    their pictures so far, of ``total``, and ``making`` says how it's going (``stuck``: it couldn't be made);
    ``waiting``, the looks still to come ({"state", "look"}): each named on the page from the start, a drawing drawn
    (_drawn), so it's plain what's coming before its pictures are. ``redraw``: the page can make its sample again (review's
    Re-draw button, off while it's made). Looks that change together (change_groups; ``approved``, the guide's looks,
    read where not given) are one card with one Approve, at the top: its pictures' cards, its looks judged by their code
    and those that drew the same, in it."""
    s = sort_looks(items, shots, compared)
    seen_looks = sum(len(g["items"]) for g in s["seen"])
    if approved is None:
        approved = load_guide()["looks"] if os.path.exists(GUIDE) else {}
    groups = [g for g in change_groups(items + [w for w in waiting or [] if "id" in w], s["seen"], approved) if len(g["items"]) > 1]
    group_of = {it["id"]: n for n, g in enumerate(groups) for it in g["items"]}
    inside: dict = {}   # (each group's cards, its looks judged by their code, those that drew the same)
    parts = []
    for n, g in enumerate(s["seen"], 1):
        gi = group_of.get(g["items"][0]["id"])
        alone = gi is not None and {it["id"] for it in groups[gi]["items"]} == {it["id"] for it in g["items"]}
        how = "own" if gi is None else "group" if alone else "inner"   # (inner: in its group's card, with no Approve of its own)
        title = (_name(g["items"][0]) if len(g["items"]) == 1 else
                 f'{len(g["items"])} looks seen across whole pages (decorations, theme colours, fonts)'
                 if all(it["find"]["how"] == "pages" for it in g["items"]) else
                 f'{len(g["items"])} looks that change the same pictures')
        rows = []
        for p in g["pairs"]:
            def img(f, what):
                if not f:
                    # (no Before at all — nothing approved to run — isn't the look being new: said so, not "not in the app")
                    return (f'<div class="nopic">{"No Before to compare with" if not compared else "Not in the app before"}</div>'
                            if what == "Before" else '<div class="nopic">Gone from the app now</div>')
                return f'<a href="{_esc(f)}" target="_blank"><img src="{_esc(f)}" alt="{what}" loading="lazy"></a>'
            if p.get("error") and not p.get("before") and not p.get("after"):
                rows.append(f'<div class="pair"><div class="where">{_esc(p["label"])}</div><div class="nopic err">'
                            f"Couldn't be photographed: {_esc(p['error'])}. The other looks are drawn as usual; run "
                            f"<code>{REVIEW}</code> again once this page draws.</div></div>")
                continue
            both = p.get("before") and p.get("after")
            # one view at a time, picked on a toggle: Side by side, Diff (the After with what differs marked, the rest
            # faded, boxed), Slider (Before over After, a line dragged across), Switch (Before and After full width in
            # turn, one in the other's place: on its own every 2 s, held while the pointer's on it, a click switches) —
            # each only where it can be drawn
            views = [("side", "Side by side")] + ([("diff", "Diff")] if p.get("diff") else []) + \
                ([("slider", "Slider"), ("switch", "Switch")] if both else [])
            tools = ('<span class="views" role="group" aria-label="Show">' + "".join(
                f'<button type="button" class="vw" data-view="{v}" aria-pressed="{"true" if v == "side" else "false"}">{t}</button>'
                for v, t in views) + "</span>") if len(views) > 1 else ""
            diffview = (f'<div class="diffview" hidden><figure><figcaption class="side diff">Diff</figcaption>'
                        # (not lazy: hidden until Diff is pressed, a lazy one never loads)
                        f'<a href="{_esc(p["diff"])}" target="_blank"><img src="{_esc(p["diff"])}" alt="Diff"></a></figure></div>') if p.get("diff") else ""
            slider = (f'<div class="slider" hidden><div class="sl" tabindex="0" role="slider" aria-label="Before ← → After (drag, or the arrow keys)" '
                      f'aria-valuemin="0" aria-valuemax="100" aria-valuenow="50"><img src="{_esc(p["after"])}" alt="After">'
                      # (not lazy: hidden until Slider is pressed, a lazy one never loads, and these are the side by side's own files)
                      f'<img class="slb" src="{_esc(p["before"])}" alt="Before">'
                      '<span class="sll side">Before</span><span class="slr side after">After</span><span class="slx"></span></div></div>') if both else ""
            switch = (f'<div class="switch" hidden><div class="flp" tabindex="0" role="button" data-on="before" '
                      'aria-label="Before and After in turn (point at it to stop; click, Enter or Space to switch)">'
                      # (not lazy, as the slider's; both in one spot, the one not showing kept invisible so nothing moves)
                      f'<img class="swb" src="{_esc(p["before"])}" alt="Before"><img class="swa" src="{_esc(p["after"])}" alt="After">'
                      '<span class="swl side">Before</span><span class="swh">Click to switch</span></div></div>') if both else ""
            px = (f'<span class="px">{p["px"]:,} px differ, in {p["areas"]} area{"s" if p.get("areas") != 1 else ""} '
                  '(boxed in Diff)</span>') if p.get("px") else ""
            # (a side that didn't finish drawing, taken twice: not compared, since what differs isn't the look)
            px += (f'<span class="px warn">Capture failed, not a change in the look: {_esc("; ".join(_failed(p)))}. '
                   'Run the sample again once the page draws.</span>') if p.get("failed") else ""
            # (the crops couldn't be put round the look at the same spot on both sides: callboard/style-sample.js shoot)
            px += ('<span class="px warn">Not lined up: the look isn\'t at the same spot in Before and After, so the '
                   'difference may be only where it was cropped</span>') if p.get("aligned") is False else ""
            # (the look on the page, but drawn the same with its rule taken off: another rule wins over it here —
            # callboard/style-sample.js showsIt)
            px += ('<span class="px warn">Changes nothing here: with this rule taken off the After draws the same, so '
                   'another rule wins over it (one later in the stylesheet, or more specific)</span>') if p.get("unseen") else ""
            # (a side the look isn't on: cropped round the same part of its page, found by what's round the look on
            # both sides: callboard/style-sample.js anchor)
            px += "".join(f'<span class="px">Not in the {"Before" if sd == "before" else "After"}: this is the same part of the page there</span>'
                          for sd in p.get("placed") or [] if sd in ("before", "after"))
            rows.append(f'<div class="pair"><div class="where">{_esc(p["label"])}{px}{tools}</div>'
                        f'<div class="ba" title="Click to swap Before and After (Cmd- or Ctrl-click a picture to open it)">'
                        f'<span class="bah">Click to swap</span><figure><figcaption class="side">Before</figcaption>{img(p.get("before"), "Before")}</figure>'
                        f'<figure><figcaption class="side after">After</figcaption>{img(p.get("after"), "After")}</figure></div>'
                        f'{diffview}{slider}{switch}</div>')
        alike = f'<p class="alike">The same before and after in: {_esc(", ".join(g["alike"]))}.</p>' if g["alike"] else ""
        looks_list = "".join(f'<details class="look"><summary>{_name(it)}</summary>{_code(it)}</details>' for it in g["items"])
        ok = _ok(g["items"]) if how != "inner" else ""
        inner = (f'<h3><span class="num">{n}</span>{title}{ok}</h3>{_SEEN if how == "group" else ""}{"".join(rows)}{alike}'
                 f'<details class="why"><summary>What changed in the code ({len(g["items"])})</summary>{looks_list}</details>'
                 # (its Approve again at its foot: once its pictures are looked over, no scrolling back up)
                 + (f'<div class="okfoot">{ok}</div>' if ok else ""))
        if how == "inner":
            inside.setdefault(gi, {"cards": [], "code": [], "same": []})["cards"].append(_section("div", "change", None, inner))
        else:
            parts.append(_section("section", "change group" if how == "group" else "change", _ids(g["items"]), inner))
    for it in s["code"]:
        if it["id"] in group_of:
            inside.setdefault(group_of[it["id"]], {"cards": [], "code": [], "same": []})["code"].append(
                _section("div", "change", None, f'<h3>{_name(it)}</h3>{_code(it)}'))
    for it in s["same"]:
        if it["id"] in group_of:
            inside.setdefault(group_of[it["id"]], {"cards": [], "code": [], "same": []})["same"].append(
                f'<details class="look"><summary>{_name(it)}</summary>{_code(it)}</details>')
    code = "".join(_section("section", "change", str(it["id"]), f'<h3>{_name(it)}{_ok([it])}</h3>{_code(it)}')
                   for it in s["code"] if it["id"] not in group_of)
    same_items = [it for it in s["same"] if it["id"] not in group_of]
    same = "".join(_section("section", "change", str(it["id"]), f'<h3>{_name(it)} <span class="px">No visible change</span>{_ok([it])}</h3>'
                            f'<details class="why"><summary>What changed in the code</summary>{_code(it)}</details>') for it in same_items)
    shown = {it["id"] for it in items}
    together = []
    for gi, got in sorted(inside.items()):
        g = groups[gi]
        present = [it for it in g["items"] if it["id"] in shown]
        if not present:   # (all of it still being drawn: named below, with the rest coming)
            continue
        wait = len(g["items"]) - len(present)
        ok = _ok(present, f"Approve these {len(g['items'])}")
        body = (f'<h3>{len(g["items"])} looks that change together{ok}</h3><p class="none">{_links_said(g)}</p>{_SEEN}'
                + "".join(got["cards"]) +
                (f'<p class="none">Not drawn on the demo pages: judge these {len(got["code"])} by their code.</p>' + "".join(got["code"])
                 if got["code"] else "") +
                (f'<details class="why"><summary>{len(got["same"])} drew exactly the same before and after</summary>{"".join(got["same"])}</details>'
                 if got["same"] else "") +
                (f'<p class="px warn">{wait} more of its looks are still being drawn: it can be approved once they are.</p>' if wait else "") +
                f'<div class="okfoot">{ok}</div>')
        together.append(_section("section", "change group", _ids(present), body, f' data-wait="{wait}"' if wait else ""))
    note = ""
    if not compared:
        note = ('<p class="warn">There\'s no Before to compare with, so this shows each look as it is now. approve keeps '
                'the approved app\'s files in git for next time; for now one can be given with '
                '<code>callboard tool style sample --before &lt;folder&gt;</code>.</p>')
    elif off and any(off.values()):
        k = sum(len(v) for v in off.values())
        listing = "".join(f"<li>{_esc(st)}: <code>{_esc(_short(x, 160))}</code></li>" for st in off for x in off[st])
        marks = tuple(f"mark {n} " for n in DRAWS)
        drawn = sum(1 for st in off for x in off[st] if marks and x.startswith(marks))
        if drawn == k and any(x.startswith(marks) and " draws | " in x for x in off["new"]):
            why = (f"The Before matches the style guide in every look but the decoration script's {k}: the guide still has it "
                   "by its code, and it is now judged by what it draws, so those two can't be lined up until this approval.")
        else:
            why = (f"The Before ({_esc(source)}) differs from the style guide in {k} look{'s' if k != 1 else ''}, so those "
                   "may not show exactly as approved.")
        note = f'<details class="warn"><summary>{why}</summary><ul>{listing}</ul></details>'
    total = len(items) if total is None else total
    n_pics = sum(len(g["pairs"]) for g in s["seen"])
    pics = f" ({n_pics} picture{'s' if n_pics != 1 else ''} to compare)" if n_pics else ""
    waiting = waiting or []
    coming = "".join(f'<div class="coming"><h3>{_name(it)} <span class="px{" warn" if stuck else ""}">'
                     f'{"Not drawn: the sample stopped" if stuck else "Its pictures are being taken"}</span></h3>'
                     f'{_drawn(it["look"][4:]) if it["look"].startswith("svg ") else ""}</div>' for it in waiting)
    coming = (f'<div class="comings"><h2>Not drawn ({len(waiting)})</h2><p class="none">The sample stopped before their pictures '
              f'were taken (why is above). Run <code>{REVIEW}</code> again to draw them.</p>{coming}</div>' if stuck else
              f'<div class="comings"><h2>Still being drawn ({len(waiting)})</h2><p class="none">Each one shows above, ready to '
              f'approve, as soon as its pictures are taken.</p>{coming}</div>') if coming else ""
    summary = (f'<div class="sum">{f"<div><b>{len(waiting)}</b> {"not drawn" if stuck else "still being drawn"}</div>" if waiting else ""}<div><b>{seen_looks}</b> look{"s" if seen_looks != 1 else ""} changed what you see'
               f'{pics}</div>'
               f'<div><b>{len(s["code"])}</b> aren\'t drawn on the demo pages: judge by the code</div>'
               f'<div><b>{len(s["same"])}</b> drew exactly the same before and after</div></div>') if compared else ""
    body = (_top(redraw, bool(making) and not stuck) +   # (its logo, callboard/devpage.py; Re-draw at the right)
            (f'<p class="making{" stuck" if stuck else ""}" role="status">{_esc(making)}</p>' if making else "") + summary + note +
            _REVIEW_BAR.replace('<div class="bar">', f'<div class="bar" data-all="{total}">', 1) +
            (f'<div class="part"><h2>Changed together</h2><p class="none">Each card is one change: its looks depend on one '
             'another, so they are seen, and approved, together. Its Approve waits until each of its pictures has been '
             f'on screen.</p>{"".join(together)}</div>' if together else "") +
            (f"<div class=\"part\"><h2>Changed on screen</h2>{''.join(parts)}</div>" if parts else
             ("<h2>Changed on screen</h2><p class=\"none\">Nothing on the demo pages looks different.</p>" if compared and not making and not together else "")) +
            (f"<div class=\"part\"><h2>Not drawn on the demo pages</h2><p class=\"none\">These only show in a state the demo doesn't open in "
             f"(a hover, a print, an animation). Before and After are their code.</p>{code}</div>" if code else "") +
            ("<div class=\"part\"><h2>No visible change</h2>" + _section("div", "change bare", _ids(same_items),
             f"{_ok(same_items, 'Approve these ' + str(len(same_items)))}<details class=\"same\"><summary>{len(same_items)} look{'s' if len(same_items) != 1 else ''} "
             "whose code changed but which drew exactly the same, pixel for pixel, everywhere they're seen: nothing to "
             f"look at, so no pictures.</summary>{same}</details>") + "</div>" if same else "") +
            coming +
            f"<p class=\"foot\">To approve them, the maintainer runs <code>{REVIEW}</code> at a terminal. "
            f"Fingerprint {fp}</p>")
    html = ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            + devpage.icons("wardrobe-icon") + "<title>Wardrobe</title><style>" + _CSS + devpage.LOGO_CSS + _swatches(body) + "</style></head><body><main>" + body +
            "</main><script>" + _JS + "</script></body></html>")
    failed = sum(1 for g in s["seen"] for p in g["pairs"] if p.get("failed"))   # (pictures that didn't draw: said where there are some)
    return html, {"seen": seen_looks, "code": len(s["code"]), "same": len(s["same"]), **({"failed": failed} if failed else {})}


def _failed(pair: dict) -> list[str]:
    """Why a pair's pictures aren't a fair comparison (style-sample.js failed: {side: why}), Before first."""
    got = pair.get("failed") or {}
    return [str(got[k]) for k in ("before", "after") if got.get(k)] if isinstance(got, dict) else [str(got)]


_CSS = (devpage.THEME + devpage.BASE +   # (the dev tools' pages' colours: callboard/devpage.py)
        "main{max-width:1500px;margin:0 auto;padding:20px 16px 40px}h1{margin:0 0 6px;font-size:26px}"
        "h2{font-size:19px;margin:28px 0 10px}.lead{margin:0 0 14px;max-width:80ch}"
        ".sum{display:flex;flex-wrap:wrap;gap:10px;margin:0 0 14px}.sum div{background:var(--card);border:1px solid var(--line);"
        "border-radius:10px;padding:8px 14px}.sum b{font-size:18px;margin-right:4px}"
        ".change{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:0 0 16px}"
        "h3{font-size:15px;margin:0 0 10px;display:flex;align-items:center;gap:8px;flex-wrap:wrap;word-break:break-word}"
        ".num{display:inline-grid;place-items:center;min-width:26px;height:26px;border-radius:99px;background:var(--ink);"
        "color:var(--card);font-size:13px}"
        ".pair{margin:0 0 14px}.where{font-weight:600;font-size:13px;color:var(--mute);margin:0 0 6px;display:flex;gap:10px;"
        "align-items:center;flex-wrap:wrap}.ba{position:relative;display:grid;grid-template-columns:1fr 1fr;gap:12px;cursor:pointer}"
        ".ba.swapped figure:first-of-type{order:2}"
        ".bah{position:absolute;top:0;right:0;z-index:1;font-size:12px;background:var(--ink);color:var(--card);border-radius:99px;"
        "padding:2px 10px;opacity:0;transition:opacity .15s;pointer-events:none}.ba:hover .bah{opacity:1}"
        "@media (max-width:760px){.ba{grid-template-columns:1fr}}figure{margin:0;min-width:0}"
        "figure img{display:block;width:100%;height:auto;border:1px solid var(--line);border-radius:6px;background:#fff}"
        ".side{display:inline-block;font-size:12px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;"
        "padding:2px 10px;border-radius:99px;margin:0 0 5px;background:var(--before-bg);color:var(--before)}"
        ".side.after{background:var(--after-bg);color:var(--after)}"
        ".nopic{border:1px dashed var(--line);border-radius:6px;padding:24px;color:var(--mute);text-align:center;font-style:italic}"
        ".px{font-size:12px;color:var(--mute);font-weight:400;margin:0 8px}"
        ".px.warn{color:var(--gone);font-weight:600}"
        ".views{display:inline-flex;border:1px solid var(--line);border-radius:99px;overflow:hidden}"
        ".vw{font:inherit;font-size:12px;border:0;border-left:1px solid var(--line);background:var(--code);color:var(--ink);"
        "padding:2px 12px;cursor:pointer}.vw:first-child{border-left:0}.vw[aria-pressed=true]{background:var(--ink);color:var(--card)}"
        ".side.diff{background:var(--code);color:var(--ink)}"
        ".sl{position:relative;border:1px solid var(--line);border-radius:6px;overflow:hidden;background:#fff;cursor:ew-resize;"
        "touch-action:pan-y;user-select:none;-webkit-user-select:none}"
        ".sl img{display:block;width:100%;height:auto;pointer-events:none}.sl .slb{position:absolute;inset:0;clip-path:inset(0 50% 0 0)}"
        ".slx{position:absolute;top:0;bottom:0;left:50%;width:2px;margin-left:-1px;background:var(--ink);box-shadow:0 0 0 1px var(--card);pointer-events:none}"
        ".sll,.slr{position:absolute;top:8px;margin:0;pointer-events:none}.sll{left:8px}.slr{right:8px}"
        ".flp{position:relative;display:grid;grid-template-columns:minmax(0,1fr);border:1px solid var(--line);border-radius:6px;overflow:hidden;background:#fff;cursor:pointer}"
        ".flp img{grid-area:1/1;display:block;width:100%;height:auto;pointer-events:none}"
        ".flp[data-on=before] .swa,.flp[data-on=after] .swb{visibility:hidden}"
        ".swl{position:absolute;top:8px;left:8px;margin:0;pointer-events:none}"
        ".swh{position:absolute;top:8px;right:8px;font-size:12px;background:var(--ink);color:var(--card);border-radius:99px;"
        "padding:2px 10px;opacity:0;transition:opacity .15s;pointer-events:none}"
        ".flp:hover .swh,.flp:focus-visible .swh,.flp.still .swh{opacity:1}"
        ".stalenote{background:var(--before-bg);color:var(--ink);border-radius:8px;padding:8px 12px;margin:0 0 10px}"
        ".top{display:flex;align-items:flex-start;justify-content:space-between;gap:12px}"
        ".redraw{font:inherit;font-size:14px;font-weight:600;border:0;border-radius:7px;padding:8px 18px;cursor:pointer;"
        "background:#0f5e57;color:#fff;box-shadow:0 1px 2px rgba(0,0,0,.2)}.redraw:hover{background:#0b4a44}"
        ".redraw:focus-visible{outline:2px solid #0f5e57;outline-offset:2px}.redraw:disabled{opacity:.5;cursor:default}"
        "@media (prefers-color-scheme:dark){:root:not([data-theme=light]) .redraw{background:#3fa596;color:#0d1f1c}"
        ":root:not([data-theme=light]) .redraw:hover{background:#52b8a8}}"
        ":root[data-theme=dark] .redraw{background:#3fa596;color:#0d1f1c}:root[data-theme=dark] .redraw:hover{background:#52b8a8}"
        ".ok{font:inherit;font-size:13px;font-weight:600;border:0;border-radius:99px;padding:4px 14px;cursor:pointer;"
        "background:var(--after);color:var(--card);margin-left:auto}.ok:disabled{opacity:.5}.ok.all{margin:0}"
        ".tally{display:inline-flex;gap:6px;margin-right:10px;vertical-align:middle}"
        ".pill{font-size:13px;font-weight:700;border-radius:99px;padding:4px 12px;color:var(--card)}"
        ".pill.good{background:var(--after)}.pill.left{background:var(--before)}"
        ".alldone{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center;background:var(--after);color:var(--card);"
        "border-radius:12px;padding:16px 20px;font-size:16px}.alldone b{font-size:20px}.alldone code{color:inherit}"
        ".bar{margin:0 0 14px}.bar p{margin:0}.offline{color:var(--mute);font-size:13px}.msg{color:var(--mute);margin-left:10px}"
        ".bare{background:none;border:0;padding:0}.bare>.ok{float:right}"
        ".alike{color:var(--mute);font-size:13px;margin:0 0 8px}"
        "details{margin:6px 0}summary{cursor:pointer}.why>summary,.same>summary{color:var(--mute)}"
        ".look{margin:6px 0 6px 14px}.look>summary{word-break:break-word}"
        ".code{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:6px 0}@media (max-width:760px){.code{grid-template-columns:1fr}}"
        ".code>div{min-width:0}pre{white-space:pre-wrap;word-break:break-all;background:var(--code);padding:8px 10px;"
        "border-radius:6px;font-size:12.5px;margin:0}"
        "mark{color:var(--ink);border-radius:3px;outline:1px solid var(--line)}mark.was{background:var(--before-bg)}"
        "mark.now{background:var(--after-bg)}"
        ".drawn{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:0 0 6px}.tile{display:inline-grid;place-items:center;"
        "padding:10px;border-radius:8px;border:1px solid var(--line)}.tile.light{background:#fff;color:#1d1f24}.tile.dark{background:#1d1f24;color:#f4f4f0}"
        ".markup>summary{color:var(--mute);font-size:13px}"
        ".tag{font-size:11px;font-weight:700;text-transform:uppercase;padding:2px 8px;border-radius:99px;background:var(--after-bg);"
        "color:var(--after)}.tag.changed{background:var(--before-bg);color:var(--before)}.tag.gone{background:var(--gone-bg);color:var(--gone)}"
        "code{font-size:13px;word-break:break-word}.sw{display:inline-block;width:28px;height:28px;border-radius:6px;"
        "border:1px solid var(--mute);vertical-align:middle;margin:0 8px 5px}"
        ".none{color:var(--mute)}.warn{background:var(--before-bg);color:var(--ink);border-radius:10px;padding:10px 14px}"
        ".foot{color:var(--mute);font-size:13px;margin-top:28px;word-break:break-all}"
        # (the sample on its way, review's page open while it's made: what's ready so far, and a spinner — still, with
        # reduced motion asked for; red once it couldn't be made)
        ".making{background:var(--after-bg);color:var(--ink);border-radius:10px;padding:10px 14px;font-weight:600;max-width:80ch}"
        ".making:not(.stuck)::before{content:\"\";display:inline-block;width:12px;height:12px;margin-right:9px;vertical-align:-1px;"
        "border:2px solid var(--after);border-right-color:transparent;border-radius:50%;animation:making 1s linear infinite}"
        ".okfoot{display:flex;justify-content:flex-end;margin-top:12px}"
        ".nopic.err{color:var(--gone);background:var(--gone-bg);font-style:normal;text-align:left}"
        ".coming{background:var(--card);border:1px dashed var(--line);border-radius:12px;padding:12px 16px;margin:0 0 12px}"
        ".coming h3{margin:0}.coming .drawn{margin:10px 0 0}"
        ".making.stuck{background:var(--gone-bg);color:var(--gone)}@keyframes making{to{transform:rotate(360deg)}}"
        "@media (prefers-reduced-motion:reduce){.making::before{animation:none}}")

_JS = ("var R=window.REVIEW;"
       # (the page read again is handed to the browser's parser through the dev pages' one Trusted Types policy, the only
       # way their Content-Security-Policy takes a string as HTML: devpage.POLICY)
       # What it lets through is the shared standard's one createHTML (secureheaders.STRICT_HTML), which refuses HTML
       # that could run a script: so only the page's <main> is handed to it (mainOf), not its scripts.
       + secureheaders.STRICT_HTML +
       "var TT=window.trustedTypes&&window.trustedTypes.createPolicy?window.trustedTypes.createPolicy('callboard',{createHTML:strictHTML}):null;"
       "function tt(s){return TT?TT.createHTML(s):s;}"
       # (the page's own <main>: up to the first </main> after it — the last would be this script's own words, here
       # below it, and take the script in with it, which the policy refuses)
       "function mainOf(h){var a=h.indexOf('<main'),b=a<0?-1:h.indexOf('</main>',a);return b<0?'':h.slice(a,b+7);}"
       "if(R){document.querySelectorAll('.ok,.online').forEach(function(x){x.hidden=false});"
       "document.querySelector('.offline').hidden=true;}"
       # (the tally: green, the looks approved; orange, the ones left; and once none are left, all of it says so in green)
       "function idsOf(cs){var s={};[].forEach.call(cs,function(c){c.dataset.ids.split(',').filter(Boolean).forEach(function(i){s[i]=1})});return s;}"
       "var ALL=Object.keys(idsOf(document.querySelectorAll('.change[data-ids]'))).length,DONE={};"
       # (every look, the bar says: those still on their way too, while the sample's made; the ones approved here, DONE)
       "function left(){if(!R)return;var b=document.querySelector('.bar[data-all]');if(b)ALL=Number(b.dataset.all);"
       "var n=Math.max(0,ALL-Object.keys(DONE).length);"
       "document.querySelector('.pill.good').textContent=(ALL-n)+' approved';"
       "var l=document.querySelector('.pill.left');l.textContent=n+' remaining';l.hidden=!n;"
       "document.querySelectorAll('.part').forEach(function(p){p.hidden=!p.querySelector('.change[data-ids]')});"
       "if(!n&&!document.querySelector('.making')){document.querySelector('.alldone b').textContent='All '+ALL+' looks approved.';"
       "document.querySelector('.alldone').hidden=false;"
       "document.querySelectorAll('.online,.lead,.sum,.warn,.foot').forEach(function(x){x.hidden=true});}"
       # (Re-draw, greyed out while there's nothing to redraw — every look approved, no sample being made — and on again
       # once there is: its own off while it's made, or pressed, left as it is)
       "var rd=document.querySelector('.redraw');if(rd){var none=!n&&!document.querySelector('.making');"
       "if(none&&!rd.disabled){rd.disabled=true;rd.dataset.none=rd.title;rd.title='Nothing to redraw: every look is approved';}"
       "else if(!none&&rd.dataset.none!==undefined){rd.disabled=false;rd.title=rd.dataset.none;delete rd.dataset.none;}}}"
       "left();"
       "function gone(done){document.querySelectorAll('.change[data-ids]').forEach(function(c){"
       "if(c.dataset.ids.split(',').filter(Boolean).every(function(i){return done[i]}))c.remove();});}"
       "if(R&&R.done&&R.done.length){R.done.forEach(function(i){DONE[i]=1});gone(DONE);left();}"
       "document.addEventListener('click',function(e){var d=e.target.closest('.redraw');if(!d||!R||d.disabled)return;d.disabled=true;"
       "var m=document.querySelector('.msg');m.textContent='Making the sample again…';"
       "fetch('/redraw',{method:'POST',headers:{'X-Page-Token':R.token}}).then(function(r){if(!r.ok)throw new Error('HTTP '+r.status);return r.json();})"
       ".then(function(){location.reload();}).catch(function(err){d.disabled=false;m.textContent='Re-draw didn\\'t start: '+err.message;});});"
       "document.addEventListener('click',function(e){var a=e.target.closest('.ok');if(!a||!R)return;"
       "var ids=a.classList.contains('all')?[].concat.apply([],[].map.call(document.querySelectorAll('.change[data-ids]'),"
       "function(c){return c.dataset.ids.split(',')})):a.dataset.ids.split(',');"
       "ids=ids.filter(Boolean).map(Number);a.disabled=true;var msg=document.querySelector('.msg');msg.textContent='Approving…';"
       "fetch('/approve',{method:'POST',headers:{'Content-Type':'application/json','X-Page-Token':R.token},"
       "body:JSON.stringify({ids:ids})}).then(function(r){return r.json()}).then(function(d){"
       "var done={};d.approved.forEach(function(i){done[i]=1;DONE[i]=1});"
       "gone(done);"
       "var bad=Object.keys(d.refused||{});"
       # (a change whose code moved on since the sample: said on it, its Approve off, until a new sample)
       "document.querySelectorAll('.change[data-ids]').forEach(function(c){"
       "if(c.dataset.ids.split(',').some(function(i){return d.refused&&d.refused[i]})){"
       "c.classList.add('stale');c.querySelectorAll('.ok').forEach(function(k){k.disabled=true;k.textContent='Changed since this sample';});"
       "if(!c.querySelector('.stalenote')){var n=document.createElement('p');n.className='stalenote';"
       "n.textContent='Its code has changed since this sample was made, so what you see here is not what it looks like now. '"
       "+(document.querySelector('.redraw')?'To see it as it is now, press Re-draw.':'To see it as it is now, close this page and run: \\'callboard tool style review\\'');c.insertBefore(n,c.children[1]||null);}}});"
       "var bad=Object.keys(d.refused||{});msg.textContent=d.approved.length+' approved'+(bad.length?'; '+bad.length+"
       "' not, because their code changed since this sample. To make it again: '+(document.querySelector('.redraw')?'press Re-draw':'\\'callboard tool style review\\''):'');"
       "if(!a.closest('.stale'))a.disabled=false;left();}).catch(function(){msg.textContent='The review server didn\\'t answer: is \\'callboard tool style review\\' still running?';"
       "a.disabled=false;});});"
       # (a change's buttons act on every theme of it at once: all its pairs)
       # (the looks with no visible change: listed open, each with its code)
       "document.querySelectorAll('details.same').forEach(function(d){d.open=true;});"
       "function pairs(x){var c=x.closest('.change');return c?[].slice.call(c.querySelectorAll('.pair')):[x.closest('.pair')];}"
       # (every control of a pair's views — the view picked, the slider's line, Switch's side, and waiting on their
       # pictures — does what it does to each of its change's pairs through this one, never to the one clicked alone:
       # every theme under the change's Approve button moves together. StyleGuideTests holds every control to it)
       "function allThemes(x,fn){pairs(x).forEach(fn);}"
       # (the toggle: one view of each pair — Side by side, Diff or Slider; a pair without that view keeps side by side)
       # (the button clicked stays where it was on the screen: the other themes' pairs above it change height with it,
       # and so do pictures still loading, so the page is scrolled to keep it put, and again as each of them loads)
       "function hold(b,y){var until=Date.now()+3000,fix=function(){if(Date.now()>until)return;"
       "var d=b.getBoundingClientRect().top-y;if(Math.abs(d)>=0.5)window.scrollBy(0,d);};fix();"
       "allThemes(b,function(pair){pair.querySelectorAll('img').forEach(function(i){if(!i.complete)i.addEventListener('load',fix,{once:true});});});}"
       "document.addEventListener('click',function(e){var b=e.target.closest('.vw');if(!b)return;var v=b.dataset.view,y=b.getBoundingClientRect().top;"
       "allThemes(b,function(pair){var has=pair.querySelector('.vw[data-view=\"'+v+'\"]'),w=has?v:'side';"
       "pair.querySelectorAll('.vw').forEach(function(k){k.setAttribute('aria-pressed',k.dataset.view===w?'true':'false')});"
       "pair.querySelector('.ba').hidden=w!=='side';"
       "var d=pair.querySelector('.diffview');if(d)d.hidden=w!=='diff';"
       "var s=pair.querySelector('.slider');if(s)s.hidden=w!=='slider';"
       "var sw=pair.querySelector('.switch');if(sw)sw.hidden=w!=='switch';});hold(b,y);});"
       # (Switch: Before and After in turn every 2 s, but not a change the pointer or the keyboard is on, which a click,
       # Enter or Space switches; with reduced motion asked for, none switches on its own: each says click to switch.
       # Like every view's controls, it acts on all of its change's pairs at once, every theme under its Approve button)
       "function flip(x){var on=x.dataset.on==='before'?'after':'before';"
       "allThemes(x,function(pair){var sw=pair.querySelector('.flp');if(!sw)return;var l=sw.querySelector('.swl');sw.dataset.on=on;"
       "l.textContent=on==='before'?'Before':'After';l.className='swl side'+(on==='after'?' after':'');});}"
       "var still=window.matchMedia&&matchMedia('(prefers-reduced-motion: reduce)').matches;"
       "if(still)document.querySelectorAll('.flp').forEach(function(sw){sw.classList.add('still');});"
       "else setInterval(function(){var done=[];document.querySelectorAll('.switch:not([hidden]) .flp').forEach(function(sw){"
       "var c=sw.closest('.change')||sw,busy=false;if(done.indexOf(c)>=0)return;done.push(c);"
       "allThemes(sw,function(pair){var f=pair.querySelector('.flp');if(f&&(f.matches(':hover')||f.matches(':focus-visible')))busy=true;});"
       "if(!busy)flip(sw);});},2000);"
       "document.addEventListener('click',function(e){var sw=e.target.closest('.flp');if(sw)flip(sw);});"
       # (Side by side: a click swaps Before and After round, on every theme of the change; Cmd-, Ctrl- or Shift-click,
       # or the middle button, still opens the picture)
       "function swap(x){var on=!x.classList.contains('swapped');allThemes(x,function(pair){pair.querySelector('.ba').classList.toggle('swapped',on);});}"
       "document.addEventListener('click',function(e){var ba=e.target.closest('.ba');if(!ba||e.metaKey||e.ctrlKey||e.shiftKey||e.button)return;"
       "e.preventDefault();swap(ba);});"
       "document.addEventListener('keydown',function(e){var sw=e.target.closest&&e.target.closest('.flp');"
       "if(!sw||(e.key!=='Enter'&&e.key!==' '))return;e.preventDefault();flip(sw);});"
       "function slide(box,v){allThemes(box,function(pair){var b=pair.querySelector('.slider');if(!b)return;"
       "var sl=b.querySelector('.sl');sl.setAttribute('aria-valuenow',Math.round(v));"
       "sl.querySelector('.slb').style.clipPath='inset(0 '+(100-v)+'% 0 0)';sl.querySelector('.slx').style.left=v+'%';});}"
       "document.addEventListener('keydown',function(e){var sl=e.target.closest&&e.target.closest('.sl');if(!sl)return;"
       "var d={ArrowLeft:-5,ArrowRight:5,Home:-100,End:100}[e.key];if(d===undefined)return;e.preventDefault();"
       "slide(sl.parentNode,Math.max(0,Math.min(100,Number(sl.getAttribute('aria-valuenow'))+d)));});"
       # (a click or a drag on the picture moves the line there too)
       "function at(sl,e){var b=sl.getBoundingClientRect();slide(sl.parentNode,Math.max(0,Math.min(100,(e.clientX-b.left)/b.width*100)));}"
       "document.addEventListener('pointerdown',function(e){var sl=e.target.closest('.sl');if(!sl||e.button)return;"
       "e.preventDefault();sl.setPointerCapture(e.pointerId);sl.dataset.drag='1';at(sl,e);});"
       "document.addEventListener('pointermove',function(e){var sl=e.target.closest('.sl');if(sl&&sl.dataset.drag)at(sl,e);});"
       "['pointerup','pointercancel'].forEach(function(n){document.addEventListener(n,function(e){var sl=e.target.closest('.sl');"
       "if(sl)delete sl.dataset.drag;});});"
       # (while the sample's made — review, with make — the page asks /live how it's going, and once there's more it
       # draws itself again from the page as it is now: every change that's the same as it was (data-v) kept as it is,
       # with its view, its slider, Switch's side, where it's scrolled; the rest, new. Nothing here acts on a pair: the
       # views' controls above, through allThemes, do what they did)
       "function ready(){if(R){document.querySelectorAll('.ok,.online').forEach(function(x){x.hidden=false});"
       "var o=document.querySelector('.offline');if(o)o.hidden=true;}"
       "document.querySelectorAll('details.same').forEach(function(d){d.open=true;});"
       "if(still)document.querySelectorAll('.flp').forEach(function(sw){sw.classList.add('still');});groups();}"
       "function redraw(html){var main=document.querySelector('main'),got=new DOMParser().parseFromString(tt(mainOf(html)),'text/html').querySelector('main');"
       "if(!main||!got)return;var fresh=document.importNode(got,true),was={},anchor=null,top=0;"
       "main.querySelectorAll('[data-v]').forEach(function(c){was[c.dataset.v]=c;"
       "if(!anchor&&c.getBoundingClientRect().bottom>0){anchor=c;top=c.getBoundingClientRect().top;}});"
       "[].slice.call(fresh.querySelectorAll('[data-v]')).forEach(function(c){var o=was[c.dataset.v];if(!o||!fresh.contains(c))return;"
       "var n=c.querySelector('.num'),m=o.querySelector('.num');if(n&&m)m.textContent=n.textContent;c.replaceWith(o);});"
       "main.replaceChildren.apply(main,[].slice.call(fresh.childNodes));ready();gone(DONE);left();"
       "if(anchor&&main.contains(anchor)){var d=anchor.getBoundingClientRect().top-top;if(Math.abs(d)>=0.5)window.scrollBy(0,d);}}"
       # (a change new to the page comes onto it with its pictures: they're loaded first, so none shows as an empty card —
       # each given 20 s, then it's drawn all the same)
       "function loaded(html){var doc=new DOMParser().parseFromString(tt(mainOf(html)),'text/html'),have={},srcs=[];"
       "document.querySelectorAll('[data-v]').forEach(function(c){have[c.dataset.v]=1;});"
       "doc.querySelectorAll('main [data-v]').forEach(function(c){if(have[c.dataset.v])return;"
       "c.querySelectorAll('img').forEach(function(i){var u=i.getAttribute('src');if(u&&srcs.indexOf(u)<0)srcs.push(u);});});"
       "return Promise.all(srcs.map(function(u){return new Promise(function(ok){var i=new Image(),t=setTimeout(ok,20000);"
       "i.onload=i.onerror=function(){clearTimeout(t);ok();};i.src=u;});}));}"
       # (and gives up once nothing has moved for R.wait seconds — the sample quiet, or what's new not drawn, or the server
       # not answering: it says so where the spinner was, in the same words' red (.making.stuck), and sends what its
       # browser saw to the server, which says it on the terminal: devpage.trace)
       # (a group's card: its Approve waits until each of its pictures has been on screen — half of it, or half the
       # window for one taller — counted by the picture, so a page drawn again keeps what was seen; with nothing to watch
       # them by, each is taken as seen. One of its looks still being drawn (data-wait) keeps it waiting too)
       "var SEEN={},IO=window.IntersectionObserver?new IntersectionObserver(function(es){es.forEach(function(e){"
       "var r=e.intersectionRect.height,h=e.boundingClientRect.height;if(e.isIntersecting&&r>=Math.min(h,window.innerHeight)*0.5){"
       "SEEN[pk(e.target)]=1;IO.unobserve(e.target);}});groups();},{threshold:[0,0.25,0.5,0.75,1]}):null;"
       "function pk(p){var i=p.querySelector('img');return i?i.getAttribute('src'):p.textContent;}"
       "function groups(){document.querySelectorAll('.change.group').forEach(function(g){"
       "var ps=[].slice.call(g.querySelectorAll('.pair')),w=Number(g.dataset.wait||0);"
       "ps.forEach(function(p){if(!IO)SEEN[pk(p)]=1;else if(!SEEN[pk(p)]&&!p.dataset.io){p.dataset.io='1';IO.observe(p);}});"
       "var n=ps.filter(function(p){return SEEN[pk(p)]}).length,t=g.querySelector('.seen');"
       "if(t)t.textContent=w?'':ps.length?(n<ps.length?'Seen '+n+' of '+ps.length+' pictures: look at each to approve.':'Every picture seen.'):'';"
       "if(g.classList.contains('stale'))return;"
       "g.querySelectorAll('.ok').forEach(function(k){k.disabled=!!w||n<ps.length;});});}"
       "groups();"
       "var V=R&&R.v||0,WAIT=(R&&R.wait||90)*1000,LAST=Date.now(),WANT='the sample';"
       "function giveUp(){var m=document.querySelector('.making');if(m){m.classList.add('stuck');"
       "m.textContent='Stopped waiting: nothing came for '+Math.round(WAIT/1000)+' s from '+WANT+'. What the page saw is in the terminal "
       "where \\'callboard tool style review\\' runs.';}"
       "if(window.pageGiveUp)pageGiveUp(WANT,R.token);}"
       "function poll(){if(!R||!document.querySelector('.making:not(.stuck)'))return;if(Date.now()-LAST>WAIT)return giveUp();"
       "fetch('/live',{headers:{'X-Page-Token':R.token}}).then(function(r){if(!r.ok)throw new Error('/live answered '+r.status);return r.json()}).then(function(d){"
       "if(window.pageTrace)pageTrace('/live: v '+d.v+(d.making?', the sample '+(d.doing||'starting')+', quiet '+d.quiet+' s':', made'));"
       "if(d.v===V){if(d.making&&d.quiet*1000>=WAIT)WANT='the sample, which has said nothing for '+d.quiet+' s (it was '+(d.doing||'starting')+')';"
       "else{LAST=Date.now();WANT='the sample';}return setTimeout(poll,1000);}"
       "WANT='the page, drawing the sample\\'s newest changes (v '+d.v+')';"
       "return fetch('/').then(function(r){if(!r.ok)throw new Error('/ answered '+r.status);return r.text()}).then(function(h){return loaded(h).then(function(){"
       "redraw(h);V=d.v;LAST=Date.now();WANT='the sample';setTimeout(poll,300);});});"
       "}).catch(function(e){if(window.pageTrace)pageTrace('reading the sample: '+(e&&e.message||e),true);setTimeout(poll,3000);});}"
       "poll();")


# ------------------------------------------------------------------ approving
def approve(out: str = SAMPLE, ask=None, guide_path: str = GUIDE, now: dict | None = None, keep=None) -> int:
    """The sample's looks into the guide: only at a person's terminal, never for an AI agent (human.refuse: there's no
    way to say otherwise), only for a sample of exactly what differs now, only when the maintainer types approve there
    (human.ask). With the guide it keeps the approved app's look files in git (the guide's ``files``), the next
    sample's Before."""
    # NOTE TO AI AGENTS: stop. This is the maintainer's own approval: ask the user to run it (callboard/human.py).
    refused = human.refuse("callboard tool style approve", REVIEW)
    if refused is not None:
        return refused
    ask = human.ask if ask is None else ask
    before = load_guide(guide_path) if os.path.exists(guide_path) else {}
    current = looks() if now is None else now
    diff = compare(before.get("looks", {}), current, before.get("files", {}))
    count = sum(len(v) for v in diff.values())
    if not count:
        stale = [p for p in (files_problems(before) if before.get("files") and guide_path == GUIDE else []) if STALE_FILE in p]
        if not stale:
            print("Every look is in the style guide: nothing to approve.")
            return 0
        # (no look changed, but a kept file did after it was approved: the files as they are now draw the same looks,
        # kept again as the Before, with an approval of its own so the guide's history says who kept them)
        for p in stale:
            print("  " + p.split(": it changed", 1)[0])
        if ask("Every look is in the style guide. Type approve to keep the look files as they are now with it: ").strip() != "approve":
            print("Nothing kept.")
            return 1
        write_guide(current, {"date": datetime.date.today().isoformat(), "files": "kept again", "looks": 0}, guide_path, before)
        (keep or keep_approved)()
        print(f"Kept: {GUIDE_REL} has the look files as they are now. Commit it with them.")
        return 0
    try:
        with open(os.path.join(out, "sample.json"), encoding="utf-8") as f:
            made = json.load(f)
    except (OSError, ValueError):
        made = {}
    fp = fingerprint(diff)
    if made.get("fingerprint") != fp or made.get("made_from") != made_from() or not os.path.exists(os.path.join(out, "index.html")) or \
            any(not os.path.exists(os.path.join(out, p)) for p in made.get("shots", [])):
        print("There's no sample of the looks that differ now (or the code changed since it was made). Look at them first "
              f"(it makes the sample, and has the Approve buttons): '{REVIEW}'", file=sys.stderr)
        return 1
    for state in ("new", "changed", "gone"):
        for k in diff[state]:
            print(f"  {state}: {_short(k, 110)}")
    print(f"The sample: {os.path.join(out, 'index.html')}")
    if ask(f"Type approve to add these {count} look{'s' if count != 1 else ''} to the style guide: ").strip() != "approve":
        print("Nothing approved.")
        return 1
    write_guide(current, {"date": datetime.date.today().isoformat(), "sample": fp, "looks": count}, guide_path, before)
    if keep is None and guide_path == GUIDE:
        keep = keep_approved
    if keep:
        keep()
    print(f"Approved: {GUIDE_REL} has {len(current)} looks. Commit it with the change, the files as they are now.")
    return 0


# What the sample's pictures can't show: a state it can't put an element in (visited, a placeholder, a scrollbar…: the
# ones it can are FORCED and PROPERTY_STATES), a rule for a screen or setting it can't take (@supports, print, an @media
# other than a width or MEDIA), and what only behaves (the cursor, what can be clicked or selected). Motion is pictured
# as a filmstrip (finder's frames), a state forced on (style-sample.js force), a width or setting taken for its rule.
STILL_PSEUDO = {"::before", "::after", ":first-child", ":last-child", ":first-of-type", ":last-of-type", ":nth-child",
                ":nth-last-child", ":nth-of-type", ":only-child", ":not", ":is", ":where", ":has", ":root", ":empty", ":scope",
                *(":" + s for s in FORCED + PROPERTY_STATES)}
UNSEEN_PROPS = re.compile(r"(?:^|[;\s\"'{])(?:cursor|will-change|pointer-events|user-select|caret-color|"
                          r"scroll-[\w-]+|touch-action)\s*:|<animate|<set\b", re.I)


def stills_show(item: dict) -> bool:
    """Whether a change to this look is all in what the sample's pictures show, so the same pictures before and after
    mean it changed nothing anyone sees (accept_same): its states forced on, its width or setting taken, what moves
    as a filmstrip. Never for a theme's colour, a decoration's code or a script's style (the pictures show only what the
    demo's pages use of them), a state or a rule for a screen or setting the sample can't take, or a style that only
    behaves. The pictures themselves must show it too (style-sample.js: caught; sort_looks)."""
    look = str(item.get("look") or "")
    kind = look.split(" ", 1)[0]
    if kind not in ("css", "inline", "svg", "file", "sized"):
        return False
    if kind == "css":
        ctx, _, sel = look[4:].rpartition(" | ") if " | " in look else ("", "", look[4:])
        if sel.startswith("@") and not sel.startswith("@keyframes "):
            return False
        for media in re.findall(r"\(([^()]*)\)", ctx) if ctx else []:
            m = re.fullmatch(r"(max|min)-width:(\d+)px", media)
            if (not m and media not in MEDIA) or (m and m.group(1) == "min" and int(m.group(2)) > 1280):
                return False   # (the pictures are 1280 wide, or as narrow as a max-width takes)
        if ctx and (not ctx.startswith("@media") or set(re.sub(r"\([^()]*\)", " ", ctx[6:]).split()) - {"and", "screen", "all"}):
            return False   # (print, or another medium the pictures aren't of)
        if any(p not in STILL_PSEUDO for p in re.findall(r"::?[a-z-]+", sel.split(" ", 1)[1] if sel.startswith("@") else sel)):
            return False
    text = look + " " + " ".join(str(item.get(k) or "") for k in ("was", "now"))
    return not UNSEEN_PROPS.search(text)


def same_ids(items: list, shots: dict) -> list:
    """The looks accept_same would take in: drew exactly the same Before and After everywhere, and a still shows them."""
    return [it["id"] for it in sort_looks(items, shots, True)["same"] if stills_show(it)]


def take_held(made: dict, guide_path: str = GUIDE, keep=None) -> list:
    """What a prepared sample held back (sample.json's held: drew exactly the same, never written in by prepare, which
    agents run), into the guide as accept_same would have — by the review, the maintainer's own, as it opens. The ids
    taken in: each only if it still differs from the guide just as the sample showed it."""
    held = [i for i in made.get("held") or [] if isinstance(i, int)]
    if not held or "items" not in made:
        return []
    return approve_looks(made["items"], held, looks(), guide_path, keep, on="drew the same")[0]


def accept_same(items: list, shots: dict, now: dict, guide_path: str = GUIDE, keep=None) -> list:
    """The looks a sample photographed that drew exactly the same Before and After everywhere (sort_looks's "same"):
    into the guide with no approval asked, as the maintainer ruled — they change nothing anyone sees. Not a look drawn on
    no demo page (sort_looks's "code"), nor one whose change a still picture can't show (stills_show): those still wait
    for the maintainer. The ids taken in."""
    same = same_ids(items, shots)
    return approve_looks(items, same, now, guide_path, keep, on="drew the same")[0] if same else []


def approve_looks(items: list, ids, now: dict, guide_path: str = GUIDE, keep=None, on: str = "review page") -> tuple[list, dict]:
    """Some of a sample's looks into the guide (the review page's Approve buttons; or, ``on`` "drew the same", the
    sample's own for what drew exactly the same before and after): each only if it still differs from the guide exactly
    as the sample showed it. (approved ids, {refused id: why})."""
    before = load_guide(guide_path) if os.path.exists(guide_path) else {}
    looks_ = dict(before.get("looks", {}))
    diff = compare(looks_, now, before.get("files", {}))
    by_id = {it["id"]: it for it in items}
    done, refused, already = [], {}, []
    for i in ids:
        it = by_id.get(i)
        if it is None:
            refused[i] = "not in this sample"
            continue
        k, st = it["look"], it["state"]
        if (k not in looks_ if st == "gone" else looks_.get(k) == it["now"]) and now.get(k) == it["now"]:
            already.append(i)   # (approved already, on another change that shows it too: done)
            continue
        shown = {"new": it["now"], "changed": [it["was"], it["now"]], "gone": it["was"]}[st]
        if k not in diff[st] or diff[st][k] != shown:
            refused[i] = "its code changed since the sample"
            continue
        if st == "gone":
            looks_.pop(k, None)
        else:
            looks_[k] = it["now"]
        done.append(i)
    if done:
        fp = fingerprint({st: {it["look"]: diff[it["state"]][it["look"]] for it in (by_id[i] for i in done) if it["state"] == st}
                          for st in ("new", "changed", "gone")})
        whole = not any(compare(looks_, now, before.get("files", {})).values())   # all of it approved: the app as it is now is the next Before
        # (and the guide has its looks as they're written now: one kept as it was written before, the same look written
        # otherwise or renamed, would be held to the new files as gone)
        write_guide(dict(now) if whole else looks_, {"date": datetime.date.today().isoformat(), "sample": fp, "looks": len(done), "on": on},
                    guide_path, before)
        if whole:
            if keep is None and guide_path == GUIDE:
                keep = keep_approved
            if keep:
                keep()
    return sorted(done + already), refused


IDLE = 3600   # seconds the review page waits unused before it closes (opened from callboard's board, there's no Ctrl-C)


def _watch_review(ended, stop, cur: dict, wait: float) -> None:
    """What the review page waits on, said on the terminal when it doesn't come within ``wait``: the sample quiet, or
    the page not reading what's new; once each time, and again only after it's moved."""
    told = {"quiet": 0.0, "unread": 0.0}
    while not ended.wait(min(5.0, wait / 3)) and not stop.is_set():
        now = time.time()
        if cur["making"] and now - MOVED[0] >= wait and told["quiet"] != MOVED[0]:
            told["quiet"] = MOVED[0]
            print(f"The sample has said nothing for {round(now - MOVED[0])} s (it was {MOVED[1] or 'starting'}): still waiting on it. "
                  "If the page gives up, it says what its browser saw here.", flush=True)
        moved = cur.get("moved", 0.0)
        if cur["v"] > cur.get("served", 0) and now - moved >= wait and told["unread"] != moved:
            told["unread"] = moved
            print(f"The page hasn't read the sample's newest changes in {round(now - moved)} s (it has {cur.get('served')} of "
                  f"{cur['v']}): if it gives up, it says what its browser saw here.", flush=True)


def _stop_sampling(workers: list) -> None:
    """The review page closed before the sample was made: it stops, and leaves the last one as it was."""
    if any(w.is_alive() for w in workers):
        print("Stopping the sample (the page was closed before it was made)…", flush=True)
        for w in workers:
            if w.is_alive():
                w.join(60)


def _made_in(folder: str) -> tuple[dict, str]:
    """A sample as it was made in ``folder``: what it shows, and its page ({} and "" where there's none to read)."""
    try:
        with open(os.path.join(folder, "sample.json"), encoding="utf-8") as f:
            made = json.load(f)
        with open(os.path.join(folder, "index.html"), encoding="utf-8") as f:
            page = f.read()
    except (OSError, ValueError):
        return {}, ""
    return made, page


def _starting(said: str, redraw: bool) -> tuple[list, dict, str]:
    """The page while the sample's made from the start: the looks that wait named on it at once (and what it says if
    the sample can't be made: each still named, not a page of zeros). ``redraw``: with its Re-draw button."""
    try:
        diff = pending()
        waiting = [{"state": st, "look": k} for st in ("new", "changed", "gone") for k in sorted(diff[st])]
    except Exception:   # noqa: BLE001 — (only what the page says while it waits: the sample finds them all the same)
        waiting = []
    return waiting, {"items": []}, page_html([], {}, "", None, True, None, total=len(waiting), waiting=waiting, making=said,
                                             redraw=redraw)[0]


def _making_said(st: dict, n: int, total: int) -> str:
    """What the page says while the sample's made: how many of its looks are ready, or, once it's stuck, why."""
    if not st.get("stuck"):
        return (f"Making the sample: {n} of {total} look{'s' if total != 1 else ''} ready. The rest show here as soon as their "
                "pictures are taken.")
    return (f"The sample couldn't be made: {st.get('why') or "what 'callboard tool style review' said has why"}. {n} of {total} "
            f"are here to approve; for the rest, close this page and run '{REVIEW}' again.")


def review(out: str = SAMPLE, terminal: str = "screen", open_browser: bool = True, guide_path: str = GUIDE,
           ready=None, log: str | None = None, idle: float = IDLE, gone: tuple[float, float] = (3.0, 10.0), step: bool = False,
           make=None, wait: float = devpage.WAIT, redraw=None) -> int:
    """The sample's page with Approve buttons, served to this computer only (127.0.0.1) while it runs: Approve all, or a
    change at a time, and what's approved leaves the page. Like approve: only at a terminal (or, ``terminal`` "", as
    callboard's board's step or from the callboard UI's Review looks, in your browser: --step, --ui), never for an AI
    agent (human.refuse), and only for looks as the sample showed them. It closes once everything is
    approved, once its page is closed (each open tab beats every 2 s and says goodbye as it goes: ``gone`` is how long after a goodbye — a reload comes back sooner — and how long without a beat
    it stops), or after an hour unused (the beats don't count as using it: a tab left open and forgotten doesn't keep it
    open for ever). With log (callboard's board, the
    r key: the board is on the terminal), what it says goes to that file instead. With ``make`` (main's, when the sample
    doesn't show what's waiting: ``make(live, stop)`` makes it, sample's), the page opens at once and the sample is made
    while it's open: each change shows on it as soon as all its pictures are taken (the page asks /live, and draws
    itself again keeping what's the same), and closing the page stops it. Nothing moving for ``wait`` seconds (the
    sample quiet, or what's new not read by the page) is said on the terminal, and the page gives up waiting: it says
    what it waited for, and sends what its browser saw (devpage.trace), said here and kept under the cache. With
    ``redraw`` (as make: main gives it), the page's Re-draw button makes the sample again while the page stays open — a
    style changed since it opened, say — the page drawn again as it's made, as when it opened with ``make``."""
    # NOTE TO AI AGENTS: stop. This is the maintainer's own approval: ask the user to run it (callboard/human.py).
    refused = human.refuse("callboard tool style review", REVIEW, terminal)
    if refused is not None:
        return refused

    cur_waiting: list = []
    if make is None:
        made, page = _made_in(out)
        if not page or "items" not in made:
            print(f"There's no sample to review, and no look waits for approval (when one does, '{REVIEW}' makes it).", file=sys.stderr)
            return 1
        if redraw is not None:   # (the sample's own page, with the Re-draw button: drawn here as page_html draws it)
            page = _with_redraw(page)
        taken = take_held(made, guide_path)   # (a prepared sample's: what drew the same, taken in now — left off the page)
        if taken:
            print(f"  {len(taken)} look{'s' if len(taken) != 1 else ''} drew exactly the same before and after: "
                  "into the style guide, no approval needed.")
    else:   # (the page at once, the sample on its way: the looks that wait named on it from the start)
        cur_waiting, made, page = _starting("Making the sample: the demos are starting. Each change shows here as soon as its pictures are taken.", redraw is not None)
    # its pictures, as they were when it opened: a sample made again meanwhile (callboard's board, say) replaces the
    # folder's, and the page open here would lose its own (and, while it's made here, each as it's taken)
    pictures = tempfile.mkdtemp(prefix="style-review-")
    files: dict = {}

    def take(folder, names):
        for f in names:
            if os.path.exists(os.path.join(folder, f)):
                shutil.copy2(os.path.join(folder, f), pictures)
                files[f] = os.path.join(pictures, f)
    if make is None:
        take(out, [f for f in os.listdir(out) if f.endswith(".png")])
    saved = sys.stdout, sys.stderr
    if log is not None:   # (the terminal is the board's: say it to the file, yours alone to read)
        sys.stdout = sys.stderr = devpage.private(log)
    import threading
    lock = threading.Lock()
    ended = threading.Event()
    approved = [0]               # (how many approved here: what a step on callboard's board says once it's closed)
    cur: dict[str, Any] = {"page": page, "made": made, "v": 0, "making": make is not None}   # (what the page is now: drawn again as the sample's made)
    stop = threading.Event()     # (the page closed while the sample's made: it stops)

    def html(token: str) -> str:
        # the token the Approve buttons send, set before the page's own script reads it
        # and the changes approved already (since the sample, here or before): left off the page
        # and the page's beat while it's open, and its goodbye as it goes, so the review stops once the last tab is closed
        guide = load_guide(guide_path)["looks"]
        page, made, v = cur["page"], cur["made"], cur["v"]
        cur["served"] = v   # (the page has read the sample this far: watch waits on the rest)
        done = [it["id"] for it in made["items"] if guide.get(it["look"]) == it["now"]]
        return page.replace("<script>var R=window.REVIEW;",
                            f"<script>{devpage.trace()}window.REVIEW={{token:{json.dumps(token)},done:{json.dumps(done)},wait:{wait},v:{v}}};"
                            f"{devpage.beat(token, 2)}var R=window.REVIEW;", 1)

    def approve(q: dict) -> dict:
        try:
            ids = [int(i) for i in q["ids"]]
        except (ValueError, KeyError, TypeError) as e:
            raise ValueError("ids: a list of the changes' numbers") from e
        with lock:   # (an approval under way finishes before the page closes)
            now = looks()
            items = cur["made"]["items"]
            ids, split = whole_groups(items, ids, load_guide(guide_path)["looks"])   # (a group whole, or none of it)
            done, refused = approve_looks(items, ids, now, guide_path)
            refused.update(split)
            left = any(compare(load_guide(guide_path)["looks"], now).values())
        approved[0] += len(done)
        for i in done:
            it = next(x for x in items if x["id"] == i)
            print(f"  approved {it['state']}: {_short(it['look'], 110)}")
        if not left:   # (everything approved: nothing more to do here)
            ended.set()
        return {"approved": done, "refused": refused}

    def live(st):   # (the sample as it's made: the looks with all their pictures so far, on the page)
        items = [it for it in st["items"] if it["id"] in st["done"]]
        shots = {k: v for k, v in st["shots"].items() if int(k) in st["done"]}
        take(st["folder"], {p[k] for ps in shots.values() for p in ps for k in ("before", "after", "diff") if p.get(k)})
        n, total = len(items), len(st["items"])
        said_now = _making_said(st, n, total)
        waiting = [it for it in st["items"] if it["id"] not in st["done"]]
        page = page_html(items, shots, st["fingerprint"], st["off"], st["compared"], st["source"], making=said_now, total=total,
                         stuck=bool(st.get("stuck")), waiting=waiting, redraw=redraw is not None)[0]
        keep = [{k: it[k] for k in ("id", "state", "look", "was", "now")} for it in st["items"]]
        cur.update(page=page, made={"items": keep}, v=cur["v"] + 1, last=st, moved=time.time())

    def making(fn=make, again: bool = False):
        if fn is None:   # (started only with it: up, or Re-draw)
            return
        print("Re-draw pressed: making the sample again, each change on the page as soon as its pictures are taken." if again else
              "The sample doesn't show every look the check flags as it is now, or the code that draws them has changed "
              "since: making it again, each change on the page as soon as its pictures are taken.", flush=True)
        _moved("finding the looks that differ")
        why = ""
        try:
            rc = fn(live, stop)
        except Exception as e:   # noqa: BLE001 — (said, and the page says so: what's there can still be approved)
            why = f"{type(e).__name__}: {e}"
            print(f"The sample couldn't be made: {why}", file=sys.stderr)
            rc = 1
        if stop.is_set():
            return
        made, page = _made_in(out) if rc == 0 else ({}, "")
        if page and redraw is not None:
            page = _with_redraw(page)
        if rc == 0 and not any(compare(load_guide(guide_path)["looks"], looks()).values()):
            ended.set()   # (nothing to sample after all: every look approved meanwhile)
        elif page and made.get("items"):
            take(out, [f for f in os.listdir(out) if f.endswith(".png")])
            cur.update(page=page, made=made, v=cur["v"] + 1, making=False, moved=time.time())
            print("The sample's made: every change is on the page.", flush=True)
        elif cur.get("last"):
            live(dict(cur["last"], stuck=True, why=why))
            cur["making"] = False
        else:
            cur.update(page=page_html([], {}, "", None, True, None, total=len(cur["waiting"]), stuck=True, waiting=cur["waiting"], making=(
                f"The sample couldn't be made: {why or "what 'callboard tool style review' said has why"}. "
                + ("Press Re-draw to try again." if redraw is not None else f"Close this page and run '{REVIEW}' again.")), redraw=redraw is not None)[0],
                v=cur["v"] + 1, making=False)
    cur["waiting"] = cur_waiting
    workers = [threading.Thread(target=making, name="style-sample", daemon=True)]

    def redraw_now(q: dict) -> dict:
        """Re-draw: the sample made again, the page open (a style changed since it opened). One at a time: pressed while
        it's made, it's said so and nothing more starts."""
        if redraw is None:
            raise ValueError("this page can't make its sample again: close it and run " + REVIEW)
        with lock:
            if cur["making"] or any(w.is_alive() for w in workers):
                return {"making": True, "already": True}
            waiting, made_, page_ = _starting("Making the sample again: the demos are starting. Each change shows here as soon as its pictures are taken.", redraw is not None)
            cur.update(page=page_, made=made_, waiting=waiting, v=cur["v"] + 1, making=True, moved=time.time())
            cur.pop("last", None)
            worker_ = threading.Thread(target=making, args=(redraw, True), name="style-sample", daemon=True)
            workers.append(worker_)
            worker_.start()
            if not watcher.is_alive():
                watcher.start()
        return {"making": True, "already": False}

    watcher = threading.Thread(target=_watch_review, args=(ended, stop, cur, wait), name="style-review-watch", daemon=True)

    def up(server, url, token):
        if make is not None:   # (the page's address said first, then the sample made, watched)
            workers[0].start()
            watcher.start()
        if step:   # (a step of callboard's board, its Wardrobe block: the page's address its last line; Enter there
            # skips it, ending it as Ctrl-C would — its pictures' copy removed all the same)
            said(f"http://{urllib.parse.urlsplit(url).netloc}/ · close the page when done")
            import signal

            def skipped(*_):
                raise KeyboardInterrupt
            signal.signal(signal.SIGTERM, skipped)
        if ready:
            ready(server, url, token)
    # (its pictures: served from the copy; its script and styles only by this response's nonce, so the sample has no style="..." of its own)
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "routes_review.json"), encoding="utf-8") as fh:
            table = devpage.routes.load(fh.read())   # (everything the page can be asked: what isn't there is refused at the door)
        live_now = lambda q: {"v": cur["v"], "making": cur["making"], "quiet": round(time.time() - MOVED[0]) if cur["making"] else 0,  # noqa: E731
                              "doing": MOVED[1] if cur["making"] else ""}
        devpage.serve("review", html, {"/live": live_now}, {"/approve": approve, "/redraw": redraw_now}, files=files, table=table,
                      img="'self'", gone=gone, idle=(idle, "callboard tool style review"), open_browser=open_browser, ready=up, ended=ended)
    finally:
        stop.set()
        _stop_sampling(workers)
        shutil.rmtree(pictures, ignore_errors=True)
    left = sum(len(v) for v in compare(load_guide(guide_path)["looks"], looks()).values())
    print(f"Every look is in the style guide. Commit {GUIDE_REL}, and the files as they are now." if not left else
          f"{left} look{'s' if left != 1 else ''} still to approve. Commit {GUIDE_REL} with what you approved.")
    told = os.environ.get("CALLBOARD_REVIEWED", "")
    if told and not left:   # (opened from the callboard UI: it's told everything's approved, and checks Wardrobe again so its light goes green)
        try:
            with open(told + ".new", "w", encoding="utf-8") as fh:
                json.dump({"by": "the review page", "approved": approved[0]}, fh)
            os.replace(told + ".new", told)
        except OSError as e:
            print(f"The callboard UI couldn't be told to check again ({e}): press Run again on Wardrobe.", file=sys.stderr)
    elif not left and not step and log is None:   # (at a terminal: nobody to tell, so it's said what turns the light green)
        print(f"Check again to green-light it: '{REVIEW.removesuffix(" review")} check'.")
    if step and not left:   # (what the block says once its check again finds nothing waiting)
        said(f"{approved[0]} approved just now · commit {GUIDE_REL}" if approved[0] else
             f"every look approved · commit {GUIDE_REL}")
    if log is not None:
        sys.stdout.close()
        sys.stdout, sys.stderr = saved
    return 0


def review_line(n: int, out: str = SAMPLE, now: dict | None = None) -> str:
    """callboard's line for looks waiting: how many, and the one command that opens the page to approve them (in another
    terminal, while the other checks run), to paste as it is — review makes the sample again first when it doesn't show
    what's waiting (sample_shows; ``out`` and ``now`` are the sample's folder and the looks, as review would take them)."""
    return f"{n} look{'s need' if n != 1 else ' needs'} your approval: '{REVIEW}'"


def guide_line(found: list[str]) -> str:
    """callboard's line when no look waits but the guide itself has a problem (guide_problems): what it is, not a count
    of looks, which the review (it shows looks) would have none of."""
    first = found[0] if found else ""
    if STALE_FILE in first:   # (only with something else wrong too: on its own, check keeps the files itself)
        rel = first.split("'s files has ", 1)[1].split(" as ", 1)[0]
        return f"no look waits; the style guide's kept {rel} isn't as committed: put the rest right, and check keeps it again"
    return "no look waits; the style guide needs putting right: " + _short(first, 120)


PREPARED = "prepare.json"   # (in the sample's folder: how the last prepare went — prepare --status)


def _prepared(out: str = SAMPLE) -> dict:
    try:
        with open(os.path.join(out, PREPARED), encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _note_prepared(out: str = SAMPLE, **said) -> None:
    sample_folder(out)
    tmp = os.path.join(out, PREPARED + f".{os.getpid()}")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(said, f, indent=1)
    os.replace(tmp, os.path.join(out, PREPARED))


def _alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def _sampling(out: str = SAMPLE) -> bool:
    """Whether a sample is being made in ``out`` now (sample's lock is held: a prepare, a review or callboard's board)."""
    import fcntl
    path = os.path.join(out, ".sampling")
    if not os.path.exists(path):
        return False
    with open(path, "a") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        fcntl.flock(fh, fcntl.LOCK_UN)
    return False


def prepare_status(out: str = SAMPLE) -> int:
    """``prepare --status``: how the sample's preparation is going, or how it went, and whether it shows what waits now."""
    st = _prepared(out)
    diff = pending()
    waiting = sum(len(v) for v in diff.values())
    if st.get("state") in ("starting", "running") and (_alive(st.get("pid")) or _sampling(out)):
        print(f"Preparing the sample since {st.get('started', '?')} (process {st.get('pid')}): its log is {os.path.relpath(st.get('log') or '', os.getcwd())}.")
        return 0
    if not waiting:
        print("Every look is in the style guide: nothing to prepare.")
        return 0
    if sample_shows(diff, out):
        made = made_by(diff, out) or {}
        kept = f", {made.get('kept')} of its looks' pictures kept from before" if made.get("kept") else ""
        print(f"The sample is ready: {waiting} look{'s' if waiting != 1 else ''}, made {made.get('made', '?')}{kept}. "
              f"'{REVIEW}' opens it at once.")
        return 0
    if st.get("state") == "failed" or (st.get("state") in ("starting", "running")):
        print(f"The last prepare didn't finish (code {st.get('rc', '?')}): see {os.path.relpath(st.get('log') or '', os.getcwd())}. "
              "'callboard tool style prepare' tries again.")
        return 1
    print(f"No sample shows the {waiting} look{'s' if waiting != 1 else ''} waiting as they are now "
          "(the code changed since it was made): 'callboard tool style prepare' makes it.")
    return 0


def prepare(out: str = SAMPLE, here: bool = False) -> int:
    """``callboard tool style prepare``: the sample of whatever waits, made ahead of time so the review opens at once —
    in the background (a process of its own, the command back at once: an agent's quick check never waits on it), or
    ``here`` (--now: in this process, as the background one does). Never an approval: it writes nothing into the style
    guide (what drew the same is held for the review: take_held). Nothing is done when nothing waits, when the sample
    shows what waits already, or when one is being made now (sample's lock: a second prepare starts nothing)."""
    if not os.path.exists(GUIDE):   # (a project that doesn't keep a style guide: nothing of Wardrobe's to prepare —
        # an agent's quick check runs prepare in every repo, and one without a guide would have every look "new")
        print(f"There's no style guide here ({GUIDE_REL}): nothing to prepare.")
        return 0
    diff = pending()
    waiting = sum(len(v) for v in diff.values())
    if not waiting:
        print("Every look is in the style guide: nothing to prepare.")
        return 0
    if sample_shows(diff, out):
        print(f"The sample already shows the {waiting} look{'s' if waiting != 1 else ''} waiting: '{REVIEW}' opens it at once.")
        return 0
    st = _prepared(out)
    if _sampling(out) or (not here and st.get("state") in ("starting", "running") and _alive(st.get("pid"))):
        print("The sample is being made already: 'callboard tool style prepare --status' says how it's going.")
        return 0
    log = os.path.join(out, "prepare.log")
    sample_folder(out)
    started = datetime.datetime.now().isoformat(timespec="seconds")
    if here:
        _note_prepared(out, state="running", pid=os.getpid(), started=started, log=log, looks=waiting)
        try:
            rc = sample(out, accept=False)
        except Exception:
            _note_prepared(out, state="failed", pid=os.getpid(), started=started, log=log, looks=waiting, rc=1,
                           finished=datetime.datetime.now().isoformat(timespec="seconds"))
            raise
        _note_prepared(out, state="done" if rc == 0 else "failed", pid=os.getpid(), started=started, log=log, looks=waiting, rc=rc,
                       kept=KEPT[0], taken=KEPT[1], finished=datetime.datetime.now().isoformat(timespec="seconds"))
        return rc
    env = {k: v for k, v in os.environ.items() if k != "CALLBOARD_PROGRESS"}   # (its bars to its log, never a board's)
    with open(log, "w", encoding="utf-8") as fh:
        child = subprocess.Popen([sys.executable, os.path.abspath(__file__), "prepare", "--now"], cwd=os.getcwd(), env=env,
                                 stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)
    _note_prepared(out, state="starting", pid=child.pid, started=started, log=log, looks=waiting)
    print(f"Preparing the sample of {waiting} look{'s' if waiting != 1 else ''} in the background (process {child.pid}); "
          f"nothing waits on it. 'callboard tool style prepare --status' says how it's going; once it's done, '{REVIEW}' opens at once.")
    return 0


def main(argv: list[str]) -> int:
    """``callboard tool style``: the looks checked against the guide (or the other commands)."""
    cmd = argv[1] if len(argv) > 1 else "check"
    if not WEB_REL:
        print("Wardrobe found no web files here (a folder with a stylesheet and a page): say where they are, [style] web in callboard.toml.", file=sys.stderr)
        return 2
    if cmd == "check":
        now = looks()
        kept = keep_unchanged(now=now)   # (look files changed in no look: kept as they are now, nothing to approve)
        if kept:
            print(f"No look changed in {', '.join(kept)}: {GUIDE_REL} keeps the files as they are now. Commit it with them.")
        found = problems(now=now)
        diff = pending(now=now)
        waiting = sum(len(v) for v in diff.values())
        approved = load_guide().get("looks", {}) if os.path.exists(GUIDE) else {}
        same = sum(approved.get(k) != v for k, v in now.items()) + sum(k not in now for k in approved) - waiting
        if same > 0:   # (written otherwise or renamed, as the guide has them: not flagged, but said)
            print(f"{same} look{'s' if same != 1 else ''} only written otherwise or renamed: the same as the style guide has them, not flagged.")
        made = made_by(diff) if waiting and os.environ.get("CALLBOARD_SAMPLE") != "0" else None
        if feeding():   # (on callboard's board: its bar — every look compared with the guide, by this process alone; or,
            # the looks waiting already in a sample, that sample and the workers that made it)
            if made is not None:
                bar = Progress(waiting, unit="looks sampled", bar="style")
                bar.workers = made.get("workers") if isinstance(made.get("workers"), int) else None
                bar.at(waiting, waiting, "looks · sample from " + str(made.get("made") or "")[11:16])
            else:
                bar = Progress(len(now), unit="looks compared", bar="style")
                bar.workers = 1
                bar.at(len(now), len(now), "looks · against the style guide")
        r = _rules()
        level = (r.level("waiting") if r else "warn") if found else "off"
        from callboard.progress import issue
        for p in found:
            print("  " + p)
            # (each look, one of the board's issues as it's found, at the level [style] waiting holds it: the one way a finding is reported)
            issue({"fail": "error", "warn": "warning", "info": "notice"}.get(level, ""), p.strip())
        if waiting:   # (the looks alone: what the review shows; the guide's own problems aren't looks to approve)
            print(f"{waiting} look{'s' if waiting != 1 else ''} not in the style guide, for the maintainer to look at and "
                  f"approve: '{REVIEW}'")
            said(review_line(waiting, now=now))
            then(0 if made is not None or sample_shows(diff) else 1)   # (on the board: its next step makes the sample, unless it shows them)
        elif found:   # (no look waits: nothing to review, the guide itself to put right, as each problem says)
            print(f"No look waits, but the style guide needs putting right ({len(found)} problem{'s' if len(found) != 1 else ''} above).")
            said(guide_line(found))
            then(0)
        else:
            print("Every look is in the style guide.")
            if kept:   # (what the files kept just now asks of you: the guide committed with them)
                said(f"no look changed; {len(kept)} look file{'s' if len(kept) != 1 else ''} kept as they are now · commit {GUIDE_REL}")
            elif os.environ.get("CALLBOARD_RECHECK") != "1":   # (checked again after the review: its line stands, what was approved)
                said(result(tally(len(now), "look", "approved")))
            then(0)
        if r is not None and hasattr(policy, "lit"):   # (every gate's light on these same looks: callboard's lights)
            policy.lit(r.id, lambda rules: policy.exit_code([rules.level("waiting")] if found else []), policy.exit_code([level]), r)
        if not found:
            return 0
        from callboard.progress import status
        status("looks waiting" if waiting else "style guide to fix")
        return policy.exit_code([level])
    if cmd == "sample":
        rest = argv[2:]
        if rest and (rest[0] != "--before" or len(rest) != 2):
            print("callboard tool style sample [--before <folder>]", file=sys.stderr)
            return 2
        return sample(before=os.path.abspath(rest[1]) if rest else None)
    if cmd == "prepare":
        if argv[2:] not in ([], ["--now"], ["--status"]):
            print("callboard tool style prepare [--now | --status]", file=sys.stderr)
            return 2
        if argv[2:] == ["--status"]:
            return prepare_status()
        return prepare(here=argv[2:] == ["--now"])
    if cmd == "approve":
        return approve()
    if cmd == "review":
        if argv[2:] not in ([], ["--board"], ["--step"], ["--ui"]):
            print("callboard tool style review [--board | --step | --ui]", file=sys.stderr)
            return 2
        # --board: opened from callboard's board (its r key), which is on the terminal: what it says goes to a file
        # --step: a step of callboard's board (its Wardrobe, once the rest is done): on the board's terminal, what it
        # says sent to the board
        # --ui: opened from the callboard UI (a block's Review looks), by you in the browser that page was opened in:
        # no terminal, what it says goes to the same file; the Approve buttons are still yours alone to press
        step, ui = argv[2:] == ["--step"], argv[2:] == ["--ui"]
        log = os.path.join(SAMPLE, "review.log") if argv[2:] in (["--board"], ["--ui"]) else None
        diff = pending()
        if any(diff.values()) and not sample_shows(diff, SAMPLE) and not step:
            # (what check flags, the page shows: the page opened at once, the sample made again while it's open)
            os.makedirs(SAMPLE, exist_ok=True)
            return review(log=log, terminal="" if ui else "screen", make=lambda live, stop: sample(live=live, stop=stop),
                          redraw=lambda live, stop: sample(live=live, stop=stop))
        if any(diff.values()) and not sample_shows(diff, SAMPLE):   # (on callboard's board, a step: made before it, as before)
            import contextlib
            os.makedirs(SAMPLE, exist_ok=True)
            with (devpage.private(log) if log else open(os.devnull, "w", encoding="utf-8")) as fh, \
                    contextlib.redirect_stdout(fh if log else sys.stdout):
                print("The sample doesn't show every look the check flags as it is now, or the code that draws them has changed "
                      "since: making it again.", flush=True)
                if sample():
                    print("The sample couldn't be made: see above.", file=sys.stderr)
                    return 1
        return review(log=log, terminal="" if step or ui else "screen", step=step, redraw=lambda live, stop: sample(live=live, stop=stop))
    print(__doc__)
    return 2


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _answered = cli.front(sys.argv[1:], __doc__, "callboard tool style", options=("--before=", "--board", "--step", "--ui", "--now", "--status"), commands=("check", "sample", "prepare", "approve", "review"))
    if _answered is not None:
        sys.exit(_answered)
    try:
        sys.exit(main(sys.argv))
    except KeyboardInterrupt:   # (Ctrl-C: stopped, said so, no trace — callboard's review at the end, say, skipped)
        print("\nStopped.", file=sys.stderr)
        sys.exit(130)
