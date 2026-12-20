"""What a Python program reads, kept as it runs (callboard/readset.py's): put first on PYTHONPATH with CALLBOARD_READS
naming a folder, every Python started so — a demo server a page check draws its pages from — writes there, as it goes,
reads-<pid>.jsonl: first {"argv", "exe", "version", "cwd", "tmp"}, then each file it opens to read ({"o": path}), each it
opens to write ({"w": path}: its own, not what it read) and each folder it lists ({"l": path}), once each, whole paths. Written line by line as it goes: a server that's stopped (killed) has said
all it read. Then the sitecustomize this one stood in front of, if there is one, as Python would have run it."""

import os
import sys


def _start() -> None:
    folder = os.environ.get("CALLBOARD_READS", "")
    if not folder or not os.path.isdir(folder):
        return
    import json
    import threading
    try:
        out = open(os.path.join(folder, f"reads-{os.getpid()}.jsonl"), "a", encoding="utf-8")  # noqa: SIM115 — (held open for the process's life)
    except OSError:
        return
    lock = threading.Lock()
    said: set[tuple[str, str]] = set()
    raw_write = out.write

    def say(kind: str, path: object) -> None:
        if isinstance(path, bytes):
            path = os.fsdecode(path)
        if path is None:
            path = "."
        if not isinstance(path, str) or not path:
            return   # (a file by its descriptor: what it is was said when it was opened)
        whole = os.path.abspath(path)
        with lock:
            if (kind, whole) in said:
                return
            said.add((kind, whole))
            try:
                raw_write(json.dumps({kind: whole}) + "\n")
                out.flush()
            except (OSError, ValueError):
                pass

    raw_write(json.dumps({"argv": sys.argv, "exe": os.path.realpath(sys.executable), "version": sys.version, "cwd": os.getcwd(),
                          "tmp": os.environ.get("TMPDIR") or os.environ.get("TEMP") or ""}) + "\n")
    out.flush()

    writes = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC

    def hook(event: str, args: tuple[object, ...]) -> None:
        if event == "open" and args:
            path, mode, flags = (*args, None, 0)[:3]   # (open's: the path, the mode, the flags; os.open's has no mode)
            written = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (isinstance(flags, int) and bool(flags & writes))
            say("w" if written else "o", path)
        elif event in ("os.listdir", "os.scandir"):
            say("l", next(iter(args), "."))
    sys.addaudithook(hook)


_start()

# (the sitecustomize this one stands in front of: run as Python would have, from the rest of the path)
_here = os.path.dirname(os.path.abspath(__file__))
_rest = [p for p in sys.path if os.path.abspath(p or ".") != _here]
if any(os.path.exists(os.path.join(p or ".", "sitecustomize.py")) for p in _rest):
    import importlib.util as _util
    for _p in _rest:
        _f = os.path.join(_p or ".", "sitecustomize.py")
        if os.path.exists(_f):
            _spec = _util.spec_from_file_location("_callboard_next_sitecustomize", _f)
            if _spec and _spec.loader:
                _spec.loader.exec_module(_util.module_from_spec(_spec))
            break
