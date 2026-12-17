"""Work done once a read: what a page's request asks of the project again and again (git's word, the files it tracks,
the templates, what its own settings keep), worked out the first time it's asked within that read and kept until the
read's done. Outside one (a run of callboard on the command line) nothing is kept here: each call does its work.

    with memo.once():         a read: within it, each function marked @kept answers each set of arguments once
    @kept                     a function whose answer, within a read, is the first one (a copy of it, so the caller's
                              changes stay its own)
    read(fn)                  ``fn``, each call of it one read (a page's request: /api/gates)
    together(fn)              ``fn``, its calls with the same arguments made while one is under way given that one's
                              answer (a copy each), not each worked out again beside it: a page's read that many tabs
                              ask at once (a page's checks open it in a dozen browsers) is worked out once. ``wrote()``:
                              something was written (a page's POST), so a call under way from before it isn't joined
    kept_on(obj, name, fn)    ``fn()`` worked out once for that object within a read (a copy each time)
    cleared(d)                a module's own cache (a dict), emptied as each read starts: what it kept for the last one
                              isn't taken for this one (the project may have changed between the two)

One of callboard's tools run as a command (python3 callboard/<tool>.py: a check, callboard config…) asks git the same few
things again and again as it goes: where the checkout's top is, its branch, its remotes, its tags. Those hold for
the command's whole run, so there they're asked once a process:

    @asked_once               a function that asks git a question (its arguments: a folder, git's own in a list):
                              within a command, what git said the first time, for every thread of it — only git's word
                              on the repository itself (GIT_HOLDS: never the files in the folder, which a tool may
                              write as it runs); a git command that changes the repository drops what's kept
    @held                     a function whose answer holds for a command's run whatever its arguments (the top of the
                              checkout a folder is in)
    changed()                 the repository was changed by other means (a tag made, a branch): what's kept is dropped
    serving()                 this process serves pages from here on: nothing is kept for its life (each request is a
                              read of its own, ``once``)

Outside a command (a test calling a tool's functions, a page's server) these two change nothing: each call asks.

What takes reading the project's code (each script's texts to translate, Web Security's writes) is slow to work out
again at every read of a page, and only changes when the files do. Kept for the process's life, it's said again only
while every file it was worked out from is the file it was then:

    while_same(key, paths, fn)   ``fn()``, worked out again only when one of ``paths`` changed since (or came, or went)
"""

from __future__ import annotations

import contextlib
import copy
import functools
import os
import sys
import threading
from collections.abc import Callable, Generator, Iterable
from typing import Any

_HERE = threading.local()   # (each request is served on its own thread: what's kept is that read's alone)
_CLEARED: list[dict] = []
_COMMAND: dict[tuple, Any] = {}   # (what a command's run has asked git: every thread's, under _LOCK)
_LOCK = threading.Lock()
_SERVING = [False]
# git's questions whose answers are the repository's own (its top, its commit, its branch, its remotes, its tags): kept
# for a command's run. What reads the folder's files (ls-files, status, diff) is asked each time.
GIT_HOLDS = ("rev-parse", "symbolic-ref", "for-each-ref")
# and what only reads, kept or not: any other git command may have changed the repository, so what's kept is dropped
GIT_READS = (*GIT_HOLDS, "remote", "tag", "ls-files", "status", "diff", "log", "show", "blame", "cat-file", "hash-object", "archive",
             "merge-base", "rev-list", "describe", "ls-remote", "check-ignore", "grep", "branch", "config", "version", "--version")


@contextlib.contextmanager
def once() -> Generator[None]:
    """A read: each @kept function answers each set of arguments once within it (one inside another is the same read)."""
    if getattr(_HERE, "kept", None) is not None:
        yield
        return
    for d in _CLEARED:
        d.clear()
    _HERE.kept = {}
    try:
        yield
    finally:
        _HERE.kept = None


def kept[F: Callable[..., Any]](fn: F) -> F:
    """``fn``, its answer within a read the first one for those arguments (a copy each time); outside a read, ``fn`` itself."""
    @functools.wraps(fn)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        store = getattr(_HERE, "kept", None)
        if store is None:
            return fn(*args, **kwargs)
        key = (fn.__module__, fn.__qualname__, repr(args), repr(sorted(kwargs.items())))
        if key not in store:
            store[key] = fn(*args, **kwargs)
        return copy.deepcopy(store[key])
    return wrapped  # type: ignore[return-value]


def kept_on[T](obj: object, name: str, fn: Callable[[], T], copied: Callable[[T], T] = copy.deepcopy) -> T:
    """``fn()``, worked out once for ``obj`` within a read and said again there (a copy each time: ``copied``, a whole
    one unless a quicker one's given): what an object works out of itself again and again as a page is read (a
    project's settings, listing its integrations for each of the rules it's asked). Kept for that object alone (the
    read holds it, so no other takes its place); outside a read, ``fn()`` itself."""
    store = getattr(_HERE, "kept", None)
    if store is None:
        return fn()
    _, mine = store.setdefault(("on", id(obj)), (obj, {}))
    if name not in mine:
        mine[name] = fn()
    return copied(mine[name])


def cleared(d: dict) -> dict:
    """``d``, a module's cache, emptied as each read starts."""
    _CLEARED.append(d)
    return d


def read[F: Callable[..., Any]](fn: F) -> F:
    """``fn``, each call of it one read (``once``)."""
    @functools.wraps(fn)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        with once():
            return fn(*args, **kwargs)
    return wrapped  # type: ignore[return-value]


class _Flight:
    """One call of a ``together`` function under way: done once it's answered, with its answer or its error."""
    def __init__(self, writes: int) -> None:
        self.done = threading.Event()
        self.answer: Any = None
        self.error: BaseException | None = None
        self.writes = writes   # (wrote()'s count as it began)


_FLIGHTS: dict[tuple, _Flight] = {}   # (each call of a ``together`` function under way, by its key)
_WRITES = [0]   # (how many writes there have been: wrote())


def wrote() -> None:
    """Something was written (a page's POST answered): a ``together`` call under way from before it isn't joined, as its
    answer may be of the files as they were."""
    with _LOCK:
        _WRITES[0] += 1


def together[F: Callable[..., Any]](fn: F) -> F:
    """``fn``, its calls with the same arguments that come while one is under way given that one's answer (a copy each,
    so a caller's changes stay its own; its error raised again for each), rather than each worked out again beside it.
    A read many tabs ask at once — the Integrations page's, a dozen of them opened together by its page checks — was
    worked out a dozen times over, each slower for the others: on a busy computer ten seconds each, and every other
    request of that server, the page itself among them, waited behind them. One that comes once it's answered, or
    after a write since it began (``wrote``), works it out afresh."""
    @functools.wraps(fn)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        key = (id(fn), repr(args), repr(sorted(kwargs.items())))
        with _LOCK:
            found = _FLIGHTS.get(key)
            if found is not None and found.writes == _WRITES[0]:
                flight, mine = found, False
            else:
                flight, mine = _Flight(_WRITES[0]), True
                _FLIGHTS[key] = flight
        if not mine:
            flight.done.wait()
            if flight.error is not None:
                raise flight.error
            return copy.deepcopy(flight.answer)
        try:
            flight.answer = fn(*args, **kwargs)
            return copy.deepcopy(flight.answer)
        except BaseException as e:
            flight.error = e
            raise
        finally:
            with _LOCK:
                if _FLIGHTS.get(key) is flight:
                    del _FLIGHTS[key]
            flight.done.set()
    return wrapped  # type: ignore[return-value]


def command() -> bool:
    """Whether this process is one of callboard's tools run as a command (python3 callboard/<tool>.py), and not serving
    pages: its run is short, and the repository's the same from its start to its end unless it changes it itself."""
    if _SERVING[0]:
        return False
    main = getattr(sys.modules.get("__main__"), "__file__", None)
    return bool(main) and os.path.dirname(os.path.abspath(str(main))) == os.path.dirname(os.path.abspath(__file__))


def serving() -> None:
    """This process serves pages from here on (callboard/devpage.py): nothing's kept for its life."""
    _SERVING[0] = True
    changed()


def changed() -> None:
    """The repository was changed (a tag made, a branch checked out): what git said before is dropped, and the files
    read."""
    with _LOCK:
        _COMMAND.clear()
        _TOML.clear()


_TOML: dict[str, tuple[tuple[int, int, int], dict]] = {}   # (a command's TOML files as read: each with the file it was then, under _LOCK)


def toml(path: str) -> dict:
    """A TOML file's tables. In a command the file is read once and what it held said again, while it stays the file
    it was (which file, its size, when it was last written): a tool asks its project's settings and the install's
    catalogues a hundred times a run, and each was a read of the whole file. Each caller has its own copy. Anywhere
    else (a server, another program) it's read each time. What can't be read is raised as open and tomllib raise it."""
    import tomllib
    if not command():
        with open(path, "rb") as fh:
            return tomllib.load(fh)
    st = os.stat(path)
    key = (st.st_ino, st.st_size, st.st_mtime_ns)
    with _LOCK:
        got = _TOML.get(path)
    if got is None or got[0] != key:
        with open(path, "rb") as fh:
            got = (key, tomllib.load(fh))
        with _LOCK:
            _TOML[path] = got
    return copy.deepcopy(got[1])


def _git_words(args: tuple, kwargs: dict) -> list[str]:
    """git's own arguments among a function's (the first list of them), without the options before its command
    (-c <setting>, -C <folder>)."""
    words = next((list(a) for a in (*args, *kwargs.values()) if isinstance(a, (list, tuple))), [])
    while len(words) >= 2 and words[0] in ("-c", "-C"):
        words = words[2:]
    return [str(w) for w in words]


def _git_held(words: list[str]) -> bool:
    """Whether git's answer to those arguments holds for a command's run: the repository's own word (GIT_HOLDS), its
    remotes as listed (remote -v), its tags as listed (tag -l)."""
    if not words:
        return False
    return words[0] in GIT_HOLDS or (words[0] == "remote" and words[1:] in ([], ["-v"])) or (words[0] == "tag" and "-l" in words[1:2])


def _held_in_command(fn: Callable[..., Any], args: tuple, kwargs: dict) -> Any:
    """``fn``'s answer for those arguments, the first one this command got (a copy of it), asked where it is: the
    folder a git command runs in when none's given."""
    key = (fn.__module__, fn.__qualname__, repr(args), repr(sorted(kwargs.items())), os.getcwd())
    with _LOCK:
        if key in _COMMAND:
            return copy.deepcopy(_COMMAND[key])
    got = fn(*args, **kwargs)
    with _LOCK:
        _COMMAND.setdefault(key, got)
    return copy.deepcopy(got)


def asked_once[F: Callable[..., Any]](fn: F) -> F:
    """``fn``, which asks git what its arguments say (git's own in a list): within a command, a question on the
    repository itself (``_git_held``) is asked once; a git command that isn't a read (GIT_READS) drops what's kept
    first. Outside a command, ``fn`` itself."""
    @functools.wraps(fn)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        if not command():
            return fn(*args, **kwargs)
        words = _git_words(args, kwargs)
        if _git_held(words):
            return _held_in_command(fn, args, kwargs)
        try:
            return fn(*args, **kwargs)
        finally:
            if not words or words[0] not in GIT_READS or (words[0] in ("remote", "tag", "branch", "config") and not _reads(words)):
                changed()
    return wrapped  # type: ignore[return-value]


def _reads(words: list[str]) -> bool:
    """Whether a git remote, tag, branch or config command only lists (never adds, moves or deletes)."""
    rest = words[1:]
    if words[0] == "remote":
        return rest in ([], ["-v"]) or rest[:1] in (["get-url"], ["show"])
    if words[0] == "tag":
        return not rest or rest[0] in ("-l", "--list", "--points-at", "--contains", "--merged", "--sort", "-n") or rest[0].startswith("--sort=")
    if words[0] == "branch":
        return not rest or rest[0] in ("-a", "-r", "-l", "--list", "--show-current", "--contains", "--merged", "--no-merged") or rest[0].startswith("--format")
    return rest[:1] in (["--get"], ["--get-all"], ["--list"], ["-l"], ["--get-regexp"])


def held[F: Callable[..., Any]](fn: F) -> F:
    """``fn``, its answer within a command the first one for those arguments (a copy each time): what holds for the
    command's whole run. Outside a command, ``fn`` itself."""
    @functools.wraps(fn)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        return _held_in_command(fn, args, kwargs) if command() else fn(*args, **kwargs)
    return wrapped  # type: ignore[return-value]


_SAME: dict[tuple, tuple[tuple, Any]] = {}   # (by key: the files' stamps when it was worked out, and what it was: under _LOCK)


def stamps(paths: Iterable[str]) -> tuple:
    """Each file as it is now, in the order given: its path, and which file it is, its size and when it was last written
    (None where there's none)."""
    out = []
    for path in paths:
        try:
            st = os.stat(path)
        except OSError:
            out.append((path, None))
            continue
        out.append((path, (st.st_ino, st.st_size, st.st_mtime_ns)))
    return tuple(out)


def while_same[T](key: tuple, paths: Iterable[str], fn: Callable[[], T]) -> T:
    """``fn()``, kept under ``key`` and said again (a copy of it) while every one of ``paths`` is the file it was when
    it was worked out: which files, their size, when each was last written. The files are looked at before ``fn`` runs,
    so one changed while it ran is worked out again next time. What raises is never kept. ``paths`` must name every file
    ``fn`` reads (more is only slower): a file it reads that isn't among them could change unseen."""
    now = stamps(paths)
    with _LOCK:
        got = _SAME.get(key)
    if got is not None and got[0] == now:
        return copy.deepcopy(got[1])
    said = fn()
    with _LOCK:
        _SAME[key] = (now, copy.deepcopy(said))
    return said
