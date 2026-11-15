"""The catalogue (callboard/catalog.toml): every integration callboard knows, and the project's own beside them, as the
UI's Integrations page lists them — each ticked (on the board), unticked (in callboard.toml but off) or not there yet.

    entries(cfg, root)        the page's list: the catalogue's and the file's integrations, one each, with their tags
    switch(cfg, data, key, on)  callboard.toml's tables with one ticked on or off (``data``: the file's own, as saved)

Ticking an entry the file hasn't got adds it: [integrations.<id>] as the catalogue has it, and its rules from
callboard/starter.toml. Unticking one keeps it, enabled = false, its rules kept, so ticking it again has them back.
callboard init (callboard/install.py's detect) names the entries it finds here by these ids.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import tomllib

from callboard import home, policy

CATALOG = os.path.join(home.LIB, "catalog.toml")
# (the page's groups, by what each checks, in its order: "own", the project's own commands, last)
GROUPS = ("unit", "integration", "analysis", "build", "coverage", "security", "care", "own")
FIELDS = ("title", "letter", "kind", "cmd", "requires", "after", "stop_with")   # (what of an entry goes into [integrations.<id>])


def catalog() -> dict[str, dict]:
    """The catalogue, by id, in its file's order."""
    with open(CATALOG, "rb") as fh:
        got = tomllib.load(fh)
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
            got = tomllib.load(fh)
    except OSError:
        return {}
    cache = os.path.join(home.cache(root, own=False), "tools")
    out = {k: {"id": k, "name": str(t.get("name") or k), "version": str(t.get("version") or ""), "get": str(t.get("get") or ""),
               "package": str(t.get("package") or ""), "config": str(t.get("config") or ""), "upstream": str(t.get("upstream") or ""),
               "major": int(t.get("major") or 1), "fetched": checks.fetched(k, t, cache)}
           for k, t in got.items() if isinstance(t, dict)}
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
    name = next((n for n, t in templates.TEMPLATES.items() if t.get("tool") == tool), "")
    return templates.state(root, name) if name else None


def entries(cfg: policy.Config, root: str) -> list[dict]:
    """The page's list: each of the file's integrations (as policy reads it: on the board or not, its letter), the
    catalogue entry it is where it's one, then each catalogue entry the file hasn't got; by group, in the catalogue's
    order, the project's own last in the file's. Each says what its tags are made of: found (callboard init would add
    it here), missing (the commands it runs that aren't installed), needs (the project's own tool it runs, missing),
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
    order = {g: n for n, g in enumerate(GROUPS)}
    keys = list(cat)
    return sorted(out, key=lambda x: (order[x["group"]], keys.index(x["catalog"]) if x["catalog"] else 0))


def _entry(e: dict, cid: str, i: dict | None, here: dict[str, list[dict]], pins: dict[str, dict], root: str, shared: bool, rules=None) -> dict:
    kind = (i or {}).get("kind") or e.get("kind", "")
    cmd = (i or {}).get("cmd") if i else e.get("cmd", "")
    requires = (i or {}).get("requires") or e.get("requires") or []
    needs = ""
    if e.get("project_tool"):
        tool = policy.KIND_FILES[kind]
        needs = "" if os.path.isfile(os.path.join(root, tool)) else tool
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
    to_fetch = [t["name"] for t in tools if t["get"] and not t["fetched"] and (on.get(t["option"], True) if t["option"] else True)]
    local = bool(i and i.get("local"))
    why_not = ("it's this computer's own (callboard.local.toml): change it there" if local and not shared
               else f"it needs {needs}, a tool of the project's own" if needs and not i else "")
    return {"key": i["id"] if i else "catalog:" + cid, "id": i["id"] if i else cid, "catalog": cid,
            "group": e.get("group") or "own", "title": (i or {}).get("title") or e.get("title") or cid, "kind": kind, "cmd": cmd,
            "about": str((i or {}).get("doc") or e.get("about") or ""), "why": str(e.get("why") or ""), "langs": list(e.get("langs") or []),
            "in_file": i is not None, "enabled": bool(i and i["enabled"]), "ready": bool(i and i["ready"]),
            "letter": (i or {}).get("letter", ""), "after": list((i or {}).get("after") or e.get("after") or []),
            "local": local, "found": bool(found), "evidence": found, "missing": [n for n in requires if shutil.which(n) is None],
            "needs": needs, "tools": tools, "to_fetch": to_fetch, "slow": bool(e.get("slow")), "network": bool(e.get("network")),
            "can": not why_not, "why_not": why_not}


def switch(cfg: policy.Config, data: dict, key: str, on: bool) -> dict:
    """callboard.toml's tables (``data``, the file's own) with one integration ticked on or off: ``key`` is a file's
    integration by its id, or a catalogue entry ("catalog:<id>"), added where the file hasn't got it (its spec, and its
    rules from starter.toml unless the file has a table of that id already). Off keeps it, enabled = false."""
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
            id_ = cid
            n = 2
            while id_ in ints or (id_ in out and not isinstance(out[id_], dict)):
                id_, n = f"{cid}{n}", n + 1
            ints[id_] = {k: copy.deepcopy(e[k]) for k in FIELDS if e.get(k)}
            if id_ not in out:
                with open(policy.STARTER, "rb") as fh:
                    rules = tomllib.load(fh).get(e.get("rules") or cid) or {}
                out[id_] = policy.starting_rules(copy.deepcopy(rules), str(e.get("cmd") or ""))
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
