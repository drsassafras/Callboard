"""What every tool of callboard's does the same on its command line, so each answers as a command line is expected to
(GNU's options, POSIX's exit codes: the Command line checks hold them, tests/callboard_clichecks):

    -h, --help      the tool's usage, on stdout: exit 0
    --version       the tool's name and callboard's version, on stdout: exit 0
    an option or a subcommand it doesn't have: said on stderr, nothing on stdout, exit 2

A tool calls ``front`` where it's run (its ``if __name__ == "__main__":``), with its own docstring (its usage is the
docstring's first paragraph and its command lines: the indented ones that start with ``callboard``), and goes on when
it gives None:

    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool pins", options=("--move",))
    sys.exit(main(sys.argv[1:]) if _rc is None else _rc)
"""

from __future__ import annotations

import os
import re
import sys

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MISUSE = 2


def version() -> str:
    """callboard's version (bin/callboard's CALLBOARD_VERSION), read."""
    try:
        with open(os.path.join(HOME, "bin", "callboard"), encoding="utf-8") as fh:
            m = re.search(r'^CALLBOARD_VERSION="([^"]+)"', fh.read(), re.M)
    except OSError:
        m = None
    return m.group(1) if m else "unknown"


def usage(doc: str | None, prog: str) -> str:
    """A tool's usage, from its docstring: what it is (the first paragraph), then each of its command lines (and the
    lines that carry one's comment on), then the two every tool has."""
    lines = (doc or "").strip("\n").splitlines()
    about = []
    for line in lines:
        if not line.strip():
            break
        about.append(line.strip())
    out, keep, blank = [], False, True
    for line in lines:
        text = line.strip()
        starts, blank = keep or blank, not text   # (a command line starts a block of its own, or follows another)
        if starts and line.startswith("    ") and (text == "callboard" or text.startswith("callboard ")):
            keep = True
            out.append("  " + text)
        elif keep and line.startswith("    ") and text.startswith("#"):
            out.append("  " + " " * (out[-1].find("#") - 2 if "#" in out[-1] else len(prog) + 2) + text)
        else:
            keep = False
    if not out:
        out.append(f"  {prog}")
    width = max(len(prog) + 14, 20)
    out += [f"  {prog + ' -h, --help':<{width}}   # this help", f"  {prog + ' --version':<{width}}   # the version"]
    return "\n".join([" ".join(about), "", *out])


def front(argv: list[str], doc: str | None, prog: str, options: tuple[str, ...] = (), commands: tuple[str, ...] | None = None,
          runner: bool = False) -> int | None:
    """Help and the version answered, and a command line the tool can't read refused (0 or 2); None where it's the
    tool's to go on with. ``options`` are the options it takes (one written ``--port=`` takes a value: ``--port 8650``
    or ``--port=8650``, and the value isn't looked at); ``commands`` its subcommands (None: it has none, and what isn't
    an option is its own to read). ``runner``: what it doesn't take itself goes to a test runner, so a short option
    (pytest's -k, -x) isn't looked at: a long one of the runner's goes after ``--``. What follows ``--`` isn't looked at."""
    args = argv[:argv.index("--")] if "--" in argv else argv
    name = prog.split()[-1]
    if "-h" in args or "--help" in args or (commands is not None and args[:1] == ["help"]):
        print(usage(doc, prog))
        return 0
    if "--version" in args:
        print(f"callboard {name} {version()}")
        return 0
    takes = {o[:-1] for o in options if o.endswith("=")}
    value = False
    for a in args:
        if value:   # (an option's value, whatever it starts with)
            value = False
            continue
        value = a in takes
        if runner and a.startswith("-") and not a.startswith("--"):
            continue
        if a.startswith("-") and a != "-" and a.split("=", 1)[0] not in takes and a not in options:
            print(f"{name}: unknown option: {a} (see {prog} --help" + ("; a test runner's own long option goes after --" if runner else "") + ")", file=sys.stderr)
            return MISUSE
    if commands is not None and args and not args[0].startswith("-") and args[0] != "help" and args[0] not in commands:
        print(f"{name}: unknown command: {args[0]} (one of: {', '.join(commands)}; see {prog} --help)", file=sys.stderr)
        return MISUSE
    return None
