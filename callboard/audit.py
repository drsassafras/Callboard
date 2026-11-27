#!/usr/bin/env python3
"""The Security Audit block: which app code a security audit has seen, the open findings and the release rules, as
Ghostlight tells them — held to callboard.toml's [audit] rules like every other check.

    callboard tool audit           # the checks, at the gate whose rules hold (CALLBOARD_RULES), the release's among them
    callboard tool audit ui        # Ghostlight's audits page, in your browser (a on the board)

Ghostlight (the ``ghostlight`` command) is a program of its own, with its own records and settings (ghostlight.toml:
what counts as app code, the grace code waits before an audit, the private audits folder). This only runs it —
``ghostlight check --json``, with ``--release`` where the release rules are held and ``--base`` in diff mode — and says
what it found through callboard/checks.py, as every check tool does: each finding held at the level callboard.toml
gives its rule (``unaudited``, ``findings``, ``config``, ``release_rules``, ``unknown``, ``changed``), one of
Ghostlight's own besides (its settings, what's to publish) at the level Ghostlight gave it.

Ghostlight isn't on every computer. Where it isn't, the Integrations page doesn't list the Security Audit (callboard/
catalog.py), and a run says so: told and nothing more where no audit rule is held as a failure, and "couldn't run"
(exit 2) where one is — a gate that needs the audit never passes for want of the tool.
"""

import json
import os
import shutil
import subprocess
import sys

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import checks, policy  # noqa: E402 — the check tools' shared code, and the rules (callboard.toml)
from callboard.checks import Check, Finding, Outcome  # noqa: E402
from callboard.progress import feeding, result  # noqa: E402
from callboard.schemas import AUDIT as SCHEMA  # noqa: E402, F401 — this kind's rules: what callboard.toml's [audit] may say

TOOL = "ghostlight"
# Ghostlight's word for the rule a finding is of (its ``tag``), and callboard.toml's rule that holds it.
RELEASE_OUTCOME = "Release rules"   # (Ghostlight's outcome of the release rules, --release's alone)
RULES = {"unaudited": "unaudited", "finding": "findings", "config": "config", "release": "release_rules", "unknown": "unknown", "changed": "changed"}


class AuditError(Exception):
    """Ghostlight couldn't say: what's wrong, as it is."""


def here() -> str:
    """The ``ghostlight`` on this computer ("" where there's none)."""
    return shutil.which(TOOL) or ""


def report(release: bool, base: str, cwd: str | None = None) -> dict:
    """``ghostlight check --json``'s report: {"outcomes": [{"name", "findings": [{"file", "line", "severity", "message",
    "tag", "level"}], "facts"}], "notes", "unread"} (AuditError: it isn't here, or what it printed isn't a report)."""
    cmd = [here() or TOOL, "check", "--json", *(["--release"] if release else []), *(["--base", base] if base else [])]
    # (on the board, Ghostlight says each step as it goes — each file's history read, each audit placed — on stderr, and
    # the block's bar shows it: checks.streamed. A Ghostlight from before it said them: the bar as it gets ready, then its result)
    checks.getting_ready("audit", "Ghostlight: reading the audits and the app's code")
    env = {**os.environ, "GHOSTLIGHT_PROGRESS": "feed"} if feeding() else None
    try:
        got = checks.streamed(cmd, 600, bar="audit", cwd=cwd, stdin=subprocess.DEVNULL, env=env)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise AuditError(f"ghostlight couldn't run: {e}") from None
    try:
        data = json.loads(got.stdout)
        if not isinstance(data, dict) or not isinstance(data.get("outcomes"), list):
            raise ValueError("no outcomes")
    except ValueError:
        said = (got.stderr or got.stdout).strip().splitlines()
        raise AuditError(f"ghostlight check: {said[-1].strip() if said else f'exit {got.returncode}, nothing said'}") from None
    return data


def outcomes(data: dict, rules: policy.Rules | None) -> list[Outcome]:
    """Ghostlight's outcomes as the check tools' own: each finding at the level callboard.toml holds its rule (``rule``
    named, so every gate's light is that gate's level for it), one of no rule here at Ghostlight's own level; a rule
    held off isn't said (kept, held "off", so another gate that holds it is judged by it: checks.run shows none)."""
    out = []
    for o in data["outcomes"]:
        found = []
        for f in o.get("findings") or []:
            rule = RULES.get(str(f.get("tag") or ""), "")
            level = rules.level(rule) if rules is not None and rule else str(f.get("level") or "")
            found.append(Finding("Audit", str(f.get("file") or "app code"), int(f.get("line") or 0), 0, str(f.get("severity") or "warning"),
                                 str(f.get("message") or ""), str(f.get("tag") or ""), level=level, rule=rule))
        out.append(Outcome(str(o.get("name") or "Audit"), "", found, facts=[str(x) for x in o.get("facts") or []]))
    return out


def check() -> int:
    """The block's run: Ghostlight's report, held to the rules. 2 where Ghostlight isn't here and a rule is a failure."""
    rules = checks.levels("audit")
    if not here():
        needed = rules is not None and any(rules.level(r) == "fail" for r in RULES.values())
        print(result("Not run: Ghostlight isn't on this computer" + (", and this gate holds an audit rule as a failure" if needed else "")))
        return policy.BROKEN if needed else 3
    release = rules is not None and rules.level("release_rules") != "off" and not rules.skipped("release_rules")
    base = rules.ctx.base if rules is not None and rules.ctx.diff and rules.level("changed") != "off" else ""
    # (another gate that holds the release rules: Ghostlight checks them in the same run — its other outcomes are the
    # same with --release or without — for that gate's light alone, never shown here nor part of this gate's result)
    for_others = rules is not None and not release and any(r.level("release_rules") != "off" and not r.skipped("release_rules") for r in policy.other_gates(rules))
    try:
        data = report(release or for_others, base)
    except AuditError as e:
        print(result(str(e)))
        return policy.BROKEN
    for line in data.get("unread") or []:
        print(f"  {line}")
    for note in data.get("notes") or []:
        print(f"  ({note})")
    if rules is not None and rules.skipped("release_rules"):
        print("  (the release rules are skipped in diff mode: they hold for the whole codebase)")
    done = outcomes(data, rules)
    others = [o for o in done if for_others and o.tool == RELEASE_OUTCOME]
    done = [o for o in done if o not in others]
    rc = checks.run([Check(o.tool, (lambda o=o: o)) for o in done], bar="audit", rules=rules, notes={"warn": "code to audit"},
                    others=others, same_everywhere=True)
    return policy.BROKEN if data.get("unread") and rc == 0 else rc


def main(args: list[str]) -> int:
    """``callboard tool audit [ui]``."""
    if args[:1] == ["ui"]:
        if not here():
            print(result("Ghostlight isn't on this computer"))
            return policy.BROKEN
        return subprocess.call([here(), "ui", *args[1:]])
    if args:
        print((__doc__ or "").split("\n\n")[1])
        return 2
    return check()


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool audit", commands=("ui",))
    sys.exit(main(sys.argv[1:]) if _rc is None else _rc)
