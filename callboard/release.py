#!/usr/bin/env python3
"""The release checks: what has to be true of the code before it's released (merged into the release branch and
tagged). callboard runs them in a block of their own; what each is held as — told (info) between releases, a failure
at release — is callboard.toml's [release] at the gate whose rules hold (callboard/policy.py), so a run between
releases can't fail on what only a release needs.

    callboard tool release              # each check, a line each; what to do for one that isn't met
    callboard tool release --callboard  # callboard's Release block: the same checks as an overall readiness — what's
                                        # still to go (how many are ready is its bar) — grey between releases, red
                                        # where the gate holds them as failures
    callboard tool release start        # tag the code a preview (callboard.toml's [tags]); push the tag to start it
    callboard tool release candidate    # tag a release candidate: the freeze, and the release pull request
    callboard tool release hotfix <name>    # a hotfix/<name> branch off the release branch
    callboard tool release tick <item>      # a manual release item done (the UI's Gates page does the same)
    callboard tool release notes        # the release notes: the change notes written since the last release, joined
    callboard tool release bump         # after a release: the version to the next X.Y.0

The checks:
* the version: the file [config] version_file names (a ``__version__ = "X.Y.Z"`` or ``version = "X.Y.Z"`` line, a JSON
  ``"version": "X.Y.Z"`` key, a script's ``NAME_VERSION="X.Y.Z"``: policy.VERSION_LINE) says a new X.Y.0 above what's
  released, or a fix to what's released (its next patch, X.Y.Z+1), and isn't tagged yet. What's released is the newest
  release tag and, where the work lands on a branch of its own, the release branch's version; with nothing released
  yet, any X.Y.0 is the first release;
* the translations, the coverage, the security audits, the looks: where the project has that integration (Translations,
  Coverage, Security Audit, Wardrobe), what it holds at the release gate is met — its own command, run as a release
  holds it; a project without one hasn't that check;
* the project's own ([release] own_checks: each "Name: command"): the command, run from the project's root, exits 0;
  its last line is what came of it, the lines before what to do;
* the change notes: one written and committed since the last release (a file under [release] notes_dir): a release is
  made of what's committed;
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
from dataclasses import dataclass, field

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import checks, memo, notes, policy  # noqa: E402 — the check tools' shared code, the notes and ticks, the rules (callboard.toml)
from callboard.checks import Check, Finding, Outcome  # noqa: E402
from callboard.schemas import RELEASE as SCHEMA  # noqa: E402, F401 — this kind's rules: what callboard.toml's [release] may say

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
    try:
        got = subprocess.run(["git", "-C", _repo(), *args], capture_output=True, text=True, timeout=20)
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
    return Result(name, key, True, f"{have}, {'a fix to what is released' if patch else 'a new release'} ({where})")


def _as_release() -> dict[str, str]:
    """The environment a command of the project's is run in here: this run's, held as a release holds it, and its
    words a reader's (not the board's feed)."""
    env = {k: v for k, v in os.environ.items() if k not in ("CALLBOARD_PROGRESS", "CALLBOARD_DETAIL")}
    ctx = policy.context()
    env.update(ctx.__class__(**{**ctx.__dict__, "rules": "release", "cap": "", "diff": False}).env())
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


def change_notes(committed: bool = False) -> list[str]:
    """The change notes written since the last release: the .md files added under the notes folder since the release tag
    (committed or not; ``committed``: those committed alone), in name order (callboard/notes.py: what the UI's Gates
    page lists)."""
    return notes.change_notes(_repo(), notes_dir(), last_release_tag(), committed=committed)


def release_notes() -> str:
    """The release notes: each change note's text, in name order, joined with a blank line."""
    parts = []
    for rel in change_notes():
        try:
            with open(os.path.join(_repo(), rel), encoding="utf-8") as fh:
                parts.append(fh.read().strip())
        except OSError:
            continue
    return "\n\n".join(p for p in parts if p) + ("\n" if parts else "")


def bump() -> str:
    """The version to the next minor (X.Y+1.0) after a release, in [config] version_file and each file [release]
    version_also names (a script that says its release itself). Returns the new version."""
    rel = version_file()
    if not rel:
        raise ValueError('callboard.toml doesn\'t say where the version is ([config] version_file = "…")')
    have = parse(current(rel))
    if not have:
        raise ValueError(f"no X.Y.Z version in {rel}")
    new = f"{have[0]}.{have[1] + 1}.0"
    r = checks.levels("release")
    for path in [rel, *(r.items("version_also") if r else [])]:
        full = os.path.join(ROOT, path)
        if not os.path.isfile(full):
            continue
        with open(full, encoding="utf-8") as fh:
            text = fh.read()
        text = re.sub(VERSION, lambda m: f"{m.group(1)}{new}{m.group(3)}", text, count=1, flags=re.M)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(text)
    return new


def check_change_notes() -> Result:
    """A change note written since the last release, and committed: a file under the notes folder added since the release
    tag — the notes are written as the work goes, and the release's notes are made of them. One written but not
    committed isn't met: a release is made of what's committed."""
    name, key = "Change notes", "change_notes"
    where, tag, added = notes_dir(), last_release_tag(), change_notes(committed=True)
    if added:
        return Result(name, key, True, f"{len(added)} written since {tag or 'the start'}: " + ", ".join(sorted(os.path.basename(a) for a in added)[:5]))
    waiting = change_notes()
    if waiting:
        return Result(name, key, False, f"{len(waiting)} written since {tag or 'the start'}, none committed",
                      [f"Commit {', '.join(waiting[:5])}: a release is made of what's committed."])
    return Result(name, key, False, f"none written since {tag or 'the start'}",
                  [f"Write what changed, for the release notes, as a file under {where}/ (one per change: {where}/<name>.md)."])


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
    """Every check there is here, in order, as (name, the rule that holds it, the check): the version, the other
    integrations' the project has, its own, the change notes, the manual items."""
    out: list[tuple[str, str, Callable[[], Result]]] = [("Version", "version", check_version)]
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
    if args[:1] == ["notes"]:
        sys.stdout.write(release_notes())
        return 0
    if args[:1] == ["bump"]:
        try:
            print(bump())
        except (OSError, ValueError) as e:
            print(e)
            return 1
        return 0
    if args[:1] and args[0] in ("start", "candidate", "hotfix", "tick"):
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


QUICK = ("version", "change_notes", "manual")   # (the requirements that run no command: looked at for another gate's light alone)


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


def step(cmd: str, args: list[str]) -> int:
    """start: tag the code a preview (a beta); candidate: a release candidate (the freeze); hotfix <name>: a branch off
    the release branch for a fix to what's released; tick <item>: a manual item done. The tag is made here, not pushed:
    the push is yours (it starts the release process on GitHub), and the command to run is printed."""
    cfg = policy.Config(policy.find_file())
    rel = version_file(cfg)
    version = cfg.version()
    if cmd in ("start", "candidate"):
        v = parse(version)
        if not v or v[2] != 0:
            print(f"the version is {version!r}: a release is a new X.Y.0 (set it in {rel or '[config] version_file'} first)")
            return 1
        phase = "preview" if cmd == "start" else "freeze"
        if not cfg.tag_pattern(phase):
            print(f"[tags] has no {phase} tag in callboard.toml: a {phase} tag can't be made")
            return 1
        if (dirty := [ln[3:] for ln in (_git("status", "--porcelain", "--untracked-files=no") or "").splitlines() if ln.strip()]):
            print(f"uncommitted changes ({', '.join(dirty[:5])}): commit them first, so the {phase} tag is the code as it is")
            return 1
        if (ahead := (_git("rev-list", "--count", "@{u}..HEAD") or "0").strip()) != "0":
            print(f"{ahead} commit{'s' if ahead != '1' else ''} not pushed: push the branch first ('git push'), so the {phase} tag is on what's there")
            return 1
        tag = next_tag(cfg, phase, version)
        msg = f"{version} {'preview' if phase == 'preview' else 'release candidate'}"
        got = subprocess.run(["git", "-C", ROOT, "tag", "-a", tag, "-m", msg], capture_output=True, text=True)
        memo.changed()   # (a tag made: what git said of the tags before is dropped)
        if got.returncode != 0:
            print(got.stderr.strip() or f"git tag {tag} failed")
            return 1
        print(f"tagged {tag} ({msg}): the code is in its {phase} phase from here — the release gate's rules hold{' (as warnings)' if phase == 'preview' else ''}.")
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
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool release", options=("--callboard", "--undo"), commands=("notes", "bump", "start", "candidate", "hotfix", "tick"))
    sys.exit(main() if _rc is None else _rc)
