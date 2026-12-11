#!/usr/bin/env python3
"""Other Software: a project that tells people how to do something in other software (a NAS's web UI, a media server's
settings, a dashboard) keeps those instructions in one table, each software with the versions its instructions were
checked against; this holds that table to the software's own releases, as one integration (the catalogue's Other
Software, id ``guides``), held to the rules callboard.toml gives it at each gate like any check.

    callboard tool guides [check]     each software's newest release against the newest version its instructions were
                                      checked on, and each dated one's last check against how long it may go
    callboard tool guides list        each software: its newest release, the newest checked, and how it stands
    callboard tool guides --fresh     asks each software's releases again, rather than using today's answers

The table is the project's own (a TOML file, [guides] table; not set: the one file named howto.toml), a table for each
software:

    [software.truenas]
    name = "TrueNAS"
    releases = "endoflife:truenas"        # where its releases are: Dependencies' words (github:<owner>/<repo>,
                                          # pypi:<name>, npm:<name>, endoflife:<product>, page:<url> /<pattern>/)
    notes = "https://…"                   # its release notes, said with a release to check
    verified = { "25.10" = "2026-12-10" } # each version its instructions were checked against, and the day
    major = 2                             # how many of its numbers name a release worth checking (1 where not set):
                                          # the rest are minor, presumed to keep the same steps

Only a new major release asks for a check: with ``major = 1`` (the default) a checked "2" covers 2.0, 2.2 and 2.9.1;
with ``major = 2`` (a project whose releases are 25.04, 25.10, …) a checked "25.10" covers 25.10.2, and 26.04 is new.

A software with no version numbers (a web dashboard) is ``dated = true``: a version is the month it was checked
("2026-12"), and it's checked again within ``dated_days`` (the file's own top-level key; 90 where it hasn't one).

Each software is a requirement:

* checked: its newest release is one a version in ``verified`` covers (the same major release), or
  older than the newest checked (a beta checked ahead of its release);
* ``unchecked``: a release newer than every version checked is out — said with its release notes, until its
  instructions are checked against it and it's added to ``verified``;
* ``due``: a dated one last checked longer ago than ``dated_days``;
* ``unknown``: the table says something that can't be read (a place to ask that isn't one, a version that isn't one).

Where a software's releases can't be asked (no network, the place gone), that software's check didn't run: the run
isn't clean (exit 2), and its last answer is kept. What's found is kept beside the table ([guides] releases; not set:
howto-releases.json there): {"checked": the day, "software": {id: {"latest", "seen"}}}, so the project's own tests can
hold the table to each newest release without the network. A day's answers are used again that day (--fresh asks again).

Reported through the common code every check tool uses (callboard/checks.py's run): a requirement for each software, its
bar counting the ones checked.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import tomllib
from typing import Literal

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import policy  # noqa: E402 — the rules (callboard.toml)

ID = "guides"   # (the catalogue's entry: callboard/catalog.toml's [guides])
NAME = "Other Software"
Kind = Literal["unchecked", "due", "unknown"]   # (what a software, or the table, can be found to be: a rule each)
KINDS: tuple[Kind, ...] = ("unchecked", "due", "unknown")
SCHEMA = policy.Schema("guides", NAME, {
    "table": policy.Setting("text", "the project's table of the other software it gives instructions for (TOML: a [software.<id>] each), from its root; not set: the one file named howto.toml"),
    "releases": policy.Setting("text", "where each software's newest release is kept, for the project's tests (JSON), from its root; not set: howto-releases.json beside the table"),
    "unchecked": policy.Setting("level", "a software has a release newer than every version its instructions were checked against", label="A new release isn't checked"),
    "due": policy.Setting("level", "a software without version numbers (a web dashboard) whose instructions were last checked longer ago than its table allows", label="A dashboard is due a check"),
    "unknown": policy.Setting("level", "the table says something that can't be read: a place to ask for releases that isn't one, a version or a day that isn't one", label="The table can't be read"),
}, "Instructions in other software held to that software's releases: each new release checked, each dashboard checked again in time.")
BAR = "guides"
MET = "software checked"
DATED_DAYS = 90
SKIPPED = (".git", ".venv", "venv", "node_modules", "__pycache__", "dist", "build")


def version_key(v: str) -> tuple[int, ...]:
    """A version's numbers to compare: "TrueNAS-SCALE-24.10.2" → (24, 10, 2), "v2.0.14" → (2, 0, 14), "2026-12" →
    (2026, 12), "11-25h2-w" → (11,); () where it has none. (As the project's own lookup should read them.)"""
    v = str(v or "")
    if re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", v):
        v = v.replace("-", ".")
    m = re.search(r"\d+(?:\.\d+)*", v)
    return tuple(int(x) for x in m.group(0).split(".")) if m else ()


def covers(checked: str, release: str, major: int = 1) -> bool:
    """Whether a version checked covers a release: the same major release, its first ``major`` numbers ("2.0" covers
    2.2.1 with major 1; "25.10" covers 25.10.2, not 25.04, with major 2). Minor releases are presumed to keep the steps."""
    ck, rk = version_key(checked), version_key(release)
    return bool(ck) and bool(rk) and ck[:major] == rk[:major]


def major_of(release: str, major: int = 1) -> str:
    """A release as the major release it belongs to ("2.2.0" → "2"; "25.10.2" → "25.10" with major 2), as the release spells it."""
    m = re.search(r"\d+(?:\.\d+)*", str(release or ""))
    return ".".join(m.group(0).split(".")[:major]) if m else release


def find_table(root: str, named: str = "") -> str:
    """The table's path: [guides] table, or the one howto.toml in the project ("" where there's none, or more than one)."""
    if named:
        return os.path.join(root, named)
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIPPED and not d.startswith(".")]
        found += [os.path.join(folder, f) for f in files if f == "howto.toml"]
    return found[0] if len(found) == 1 else ""


def read_table(path: str) -> tuple[dict[str, dict], int, list[str]]:
    """The table's software ({id: its table}), how many days a dated one may go, and what in it can't be read."""
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    software = data.get("software") or {}
    odd = []
    days = data.get("dated_days", DATED_DAYS)
    if not isinstance(days, int) or days < 1:
        odd.append(f"dated_days = {days!r}: a whole number of days")
        days = DATED_DAYS
    for k, s in software.items():
        if not isinstance(s, dict) or not s.get("name"):
            odd.append(f"[software.{k}] has no name")
            continue
        for v, day in (s.get("verified") or {}).items():
            if not version_key(v) or (s.get("dated") and not re.fullmatch(r"\d{4}-\d{2}", v)):
                odd.append(f"[software.{k}] verified: {v!r} isn't a version" + (" (a dated one's is a month: \"2026-12\")" if s.get("dated") else ""))
            try:
                dt.date.fromisoformat(str(day))
            except ValueError:
                odd.append(f"[software.{k}] verified: {v} = {day!r} isn't a day (YYYY-MM-DD)")
        if "major" in s and (not isinstance(s["major"], int) or isinstance(s["major"], bool) or not 1 <= s["major"] <= 4):
            odd.append(f"[software.{k}] major = {s['major']!r}: how many of its numbers name a major release (1 to 4)")
        if not s.get("dated"):
            try:
                _asker(str(s.get("releases") or ""))
            except ValueError as e:
                odd.append(f"[software.{k}] releases: {e}")
    return software, days, odd


def _asker(spec: str):
    """What asks for a software's newest release: Dependencies' own (callboard/upkeep.py's upstream), the same places."""
    from callboard import upkeep
    return upkeep.upstream(spec)


def releases_path(root: str, table: str, rules: policy.Rules | None) -> str:
    """Where the newest releases are kept: [guides] releases from the project's root, or howto-releases.json beside the table."""
    named = rules.text("releases").strip() if rules is not None else ""
    return os.path.join(root, named) if named else os.path.join(os.path.dirname(table), "howto-releases.json")


def load_releases(path: str) -> dict:
    """The newest releases kept last time ({} where there's no file, or it can't be read)."""
    try:
        with open(path, encoding="utf-8") as fh:
            got = json.load(fh)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def save_releases(path: str, saved: dict) -> None:
    """The newest releases kept for the project's tests: written only when something in it changed."""
    text = json.dumps(saved, indent=2, sort_keys=True) + "\n"
    try:
        with open(path, encoding="utf-8") as fh:
            if fh.read() == text:
                return
    except OSError:
        pass
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def look(software: dict[str, dict], saved: dict, fresh: bool, today: str) -> tuple[dict, dict[str, str]]:
    """Each versioned software's newest release, asked at once (today's answers again unless ``fresh``): the releases to
    keep, and for each that couldn't be asked, why (its last answer, where there is one, is kept)."""
    import concurrent.futures
    known = dict(saved.get("software") or {})
    asked_today = saved.get("checked") == today and not fresh
    failed: dict[str, str] = {}
    todo = {k: s for k, s in software.items() if not s.get("dated") and not (asked_today and k in known)}

    def ask(k: str) -> str:
        return str(_asker(str(software[k].get("releases") or ""))()).lstrip("v")

    if todo:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(todo))) as pool:
            futures = {k: pool.submit(ask, k) for k in todo}
            for k, f in futures.items():
                try:
                    latest = f.result(timeout=90)
                    prev = known.get(k) or {}
                    known[k] = {"latest": latest, "seen": prev.get("seen") if prev.get("latest") == latest and prev.get("seen") else today}
                except Exception as e:  # noqa: BLE001 — any failure to ask is the check not run, said with why
                    failed[k] = str(e) or type(e).__name__
    for k, s in software.items():
        if s.get("dated"):
            known[k] = {"latest": "", "seen": ""}
    known = {k: v for k, v in known.items() if k in software}
    # (a source that failed keeps its last answer, and the day stays the last one every source answered on, so the next
    # run asks it again; the answers that did come back are still kept)
    return {"checked": str(saved.get("checked") or "") if failed else today, "software": known}, failed


def state(k: str, s: dict, rel: dict, days: int, today: dt.date) -> tuple[Literal["checked", "unchecked", "due"], str]:
    """How a software stands: ("checked" | "unchecked" | "due", what's said)."""
    name, verified = s["name"], s.get("verified") or {}
    if s.get("dated"):
        last = max((dt.date.fromisoformat(str(d)) for d in verified.values()), default=None)
        if last is None:
            return "due", f"{name}: its instructions have never been checked (a dashboard: add the month checked to verified)"
        if (today - last).days > days:
            return "due", (f"{name}: its instructions were last checked on {last.isoformat()}, {(today - last).days} days ago (at most {days}): "
                           f"check each against {name} as it is now ({s.get('notes') or 'its changelog'}), then add {today.strftime('%Y-%m')} to verified")
        return "checked", f"{name}: checked {last.isoformat()}"
    latest = str((rel.get(k) or {}).get("latest") or "")
    newest = max(verified, key=version_key, default="")
    got = s.get("major")
    major = got if isinstance(got, int) and not isinstance(got, bool) and 1 <= got <= 4 else 1
    if latest and (any(covers(v, latest, major) for v in verified) or version_key(latest) < version_key(newest)):
        return "checked", f"{name} {latest}: checked"
    if latest:
        release = major_of(latest, major)
        return "unchecked", (f"{name} {release} is out ({latest}); its instructions were last checked against {newest or 'no version yet'}: check each against "
                             f"{release} ({s.get('notes') or 'its release notes'}), add a text where the steps changed, then add {release} to verified")
    return "checked", f"{name}: no release known yet"


def _settings() -> tuple[str, policy.Rules | None]:
    from callboard import checks
    found = policy.find_file()
    if not found:
        return "", None
    return os.path.dirname(os.path.realpath(found)), checks.levels(ID)


def check(fresh: bool = False, listing: bool = False) -> int:
    """``callboard tool guides``: each software a requirement, held to the rules the project's files give Other Software
    at the gate; outside a project, or with no table, said and passed."""
    from callboard import checks
    from callboard.checks import Check, Finding, Outcome
    from callboard.progress import counted, result

    root, rules = _settings()
    if rules is None and not listing:
        return checks.run([], bar=BAR, facts=["no callboard.toml here or above: no project to hold to other software's releases"])
    root = root or os.getcwd()
    table = find_table(root, rules.text("table").strip() if rules is not None else "")
    if not table or not os.path.isfile(table):
        if listing:
            print(result("no table of other software here ([guides] table, or a howto.toml)"))
            return 0
        return checks.run([], bar=BAR, facts=["no table of other software here ([guides] table names it, or a howto.toml)"])
    rel_table = os.path.relpath(table, root)
    software, days, odd = read_table(table)
    path = releases_path(root, table, rules)
    today = dt.date.today()
    saved, failed = look(software, load_releases(path), fresh, today.isoformat())
    save_releases(path, saved)
    rel = saved["software"]
    states = {k: state(k, s, rel, days, today) for k, s in software.items()}
    if listing:
        for k, s in software.items():
            newest = max((s.get("verified") or {}), key=version_key, default="—")
            latest = "(dated)" if s.get("dated") else (rel.get(k) or {}).get("latest") or "?"
            print(f"  {('not asked' if k in failed else states[k][0]):<10} {s['name']:<22} newest {latest:<14} checked {newest}")
        n = sum(1 for k, (st, _) in states.items() if st == "checked" and k not in failed)
        print(result(f"{n} of {counted(len(software), 'software', 'software')} checked", *(f"{len(failed)} not asked" for _ in [0] if failed)))
        return 0
    level: dict[Kind, str] = {k: rules.level(k) for k in KINDS} if rules is not None else dict.fromkeys(KINDS, "warn")

    def unit(k: str) -> Check:
        s = software[k]
        if k in failed:
            return Check(s["name"], lambda: Outcome(NAME, "", None, why=f"{s['name']}'s releases couldn't be asked ({failed[k]})"))
        st, said = states[k]
        got = [] if st == "checked" else [Finding(NAME, rel_table, 0, 0, "warning", said, code=k, level=level[st], rule=st)]
        return Check(s["name"], lambda: Outcome(NAME, "", got))

    units = [unit(k) for k in software]
    if odd:
        units.append(Check("the table", lambda: Outcome(NAME, "", [Finding(NAME, rel_table, 0, 0, "warning", o, code="table", level=level["unknown"], rule="unknown") for o in odd])))
    facts = [f"{sum(1 for k, (st, _) in states.items() if st == 'checked' and k not in failed)} of {counted(len(software), 'software', 'software')} checked ({rel_table})"]
    late = [software[k]["name"] for k, (st, _) in states.items() if st != "checked" and k not in failed]
    if late:
        facts.append("to check: " + ", ".join(late))
    if failed:
        facts.append("not asked: " + ", ".join(software[k]["name"] for k in failed))
    return checks.run(units, bar=BAR, rules=rules, met=MET, facts=facts, notes=dict.fromkeys(("fail", "warn", "info"), "software to check"))


def main(args: list[str]) -> int:
    """``callboard tool guides [check | list] [--fresh]``."""
    fresh = "--fresh" in args
    rest = [a for a in args if a != "--fresh"]
    if rest not in ([], ["check"], ["list"]):
        print("usage: callboard tool guides [check | list] [--fresh]")
        return 2
    try:
        return check(fresh=fresh, listing=rest == ["list"])
    except policy.ConfigError as e:
        from callboard.progress import result
        print(result(str(e)))
        return policy.BROKEN


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool guides", options=("--fresh",), commands=("check", "list"))
    sys.exit(main(sys.argv[1:]) if _rc is None else _rc)
