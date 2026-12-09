#!/usr/bin/env python3
"""Web Platform Updates: what the browsers and the standards' keepers have that's new since the last look, said once each as a
notice, so a header, a policy's directive or a browser feature that's new, or newly deprecated, is never missed. Callboard's
own check, run only on Callboard's own board ([integrations.browsernews] in its callboard.toml): no other project has it.

    python3 dev/browsernews.py              what's new since dev/browsernews.json, each a notice
    python3 dev/browsernews.py --snapshot   dev/browsernews.json taken again, once every item is answered

Three sources, each read as it is now and compared with the snapshot kept beside this script (dev/browsernews.json):

* MDN's browser data (@mdn/browser-compat-data, its newest on npm): every HTTP header and every part of one (a policy's
  directives, Permissions-Policy's features), each new one and each newly deprecated.
* The browser itself: what Chromium knows of Permissions-Policy, asked of Chromium (Playwright's, the page checks' own:
  document.featurePolicy.features()), each feature it knows now that it didn't.
* OWASP's Secure Headers lists: the headers it says to send (with their values) and to take away, each new one, and each
  value it now says otherwise.

An item is named as MDN names it under http.headers: "Content-Security-Policy", "Permissions-Policy.camera" (a feature
Chromium knows is named the same way, so one item is said once, whichever source has it). Each is a notice (information,
held at [browsernews]'s information level), with its support in Chrome, Firefox and Safari and its MDN page where MDN has
one, until callboard.toml answers it: [browsernews.answers] "<item>" = true where it's adopted (in the shared standard's
headers, or its lists of what isn't sent), or the words that say why it's left out. An answer that names nothing any
source knows is a warning; one that says neither, callboard.toml's error (the run can't say what's answered). --snapshot moves the snapshot on to today's, and refuses while any item is
unanswered (so nothing new is passed over); the answers stay, the record of what was decided.

A source that can't be read (no network, no npm, no browser) is said so, and the run isn't taken as clean: exit 2. Exit
codes are callboard/policy.py's, through checks.run (0 nothing new, 3 only notices, 4 warnings).
"""

import io
import json
import os
import re
import subprocess
import sys
import tarfile
import threading
from collections.abc import Callable

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: this is Callboard's own repository)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: Callboard, whose callboard.toml runs this)
from callboard import checks, policy  # noqa: E402 — the check tools' shared code; callboard.toml
from callboard.checks import Check, Finding, Outcome  # noqa: E402
from callboard.progress import counted  # noqa: E402 — the dev tools' words for a count

# What [browsernews] holds beyond a checks integration's own (callboard/policy.py own_settings: read from this text, never run)
SETTINGS = {"answers": policy.Setting("table", "each item the browsers' news has said, answered: true where it's adopted, else why it's left out")}

TOOL = "Web Platform Updates"
SNAPSHOT = os.path.join("dev", "browsernews.json")
BCD = "https://registry.npmjs.org/@mdn/browser-compat-data/latest"   # (its newest: data.json in the package's tarball)
OWASP = "https://raw.githubusercontent.com/OWASP/www-project-secure-headers/master/ci/"   # (owasp.org's old ci/ address answers 404 since its move)
BROWSERS = (("chrome", "Chrome"), ("firefox", "Firefox"), ("safari", "Safari"))
PROBE = """const { chromium } = require("playwright");
(async () => { const b = await chromium.launch(); const p = await b.newPage();
  const f = await p.evaluate(() => document.featurePolicy ? document.featurePolicy.features() : null);
  console.log(JSON.stringify({ version: b.version(), features: f })); await b.close(); })().catch((e) => { console.error(String(e)); process.exit(1); });"""


# ------------------------------------------------------------------ the sources, as they are now
def fetch_json(url: str) -> dict:
    """The JSON at that address."""
    return json.loads(checks.fetch(url))


def mdn_now() -> dict:
    """MDN's browser data, its newest: {"version", "items": {item: {"deprecated", "support", "url"}}}, every header and
    every part of one."""
    latest = fetch_json(BCD)
    with tarfile.open(fileobj=io.BytesIO(checks.fetch(latest["dist"]["tarball"]))) as t:
        got = t.extractfile("package/data.json")
        if got is None:
            raise OSError("the package has no data.json")
        data = json.load(got)
    return {"version": str(latest["version"]), "items": mdn_items(data["http"]["headers"])}


def mdn_items(headers: dict, prefix: str = "") -> dict:
    """Each header and part of one under MDN's http.headers, by its item name ("Permissions-Policy.camera")."""
    out = {}
    for name, node in headers.items():
        if name == "__compat" or not isinstance(node, dict):
            continue
        item = prefix + name
        compat = node.get("__compat") or {}
        out[item] = {"deprecated": bool((compat.get("status") or {}).get("deprecated")), "support": support(compat.get("support") or {}),
                     "url": str(compat.get("mdn_url") or "")}
        out.update(mdn_items(node, item + "."))
    return out


def support(said: dict) -> str:
    """Where it works, as MDN says: "Chrome 69, Firefox 149, Safari no"."""
    def one(entry) -> str:
        e = entry[0] if isinstance(entry, list) and entry else entry
        if not isinstance(e, dict):
            return "?"
        added = e.get("version_added")
        if added is False or added is None:
            return "no"
        word = "preview" if added == "preview" else "yes" if added is True else str(added).lstrip("≤")
        return word + (" (behind a flag)" if e.get("flags") else "") + (" (removed)" if e.get("version_removed") else "")
    return ", ".join(f"{label} {one(said.get(key))}" for key, label in BROWSERS)


def chromium_now() -> dict:
    """What Chromium (the page checks' Playwright) knows of Permissions-Policy: {"version", "features"}."""
    folder, why = checks.packages("pages")
    if not folder:
        raise OSError(why)
    got = subprocess.run(["node", "-e", PROBE], capture_output=True, text=True, timeout=120, cwd=ROOT,
                         env=dict(os.environ, NODE_PATH=os.path.join(folder, "node_modules")))
    if got.returncode != 0:
        lines = (got.stderr or got.stdout).strip().splitlines()
        raise OSError(f"Chromium couldn't be asked: {lines[-1] if lines else got.returncode}")
    said = json.loads(got.stdout.strip().splitlines()[-1])
    if not isinstance(said.get("features"), list):
        raise OSError("this Chromium has no document.featurePolicy to ask")
    return {"version": str(said["version"]), "features": sorted(str(f) for f in said["features"])}


def owasp_now() -> dict:
    """OWASP's Secure Headers lists: {"updated", "add": {header: value}, "remove": [header]}."""
    add, remove = fetch_json(OWASP + "headers_add.json"), fetch_json(OWASP + "headers_remove.json")
    return {"updated": str(add.get("last_update_utc") or ""), "add": {str(h["name"]): str(h.get("value") or "") for h in add["headers"]},
            "remove": sorted(str(h) for h in remove["headers"])}


SOURCES: dict[str, Callable[[], dict]] = {"mdn": mdn_now, "chromium": chromium_now, "owasp": owasp_now}


# ------------------------------------------------------------------ what's new
def snapshot_of(now: dict) -> dict:
    """What's kept of the sources as they are now (dev/browsernews.json): the names, never the words around them."""
    mdn = now["mdn"]
    return {"about": "Web Platform Updates' snapshot (dev/browsernews.py): what's new is said against this; --snapshot takes it again.",
            "mdn": {"version": mdn["version"], "known": sorted(mdn["items"]), "deprecated": sorted(k for k, v in mdn["items"].items() if v["deprecated"])},
            "chromium": now["chromium"], "owasp": now["owasp"]}


def news(was: dict, now: dict) -> dict[str, dict]:
    """Each item new since the snapshot, by its name: {"said": [what's new, by each source], "source": the first that
    said it (mdn, chromium, owasp)}. A source not read now (``now`` without it) says nothing."""
    out: dict[str, dict] = {}

    def put(item: str, source: str, said: str) -> None:
        got = out.setdefault(item, {"said": [], "source": source})
        got["said"].append(said)

    if "mdn" in now:
        kept = was.get("mdn") or {}
        known, gone = set(kept.get("known") or []), set(kept.get("deprecated") or [])
        for item, v in sorted(now["mdn"]["items"].items()):
            if item not in known:
                put(item, "mdn", "new in MDN's browser data" + (", deprecated already" if v["deprecated"] else ""))
            elif v["deprecated"] and item not in gone:
                put(item, "mdn", "newly deprecated in MDN's browser data")
    if "chromium" in now:
        known = set((was.get("chromium") or {}).get("features") or [])
        for f in now["chromium"]["features"]:
            if f not in known:
                put(f"Permissions-Policy.{f}", "chromium", f"new in Chromium {now['chromium']['version']}'s Permissions-Policy")
    if "owasp" in now:
        kept = was.get("owasp") or {}
        sent, taken = kept.get("add") or {}, set(kept.get("remove") or [])
        for h, value in sorted(now["owasp"]["add"].items()):
            if h not in sent:
                put(h, "owasp", "new in OWASP's headers to send")
            elif value != sent[h]:
                put(h, "owasp", f"OWASP now says to send {value!r}")
        for h in now["owasp"]["remove"]:
            if h not in taken:
                put(h, "owasp", "new in OWASP's headers to take away")
    return out


def known_now(now: dict) -> set[str]:
    """Every item a source read now knows: what an answer may name."""
    out = set((now.get("mdn") or {}).get("items") or {})
    out |= {f"Permissions-Policy.{f}" for f in (now.get("chromium") or {}).get("features") or []}
    out |= set((now.get("owasp") or {}).get("add") or {}) | set((now.get("owasp") or {}).get("remove") or [])
    return out


def answers() -> dict[str, bool | str]:
    """callboard.toml's [browsernews.answers], {} where there are none."""
    rules = checks.levels("browsernews")
    return rules.entries("answers") if rules is not None else {}


def answers_line(item: str) -> int:
    """The line of callboard.toml that answers that item (0 where none does): where a finding about it points."""
    try:
        with open(os.path.join(ROOT, policy.FILE), encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                if re.match(rf'\s*"?{re.escape(item)}"?\s*=', line):
                    return n
    except OSError:
        pass
    return 0


def notice(item: str, got: dict, now: dict) -> Finding:
    """One item's notice: what's new of it, its support and its MDN page, and how to answer it."""
    mdn = ((now.get("mdn") or {}).get("items") or {}).get(item) or {}
    where = mdn.get("url") or "no MDN page for it yet"
    said = "; ".join(got["said"])
    return Finding(TOOL, SNAPSHOT, 0, 0, "information",
                   f"{item}: {said}. Support: {mdn.get('support') or 'not in MDN\'s data yet'}. {where}. Answer it in {policy.FILE}: "
                   f'[browsernews.answers] "{item}" = true where it\'s adopted, or why it\'s left out', got["source"])


# ------------------------------------------------------------------ the run
class Look:
    """The sources read once a run (each check asks for them; the first to ask reads them all, the rest wait)."""

    def __init__(self, sources: dict[str, Callable[[], dict]] | None = None, snapshot: str = ""):
        """A look at those sources (SOURCES), against the snapshot there (SNAPSHOT, from the project's root)."""
        self.sources = sources or SOURCES
        self.path = snapshot or os.path.join(ROOT, SNAPSHOT)
        self.lock = threading.Lock()
        self.done = False
        self.now: dict = {}
        self.why: dict[str, str] = {}
        self.was: dict = {}
        self.missing = ""

    def read(self) -> None:
        """Each source read, and the snapshot: once."""
        with self.lock:
            if self.done:
                return
            self.done = True
            try:
                with open(self.path, encoding="utf-8") as fh:
                    self.was = json.load(fh)
            except (OSError, ValueError) as e:
                self.missing = f"{SNAPSHOT} can't be read ({e}): take one with python3 dev/browsernews.py --snapshot"
            for name, get in self.sources.items():
                try:
                    self.now[name] = get()
                except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as e:
                    self.why[name] = f"couldn't be read: {e}"

    def news(self) -> dict[str, dict]:
        """What's new, every source read."""
        self.read()
        return news(self.was, self.now)


def source_check(look: Look, name: str, title: str, fact: Callable[[dict], str]) -> Outcome:
    """One source's part: each item it says first that isn't answered, a notice."""
    look.read()
    if look.missing:
        return Outcome(title, "", None, look.missing)
    if name in look.why:
        return Outcome(title, "", None, f"{title} {look.why[name]}")
    try:
        said = answers()
    except policy.ConfigError as e:
        return Outcome(title, "", None, f"{policy.FILE}: {e}")
    found = [notice(item, got, look.now) for item, got in look.news().items() if got["source"] == name and item not in said]
    return Outcome(title, "", found, facts=[f"{fact(look.now[name])}: {counted(len(found), 'item')} new"])


def answers_check(look: Look) -> Outcome:
    """The answers: each names an item a source knows, and says something."""
    look.read()
    try:
        said = answers()
    except policy.ConfigError as e:
        return Outcome("Answers", "", None, f"{policy.FILE}: {e}")
    if look.why or look.missing:   # (an item a source that wasn't read knows isn't one to call unknown)
        return Outcome("Answers", "", [], facts=[f"{counted(len(said), 'answer')} (not checked: a source wasn't read)"])
    known = known_now(look.now)
    found = [Finding(TOOL, policy.FILE, answers_line(item), 0, "warning",
                     f'[browsernews.answers] "{item}": no source knows it (MDN names a header and its parts as "Permissions-Policy.camera")', "unknown")
             for item in sorted(said) if item not in known]
    return Outcome("Answers", "", found, facts=[counted(len(said), "answer")])


def checks_of(look: Look) -> list[Check]:
    """The run's checks: each source, then the answers."""
    return [Check("MDN", lambda: source_check(look, "mdn", "MDN", lambda m: f"MDN's browser data {m['version']}")),
            Check("Chromium", lambda: source_check(look, "chromium", "Chromium", lambda c: f"Chromium {c['version']}")),
            Check("OWASP", lambda: source_check(look, "owasp", "OWASP", lambda o: f"OWASP's lists of {o['updated'][:10]}")),
            Check("Answers", lambda: answers_check(look))]


def take_snapshot(look: Look) -> int:
    """``--snapshot``: the snapshot taken again, once every source is read and every item answered (2 and why, else)."""
    look.read()
    if look.why:
        print("\n".join(f"{n}: {w}" for n, w in look.why.items()) + "\nThe snapshot wasn't taken: every source has to be read.")
        return 2
    said = answers() if not look.missing else {}
    open_ = sorted(item for item in look.news() if item not in said)
    if open_ and not look.missing:
        print(f"{counted(len(open_), 'item')} not answered yet, so the snapshot wasn't taken (it would pass them over): "
              f"answer each in {policy.FILE}'s [browsernews.answers] first: " + ", ".join(open_))
        return 1
    with open(look.path, "w", encoding="utf-8") as fh:
        json.dump(snapshot_of(look.now), fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    print(f"{SNAPSHOT} taken: MDN's browser data {look.now['mdn']['version']}, Chromium {look.now['chromium']['version']}, "
          f"OWASP's lists of {look.now['owasp']['updated'][:10]}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """What's new, said; or with --snapshot, the snapshot taken again."""
    look = Look()
    if "--snapshot" in (argv or []):
        return take_snapshot(look)
    return checks.run(checks_of(look), bar="browsernews")


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "python3 dev/browsernews.py", options=("--snapshot",))
    sys.exit(main(sys.argv[1:]) if _rc is None else _rc)
