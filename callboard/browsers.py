#!/usr/bin/env python3
"""The target browsers: which browsers the web's code must work in, layer by layer, and how many people that covers.

Each layer may name them, as Browserslist queries: the project's own package.json ("browserslist": the baseline, what
its tools and editors read already), callboard.toml ([dhtml] browsers), callboard.local.toml, and my standard. The
browsers in effect are every layer's together: more browsers to support is the stricter setting, so a layer can add a
browser and never drop one another layer keeps. Where no layer names any, Browserslist's own defaults.

    layers(cfg, id, package)   each layer that names browsers: {"layer", "queries"}
    report(root, cfg, id, package, folder)   the page's picture: each layer's browsers and share, the ones in effect,
                               the presets' shares, and what each "leave out" costs — the world's and each continent's
    said(queries)              a list of queries as the page's controls: its preset, what it leaves out, what it adds

The share is caniuse's usage data, read by the Browserslist the checks run (the project's own install, else the one
callboard fetched for Stylelint).
"""

import glob
import json
import os
import re
import shutil
import subprocess
import tempfile

from callboard import home

HARNESS = os.path.join(home.LIB, "browsers.js")
# caniuse's regions: the world, then each continent
REGIONS = (("", "Global"), ("alt-na", "North America"), ("alt-eu", "Europe"), ("alt-as", "Asia"),
           ("alt-sa", "South America"), ("alt-af", "Africa"), ("alt-oc", "Oceania"))
# what a list of queries starts from, as the page offers it
PRESETS = {"defaults": ["defaults"],
           "modern": ["last 2 years", "Firefox ESR"],
           "wide": ["> 0.2%", "last 4 versions", "Firefox ESR"]}
PRESET_NAMES = {"defaults": "Defaults", "modern": "Modern", "wide": "Wide"}
# browsers a list may leave out, each one query after the rest (a "not" takes from all before it)
LEAVE = {"op_mini": ("Opera Mini", "not op_mini all"), "ie": ("Internet Explorer", "not ie > 0"), "dead": ("Dead browsers", "not dead")}
# The plain way to say them: how many years back the code must work, and whether the limited browsers count — the ones
# that lack much of the web whatever their age, so they'd set the answer whatever the years. As Browserslist queries:
# "last N years", then each limited browser taken out, or put in whole.
YEARS = (15, 10, 5, 4, 3, 2, 1)
LIMITED = {"op_mini": "Opera Mini", "kaios": "KaiOS", "and_uc": "UC Browser", "and_qq": "QQ Browser", "baidu": "Baidu", "ie": "Internet Explorer", "ie_mob": "IE Mobile"}
LIMITED_OUT = ["not op_mini all", "not kaios > 0", "not and_uc > 0", "not and_qq > 0", "not baidu > 0", "not ie > 0", "not ie_mob > 0"]
LIMITED_IN = ["op_mini all", "kaios > 0", "and_uc > 0", "and_qq > 0", "baidu > 0", "ie 11", "ie_mob 11"]
OFF = ["off"]   # (a layer's list that says: don't check the browsers — it adds none; another layer's still hold)
TIMEOUT = 60


def years(n: int, limited: bool = False) -> list[str]:
    """That many years back, as a list of queries: with the limited browsers, or without them."""
    return [f"last {n} years", *(LIMITED_IN if limited else LIMITED_OUT)]


def layers(cfg, id_: str, package: dict) -> list[dict]:
    """Each layer that names browsers, lowest first: {"layer": "baseline" (the package.json's browserslist), "project"
    (callboard.toml — "mine" where the project is set up here only), "mine" (callboard.local.toml) or "standard" (my
    standard's, in every project), "queries": its Browserslist queries}."""
    def named(table: object) -> list[str]:
        got = table.get(id_) if isinstance(table, dict) else None
        got = got.get("browsers") if isinstance(got, dict) else None
        return [str(q) for q in got] if isinstance(got, list) and got else []
    own = package.get("browserslist")
    own = [own] if isinstance(own, str) else [str(q) for q in own] if isinstance(own, list) else []
    out: list[dict] = [{"layer": "baseline", "queries": own}] if own else []
    if cfg is None:
        return out
    def add(layer: str, queries: list[str]) -> None:
        if queries:   # ("off": the layer says not to check — no browsers of its own)
            out.append({"layer": layer, "queries": [], "off": True} if queries == OFF else {"layer": layer, "queries": queries})
    add("mine" if cfg.local_only else "project", named(cfg.own))
    if not cfg.local_only:
        add("mine", named(cfg.local))
    add("standard", named(cfg.standard))
    return out


def in_effect(found: list[dict]) -> list[list[str]]:
    """The lists whose browsers together are the targets: each layer's, or Browserslist's defaults where none names any."""
    said = [x["queries"] for x in found if not x.get("off")]
    return said or ([] if found else [list(PRESETS["defaults"])])   # (every layer that speaks says not to check: none)


def said(queries: list[str]) -> dict:
    """A list of queries as the page's controls: {"preset": "defaults", "modern", "wide" or "custom", "leave": the keys
    of LEAVE it has, "also": what it adds besides}. Custom: a list that starts from none of the presets."""
    q = [x.strip() for x in queries if x.strip()]
    m = re.fullmatch(r"last (\d+) years", q[0]) if q else None
    if m and int(m[1]) in YEARS and sorted(q[1:]) in (sorted(LIMITED_OUT), sorted(LIMITED_IN)):
        return {"preset": "years", "years": int(m[1]), "limited": sorted(q[1:]) == sorted(LIMITED_IN), "leave": [], "also": []}
    leave = [k for k, (_, query) in LEAVE.items() if query in q]
    rest = [x for x in q if x not in {LEAVE[k][1] for k in leave}]
    for key, start in sorted(PRESETS.items(), key=lambda kv: -len(kv[1])):
        if rest[:len(start)] == start and not any(x.startswith("not ") for x in rest[len(start):]):
            return {"preset": key, "leave": leave, "also": rest[len(start):]}
    return {"preset": "custom", "leave": [], "also": q}


def written(preset: str, leave: list[str], also: list[str]) -> list[str]:
    """The controls back as a list of queries (``said``'s other way): the preset's, what's added, then each left out."""
    if preset == "custom":
        return [x.strip() for x in also if x.strip()]
    return [*PRESETS.get(preset, PRESETS["defaults"]), *[x.strip() for x in also if x.strip()], *[LEAVE[k][1] for k in LEAVE if k in leave]]


def packages(root: str, folder: str, need: tuple[str, ...] = ()) -> str:
    """A folder whose node_modules has Browserslist (and every package of ``need`` beside it: MDN's browser data, say):
    the project's own package folder, else one callboard fetched a web tool into ("" when there's none yet: the first
    run of the checks fetches it)."""
    from callboard import checks
    try:   # (the tools at their pins first: the data the next run reads, not a folder an older pin left)
        known = checks.tools()
        pinned = [checks._npm_folder(k, known[k], checks.CACHE)[0] for k in ("stylelint", "eslint", "htmlvalidate") if known.get(k, {}).get("get") == "npm"]
    except (OSError, ValueError, KeyError):
        pinned = []
    for where in ([os.path.join(root, folder)] if folder else []) + pinned + sorted(glob.glob(os.path.join(checks.CACHE, "*")), reverse=True):
        if all(os.path.isfile(os.path.join(where, "node_modules", name, "package.json")) for name in ("browserslist", *need)):
            return where
    return ""


def worked(sets: dict[str, list[list[str]]], where: str, dates: list[str] | None = None, support: dict | None = None) -> dict:
    """callboard/browsers.js on those sets: {name: {"browsers", "coverage": {region: %}, "error"}} ({} when it can't run);
    with ``support`` ({"targets": a set's name, "features": {name: [MDN paths]}}), how far each feature reaches too
    (its "support:")."""
    if not where or not shutil.which("node"):
        return {}
    with tempfile.TemporaryDirectory(prefix="callboard-browsers-") as scratch:
        path = os.path.join(scratch, "job.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"packages": where, "regions": [r for r, _ in REGIONS], "sets": sets} | ({"dates": dates} if dates else {}) | ({"support": support} if support else {}), fh)
        try:
            run = subprocess.run(["node", HARNESS, path], capture_output=True, text=True, timeout=TIMEOUT)
            got = json.loads(run.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return {}
    return got if isinstance(got, dict) else {}


def report(root: str, cfg, id_: str, package: dict, folder: str, trial: dict | None = None) -> dict:
    """The page's picture of the target browsers. ``trial``: {"layer", "queries"} — that layer as it would be with those
    queries (what the page's controls say before they're saved; [] takes the layer out)."""
    found: list[dict] = layers(cfg, id_, package)
    if trial and trial.get("layer"):
        found = [x for x in found if x["layer"] != trial["layer"]]
        if trial.get("queries"):
            order = ["baseline", "project", "mine", "standard"]
            asked = [str(q) for q in trial["queries"]]
            found = sorted([*found, {"layer": str(trial["layer"]), "queries": [], "off": True} if asked == OFF else {"layer": str(trial["layer"]), "queries": asked}], key=lambda x: order.index(x["layer"]) if x["layer"] in order else 9)
    kept, measured_list = _measured(root, cfg, id_, package)
    was = layers(cfg, id_, package)   # (as saved: what the page lays a choice not saved yet over)
    sets: dict[str, list[list[str]]] = {"effect": in_effect(found) if found or not measured_list else [measured_list]}
    if measured_list:
        sets["measured"] = [measured_list]
    if trial and trial.get("layer"):
        sets["saved"] = in_effect(was) if was else [measured_list or list(PRESETS["defaults"])]
    for n in YEARS:   # (each choice of years, with the limited browsers and without: what it covers)
        sets[f"years:{n}:out"], sets[f"years:{n}:in"] = [years(n)], [years(n, True)]
    for x in found:
        if x.get("off"):
            continue
        sets["layer:" + x["layer"]] = [x["queries"]]
        shape = said(x["queries"])
        if shape["preset"] not in ("custom", "years"):   # (what each "leave out" costs this layer: its list with it and without)
            for key in LEAVE:
                sets[f"leave:{x['layer']}:{key}:in"] = [written(shape["preset"], [k for k in shape["leave"] if k != key], shape["also"])]
                sets[f"leave:{x['layer']}:{key}:out"] = [written(shape["preset"], [*[k for k in shape["leave"] if k != key], key], shape["also"])]
    for key, queries in PRESETS.items():
        sets["preset:" + key] = [queries]
    where = packages(root, folder)
    got = worked(sets, where)
    def cost(layer: str, key: str) -> dict:
        a = (got.get(f"leave:{layer}:{key}:in") or {}).get("coverage") or {}
        b = (got.get(f"leave:{layer}:{key}:out") or {}).get("coverage") or {}
        out = {}
        for r, _ in REGIONS:
            x, y = a.get(r), b.get(r)
            if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                out[r] = round(x - y, 1)
        return out

    return {"ready": bool(got), "why": "" if got else ("Node isn't installed" if not shutil.which("node") else "shown once the web tools are installed: their first run fetches them"),
            "regions": [{"id": r, "name": n} for r, n in REGIONS],
            "layers": [dict(x, said={"preset": "off", "leave": [], "also": []} if x.get("off") else said(x["queries"]), **(got.get("layer:" + x["layer"]) or {}),
                            leave={k: cost(x["layer"], k) for k in LEAVE}) for x in found],
            "none": not found, "effect": got.get("effect") or {}, "saved": got.get("saved") or got.get("effect") or {}, "unchecked": bool(found) and all(x.get("off") for x in found),
            "measured": dict(kept, coverage=(got.get("measured") or {}).get("coverage") or {}) if kept else None,
            "years": [{"n": n, "queries": years(n), "with": years(n, True), "coverage": (got.get(f"years:{n}:out") or {}).get("coverage") or {},
                       "coverage_with": (got.get(f"years:{n}:in") or {}).get("coverage") or {}} for n in YEARS],
            "limited": list(LIMITED.values()),
            "presets": [{"id": k, "name": PRESET_NAMES[k], "queries": q, "coverage": (got.get("preset:" + k) or {}).get("coverage") or {}} for k, q in PRESETS.items()],
            "leave": [{"id": k, "name": n, "query": q} for k, (n, q) in LEAVE.items()],
            "from": os.path.join(folder, "package.json") if folder and package else "",
            # (the usage data: caniuse-lite as installed with the tools — the project's own install, else callboard's)
            "data": dict(got.get("data:") or {}, own=bool(folder) and where == os.path.join(root, folder))}


def _measured(root: str, cfg, id_: str, package: dict) -> tuple[dict | None, list[str] | None]:
    """Where no layer names any browsers, what the code works in as it stands (measured only where the project has no
    callboard.toml): the measure kept, and its list of queries (None, None where there's none to go by)."""
    kept = measured(root, id_) if not layers(cfg, id_, package) and (cfg is None or cfg.defaults or cfg.local_only) else None
    return kept, (kept.get("queries") or years(kept["years"] or 1, kept["limited"])) if kept else None


def web_id(cfg) -> str:
    """The integration that runs the web checks (callboard tool webcheck: DHTML), whose browsers are the project's
    targets ("" where the project has none)."""
    return next((str(i["id"]) for i in (cfg.integrations(all_=True) if cfg is not None else []) if str(i.get("cmd") or "").split()[:3] == ["callboard", "tool", "webcheck"]), "")


# MDN's browser data, as installed beside Browserslist: what ``support`` reads how far a feature reaches from
BCD = "@mdn/browser-compat-data"


def support(root: str, cfg, features: dict[str, list[str]]) -> dict:
    """How far each feature of the web reaches (``features``: {name: [MDN paths, every one needed]}), against the
    project's target browsers (the web checks' integration's, ``web_id``; Browserslist's defaults where it has none):
    {"ready", "why" (why not), "targets": the target versions, "regions", "data" (the usage data's version and date),
    "features": {name: {"coverage": {region: % of people}, "without": {region: % whose browser MDN says lacks it},
    "missed": {region: % on a target version that lacks it}, "lacking": [target versions without it], "unknown": [target
    versions of a browser MDN has no data for], "targets": how many,
    "since": {browser: the version it's in from}, "error"}}}. Kept while the files it's read from are the same."""
    id_ = web_id(cfg)
    folder, package = package_of(root, cfg, id_) if id_ else ("", {})
    found = layers(cfg, id_, package) if id_ else []
    _, measured_list = _measured(root, cfg, id_, package) if id_ else (None, None)
    effect = in_effect(found) if found or not measured_list else [measured_list]
    where = packages(root, folder, (BCD,))
    if not where or not shutil.which("node"):
        return {"ready": False, "why": "Node isn't installed" if not shutil.which("node") else "shown once the web tools are installed: their first run fetches them",
                "targets": [], "regions": [{"id": r, "name": n} for r, n in REGIONS], "data": {}, "features": {}}
    from callboard import memo
    def work() -> dict:
        got = worked({"effect": effect}, where, support={"targets": "effect", "features": features})
        said = got.get("support:") or {}
        broke = (said.get("") or {}).get("error") or ("" if got else "the browser data couldn't be read")
        return {"ready": bool(said) and not broke, "why": broke, "targets": (got.get("effect") or {}).get("browsers") or [],
                "regions": [{"id": r, "name": n} for r, n in REGIONS], "data": got.get("data:") or {}, "features": {k: v for k, v in said.items() if k}}
    stamped = [os.path.join(where, "node_modules", name, "package.json") for name in ("browserslist", "caniuse-lite", BCD)]
    return memo.while_same(("browsers.support", where, json.dumps(effect), json.dumps(features, sort_keys=True)), stamped, work)


def package_of(root: str, cfg, id_: str) -> tuple[str, dict]:
    """The package.json the web checks read, as callboard/webcheck.py finds it: its folder from the project's root ([<id>]
    package, else the root's own, else dev's; "" with none) and what it says."""
    table = cfg.data.get(id_) if cfg is not None and isinstance(cfg.data.get(id_), dict) else {}
    named = str(table.get("package") or "").strip().rstrip("/")
    folder = named or next((f for f in (".", "dev") if os.path.isfile(os.path.join(root, f, "package.json"))), "")
    if not folder:
        return "", {}
    try:
        with open(os.path.join(root, folder, "package.json"), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return folder, {}
    return folder, got if isinstance(got, dict) else {}


# caniuse's names for the browsers, as a finding says them, to Browserslist's
AGENTS = {"ie": "ie", "edge": "edge", "firefox": "firefox", "chrome": "chrome", "safari": "safari", "opera": "opera", "ios safari": "ios_saf",
          "opera mini": "op_mini", "android browser": "android", "opera mobile": "op_mob", "chrome for android": "and_chr",
          "firefox for android": "and_ff", "uc browser for android": "and_uc", "samsung internet": "samsung", "qq browser": "and_qq",
          "baidu browser": "baidu", "kaios browser": "kaios", "blackberry browser": "bb", "ie mobile": "ie_mob"}
MISS_JS = re.compile(r'^\s*(?P<path>\S+?):\d+:\d+ - \w+: (?P<feature>.+?) is (?P<how>not supported) in (?P<who>.+?) \(ESLint compat/')
MISS = re.compile(r'^\s*(?P<path>\S+?):\d+:\d+ - \w+: Unexpected browser feature "(?P<feature>[^"]+)" is (?P<how>not supported|only partially supported) by (?P<who>.+?) \(Stylelint ')


# A finding's own words for what the browsers lack, by the rule that said it (Stylelint's, ESLint's compat, callboard's
# check of the pages): the feature, and who lacks it
LACKS = (re.compile(r'Unexpected browser feature "(?P<feature>[^"]+)" is (?:not supported|only partially supported) by (?P<who>.+)$'),
         re.compile(r"^(?P<feature>.+?) is not supported in (?P<who>.+)$"),
         re.compile(r"^(?P<feature>.+?) isn't in (?P<who>.+?)(?: \([\w.-]+\))?$"))
COMPAT_RULES = ("plugin/no-unsupported-browser-features", "compat/compat", "web-compat/compat")


def lacking(message: str) -> list[tuple[str, str]]:
    """The browser versions a compatibility finding names: [("safari", "15.4"), ("op_mini", "all")] — each browser at
    the newest version it says lacks the feature."""
    message = re.sub(r"\s*\(as the targets get it[^)]*\)$", "", message.strip())
    m = next((m for m in (r.search(message) for r in LACKS) if m), None)
    out = []
    for part in re.split(r",\s*(?=[A-Za-z])", m["who"]) if m else []:
        words = part.strip().split(" ")
        cut = next((n for n, w in enumerate(words) if w == "all" or w[:1].isdigit()), len(words))
        name, versions = " ".join(words[:cut]).lower(), " ".join(words[cut:])
        key = AGENTS.get(name) or (name if name in AGENTS.values() else None)
        newest = re.findall(r"\d+(?:\.\d+)*", versions)
        if key:
            out.append((key, "all" if "all" in versions or not newest else max(newest, key=lambda v: [int(x) for x in v.split(".")])))
    return out


def measure_file(root: str, id_: str) -> str:
    """Where an integration's measured browsers are kept: the project's cache."""
    return os.path.join(home.cache(root), f"browsers-{re.sub(r'[^A-Za-z0-9_-]', '_', id_)}.json")


def measure(messages: list[str], where: str, now: float | None = None) -> dict:
    """How far back the code works as it stands, from what a run against the widest list (``years(15, True)``) found the
    browsers lack: {"years": the most of YEARS with no browser released since lacking anything the code uses (0: not
    even a year), "held_by": the browser that sets it ("" where nothing does), "limited": whether the limited browsers
    lack nothing either, "findings": how many}."""
    import time
    failing: dict[str, str] = {}
    for text in messages:
        for key, v in lacking(text):
            was = failing.get(key)
            if was != "all" and (v == "all" or was is None or [int(x) for x in v.split(".")] > [int(x) for x in was.split(".")]):
                failing[key] = v
    full = {k: v for k, v in failing.items() if k not in LIMITED}
    asked = [f"{k} {v}" for k, v in full.items() if v != "all"]
    dates = (worked({}, where, asked).get("dates:") or {}) if asked else {}
    now = time.time() if now is None else now
    newest, by = 0.0, ""
    for k, v in full.items():
        t = now if v == "all" else float(dates.get(f"{k} {v}") or now)   # (every version, or one with no date: as if out today)
        if t > newest:
            newest, by = t, k
    age = (now - newest) / (365.25 * 86400) if full else float("inf")
    # what the code works in, said exactly: the widest list without each browser version found lacking — its share is the
    # one the page shows (the years are its plain words, rounded down to a choice; under a year still has a share)
    works = [*years(YEARS[0], True), *sorted(f"not {k} all" if v == "all" else f"not {k} <= {v}" for k, v in failing.items())]
    return {"years": next((n for n in YEARS if n < age), 0), "held_by": by, "every": failing.get(by) == "all",
            "limited": not any(k in LIMITED for k in failing), "findings": len(messages), "queries": works}


def measured(root: str, id_: str) -> dict | None:
    """The newest measure kept for that integration (None: no run has made one)."""
    try:
        with open(measure_file(root, id_), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) and isinstance(got.get("years"), int) else None


def misses(text: str) -> list[dict]:
    """What a run's output says the target browsers lack (Stylelint's browser-feature check, ESLint's compat), by feature and the browsers
    that lack it, the most found first: {"feature", "browsers": [{"name": "Opera Mini", "said": "Opera Mini all", "query":
    "not op_mini all"}], "count", "files"} — the query: what leaves those versions of that browser out."""
    groups: dict[tuple[str, str], dict] = {}
    for line in text.splitlines():
        m = MISS.match(line) or MISS_JS.match(line)
        if not m:
            continue
        g = groups.setdefault((m["feature"], m["who"]), {"feature": m["feature"], "partly": m["how"] != "not supported", "who": m["who"], "count": 0, "files": []})
        g["count"] += 1
        if m["path"] not in g["files"]:
            g["files"].append(m["path"])
    out = []
    for g in sorted(groups.values(), key=lambda x: -x["count"]):
        named = []
        for part in re.split(r",\s*(?=[A-Za-z])", g.pop("who")):
            words = part.strip().split(" ")
            cut = next((n for n, w in enumerate(words) if w == "all" or w[:1].isdigit()), len(words))
            name, versions = " ".join(words[:cut]), " ".join(words[cut:])
            key = AGENTS.get(name.lower()) or (name.lower() if name.lower() in AGENTS.values() else None)   # (ESLint's compat says the id: op_mini)
            newest = re.findall(r"\d+(?:\.\d+)*", versions)
            query = "" if not key else f"not {key} all" if "all" in versions or not newest else f"not {key} <= {max(newest, key=lambda v: [int(x) for x in v.split('.')])}"
            named.append({"name": name, "said": part.strip(), "versions": versions, "id": key or "", "query": query})
        out.append(dict(g, browsers=named))
    return out


def passes(found: list[dict], got_layers: list[dict], groups: list[dict], where: str) -> list[dict]:
    """For each thing the browsers lack (``misses``), what would clear it: each browser's "leave out" query, the layers
    that keep that browser (every one of them has to leave it out: a layer can't drop what another keeps), and what
    leaving it out costs in share (``cost``: {region: %})."""
    sets: dict[str, list[list[str]]] = {"now": in_effect(found)}
    for n, g in enumerate(groups):
        for m, b in enumerate(g["browsers"]):
            if b["query"]:
                sets[f"{n}:{m}"] = [[*q, b["query"]] for q in in_effect(found)]
    got = worked(sets, where)
    now = (got.get("now") or {}).get("coverage") or {}
    out = []
    for n, g in enumerate(groups):
        row = dict(g, browsers=[])
        for m, b in enumerate(g["browsers"]):
            after = (got.get(f"{n}:{m}") or {}).get("coverage") or {}
            keeps = [x["layer"] for x in got_layers if any(v.split(" ")[0] == b["id"] for v in x.get("browsers") or [])]
            row["browsers"].append(dict(b, kept_by=keeps, cost={r: round(now[r] - after[r], 1) for r in now if isinstance(now.get(r), (int, float)) and isinstance(after.get(r), (int, float))}))
        out.append(row)
    return out
