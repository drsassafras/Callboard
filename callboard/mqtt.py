#!/usr/bin/env python3
"""MQTT Conformance: a project that speaks MQTT (a client, a broker, or a bridge that is both) held to the OASIS MQTT
standard it speaks, as one integration (the catalogue's MQTT Conformance, id ``mqtt``), held to the rules callboard.toml
gives it at each gate like any check.

    callboard tool mqtt [check]    every numbered rule of the standard that binds the project, as its tests stand
    callboard tool mqtt list       each of those rules and how it stands (tested, failing, untested, not applicable)
    callboard tool mqtt spec       the standard itself, checked: what OASIS has published against callboard/mqtt.toml —
                                   a new version, a new stage (an errata), a statement added, dropped or reworded is
                                   said (Callboard's own board runs it: MQTT Spec Updates); --fresh asks again today

The standard's rules are data (callboard/mqtt.toml): every mandatory normative statement of MQTT 3.1.1 and of MQTT 5.0
("[MQTT-x.x.x-y]": the specification's own numbers), who each binds (the client, the server, both) and the features it's
about. What the project is, is found, nothing to set up:

* its MQTT sources: the code (never the tests) that builds the protocol itself (the protocol name, MQTT as a string
  of its own, beside the packets' type bytes) or uses an MQTT library (paho-mqtt, aiomqtt, gmqtt, MQTT.js, rumqttc, MQTTnet; a broker's: amqtt,
  mochi-mqtt, aedes, rumqttd) — [mqtt] sources names them where that's wrong;
* its role: a client where it connects, a server where it answers connections, a bridge where it does both, held to
  both ([mqtt] role);
* the versions it speaks: what its sources say ("MQTT 3.1.1", "MQTT 5.0", MQTTv5) and what its tests cite; where
  neither says, 3.1.1 ([mqtt] versions);
* the features it uses (a last will, a login, subscriptions, QoS 1 or 2, a kept session, topic aliases…): each by its
  pattern in the sources (callboard/mqtt.toml's [feature.<name>] uses). A rule about a feature a client doesn't use
  doesn't apply to it; [mqtt] features names the ones in use that the pattern doesn't find. A broker is held to them all.

Where a library builds the packets, their layout is the library's to keep: the project is held to the rules that are
the application's either way (callboard/mqtt.toml's ``app``: topic names and filters, the client identifier, the QoS
and RETAIN it asks for).

A rule is shown by a test that cites it: its number in the test's docstring, its body or a comment just above it. The two versions give the same numbers to different rules, so a citation says which it means: [MQTT-3.1.2-2] is
3.1.1's, [MQTT5-3.1.2-2] is 5.0's; [MQTT-3.1.2-13, -15] cites two of one section. Each rule that binds the project is a
requirement:

* tested: a test cites it, and wasn't among the tests that failed the last time they ran (what the Unit Tests saved);
* failing (``failing``): a test that cites it failed;
* untested (``untested``): no test cites it (cited in the code alone is said so: the code says it follows the rule,
  nothing shows it);
* not applicable: about a feature the project doesn't use (found), or answered in callboard.toml with why —
  [mqtt.answers] "MQTT5-3.3.4-6" = "why", or a whole feature's rules: qos = "why". An answer with no reason is said
  (``no_reason``); a test that cites a rule counts whatever is answered.

A citation or an answer that names no rule of the standard is said too (``unknown``).

A client that speaks two versions falls back to the older where a broker refuses the newer: no numbered rule, so
callboard's own requirements (callboard/mqtt.toml's [[fallback]]: the refusal recognised, the retry on a new connection,
only the older version's packets after it), each shown by a test marked "# mqtt: fallback <id>" ("# mqtt: fallback"
alone: all of them); one with no test is said (``fallback``).

And a version of the standard newer than the ones the project speaks is said once (``news``), until callboard.toml
answers it: [mqtt.answers] "5.0" = true once the project speaks it, or the words that say why it stays where it is.

Reported through the common code every check tool uses (callboard/checks.py's run): a requirement for each rule, its
bar counting the ones met.
"""

from __future__ import annotations

import ast
import html
import json
import os
import re
import sys
import time
import tomllib
from collections.abc import Callable

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import policy  # noqa: E402 — the rules (callboard.toml)

ID = "mqtt"   # (the catalogue's entry: callboard/catalog.toml's [mqtt])
NAME = "MQTT Conformance"
ROLES = ("client", "server", "bridge")
KINDS = ("failing", "untested", "no_reason", "unknown", "fallback", "news")
SCHEMA = policy.Schema("mqtt", NAME, {
    "role": policy.Setting("text", "what the project is to MQTT: a client, a server (a broker), or a bridge that is both; not set: found in its code",
                           choices=(("client", "Client", "Client", "it connects to a broker: the client's rules"), ("server", "Server", "Server", "it answers connections: the server's rules"),
                                    ("bridge", "Bridge", "Bridge", "it does both: held to both")), unset="Found in the code"),
    "versions": policy.Setting("list", "the versions of the standard the project speaks (3.1.1, 5.0); not set: what its MQTT sources say and its tests cite"),
    "sources": policy.Setting("list", "the files that speak MQTT, from the project's root; not set: the code that builds the protocol or uses an MQTT library"),
    "features": policy.Setting("list", "features of the standard the project uses that its code doesn't show (callboard/mqtt.toml's: will, login, session, subscribe, unsubscribe, qos…)"),
    "answers": policy.Setting("table", "a rule (\"MQTT-3.1.2-9\", \"MQTT5-3.3.4-6\") or a feature's rules (qos) that don't apply here, with why; a newer version of the standard (\"5.0\"): true once spoken, or why not"),
    "failing": policy.Setting("level", "a rule of the standard whose test failed the last time the tests ran", label="A rule's test fails"),
    "untested": policy.Setting("level", "a rule of the standard that binds the project and that no test cites", label="A rule has no test"),
    "no_reason": policy.Setting("level", "a rule or a feature answered as not applying, with no words that say why", label="An answer has no reason"),
    "unknown": policy.Setting("level", "a citation or an answer that names no rule of the standard, or a version callboard has no rules for",
                              label="A citation or an answer names no rule"),
    "fallback": policy.Setting("level", "for a client that speaks two versions: a requirement of falling back to the older that no test shows", label="The fallback has no test"),
    "news": policy.Setting("level", "a version of the standard newer than the ones the project speaks, not yet answered", label="A newer version of the standard"),
}, "A project that speaks MQTT held to the OASIS standard it speaks: each numbered rule that binds it shown by a test that cites it.")
BAR = "mqtt"
MET = "rules met"

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "mqtt.toml"), "rb") as _fh:
    CATALOG: dict = tomllib.load(_fh)
SPECS: dict[str, dict] = CATALOG["spec"]         # (each version: its title, page, folder, stages, level and citation prefix)
FEATURES: dict[str, dict] = CATALOG["feature"]   # (each feature: its title, the pattern of its use, what's said where it isn't used)
FALLBACK: list[dict] = CATALOG["fallback"]       # (what a client of two versions is held to, falling back)
RULES: list[dict] = CATALOG["rule"]              # (every statement: spec, id, target, features, app, says)
PREFIX = {s["prefix"]: v for v, s in SPECS.items()}   # (MQTT: 3.1.1's, MQTT5: 5.0's)

SKIPPED = (".git", ".venv", "venv", "node_modules", "__pycache__", "vendor", "dist", "build", ".tox")   # (folders nothing here reads)
CODE = (".py", ".js", ".mjs", ".cjs", ".ts", ".go", ".rs", ".java", ".kt", ".c", ".h", ".cc", ".cpp", ".cs", ".rb", ".swift")
BIG = 2 * 1024 * 1024   # (a source past this isn't read: no source that speaks MQTT is; a test file is read whatever its size)
# A library that speaks MQTT for the project, by how its use reads in the code: a client's, a server's.
CLIENT_LIBS = {"paho-mqtt": r"""(?m)^\s*(?:import|from)\s+paho\.mqtt\b|^\s*import\s+org\.eclipse\.paho\b|"github\.com/eclipse/paho(?:\.mqtt)?\.golang""",
               "aiomqtt": r"(?m)^\s*(?:import|from)\s+(?:aiomqtt|asyncio_mqtt)\b", "gmqtt": r"(?m)^\s*(?:import|from)\s+gmqtt\b",
               "MQTT.js": r"""(?:require\(\s*|from\s+)["']mqtt["']""", "rumqttc": r"(?m)^\s*use\s+rumqttc\b", "MQTTnet": r"(?m)^\s*using\s+MQTTnet\b"}
SERVER_LIBS = {"amqtt": r"(?m)^\s*(?:import|from)\s+(?:amqtt|hbmqtt)\.broker\b", "mochi-mqtt": r""""github\.com/mochi-mqtt/server""",
               "aedes": r"""(?:require\(\s*|from\s+)["']aedes["']""", "rumqttd": r"(?m)^\s*use\s+rumqttd\b"}
# Code that builds the protocol itself: the protocol name as a string of its own, beside the packets' type bytes — a
# client's (CONNECT's with PINGREQ's or DISCONNECT's), a server's (CONNACK's, in code that takes connections:
# a client reads a CONNACK too, so the byte alone says nothing).
PROTOCOL_NAME = r"""["'](?:\\x00\\x04)?MQTT["']"""
OWN_CLIENT = (r"\b0x10\b", r"\b0x[CcEe]0\b")
OWN_SERVER = (r"\b0x20\b", r"\.listen\(|\.accept\(|\bstart_server\(|\bcreateServer\(|\bnet\.Listen\(|\bTcpListener\b|\bServerSocket\b")
SAYS = {"3.1.1": r"MQTT[\s_-]*(?:v|version\s*)?3[._]1[._]1|MQTTv311", "5.0": r"MQTT[\s_-]*(?:v|version\s*)?5(?:[._]0)?\b|MQTTv5\b|MQTT5\b"}


# ---------------------------------------------------------------- the project: what speaks MQTT, and how
def _text(path: str, most: int | None = BIG) -> str:
    """A file's text, "" where it can't be read (or it's past ``most``: BIG for a source; None, any size)."""
    try:
        if most is not None and os.path.getsize(path) > most:
            return ""
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def is_test(rel: str) -> bool:
    """Whether that file (from the project's root) is one of its tests', or beside them: never a source that speaks MQTT."""
    parts = rel.split("/")
    base = parts[-1]
    return (any(p in ("tests", "test", "testing", "spec", "__tests__", "testdata") for p in parts[:-1]) or base.startswith(("test_", "conftest."))
            or bool(re.search(r"(_test|\.test|\.spec)\.\w+$", base)))


def files_of(root: str) -> list[str]:
    """The project's code files, from its root, in order of their names."""
    out = []
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED and not d.startswith("."))
        out += [os.path.relpath(os.path.join(dirpath, n), root).replace(os.sep, "/") for n in sorted(names) if n.endswith(CODE)]
    return out


def speaks(text: str) -> dict[str, str]:
    """How a file's text speaks MQTT: {"client": with what, "server": with what} — a library's name, or "its own code"
    where it builds the protocol itself; {} where it doesn't."""
    out = {}
    if "mqtt" not in text.lower():
        return out
    own = bool(re.search(PROTOCOL_NAME, text))
    for role, libs, sign in (("client", CLIENT_LIBS, OWN_CLIENT), ("server", SERVER_LIBS, OWN_SERVER)):
        lib = next((name for name, pat in libs.items() if re.search(pat, text)), "")
        if lib:
            out[role] = lib
        elif own and all(re.search(p, text) for p in sign):
            out[role] = "its own code"
    return out


def sources(root: str, named: list[str] | None = None, files: list[str] | None = None) -> dict[str, dict[str, str]]:
    """The project's MQTT sources: {the file, from its root: how it speaks MQTT (``speaks``)}. ``named``: the files
    callboard.toml says they are ([mqtt] sources), each taken as it is; else every code file that isn't a test's
    (``files``: the project's, where they're already listed)."""
    if named:
        return {rel: speaks(_text(os.path.join(root, rel))) for rel in named if os.path.isfile(os.path.join(root, rel))}
    out = {}
    for rel in files if files is not None else files_of(root):
        if rel.endswith(CODE) and not is_test(rel):
            how = speaks(_text(os.path.join(root, rel)))
            if how:
                out[rel] = how
    return out


def role_of(found: dict[str, dict[str, str]]) -> str:
    """The project's role, of its sources: client, server, bridge (both); "" where nothing says."""
    has = {r for how in found.values() for r in how}
    return "bridge" if has >= {"client", "server"} else next(iter(has), "")


def own_code(found: dict[str, dict[str, str]]) -> bool:
    """Whether the project builds the protocol itself somewhere (not a library's packets alone)."""
    return any(w == "its own code" for how in found.values() for w in how.values())


def said_versions(text: str) -> list[str]:
    """The versions of the standard a text names, in the catalogue's order."""
    return [v for v in SPECS if re.search(SAYS.get(v, r"(?!)"), text, re.I)]


def used(text: str, forced: list[str] | None = None) -> dict[str, bool]:
    """Each feature of the catalogue, and whether the sources' text uses it (its pattern there, or named in ``forced``)."""
    return {name: name in (forced or []) or bool(re.search(f["uses"], text)) for name, f in FEATURES.items()}


# ---------------------------------------------------------------- the tests: what each cites
CITE = re.compile(r"\b(MQTT5?)-(\d+\.\d+\.\d+)-(\d+)((?:\s*,\s*-\d+)*)")   # ([MQTT-3.1.2-13, -15]: two rules of one section)
MARK = re.compile(r"(?:#|//)\s*mqtt:\s*fallback\b[ \t]*([a-z0-9-]*)", re.I)        # (# mqtt: fallback refusal; alone: every requirement)
OTHER_TEST = re.compile(r"""^[ \t]*(?:func\s+(Test\w+)|(?:it|test)\(\s*["'`](.+?)["'`]|(?:public\s+)?(?:async\s+)?(?:void|fn|def)\s+(test\w+))""", re.M)


def cites(text: str) -> list[tuple[str, int]]:
    """The rules a text cites: (the rule as it's cited — "MQTT-3.1.2-13", "MQTT5-3.3.2-1" —, the line it's on), each once."""
    out: list[tuple[str, int]] = []
    for m in CITE.finditer(text):
        line = text.count("\n", 0, m.start()) + 1
        for n in [m.group(3), *re.findall(r"-(\d+)", m.group(4))]:
            key = f"{m.group(1)}-{m.group(2)}-{n}"
            if key not in [k for k, _ in out]:
                out.append((key, line))
    return out


def python_tests(node: ast.AST, within: str = "") -> list[tuple[str, int, int]]:
    """A Python file's tests, of its syntax tree: (its name, its class's before it — "Class.test_x" —, the second line
    above it or its first decorator, its last line) for each function named test…, in a class or not."""
    out: list[tuple[str, int, int]] = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.ClassDef):
            out += python_tests(child, child.name)
        elif isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef) and child.name.startswith("test"):
            first = min([child.lineno, *(d.lineno for d in child.decorator_list)])
            out.append((f"{within}.{child.name}" if within else child.name, max(first - 2, 1), child.end_lineno or child.lineno))
    return out


def tests_of(root: str) -> list[dict]:
    """The project's tests that say something of MQTT: {"file", "name" (its class's before it, where it has one:
    "Class.test_x"), "line", "cites": [(rule, line)], "marks": [a fallback requirement's id, "" for all of them]}. A
    Python test is its function, with the two lines above it (where a comment may mark it); a test of another language,
    its file from that test's line to the next one's."""
    out = []
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED and not d.startswith("."))
        for n in sorted(names):
            rel = os.path.relpath(os.path.join(dirpath, n), root).replace(os.sep, "/")
            if not (n.endswith(CODE) and is_test(rel)):
                continue
            text = _text(os.path.join(dirpath, n), None)   # (a project's tests can grow past BIG: their citations still count)
            if not (CITE.search(text) or MARK.search(text)):
                continue
            lines = text.splitlines()
            parts: list[tuple[str, int, int]] = []   # (a test's name, its first line, its last)
            if n.endswith(".py"):
                try:
                    parts = python_tests(ast.parse(text))
                except (SyntaxError, ValueError):
                    continue
            else:
                starts = [(next(g for g in m.groups() if g), text.count("\n", 0, m.start()) + 1) for m in OTHER_TEST.finditer(text)]
                parts = [(name, max(at - 2, 1), (starts[i + 1][1] - 3 if i + 1 < len(starts) else len(lines))) for i, (name, at) in enumerate(starts)]
            for name, first, last in parts:
                body = "\n".join(lines[first - 1:last])
                found = [(key, first + at - 1) for key, at in cites(body)]
                marks = [m.group(1).lower() for m in MARK.finditer(body)]
                if found or marks:
                    out.append({"file": rel, "name": name, "line": first, "cites": found, "marks": marks})
    return out


def failed_tests(root: str) -> list[str]:
    """The tests that failed the last time they ran, by the names their runner gave them (what callboard/unittests.py
    keeps in the project's cache: test-failed.json); none where none is kept."""
    from callboard import home
    try:
        with open(os.path.join(home.cache(root), "test-failed.json"), encoding="utf-8") as fh:
            kept = json.load(fh)
    except (OSError, ValueError):
        return []
    return [str(x) for x in kept] if isinstance(kept, list) else []


def fails(test: dict, failed: list[str]) -> bool:
    """Whether that test is among the failed ones: its name ends one of theirs (unittest's "tests.test_x.Class.test_y",
    pytest's "tests/test_x.py::Class::test_y")."""
    cls, _, name = test["name"].rpartition(".")
    return any(re.search(rf"(?:^|[.:]){re.escape(name)}(?:\[.*\])?$", f) and (not cls or cls in re.split(r"[.:]+", f)) for f in failed)


# ---------------------------------------------------------------- the project, held to the standard
def key_of(rule: dict) -> str:
    """A rule as a test cites it: its spec's prefix in place of the specification's own ("MQTT5-3.1.2-2" for 5.0's)."""
    return SPECS[rule["spec"]]["prefix"] + "-" + rule["id"].partition("-")[2]


def by_key() -> dict[str, dict]:
    """Every rule of the catalogue, by how it's cited."""
    return {key_of(r): r for r in RULES}


def binds(rule: dict, role: str, own: bool) -> bool:
    """Whether a rule is the project's to keep at all: its target the project's role (a bridge: every one), and, where
    a library builds the packets, one of the application's own."""
    if rule["target"] != "both" and role != "bridge" and rule["target"] != role:
        return False
    return own or role != "client" or bool(rule.get("app"))


class Project:
    """A project as MQTT Conformance reads it: its sources, role, versions and features, its tests' citations, and how
    each rule that binds it stands."""

    def __init__(self, root: str, role: str = "", versions: list[str] | None = None, named: list[str] | None = None,
                 features: list[str] | None = None, answers: dict[str, bool | str] | None = None):
        """The project at ``root``, read; what callboard.toml says of it ([mqtt] role, versions, sources, features,
        answers) in place of what's found."""
        self.root = root
        self.sources = sources(root, named)
        self.text = "\n".join(_text(os.path.join(root, rel)) for rel in self.sources)
        self.role = role or role_of(self.sources)
        self.own = own_code(self.sources) or (bool(named) and not any(self.sources.values()))
        self.tests = tests_of(root) if self.sources else []
        cited = {PREFIX[key.split("-")[0]] for t in self.tests for key, _ in t["cites"]}
        self.versions = [v for v in (versions or [])] or [v for v in SPECS if v in said_versions(self.text) or v in cited] or list(SPECS)[:1]
        self.features = used(self.text, features)
        self.answers = dict(answers or {})
        self.failed = failed_tests(root) if self.tests else []
        self.code_cites = {key for key, _ in cites(self.text)}

    def unused(self, rule: dict) -> str:
        """Why a rule doesn't apply here: about features a client doesn't use (what's said of the first); "" it applies."""
        feats = rule["features"]
        if self.role != "client" or not feats or any(self.features.get(f) for f in feats):
            return ""
        return FEATURES[feats[0]]["unused"]

    def answered(self, rule: dict) -> tuple[str, bool | str | None]:
        """What callboard.toml answers of a rule: (the answer's key, its value) — the rule's own, else one of its
        features' (a feature answered with words: its rules don't apply); ("", None) nothing."""
        key = key_of(rule)
        if key in self.answers:
            return key, self.answers[key]
        for f in rule["features"]:
            if isinstance(self.answers.get(f), str):
                return f, self.answers[f]
        return "", None

    def review(self) -> list[dict]:
        """Each rule that binds the project, in the standard's order, version by version: {"key", "rule", "state"
        (tested, failing, untested, na: about a feature not used, answered: not applying, with why, no_reason),
        "tests": the ones that cite it, "note": what's said of it, "file", "line": where to look}."""
        out = []
        citing: dict[str, list[dict]] = {}
        for t in self.tests:
            for key, _ in t["cites"]:
                citing.setdefault(key, []).append(t)
        for rule in RULES:
            if rule["spec"] not in self.versions or not binds(rule, self.role, self.own):
                continue
            key = key_of(rule)
            tests = citing.get(key, [])
            entry = {"key": key, "rule": rule, "tests": tests, "note": "", "file": "", "line": 0}
            bad = [t for t in tests if fails(t, self.failed)]
            ans_key, ans = self.answered(rule)
            if bad:
                entry.update(state="failing", note=f"its test failed: {bad[0]['name']}", file=bad[0]["file"], line=bad[0]["line"])
            elif tests:
                entry.update(state="tested", note=f"shown by {tests[0]['name']}" + (f" and {len(tests) - 1} more" if len(tests) > 1 else ""),
                             file=tests[0]["file"], line=tests[0]["line"])
            elif ans_key and isinstance(ans, str) and ans.strip():
                entry.update(state="answered", note=ans.strip())
            elif ans_key:
                entry.update(state="no_reason", note=f'[mqtt.answers] "{ans_key}" says it doesn\'t apply, with no words that say why')
            elif self.unused(rule):
                entry.update(state="na", note=self.unused(rule))
            else:
                where = next((rel for rel in self.sources if key in [k for k, _ in cites(_text(os.path.join(self.root, rel)))]), "")
                entry.update(state="untested", note="the code cites it, no test does" if where else "no test cites it", file=where or next(iter(self.sources), ""))
            out.append(entry)
        return out

    def falls_back(self) -> bool:
        """Whether the fallback's requirements apply: a client (or a bridge) that speaks more than one version."""
        return self.role in ("client", "bridge") and len(self.versions) > 1

    def fallback(self) -> list[dict]:
        """Each requirement of falling back: {"id", "asks", "tests": the ones marked as showing it, "state" (tested,
        failing, untested)}; none where the project speaks one version."""
        out = []
        for req in FALLBACK if self.falls_back() else []:
            tests = [t for t in self.tests if req["id"] in t["marks"] or "" in t["marks"]]
            bad = [t for t in tests if fails(t, self.failed)]
            out.append({"id": req["id"], "asks": req["asks"], "tests": tests, "state": "failing" if bad else "tested" if tests else "untested",
                        "file": (bad or tests or [{"file": ""}])[0]["file"], "line": (bad or tests or [{"line": 0}])[0]["line"]})
        return out

    def odd(self) -> list[tuple[str, str, str, int]]:
        """What names no rule: (what's wrong, its kind — unknown or no_reason —, the file, the line) for each citation
        of a number its version doesn't have, each mark of a fallback requirement there isn't, each version callboard
        has no rules for, and each answer that names nothing (or a feature's, with no reason)."""
        known, out = by_key(), []
        ids = [r["id"] for r in FALLBACK]
        for t in self.tests:
            for key, line in t["cites"]:
                if key not in known:
                    spec = SPECS[PREFIX[key.split("-")[0]]]
                    out.append((f"[{key}] in {t['name']}: {spec['title']} has no such rule", "unknown", t["file"], line))
            out += [(f'"# mqtt: fallback {m}" on {t["name"]}: not a requirement of the fallback ({", ".join(ids)})', "unknown", t["file"], t["line"]) for m in t["marks"] if m and m not in ids]
        out += [(f"[mqtt] versions: callboard has no rules for MQTT {v} ({', '.join(SPECS)})", "unknown", policy.FILE, 0) for v in self.versions if v not in SPECS]
        for name, value in self.answers.items():
            if name in known or name in SPECS:
                continue   # (a rule's: said with the rule; a version's: the news')
            if name not in FEATURES:
                out.append((f'[mqtt.answers] "{name}" names no rule ("MQTT-3.1.2-9", "MQTT5-3.3.4-6"), feature ({", ".join(FEATURES)}) or version of the standard', "unknown", policy.FILE, 0))
            elif not (isinstance(value, str) and value.strip()):
                out.append((f'[mqtt.answers] {name} says its rules don\'t apply, with no words that say why', "no_reason", policy.FILE, 0))
        return out

    def news(self) -> list[tuple[str, str]]:
        """Each version of the standard newer than the ones the project speaks and not answered: (the version, what's said)."""
        order = list(SPECS)
        spoken = [order.index(v) for v in self.versions if v in order]
        out = []
        for v in order[max(spoken, default=-1) + 1:] if spoken else []:
            ans = self.answers.get(v)
            if ans is True or (isinstance(ans, str) and ans.strip()):
                continue
            s = SPECS[v]
            out.append((v, f"{s['title']} (an OASIS Standard since {s['standard']}) is newer than what this project speaks (MQTT {', '.join(self.versions)}): "
                           f'answer it in {policy.FILE}, [mqtt.answers] "{v}" = true once it\'s spoken, or the words that say why not'))
        return out


def short(text: str, most: int = 150) -> str:
    """A rule's words, cut to a line."""
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0] + "…"


# ---------------------------------------------------------------- the command
def _settings() -> tuple[str, policy.Rules | None]:
    """The project here and MQTT Conformance's rules for it: ("", None) outside a project."""
    from callboard import checks
    found = policy.find_file()
    if not found:
        return "", None
    return os.path.dirname(os.path.realpath(found)), checks.levels(ID)


def project(root: str, rules: policy.Rules | None) -> Project:
    """The project at ``root``, read as its rules say ([mqtt] role, versions, sources, features, answers)."""
    if rules is None:
        return Project(root)
    role = rules.text("role").strip().lower()
    if role and role not in ROLES:
        raise policy.ConfigError(f"[{rules.id}] role = {role!r}: one of {', '.join(ROLES)}")
    feats = rules.items("features")
    odd = [f for f in feats if f not in FEATURES]
    if odd:
        raise policy.ConfigError(f"[{rules.id}] features: {', '.join(odd)} isn't a feature of callboard/mqtt.toml ({', '.join(FEATURES)})")
    return Project(root, role, [str(v) for v in rules.items("versions")], rules.items("sources"), feats, rules.entries("answers"))


def check() -> int:
    """``callboard tool mqtt``: each rule of the standard that binds the project, a requirement held to the rules the
    project's files give MQTT Conformance at the gate; outside a project, or where nothing speaks MQTT, said and passed."""
    from callboard import checks
    from callboard.checks import Check, Finding, Outcome
    from callboard.progress import counted

    root, rules = _settings()
    if rules is None:
        return checks.run([], bar=BAR, facts=["no callboard.toml here or above: no project to hold to the MQTT standard"])
    p = project(root, rules)
    if not p.sources or not p.role:
        return checks.run([], bar=BAR, facts=["nothing here speaks MQTT (no code that builds the protocol or uses an MQTT library; [mqtt] sources names it where that's wrong)"])
    level = {k: rules.level(k) for k in KINDS}

    def unit(name: str, lines: list[tuple[str, str, str, int]]) -> Check:
        got = [Finding(NAME, file, line, 0, "warning", what, code=name, level=level[kind], rule=kind) for what, kind, file, line in lines]
        return Check(name, lambda: Outcome(NAME, "", got))

    whole = p.review()
    units = []
    for e in whole:
        said = {"failing": [(f"[{e['key']}] {e['note']} — {short(e['rule']['says'])}", "failing", e["file"], e["line"])],
                "untested": [(f"[{e['key']}] {e['note']}: {short(e['rule']['says'])}", "untested", e["file"], 0)],
                "no_reason": [(f"[{e['key']}] {e['note']}", "no_reason", policy.FILE, 0)]}.get(e["state"], [])
        units.append(unit(e["key"], said))
    for req in p.fallback():
        said = {"failing": [(f"fallback, {req['id']}: its test failed ({req['tests'][0]['name'] if req['tests'] else ''}) — {req['asks']}", "failing", req["file"], req["line"])],
                "untested": [(f"fallback, {req['id']}: no test is marked as showing it (\"# mqtt: fallback {req['id']}\") — {req['asks']}", "fallback", next(iter(p.sources), ""), 0)]}.get(req["state"], [])
        units.append(unit(f"fallback {req['id']}", said))
    odd = p.odd()
    if odd:
        units.append(unit("citations and answers", odd))
    units += [unit(f"MQTT {v}", [(what, "news", policy.FILE, 0)]) for v, what in p.news()]

    def n(*states: str, spec: str = "") -> int:
        return sum(1 for e in whole if e["state"] in states and (not spec or e["rule"]["spec"] == spec))
    how = sorted({w for hows in p.sources.values() for w in hows.values()})
    facts = []
    for label, state in (("failing", "failing"), ("untested", "untested")):
        keys = [e["key"] for e in whole if e["state"] == state]
        if keys:
            facts.append(f"{counted(len(keys), 'rule')} {label}: " + ", ".join(keys[:3]) + (f" and {len(keys) - 3} more" if len(keys) > 3 else ""))
    facts.append(f"{'a ' + p.role} of MQTT {' and '.join(p.versions)}" + (" with a fallback" if p.falls_back() else "") + f" ({', '.join(how)}: {', '.join(list(p.sources)[:2])})")
    facts += [f"MQTT {v}: {n('tested', spec=v)} of {n('tested', 'failing', 'untested', 'no_reason', spec=v)} that apply tested" for v in p.versions if v in SPECS]
    if n("na"):
        facts.append(counted(n("na"), "rule") + " about what isn't used (" + short("; ".join(sorted({e["note"] for e in whole if e["state"] == "na"})), 160) + ")")
    if n("answered"):
        facts.append(counted(n("answered"), "rule") + " answered as not applying")
    if not p.own:
        facts.append("a library builds the packets: held to the rules that are the application's")
    return checks.run(units, bar=BAR, rules=rules, met=MET, facts=facts, notes=dict.fromkeys(("fail", "warn", "info"), "MQTT rules to look at"))


WORDS = {"tested": "tested", "failing": "FAILING", "untested": "untested", "na": "n/a", "answered": "n/a (answered)", "no_reason": "no reason"}


def listing() -> int:
    """``callboard tool mqtt list``: each rule that binds the project and how it stands, a line each, then the fallback's."""
    from callboard.progress import result
    root, rules = _settings()
    if not root:
        print(result("no callboard.toml here or above: no project to list the MQTT rules of"))
        return 1
    p = project(root, rules)
    if not p.sources or not p.role:
        print(result("nothing here speaks MQTT"))
        return 0
    whole = p.review()
    for e in whole:
        print(f"  {WORDS[e['state']]:<14} [{e['key']}]  {e['note']}  —  {short(e['rule']['says'], 110)}")
    for req in p.fallback():
        print(f"  {WORDS[req['state']]:<14} fallback {req['id']}  —  {short(req['asks'], 110)}")
    count = {s: sum(1 for e in whole if e["state"] == s) for s in WORDS}
    print(result(f"a {p.role} of MQTT {' and '.join(p.versions)}", f"{count['tested']} tested", f"{count['failing']} failing", f"{count['untested']} untested",
                 f"{count['na'] + count['answered']} not applicable"))
    return 0


# ---------------------------------------------------------------- the standard itself, against what OASIS has published
ASK = 60        # (seconds a look at a page may take: the specifications are a megabyte each)
A_DAY = 24 * 3600
ROW = re.compile(r"<tr\b.*?</tr>", re.S | re.I)
CELL = re.compile(r"<td\b.*?</td>", re.S | re.I)
PLAIN = (("‘", "'"), ("’", "'"), ("“", '"'), ("”", '"'), ("–", "-"), ("—", "-"), ("\xa0", " "), ("\u200e", ""))


def _plain(cell: str) -> str:
    """A table cell's words: its tags gone, its entities read, its quotes and spaces plain."""
    text = html.unescape(re.sub(r"<[^>]+>", "", cell))
    for a, b in PLAIN:
        text = text.replace(a, b)
    return " ".join(text.split())


def statements(page: str) -> dict[str, str]:
    """A specification's numbered statements, read from its page (the table of its Appendix B: a number, what it says)."""
    out = {}
    for row in ROW.findall(page):
        cells = [_plain(c) for c in CELL.findall(row)]
        if len(cells) == 2:
            m = re.fullmatch(r"\[?(MQTT-\d+\.\d+\.\d+-\d+)\]?", cells[0])
            if m and cells[1]:
                out[m.group(1)] = cells[1]
    return out


def folders(listing_: str) -> list[str]:
    """The folders a page of OASIS's document library lists, in order of their names."""
    return sorted(set(re.findall(r'href="([A-Za-z0-9][A-Za-z0-9._-]*)/"', listing_)))


def _fetch(url: str) -> str:
    """That page's text (a public page of OASIS's document library; the specifications say their own encoding)."""
    import urllib.request
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "callboard"}), timeout=ASK) as r:   # (https, a public page)
        raw = r.read()
    said = re.search(rb"charset=([\w-]+)", raw[:4096])
    return raw.decode(said.group(1).decode("ascii") if said else "utf-8", "replace")


def look(fetch: Callable[[str], str] = _fetch) -> dict:
    """What OASIS has published, as it is now: {"versions": the versions in its library, "specs": {a version of the
    catalogue: {"stages": its folders there, "statements": its page's}}, "missing": {what couldn't be read: why}}."""
    from http.client import HTTPException  # (a download cut off part way: neither an OSError nor a ValueError)
    now: dict = {"versions": [], "specs": {}, "missing": {}}
    try:
        now["versions"] = [f[1:] for f in folders(fetch(CATALOG["index"])) if re.fullmatch(r"v\d+(\.\d+)+", f)]
        if not now["versions"]:
            raise ValueError("no version found where its library lists them")
    except (OSError, ValueError, HTTPException) as e:
        now["missing"]["the versions"] = str(e)
    for v, s in SPECS.items():
        try:
            got = {"stages": folders(fetch(s["folder"])), "statements": statements(fetch(s["page"]))}
            if not got["statements"]:
                raise ValueError("no numbered statement found on its page")
            now["specs"][v] = got
        except (OSError, ValueError, HTTPException) as e:
            now["missing"][f"MQTT {v}"] = str(e)
    return now


def moved(now: dict) -> dict[str, list[str]]:
    """What OASIS has that callboard/mqtt.toml hasn't, a line each, by what it's about ("the versions", "MQTT 3.1.1"…):
    a version published, a stage added (an errata, a new standard), a statement added, dropped or reworded."""
    out: dict[str, list[str]] = {}
    if now["versions"]:
        out["the versions"] = [f"MQTT {v} is published at OASIS ({CATALOG['index']}v{v}/): callboard/mqtt.toml has no rules for it" for v in now["versions"] if v not in SPECS]
    for v, got in now["specs"].items():
        s, lines = SPECS[v], []
        lines += [f"MQTT {v} has a new stage at OASIS, {st} ({s['folder']}{st}/): not in callboard/mqtt.toml's stages" for st in got["stages"] if st not in s["stages"]]
        ours = {r["id"]: r["says"] for r in RULES if r["spec"] == v}
        theirs = got["statements"]
        lines += [f"[{i}] is new in MQTT {v}: {short(theirs[i])}" for i in theirs if i not in ours]
        lines += [f"[{i}] is no longer in MQTT {v}" for i in ours if i not in theirs]
        lines += [f"[{i}] of MQTT {v} is reworded: {short(theirs[i])}" for i in ours if i in theirs and theirs[i] != ours[i]]
        out[f"MQTT {v}"] = lines
    return out


def looked(fresh: bool = False, fetch: Callable[[str], str] = _fetch) -> dict:
    """``look``, or within a day the last one (kept in callboard's cache: the pages are read once a day; ``fresh``:
    now). A look that couldn't read something isn't kept."""
    from callboard import home
    path = os.path.join(home.cache(own=False), "mqtt-spec.json")
    if not fresh:
        try:
            with open(path, encoding="utf-8") as fh:
                kept = json.load(fh)
            if time.time() - float(kept.get("at", 0)) < A_DAY and not kept["now"]["missing"]:
                return kept["now"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    now = look(fetch)
    if not now["missing"]:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(f"{path}.{os.getpid()}.new", "w", encoding="utf-8") as fh:
                json.dump({"at": time.time(), "now": now}, fh)
            os.replace(f"{path}.{os.getpid()}.new", path)
        except OSError:
            pass
    return now


def spec(fresh: bool = False, fetch: Callable[[str], str] = _fetch) -> int:
    """``callboard tool mqtt spec``: what OASIS has published against callboard/mqtt.toml, each difference a warning;
    a page that couldn't be read is said so, and the run isn't taken as clean (exit 2)."""
    from callboard import checks
    from callboard.checks import Check, Finding, Outcome
    from callboard.progress import counted
    now = looked(fresh, fetch)
    diff = moved(now)
    where = "callboard/mqtt.toml"

    def unit(name: str) -> Check:
        if name in now["missing"]:
            return Check(name, lambda: Outcome("MQTT Spec Updates", "", None, why=f"{name} couldn't be read at OASIS: {now['missing'][name]}"))
        got = [Finding("MQTT Spec Updates", where, 0, 0, "warning", line, "spec") for line in diff.get(name, [])]
        n = len(now["specs"][name[5:]]["statements"]) if name.startswith("MQTT ") else len(now["versions"])
        facts = [f"{name}: " + (counted(len(got), "difference") + f" from {where}" if got else f"{counted(n, 'statement' if name.startswith('MQTT ') else 'version')}, the same as {where}")]
        return Check(name, lambda: Outcome("MQTT Spec Updates", "", got, facts=facts))
    return checks.run([unit(name) for name in ["the versions", *(f"MQTT {v}" for v in SPECS)]], bar="mqttspec")


def main(args: list[str]) -> int:
    """``callboard tool mqtt [check | list | spec [--fresh]]``."""
    try:
        if args[:1] == ["spec"] and args[1:] in ([], ["--fresh"]):
            return spec(fresh="--fresh" in args)
        if args and args not in (["check"], ["list"]):
            print("usage: callboard tool mqtt [check | list | spec [--fresh]]")
            return 2
        return listing() if args == ["list"] else check()
    except policy.ConfigError as e:
        from callboard.progress import result
        print(result(str(e)))
        return policy.BROKEN


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool mqtt", options=("--fresh",), commands=("check", "list", "spec"))
    sys.exit(main(sys.argv[1:]) if _rc is None else _rc)
