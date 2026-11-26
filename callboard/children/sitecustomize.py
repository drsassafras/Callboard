"""Coverage in the Python programs a test starts (callboard/coverage.py's Tracer puts this folder on PYTHONPATH while it
counts, so every Python started under it imports this as it starts: a tool run as ``python3 callboard/release.py``, the
board, a worker of a worker).

CB_COVERAGE_CHILDREN says where: JSON, {"parts": the folder each program leaves what it ran in, "package": the folder
whose lines count, "root": the project's}. Each line of the package that runs is noted once (sys.monitoring, on an id of
its own: a program that counts coverage itself, callboard tool unittests in a test's project, still can), and written
as the program ends — at its exit, or a SIGTERM nothing of its own handles (how a test stops a server it started). A
program killed outright (SIGKILL, os._exit) leaves nothing, and neither does one started with none of this environment.

Nothing here is callboard's (no import of it: its modules read the project as they load), and nothing it does can fail
the program it's in. A sitecustomize of the computer's own, further along the path, still runs after it.
"""

import os
import sys

TOOL = 4   # (sys.monitoring's ids 0-5: 1 is coverage's, callboard/coverage.py's own; 4 is nobody's)


def start(told: str) -> bool:
    """Counting begun in this program, as ``told`` (CB_COVERAGE_CHILDREN's JSON) says; whether it was."""
    import atexit
    import json
    import signal
    import threading
    try:
        where = json.loads(told)
        parts, root = str(where["parts"]), str(where["root"])
        pkgs = tuple({p.rstrip(os.sep) + os.sep for p in (str(where["package"]), os.path.realpath(str(where["package"])))})
    except (ValueError, KeyError, TypeError):
        return False
    hit: dict[str, set[int]] = {}
    lock = threading.Lock()
    mon = sys.monitoring

    def on_line(code, line):
        if code.co_filename.startswith(pkgs):
            with lock:
                hit.setdefault(code.co_filename, set()).add(line)
        return mon.DISABLE

    def leave() -> None:
        mon.set_events(TOOL, 0)   # (nothing more is noted: these very lines are the package's, in callboard's own tests)
        with lock:
            ran = {os.path.relpath(os.path.realpath(f), os.path.realpath(root)): sorted(lines) for f, lines in hit.items()}
        if not ran:
            return
        try:
            tmp = os.path.join(parts, f".{os.getpid()}-{id(hit)}.tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(ran, fh)
            os.replace(tmp, os.path.join(parts, f"{os.getpid()}-{id(hit)}.json"))   # (whole or not there: the run reads it at any moment)
        except OSError:
            pass

    def stopped(sig, _frame) -> None:
        leave()
        signal.signal(sig, signal.SIG_DFL)
        os.kill(os.getpid(), sig)   # (stopped as it would have been: the signal its end's told by)

    try:
        mon.use_tool_id(TOOL, "callboard-coverage-children")
    except ValueError:
        return False
    mon.register_callback(TOOL, mon.events.LINE, on_line)
    mon.set_events(TOOL, mon.events.LINE)
    atexit.register(leave)
    try:
        if signal.getsignal(signal.SIGTERM) is signal.SIG_DFL:
            signal.signal(signal.SIGTERM, stopped)
    except ValueError:
        pass   # (not the main thread: an embedded Python)
    return True


def next_one() -> None:
    """The computer's own sitecustomize, the next on the path after this folder, run as Python would have."""
    import importlib.machinery
    import importlib.util
    here = os.path.dirname(os.path.abspath(__file__))
    spec = importlib.machinery.PathFinder.find_spec("sitecustomize", [p for p in sys.path if os.path.abspath(p or ".") != here])
    if spec is not None and spec.loader is not None:
        spec.loader.exec_module(importlib.util.module_from_spec(spec))


if os.environ.get("CB_COVERAGE_CHILDREN"):
    start(os.environ["CB_COVERAGE_CHILDREN"])
next_one()
