"""My standard: the rules a person holds their own code to, in every project they work in, kept in their home folder
(never a project's), and laid over each project's rules add only, as callboard.local.toml is (callboard/policy.py's
``stricter``: more integrations, rules the project doesn't set, a project's rules made stricter; never one loosened).

    checkout()              the person's MyStandards repository: $CALLBOARD_MYSTANDARDS, else MyStandards beside the
                            callboard install (~/Code/MyStandards); "" where there's none. Its standard.toml is the
                            standard; its templates/ are shared code (callboard/templates.py, Shared Code's: not the
                            standard's)
    path()                  where it is: $CALLBOARD_STANDARD, else the checkout's standard.toml, else
                            ~/.config/callboard/standard.toml
    load()                  what it says ({} where there's none)
    mine(root, std)         whether that project is the person's own, and why: (True/False, "…")
    overlay(root, std)      what of it holds in that project, the tables laid over its rules (as the local file's
                            are): in one that isn't theirs, only what judges the changes; in their own, all of it
    shortfalls(data, tables)  where a project's settings fall short of those tables: (rules, integrations), a line each
    set_mine(root, v, std)  that project marked the person's own (True), not (False), or left to its remote (None)

The file:

    [standard]                   owners: the GitHub accounts and organizations whose repositories are the person's own
                                 ("drsassafras", "github.com/some-org"); a project counts as theirs when one of its git
                                 remotes is under one of them
    [standard.projects]          "<a project's folder>" = true or false: that one is (or isn't) theirs, whatever its
                                 remote says
    [everywhere.<…>]             what holds in every project: the same tables as callboard.local.toml's ([<id>.<gate>]
                                 rules, [<id>] settings, [integrations.<id>]); in a project that isn't theirs, only what
                                 judges the changes: each integration's stable gate (what a pull request into the
                                 stable branch changes), so nothing of the project's own code is held to it
    [mine.<…>]                   what holds only in their own projects, every gate as it says
    [others.<…>]                 what holds only in projects that aren't theirs: like [everywhere] there, only what
                                 judges the changes

Either way it's laid over the project's rules and its tools' settings, a bump (the settings cascade: the stricter of
each holds). In a project that isn't theirs, only what judges the changes: their own bar on what they change. In their
own, every gate's rules. What can't be laid over is checked for instead, in their own projects (``callboard tool
standard``, the My standard block on the board): an integration the standard asks for that the project hasn't got.

The My standard check is an integration like any other (the catalogue's My standard, id ``mystandard``): on the board
only where a file says so — callboard.toml ticks it, or the standard asks for it ([mine.integrations.mystandard]) — and
held to the rules a file gives it at each gate ([mystandard.<gate>]: ``short``, ``missing``). Nothing brings it, or a
rule of it, unasked. The code copied into projects and kept in step (the shared tests and libraries of MyStandards, the
theme kits) is another integration, Shared Code (callboard/shared.py), not the standard's.

Neither a gate (the pre-push hook, GitHub, ``callboard gate``) nor anyone else reads it: what a gate holds the code to is
what's committed, for everyone. It's the person's: to make one of its rules the project's, it's copied into callboard.toml.
"""

from __future__ import annotations

import copy
import os
import re
import subprocess
import sys
import tomllib

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import memo, policy  # noqa: E402 — the rules (callboard.toml), and how one is stricter than another; work done once a read

TREES = ("everywhere", "mine", "others")
OTHER_GATES = ("dev", "release")   # (the gates whose rules don't hold in a project that isn't theirs: Stable's alone does, what a pull request changes)

# The check (the My standard block, in their own projects): a rule set lower than the standard asks, and an integration
# it asks for that the project hasn't got, held as a file's [mystandard.<gate>] says (callboard.toml's, or the standard's
# own [mine.mystandard.<gate>], laid over as any integration's are); where none says, nothing is held.
SCHEMA = policy.Schema("mystandard", "My standard", {
    "short": policy.Setting("level", "a rule the project sets lower than your standard asks", label="A rule falls short of my standard"),
    "missing": policy.Setting("level", "an integration your standard asks for that the project hasn't got", label="An integration my standard asks for is missing"),
}, "Your own projects' settings, checked against your standard: the integrations it asks for are here.")
CHECK_ID = "mystandard"   # (the catalogue's entry: callboard/catalog.toml's [mystandard])


def checkout() -> str:
    """The person's MyStandards checkout: $CALLBOARD_MYSTANDARDS (empty: none), else MyStandards beside the callboard
    install; "" where there's none."""
    named = os.environ.get("CALLBOARD_MYSTANDARDS")
    if named is not None:
        return named if named and os.path.isdir(named) else ""
    from callboard import home
    beside = os.path.join(os.path.dirname(home.HOME), "MyStandards")
    return beside if os.path.isdir(beside) else ""


def path() -> str:
    """Where my standard is: $CALLBOARD_STANDARD, else the MyStandards checkout's standard.toml, else
    ~/.config/callboard/standard.toml."""
    named = os.environ.get("CALLBOARD_STANDARD", "")
    if named:
        return named
    if checkout():
        return os.path.join(checkout(), "standard.toml")
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "callboard", "standard.toml")


def load(where: str = "") -> dict:
    """The file as read ({} where there's none; a ConfigError of callboard/policy.py's where it can't be read)."""
    where = where or path()
    try:
        with open(where, "rb") as fh:
            got = tomllib.load(fh)
    except FileNotFoundError:
        return {}
    except (OSError, tomllib.TOMLDecodeError) as e:
        from callboard.policy import ConfigError
        raise ConfigError(f"{where}: {e}") from None
    return got if isinstance(got, dict) else {}


def owners(std: dict) -> list[str]:
    """[standard] owners, each as "<host>/<owner>" in lower case (a bare name is GitHub's)."""
    said = (std.get("standard") or {}).get("owners") or []
    out = []
    for owner in said if isinstance(said, list) else []:
        o = str(owner).strip().strip("/").lower()
        if o:
            out.append(o if "/" in o else "github.com/" + o)
    return out


@memo.kept
@memo.held
def remotes(root: str) -> list[str]:
    """The project's git remotes, each as "<host>/<owner>/<repository>" in lower case."""
    try:
        got = subprocess.run(["git", "remote", "-v"], cwd=root, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return []
    out: list[str] = []
    for line in got.stdout.splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        url = parts[1]
        m = re.match(r"^(?:[a-z+]+://)?(?:[^@/]+@)?([^/:]+)[:/]+(.+?)(?:\.git)?/?$", url)
        if m:
            where = (m.group(1).split(":")[0] + "/" + m.group(2)).lower()
            if where not in out:
                out.append(where)
    return out


def _key(root: str) -> str:
    return os.path.realpath(root)


def mine(root: str, std: dict) -> tuple[bool, str]:
    """Whether the project at ``root`` is held as the person's own, and why (said on its page): one they claim (their
    mark, or its remote: ``claimed``) that has a callboard.toml. Without one it carries no settings to check against
    the standard, so it's held as anyone's is: the standard on the lines they change."""
    ok, why = claimed(root, std)
    if ok and not os.path.isfile(os.path.join(root, policy.FILE)):
        return False, f"{why}, and it has no {policy.FILE} yet: until it has, your standard holds on the lines you change"
    return ok, why


def unset(root: str, std: dict) -> bool:
    """A project they claim that has no callboard.toml: the Integrations page offers to start one (Start Project Config)."""
    return claimed(root, std)[0] and not os.path.isfile(os.path.join(root, policy.FILE))


def claimed(root: str, std: dict) -> tuple[bool, str]:
    """Whether the project at ``root`` is one the person calls theirs (marked, or its remote under an owner), and why."""
    marked = ((std.get("standard") or {}).get("projects") or {})
    if isinstance(marked, dict) and _key(root) in marked:
        return bool(marked[_key(root)]), "you marked it " + ("yours" if marked[_key(root)] else "not yours")
    who = owners(std)
    if not who:   # (no owner to hold a remote up against: git isn't asked for them)
        return False, "no owners are set in your standard yet"
    got = remotes(root)
    for r in got:
        for o in who:
            if r.startswith(o + "/"):
                return True, "its remote is " + r
    return False, ("its remote is " + got[0] if got else "it has no git remote") + ", not under " + ", ".join(o.removeprefix("github.com/") for o in who)


def _spelled(tree: dict) -> dict:
    """A tree spelled out: each gate's table whole (what the gate before it hands on, with its own laid over), from an
    integration's first gate on — so what one gate holds can be taken alone (``_changes_only``)."""
    ints = got if isinstance(got := tree.get("integrations"), dict) else {}
    out = {}
    for k, v in tree.items():
        if k == "integrations" or not isinstance(v, dict):
            out[k] = copy.deepcopy(v)
            continue
        sch = policy._schema_of(ints.get(k))
        at = [g for g in policy.STAGES if isinstance(v.get(g), dict)]
        table = {n: copy.deepcopy(x) for n, x in v.items() if n not in policy.STAGES}
        acc = None
        for g in policy.STAGES[policy.STAGES.index(at[0]):] if at else ():
            acc = policy.handed_on(sch, acc or {}, got if isinstance(got := v.get(g), dict) else {})
            table[g] = acc
        out[k] = table
    return out



def _changes_only(tree: dict, gone: tuple[str, ...] = OTHER_GATES) -> dict:
    """A tree with only what judges the changes: each integration's tables without the gates that look at the whole code."""
    out = {}
    for k, v in tree.items():
        if k == "integrations" or not isinstance(v, dict):
            out[k] = copy.deepcopy(v)
            continue
        out[k] = {g: copy.deepcopy(t) for g, t in v.items() if g not in gone}
    return out


def overlay(root: str, std: dict) -> dict:
    """What of the standard holds in that project, as one set of tables to lay over its rules: in their own, [everywhere]
    with [mine] laid over it; in one that isn't, [everywhere] with [others] laid over it, only what judges the changes."""
    from callboard.policy import laid
    def tree(name: str) -> dict:
        got = std.get(name)
        return got if isinstance(got, dict) else {}
    # (as the standard says it, laid over the project's cascade as any layer is — in a project that isn't theirs, spelled
    # out whole first, so the Stable gate's can be taken alone)
    if mine(root, std)[0]:
        return laid(copy.deepcopy(tree("everywhere")), tree("mine"))
    return _changes_only(_spelled(laid(copy.deepcopy(tree("everywhere")), tree("others"))))


def text(std: dict) -> str:
    """The file as ``save`` writes it."""
    from callboard.policy import dumps
    parts = [dumps({k: v for k, v in std.items() if k not in TREES})] if any(k not in TREES for k in std) else []
    for tree in TREES:   # (each tree's tables as callboard.toml's are, under its name: [everywhere.coverage.stable])
        if isinstance(std.get(tree), dict) and std[tree]:
            parts.append(re.sub(r"^\[", "[" + tree + ".", dumps(std[tree]), flags=re.M))
    return "\n".join(parts)



def _said(value: object) -> str:
    """A rule's value as the check says it: a level as it is, a threshold's bars as "warn 98, fail 90"."""
    if isinstance(value, dict):
        return ", ".join(f"{k} {v}" for k, v in value.items())
    return str(value)


def shortfalls(data: dict, tables: dict) -> tuple[list[str], list[str]]:
    """Where the project's settings (``data``: callboard.toml with the local file laid over) fall short of the standard's
    ``tables`` (``overlay``): the rules it sets lower or not at all, and the integrations it hasn't got (or has off), a
    line each. What the project holds higher already meets it."""
    raised, _ = policy.stricter(data, tables)
    def table(d: dict) -> dict:
        got = d.get("integrations")
        return got if isinstance(got, dict) else {}
    have, asks = table(data), table(tables)
    missing = []
    for id_, spec in asks.items():
        title = spec.get("title") if isinstance(spec, dict) and spec.get("title") else id_
        if id_ not in have:
            missing.append(f"{title} ({id_}): your standard asks for it, and the project hasn't got it")
        elif isinstance(have[id_], dict) and have[id_].get("enabled", True) is False:
            missing.append(f"{title} ({id_}): your standard asks for it, and the project has it off")
    short: list[str] = []

    def walk(where: str, was: object, now: object) -> None:
        if isinstance(now, dict):
            for k, v in now.items():
                walk(f"{where}.{k}" if where else k, was.get(k) if isinstance(was, dict) else None, v)
        elif was != now:
            said = "doesn't set it" if was is None else f"says {_said(was)}"
            short.append(f"[{where.rsplit('.', 1)[0]}] {where.rsplit('.', 1)[-1]}: the project {said}, your standard asks {_said(now)}")
    for k, v in tables.items():
        if k in ("integrations", "tour", "ignored", "catalog") or k not in have or not isinstance(v, dict):
            continue   # (rules of an integration the project hasn't got: that it's missing is said)
        walk(k, data.get(k), {key: raised.get(k, {}).get(key) for key in v})
    return short, missing


def set_mine(root: str, value: bool | None, where: str = "") -> dict:
    """That project marked the person's own (True), not (False), or left to its remote (None): written to the file."""
    where = where or path()
    std = load(where)
    projects = std.setdefault("standard", {}).setdefault("projects", {})
    if value is None:
        projects.pop(_key(root), None)
    else:
        projects[_key(root)] = bool(value)
    save(std, where)
    return std


def save(std: dict, where: str = "") -> str:
    """The file written whole (comments not kept, as callboard.toml's save)."""
    where = where or path()
    os.makedirs(os.path.dirname(where), exist_ok=True)
    said = text(std)
    with open(where + ".tmp", "w", encoding="utf-8") as fh:
        fh.write(said)
    os.replace(where + ".tmp", where)
    return said


BAR = "mystandard"   # (its bar on the board: each integration my standard asks for, and how many the project has)
MET = "requirements of my standard"


def requirements(cfg, missing: list[str]) -> list[tuple[str, list[tuple[str, str]]]]:
    """What the My standard check counts, each a requirement of the common check code's (checks.run's ``met``): each
    integration my standard asks of the project — (its title and id, [(the line that says it's missing, "missing")]).
    Its rules and settings aren't counted: they hold through the cascade, laid over the project's, the stricter of each."""
    tables = getattr(cfg, "standard", None) or {}
    asks = tables.get("integrations")
    asks = asks if isinstance(asks, dict) else {}
    lines: dict[str, list[tuple[str, str]]] = {}
    for line in missing:   # ("Page checks (pages): your standard asks for it…")
        lines.setdefault(line.split(": ", 1)[0], []).append((line, "missing"))
    names = [f"{spec.get('title') if isinstance(spec, dict) and spec.get('title') else id_} ({id_})" for id_, spec in asks.items()]
    names += [n for n in lines if n not in names]   # (never one left uncounted)
    return [(n, lines.get(n, [])) for n in names]


def _asks(table: object) -> list[str]:
    """What my standard holds one tool to, a line each: its settings ("fresh_days 14"), then each gate's rules ("stable:
    failures fail, changed fail 90")."""
    if not isinstance(table, dict):
        return []
    def told(v: object) -> str:   # (as the file says it: true, not True)
        return str(v).lower() if isinstance(v, bool) else _said(v)
    lines = [", ".join(f"{k} {told(v)}" for k, v in table.items() if not isinstance(v, dict))]
    for gate, rules in table.items():
        if isinstance(rules, dict):
            said = ", ".join(f"{k} {told(v)}" for k, v in rules.items())
            lines.append(f"{gate}: {said or 'no rule of its own'}")
    return [line for line in lines if line]


def page(cfg, std: dict) -> dict:
    """The My standard block's page beyond its checks (checks.run's ``more``): where my standard is and whose projects it
    counts as mine, then each requirement it holds this project to — an integration it asks for (what it is, the rules
    it lays over it, where it holds, whether the project has it) — and the rest of its rules, laid over tools it
    doesn't ask for."""
    from callboard import catalog
    try:
        known = catalog.catalog()
    except (OSError, policy.ConfigError):
        known = {}
    asks = (cfg.standard or {}).get("integrations")
    asks = asks if isinstance(asks, dict) else {}
    own = ((std.get("mine") or {}).get("integrations") or {}) if isinstance(std.get("mine"), dict) else {}
    lacking = {line.split(": ", 1)[0]: line.split(": ", 1)[1] for line in cfg.missing}
    reqs = []
    for id_, asked in asks.items():
        spec = asked if isinstance(asked, dict) else {}
        title = str(spec.get("title") or id_)
        entry = known.get(catalog.match(known, spec, id_)) or {}
        why = lacking.get(f"{title} ({id_})", "")
        reqs.append({"type": "integration", "id": id_, "title": title, "about": str(spec.get("doc") or entry.get("about") or ""),
                     "where": "mine" if id_ in own else "everywhere", "asks": _asks(cfg.standard.get(id_)),
                     "state": ("off" if why.endswith("has it off") else "missing") if why else "here"})
    laid = [{"id": k, "title": str((known.get(k) or {}).get("title") or k), "asks": _asks(v)}
            for k, v in (cfg.standard or {}).items() if k not in ("integrations", "tour", "ignored", "catalog") and k not in asks and isinstance(v, dict)]
    return {"kind": "mystandard", "path": cfg.standard_path, "owners": owners(std), "why": mine(cfg.root, std)[1],
            "requirements": reqs, "laid": [x for x in laid if x["asks"]]}


def check() -> int:
    """``callboard tool standard``: in the person's own project, whether it has every integration their standard asks
    for (a line for each it hasn't, held as the [mystandard.<gate>] rules say); its rules and settings need no check,
    they hold through the cascade. Elsewhere, said and passed. Reported through the common code every check tool uses
    (callboard/checks.py's run): its bar counts the integrations asked for and how many are there, its result line and
    its exit code the same as every check's."""
    from callboard import checks
    from callboard.checks import Check, Finding, Outcome
    from callboard.progress import counted

    def unit(name: str, lines: list[tuple[str, str]], level: dict[str, str]) -> Check:
        """One requirement: what's wrong with it, each a finding held at its kind's level (a warning, as my standard holds it)."""
        got = [Finding("My standard", "", 0, 0, "warning", line, level=level[kind], rule=kind) for line, kind in lines]
        return Check(name, lambda: Outcome("My standard", "", got))

    found = policy.find_file()
    if not found:
        return checks.run([], bar=BAR, facts=["no callboard.toml here or above: nothing to check against your standard"])
    cfg = policy.Config(found)
    if not cfg.standard_path or not os.path.isfile(cfg.standard_path):
        return checks.run([], bar=BAR, facts=["you have no standard yet", cfg.standard_path or path()])
    if not cfg.is_mine:
        return checks.run([], bar=BAR, facts=["not your project: your standard is laid over what you change here, not checked"])
    rules = checks.levels(CHECK_ID)
    if not rules:   # (no file says how hard it's held: nothing is, never a rule of callboard's own)
        return checks.run([], bar=BAR, facts=["no file says how hard this check is held: give My standard a gate on the Project tab, or in your standard"])
    level = {"missing": rules.level("missing")}
    units = [unit(name, lines, level) for name, lines in requirements(cfg, cfg.missing)]
    if cfg.missing:
        facts = [counted(len(cfg.missing), "integration") + " missing", "add them in callboard.toml (the project's settings), where everyone gets them"]
    else:
        facts = [counted(len(units), "integration") + " your standard asks for " + ("is" if len(units) == 1 else "are") + " here",
                 "its rules and settings hold through the cascade"]
    return checks.run(units, bar=BAR, rules=rules, met=MET, facts=facts, notes=dict.fromkeys(policy.LEVELS, "short of my standard"),
                      more=page(cfg, load(cfg.standard_path)))


def main(args: list[str]) -> int:
    """``callboard tool standard [check]``: whether this project's settings meet my standard. (The code copied from
    MyStandards into projects is Shared Code's: ``callboard tool shared [check | sync]``.)"""
    if args and args != ["check"]:
        print("usage: callboard tool standard [check]")
        return 2
    try:
        return check()
    except policy.ConfigError as e:
        from callboard.progress import result
        print(result(str(e)))
        return policy.BROKEN


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool standard", options=(), commands=("check",))
    sys.exit(main(sys.argv[1:]) if _rc is None else _rc)
