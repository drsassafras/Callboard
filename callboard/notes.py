"""A project's change notes and manual release items: what the UI's Gates page shows and ticks, and what a project's
release tool checks. One place, so the page and the tool read and write the same files:

* the change notes: the .md files added under the notes folder ([release] notes_dir, "changes") since the last release
  tag, committed or not (or the committed ones alone: what a release is held to);
* the manual items: what's ticked of callboard.toml's [release] manual_items for a version, kept beside the notes as
  ``manual-<version>.json``;
* a note's own words: a header between ``+++`` lines (TOML: its type — feature, fix, change, security, internal — its
  one-line summary, and where it's breaking, what a user must do), then what else to say. From them: the release
  notes, a section per type, and a commit's message, ``<type>: <summary>``. A note with no header (the old style) is
  read as a change, its first line the summary.

Nothing here reads the environment or callboard.toml: the caller says which repository, which folder and which tag.
"""
import datetime
import json
import os
import re
import subprocess
import textwrap
import tomllib
from dataclasses import dataclass, field


def git(repo: str, *args: str) -> str | None:
    """git's words for that repository, None when it failed (or isn't there)."""
    try:
        got = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return got.stdout if got.returncode == 0 else None


def change_notes(repo: str, where: str, tag: str, committed: bool = False) -> list[str]:
    """The change notes written since the last release: the .md files added under the notes folder since the release tag
    (committed or not; ``committed``: those in a commit alone), in name order."""
    added: set[str] = set()
    if tag:
        got = git(repo, "diff", "--name-only", "--diff-filter=A", f"{tag}..HEAD", "--", where) or ""
    elif committed:
        got = git(repo, "ls-tree", "-r", "--name-only", "HEAD", "--", where) or ""
    else:
        got = git(repo, "ls-files", "--", where) or ""
    added |= {ln.strip() for ln in got.splitlines() if ln.strip()}
    if not committed:
        got = git(repo, "ls-files", "--others", "--exclude-standard", "--", where) or ""
        added |= {ln.strip() for ln in got.splitlines() if ln.strip()}
    return sorted(a for a in added if a.endswith(".md"))


def manual_file(repo: str, where: str, version: str) -> str:
    """The file that keeps the ticks of a version's manual release items."""
    return os.path.join(repo, where, f"manual-{version}.json")


def manual_state(repo: str, where: str, version: str) -> dict[str, bool]:
    """What's ticked of the manual release items for that version."""
    try:
        with open(manual_file(repo, where, version), encoding="utf-8") as fh:
            got = json.load(fh)
        return {str(k): bool(v) for k, v in got.items()} if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def tick(repo: str, where: str, version: str, item: str, done: bool = True) -> str:
    """A manual release item ticked (or unticked) for that version, written; what to say of it."""
    state = manual_state(repo, where, version)
    state[item] = done
    path = manual_file(repo, where, version)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=1, sort_keys=True)
    return f"{item}: {'done' if done else 'to do'} for {version} ({os.path.relpath(path, repo)})"


# ---------------------------------------------------------------- a note's own words: its type, its summary
TYPES = ("feature", "fix", "change", "security", "internal")   # (what a note can say it is: [release] notes, the bump, the commit's title)
RANK = ("feature", "security", "fix", "change", "internal")    # (which of a commit's notes is its title: the first of these; a breaking one before all)
PREFIX = {"feature": "feat", "fix": "fix", "change": "change", "security": "security", "internal": "chore"}   # (a commit title's, Conventional Commits' words)
SUMMARY_MAX = 90   # (a summary is a line: the commit's title and the release notes' bullet)
FENCE = "+++"      # (the lines around a note's header: TOML, as callboard.toml is)


@dataclass
class Note:
    """One change note: its file (from the repository's root), what it is (``type``), its line for the release notes and
    the commit's title (``summary``), what a user must do where it's ``breaking`` ("" where it isn't), its ``area``, the
    words under the header (``body``), whether it has a header at all (``typed``: an old-style note hasn't), and what's
    wrong with it (``problems``, "" where nothing is)."""
    path: str
    type: str = "change"
    summary: str = ""
    breaking: str = ""
    area: str = ""
    body: str = ""
    typed: bool = False
    problems: list[str] = field(default_factory=list)


def parse(path: str, text: str, areas: list[str] | None = None) -> Note:
    """A note's text read: a header between ``+++`` lines (TOML: type, summary, breaking, area), then its body. One with
    no header is an old-style note: a change, its first line the summary, the rest the body. ``areas``: the areas the
    project names ([release] areas); an area not among them is a problem where it names any."""
    lines = text.replace("\r\n", "\n").split("\n")
    first = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    if first is None or lines[first].strip() != FENCE:
        rest = [ln for ln in lines if ln.strip()]
        summary = rest[0].strip().lstrip("#-* ").strip() if rest else ""
        body = "\n".join(lines[lines.index(rest[0]) + 1:]).strip() if rest else ""
        return Note(path, summary=summary, body=body)
    end = next((i for i in range(first + 1, len(lines)) if lines[i].strip() == FENCE), None)
    if end is None:
        return Note(path, typed=True, problems=[f"its header isn't closed: no second {FENCE} line"])
    note = Note(path, typed=True, body="\n".join(lines[end + 1:]).strip())
    try:
        head = tomllib.loads("\n".join(lines[first + 1:end]))
    except tomllib.TOMLDecodeError as e:
        note.problems.append(f"its header isn't TOML: {e}")
        return note
    for key in sorted(set(head) - {"type", "summary", "breaking", "area"}):
        note.problems.append(f"{key} isn't a note's (type, summary, breaking, area)")
    kind = head.get("type")
    if kind in TYPES:
        note.type = str(kind)
    else:
        note.problems.append(f"type {kind!r} isn't one of {', '.join(TYPES)}" if kind is not None else f"no type ({', '.join(TYPES)})")
    summary = head.get("summary")
    note.summary = summary.strip() if isinstance(summary, str) else ""
    if not note.summary:
        note.problems.append("no summary: the line the release notes and the commit's title say")
    elif "\n" in note.summary:
        note.problems.append("its summary is more than a line")
    elif len(note.summary) > SUMMARY_MAX:
        note.problems.append(f"its summary is {len(note.summary)} characters: {SUMMARY_MAX} at most")
    elif note.summary.endswith("."):
        note.problems.append("its summary ends in a full stop: it's a title")
    breaking = head.get("breaking", False)
    if breaking is True:
        note.breaking = "yes"
    elif isinstance(breaking, str) and breaking.strip():
        note.breaking = breaking.strip()
    elif breaking not in (False, ""):
        note.problems.append("breaking is true, or a sentence saying what a user must do")
    area = head.get("area", "")
    note.area = area.strip() if isinstance(area, str) else ""
    if not isinstance(area, str):
        note.problems.append("area is a word")
    elif note.area and areas and note.area not in areas:
        note.problems.append(f"area {note.area!r} isn't one of [release] areas ({', '.join(areas)})")
    return note


def read(repo: str, paths: list[str], areas: list[str] | None = None) -> list[Note]:
    """The notes at those paths (from the repository's root), read; one that can't be read is passed over."""
    out = []
    for rel in paths:
        try:
            with open(os.path.join(repo, rel), encoding="utf-8") as fh:
                out.append(parse(rel, fh.read(), areas))
        except (OSError, UnicodeDecodeError):
            continue
    return out


def rank(note: Note) -> int:
    """Where a note stands among a commit's: a breaking one first, then by RANK."""
    return -1 if note.breaking else RANK.index(note.type) if note.type in RANK else len(RANK)


def slug(summary: str, words: int = 6) -> str:
    """A note's file name from its summary: its first few words, lower case, joined by dashes."""
    got = re.findall(r"[a-z0-9]+", summary.lower())[:words]
    return "-".join(got) or "change"


def write(repo: str, where: str, kind: str, summary: str, area: str = "", breaking: str = "", body: str = "", day: str = "") -> str:
    """A new note under the notes folder, ``<day>-<slug>.md`` (a number after it where that's taken); its path from the
    repository's root. The type must be one of TYPES and the summary a line; what's wrong is a ValueError."""
    if kind not in TYPES:
        raise ValueError(f"{kind!r} isn't a note's type: {', '.join(TYPES)}")
    probe = parse("", "\n".join([FENCE, f"type = {_toml(kind)}", f"summary = {_toml(summary)}", FENCE]))
    if probe.problems:
        raise ValueError(probe.problems[0])
    day = day or datetime.date.today().isoformat()
    folder = os.path.join(repo, where)
    os.makedirs(folder, exist_ok=True)
    base, n = f"{day}-{slug(summary)}", 1
    name = f"{base}.md"
    while os.path.exists(os.path.join(folder, name)):
        n += 1
        name = f"{base}-{n}.md"
    head = [FENCE, f"type = {_toml(kind)}"]
    if area:
        head.append(f"area = {_toml(area)}")
    head.append(f"summary = {_toml(summary.strip())}")
    if breaking:
        head.append(f"breaking = {_toml(breaking)}")
    head.append(FENCE)
    with open(os.path.join(folder, name), "x", encoding="utf-8") as fh:
        fh.write("\n".join(head) + "\n" + (f"\n{body.strip()}\n" if body.strip() else ""))
    return os.path.join(where, name)


def _toml(text: str) -> str:
    """A TOML basic string of that text."""
    return json.dumps(text, ensure_ascii=False)


# ---------------------------------------------------------------- the release notes, and a commit's message
GROUPS = (("Before you update", None), ("Security", "security"), ("New", "feature"), ("Fixed", "fix"), ("Changed", "change"))


def release_notes(found: list[Note]) -> str:
    """The release notes made of the notes: a section each (the breaking ones first, with what a user must do; then
    security, new, fixed, changed), a bullet each, its body indented under it; the internal ones left out but counted.
    Notes that are all old-style (no header) are joined as they are, as before there were types."""
    if not any(n.typed for n in found):
        return "\n\n".join(t for t in (_whole(n) for n in found) if t)
    order = lambda n: (n.area, n.path)   # noqa: E731 — (by area, then the file's name: its date first)
    parts = []
    for title, kind in GROUPS:
        these = sorted([n for n in found if (n.breaking if kind is None else (not n.breaking and n.type == kind))], key=order)
        if not these:
            continue
        lines = [f"## {title}", ""]
        for n in these:
            lines.append(f"- {n.summary}" + (f" ({n.breaking})" if kind is None and n.breaking != "yes" else ""))
            lines += [f"  {ln}" if ln.strip() else "" for ln in n.body.split("\n") if n.body]
        parts.append("\n".join(lines).rstrip())
    inside = sum(1 for n in found if n.type == "internal" and not n.breaking)
    if inside:
        parts.append(f"Plus {inside} internal change{'s' if inside != 1 else ''} (tests, tooling).")
    return "\n\n".join(parts)


def _whole(n: Note) -> str:
    return "\n\n".join(p for p in (n.summary, n.body) if p).strip()


def message(found: list[Note], width: int = 72) -> str:
    """A commit's message made of its notes: the title the first note's (by rank), ``<type>: <summary>`` (a ``!`` where
    it's breaking); its body under it, wrapped; the other notes listed; a ``Change-Note:`` trailer for each. "" for none."""
    if not found:
        return ""
    found = sorted(found, key=lambda n: (rank(n), n.path))
    top = found[0]
    out = [f"{PREFIX.get(top.type, 'change')}{'!' if top.breaking else ''}: {top.summary}"]
    if top.body:
        out += ["", _wrap(top.body, width)]
    if top.breaking and top.breaking != "yes":
        out += ["", _wrap(f"BREAKING CHANGE: {top.breaking}", width)]
    if found[1:]:
        out += ["", "Also:"] + [f"- {PREFIX.get(n.type, 'change')}{'!' if n.breaking else ''}: {n.summary}" for n in found[1:]]
    out += [""] + [f"Change-Note: {n.path}" for n in found]
    return "\n".join(out) + "\n"


def _wrap(text: str, width: int) -> str:
    """Paragraphs wrapped at ``width``; a list, a heading, code or an indented line left as it is."""
    out = []
    for para in text.split("\n\n"):
        keep = any(ln.lstrip()[:1] in ("-", "*", "#", "`", "|", ">") or ln[:1] in (" ", "\t") for ln in para.split("\n") if ln)
        out.append(para if keep else textwrap.fill(" ".join(para.split()), width))
    return "\n\n".join(out)


def uncommitted(repo: str, where: str, staged: bool = False) -> list[str]:
    """The notes a commit made now would carry: those added or changed in the index (``staged``: what a commit-msg hook
    sees), else every one not committed yet, changed or new; in name order."""
    if staged:
        got = git(repo, "diff", "--cached", "--name-only", "--diff-filter=AM", "--", where) or ""
    else:
        got = (git(repo, "diff", "HEAD", "--name-only", "--diff-filter=AM", "--", where) or "") + "\n" + \
              (git(repo, "ls-files", "--others", "--exclude-standard", "--", where) or "")
    return sorted({ln.strip() for ln in got.splitlines() if ln.strip().endswith(".md")})
