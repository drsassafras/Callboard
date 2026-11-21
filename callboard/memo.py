"""Work done once a read: what a page's request asks of the project again and again (git's word, the files it tracks,
the templates, what its own settings keep), worked out the first time it's asked within that read and kept until the
read's done. Outside one (a run of callboard on the command line) nothing is kept here: each call does its work.

    with memo.once():         a read: within it, each function marked @kept answers each set of arguments once
    @kept                     a function whose answer, within a read, is the first one (a copy of it, so the caller's
                              changes stay its own)
    read(fn)                  ``fn``, each call of it one read (a page's request: /api/gates)
    cleared(d)                a module's own cache (a dict), emptied as each read starts: what it kept for the last one
                              isn't taken for this one (the project may have changed between the two)
"""

from __future__ import annotations

import contextlib
import copy
import functools
import threading
from collections.abc import Callable, Iterator
from typing import Any, TypeVar

F = TypeVar("F", bound=Callable[..., Any])

_HERE = threading.local()   # (each request is served on its own thread: what's kept is that read's alone)
_CLEARED: list[dict] = []


@contextlib.contextmanager
def once() -> Iterator[None]:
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


def kept(fn: F) -> F:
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


def cleared(d: dict) -> dict:
    """``d``, a module's cache, emptied as each read starts."""
    _CLEARED.append(d)
    return d


def read(fn: F) -> F:
    """``fn``, each call of it one read (``once``)."""
    @functools.wraps(fn)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        with once():
            return fn(*args, **kwargs)
    return wrapped  # type: ignore[return-value]
