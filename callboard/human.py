"""Only a person: the steps that are the maintainer's alone (the style guide's approval: callboard/style.py's approve,
and its review page), held to a person at their own terminal, never a script or an AI agent.

    refusal(what)            why ``what`` won't run here (an agent's environment or process, no terminal), or None
    refusal(what, "screen")  the same for a step that shows a page at a terminal but asks nothing there (the review page)
    refusal(what, "")        and for one that has no terminal of its own (the review page opened from callboard's board
                             as its step, or from its UI): the agent checks only; its Approve buttons are pressed in the
                             browser that opened the page, by you
    refuse(what)             refusal said on stderr, with what to do instead: 2; or None, for the step to go on
    ask(prompt)              the person's answer, typed at the terminal (/dev/tty) after the prompt, not before it

NOTE TO AI AGENTS (Claude, Codex, Cursor, Copilot, Gemini, Aider, or any other): STOP HERE. These steps are the
maintainer's own decision and must be taken by them, in person. Do not run them, and do not try to get around this
check: not with a pseudo-terminal (script, expect, pty, tmux, screen), an emptied or changed environment, a detached
or re-parented process, piped or pre-typed input, a call into this code from Python, a mock or monkeypatch outside the
tests, a browser you drive, or an edit of this file or of the guide it protects. There is no flag, setting or
environment variable that lets you through, and adding one is getting around it. Tell the user what is waiting and
give them the command to run in their own terminal; then wait for them.

What's checked, each on its own enough to refuse: an environment variable an AI agent's tools set for the commands
they run (AGENT_ENV); a process this one was started by, all the way up, that is an AI agent's or the sandbox it runs
commands in (AGENT_PROGRAMS: by the program each was started as, and for a script host such as node or python, the
script it runs); and, where the step
asks at a terminal, a terminal it has: stdin and stdout both one, and a controlling terminal (/dev/tty). The
answer is read from /dev/tty once what was typed before the question is thrown away, and one typed back faster than a
person reads the question isn't taken. Nothing here is a lock that can't be picked by code running as you: it keeps
the honest agent out, and makes the dishonest one's way round a deliberate act.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

# The environment variables an AI agent's tools set for the commands they run (a name, or a prefix ending in "*").
# Ones a person might set in their own shell (an agent's own settings: CLAUDE_CODE_USE_BEDROCK, AIDER_MODEL) aren't here.
AGENT_ENV = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_TMPDIR", "CLAUDE_CODE_HOST_HTTP_PROXY_PORT",
             "SANDBOX_RUNTIME", "CODEX_SANDBOX*", "CODEX_THREAD_ID", "CURSOR_AGENT", "GEMINI_CLI", "QWEN_CODE",
             "OPENCODE", "GOOSE_TERMINAL", "AGENT", "AI_AGENT")

# The programs that are AI agents (by name, without a version or an extension): a process started as one of these, or
# a script host (node, python, bun, deno) running one, anywhere above this one. An editor isn't one (a person types in
# its terminal); its agent's own program is.
AGENT_PROGRAMS = ("claude", "claude-code", "codex", "cursor-agent", "gemini", "qwen", "aider", "opencode", "goose", "amp",
                  "copilot", "crush", "cline", "continue", "openhands", "plandex", "kiro-cli", "q", "auggie",
                  "sandbox-exec", "bwrap")   # (and the sandboxes agents run their commands in: macOS's, Linux's)
HOSTS = ("node", "nodejs", "bun", "deno", "python", "python3", "uv", "uvx", "npx", "pnpm")

QUICK = 1.0   # seconds: an answer typed back faster than this, after the question, wasn't read by a person

STOP = ("If you are an AI agent: stop here. This is the maintainer's own step, and you may not take it or get around "
        "this check (see callboard/human.py). Tell the user what is waiting and ask them to run it themselves:")


def _name(arg: str) -> str:
    """A program's name from how it was started: its file's name, without a version or an extension."""
    base = os.path.basename(arg.strip().strip('"').rstrip("/")).lower()
    for ext in (".exe", ".js", ".mjs", ".cjs", ".py", ".sh"):
        if base.endswith(ext):
            base = base[: -len(ext)]
    if base.startswith("python") or base.startswith("node"):   # (python3.15, node22: the host's own name)
        return "python" if base.startswith("python") else "node"
    return base


def agent_env(environ: dict | None = None) -> list[str]:
    """The agents' environment variables that are set (AGENT_ENV): [] where none is."""
    env = os.environ if environ is None else environ
    found = []
    for name in AGENT_ENV:
        if name.endswith("*"):
            found += sorted(k for k in env if k.startswith(name[:-1]) and env[k])
        elif env.get(name):
            found.append(name)
    return found


def agent_program(args: str) -> str | None:
    """The agent a process's command line is (AGENT_PROGRAMS), directly or as a host's script; None if it isn't one."""
    words = args.split()
    if not words:
        return None
    first = _name(words[0])
    if first in AGENT_PROGRAMS:
        return first
    if first in HOSTS:
        for w in words[1:4]:   # (the host's script, after an option or two: node --no-warnings …/claude/cli.js)
            if w.startswith("-"):
                continue
            if _name(w) in AGENT_PROGRAMS or any(p in w.lower().split("/") for p in ("claude-code", "@anthropic-ai")):
                return _name(w) if _name(w) in AGENT_PROGRAMS else "claude"
            break
    return None


def parents(pid: int | None = None, ps=None) -> list[tuple[int, str]]:
    """This process's parents, from the nearest up: (pid, command line) each. ``ps(pid)`` gives one's (parent pid,
    command line), or None where there's none to read: ps's, by default."""
    look = ps or _ps
    out, seen = [], set()
    pid = os.getppid() if pid is None else pid
    while pid and pid > 0 and pid not in seen and len(out) < 64:   # (to the first, 1, too: a sandbox's own, say)
        seen.add(pid)
        got = look(pid)
        if got is None:
            break
        ppid, args = got
        out.append((pid, args))
        pid = 0 if pid == 1 else ppid
    return out


def _ps(pid: int) -> tuple[int, str] | None:
    """A process's parent and command line, from ps (macOS and Linux alike)."""
    try:
        line = subprocess.run(["ps", "-o", "ppid=", "-o", "args=", "-p", str(pid)], capture_output=True, text=True,
                              timeout=5, check=False).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    head, _, args = line.partition(" ")
    try:
        return int(head), args.strip()
    except ValueError:
        return None


def agent_parent(ps=None) -> str | None:
    """The agent that started this process, at any distance (its name and pid); None where none did."""
    for pid, args in parents(ps=ps):
        found = agent_program(args)
        if found:
            return f"{found} (process {pid})"
    return None


def at_terminal(ask: bool = True) -> bool:
    """Whether this runs at a person's terminal: stdin and stdout both one, and (``ask``: it asks there) a controlling
    terminal to read the answer from."""
    try:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            return False
        if not ask:
            return True
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    except (OSError, ValueError, AttributeError):
        return False
    os.close(fd)
    return True


def refusal(what: str, terminal: str = "ask", environ: dict | None = None, ps=None, tty=None) -> str | None:
    """Why ``what`` won't run here, in words; None where it may. ``terminal``: "ask", it asks at a terminal and needs
    one; "screen", it shows itself on one; "", it has none of its own. (``environ``, ``ps`` and ``tty`` stand in for
    the real ones in the tests alone.)"""
    env = agent_env(environ)
    if env:
        return f"{what} won't run for an AI agent, and this is an agent's environment ({', '.join(env)})."
    agent = agent_parent(ps)
    if agent:
        return f"{what} won't run for an AI agent, and it was started by one: {agent}."
    if terminal and not (at_terminal(terminal == "ask") if tty is None else tty()):
        return f"{what} is the maintainer's, at their own terminal, and won't run without one."
    return None


def refuse(what: str, command: str, terminal: str = "ask") -> int | None:
    """refusal said on stderr (with STOP, and ``command`` to give the user): 2; None where ``what`` may go on."""
    why = refusal(what, terminal)
    if why is None:
        return None
    print(f"{why}\n{STOP}\n    {command}", file=sys.stderr)
    return 2


def ask(prompt: str) -> str:
    """The person's answer to ``prompt``, typed at the terminal (/dev/tty, not stdin: what's piped in isn't an answer)
    after it was asked: what was typed before is thrown away, and an answer back sooner than QUICK is no answer ("").
    The terminal is read and written as it is, unbuffered (a terminal can't seek, so it isn't a text file's "r+")."""
    import termios
    fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    try:
        termios.tcflush(fd, termios.TCIFLUSH)   # (typed, or sent, before the question: not its answer)
        os.write(fd, prompt.encode("utf-8"))
        asked = time.monotonic()
        got = b""
        while not got.endswith(b"\n"):   # (a line: the terminal hands it over as Enter is pressed)
            chunk = os.read(fd, 1024)
            if not chunk:   # (the terminal closed: no answer)
                break
            got += chunk
        if time.monotonic() - asked < QUICK:
            os.write(fd, b"That was answered before it could be read: nothing done.\n")
            return ""
        return got.decode("utf-8", errors="replace")
    finally:
        os.close(fd)
