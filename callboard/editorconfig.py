"""A project's .editorconfig, read as editors read it and held up against its files: Code Validation's EditorConfig check
(callboard/typecheck.py runs it, through callboard/checks.py as every check tool).

    settings(root, rel)   what the project's .editorconfig files say of one file: {property: value}, as an editor has it
    check(root, rel)      what of it that file doesn't meet: [(line, col, message, code)]
    files(root)           the files it's checked on: every one git keeps that a section names, but a binary, a
                          minified copy, a source map or a lock file (each written by a tool, never by hand)

What an editor would make true on saving is what's held: the charset (utf-8 with no byte order mark, utf-8-bom with one,
utf-16be/le's mark), the line endings (lf, crlf, cr: every one the same), the final newline (insert_final_newline true:
there; false: not), no whitespace at a line's end (trim_trailing_whitespace), the indentation's kind (indent_style:
no tab in a space-indented line's indent; a tab-indented line's indent not begun with spaces, but the one space before
a block comment's "*"), and max_line_length where it's a number. indent_size isn't held: how far each line is in is the
code's own layout (an argument lined up under another), which no editor rewrites on saving.

The files are found as editors find them: each folder's .editorconfig from the file's own up to the project's root,
stopping at one with root = true; the sections in the order they're read, the nearer file's last, so it wins. A section's
name is a glob (*, **, ?, [abc], [!abc], {a,b}, {1..10}); one with no / names a file in any folder below its own.
"""

from __future__ import annotations

import fnmatch
import os
import re

NAME = ".editorconfig"
# (written by a tool, never by hand: what the project's .editorconfig asks of an editor isn't theirs to meet)
MADE = ("*.min.*", "*.map", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "Cargo.lock", "poetry.lock",
        "uv.lock", "Gemfile.lock", "composer.lock", "go.sum", "*.patch", "*.diff")
KNOWN = ("indent_style", "indent_size", "tab_width", "end_of_line", "charset", "trim_trailing_whitespace", "insert_final_newline", "max_line_length")
BOMS = {"utf-8-bom": b"\xef\xbb\xbf", "utf-16be": b"\xfe\xff", "utf-16le": b"\xff\xfe"}
ENDINGS = {"lf": "\n", "crlf": "\r\n", "cr": "\r"}


def _glob(pattern: str) -> re.Pattern[str]:
    """An .editorconfig section's name as a regular expression over a path from its file's folder ("/"-separated)."""
    anchored = "/" in pattern
    pattern = pattern.removeprefix("/")
    out, i, n, depth = [], 0, len(pattern), 0
    while i < n:
        c = pattern[i]
        if c == "\\" and i + 1 < n:
            out.append(re.escape(pattern[i + 1]))
            i += 2
            continue
        if c == "*":
            if pattern.startswith("**", i):
                out.append(".*")
                i += 2
                continue
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            end = pattern.find("]", i + 1)
            if end < 0 or "/" in pattern[i:end]:
                out.append(re.escape(c))
            else:
                body = pattern[i + 1:end]
                neg = body.startswith("!")
                out.append("[" + ("^" if neg else "") + body[1 if neg else 0:].replace("\\", "\\\\") + "]")
                i = end + 1
                continue
        elif c == "{":
            end = pattern.find("}", i + 1)
            inner = pattern[i + 1:end] if end > 0 else ""
            num = re.fullmatch(r"([+-]?\d+)\.\.([+-]?\d+)", inner)
            if num:
                lo, hi = sorted((int(num.group(1)), int(num.group(2))))
                out.append("(?:" + "|".join(str(x) for x in range(hi, lo - 1, -1)) + ")" if hi - lo < 1000 else r"[+-]?\d+")
                i = end + 1
                continue
            if end > 0 and "," in inner:
                out.append("(?:")
                depth += 1
            else:
                out.append(re.escape(c))
        elif c == "," and depth:
            out.append("|")
        elif c == "}" and depth:
            out.append(")")
            depth -= 1
        else:
            out.append(re.escape(c))
        i += 1
    body = "".join(out)
    return re.compile(("" if anchored else r"(?:.*/)?") + body + r"\Z")


def _parse(path: str) -> tuple[bool, list[tuple[str, dict[str, str]]]]:
    """One .editorconfig: whether it's the root, and its sections in order, each (its glob, {property: value})."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    root, sections, current = False, [], None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in "#;":
            continue
        if line.startswith("[") and line.endswith("]"):
            current = (line[1:-1], {})
            sections.append(current)
            continue
        key, eq, value = line.partition("=")
        if not eq:
            continue
        key, value = key.strip().lower(), value.strip()
        if current is None:
            root = root or (key == "root" and value.lower() == "true")
        else:
            current[1][key] = value.lower() if key in KNOWN else value
    return root, sections


def settings(root: str, rel: str) -> dict[str, str]:
    """What the project's .editorconfig files say of the file at ``rel`` (from the project's root): {property: value},
    each from the nearest file's last section that names it; "unset" takes one away."""
    rel = rel.replace(os.sep, "/")
    folders, here = [], os.path.dirname(rel)
    while True:
        folders.append(here)
        if not here:
            break
        here = os.path.dirname(here)
    read: list[tuple[str, list[tuple[str, dict[str, str]]]]] = []
    for folder in folders:   # (nearest first, to the root: stopping at one that says it's the root)
        path = os.path.join(root, folder, NAME)
        if not os.path.isfile(path):
            continue
        try:
            is_root, sections = _parse(path)
        except OSError:
            continue
        read.append((folder, sections))
        if is_root:
            break
    out: dict[str, str] = {}
    for folder, sections in reversed(read):   # (the farthest first, so the nearest wins)
        under = rel[len(folder) + 1:] if folder else rel
        for glob, props in sections:
            if _glob(glob).match(under):
                out.update(props)
    return {k: v for k, v in out.items() if v != "unset"}


def files(root: str, listed: list[str]) -> list[str]:
    """Of the project's files (``listed``, from its root: what git keeps), the ones an .editorconfig names: never a
    minified copy, a source map or a lock file (MADE); a binary file is passed over when it's read."""
    if not any(os.path.basename(f) == NAME for f in listed):
        return []
    return [f for f in listed if os.path.basename(f) != NAME and not any(fnmatch.fnmatch(os.path.basename(f), m) for m in MADE)
            and settings(root, f)]


def check(root: str, rel: str) -> list[tuple[int, int, str, str]]:
    """What of its .editorconfig the file at ``rel`` doesn't meet: [(line, col, message, property)]; [] for a binary
    file (a NUL in it) or one no section names."""
    said = settings(root, rel)
    if not said:
        return []
    try:
        with open(os.path.join(root, rel), "rb") as fh:
            data = fh.read()
    except OSError:
        return []
    if b"\0" in data and not said.get("charset", "").startswith("utf-16"):
        return []   # (a binary file: not text an editor writes)
    out: list[tuple[int, int, str, str]] = []
    charset = said.get("charset", "")
    if charset in BOMS and not data.startswith(BOMS[charset]):
        out.append((1, 1, f"isn't {charset}: it doesn't begin with the byte order mark", "charset"))
    if charset == "utf-8" and data.startswith(BOMS["utf-8-bom"]):
        out.append((1, 1, "begins with a byte order mark: charset is utf-8, without one", "charset"))
    if charset.startswith("utf-16"):
        return out   # (its lines aren't read here: a UTF-16 file's checks are the charset's alone)
    if charset in ("utf-8", "utf-8-bom"):
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as e:
            line = data[:e.start].count(b"\n") + 1
            out.append((line, e.start - (data.rfind(b"\n", 0, e.start) + 1) + 1, "isn't UTF-8 here", "charset"))
    text = data.decode("utf-8", errors="replace").removeprefix("\ufeff")
    eol = said.get("end_of_line", "")
    if eol in ENDINGS:
        for no, m in enumerate(re.finditer(r"\r\n|\r|\n", text), 1):
            if m.group() != ENDINGS[eol]:
                said_as = {"\r\n": "CRLF", "\r": "CR", "\n": "LF"}[m.group()]
                out.append((no, 1, f"ends with {said_as}: end_of_line is {eol}", "end_of_line"))
                break   # (one said: the file's endings are a whole, one fix for all of them)
    final = said.get("insert_final_newline", "")
    if text and final == "true" and not text.endswith(("\n", "\r")):
        out.append((len(re.split(r"\r\n|\r|\n", text)), 1, "doesn't end with a newline: insert_final_newline is true", "insert_final_newline"))
    elif text and final == "false" and text.endswith(("\n", "\r")):
        out.append((len(re.split(r"\r\n|\r|\n", text)) - 1, 1, "ends with a newline: insert_final_newline is false", "insert_final_newline"))
    lines = re.split(r"\r\n|\r|\n", text)
    trim = said.get("trim_trailing_whitespace") == "true"
    style = said.get("indent_style", "")
    width = said.get("max_line_length", "")
    limit = int(width) if width.isdigit() else 0
    for no, line in enumerate(lines, 1):
        if trim and line != line.rstrip(" \t"):
            out.append((no, len(line.rstrip(" \t")) + 1, "whitespace at the end of the line: trim_trailing_whitespace is true", "trim_trailing_whitespace"))
        indent = line[:len(line) - len(line.lstrip(" \t"))]
        if style == "space" and "\t" in indent:
            out.append((no, indent.index("\t") + 1, "indented with a tab: indent_style is space", "indent_style"))
        elif style == "tab" and indent.startswith(" ") and not (indent == " " and line.lstrip().startswith("*")) and line.strip():
            out.append((no, 1, "indented with spaces: indent_style is tab", "indent_style"))
        if limit and len(line) > limit:
            out.append((no, limit + 1, f"{len(line)} characters long: max_line_length is {limit}", "max_line_length"))
    return out
