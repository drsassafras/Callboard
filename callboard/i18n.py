#!/usr/bin/env python3
"""Translation catalogs: find every translatable text in the project and check each language has it.

    callboard tool i18n check              # translations match their English (catalogs may lag the code)
    callboard tool i18n --callboard        # callboard's Translations block: how far the catalogs are, overall; between
                                           # releases it only tells; where callboard.toml's gate says so every text must be there
    callboard tool i18n check --release    # ...and catalogs in step with the code: nothing missing or unused
    callboard tool i18n check --complete   # ...and every text translated
    callboard tool i18n status             # how much of each language is translated
    callboard tool i18n quality [code]     # plurals short of their CLDR forms, and translations to look at (the quality rule)
    callboard tool i18n sync               # add new texts as null, drop texts no longer used
    callboard tool i18n missing de         # what German still needs, as JSON to fill in (a variant: its respellings)
    callboard tool i18n merge de new.json  # add translations to de's catalog
    callboard tool i18n leftovers          # English text in the scripts not passed through the translation calls
    callboard tool i18n keys               # every key, one per line

What the project is, callboard.toml's [i18n] says (each with a default that fits a web app with its catalogs beside its pages):
* ``catalogs``: the folder of the catalogs, one <code>.json per language (found where it isn't said: a folder named
  i18n or locales that holds .json files);
* ``sources``: the files the texts are read from (globs from the project's root; where it isn't said: the scripts and
  pages in the folder the catalogs' folder is in, and the Python of the folder that one is in);
* ``text_calls`` (T, H), ``marker_calls`` (N: a text marked for translating where it's written, shown elsewhere),
  ``plural_calls`` (P, PH) and ``python_calls`` (M): the calls a text is passed through;
* ``base`` (en): the language the code is written in; ``variants``: catalogs that only hold the texts whose spelling
  differs from the base's (where it isn't said: the base language's regions, en-US, en-GB);
* ``languages``: the languages the app offers, where that's more than its catalogs say;
* ``preview``: languages the app offers as a preview, still in progress: each told how far it is, but never held to a
  target, to the catalogs being in step with the code or to the plural and quality rules (a release ships without them
  complete); a translation it does hold is still checked against its English;
* ``spelling``: the base text's spelling (en-CA), for the ``spellings`` rule: each variant's catalog respells every text
  with a word it spells another way (SPELLINGS: the words, from that spelling to each variant's).

Where the text comes from:
* a script (.js): T("..."), H("..."), N("...") and P(n, "one", "other") / PH(...). Adjacent
  string literals joined with + count as one text, so long ones can be split over lines.
* a page (.html): elements with data-i18n / data-i18n-html, and data-i18n-<attr> attributes.
* Python (.py): M("...") and M("...", one="...").

Each catalog (<code>.json) maps the base language's text to its translation; a plural maps
to {"one": ..., "few": ..., "many": ..., "other": ...} with the categories its language uses.
A variant's catalog only holds the texts whose spelling differs.

Translating happens in place: after ``sync``, every text a language still needs is in its
catalog with the value null. Replace the null with the translation (or a plural object).

Between releases the catalogs may lag: a new text isn't in them yet and one the code no longer
uses lingers. Plain ``check`` allows that; ``check --release`` doesn't.
"""

import ast
import json
import os
import re
import subprocess
import sys
from html.parser import HTMLParser

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import checks, memo, policy  # noqa: E402 — the check tools' shared code, what's kept while the files are the same, and the rules (callboard.toml)
from callboard.iso639 import CODES as ISO639  # noqa: E402 — the ISO 639 language codes, for BCP 47's language subtag
from callboard.schemas import I18N as SCHEMA  # noqa: E402, F401 — this kind's rules and settings: what callboard.toml's [i18n] may say

ROOT = checks.ROOT
CLDR_ORDER = ["zero", "one", "two", "few", "many", "other"]
SKIP = (".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build")   # (folders nothing of the project's own is read from)


def rules_now() -> policy.Rules | None:
    """[i18n]'s rules at the gate whose rules hold (CALLBOARD_RULES, or by hand its nearest); None without a callboard.toml."""
    return checks.levels("i18n")


def _said(r: policy.Rules | None, name: str, default: list[str]) -> list[str]:
    try:
        return (r.items(name) if r else []) or default
    except (KeyError, policy.ConfigError):
        return default


def find_catalogs(root: str) -> str:
    """The catalogs' folder where callboard.toml doesn't say: the first folder named i18n or locales (the shallowest,
    then by name) that holds .json files; "" where there's none."""
    found = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith("."))
        if os.path.basename(dirpath) in ("i18n", "locales") and any(f.endswith(".json") for f in files):
            rel = os.path.relpath(dirpath, root)
            found.append((rel.count(os.sep), rel))
    return min(found)[1] if found else ""


def _setup() -> None:
    """What the project is, from callboard.toml's [i18n] (the docstring's settings), each with its default."""
    global CAT_REL, CATALOGS, BASE, CODES, VARIANTS, TRANSLATED, PREVIEW, SPELLING, TEXT_CALLS, MARKER_CALLS, PLURAL_CALLS, PYTHON_CALLS, SOURCES
    r = rules_now()
    text = lambda name: (r.text(name) if r else "") or ""   # noqa: E731
    CAT_REL = (text("catalogs") or find_catalogs(ROOT)).strip("/")
    CATALOGS = os.path.join(ROOT, CAT_REL) if CAT_REL else ""
    BASE = text("base") or "en"
    have = sorted(f[:-5] for f in (os.listdir(CATALOGS) if CATALOGS and os.path.isdir(CATALOGS) else []) if f.endswith(".json"))
    VARIANTS = tuple(_said(r, "variants", [c for c in have if c.startswith(BASE + "-")]))
    CODES = _said(r, "languages", [BASE, *[c for c in have if c != BASE]])
    TRANSLATED = [c for c in CODES if c != BASE and c not in VARIANTS]
    PREVIEW = tuple(c for c in _said(r, "preview", []) if c in TRANSLATED)
    SPELLING = text("spelling")
    TEXT_CALLS, MARKER_CALLS = tuple(_said(r, "text_calls", ["T", "H"])), tuple(_said(r, "marker_calls", ["N"]))
    PLURAL_CALLS, PYTHON_CALLS = tuple(_said(r, "plural_calls", ["P", "PH"])), tuple(_said(r, "python_calls", ["M"]))
    SOURCES = sources(_said(r, "sources", []))


CAT_REL = CATALOGS = ""
BASE = "en"
CODES: list[str] = []
VARIANTS: tuple[str, ...] = ()
TRANSLATED: list[str] = []
PREVIEW: tuple[str, ...] = ()   # (offered, still in progress: told how far, never held — ``preview``)
SPELLING = ""                   # (the base text's spelling, en-CA: where the spellings rule's word lists start)


def held() -> list[str]:
    """The translated languages held to their targets and to a release's rules: all but the previews."""
    return [c for c in TRANSLATED if c not in PREVIEW]
TEXT_CALLS, MARKER_CALLS, PLURAL_CALLS, PYTHON_CALLS = ("T", "H"), ("N",), ("P", "PH"), ("M",)
SOURCES: list[str] = []


def sources(globs: list[str], root: str = "", catalogs: str | None = None) -> list[str]:
    """The files the texts are read from (full paths, in order): what [i18n] sources' globs match; where it names none,
    the scripts and pages in the folder the catalogs' folder is in, and the Python of the folder that one is in
    (``root``, ``catalogs``: another project's, its catalogs' folder as a full path; this one's where they aren't given)."""
    import glob
    root = root or ROOT
    catalogs = CATALOGS if catalogs is None else catalogs
    out: list[str] = []
    if globs:
        for g in globs:
            out += sorted(p for p in glob.glob(os.path.join(root, g), recursive=True) if os.path.isfile(p))
        return list(dict.fromkeys(out))
    if not catalogs:
        return []
    web = os.path.dirname(catalogs)
    out += [os.path.join(web, n) for n in sorted(os.listdir(web)) if n.endswith((".js", ".html"))]
    pkg = os.path.dirname(web) if os.path.normpath(web) != os.path.normpath(root) else web
    for dirpath, dirs, files in os.walk(pkg):
        dirs[:] = [d for d in dirs if d not in SKIP]
        out += [os.path.join(dirpath, n) for n in sorted(files) if n.endswith(".py")]
    return out


# ------------------------------------------------------------------ plurals
# Each language's CLDR plural categories (the Unicode CLDR's plural rules, as Intl.PluralRules has them:
# resolvedOptions().pluralCategories). French, Spanish, Italian and Portuguese's "many" is only for exact millions.
PLURAL_FORMS = {
    "en": ["one", "other"], "de": ["one", "other"], "nl": ["one", "other"], "sv": ["one", "other"], "tr": ["one", "other"],
    "es": ["one", "many", "other"], "fr": ["one", "many", "other"], "it": ["one", "many", "other"], "pt": ["one", "many", "other"],
    "pl": ["one", "few", "many", "other"], "ru": ["one", "few", "many", "other"], "uk": ["one", "few", "many", "other"],
    "ja": ["other"], "ko": ["other"], "zh": ["other"],
}


def plural_forms(lang: str) -> list[str]:
    """The CLDR plural categories a language has (PLURAL_FORMS, by its base language): one and other where it isn't listed."""
    return PLURAL_FORMS.get(lang.split("-")[0], ["one", "other"])


def plural_category(lang: str, n) -> str:
    """CLDR plural category of ``n`` (the same answer Intl.PluralRules gives)."""
    if not isinstance(n, (int, float)) or isinstance(n, bool):
        return "other"
    whole = float(n).is_integer()
    i = int(abs(n))
    base = lang.split("-")[0]
    if base in ("ja", "zh", "ko"):
        return "other"
    if base in ("es", "fr", "it", "pt") and whole and i and i % 1000000 == 0:
        return "many"
    if base in ("fr", "pt"):
        return "one" if i in (0, 1) else "other"
    if base in ("ru", "uk"):
        if not whole:
            return "other"
        if i % 10 == 1 and i % 100 != 11:
            return "one"
        if 2 <= i % 10 <= 4 and not 12 <= i % 100 <= 14:
            return "few"
        return "many"
    if base == "pl":
        if not whole:
            return "other"
        if i == 1:
            return "one"
        if 2 <= i % 10 <= 4 and not 12 <= i % 100 <= 14:
            return "few"
        return "many"
    return "one" if whole and i == 1 else "other"


def everyday_forms(code: str) -> list[str]:
    """The CLDR plural forms a language uses for the counts the app shows every day (0 to 999, and fractions): what every
    translated plural must have. The rest of its forms (French's "many", only for exact millions: plural_forms) are
    held by the ``plurals`` rule, as a release completes them."""
    used = {plural_category(code, n) for n in [*range(1000), 0.5, 1.5, 2.5]}
    return [c for c in CLDR_ORDER if c in used]
_PLACE = re.compile(r"\{(\w+)\}")
_TAG = re.compile(r"</?([a-zA-Z][a-zA-Z0-9]*)")


GROUPS: dict[str, list[str]] = {}   # (named groups of languages a target may name: none yet)


def targets_now() -> dict[str, float]:
    """Each language's target (the share translated it must reach), from ``targets``: {} when none applies. A preview
    language has none: it's only told how far it is."""
    r = rules_now()
    if r is None:
        return {}
    out = {}
    for code in held():
        t = r.target_for("targets", code, GROUPS)
        if t is not None:
            out[code] = t
    return out


def strict_now() -> bool:
    """Where the catalogs gate — complete, every text translated — decided once, for callboard's Translations block and
    the suite's TranslationTests alike: every language's target is 100%, held as a failure (callboard.toml's [i18n] at the
    gate: main must ship complete, hot releases included). Everywhere else the catalogs may lag the code. Preview
    languages aren't asked; where every translated language is one, the variants' targets say it (the English variants
    are what ships complete)."""
    r = rules_now()
    if r is None:
        return False
    if held():
        t = targets_now()
        return all(t.get(code, 0) >= 100 for code in held()) and r.targets_level("targets") == "fail"
    wanted = [r.target_for("targets", code, GROUPS) for code in VARIANTS]
    return bool(wanted) and all(w is not None and w >= 100 for w in wanted) and r.targets_level("targets") == "fail"


# ------------------------------------------------------------------ JavaScript
def js_tokens(src: str):
    """(kind, value, start) for identifiers, strings, numbers and punctuation; skips comments
    and regular expression literals (told apart from division by what comes before)."""
    i, n, out = 0, len(src), []
    regex_ok = True
    while i < n:
        c = src[i]
        if c in " \t\r\n":
            i += 1
            continue
        if src.startswith("//", i):
            i = src.find("\n", i)
            i = n if i < 0 else i
            continue
        if src.startswith("/*", i):
            i = src.index("*/", i) + 2
            continue
        if c in "\"'`":
            j, buf = i + 1, []
            while src[j] != c:
                if src[j] == "\\":
                    nxt = src[j + 1]
                    buf.append({"n": "\n", "t": "\t", "u": None}.get(nxt, nxt))
                    if nxt == "u":
                        buf[-1] = chr(int(src[j + 2:j + 6], 16))
                        j += 4
                    j += 2
                else:
                    buf.append(src[j])
                    j += 1
            out.append(("str", "".join(buf), i))
            i = j + 1
            regex_ok = False
            continue
        if c == "/" and regex_ok:
            j, in_class = i + 1, False
            while True:
                ch = src[j]
                if ch == "\\":
                    j += 2
                    continue
                if ch == "[":
                    in_class = True
                elif ch == "]":
                    in_class = False
                elif ch == "/" and not in_class:
                    break
                j += 1
            j += 1
            while j < n and src[j].isalpha():
                j += 1
            out.append(("re", src[i:j], i))
            i = j
            regex_ok = False
            continue
        m = re.compile(r"[A-Za-z_$][\w$]*|\d[\d.]*").match(src, i)
        if m:
            word = m.group(0)
            out.append(("id" if not word[0].isdigit() else "num", word, i))
            i = m.end()
            regex_ok = word in ("return", "typeof", "case", "in", "of", "new", "delete", "void", "throw")
            continue
        out.append(("p", c, i))
        i += 1
        regex_ok = c not in ")]}"
    return out


def _literal_chain(toks, k):
    """A string literal, or several joined with +, starting at toks[k]. -> (text, next k) or None."""
    if k >= len(toks) or toks[k][0] != "str":
        return None
    parts, used = [toks[k][1]], [k]
    k += 1
    while k + 1 < len(toks) and toks[k] == ("p", "+", toks[k][2]) and toks[k + 1][0] == "str":
        parts.append(toks[k + 1][1])
        used.append(k + 1)
        k += 2
    # A chain that goes on with + something-else isn't a fixed text.
    if k < len(toks) and toks[k][0] == "p" and toks[k][1] == "+":
        return None
    return "".join(parts), k, used


def _skip_arg(toks, k):
    depth = 0
    while k < len(toks):
        kind, v, _ = toks[k]
        if kind == "p" and v in "([{":
            depth += 1
        elif kind == "p" and v in ")]}":
            if depth == 0:
                return k
            depth -= 1
        elif kind == "p" and v == "," and depth == 0:
            return k
        k += 1
    return k


def from_js(path: str, problems: list | None = None, calls: tuple | None = None):
    """{key: None | one-form}, plus the token indexes of the literals that were used (``calls``: the text, marker and
    plural calls, each a tuple; the project's where they aren't given)."""
    text_calls, marker_calls, plural_calls = calls or (TEXT_CALLS, MARKER_CALLS, PLURAL_CALLS)
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    toks = js_tokens(src)
    keys: dict[str, str | None] = {}
    used: set[int] = set()
    for k, (kind, v, pos) in enumerate(toks):
        if kind != "id" or v not in (*text_calls, *marker_calls, *plural_calls) or k + 1 >= len(toks) or toks[k + 1][1] != "(":
            continue
        if k > 0 and toks[k - 1][1] in (".", "function"):
            continue
        line = src.count("\n", 0, pos) + 1
        if v in (*text_calls, *marker_calls):
            got = _literal_chain(toks, k + 2)
            if got:
                keys.setdefault(got[0], None)
                used.update(got[2])
            elif problems is not None and v not in marker_calls:
                problems.append(f"{os.path.relpath(path, ROOT)}:{line}: {v}() of a variable (fine if its text is marked where it's written)")
        else:
            a = _skip_arg(toks, k + 2)
            one = _literal_chain(toks, a + 1)
            other = one and _literal_chain(toks, one[1] + 1)
            if one and other:
                keys[other[0]] = one[0]
                used.update(one[2] + other[2])
            elif problems is not None:
                problems.append(f"{os.path.relpath(path, ROOT)}:{line}: {v}() without literal texts")
    return keys, used, toks, src


class _HTMLTexts(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.keys: dict[str, None] = {}
        self.stack: list = []
        self.raw = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        for name, _val in attrs:
            if name.startswith("data-i18n-") and name not in ("data-i18n-html",):
                self.keys.setdefault(a.get(name[len("data-i18n-"):]) or "", None)
        if self.stack:
            self.stack[-1][2].append(self.get_starttag_text())
        if "data-i18n" in a or "data-i18n-html" in a:
            self.stack.append([tag, 0, []])
        elif self.stack and self.stack[-1][0] == tag:
            self.stack[-1][1] += 1

    def handle_endtag(self, tag):
        if not self.stack:
            return
        top = self.stack[-1]
        if top[0] == tag and top[1] == 0:
            self.stack.pop()
            self.keys.setdefault(re.sub(r"\s+", " ", "".join(top[2]).strip()), None)
            return
        if top[0] == tag:
            top[1] -= 1
        top[2].append(f"</{tag}>")

    def handle_data(self, data):
        if self.stack:
            self.stack[-1][2].append(data)

    def handle_entityref(self, name):
        self.handle_data(f"&{name};")

    def handle_charref(self, name):
        self.handle_data(f"&#{name};")


def from_html(path: str) -> dict:
    """The texts a page has to translate."""
    p = _HTMLTexts()
    with open(path, encoding="utf-8") as fh:
        p.feed(fh.read())
    p.keys.pop("", None)
    return p.keys


# ---------------------------------------------------------------------- Python
def from_py(path: str, problems: list | None = None) -> dict:
    """The messages a Python file has to translate (``problems`` told of those it can't read)."""
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), path)
    keys: dict[str, str | None] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in PYTHON_CALLS:
            if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                one = next((kw.value.value for kw in node.keywords if kw.arg == "one"
                            and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str)), None)
                if keys.get(node.args[0].value) is None:
                    keys[node.args[0].value] = one
            elif problems is not None and os.path.basename(path) != "i18n.py":
                problems.append(f"{os.path.relpath(path, ROOT)}:{node.lineno}: {node.func.id}() of a variable")
    return keys


def all_keys(problems: list | None = None) -> dict:
    """Every message the app has to translate, from its pages, scripts and Python."""
    keys: dict[str, str | None] = {}

    def add(found):
        for k, one in found.items():
            if keys.get(k) is None:
                keys[k] = one
    for i, p in enumerate(SOURCES):
        checks.getting_ready("i18n", f"reading the app's texts: {os.path.relpath(p, ROOT)}", i, len(SOURCES))   # (on the board: its bar as it goes)
        if p.endswith(".js"):
            add(from_js(p, problems)[0])
        elif p.endswith(".html"):
            add(from_html(p))
        elif p.endswith(".py"):
            add(from_py(p, problems))
    keys.pop("", None)
    return keys


# --------------------------------------------------------------------- checks
def load(code: str) -> dict:
    """A language's catalogue."""
    try:
        with open(os.path.join(CATALOGS, code + ".json"), encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {}


def _shape(text: str):
    return sorted(_PLACE.findall(text)), sorted(t.lower() for t in _TAG.findall(text))


def untranslated(keys: dict, cat: dict) -> list[str]:
    """Texts with no translation yet (absent, null, or a plural with a null form)."""
    def done(v):
        return isinstance(v, str) or (isinstance(v, dict) and all(isinstance(f, str) for f in v.values()))
    return [k for k in keys if not done(cat.get(k))]


def check_catalog(code: str, keys: dict, cat: dict, complete: bool = False, release: bool = False) -> list[str]:
    """Problems with one catalog: placeholders, tags or plural forms that differ; with
    ``release``, texts not in it yet and keys no longer used (what ``sync`` fixes); and with
    ``complete`` (which implies ``release``), texts not translated yet."""
    out = []
    variant = code in VARIANTS
    release = (release or complete) and code not in PREVIEW   # (a preview: only what it holds, checked against its English)
    complete = complete and release
    todo = set(untranslated(keys, cat))
    for key, one in keys.items():
        if key in todo:
            if complete and not variant:
                out.append(f"missing: {key[:90]!r}")
            elif release and not variant and key not in cat:
                out.append(f"not in the catalog (run sync): {key[:70]!r}")
            continue
        val = cat[key]
        want_places, want_tags = _shape(key)
        if one is not None:
            need = everyday_forms(code)
            if variant and isinstance(val, dict):
                need = ["one", "other"]
            if not isinstance(val, dict) or any(c not in val for c in need):
                out.append(f"plural needs {need}: {key[:80]!r}")
                continue
            forms = list(val.values())
            want_places = sorted(set(want_places) | set(_PLACE.findall(one)) - ({"n"} if everyday_forms(code) != ["one", "other"] else set()))
            for f in forms:
                places, tags = _shape(f)
                extra = set(places) - set(_PLACE.findall(key)) - set(_PLACE.findall(one))
                if extra or not set(want_places) - {"n"} <= set(places):
                    out.append(f"placeholders {places} vs {want_places}: {key[:70]!r}")
                if tags != want_tags:
                    out.append(f"tags {tags} vs {want_tags}: {key[:70]!r}")
            continue
        if not isinstance(val, str):
            out.append(f"should be text: {key[:80]!r}")
            continue
        places, tags = _shape(val)
        if places != want_places:
            out.append(f"placeholders {places} vs {want_places}: {key[:70]!r}")
        if tags != want_tags:
            out.append(f"tags {tags} vs {want_tags}: {key[:70]!r}")
    for key in cat:
        if release and key not in keys:
            out.append(f"no longer used: {key[:90]!r}")
    return out


def plural_gaps(code: str, keys: dict, cat: dict) -> list[str]:
    """``plurals``: translated plurals without every CLDR form the language has (beyond the everyday ones check_catalog
    asks for), or with a form it hasn't. Untranslated ones are coverage's, not this."""
    if code in VARIANTS:
        return []
    want = plural_forms(code)
    out = []
    for key, one in keys.items():
        val = cat.get(key)
        if one is None or not isinstance(val, dict) or not all(isinstance(f, str) for f in val.values()):
            continue
        lack = [c for c in want if c not in val]
        extra = [c for c in val if c not in want]
        if lack:
            out.append(f"plural without its {', '.join(repr(c) for c in lack)} form{'s' if len(lack) > 1 else ''} (CLDR): {key[:70]!r}")
        if extra:
            out.append(f"plural with a form {code} hasn't ({', '.join(repr(c) for c in extra)}): {key[:70]!r}")
    return out


_BCP47 = re.compile(r"(?P<lang>[a-z]{2,3})(?:-(?P<script>[A-Z][a-z]{3}))?(?:-(?P<region>[A-Z]{2}|[0-9]{3}))?")


def code_problems(codes: list[str], files: list[str]) -> list[str]:
    """``codes``: each language code a well-formed BCP 47 tag, cased as the standard writes it (language lower case, a
    script title case, a region upper case), its language a real ISO 639 one; and every catalog a language the app offers."""
    out = []
    for code in codes:
        m = _BCP47.fullmatch(code)
        if not m:
            low = code.split("-")
            hint = "-".join([low[0].lower()] + [p.title() if len(p) == 4 else p.upper() for p in low[1:]])
            out.append(f"{code!r} isn't a well-formed BCP 47 tag" + (f" (BCP 47 writes it {hint!r})" if _BCP47.fullmatch(hint) else ""))
        elif m["lang"] not in ISO639:
            out.append(f"{code!r}: {m['lang']!r} isn't an ISO 639 language code")
    for name in files:
        if name.endswith(".json") and name[:-5] not in codes:
            out.append(f"{name}: a catalog for no language the app offers")
    return out


_MARKUP = re.compile(r"<[^>]*>|&#?\w+;")
_CLOSERS = ")\"'”»）」』】"
_FULLWIDTH = str.maketrans({"。": ".", "！": "!", "？": "?", "：": ":", "；": ";"})
_END = re.compile(r"([.!?:;…]+)$")
_WIDE = ("ja", "ko", "zh")   # (written without spaces between words, so far shorter than the English)


def _plain(text: str) -> str:
    """A text as it reads: markup gone, each placeholder a word."""
    return _PLACE.sub("x", _MARKUP.sub("", text))


def _ending(text: str) -> str:
    """The punctuation mark a text closes with (full-width as its ASCII, ... as …), past any closing bracket or quote; none
    for "..", a path's parent rather than punctuation."""
    end = _END.search(_plain(text).rstrip().rstrip(_CLOSERS).rstrip().translate(_FULLWIDTH))
    return end.group(1).replace("...", "…")[-1] if end and end.group(1) != ".." else ""


def quality_problems(code: str, keys: dict, cat: dict) -> list[str]:
    """``quality``: what translation tools (Weblate, the Translate Toolkit's pofilter) check each translation for, beyond
    placeholders and tags: spaces at either end the English hasn't, a doubled space, its line breaks, the closing
    punctuation (a full stop after an abbreviation allowed), the English left as it is (three words or more, not a name),
    and far longer than the English (not in a language written without spaces)."""
    if code in VARIANTS:
        return []
    out = []
    for key, one in keys.items():
        val = cat.get(key)
        pairs = [((one if c == "one" and one is not None else key), f) for c, f in val.items()] if isinstance(val, dict) else [(key, val)]
        for eng, form in pairs:   # (a plural's "one" form against the English singular, its others against the plural)
            if not isinstance(form, str) or not form:
                continue
            said = []
            if (eng[:1].isspace(), eng[-1:].isspace()) != (form[:1].isspace(), form[-1:].isspace()):
                said.append("spaces at its ends differ")
            if "  " in form and "  " not in eng:
                said.append("a doubled space")
            if form.count("\n") != eng.count("\n"):
                said.append(f"{form.count(chr(10))} line breaks, not {eng.count(chr(10))}")
            want, got = _ending(eng), _ending(form)
            if want != got and not (got == "." and not want and re.search(r"(?:^|\W)\w{1,4}\.$", _plain(form).strip())):
                said.append(f"ends {repr(got) if got else 'without punctuation'}, where the English ends {repr(want) if want else 'without'}")
            words = re.findall(r"[A-Za-z]{3,}", _plain(eng))
            if form == eng and len(words) >= 3 and any(w.islower() for w in words):
                said.append("the English, untranslated")
            size, length = len(_plain(eng).strip()), len(_plain(form).strip())
            if code.split("-")[0] not in _WIDE and size >= 8 and length > max(2.5 * size, size + 25):
                said.append(f"{length / size:.1f}× the English's length")
            out += [f"{s}: {key[:70]!r}" for s in said]
    return out


# ------------------------------------------------------------------ spellings
# The words a variant spells another way, from the base text's spelling (``spelling``) to the variant's, each form of a
# word its own entry: what the spellings rule asks a variant's catalog to respell. Only words spelled one way in each,
# whatever they mean (not tire/tyre, curb/kerb, program/programme for software, check/cheque). Canadian English spells
# -ize and -yze as Oxford English does, so the UK list is short: en-GB here is Oxford spelling.
_US_FROM_CA = {
    **{w: w.replace("our", "or") for w in (
        "colour", "colours", "coloured", "colouring", "colourful", "behaviour", "behaviours", "favour", "favours", "favoured",
        "favourite", "favourites", "honour", "honours", "honoured", "labour", "neighbour", "neighbours", "flavour", "flavours",
        "harbour", "rumour", "rumours", "endeavour", "humour", "vapour", "armour", "savour")},
    **{w: w[:-2] + "er" for w in ("centre", "metre", "litre", "theatre", "fibre", "calibre", "sombre")},
    "centres": "centers", "centred": "centered", "metres": "meters", "litres": "liters", "fibres": "fibers", "kilometre": "kilometer",
    "kilometres": "kilometers", "millimetre": "millimeter", "millimetres": "millimeters", "centimetre": "centimeter", "centimetres": "centimeters",
    "grey": "gray", "greys": "grays", "greyed": "grayed", "greying": "graying", "greyish": "grayish",
    "cancelled": "canceled", "cancelling": "canceling", "labelled": "labeled", "labelling": "labeling", "travelled": "traveled",
    "travelling": "traveling", "traveller": "traveler", "travellers": "travelers", "modelled": "modeled", "modelling": "modeling",
    "signalled": "signaled", "signalling": "signaling", "totalled": "totaled", "totalling": "totaling", "fuelled": "fueled",
    "levelled": "leveled", "levelling": "leveling", "marvellous": "marvelous", "channelled": "channeled", "tunnelled": "tunneled",
    "catalogue": "catalog", "catalogues": "catalogs", "catalogued": "cataloged", "analogue": "analog", "licence": "license",
    "licences": "licenses", "defence": "defense", "offence": "offense", "pretence": "pretense", "programme": "program",
    "programmes": "programs", "jewellery": "jewelry", "mould": "mold", "moulds": "molds", "manoeuvre": "maneuver",
    "sceptical": "skeptical", "plough": "plow", "moustache": "mustache", "cosy": "cozy", "aeroplane": "airplane",
}
_GB_FROM_CA = {
    "analyze": "analyse", "analyzed": "analysed", "analyzing": "analysing", "analyzer": "analyser", "analyzers": "analysers",
    "paralyze": "paralyse", "paralyzed": "paralysed", "catalyze": "catalyse", "catalyzed": "catalysed",
    "aluminum": "aluminium", "pajamas": "pyjamas", "program guide": "programme guide",
}
SPELLINGS: dict[tuple[str, str], dict[str, str]] = {("en-CA", "en-US"): _US_FROM_CA, ("en-CA", "en-GB"): _GB_FROM_CA}
_KEEP = re.compile(r"(<[^>]*>|\{\w+\}|&#?\w+;)")   # (a tag, a placeholder, an entity: never respelled)


def spellings_for(code: str) -> dict[str, str]:
    """The words variant ``code`` spells another way than the base text (SPELLINGS, from ``spelling``): {} where none."""
    return SPELLINGS.get((SPELLING, code), {}) if code in VARIANTS else {}


def _words(words: dict[str, str]) -> re.Pattern | None:
    return re.compile(r"\b(" + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True)) + r")\b", re.I) if words else None


def respell(text: str, words: dict[str, str]) -> str:
    """``text`` with each word in ``words`` spelled the variant's way, its capitals kept (Colour, Color; GREY, GRAY);
    tags, placeholders and entities as they are."""
    found = _words(words)
    if found is None:
        return text

    def one(m: re.Match) -> str:
        was, now = m.group(0), words[m.group(0).lower()]
        if was.isupper() and len(was) > 1:
            return now.upper()
        return now[0].upper() + now[1:] if was[0].isupper() else now
    return "".join(part if _KEEP.fullmatch(part) else found.sub(one, part) for part in _KEEP.split(text))


def respellings(code: str, keys: dict) -> dict:
    """Every text variant ``code`` spells another way, as its catalog should hold it (a plural as its two forms)."""
    words = spellings_for(code)
    out: dict = {}
    for k, one in keys.items():
        forms = {"one": one, "other": k} if one is not None else {"": k}
        now = {f: respell(t, words) for f, t in forms.items()}
        if now != forms:
            out[k] = now[""] if one is None else now
    return out


def spelling_gaps(code: str, keys: dict, cat: dict) -> list[str]:
    """``spellings``: the texts variant ``code`` spells another way that its catalog doesn't respell (not there, or
    still with the base text's word)."""
    words = spellings_for(code)
    found = _words(words)
    out = []
    for k, want in respellings(code, keys).items():
        got = cat.get(k)
        forms = list(got.values()) if isinstance(got, dict) else [got]
        if not all(isinstance(f, str) for f in forms) or (isinstance(want, dict) and not isinstance(got, dict)):
            out.append(f"not respelled: {k[:80]!r}")
            continue
        texts = [f for f in forms if isinstance(f, str)]
        left = sorted({m.group(0).lower() for f in texts for part in _KEEP.split(f) if not _KEEP.fullmatch(part)
                       for m in (found.finditer(part) if found else [])})
        if left:
            out.append(f"still spells {', '.join(repr(w) for w in left)}: {k[:70]!r}")
    return out


def needed(keys: dict, cat: dict) -> dict:
    """What a language still needs, to fill in: each untranslated text, as ``missing`` prints it and the Translations
    page exports it — the English (a plural as its two forms), to be replaced by the translation."""
    todo = set(untranslated(keys, cat))
    return {k: ({"one": one, "other": k} if one is not None else k) for k, one in keys.items() if k in todo}


def page(keys: dict, problems: list[str], strict: bool) -> dict:
    """The Translations page in the callboard UI (callboard/progress.py's detail): how far each language is, what each still
    needs (its export), what's wrong in its catalog, and the English that doesn't go through the helpers."""
    try:
        with open(os.path.join(HOME, "callboard", "ui", "languages.json"), encoding="utf-8") as fh:
            names = dict(json.load(fh))
    except (OSError, ValueError):
        names = {}
    texts = [[k, v] for k, v in needed(keys, {}).items()]   # (every text once, as its export: a language's needs are indexes into it)
    index = {k: i for i, (k, _) in enumerate(texts)}
    languages = []
    for i, code in enumerate(TRANSLATED):
        checks.getting_ready("i18n", f"how far each language is: {code}", i, len(TRANSLATED))
        cat = load(code)
        needs = [index[k] for k in needed(keys, cat)]
        done = len(keys) - len(needs)
        languages.append({"code": code, "name": names.get(code, code), "done": done, "total": len(keys),
                          "pct": round(100.0 * done / len(keys), 1) if keys else 100.0, "needs": needs,
                          "problems": check_catalog(code, keys, cat)})
    total = len(keys) * len(TRANSLATED)
    return {"kind": "i18n", "strict": strict, "texts": texts, "languages": languages,
            "pct": round(100.0 * sum(lang["done"] for lang in languages) / total, 1) if total else 100.0,
            "variants": [{"code": code, "name": names.get(code, code), "spellings": len(load(code)),
                          "problems": check_catalog(code, keys, load(code)) + spelling_gaps(code, keys, load(code))} for code in VARIANTS],
            "preview": list(PREVIEW),
            "problems": list(problems), "leftovers": leftovers()}


def catalog(code: str) -> str:
    """A language's catalog, from the project's root: what a finding of it names."""
    return os.path.join(CAT_REL, f"{code}.json")


def present_check(keys: dict, base: str, level: str) -> list:
    """Diff mode: the texts added since ``base`` (keys no catalog at ``base`` had) that a catalog hasn't translated."""
    from callboard.checks import Finding
    found = []
    for code in held():
        rel = catalog(code)
        try:
            got = subprocess.run(["git", "-C", ROOT, "show", f"{base}:{rel}"], capture_output=True, text=True, timeout=30)
            before = json.loads(got.stdout) if got.returncode == 0 else {}
        except (OSError, ValueError, subprocess.TimeoutExpired):
            before = {}
        cat = load(code)
        new = [k for k in keys if k not in before and not cat.get(k)]
        if new:
            found.append(Finding("Translations", rel, 0, 0, "warning",
                                 f"{len(new)} texts added since {base} not translated: " + ", ".join(repr(k)[:40] for k in new[:5]) + ("…" if len(new) > 5 else ""),
                                 "present", level=level))
    return found


def save(code: str, cat: dict) -> None:
    """A language's catalogue saved."""
    with open(os.path.join(CATALOGS, code + ".json"), "w", encoding="utf-8") as fh:
        json.dump(cat, fh, ensure_ascii=False, indent=1, sort_keys=True)
        fh.write("\n")


def text_scripts(files: list[str], calls: tuple | None = None) -> list[str]:
    """The scripts among ``files`` that have texts to translate (``calls`` as from_js takes them): what leftovers looks
    through where [i18n] leftover_scripts isn't said. Each script's answer is kept while it's the file it was
    (callboard/memo.py's while_same): the Integrations page asks it of every script at each read."""
    calls = calls or (TEXT_CALLS, MARKER_CALLS, PLURAL_CALLS)   # (the ones it's read with, part of what's kept)
    return [p for p in files if p.endswith(".js") and memo.while_same(("i18n.text_scripts", p, calls), [p], lambda p=p: bool(from_js(p, calls=calls)[0]))]


def leftovers() -> list[str]:
    """English-looking string literals in the scripts that have texts to translate, that don't go through the calls."""
    out = []
    named = [os.path.normpath(os.path.join(ROOT, x)) for x in _said(rules_now(), "leftover_scripts", [])]   # (the scripts to look through, where the project says)
    for path in [p for p in SOURCES if p.endswith(".js") and (not named or os.path.normpath(p) in named)]:
        keys, used, toks, src = from_js(path)
        if not keys:   # (a script with nothing to translate: a library's, a tool's — not looked through)
            continue
        for k, (kind, v, pos) in enumerate(toks):
            if kind != "str" or k in used:
                continue
            text = re.sub(r"<[^>]*>", " ", v)
            if not re.search(r"[A-Za-z]{2,}[ ,.;:!?’]+[A-Za-z]{2,}|^[A-Z][a-z]{2,}", text):
                continue
            prev = toks[k - 1][1] if k else ""
            if prev in ("querySelector", "querySelectorAll", "getElementById") or re.fullmatch(r"[\w.-]+", v):
                continue
            out.append(f"{os.path.basename(path)}:{src.count(chr(10), 0, pos) + 1}: {v[:100]!r}")
    return out


def main(argv: list[str]) -> int:
    """``callboard tool i18n``: the catalogues checked (or the other commands)."""
    cmd = argv[1] if len(argv) > 1 else "check"
    _setup()
    if not CATALOGS or not os.path.isdir(CATALOGS):
        from callboard.progress import result
        print(result("No translation catalogs found here" + (f": {CAT_REL} isn't a folder" if CAT_REL else ': name their folder, [i18n] catalogs = "…" in callboard.toml')))
        return 2
    problems: list[str] = []
    keys = all_keys(problems)
    if cmd == "--callboard":
        # callboard's Translations block: the overall share translated, and each language against its target (callboard.toml's
        # [i18n] targets at the gate: 0 between releases, where the catalogs may lag — the block only tells, grey;
        # 100 on main, which must ship complete — a language short is a finding, held as the rule says). The same common
        # checks code and result line as the other check tools.
        from callboard.checks import Check, Finding, Outcome
        from callboard.progress import counted
        r = rules_now()
        targets = targets_now()
        strict = strict_now()
        shown = page(keys, problems, strict)   # (its page in the callboard UI: the one account, the numbers below from it)
        shown["targets"] = targets
        left = {lang["code"]: lang["total"] - lang["done"] for lang in shown["languages"] if lang["done"] < lang["total"]}
        facts = [f"{shown['pct']:.1f}% translated", counted(len(TRANSLATED), "language"), counted(len(keys), "text")]
        if PREVIEW:
            facts.insert(2, f"{len(PREVIEW)} in preview")
        found = []
        level = r.targets_level("targets") if r else "off"
        short = [(lang["code"], lang["pct"], targets[lang["code"]]) for lang in shown["languages"]
                 if lang["code"] in targets and lang["pct"] < targets[lang["code"]]]
        for code, pct, target in sorted(short, key=lambda t: (t[1] - t[2], t[0])):
            found.append(Finding("Translations", catalog(code), 0, 0, "error",
                                 f"{pct:.1f}% translated, under its target of {target:g}% ({left.get(code, 0)} of {counted(len(keys), 'text')} to do)",
                                 "targets", level=level))
        if short and all(t >= 100 for _, _, t in short):
            print("  every text must be translated before this goes: 'callboard tool i18n sync', then fill"
                  " what's null ('callboard tool i18n missing <code>' says what a language still needs)")
        elif (due := {code: n for code, n in left.items() if code not in PREVIEW}) and not short:   # (a preview's: not a release's to do)
            print(f"  {counted(sum(due.values()), 'translation')} still to do in {counted(len(due), 'language')}"
                  " (the catalogs may lag between releases; a release completes them)")
        if r and r.level("unused") != "off":
            for code in held() + list(VARIANTS):
                for problem in check_catalog(code, keys, load(code), release=True):
                    found.append(Finding("Translations", catalog(code), 0, 0, "warning",
                                         problem, "unused", level=r.level("unused")))
        if r and r.level("spellings") != "off":
            for code in VARIANTS:
                gaps = spelling_gaps(code, keys, load(code))
                if gaps:
                    found.append(Finding("Translations", catalog(code), 0, 0, "warning",
                                         f"{counted(len(gaps), 'text')} to respell ('callboard tool i18n missing {code}'): " + "; ".join(gaps[:3]) + ("…" if len(gaps) > 3 else ""),
                                         "spellings", level=r.level("spellings")))
        if r and r.level("present") != "off" and r.ctx.base:
            found += present_check(keys, r.ctx.base, r.level("present"))
        # the standards a catalog is held to beyond its own English: CLDR's plural forms, BCP 47's language codes, and
        # the translation tools' quality checks — each a finding per language, what it found counted, the first named
        for rule, unit, what, look in (("plurals", "plural", "short of their CLDR forms", plural_gaps),
                                       ("quality", "translation", "to look at", quality_problems)):
            if r and r.level(rule) != "off":
                for i, code in enumerate(held()):
                    checks.getting_ready("i18n", f"each language's {'plural forms' if rule == 'plurals' else 'translations'} against its standards: {code}", i, len(held()))
                    got = look(code, keys, load(code))
                    if got:
                        found.append(Finding("Translations", catalog(code), 0, 0, "warning",
                                             f"{counted(len(got), unit)} {what}: " + "; ".join(got[:3]) + ("…" if len(got) > 3 else ""),
                                             rule, level=r.level(rule)))
        if r and r.level("codes") != "off":
            for problem in code_problems(CODES, sorted(os.listdir(CATALOGS))):
                found.append(Finding("Translations", CAT_REL, 0, 0, "warning", problem, "codes", level=r.level("codes")))
        notes = {"info": "in progress", "warn": "behind target", "fail": "under target"}
        if level != "off":   # (a language with no target here, not complete: told, grey — not met, not failed; one whose
            for lang in shown["languages"]:   # target is 0%, as between releases, has met it; a preview's never has one)
                code = lang["code"]
                if code in left and code not in targets and (code in PREVIEW or not strict):
                    found.append(Finding("Translations", catalog(code), 0, 0, "information",
                                         f"{lang['pct']:.1f}% translated, " + ("a preview" if code in PREVIEW else "no target here")
                                         + f" ({left[code]} of {counted(len(keys), 'text')} to do)", "targets", level="info"))
        # each language its own check, so the bar counts them: at its target, or short at the target's level. A finding
        # of an English spelling (en-US, en-GB) is the catalogs', a check of its own only when there is one.
        mine = {code: [f for f in found if f.path == catalog(code)] for code in TRANSLATED}
        rest = [f for f in found if not any(f.path == catalog(code) for code in TRANSLATED)]
        units = [Check(code, (lambda fs=fs, code=code: Outcome(code, "", fs))) for code, fs in mine.items()]
        if rest:
            units.append(Check("English spellings", lambda: Outcome("English spellings", "", rest)))
        return checks.run(units, bar="i18n", more=shown, rules=r, notes=notes, met="languages at target", facts=facts)
    if cmd == "keys":
        for k in keys:
            print(k)
        return 0
    if cmd == "quality":
        for code in argv[2:] or TRANSLATED:
            cat = load(code)
            for problem in plural_gaps(code, keys, cat) + quality_problems(code, keys, cat):
                print(f"{code:6} {problem}")
        return 0
    if cmd == "leftovers":
        print("\n".join(leftovers() + problems))
        return 0
    if cmd == "status":
        print(f"{len(keys)} texts")
        for code in TRANSLATED:
            done = len(keys) - len(untranslated(keys, load(code)))
            print(f"{code:6} {done:5} translated  {100 * done // len(keys):3}%")
        return 0
    if cmd == "sync":
        for code in argv[2:] or TRANSLATED:
            cat = load(code)
            new = {k: cat.get(k) for k in keys}
            save(code, new)
            print(f"{code}: {len(keys) - len(untranslated(keys, new))} of {len(keys)} translated")
        return 0
    if cmd == "missing":
        code = argv[2]
        cat = load(code)
        if code in VARIANTS:   # (a variant: the texts it spells another way that its catalog doesn't respell yet, respelled)
            gaps = {k for k in respellings(code, keys) if spelling_gaps(code, {k: keys[k]}, cat)}
            print(json.dumps({k: v for k, v in respellings(code, keys).items() if k in gaps}, ensure_ascii=False, indent=1))
            return 0
        print(json.dumps(needed(keys, cat), ensure_ascii=False, indent=1))
        return 0
    if cmd == "merge":
        code, path = argv[2], argv[3]
        cat = load(code)
        with open(path, encoding="utf-8") as fh:
            cat.update(json.load(fh))
        cat = {k: cat[k] for k in keys if k in cat}
        save(code, cat)
        print(f"{code}: {len(keys) - len(untranslated(keys, cat))} of {len(keys)} translated")
        return 0
    bad = 0
    complete = "--complete" in argv
    release = "--release" in argv
    print(f"{len(keys)} texts")
    for problem in code_problems(CODES, sorted(os.listdir(CATALOGS))):
        bad += 1
        print("codes ", problem)
    for code in TRANSLATED + list(VARIANTS):
        cat = load(code)
        issues = check_catalog(code, keys, cat, complete, release) + (plural_gaps(code, keys, cat) if complete and code not in PREVIEW else []) \
            + (spelling_gaps(code, keys, cat) if (release or complete) and code in VARIANTS else [])
        bad += bool(issues)
        left = "" if code in VARIANTS else f"  ({len(untranslated(keys, cat))} untranslated{', a preview' if code in PREVIEW else ''})"
        print(f"{code:6} {'ok' if not issues else str(len(issues)) + ' problems'}{left}")
        for p in issues[:15]:
            print("   ", p)
    return 1 if bad else 0


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _answered = cli.front(sys.argv[1:], __doc__, "callboard tool i18n", options=('--callboard', '--complete', '--release'), commands=('check', 'keys', 'quality', 'leftovers', 'status', 'sync', 'missing', 'merge'))
    sys.exit(main(sys.argv) if _answered is None else _answered)
