"""The catalogue (callboard/catalog.toml): every integration callboard knows, and the project's own beside them, as the
UI's Integrations page lists them — each ticked (on the board), unticked (in callboard.toml but off) or not there yet.

    entries(cfg, root)        the page's list: the catalogue's and the file's integrations, one each, with their tags,
                              whether each applies to the project (``verdict``) and the ones put away (``tuck``)
    hide(data, cid, on)       callboard.toml's tables with one entry put away in this project ([catalog] hide), or back
    switch(cfg, data, key, on)  callboard.toml's tables with one ticked on or off (``data``: the file's own, as saved)

Ticking an entry the file hasn't got adds it: [integrations.<id>] as the catalogue has it, and its rules from
callboard/starter.toml. Unticking one keeps it, enabled = false, its rules kept, so ticking it again has them back.
callboard init (callboard/install.py's detect) names the entries it finds here by these ids.
"""

from __future__ import annotations

import copy
import glob
import json
import os
import shutil
import tomllib

from callboard import home, memo, policy

CATALOG = os.path.join(home.LIB, "catalog.toml")
# (the page's groups, by what each checks, in its order: "own", the project's own commands, last)
GROUPS = ("setup", "unit", "integration", "analysis", "build", "coverage", "security", "care", "own")
HIDE = ("catalog", "hide")   # (callboard.toml's [catalog] hide: the entries put away in this project)
FIELDS = ("title", "letter", "kind", "cmd", "requires", "after", "follows", "stop_with")   # (what of an entry goes into [integrations.<id>])


def catalog() -> dict[str, dict]:
    """The catalogue, by id, in its file's order."""
    got = memo.toml(CATALOG)   # (read once a command)
    for id_, e in got.items():
        if e.get("kind") not in policy.KIND_FILES or e.get("group") not in GROUPS[:-1] or not e.get("cmd") or not e.get("title"):
            raise policy.ConfigError(f"{CATALOG}: [{id_}] needs a title, a kind ({', '.join(policy.KIND_FILES)}), a group and a cmd")
    return got


def _own_packages(root: str) -> dict[str, tuple[str, str]]:
    """The npm packages the project pins for itself, by name: (the version, the folder of the package.json that names
    it) — the root's and dev's, as callboard/webcheck.py finds them where [dhtml] package names no other."""
    got: dict[str, tuple[str, str]] = {}
    for folder in ("dev", "."):   # (the root's own wins)
        try:
            with open(os.path.join(root, folder, "package.json"), encoding="utf-8") as fh:
                pkg = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(pkg, dict):
            for name, v in {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}.items():
                got[name] = (str(v).lstrip("^~="), folder)
    return got


# The tools of an entry that read a part found here (callboard/install.py's evidence, by what it's called) without a
# tick box of that part's own: which of an entry's pinned tools have something to run on in this project.
READS = {"types": {"Python": ("pyright", "ruff", "mypy")},
         "dhtml": {"JavaScript": ("typescript",), "HTML": ("axe", "pages")},
         "build": {"shell": ("shellcheck",), "workflows": ("actionlint",), "Docker": ("hadolint",)}}

# What each tool can be applied to, by the part found here it checks (its language, its kind of file): a tool whose part
# the project hasn't got is unavailable — it'd find nothing to check. (Still the person's to add: the page says why not.)
APPLIES = {"types": {"Python": ("pyright", "ruff", "mypy", "flake8", "pylint", "black", "isort", "pydocstyle", "bandit"), "Go": ("govet", "gosec"),
                     "Java": ("pmd",), "Kotlin": ("ktlint",), "C#": ("dotnetformat",), "Ruby": ("rubocop",), "PHP": ("phplint",), "Rust": ("clippy",),
                     "Swift": ("swiftformat",), "C/C++": ("clangtidy",), "Perl": ("perlwarn",), "Lua": ("luacheck",)},   # (install.LINTED's, by what each reads)
           "dhtml": {"CSS": ("stylelint",), "JavaScript": ("eslint", "typescript"), "HTML": ("htmlvalidate", "axe", "pages")},
           "build": {"shell": ("shellcheck",), "workflows": ("actionlint",), "Docker": ("hadolint",)}}


def tool_pins(root: str) -> dict[str, dict]:
    """The check tools' pins (the project's dev/tools.toml, else the install's callboard/tools.toml), by id: name,
    version, how it's fetched, the config file it reads, where upkeep asks for its newest release, and whether it's on
    this computer at that version already (``fetched``: callboard/checks.py's, where its first run puts it). A package
    Node loads (get = "npm": DHTML's tools) that the project pins in its own package.json is said at that version, the
    project's own install (``own``: the package.json's folder), whichever tools.toml is read; its newest release is
    asked of npm all the same, and moved there (callboard/pins.py: the one list of the tools, the page's and its own)."""
    from callboard import checks  # (here, not at the top: checks finds its project as it's imported)
    own = os.path.join(root, "dev", "tools.toml")
    try:
        with open(os.path.join(home.LIB, "tools.toml"), "rb") as fh:
            ours = tomllib.load(fh)
        with open(own if os.path.isfile(own) else os.path.join(home.LIB, "tools.toml"), "rb") as fh:
            got = checks.beside(tomllib.load(fh))
    except OSError:
        return {}
    cache = os.path.join(home.cache(root, own=False), "tools")
    out = {k: {"id": k, "name": str(t.get("name") or k), "version": str(t.get("version") or ""), "get": str(t.get("get") or ""),
               "package": str(t.get("package") or ""), "config": str(t.get("config") or ""), "upstream": str(t.get("upstream") or ""),
               "major": int(t.get("major") or 1), "how": str(t.get("how") or ""), "beside": list(t.get("beside") or []), "fetched": checks.fetched(k, t, cache)}
           for k, t in got.items() if isinstance(t, dict)}
    for k, t in got.items():   # (a package installed beside other tools, the browser data: here once each of them is)
        if isinstance(t, dict) and t.get("get") == "beside":
            out[k]["fetched"] = all(out[b]["fetched"] for b in t.get("beside") or [] if b in out)
    theirs = _own_packages(root)
    for k, t in ours.items():   # (the project's own install of a package Node loads: its package.json's pin)
        if isinstance(t, dict) and t.get("get") == "npm" and str(t.get("package")) in theirs:
            version, folder = theirs[str(t["package"])]
            out[k] = {"id": k, "name": str(t.get("name") or k), "version": version, "get": "npm", "package": str(t["package"]),
                      "config": os.path.normpath(os.path.join(folder, "package.json")), "upstream": str(t.get("upstream") or "npm"),
                      "major": int(t.get("major") or 1), "own": folder,
                      "fetched": os.path.isfile(os.path.join(root, folder, "node_modules", *str(t["package"]).split("/"), "package.json"))}
    return out


def match(entries: dict[str, dict], spec: dict, id_: str) -> str:
    """The catalogue entry a file's integration is: the one with its command, else the one of its id and kind (its own
    command for the same thing, Dionysus's Unit Tests), else none (one of the project's own)."""
    cmd = str(spec.get("cmd") or "").strip()
    for cid, e in entries.items():
        if cmd and cmd == e["cmd"]:
            return cid
    e = entries.get(id_)
    return id_ if e and e["kind"] == str(spec.get("kind") or id_) else ""


def evidence(root: str) -> dict[str, list[dict]]:
    """What was found here for each catalogue entry (callboard/install.py's evidence: what, and from which files), and
    for an entry found with another (Coverage with Unit Tests) what that one found in the languages it reads."""
    from callboard import install
    got = install.evidence(root)
    for cid, e in catalog().items():
        w = e.get("found_with")
        if w and cid not in got:
            mine = [dict(x, needs="", option="") for x in got.get(w, []) if x["what"] in (e.get("langs") or [])]
            if mine:
                got[cid] = mine
    return got


def found(root: str) -> set[str]:
    """The catalogue entries callboard init would add here (callboard/install.py's detect), and theirs found with them."""
    return set(evidence(root))


def _template(root: str, tool: str) -> dict | None:
    """A tool that's a test template's (callboard/templates.py: the page checks), its copy in the project as it stands."""
    from callboard import templates
    try:
        name = templates.for_tool(tool)
        return templates.state(root, name) if name else None
    except templates.TemplateError:
        return None   # (said by the Shared Code check: a template.toml it can't read)


def entries(cfg: policy.Config, root: str) -> list[dict]:
    """The page's list: each of the file's integrations (as policy reads it: on the board or not, its letter), the
    catalogue entry it is where it's one, then each catalogue entry the file hasn't got; by group, in the catalogue's
    order, the project's own last in the file's. Each says what its tags are made of: found (callboard init would add
    it here), missing (the commands it runs that aren't installed), needs (always "": every tool is callboard's own),
    the tools it runs (their pins), and whether it can be ticked here (``can``, else ``why_not``)."""
    cat = catalog()
    here = evidence(root)
    pins = tool_pins(root)
    own = cfg.own.get("integrations") or {}
    out: list[dict] = []
    taken: set[str] = set()
    for i in cfg.integrations(all_=True):
        cid = match(cat, (cfg.table("integrations").get(i["id"]) or {}), i["id"])
        if cid in taken:
            cid = ""
        taken.add(cid)
        try:
            rules = cfg.rules(i["id"], policy.Context())
        except policy.ConfigError:
            rules = None
        out.append(_entry(cat.get(cid, {}), cid, i, here, pins, root, i["id"] in own, rules))
    for cid, e in cat.items():
        if cid not in taken:
            out.append(_entry(e, cid, None, here, pins, root, False))
    out.append(tour_entry(cfg, root))
    # whether each applies to this project (``verdict``), and the ones the page puts away until they're asked for
    # (``tucked``): never one the file has, on or off
    from callboard import install
    fit = install.fits(root, None, here)
    away = hidden(cfg.data)
    for x in out:
        tuck(x, cat.get(x["catalog"]) or {}, fit, away)
    order = {g: n for n, g in enumerate(GROUPS)}
    keys = list(cat)
    listed = sorted(out, key=lambda x: (order[x["group"]], keys.index(x["catalog"]) if x["catalog"] else len(keys) if x["key"] == TOUR else 0))   # (the Tour: last of its group)
    # the board's order (callboard/plan.py's beneath) where one is part of what it waits for (its catalogue entry's
    # found_with: Coverage, found with the Unit Tests): directly under it, in that one's group. One that only waits for
    # another (Release checks, after the Unit Tests) stays in its own group, by what it checks: its tag says what it waits for
    from callboard import plan
    part = [bool(e["catalog"]) and cat[e["catalog"]].get("found_with") in e["after"] for e in listed]
    board = plan.beneath([dict(e, after=e["after"] if part[n] else [], follows=[], at=n) for n, e in enumerate(listed)])
    for n, x in enumerate(board):
        if n and part[x["at"]] and any(a in {y["id"] for y in board[:n]} for a in x["after"]):
            listed[x["at"]]["group"] = listed[board[n - 1]["at"]]["group"]
    listed = [listed[x["at"]] for x in board]
    return listed


def hidden(data: dict) -> list[str]:
    """[catalog] hide as a file says it: the catalogue entries (by id; "tour" the Tour) put away in this project whatever
    was found for them."""
    got = (data.get(HIDE[0]) or {}).get(HIDE[1]) if isinstance(data.get(HIDE[0]), dict) else None
    return [x for x in got if isinstance(x, str)] if isinstance(got, list) else []


def check_hidden(got: object) -> str:
    """What's wrong with a [catalog] table as written ("" when nothing): hide, a list of the entries' ids."""
    if not isinstance(got, dict) or set(got) - {HIDE[1]} or not isinstance(got.get(HIDE[1], []), list) or any(not isinstance(x, str) for x in got.get(HIDE[1], [])):
        return f"[{HIDE[0]}]: {HIDE[1]}, a list of the catalogue entries put away in this project ([\"i18n\"])"
    return ""


def laid_hidden(under: object, over: object) -> dict:
    """Two files' [catalog] together: what either put away."""
    out: list[str] = []
    for got in (under, over):
        out += [x for x in hidden({HIDE[0]: got}) if x not in out]
    return {HIDE[1]: out}


def verdict(e: dict, found: bool, fits: bool) -> str:
    """Whether a catalogue entry applies to a project: "found" (callboard init finds it here), "always" (every
    project), "fits" (what it would work on is here: its to tick), else "no" — by its ``applies`` (catalog.toml)."""
    mode = str(e.get("applies") or "found")
    return "found" if found else "always" if mode == "always" else "fits" if mode == "fits" and fits else "no"


def tuck(x: dict, e: dict, fit: dict[str, list[dict]], away: list[str]) -> None:
    """A page entry told whether it applies here (``applies``, ``fits``: what it would work on; ``looked_for``), and
    whether the page puts it away (``tucked``, with ``tucked_why``): "you" ([catalog] hide), "missing" (the command it
    runs isn't on this computer: Ghostlight), "no" (nothing here for it). One the file has is never put away."""
    cid = x["catalog"] or (TOUR if x["key"] == TOUR else "")
    if x["key"] == TOUR:
        e = {"applies": "found", "looks_for": "a project one of the Tour's formulas fits (a TrueNAS app, a Home Assistant integration)"}
    x["applies"] = verdict(e, x["found"], bool(fit.get(cid))) if cid else "own"
    x["fits"] = fit.get(cid, []) if x["applies"] == "fits" else []
    x["looked_for"] = str(e.get("looks_for") or "")
    need = str(e.get("hidden_without") or "")
    why = "you" if cid in away else "missing" if need and shutil.which(need) is None else "no" if x["applies"] == "no" else ""
    x["tucked"] = "" if x["in_file"] or not cid else why
    x["tucked_why"] = {"": "", "you": "put away in this project's settings ([catalog] hide)",
                       "missing": f"needs {need}, which isn't installed on this computer",
                       "no": f"looked for {x['looked_for']}: this project has none"}[x["tucked"]]


def hide(data: dict, cid: str, on: bool) -> dict:
    """callboard.toml's tables (``data``, the file's own) with one catalogue entry put away in this project, or back:
    [catalog] hide, the table gone with its last one."""
    if cid != TOUR and cid not in catalog():
        raise policy.ConfigError(f"no {cid!r} in the catalogue")
    out = copy.deepcopy(data)
    got = [x for x in hidden(out) if x != cid] + [cid] * on
    if got:
        out[HIDE[0]] = {HIDE[1]: got}
    else:
        out.pop(HIDE[0], None)
    return out


def also_fits(root: str, added: set[str]) -> list[str]:
    """The catalogue entries that fit this project and aren't callboard init's to add (``added``: the ones it did), by
    title: said after what it wrote, each the person's to tick on the Integrations page."""
    from callboard import install
    here = evidence(root)
    fit = install.fits(root, None, here)
    return [str(e["title"]) for cid, e in catalog().items() if cid not in added and verdict(e, False, bool(fit.get(cid))) in ("fits", "always")
            and not (e.get("hidden_without") and shutil.which(e["hidden_without"]) is None)]


TOUR = "tour"   # (the Tour's entry: its key and id on the page. Not an integration: callboard.toml's [tour], no block of checks)


def tour_entry(cfg: policy.Config, root: str) -> dict:
    """The Tour (the copy to a remote system and its restart: callboard/tour.py) as the Integrations page lists it, last
    in Release and delivery: ticked where the project has one set up, its panel the formula and its settings (``tour``:
    callboard/tour.py's facts). It's the [tour] table, in either file — never an [integrations] entry."""
    from callboard import tour
    said, said_here = cfg.own.get("tour"), None if cfg.local_only else (cfg.local or {}).get("tour")
    shared = said if isinstance(said, dict) else {}
    local = said_here if isinstance(said_here, dict) else {}
    got: dict
    try:
        got = tour.facts(shared, local, root)
    except (tour.FormulaError, OSError) as e:
        got = {"formulas": [], "default": tour.DEFAULT, "shared": shared, "local": local, "set_up": False, "off": False, "push": None, "error": str(e)}
    # (its settings as the page draws them: callboard/settings.py — the shared settings library's; one file here: every setting is that file's)
    from callboard import settings
    one = cfg.local_only or cfg.defaults
    try:
        got["page"] = settings.tour_page(shared, local, root, policy.FILE, policy.FILE if one else policy.LOCAL)
    except (settings.settingslib.SettingsError, tour.FormulaError, OSError) as e:
        got["page"], got["error"] = None, got.get("error") or str(e)
    return {"key": TOUR, "id": TOUR, "catalog": "", "group": "care", "title": "Tour", "kind": "", "cmd": "callboard push",
            "about": "The copy to a remote system and its restart: Push and Restart on the Hub, p on the board.",
            "why": "A project that runs somewhere else: a TrueNAS app, a Home Assistant box.", "langs": [],
            "in_file": bool(shared or local), "enabled": got["set_up"], "ready": got["set_up"] and not got["error"],
            "letter": "p", "after": [], "local": False, "standard": False, "found": any(f.get("fits") for f in got["formulas"]),
            "evidence": [], "to_fetch_ids": [], "missing": [n for n in ("ssh", "rsync") if got["set_up"] and shutil.which(n) is None], "needs": "", "tools": [], "to_fetch": [],
            "slow": False, "network": False, "can": True, "why_not": "", "tour": got}


def switch_tour(table: dict, on: bool, formulas: list[dict], default: str) -> dict:
    """A [tour] table ticked on or off: off keeps its settings (enabled = false); on takes that away, and where there's
    no table yet names the formula that fits the project (else the default's), its settings to fill in."""
    out = dict(table)
    if not on:
        out["enabled"] = False
        return out
    out.pop("enabled", None)
    if not out:
        out["formula"] = next((f["id"] for f in formulas if f.get("fits")), default)
    return out


def _entry(e: dict, cid: str, i: dict | None, here: dict[str, list[dict]], pins: dict[str, dict], root: str, shared: bool, rules=None) -> dict:
    kind = (i or {}).get("kind") or e.get("kind", "")
    cmd = (i or {}).get("cmd") if i else e.get("cmd", "")
    requires = (i or {}).get("requires") or e.get("requires") or []
    needs = ""
    sch = None
    try:
        sch = policy.options_for(policy.schema(kind), str(cmd)) if kind else None
    except policy.ConfigError:
        pass
    tools = []
    runners = e.get("runners") or {}
    for t in e.get("tools") or []:   # (a pinned check tool, or one of its runners: a language's own toolchain, unpinned)
        r = runners.get(t)
        pin = pins.get(t) or ({"id": t, "name": str(r.get("name") or t), "version": "", "get": "", "package": "", "config": "",
                               "upstream": "", "major": 1, "how": str(r.get("how") or ""), "requires": str(r.get("requires") or ""), "fetched": True} if r else None)
        if pin is None:
            continue
        s = sch.settings.get(t) if sch else None
        need = pin.get("requires") or ""
        tools.append(dict(pin, option=t if s is not None and s.kind == "toggle" else "",
                          default=policy.toggle_default(s, root) if s is not None and s.kind == "toggle" else True,
                          doc=s.doc if s else "", missing=need if need and shutil.which(need) is None else "",
                          template=_template(root, t)))
    # what was found here: each part, and how it stands — off (the integration, or that part's toggle), or the command
    # it runs isn't installed
    on = {t["option"]: (rules.on(t["option"], root) if rules is not None and t["option"] in rules.schema.settings else t["default"]) for t in tools if t["option"]}
    found = [dict(x, missing=x["needs"] if x.get("needs") and shutil.which(x["needs"]) is None else "",
                  off=not (i and i["enabled"]) or not on.get(x.get("option") or "", True)) for x in here.get(cid, [])]
    # the pinned tools it will run that aren't on this computer yet: fetched the first time it runs (that run asks the
    # internet, and waits on the download), said until then
    # — only a tool that has something here to run on (READS: the part found here it reads), so one that's pinned but
    # never run in this project (hadolint with no Dockerfile) isn't said to be waiting
    reads = READS.get(cid)
    parts = {x["what"] for x in found} | {x.get("option") for x in found}
    used = {t["id"] for t in tools if reads is None or t["id"] in parts or any(t["id"] in ids for what, ids in reads.items() if what in parts)}
    if "typescript" in used and not glob.glob(os.path.join(root, "[jt]sconfig.json")) + glob.glob(os.path.join(root, "*", "[jt]sconfig.json")):
        used.discard("typescript")   # (run where the project keeps a jsconfig.json or tsconfig.json)
    used |= {t["id"] for t in tools if t["get"] == "beside" and used & set(t.get("beside") or [])}   # (the browser data: with the tools that read it)
    waiting = [t for t in tools if t["get"] and not t["fetched"] and t["id"] in used and (on.get(t["option"], True) if t["option"] else True)]
    to_fetch = [t["name"] for t in waiting]
    from callboard import baseline
    for t in tools:
        t["used"] = t["id"] in used
        t["on"] = bool(i and i["enabled"]) and (on.get(t["option"], True) if t["option"] else True)   # (ticked: it runs, so it's fetched)
        # available (something here for it to check) or not, and why not: the parts it checks, none of them here
        wants = [what for what, ids in (APPLIES.get(cid) or {}).items() if t["id"] in ids]
        if cid == "unit":
            wants = [t["name"]] if t["id"] not in parts else []
            t["applies"], t["why_not"] = t["id"] in parts, "" if t["id"] in parts else f"no {t['name']} tests here: it would have nothing to run"
        elif t["id"] == "typescript" and "typescript" not in used:
            t["applies"], t["why_not"] = False, "needs a jsconfig.json or tsconfig.json: this project has neither, so it would find nothing to check"
        else:
            t["applies"] = not wants or any(w in parts for w in wants)
            t["why_not"] = "" if t["applies"] else f"for {' and '.join(wants)}: this project has none, so it would find nothing to check"
        # the project's own (Baseline lists these alone): a settings file of its own for the tool, its own copy of a
        # template's, or — a language's tests — tests set up in it
        t["own"] = bool(baseline.own_settings(root, t["id"], t.get("config") or "") if t.get("get") else False) \
            or (t.get("template") or {}).get("state", "missing") != "missing" or (not t.get("get") and t["id"] in parts and reads is None and cid == "unit")
        # what runs here (In effect lists these alone): the integration on, the tool's own toggle on, and something here
        # for it to run on — a tool with a toggle of its own and no READS entry (a language's tests) by what was found
        has = t["id"] in used and (reads is not None or not t["option"] or t["option"] in parts or t["id"] in parts)
        t["runs"] = bool(i and i["enabled"]) and has and (on.get(t["option"], True) if t["option"] else True)
    mine_std = bool(i and i.get("standard"))   # (my standard's: changed on its tab, never "this computer's own")
    local = bool(i and i.get("local")) and not mine_std
    why_not = "it's this computer's own (callboard.local.toml): change it there" if local and not shared else ""
    return {"key": i["id"] if i else "catalog:" + cid, "id": i["id"] if i else cid, "catalog": cid,
            "group": e.get("group") or "own", "title": (i or {}).get("title") or e.get("title") or cid, "kind": kind, "cmd": cmd,
            "about": str((i or {}).get("doc") or e.get("about") or ""), "why": str(e.get("why") or ""), "langs": list(e.get("langs") or []),
            "in_file": i is not None, "enabled": bool(i and i["enabled"]), "ready": bool(i and i["ready"]),
            "letter": (i or {}).get("letter", ""), "after": list((i or {}).get("after") or e.get("after") or []),
            "local": local, "standard": mine_std, "found": bool(found), "evidence": found, "to_fetch_ids": [t["id"] for t in waiting], "missing": [n for n in requires if shutil.which(n) is None],
            "needs": needs, "tools": tools, "to_fetch": to_fetch, "slow": bool(e.get("slow")), "network": bool(e.get("network")),
            "can": not why_not, "why_not": why_not}


def switch(cfg: policy.Config, data: dict, key: str, on: bool) -> dict:
    """callboard.toml's tables (``data``, the file's own) with one integration ticked on or off: ``key`` is a file's
    integration by its id, or a catalogue entry ("catalog:<id>"), added where the file hasn't got it (its spec, and its
    rules from starter.toml at the gates the project uses, unless the file has a table of that id already). Off keeps it,
    enabled = false."""
    out = copy.deepcopy(data)
    ints = out.setdefault("integrations", {})
    if key.startswith("catalog:"):
        cid = key[len("catalog:"):]
        cat = catalog()
        if cid not in cat:
            raise policy.ConfigError(f"no {cid!r} in the catalogue")
        id_ = next((i for i, spec in ints.items() if isinstance(spec, dict) and match(cat, spec, i) == cid), "")
        if not id_:
            if not on:
                return out
            e = cat[cid]
            if cid in hidden(out):   # (ticked: it's wanted here, so no longer put away)
                out = hide(out, cid, False)
                ints = out.setdefault("integrations", {})
            id_ = cid
            n = 2
            while id_ in ints or (id_ in out and not isinstance(out[id_], dict)):
                id_, n = f"{cid}{n}", n + 1
            ints[id_] = {k: copy.deepcopy(e[k]) for k in FIELDS if e.get(k)}
            if id_ not in out:
                with open(policy.STARTER, "rb") as fh:
                    rules = tomllib.load(fh).get(e.get("rules") or cid) or {}
                used = policy.stages(out)   # (a gate the project doesn't use holds nothing: its table isn't written)
                # (nor a rule another kind's check answers where the project has none of that kind on: Looks aren't
                # approved without a Wardrobe; the page offers it folded away, to add on purpose)
                kinds = policy.kinds_on(ints, {i["id"]: i for i in cfg.integrations(all_=True)})
                start = policy.applies(policy.starting_rules(copy.deepcopy(rules), str(e.get("cmd") or "")), str(e.get("kind") or cid), kinds)
                out[id_] = {k: v for k, v in start.items() if k not in policy.STAGES or k in used}
            return out
        key = id_
    spec = ints.get(key)
    if not isinstance(spec, dict):
        if key in cfg.table("integrations"):
            raise policy.ConfigError(f"[integrations.{key}] is this computer's own ({policy.LOCAL}): change it there")
        raise policy.ConfigError(f"no [integrations.{key}] in {policy.FILE}")
    if on:
        spec.pop("enabled", None)
    else:
        spec["enabled"] = False
    return out
