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
                                 judges the changes: each integration's merge gate (what a pull request changes), so
                                 nothing of the project's own code is held to it
    [mine.<…>]                   what holds only in their own projects, every gate as it says
    [others.<…>]                 what holds only in projects that aren't theirs: like [everywhere] there, only what
                                 judges the changes

Either way it's laid over the project's rules and its tools' settings, a bump (the settings cascade: the stricter of
each holds). In a project that isn't theirs, only what judges the changes: their own bar on what they change. In their
own, every gate's rules. What can't be laid over is checked for instead, in their own projects (``callboard tool
standard``, the My standard block on the board): an integration the standard asks for that the project hasn't got is
a warning until callboard.toml has it.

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
JUDGES_CHANGES = ("merge",)   # (the gates whose rules hold in a project that isn't theirs: what a pull request changes)
OTHER_GATES = ("push", "release")

# The check (the My standard block, in their own projects): a rule set lower than the standard asks, and an integration
# it asks for that the project hasn't got, held as callboard.toml's [mystandard.push] says (``CHECK_RULES`` where not).
SCHEMA = policy.Schema("mystandard", "My standard", {
    "short": policy.Setting("level", "a rule the project sets lower than your standard asks", label="A rule falls short of my standard"),
    "missing": policy.Setting("level", "an integration your standard asks for that the project hasn't got", label="An integration my standard asks for is missing"),
    "test_missing": policy.Setting("level", "a shared test of your standard that the project has no copy of", label="A shared test is missing"),
    "test_edited": policy.Setting("level", "a shared test's copy edited by hand: it's no longer the test your standard keeps", label="A shared test's copy was edited"),
    "test_behind": policy.Setting("level", "a shared test's copy that your MyStandards has moved on from", label="A shared test's copy is behind"),
    "no_reason": policy.Setting("level", "a shared test, or one of its checks, left out with no reason recorded in callboard.toml", label="A shared test is left out with no reason"),
}, "Your own projects' settings, checked against your standard: they carry it themselves.")
CHECK_ID = "mystandard"
CHECK = {"title": "My standard", "kind": "mystandard", "cmd": "callboard tool standard"}
CHECK_RULES = {"push": {"short": "warn", "missing": "warn", "test_missing": "warn", "test_edited": "fail", "test_behind": "warn", "no_reason": "fail"}}   # (a warning: it says, it never changes how anything runs)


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


@memo.kept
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


BAR = "mystandard"   # (its bar on the board: each integration my standard asks for, and how many the project has)
MET = "requirements of my standard"


def requirements(cfg, missing: list[str]) -> list[tuple[str, list[tuple[str, str]]]]:
    """What the My standard check counts, each a requirement of the shared code's (checks.run's ``met``): each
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


def shared_tests(root: str, seen: list[dict] | None = None) -> list[tuple[str, list[tuple[str, str]]]]:
    """Each shared test of my standard (callboard/templates.py), as a requirement: (its title and name, [(a line that
    says what's wrong, its kind: test_missing, test_edited, test_behind or no_reason)]). Every one is in each of my
    projects, its copy as the template has it; one left out (or a check of it) only with the reason in callboard.toml.
    ``seen``: each one's state (templates.state, or its name, title and error) added to it, for its page (``page``)."""
    from callboard import templates
    out = []
    for name, t in templates.registry().items():
        label = f"{t['title']} ({name})"
        if t.get("error"):
            out.append((label, [(f"{label}: {t['error']}", "test_missing")]))
            if seen is not None:
                seen.append({"name": name, "title": t["title"], "error": t["error"]})
            continue
        st = templates.state(root, name)
        if seen is not None:
            seen.append(st)
        lines = [(f"{label}: {line}", "no_reason") for line in st["unexplained"]]
        kind = {"missing": "test_missing", "edited": "test_edited", "behind": "test_behind"}.get(st["state"])
        if kind:
            fix = {"test_missing": "callboard tool standard sync writes it",
                   "test_edited": "put it back as the template has it (callboard tool standard sync)",
                   "test_behind": "callboard tool standard sync brings it up to date"}[kind]
            lines += [(f"{label}: {line}: {fix}", kind) for line in st["lines"]]
        out.append((label, lines))
    return out


def _asks(table: object) -> list[str]:
    """What my standard holds one tool to, a line each: its settings ("fresh_days 14"), then each gate's rules ("merge:
    failures fail, changed fail 90 · on GitHub too")."""
    if not isinstance(table, dict):
        return []
    def told(v: object) -> str:   # (as the file says it: true, not True)
        return str(v).lower() if isinstance(v, bool) else _said(v)
    lines = [", ".join(f"{k} {told(v)}" for k, v in table.items() if not isinstance(v, dict))]
    for gate, rules in table.items():
        if isinstance(rules, dict):
            said = ", ".join(f"{k} {told(v)}" for k, v in rules.items() if k != "github")
            lines.append(f"{gate}: {said or 'no rule of its own'}" + (" · on GitHub too" if rules.get("github") else ""))
    return [line for line in lines if line]


def page(cfg, std: dict, tests: list[dict]) -> dict:
    """The My standard block's page beyond its checks (checks.run's ``more``): where my standard is and whose projects it
    counts as mine, then each requirement it holds this project to — an integration it asks for (what it is, the rules
    it lays over it, where it holds, whether the project has it) or a shared test (what it checks, its checks, the state
    of the project's copy) — and the rest of its rules, laid over tools it doesn't ask for."""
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
    for id_, spec in asks.items():
        spec = spec if isinstance(spec, dict) else {}
        title = str(spec.get("title") or id_)
        entry = known.get(catalog.match(known, spec, id_)) or {}
        why = lacking.get(f"{title} ({id_})", "")
        reqs.append({"type": "integration", "id": id_, "title": title, "about": str(spec.get("doc") or entry.get("about") or ""),
                     "where": "mine" if id_ in own else "everywhere", "asks": _asks(cfg.standard.get(id_)),
                     "state": ("off" if why.endswith("has it off") else "missing") if why else "here"})
    for st in tests:
        if st.get("error"):
            reqs.append({"type": "test", "id": st["name"], "title": st["title"], "about": st["error"], "where": "mine", "asks": [], "state": "broken"})
            continue
        checks = st.get("checks") or []
        reqs.append({"type": "test", "id": st["name"], "title": st["title"], "about": st.get("about", ""), "where": "mine",
                     "folder": st.get("folder", ""), "opt_out": st.get("opt_out") or "",
                     "asks": [f"{c['id']}: {c['about']}" + (f" (left out here: {c['opt_out']})" if c.get("opt_out") else "") for c in checks],
                     "state": st.get("state", "")})
    laid = [{"id": k, "title": str((known.get(k) or {}).get("title") or k), "asks": _asks(v)}
            for k, v in (cfg.standard or {}).items() if k not in ("integrations", "tour", CHECK_ID) and k not in asks and isinstance(v, dict)]
    return {"kind": "mystandard", "path": cfg.standard_path, "owners": owners(std), "why": mine(cfg.root, std)[1],
            "requirements": reqs, "laid": [x for x in laid if x["asks"]]}


def sync(root: str) -> int:
    """``callboard tool standard sync``: every shared test of my standard written into the project as the template has
    it (made, or brought back in step), but the ones callboard.toml leaves out with a reason. Nothing is committed."""
    from callboard import templates
    from callboard.progress import result
    wrote, kept = [], []
    for name, t in templates.registry().items():
        if t.get("error"):
            print(result(f"{name}: {t['error']}"))
            return policy.BROKEN
        st = templates.state(root, name)
        if st["state"] == "opted_out":
            kept.append(f"{t['title']}: left out ({st['opt_out']})")
            continue
        if st["state"] != "current":
            changed = templates.sync(root, name)
            wrote.append(f"{t['title']} ({st['folder']}): {st['state']}, written" + (f": {', '.join(changed)}" if changed else ""))
    for line in wrote + kept:
        print(line)
    print(result(f"{len(wrote)} shared test{'s' if len(wrote) != 1 else ''} written: commit them to keep them" if wrote else "every shared test is here and current"))
    return 0


def check() -> int:
    """``callboard tool standard``: in the person's own project, whether it has every integration their standard asks
    for (a line for each it hasn't, held as the project's [mystandard.push] says); its rules and settings need no check,
    they hold through the cascade. Elsewhere, said and passed. Reported through the shared code every check tool uses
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
    kinds = ("missing", "test_missing", "test_edited", "test_behind", "no_reason")
    level = {k: rules.level(k) if rules else CHECK_RULES["push"][k] for k in kinds}
    seen: list[dict] = []
    tests = shared_tests(cfg.root, seen)
    units = [unit(name, lines, level) for name, lines in requirements(cfg, cfg.missing)] + [unit(name, lines, level) for name, lines in tests]
    short = [n for n, lines in tests if lines]
    if cfg.missing or short:
        said = ([counted(len(cfg.missing), "integration") + " missing"] if cfg.missing else []) + \
            ([counted(len(short), "shared test") + " not as your standard keeps " + ("it" if len(short) == 1 else "them")] if short else [])
        how = (["add them in callboard.toml (the project's settings), where everyone gets them"] if cfg.missing else []) + \
            (["callboard tool standard sync writes the shared tests; leave one out only in callboard.toml, with the reason"] if short else [])
        facts = [", ".join(said), "; ".join(how)]
    else:
        n = len(units) - len(tests)
        facts = [counted(n, "integration") + " your standard asks for " + ("is" if n == 1 else "are") + " here" +
                 (", and " + counted(len(tests), "shared test") + " current" if tests else ""), "its rules and settings hold through the cascade"]
    return checks.run(units, bar=BAR, rules=rules, met=MET, facts=facts, notes=dict.fromkeys(policy.LEVELS, "short of my standard"),
                      more=page(cfg, load(cfg.standard_path), seen))


def main(args: list[str]) -> int:
    """``callboard tool standard [check | sync]``: whether this project's settings meet my standard (and has each of its
    shared tests, as the template has it), or each shared test written into it."""
    if args and args not in (["check"], ["sync"]):
        print("usage: callboard tool standard [check | sync]")
        return 2
    try:
        if args == ["sync"]:
            found = policy.find_file()
            return sync(os.path.dirname(found) if found else policy.ROOT)
        return check()
    except policy.ConfigError as e:
        from callboard.progress import result
        print(result(str(e)))
        return policy.BROKEN


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool standard", options=(), commands=("check", "sync"))
    sys.exit(main(sys.argv[1:]) if _rc is None else _rc)
