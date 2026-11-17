"""My standard: the rules a person holds their own code to, in every project they work in, kept in their home folder
(never a project's), and laid over each project's rules add only, as callboard.local.toml is (callboard/policy.py's
``stricter``: more integrations, rules the project doesn't set, a project's rules made stricter; never one loosened).

    checkout()              the person's MyStandards repository: $CALLBOARD_MYSTANDARDS, else MyStandards beside the
                            callboard install (~/Code/MyStandards); "" where there's none. Its standard.toml is the
                            standard, its templates/ the test templates (callboard/templates.py)
    path()                  where it is: $CALLBOARD_STANDARD, else the checkout's standard.toml, else
                            ~/.config/callboard/standard.toml
    load()                  what it says ({} where there's none)
    mine(root, std)         whether that project is the person's own, and why: (True/False, "…")
    overlay(root, std)      what of it holds in that project: in one that isn't theirs, the tables laid over its rules
                            (as the local file's are); in their own, what the project's settings are checked against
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
                                 judges the changes: each integration's merge gate (what a pull request changes), so
                                 nothing of the project's own code is held to it
    [mine.<…>]                   what holds only in their own projects, every gate as it says
    [others.<…>]                 what holds only in projects that aren't theirs: like [everywhere] there, only what
                                 judges the changes

How it holds depends on whose project it is. In one that isn't theirs it's laid over the project's rules, a bump: their
own bar on what they change. In their own it changes nothing: their projects carry their own settings, so it's a check
that those settings meet it (``callboard tool standard``, the My standard block on the board: a rule the project sets
lower than the standard, or an integration it hasn't got, is a warning until callboard.toml says as much).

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
from callboard import policy  # noqa: E402 — the rules (callboard.toml), and how one is stricter than another

TREES = ("everywhere", "mine", "others")
JUDGES_CHANGES = ("merge",)   # (the gates whose rules hold in a project that isn't theirs: what a pull request changes)
OTHER_GATES = ("push", "release")

# The check (the My standard block, in their own projects): a rule set lower than the standard asks, and an integration
# it asks for that the project hasn't got, held as callboard.toml's [mystandard.push] says (``CHECK_RULES`` where not).
SCHEMA = policy.Schema("mystandard", "My standard", {
    "short": policy.Setting("level", "a rule the project sets lower than your standard asks", label="A rule falls short of my standard"),
    "missing": policy.Setting("level", "an integration your standard asks for that the project hasn't got", label="An integration my standard asks for is missing"),
    "unset": policy.Setting("level", "a project of yours with no callboard.toml: it has no settings of its own to hold to your standard", label="A project of mine has no callboard.toml"),
}, "Your own projects' settings, checked against your standard: they carry it themselves.")
UNSET = ("this project is yours and has no callboard.toml: your standard holds only on the lines you change until it has one "
         "(the Integrations page: Start Project Config)")
CHECK_ID = "mystandard"
CHECK = {"title": "My standard", "kind": "mystandard", "cmd": "callboard tool standard"}
CHECK_RULES = {"push": {"short": "warn", "missing": "warn", "unset": "fail"}}   # (a warning: it says, it never changes how anything runs)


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
    for o in said if isinstance(said, list) else []:
        o = str(o).strip().strip("/").lower()
        if o:
            out.append(o if "/" in o else "github.com/" + o)
    return out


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
    the standard, so it's held as anyone's is: the standard on the lines they change (and the check says it's missing)."""
    ok, why = claimed(root, std)
    if ok and not os.path.isfile(os.path.join(root, policy.FILE)):
        return False, f"{why}, and it has no {policy.FILE} yet: until it has, your standard holds on the lines you change"
    return ok, why


def unset(root: str, std: dict) -> bool:
    """A project they claim that has no callboard.toml: what the My standard check says is missing."""
    return claimed(root, std)[0] and not os.path.isfile(os.path.join(root, policy.FILE))


def claimed(root: str, std: dict) -> tuple[bool, str]:
    """Whether the project at ``root`` is one the person calls theirs (marked, or its remote under an owner), and why."""
    marked = ((std.get("standard") or {}).get("projects") or {})
    if isinstance(marked, dict) and _key(root) in marked:
        return bool(marked[_key(root)]), "you marked it " + ("yours" if marked[_key(root)] else "not yours")
    who = owners(std)
    for r in remotes(root):
        for o in who:
            if r.startswith(o + "/"):
                return True, "its remote is " + r
    if not who:
        return False, "no owners are set in your standard yet"
    got = remotes(root)
    return False, ("its remote is " + got[0] if got else "it has no git remote") + ", not under " + ", ".join(o.removeprefix("github.com/") for o in who)


def _changes_only(tree: dict) -> dict:
    """A tree with only what judges the changes: each integration's tables without the gates that look at the whole code."""
    out = {}
    for k, v in tree.items():
        if k == "integrations" or not isinstance(v, dict):
            out[k] = copy.deepcopy(v)
            continue
        out[k] = {g: copy.deepcopy(t) for g, t in v.items() if g not in OTHER_GATES}
    return out


def overlay(root: str, std: dict) -> dict:
    """What of the standard holds in that project, as one set of tables to lay over its rules: in their own, [everywhere]
    with [mine] laid over it; in one that isn't, [everywhere] with [others] laid over it, only what judges the changes."""
    from callboard.policy import laid
    def tree(name: str) -> dict:
        got = std.get(name)
        return got if isinstance(got, dict) else {}
    if mine(root, std)[0]:
        return laid(copy.deepcopy(tree("everywhere")), tree("mine"))
    return _changes_only(laid(copy.deepcopy(tree("everywhere")), tree("others")))


def check_rules(std: dict) -> None:
    """How hard the My standard check is held, as the standard says it ([mine.mystandard.<gate>], [everywhere…]): its own
    two rules, each a level, at callboard's gates. ConfigError where it says anything else."""
    for tree in TREES:
        said = (std.get(tree) or {}).get(CHECK_ID) if isinstance(std.get(tree), dict) else None
        if said is None:
            continue
        if tree == "others":
            raise policy.ConfigError(f"[others.{CHECK_ID}]: the My standard check is only in your own projects")
        if not isinstance(said, dict):
            raise policy.ConfigError(f"[{tree}.{CHECK_ID}]: a table of gates is wanted")
        for gate, table in said.items():
            if gate not in policy.GATES or not isinstance(table, dict):
                raise policy.ConfigError(f"[{tree}.{CHECK_ID}.{gate}]: a gate is one of {', '.join(policy.GATES)}")
            for name, level in table.items():
                if name == "github":
                    continue
                if name not in SCHEMA.settings or level not in policy.LEVELS:
                    raise policy.ConfigError(f"[{tree}.{CHECK_ID}.{gate}] {name} = {level!r}: {' or '.join(SCHEMA.settings)}, each one of {', '.join(policy.LEVELS)}")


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
        if k in ("integrations", "tour", CHECK_ID) or k not in have or not isinstance(v, dict):   # (the check's own rules: how it's held, nothing the project is held to)
            continue   # (rules of an integration the project hasn't got: that it's missing is said)
        walk(k, data.get(k), {key: raised.get(k, {}).get(key) for key in v})
    return short, missing


def applying(cfg, root: str, short: list[str]) -> list[str]:
    """Those shortfalls, without the tools this project has nothing for: a tool my standard turns on (TypeScript) where
    there's nothing here for it to check (no jsconfig.json) isn't asked of the project, nor that tool's own settings."""
    from callboard import catalog, toolsettings
    skip = []
    for e in catalog.entries(cfg, root):
        for t in e["tools"]:
            if t.get("applies") is False:
                skip += [f"[{e['id']}] {name}: " for name in [t.get("option"), *(o["name"] for o in toolsettings.OPTIONS.get(t["id"], []))] if name]
    return [line for line in short if not line.startswith(tuple(skip))] if skip else short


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
    from callboard.policy import dumps
    where = where or path()
    os.makedirs(os.path.dirname(where), exist_ok=True)
    parts = [dumps({k: v for k, v in std.items() if k not in TREES})] if any(k not in TREES for k in std) else []
    for tree in TREES:   # (each tree's tables as callboard.toml's are, under its name: [everywhere.coverage.merge])
        if isinstance(std.get(tree), dict) and std[tree]:
            parts.append(re.sub(r"^\[", "[" + tree + ".", dumps(std[tree]), flags=re.M))
    text = "\n".join(parts)
    with open(where + ".tmp", "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(where + ".tmp", where)
    return text


def check() -> int:
    """``callboard tool standard``: in the person's own project, whether its settings meet their standard (a line for
    each shortfall, held as the project's [mystandard.push] says); elsewhere, said and passed (there it's laid over)."""
    from callboard import checks
    from callboard.progress import counted, result, said, status
    found = policy.find_file()
    if not found:
        if unset(policy.ROOT, load(path())):   # (run by hand in a project of theirs with no file at all)
            print(result(UNSET))
            return policy.FAIL
        print(result("no callboard.toml here or above: nothing to check against your standard"))
        return policy.PASS
    cfg = policy.Config(found)
    if cfg.unset_up:
        rules = checks.levels(CHECK_ID)
        level = rules.level("unset") if rules else "fail"
        line = result(UNSET)
        print(line)
        said(line)
        rc = policy.exit_code([level])
        if rc != policy.PASS:
            status("no callboard.toml")
        return rc
    if not cfg.standard_path or not os.path.isfile(cfg.standard_path):
        print(result("you have no standard yet", cfg.standard_path or path()))
        return policy.PASS
    if not cfg.is_mine:
        line = result("not your project: your standard is laid over what you change here, not checked")
        print(line)
        said(line)
        return policy.PASS
    rules = checks.levels(CHECK_ID)
    level = {k: rules.level(k) if rules else CHECK_RULES["push"][k] for k in ("short", "missing")}
    short = applying(cfg, cfg.root, cfg.short)   # (never a tool the project has nothing for)
    for line in cfg.missing + short:
        print(f"  {line}")
    facts = []
    if cfg.missing:
        facts.append(counted(len(cfg.missing), "integration") + " missing")
    if short:
        facts.append(counted(len(short), "rule") + " short of it")
    if facts:
        facts.append("set them in callboard.toml (the project's settings), where everyone gets them")
    line = result(*(facts or ["the project's settings meet your standard"]))
    print(line)
    said(line)
    rc = policy.exit_code(([level["missing"]] if cfg.missing else []) + ([level["short"]] if short else []))
    if rc != policy.PASS:
        status("short of my standard")
    return rc


def main(args: list[str]) -> int:
    """``callboard tool standard [check]``: whether this project's settings meet my standard."""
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
    sys.exit(main(sys.argv[1:]))
