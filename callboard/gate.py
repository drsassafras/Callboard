#!/usr/bin/env python3
"""A gate: the checks run as a moment in the code's life holds them — push (the pre-push hook), merge (a pull request),
release (a version tag) — the same way everywhere: by hand, from the hook, and on GitHub.

    callboard gate push            # the checks that run at the push gate, each held to its rules there
    callboard gate merge --ci      # on GitHub: no terminal, a line per block, the exit code the gate's verdict; only
                                   # the rules ticked for GitHub, a warning an annotation on the pull request
    callboard gate release
    callboard gate --github        # what the workflow asks: [github] enabled, and whether each gate has anything GitHub runs, as JSON
    callboard gate --outputs       # the same for this GitHub event, as a job's outputs: enabled, gate, run (true or false)

What runs and what each block is held to come from callboard.toml (callboard/plan.py, callboard/policy.py): the
integrations that have a table for the gate ([<id>.<gate>]) and are for the code's branch, each with that table's
rules (on GitHub: the ones ticked ``github``). A merge gate judges the code as the branch it's going to (a pull
request into main may have rules of its own: [<id>.merge.into."main"]); a release gate reads the tag: a beta is held
to the release's rules as warnings, an alpha to the merge gate's. Exit 0 when every block passed (warnings and notes
included), 1 when one failed, 2 when the gate couldn't be run; a gate with nothing to run (on GitHub: nothing ticked,
or [github] enabled = false) is skipped (exit 0, said so). The run is kept as a record like any other (the UI shows it).
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import home  # noqa: E402 — where the install is, and the project being checked

ROOT = home.on_path()   # (the project: the folder with the callboard.toml, the code a check reads)
from callboard import plan, policy  # noqa: E402

GATES = policy.GATES


def runs_dir() -> str:
    """The folder a gate's runs are kept in: $CALLBOARD_RUNS, else callboard/runs in the state folder."""
    state = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.environ.get("CALLBOARD_RUNS") or os.path.join(state, "callboard", "runs")


def github_config(cfg: policy.Config) -> dict:
    """What GitHub's workflow asks: whether it runs the gates at all ([github] enabled), and for each gate whether
    anything of it runs there — an integration with a rule at that gate ticked for GitHub."""
    on = bool(cfg.table("github").get("enabled"))
    out: dict = {"enabled": on}
    for g in GATES:
        ctx = policy.Context(rules=g, github=True)
        out[g] = any(cfg.runs(i["id"], ctx) for i in cfg.integrations())
    return out


def event_gate(env: dict | None = None) -> str:
    """The gate a GitHub event is: a pull request the merge gate, a tag's push the release gate, anything else the push gate."""
    e = os.environ if env is None else env
    if e.get("GITHUB_EVENT_NAME", "").startswith("pull_request"):
        return "merge"
    if e.get("GITHUB_REF_TYPE") == "tag" or e.get("GITHUB_REF", "").startswith("refs/tags/"):
        return "release"
    return "push"


def outputs(cfg: policy.Config, env: dict | None = None) -> dict[str, str]:
    """The config job's outputs (.github/workflows/gates.yml): whether GitHub runs the gates, which gate this event is,
    and whether it runs (true or false)."""
    gh = github_config(cfg)
    gate = event_gate(env)
    return {"enabled": str(gh["enabled"]).lower(), "gate": gate, "run": str(bool(gh["enabled"] and gh[gate])).lower()}


def annotate(stream, where: str, results: dict[str, str], titles: dict[str, str], gate: str) -> None:
    """On GitHub: each block that warned or failed as an annotation on the run (a warning shows on the pull request and
    never blocks; a failure is the gate's verdict), and the gate's table in the job's summary."""
    for id_, state in results.items():
        if state in ("warn", "fail"):
            stream.write(f"::{'warning' if state == 'warn' else 'error'} title=callboard {gate} gate: {titles.get(id_, id_)}::"
                         f"{titles.get(id_, id_)} {'warned' if state == 'warn' else 'failed'} at the {gate} gate (its output is in this job's log)\n")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary:
        return
    word = {"pass": "passed", "warn": "warning", "fail": "FAILED", "info": "note", "notrun": "not run"}
    try:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(f"### callboard: the {gate} gate\n\n| Check | Result |\n|---|---|\n")
            for id_, state in results.items():
                fh.write(f"| {titles.get(id_, id_)} | {word.get(state, state or 'FAILED')} |\n")
    except OSError:
        pass


def run(gate: str, ci: bool = False, code: str = "local", stream=None) -> int:
    """One gate run over the committed callboard.toml: its integrations, each held to the gate's levels; its exit code.
    """
    stream = stream or sys.stdout
    try:
        # (a gate reads what's committed: callboard.toml alone, never this computer's callboard.local.toml)
        cfg = policy.Config(policy.find_file(local=False), local=False)
        cfg.gate(gate)
        if policy.git(["ls-files", "--", policy.LOCAL], cfg.root):
            stream.write(f"{policy.LOCAL} is in git: it's this computer's own, never committed (git rm --cached {policy.LOCAL})\n")
            return 1
        gh = github_config(cfg)
        if ci and (not gh["enabled"] or not gh[gate]):
            stream.write(f"the {gate} gate is skipped on GitHub (callboard.toml: " + ("[github] enabled = false" if not gh["enabled"] else f"no rule at the {gate} gate is ticked for GitHub") + ")\n")
            return 0
        ctx = policy.context(code=code, gate=gate, cfg=cfg)
        ctx.github = ctx.github or ci   # (as GitHub runs it: only the rules ticked for GitHub)
    except policy.ConfigError as e:
        stream.write(f"callboard.toml: {e}\n")
        return 2
    env = {**ctx.env(), "CALLBOARD_REPO": cfg.root}
    if ctx.commit:
        env["CALLBOARD_COMMIT"] = ctx.commit
    tty = sys.stdin.isatty() and not ci
    req = {"want": "checks", "code": code, "src": cfg.root, "root": cfg.root, "config": cfg.path, "self": home.SCRIPT,
           "orig_args": [], "env": env, "tty": tty, "dry_run": False, "tests_first": False, "no_sample": True, "skip_tests": False,
           "skip_future": True, "only": "", "sync": None, "changes": 0, "passed": {}, "future_passed": False,
           "label": policy.Context(branch=ctx.branch).head() if ctx.branch else "Gate", "commit": ctx.commit[:7] if ctx.commit else "",
           "action": "check", "sync_only": False, "checks_only": True, "ui": {"cmd": f"python3 {shlex.quote(os.path.join(home.LIB, 'devui.py'))}", "cwd": cfg.root}}
    try:
        the_plan, ids = plan.build(req, cfg)
    except policy.ConfigError as e:
        stream.write(f"callboard.toml: {e}\n")
        return 2
    whose = f"{ctx.rules} rules" + (", warnings only" if ctx.cap == "warn" else "") + (f", {ctx.phase} {ctx.tag}" if ctx.phase else "")
    if not ids:
        stream.write(f"{gate} gate ({ctx.mode} mode, {whose}): nothing runs at it" + (f" for {ctx.into or ctx.branch}" if ctx.into or ctx.branch else "") + "\n")
        return 0
    the_plan["header"] = [the_plan["header"][0] + (" · against " + ctx.base if ctx.base else "")]
    the_plan["sections"] = [s for s in the_plan["sections"] if s["id"] in ids]   # (the checks alone: no dependencies, no style review)
    os.makedirs(runs_dir(), exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    n = 1
    while True:
        where = os.path.join(runs_dir(), f"{stamp}-{n:02d}")
        try:
            os.mkdir(where)
            break
        except FileExistsError:
            n += 1
    with open(os.path.join(where, "plan.json"), "w", encoding="utf-8") as fh:
        json.dump(the_plan, fh)
    results = os.path.join(where, "results")
    got = subprocess.run([sys.executable, os.path.join(home.LIB, "board.py"), os.path.join(where, "plan.json"), results],
                         cwd=cfg.root, stdin=None if tty else subprocess.DEVNULL)
    if got.returncode not in (0, 1):
        stream.write(f"the board ended with exit code {got.returncode}\n")
        return 2
    states: dict[str, str] = {}
    try:
        with open(results, encoding="utf-8") as fh:
            for line in fh:
                k, _, v = line.rstrip("\n").partition("=")
                if k in ids:
                    states[k] = v
    except OSError:
        return 2
    failed = [i for i in ids if states.get(i) not in ("pass", "info", "warn", "notrun")]
    warned = [i for i in ids if states.get(i) == "warn"]
    if ci:
        titles = {s["id"]: s["title"] for s in the_plan["sections"]}
        annotate(stream, where, {i: ("fail" if i in failed else states.get(i, "")) for i in ids}, titles, gate)
    verdict = ("passed" + (" (warnings: " + ", ".join(warned) + ")" if warned else "")) if not failed else "FAILED: " + ", ".join(failed)
    stream.write(f"{gate} gate ({ctx.mode} mode, {whose}): {verdict}\n")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    """``callboard gate``: a gate run, or the GitHub settings and outputs a workflow reads."""
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] in (["--github"], ["--outputs"]):
        try:
            cfg = policy.Config(policy.find_file(local=False), local=False)
            if args[0] == "--github":
                print(json.dumps(github_config(cfg)))
            else:
                for k, v in outputs(cfg).items():
                    print(f"{k}={v}")
        except policy.ConfigError as e:
            print(f"callboard.toml: {e}", file=sys.stderr)
            return 2
        return 0
    if not args or args[0] not in GATES:
        print((__doc__ or "").split("\n\n")[1], file=sys.stderr)
        return 2
    gate, rest = args[0], args[1:]
    code = "local"
    if "--code" in rest:
        code = rest[rest.index("--code") + 1]
    return run(gate, ci="--ci" in rest, code=code)


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard gate", options=("--github", "--outputs", "--ci", "--code="), commands=tuple(GATES))
    sys.exit(main() if _rc is None else _rc)
