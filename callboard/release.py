#!/usr/bin/env python3
"""The release checks: what has to be true of the code before it's released (merged into the release branch and
tagged). callboard runs them in a block of their own; what each is held as — told (info) between releases, a failure
at release — is callboard.toml's [release] at the gate whose rules hold (callboard/policy.py), so a run between
releases can't fail on what only a release needs.

    callboard tool release              # each check, a line each; what to do for one that isn't met
    callboard tool release --callboard  # callboard's Release block: the same checks as an overall readiness — what's
                                        # still to go (how many are ready is its bar) — grey between releases, red
                                        # where the gate holds them as failures
    callboard tool release alpha        # tag the code an alpha (callboard.toml's [tags]): the earliest look at a version
    callboard tool release start        # tag the code a preview (callboard.toml's [tags]); push the tag to start it
    callboard tool release candidate    # tag a release candidate: the freeze, and the release pull request
    callboard tool release final        # tag the release itself ([tags] release): on the release branch once its
                                        # pull request is merged (on the one branch where there's no other).
                                        # Each tag is of the next release: where the version files don't say it yet,
                                        # they're moved to it and committed ("Version X.Y.Z") first, and it says so;
                                        # nothing is pushed: it prints the push to run
    callboard tool release hotfix <name>    # a hotfix/<name> branch off the release branch
    callboard tool release tick <item>      # a manual release item done (the UI's Gates page does the same)
    callboard tool release notes        # the release notes: the change notes written since the last release, a
                                        # section per type (breaking first, then security, new, fixed, changed)
    callboard tool release notes add <type> "<summary>" [--area=<area>] [--breaking=<what a user must do>]
                                        # a change note written under the notes folder: feature, fix, change, security
                                        # or internal, its summary a line (the release notes' and the commit's title)
    callboard tool release message [--hook=<file>]
                                        # the commit message made of the notes not committed yet (the staged ones
                                        # where any are); --hook: a commit-msg hook's, the message file filled in
                                        # where it's empty or "." and given its Change-Note trailers
    callboard tool release bump [patch|minor|major|X.Y.Z] [--force]
                                        # the version moved on, in the version file and each version_also file: when
                                        # not said, what the typed notes since the last release suggest (a breaking
                                        # one a major — a minor below 1.0.0 —, a feature a minor, else a patch), and
                                        # with none, a patch on a hotfix/ branch, else a minor (the next X.Y.0);
                                        # not told, it leaves a version not released yet that the Version check takes
                                        # and the notes agree with as it is (that's the next release: tagging it is
                                        # what's next). Bump is never needed — a tag moves the version itself — it's
                                        # for choosing another version; held to the Version check's rules first (--force: moved all the same). The
                                        # new version is the one line it prints; what it changed goes to stderr

The checks:
* the version: the file [config] version_file names (a ``__version__ = "X.Y.Z"`` or ``version = "X.Y.Z"`` line, a JSON
  ``"version": "X.Y.Z"`` key, a script's ``NAME_VERSION="X.Y.Z"``: policy.VERSION_LINE) says a new X.Y.0 above what's
  released, or a fix to what's released (its next patch, X.Y.Z+1), and isn't tagged yet. What's released is the newest
  release tag and, where the work lands on a branch of its own, the release branch's version; with nothing released
  yet, any X.Y.0 is the first release;
* the tags: tagged properly — each tag of the code's version and the newest release tag on code whose version file says
  that tag's version, every file [release] version_also names saying the same version as the version file, the newest
  release tag on the release branch, and no tag that looks like a version but doesn't follow [tags];
* the translations, the coverage, the security audits, the looks: where the project has that integration (Translations,
  Coverage, Security Audit, Wardrobe), what it holds at the release gate is met — its own command, run as a release
  holds it; a project without one hasn't that check;
* the project's own ([release] own_checks: each "Name: command"): the command, run from the project's root, exits 0;
  its last line is what came of it, the lines before what to do;
* the change notes: one written and committed since the last release (a file under [release] notes_dir): a release is
  made of what's committed. Each typed note's header right (callboard/notes.py), and none a feature or breaking on a
  hotfix/ branch; after the commit [release] notes_from names, every note typed and every commit since the last
  release carrying one (adding or changing a note, or a ``Change-Note:`` trailer: ``Change-Note: none`` for one that
  needs none);
* the manual items: each of [release] manual_items ticked for the version (the UI's Gates page, or tick).

The released version is read from git: the repository callboard runs in (CALLBOARD_REPO, which callboard sets, since
the code it tests may be a copy from git rather than a checkout), else the project's folder.
"""

import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field, replace

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import (  # noqa: E402 — the check tools' shared code, the notes and ticks, the rules (callboard.toml)
    checks,
    memo,
    notes,
    policy,
    schemas,
)
from callboard.checks import Check, Finding, Outcome  # noqa: E402

SCHEMA = schemas.RELEASE   # (this kind's rules: what callboard.toml's [release] may say)

ROOT = checks.ROOT
TAG = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")   # a release tag (v0.16.0); a pre-release (v0.16.0-beta.1) isn't one
VERSION = policy.VERSION_LINE   # (the line that says the version: the one callboard/policy.py's Config.version reads)
# The checks that are another integration's, by the kind of integration: its rule here, and its name.
OTHERS = {"i18n": ("translations", "Translations"), "coverage": ("coverage", "Coverage"), "audit": ("audits", "Security audits"), "style": ("looks", "Looks")}


@dataclass
class Result:
    """One release check's result: its name, the rule that holds it, whether it's met, and what came of it in a line."""
    name: str
    key: str
    ok: bool
    line: str                                         # what came of it, in a line
    todo: list[str] = field(default_factory=list)     # for one that isn't met: what's wrong, and what to do


def _repo() -> str:
    """The repository worked on: CALLBOARD_REPO (callboard, the UI: the project the page serves), else the project's."""
    return os.environ.get("CALLBOARD_REPO") or ROOT


def _cfg() -> policy.Config | None:
    try:
        return policy.Config(policy.find_file()) if policy.find_file() else None
    except policy.ConfigError:
        return None


def version_file(cfg: policy.Config | None = None) -> str:
    """The file that says the code's version ([config] version_file), from the project's root; "" where none is named."""
    cfg = cfg or _cfg()
    return str(cfg.table("config").get("version_file") or "") if cfg else ""


def _git(*args: str) -> str | None:
    """What git says to ``args`` in the repository worked on (None where it fails). Within a page's read (the Gates
    page: the Version card asks the same of git again for each bump and each tag) each is asked once."""
    return _git_in(_repo(), args)


@memo.kept
def _git_in(repo: str, args: tuple[str, ...]) -> str | None:
    try:
        got = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return got.stdout if got.returncode == 0 else None


def version_of(text: str) -> str | None:
    """The version a file's text sets (its ``__version__`` or ``version`` line), or None."""
    m = re.search(VERSION, text, re.M)
    return m.group(2) if m else None


def parse(version: str) -> tuple[int, int, int] | None:
    """A version's three numbers, or None where it isn't one."""
    m = TAG.match(version.strip())
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def released_on(cfg: policy.Config | None) -> str:
    """What's released: the release branch, as the remote has it."""
    return "origin/" + ((cfg.release_branch() if cfg else "") or "main")


def released(rel: str, on: str, tags_only: bool = False) -> tuple[tuple[int, int, int] | None, str]:
    """The newest version released — the release branch's, or a release tag's, whichever is newer — and where it was
    read. ``tags_only``: the release tags alone (where the work lands on the release branch itself, its version is the
    code being released, not what's released)."""
    found: list[tuple[tuple[int, int, int], str]] = []
    main = None if tags_only else _git("show", f"{on}:{rel}")
    v = parse(version_of(main) or "") if main else None
    if v:
        found.append((v, f"{on.split('/')[-1]} has {'.'.join(map(str, v))}"))
    for tag in (_git("tag", "-l") or "").split():
        t = parse(tag)
        if t:
            found.append((t, f"tag {tag}"))
    if not found:
        return None, ""
    return max(found)


def current(rel: str) -> str:
    """The version the code says now ("" where its file doesn't)."""
    try:
        with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
            return version_of(fh.read()) or ""
    except OSError:
        return ""


def one_branch(cfg: policy.Config | None) -> bool:
    """Whether the work lands on the release branch itself (no development branch of its own): then only a release tag
    says what's released."""
    return cfg is None or cfg.development_branch() == cfg.release_branch()


def check_version(text: str | None = None) -> Result:
    """The Version check: the code's version is a release version — a new X.Y.0 above what's released, or a fix to what's
    released (its next patch) — not tagged yet."""
    name, key = "Version", "version"
    cfg = _cfg()
    rel = version_file(cfg)
    if not rel:
        return Result(name, key, False, "callboard.toml doesn't say where the version is",
                      ['Name the file that says it: [config] version_file = "…" (a __version__ = "X.Y.Z" or version = "X.Y.Z" line).'])
    if text is None:
        try:
            with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
                text = fh.read()
        except OSError as e:
            return Result(name, key, False, f"can't read {rel}: {e.strerror}")
    have = version_of(text)
    if not have:
        return Result(name, key, False, f"no version in {rel}")
    v = parse(have)
    if not v:
        return Result(name, key, False, f"{have} isn't a release version (X.Y.Z)", [f"Set the version in {rel} to the release, a new X.Y.0 (say {have.split('-')[0]})."])
    on, alone = released_on(cfg), one_branch(cfg)
    top, where = released(rel, on, tags_only=alone)
    if top is None and not alone and _git("rev-parse", "--verify", "--quiet", on) is None:
        return Result(name, key, False, f"{have}: can't tell what's released (no {on}, no release tags)", [f"git fetch origin, so {on} is there to compare with."])
    if top is None:   # (nothing released yet: the first release is any X.Y.0)
        if v[2] != 0:
            return Result(name, key, False, f"{have} isn't a new X.Y.0 (nothing released yet)", [f"A first release is an X.Y.0: set the version in {rel} to {v[0]}.{v[1]}.0."])
        if (_git("tag", "-l", f"v{have}") or "").strip():
            return Result(name, key, False, f"{have} is tagged already", [f"v{have} exists: set the version to {v[0]}.{v[1] + 1}.0."])
        return Result(name, key, True, f"{have}, the first release (nothing released yet)")
    nxt, fix = f"{top[0]}.{top[1] + 1}.0", f"{top[0]}.{top[1]}.{top[2] + 1}"
    patch = v[:2] == top[:2] and v[2] == top[2] + 1   # (a fix to what's released: a hotfix, or a patch release of its own)
    if v <= top:
        return Result(name, key, False, f"{have} isn't above what's released ({where})", [f"Set the version in {rel} to {nxt} (or a new major, {top[0] + 1}.0.0); a fix to what's released is its next patch, {fix}."])
    if v[2] != 0 and not patch:
        return Result(name, key, False, f"{have} isn't a new X.Y.0 nor the next patch of {'.'.join(map(str, top))} ({where})",
                      [f"A release starts a new minor (or major) version with .0: set the version in {rel} to {nxt}; a fix to what's released is its next patch, {fix}."])
    if not patch and v[:2] <= top[:2]:
        return Result(name, key, False, f"{have} isn't above what's released ({where})", [f"Set the version in {rel} to {nxt} (or a new major, {top[0] + 1}.0.0)."])
    if (_git("tag", "-l", f"v{have}") or "").strip():
        return Result(name, key, False, f"{have} is tagged already", [f"v{have} exists: set the version to {fix if patch else nxt}."])
    line = f"{have}, {'a fix to what is released' if patch else 'a new release'} ({where})"
    sug = suggestion()
    if sug["to"] and sug["to"] != have:
        line += f"; the notes suggest {sug['to']} ({sug['why']})"
    return Result(name, key, True, line)


def _as_release() -> dict[str, str]:
    """The environment a command of the project's is run in here: this run's, held as a release holds it, and its
    words a reader's (not the board's feed)."""
    env = {k: v for k, v in os.environ.items() if k not in ("CALLBOARD_PROGRESS", "CALLBOARD_DETAIL")}
    ctx = policy.context()
    env.update(replace(ctx, rules="release", cap="", diff=False).env())
    return env


def _run(cmd: str, env: dict[str, str]) -> tuple[int, list[str]]:
    """A command of the project's, from its root: its exit code and the lines it said (the board's feed left out)."""
    from callboard.progress import FEED
    try:
        got = subprocess.run(shlex.split(cmd), capture_output=True, text=True, timeout=900, cwd=ROOT, env=env, stdin=subprocess.DEVNULL)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        return policy.BROKEN, [f"couldn't be run: {e}"]
    return got.returncode, [ln.strip() for ln in (got.stdout + got.stderr).splitlines() if not ln.startswith(FEED) and ln.strip()]


def check_other(kind: str) -> Callable[[], Result] | None:
    """The check that's another integration's (``kind``: Translations, Coverage, the Security Audit, the Wardrobe): what
    it holds at the release gate met, by its own command run as a release holds it. None where the project hasn't one."""
    key, name = OTHERS[kind]
    cfg = _cfg()
    i = next((x for x in (cfg.integrations() if cfg else []) if x["kind"] == kind), None)
    if i is None:
        return None

    def check() -> Result:
        rc, lines = _run(i["cmd"], dict(_as_release(), CALLBOARD_INTEGRATION=i["id"]))
        line = lines[-1] if lines else f"exit {rc}"
        if rc in (policy.PASS, policy.INFO):
            return Result(name, key, True, line)
        return Result(name, key, False, line, lines[:-1][:15] + [f"{i['title']}: what it holds at the release gate isn't met ({i['cmd']})."])
    return check


def own_checks(rules: policy.Rules | None) -> list[tuple[str, str]]:
    """The project's own release checks ([release] own_checks: each "Name: command"), as (name, command)."""
    out = []
    for item in (rules.items("own_checks") if rules else []):
        name, _, cmd = item.partition(":")
        if name.strip() and cmd.strip():
            out.append((name.strip(), cmd.strip()))
    return out


def check_own(name: str, cmd: str) -> Callable[[], Result]:
    """One of the project's own: its command exits 0. Its last line is what came of it, the lines before what to do."""
    def check() -> Result:
        rc, lines = _run(cmd, _as_release())
        line = lines[-1] if lines else ("met" if rc == 0 else f"exit {rc}")
        return Result(name, "own", rc == 0, line, [] if rc == 0 else lines[:-1][:15])
    return check


def notes_dir() -> str:
    """The folder the change notes are kept in."""
    r = checks.levels("release")
    return (r.text("notes_dir") if r else "") or "changes"


def last_release_tag() -> str:
    """The newest release tag ([tags] release), "" when there's none yet."""
    cfg = _cfg()
    return policy.newest_tag(_repo(), cfg, pre=False) if cfg else ""


@memo.kept
def change_notes(committed: bool = False) -> list[str]:
    """The change notes written since the last release: the .md files added under the notes folder since the release tag
    (committed or not; ``committed``: those committed alone), in name order (callboard/notes.py: what the UI's Gates
    page lists)."""
    return notes.change_notes(_repo(), notes_dir(), last_release_tag(), committed=committed)


def areas() -> list[str]:
    """The areas a note may name ([release] areas); none: any."""
    r = checks.levels("release")
    return r.items("areas") if r else []


def notes_from() -> str:
    """The commit typed notes are held to after ([release] notes_from: the last one before them), "" where they aren't."""
    r = checks.levels("release")
    return (r.text("notes_from") if r else "") or ""


def the_notes(committed: bool = False) -> list[notes.Note]:
    """The change notes since the last release, read (callboard/notes.py)."""
    return notes.read(_repo(), change_notes(committed=committed), areas())


def release_notes() -> str:
    """The release notes: the notes since the last release a section per type (callboard/notes.py's release_notes);
    where none is typed, each note's text as it is, in name order, joined with a blank line."""
    found = the_notes()
    if any(n.typed for n in found):
        got = notes.release_notes(found)
        return got + "\n" if got else ""
    parts = []
    for rel in change_notes():
        try:
            with open(os.path.join(_repo(), rel), encoding="utf-8") as fh:
                parts.append(fh.read().strip())
        except OSError:
            continue
    return "\n\n".join(p for p in parts if p) + ("\n" if parts else "")


def suggestion() -> dict:
    """The bump the typed notes since the last release suggest: ``step`` (patch, minor, major; "" for none), ``to`` (the
    version, from what's released, not from the version file: after a release dev says the next X.Y.0 already),
    ``why`` in a line, and ``warn`` where the notes and the branch don't agree. None typed, or nothing released yet:
    no step, and the branch says (bump's own rule)."""
    found = [n for n in the_notes() if n.typed]
    out = {"step": "", "to": "", "why": "", "warn": ""}
    if not found:
        return out
    cfg = _cfg()
    rel = version_file(cfg)
    top, _ = released(rel, released_on(cfg), tags_only=one_branch(cfg)) if rel else (None, "")
    tag = last_release_tag()
    counts: dict[str, int] = {}
    for n in found:
        counts[n.type] = counts.get(n.type, 0) + 1
    words = {"feature": "feature", "fix": "fix", "change": "change", "security": "security fix", "internal": "internal change"}
    said = ", ".join(f"{counts[k]} {words[k]}{'es' if words[k].endswith('fix') and counts[k] != 1 else 's' if counts[k] != 1 else ''}"
                     for k in notes.TYPES if counts.get(k))
    broken = sum(1 for n in found if n.breaking)
    out["why"] = (f"{broken} breaking, " if broken else "") + said + f" since {tag or 'the start'}"
    if top is None:
        out["warn"] = "nothing released yet: the first release is the version file's X.Y.0"
        return out
    if broken:
        step = "major" if top[0] else "minor"
        if not top[0]:
            out["warn"] = "breaking below 1.0.0: a minor, as 0.x versions go (1.0.0 is a major you choose)"
    elif counts.get("feature"):
        step = "minor"
    elif any(counts.get(k) for k in ("fix", "security", "change")):
        step = "patch"
    else:
        out["warn"] = "only internal notes: nothing a user would see to release"
        return out
    if branch().startswith("hotfix/") and step != "patch":
        out["warn"] = f"{'a breaking note' if broken else 'a feature'} on a hotfix branch: a hotfix is a patch (move it to dev, or release it as a {step})"
        step = "patch"
    out["step"], out["to"] = step, next_from(top, step)
    return out


def next_from(have: tuple[int, int, int], step: str) -> str:
    """The version a step moves ``have`` to."""
    return {"major": f"{have[0] + 1}.0.0", "minor": f"{have[0]}.{have[1] + 1}.0"}.get(step, f"{have[0]}.{have[1]}.{have[2] + 1}")


STEPS = ("patch", "minor", "major")   # (what bump moves the version by, when it isn't given one)


def branch() -> str:
    """The branch checked out ("HEAD" when none is)."""
    return (_git("rev-parse", "--abbrev-ref", "HEAD") or "").strip()


def next_version(have: tuple[int, int, int], to: str = "") -> str:
    """The version a bump moves to: ``to`` a step (patch, minor, major) or an X.Y.Z; when it isn't said, a patch on a
    hotfix/ branch (a fix to what's released) and a minor anywhere else (a release from the development branch is a new
    X.Y.0)."""
    to = to or ("patch" if branch().startswith("hotfix/") else "minor")
    if to == "major":
        return f"{have[0] + 1}.0.0"
    if to == "minor":
        return f"{have[0]}.{have[1] + 1}.0"
    if to == "patch":
        return f"{have[0]}.{have[1]}.{have[2] + 1}"
    v = parse(to)
    if not v:
        raise ValueError(f"{to!r} isn't {', '.join(STEPS)} or an X.Y.Z version")
    return ".".join(map(str, v))


def _set_version(text: str, new: str) -> str:
    return re.sub(VERSION, lambda m: f"{m.group(1)}{new}{m.group(3)}", text, count=1, flags=re.M)


def bump(to: str = "", force: bool = False, said: list[str] | None = None) -> str:
    """The version moved on (next_version: ``to``, else by the branch), in [config] version_file and each file [release]
    version_also names (a script that says its release itself). The new version is held to the Version check's rules
    first — above what's released (a new X.Y.0, or the next patch of what's released) and not tagged — and isn't moved
    where it fails them, unless ``force``. Returns the new version; what changed, a line each, goes in ``said``."""
    said = [] if said is None else said
    rel = version_file()
    if not rel:
        raise ValueError('callboard.toml doesn\'t say where the version is ([config] version_file = "…")')
    was = current(rel)
    have = parse(was)
    if not have:
        raise ValueError(f"no X.Y.Z version in {rel}")
    sug = suggestion() if not to else {}
    new = next_version(have, sug.get("to") or to)
    if new == was:
        raise ValueError(f"the version is {new} already ({rel})" + (f", as the notes suggest ({sug['why']})" if sug.get("to") else ""))
    if not to and (up := up_to_date(sug)):
        raise ValueError(f"{up}: no bump needed, tagging releases it. Name a step to move it on all the same ('callboard tool release bump minor').")
    if sug.get("to"):
        said.append(f"the notes suggest a {sug['step']}: {sug['why']}" + (f" ({sug['warn']})" if sug["warn"] else ""))
    if not force:
        with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
            r = check_version(_set_version(fh.read(), new))
        if not r.ok:
            raise ValueError("\n".join([f"{new} isn't a version to move to: {r.line}", *r.todo, "('--force' moves it all the same.)"]))
    r = checks.levels("release")
    for path in [rel, *(r.items("version_also") if r else [])]:
        full = os.path.join(ROOT, path)
        if not os.path.isfile(full):
            said.append(f"{path}: not there, passed over")
            continue
        with open(full, encoding="utf-8") as fh:
            text = fh.read()
        old = version_of(text)
        if old is None:
            said.append(f"{path}: no version line, passed over")
            continue
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(_set_version(text, new))
        said.append(f"{path}: {old} → {new}" + (f" (it said {old}, not {was})" if old != was else ""))
    return new


def bump_options() -> list[dict]:
    """What the Gates page offers to bump to: each step (patch, minor, major) with the version it moves to, whether the
    Version check would take it (``ok``, and ``why`` not), and the one bump takes when it isn't told (``default``): what
    the typed notes suggest where they do (``reason``: why, and what doesn't agree), else the branch's step. A suggested
    version that no step from the version file reaches (a patch of what's released, once dev says the next X.Y.0) is an
    option of its own, its step "notes"."""
    rel = version_file()
    have = parse(current(rel)) if rel else None
    if not rel or not have:
        return []
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        text = fh.read()
    sug = suggestion()
    mine = "" if up_to_date(sug) else (sug["to"] or next_version(have))   # (the version's the next release already: no step's the one)
    reason = "; ".join(x for x in (f"the notes suggest a {sug['step']}: {sug['why']}" if sug["to"] else "", sug["warn"]) if x) if mine else ""
    out = []
    for to in STEPS:
        new = next_version(have, to)
        r = check_version(_set_version(text, new))
        out.append({"step": to, "to": new, "ok": r.ok, "why": "" if r.ok else r.line, "default": new == mine, "reason": reason if new == mine else ""})
    if mine and sug["to"] and not any(o["default"] for o in out):
        r = check_version(_set_version(text, sug["to"]))
        out.append({"step": "notes", "to": sug["to"], "ok": r.ok, "why": "" if r.ok else r.line, "default": True, "reason": reason})
    return out


def up_to_date(sug: dict | None = None) -> str:
    """Why the version file needs no bump, "" where it does: it says a version not released yet that the Version check
    takes (the release to make — bumped already, committed or not) and that the typed notes since the last release
    agree with (they suggest it, or nothing: none typed, or nothing released yet). Notes are counted from the last release, never from the bump, so
    a note written after the bump is held to the version the bump set."""
    rel = version_file()
    have = parse(current(rel)) if rel else None
    if not have or not check_version().ok:
        return ""
    sug = suggestion() if sug is None else sug
    want = parse(sug["to"]) if sug["to"] else None
    if want and want != have:   # (more than it, or less: a patch of what's released is enough, its own option)
        return ""
    cfg = _cfg()
    top, _ = released(rel, released_on(cfg), tags_only=one_branch(cfg))
    was = f"above {'.'.join(map(str, top))}" if top else "nothing released yet"
    said = f", as the notes suggest ({sug['why']})" if want else ""
    return f"{'.'.join(map(str, have))} is the next release ({was}){said}"


def release_files(cfg: policy.Config | None) -> list[str]:
    """The files that say the version: [config] version_file and each file [release] version_also names."""
    r = checks.levels("release")
    return [f for f in [version_file(cfg), *(r.items("version_also") if r else [])] if f]


def cycle_tags(cfg: policy.Config, version: str) -> list[str]:
    """That version's pre-release tags (alpha, beta, rc), newest first; none once it's released (its release tag made)."""
    if not version or (cfg.tag_pattern("release") and (_git("tag", "-l", tag_named(cfg, "release", version, 0)) or "").strip()):
        return []
    return [t for t in policy.tags_sorted(_repo()) if cfg.tag_phase(t)[0] in policy.PHASES and cfg.tag_phase(t)[1] == version]


def target(cfg: policy.Config) -> tuple[str, str]:
    """The version the next tag is of, and "" — or "" and why there's none. The version the files say, where it's one
    the Version check takes and either a pre-release of it is tagged already (its cycle: later notes don't move it) or the
    typed notes ask no more of it (a version chosen above what they suggest is kept); else where the notes suggest
    (bump's own step where they don't)."""
    rel = version_file(cfg)
    was = current(rel) if rel else ""
    have = parse(was)
    if not have:
        return "", f"no X.Y.Z version in {rel or '[config] version_file'}"
    sug = suggestion()
    if check_version().ok:
        want = parse(sug["to"]) if sug["to"] else None
        if cycle_tags(cfg, was) or not want or want <= have:
            return was, ""
        new = sug["to"]
    else:
        new = next_version(have, sug["to"])
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        r = check_version(_set_version(fh.read(), new))
    return (new, "") if r.ok else ("", f"{new} isn't a version to release: {r.line}")


def only_version_moved(path: str) -> bool:
    """Whether that file's uncommitted change is its version line alone (what a tag commits first; anything else in it
    is work to commit yourself)."""
    try:
        with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
            now = fh.read()
    except OSError:
        return False
    was = _git("show", f"HEAD:{path}")
    return was is not None and _set_version(now, version_of(was) or "") == was


def commits_needed(cfg: policy.Config, new: str) -> bool:
    """Whether tagging ``new`` makes a commit first: the version files don't say it yet, or say it uncommitted."""
    files = release_files(cfg)
    return current(version_file(cfg)) != new or bool((_git("status", "--porcelain", "--untracked-files=no", "--", *files) or "").strip())


def move_to(cfg: policy.Config, new: str, said: list[str]) -> None:
    """The version files moved to ``new`` (where they don't say it) and committed: "Version X.Y.Z" (a commit that only
    moves the version needs no change note). Local only: nothing is pushed."""
    if current(version_file(cfg)) != new:
        bump(new, said=said)
    files = release_files(cfg)
    got = subprocess.run(["git", "-C", ROOT, "commit", "-q", "-m", f"Version {new}", "--", *files], capture_output=True, text=True)
    memo.changed()   # (a commit made: what git said before is dropped)
    if got.returncode != 0:
        raise ValueError(got.stderr.strip() or got.stdout.strip() or f"'git commit' of {', '.join(files)} failed")


def next_up(cfg: policy.Config) -> str:
    """What the Version card says: the next release and how far it's got — nothing tagged yet (commits and notes since
    the last release; where the files don't say it yet, that tagging commits it first), or in a pre-release phase (its
    newest tag and the commits since; notes that now suggest more, said); "" where there's no version to release (the
    bump buttons say why)."""
    rel = version_file(cfg)
    was = current(rel) if rel else ""
    new, _why = target(cfg)
    if not new:
        return ""
    plural = lambda n, w: f"{n} {w}{'' if n == '1' else 's'}"   # noqa: E731
    count = lambda since: (_git("rev-list", "--count", f"{since}..HEAD" if since else "HEAD") or "0").strip()   # noqa: E731
    sug = suggestion()
    tagged = cycle_tags(cfg, new)
    if tagged:
        words = {"alpha": "alpha", "preview": "beta", "freeze": "release candidate"}[cfg.tag_phase(tagged[0])[0]]
        line = f"{new} is in {words}: {tagged[0]} is its newest tag, {plural(count(tagged[0]), 'commit')} since. Next: another, a later phase or the release, below."
        if sug["to"] and (parse(sug["to"]) or (0, 0, 0)) > (parse(new) or (0, 0, 0)):
            line += f" The notes now suggest {sug['to']} ({sug['why']}): bump to move to it, or tag {new} as it is."
        return line
    since = last_release_tag()
    n = count(since)
    if since and n == "0":
        return f"{since} is released. The next release is worked out from the change notes when you tag it ({new} so far)."
    line = f"Next release: {new}, {plural(n, 'commit')} since {since or 'the start'}" + (f"; the notes: {sug['why'].rsplit(' since ', 1)[0]}" if sug["why"] else "") + "."
    files = release_files(cfg)
    if was != new:
        line += f" The files say {was}: tagging moves them to {new} and commits that first."
    elif commits_needed(cfg, new):
        line += f" {' and '.join(files)} not committed: tagging commits {'them' if len(files) > 1 else 'it'} first."
    return line + " Tag it below when it's ready."


def check_tags() -> Result:
    """The Tags check: tagged properly. Each tag of the code's version (any phase: [tags]) and the newest release tag is
    on code whose version file says that tag's version; every file [release] version_also names says the version file's
    version; the newest release tag is on the release branch (where there's one of its own); and no tag that looks like a
    version doesn't follow [tags]. Older tags aren't looked at: what they're on was checked when they were the newest."""
    name, key = "Tags", "tags"
    cfg = _cfg()
    rel = version_file(cfg)
    if cfg is None or not rel:
        return Result(name, key, False, "callboard.toml doesn't say where the version is",
                      ['Name the file that says it: [config] version_file = "…" (a __version__ = "X.Y.Z" or version = "X.Y.Z" line).'])
    have = current(rel)
    wrong: list[str] = []
    r = checks.levels("release")
    for path in (r.items("version_also") if r else []):
        full = os.path.join(ROOT, path)
        try:
            with open(full, encoding="utf-8") as fh:
                theirs = version_of(fh.read())
        except OSError:
            wrong.append(f"{path} ([release] version_also) isn't there: take it out of version_also, or put it back.")
            continue
        if theirs != have:
            wrong.append(f"{path} says {theirs or 'no version'}, {rel} {have}: set it to {have} ('callboard tool release bump' moves both).")
    newest = last_release_tag()
    looked: list[str] = []
    for t in policy.tags_sorted(_repo()):
        phase, v = cfg.tag_phase(t)
        if not phase:
            if re.match(r"^v?\d+\.\d+", t):
                wrong.append(f"tag {t} looks like a version but isn't one of [tags]' ({', '.join(p for p in ('release', *policy.PHASES) if cfg.tag_pattern(p))}): "
                             f"'git tag -d {t}', then tag it as [tags] says.")
            continue
        if v != have and t != newest:
            continue
        looked.append(t)
        there = _git("show", f"{t}:{rel}")
        if there is None:   # (the version file wasn't there yet: it's been moved since, as a rename moves it — nothing to read)
            continue
        theirs = version_of(there)
        if theirs != v:
            wrong.append(f"tag {t} is on code whose {rel} says {theirs or 'no version'}, not {v}: "
                         f"'git tag -d {t}', then tag the commit that says {v} (and 'git push origin :refs/tags/{t}' if it was pushed).")
    on = released_on(cfg)
    if newest and not one_branch(cfg) and _git("rev-parse", "--verify", "--quiet", on) is not None:
        if _git("merge-base", "--is-ancestor", newest, on) is None:
            wrong.append(f"the release tag {newest} isn't on {on.split('/')[-1]}: a release is tagged on the release branch, once its pull request is merged.")
    if wrong:
        return Result(name, key, False, f"{len(wrong)} not right", wrong)
    if not looked:
        return Result(name, key, True, f"nothing tagged for {have} yet" + (f"; files in step at {have}" if r and r.items("version_also") else ""))
    return Result(name, key, True, f"{', '.join(looked[:4])}{'…' if len(looked) > 4 else ''}: each on code saying its version")


def check_change_notes() -> Result:
    """A change note written since the last release, and committed: a file under the notes folder added since the release
    tag — the notes are written as the work goes, and the release's notes are made of them. One written but not
    committed isn't met: a release is made of what's committed."""
    name, key = "Change notes", "change_notes"
    where, tag, added = notes_dir(), last_release_tag(), change_notes(committed=True)
    wrong = note_problems()
    if added and wrong:
        return Result(name, key, False, f"{len(wrong)} to put right in the notes since {tag or 'the start'}", wrong)
    if added:
        return Result(name, key, True, f"{len(added)} written since {tag or 'the start'}: " + ", ".join(sorted(os.path.basename(a) for a in added)[:5]))
    waiting = change_notes()
    if waiting:
        return Result(name, key, False, f"{len(waiting)} written since {tag or 'the start'}, none committed",
                      [f"Commit {', '.join(waiting[:5])}: a release is made of what's committed."])
    return Result(name, key, False, f"none written since {tag or 'the start'}",
                  [f"Write what changed, for the release notes, as a file under {where}/ (one per change: {where}/<name>.md)."])


def note_problems() -> list[str]:
    """What's wrong with the notes since the last release, a line each: a typed note's header, a feature or breaking
    note on a hotfix/ branch, and — from [release] notes_from on — an untyped note, and a commit carrying none."""
    out = []
    found = the_notes()
    hotfix = branch().startswith("hotfix/")
    start = notes_from()
    for n in found:
        out += [f"{n.path}: {p}" for p in n.problems]
        if hotfix and n.typed and (n.breaking or n.type == "feature"):
            out.append(f"{n.path}: {'a breaking change' if n.breaking else 'a feature'} on a hotfix branch: a hotfix is a fix (move it to dev)")
        if start and not n.typed:
            out.append(f"{n.path}: no header (+++ type = \"fix\" summary = \"…\" +++): notes are typed after {start[:12]}")
    if start:
        out += uncovered(start)
    return out


def uncovered(start: str) -> list[str]:
    """The commits since the last release and after ``start`` that carry no note: one changing files outside the notes
    folder that neither adds nor changes a note nor has a ``Change-Note:`` trailer. Merges, the next-version commits
    and those that only move the version are passed over."""
    tag, where = last_release_tag(), notes_dir().rstrip("/") + "/"
    got = _git("log", "--no-merges", "--format=%x1e%h%x1f%s%x1f%(trailers:key=Change-Note,valueonly,separator=%x2c)",
               "--name-only", "HEAD", "--not", start, *([tag] if tag else []))
    if got is None:
        return [f"[release] notes_from = {start!r} isn't a commit here: name the commit typed notes start from"]
    cfg = _cfg()
    r = checks.levels("release")
    versions = {version_file(cfg), *(r.items("version_also") if r else [])}
    out = []
    for rec in got.split("\x1e"):
        if not rec.strip():
            continue
        head, _, rest = rec.partition("\n")
        sha, subject, trailer = (head.split("\x1f") + ["", "", ""])[:3]
        files = [ln.strip() for ln in rest.splitlines() if ln.strip()]
        if trailer.strip() or any(f.startswith(where) and f.endswith(".md") for f in files):
            continue
        if not files or subject.startswith("Next version:") or set(files) <= versions or all(f.startswith(where) for f in files):
            continue
        out.append(f"commit {sha} ({subject[:60]}) carries no change note: write one ('callboard tool release notes add fix \"…\"'), "
                   "or say it needs none with a 'Change-Note: none' trailer")
    return out


def check_manual() -> Result:
    """Every manual release item ticked (callboard.toml's [release] manual_items; the ticks per version, in the notes folder)."""
    name, key = "Manual items", "manual"
    r = checks.levels("release")
    items = r.items("manual_items") if r else []
    if not items:
        return Result(name, key, True, "none to do (callboard.toml's [release] manual_items)")
    version = current(version_file()) if version_file() else ""
    ticked = notes.manual_state(_repo(), notes_dir(), version)
    left = [i for i in items if not ticked.get(i)]
    if not left:
        return Result(name, key, True, f"all {len(items)} ticked for {version}")
    return Result(name, key, False, f"{len(left)} of {len(items)} to do for {version}",
                  [*left, "Tick each one on the callboard UI's Gates page once it's done (or 'callboard tool release tick <item>')."])


def the_checks(rules: policy.Rules | None) -> list[tuple[str, str, Callable[[], Result]]]:
    """Every check there is here, in order, as (name, the rule that holds it, the check): the version, the tags, the other
    integrations' the project has, its own, the change notes, the manual items."""
    out: list[tuple[str, str, Callable[[], Result]]] = [("Version", "version", check_version), ("Tags", "tags", check_tags)]
    for kind, (key, name) in OTHERS.items():
        c = check_other(kind)
        if c is not None:
            out.append((name, key, c))
    out += [(name, "own", check_own(name, cmd)) for name, cmd in own_checks(rules)]
    return [*out, ("Change notes", "change_notes", check_change_notes), ("Manual items", "manual", check_manual)]


def summary(results: list[Result]) -> str:
    """The block's line on callboard's board: the ones that aren't met, else that all are."""
    failed = [r for r in results if not r.ok]
    if not failed:
        return f"all {len(results)} passed: " + "; ".join(f"{r.name.lower()} {r.line}" for r in results)
    return "; ".join(f"{r.name}: {r.line}" for r in failed)


def main(argv: list[str] | None = None) -> int:
    """``callboard tool release``: the release checks, or one of its commands."""
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:2] == ["notes", "add"]:
        return write_note(args[2:])
    if args[:1] == ["notes"]:
        sys.stdout.write(release_notes())
        return 0
    if args[:1] == ["message"]:
        return commit_message(args[1:])
    if args[:1] == ["bump"]:
        rest = [a for a in args[1:] if a != "--force"]
        if len(rest) > 1:
            print("usage: callboard tool release bump [patch|minor|major|X.Y.Z] [--force]", file=sys.stderr)
            return 2
        said: list[str] = []
        try:
            new = bump(rest[0] if rest else "", force="--force" in args, said=said)
        except (OSError, ValueError) as e:
            print(e)
            return 1
        print(new)   # (the one line on stdout: what a workflow takes as the new version)
        for line in said:
            print(f"  {line}", file=sys.stderr)
        return 0
    if args[:1] and args[0] in ("alpha", "start", "candidate", "final", "hotfix", "tick"):
        try:
            return step(args[0], args[1:])
        except policy.ConfigError as e:
            print(f"callboard.toml: {e}")
            return 2
    board = "--callboard" in args   # (callboard's Release block, every run: readiness between releases, the check on one)
    rules = checks.levels("release")
    level = lambda key: rules.level(key) if rules else "fail"   # noqa: E731
    listed = the_checks(rules)
    skipped = sorted({key for _, key, _ in listed if rules and rules.skipped(key)})
    results: list[Result] = []
    todo = [(name, key, check) for name, key, check in listed if level(key) != "off"]
    for name, key, check in todo:
        # (its block's bar at once, each requirement counted as it's looked at: some run a build or the tests)
        checks.getting_ready("release", f"checking: {name.lower()}", len(results), len(todo))
        try:
            results.append(check())
        except Exception as e:  # noqa: BLE001 — (a check that breaks is a check that isn't met, said as such)
            results.append(Result(name, key, False, f"couldn't be checked: {e}"))
    for r in results:
        print(f"{'✔' if r.ok else '✘'} {r.name}: {r.line}")
        for t in r.todo:
            print(f"    {t}")
    for k in skipped:
        print(f"  ({k} is skipped in diff mode: it holds for the whole codebase)")
    strict = any(level(r.key) == "fail" for r in results)
    ready = sum(1 for r in results if r.ok)
    togo = ", ".join(r.name.lower() for r in results if not r.ok)
    page = {"kind": "release", "strict": strict, "ready": ready, "total": len(results), "skipped": skipped,
            "checks": [{"name": r.name, "ok": r.ok, "line": r.line, "todo": list(r.todo), "level": level(r.key)} for r in results]}
    if strict or not board:
        facts = [summary(results)]
    else:
        facts = [f"to go: {togo}" if togo else "ready to release"]   # (how many are ready: the bar's count, not said again)
    # each requirement its own check, so the bar counts them: met, or missed at its level (the shared checks code)
    # (the other gates' lights: a requirement this gate holds off that another holds, looked at too where it's quick — one
    # that runs no command — and never shown here nor part of this gate's result; one that's slow isn't, so that gate's isn't known)
    others: list[Result] = []
    gates = policy.other_gates(rules) if rules else []
    for name, key, check in listed:
        if level(key) == "off" and key in QUICK and any(g.level(key) != "off" for g in gates):
            try:
                others.append(check())
            except Exception as e:  # noqa: BLE001 — (as above: one that breaks isn't met)
                others.append(Result(name, key, False, f"couldn't be checked: {e}"))
    looked = {r.key for r in [*results, *others]}

    def judge(g: policy.Rules) -> int:   # (how another gate holds these requirements: each not met at its level there)
        unknown = sorted({key for _, key, _ in listed if g.level(key) != "off" and key not in looked})
        if unknown:
            raise ValueError(f"not checked on this run: {', '.join(unknown)}")
        return policy.exit_code([g.level(r.key) for r in [*results, *others] if not r.ok and g.level(r.key) != "off"])
    return checks.run([Check(r.name, unit(r, level(r.key))) for r in results], bar="release", rules=rules, more=page, met="requirements met", facts=facts,
                      notes={"info": "in progress", "fail": "not ready", "warn": "to go"}, judge=judge)


QUICK = ("version", "tags", "change_notes", "manual")


def _option(args: list[str], name: str) -> str | None:
    """An option's value (``--name=value`` or ``--name value``), None where it isn't given."""
    for i, a in enumerate(args):
        if a.startswith(f"--{name}="):
            return a.split("=", 1)[1]
        if a == f"--{name}" and i + 1 < len(args):
            return args[i + 1]
    return None


def _plain(args: list[str], *named: str) -> list[str]:
    """The arguments that aren't those options nor their values."""
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
            continue
        if a in tuple(f"--{n}" for n in named):
            skip = True
            continue
        if not any(a.startswith(f"--{n}=") for n in named):
            out.append(a)
    return out


def write_note(args: list[str]) -> int:
    """``notes add <type> "<summary>" [--area=…] [--breaking=…]``: a change note written; its path said."""
    rest = _plain(args, "area", "breaking")
    if len(rest) != 2:
        print(f'usage: callboard tool release notes add <{"|".join(notes.TYPES)}> "<summary>" [--area=<area>] [--breaking=<what a user must do>]', file=sys.stderr)
        return 2
    area = _option(args, "area") or ""
    if area and areas() and area not in areas():
        print(f"{area!r} isn't one of [release] areas ({', '.join(areas())})")
        return 1
    try:
        path = notes.write(_repo(), notes_dir(), rest[0], rest[1], area=area, breaking=_option(args, "breaking") or "")
    except (OSError, ValueError) as e:
        print(e)
        return 1
    print(f"wrote {path}: commit it with the work ('callboard tool release message' makes the commit's message)")
    return 0


def commit_message(args: list[str]) -> int:
    """``message``: the commit message made of the notes not committed yet (the staged ones where any are). With
    ``--hook=<file>`` (a commit-msg hook's: the notes staged alone), the message file filled in where it says nothing or
    "." and otherwise given the Change-Note trailers it hasn't; a commit with no note is said (where [release] notes_from
    holds commits to notes), never stopped."""
    hook = _option(args, "hook")
    repo, where = _repo(), notes_dir()
    staged = notes.uncommitted(repo, where, staged=True)
    found = notes.read(repo, staged if (staged or hook) else notes.uncommitted(repo, where), areas())
    made = notes.message(found)
    if hook is None:
        if not made:
            print(f"no change note waiting to be committed: write one ('callboard tool release notes add fix \"…\"') under {where}/")
            return 1
        sys.stdout.write(made)
        return 0
    try:
        with open(hook, encoding="utf-8") as fh:
            had = fh.read()
    except OSError as e:
        print(f"callboard: can't read the commit message ({e.strerror})", file=sys.stderr)
        return 0
    typed = "\n".join(ln for ln in had.split("\n") if not ln.startswith("#")).strip()
    if not made:
        if typed and notes_from() and not re.search(r"^Change-Note:", typed, re.M):   # (said where the project holds commits to notes)
            print(f"callboard: this commit carries no change note ({where}/): 'callboard tool release notes add' writes one", file=sys.stderr)
        return 0
    if typed in ("", "."):
        new = made
    else:
        trailers = [f"Change-Note: {n.path}" for n in found if f"Change-Note: {n.path}" not in typed]
        if not trailers:
            return 0
        last = typed.split("\n\n")[-1]
        own = "\n\n" in typed and all(re.match(r"[A-Za-z-]+: ", ln) for ln in last.split("\n") if ln)   # (a block of trailers already: one more line)
        new = typed + ("\n" if own else "\n\n") + "\n".join(trailers) + "\n"
    with open(hook, "w", encoding="utf-8") as fh:
        fh.write(new)
    return 0   # (the requirements that run no command: looked at for another gate's light alone)


def unit(r: Result, level: str) -> Callable[[], Outcome]:
    """A requirement as the shared checks code runs it: met (nothing found), or its line a finding held at its level."""
    found = [] if r.ok else [Finding("Release", "", 0, 0, "error" if level == "fail" else "warning", f"{r.name}: {r.line}", r.key, level=level)]
    return lambda: Outcome(r.name, "", found)


# ---------------------------------------------------------------- the release's steps
def tag_named(cfg: policy.Config, phase: str, version: str, n: int) -> str:
    """The tag for a release phase of ``version`` (its ``n``th), from callboard.toml's [tags]."""
    pat = cfg.table("tags").get(phase)
    if not isinstance(pat, str) or not pat:
        raise policy.ConfigError(f"[tags] has no {phase} pattern")
    return pat.replace("{version}", version).replace("{n}", str(n))


def next_tag(cfg: policy.Config, phase: str, version: str) -> str:
    """The next tag of that phase for the version: the number after the highest tagged (1 when none)."""
    pat = cfg.tag_pattern(phase)
    highest = 0
    for t in policy.tags_sorted(_repo()):
        m = re.match(pat, t)
        if m and m.group("version") == version:
            highest = max(highest, int(m.group("n")))
    return tag_named(cfg, phase, version, highest + 1)


STEP_PHASES = {"alpha": "alpha", "start": "preview", "candidate": "freeze", "final": "release"}   # (the release's tagging steps: the phase of tag each makes)
PHASE_WORDS = {"alpha": "alpha", "preview": "preview", "freeze": "release candidate", "release": "release"}


def merged_release(cfg: policy.Config, phase: str) -> bool:
    """Whether that tag is the release made on a release branch of its own: of the version it says, merged in."""
    return phase == "release" and not one_branch(cfg)


def tag_version(cfg: policy.Config, phase: str) -> str:
    """The version a tag of that phase is of: the next release (target); the release on a release branch of its own,
    the version it says (merged in from the development branch, which says the next one from then on)."""
    return current(version_file(cfg)) if merged_release(cfg, phase) else target(cfg)[0]


def tag_blocker(cfg: policy.Config, phase: str) -> str:
    """Why the code can't be tagged that phase now, "" where it can: a version to release (target), a pre-release only of
    a new X.Y.0, [tags] with a pattern for it, nothing uncommitted but the version files (the tag is the code as it is;
    those it commits first), and the release itself on the release branch (once its pull request is merged) where the
    work lands on a branch of its own, saying the version already (no version commit made on it)."""
    if merged_release(cfg, phase):
        main, have = cfg.release_branch() or "main", current(version_file(cfg))
        if branch() != main:
            return f"a release is tagged on {main}, once its pull request is merged: check out {main} to tag it"
        if not parse(have):
            return f"{main} says {have or 'no version'}: a release is an X.Y.Z"
        if not cfg.tag_pattern(phase):
            return f"[tags] has no {phase} tag in callboard.toml: a {phase} tag can't be made"
        if (_git("tag", "-l", tag_named(cfg, phase, have, 0)) or "").strip():
            return f"{have} is released already ({tag_named(cfg, phase, have, 0)})"
        if (dirty := [ln[3:] for ln in (_git("status", "--porcelain", "--untracked-files=no") or "").splitlines() if ln.strip()]):
            return f"uncommitted changes ({', '.join(dirty[:5])}): commit them first, so the release tag is the code as it is"
        return ""
    new, why = target(cfg)
    if not new:
        return why
    if phase != "release" and (parse(new) or (0, 0, 1))[2] != 0:
        return f"the next release is {new}, a patch: a patch is released as it is, with no alpha, beta or rc"
    if not cfg.tag_pattern(phase):
        return f"[tags] has no {phase} tag in callboard.toml: a {phase} tag can't be made"
    files = release_files(cfg)
    if (dirty := [ln[3:] for ln in (_git("status", "--porcelain", "--untracked-files=no") or "").splitlines() if ln.strip() and not (ln[3:].strip() in files and only_version_moved(ln[3:].strip()))]):
        return f"uncommitted changes ({', '.join(dirty[:5])}): commit them first, so the {phase} tag is the code as it is"
    return ""


def tag_options(cfg: policy.Config) -> list[dict]:
    """What the Gates page offers to tag the code: each phase [tags] has a pattern for (alpha, preview, freeze, release),
    in the order a version goes through them, with its step, the tag it would make, the version it commits first
    (``commits``: "" where none) and why it can't be made now ("" where it can)."""
    out = []
    for step_, phase in STEP_PHASES.items():
        if not cfg.tag_pattern(phase):
            continue
        why = tag_blocker(cfg, phase)
        new = tag_version(cfg, phase)
        commit = new if new and not merged_release(cfg, phase) and commits_needed(cfg, new) else ""
        tag = "" if not parse(new) else tag_named(cfg, "release", new, 0) if phase == "release" else next_tag(cfg, phase, new)
        out.append({"step": step_, "phase": phase, "words": PHASE_WORDS[phase], "tag": tag, "commits": commit, "why": why})
    return out


def step(cmd: str, args: list[str]) -> int:
    """alpha: tag the code an alpha; start: a preview (a beta); candidate: a release candidate (the freeze); final: the
    release (each of the next release, its version files committed first where they don't say it); hotfix <name>: a branch off
    the release branch for a fix to what's released; tick <item>: a manual item done. The tag is made here, not pushed:
    the push is yours (it starts the release process on GitHub), and the command to run is printed."""
    cfg = policy.Config(policy.find_file())
    version = cfg.version()
    if cmd in STEP_PHASES:
        phase = STEP_PHASES[cmd]
        why = tag_blocker(cfg, phase)
        if why:
            print(why)
            return 1
        version = tag_version(cfg, phase)
        moved = not merged_release(cfg, phase) and commits_needed(cfg, version)
        if moved:
            said: list[str] = []
            try:
                move_to(cfg, version, said)
            except (OSError, ValueError) as e:
                print(e)
                return 1
            print(f"committed \"Version {version}\" ({'; '.join(said) or ', '.join(release_files(cfg))}): a local commit, not pushed.")
        tag = tag_named(cfg, "release", version, 0) if phase == "release" else next_tag(cfg, phase, version)
        msg = f"{version} {PHASE_WORDS[phase]}"
        body = release_notes().strip()
        got = subprocess.run(["git", "-C", ROOT, "tag", "-a", tag, "-m", msg + (f"\n\n{body}" if body else "")], capture_output=True, text=True)
        memo.changed()   # (a tag made: what git said of the tags before is dropped)
        if got.returncode != 0:
            print(got.stderr.strip() or f"git tag {tag} failed")
            return 1
        print(f"tagged {tag} ({msg})." if phase in ("alpha", "release") else
              f"tagged {tag} ({msg}): the code is in its {phase} phase from here — the release gate's rules hold{' (as warnings)' if phase == 'preview' else ''}.")
        ahead = (_git("rev-list", "--count", "@{u}..HEAD") or "").strip()
        if moved or ahead not in ("", "0"):
            print("To start it on GitHub: 'git push --follow-tags' (sends the branch's commits and the tag)")
        else:
            print(f"To start it on GitHub: 'git push origin {tag}'")
        return 0
    if cmd == "hotfix":
        if not args:
            print("usage: callboard tool release hotfix <name>", file=sys.stderr)
            return 2
        base = cfg.release_branch() or "main"
        name = f"hotfix/{args[0]}"
        got = subprocess.run(["git", "-C", ROOT, "checkout", "-b", name, f"origin/{base}" if _git("rev-parse", "--verify", f"origin/{base}") else base],
                             capture_output=True, text=True)
        memo.changed()   # (another branch checked out: what git said of this one is dropped)
        if got.returncode != 0:
            print(got.stderr.strip() or f"'git checkout -b {name}' failed")
            return 1
        print(f"on {name}, from {base}: fix, bump the patch version, then open a pull request into {base}; merging it is the release, and {base} merges back into dev.")
        return 0
    if cmd == "tick":
        if not args:
            print("usage: callboard tool release tick <item> [--undo]", file=sys.stderr)
            return 2
        print(notes.tick(_repo(), notes_dir(), version, args[0], "--undo" not in args))
        return 0
    return 2


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool release", options=("--callboard", "--undo", "--force", "--area=", "--breaking=", "--hook="),
                       commands=("notes", "message", "bump", "alpha", "start", "candidate", "final", "hotfix", "tick"))
    sys.exit(main() if _rc is None else _rc)
