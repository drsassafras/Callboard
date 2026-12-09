"""What a test needs from the computer it runs on: a Python package, a pinned check tool, a command. Where it isn't
there, the test is skipped as missing it, never quietly: callboard/testfeed.py tells the run so, callboard/unittests.py
holds it to its own rule ([unit] missing: callboard init sets it to warn) and keeps what was missing for the
Environment block (callboard/envcheck.py) and ``callboard install-missing`` (callboard/setup.py), which installs it.

    from callboard.needs import needs

    @needs(package="pytest")                       # a test that needs pytest installed in the project's Python
    def test_…(self): …

    def test_…(self):
        needs(tool="stylelint,eslint", cache=…)()  # inside a test: the tools fetched at their pins (callboard/tools.toml)
        needs(command="node")()                    # a command on the PATH

A skip's reason says it ("needs pytest (package), which isn't installed here: callboard install-missing installs it"), so any
runner shows it, and ``missing`` reads it back.
"""

import functools
import importlib.util
import os
import re
import shutil
import unittest
from collections.abc import Callable
from typing import Any, overload

KINDS = ("package", "tool", "command")
_REASON = re.compile(r"^(?:Skipped: )?needs (\S+) \((package|tool|command)\), which isn't")


def reason(what: str, kind: str) -> str:
    """The skip's reason: what's missing, of which kind, and what puts it there."""
    fix = "'callboard install-missing' installs it (nothing else changes)" if kind != "command" else "install it on this computer"
    return f"needs {what} ({kind}), which isn't {'fetched' if kind == 'tool' else 'installed'} here: {fix}"


def missing(text: str) -> tuple[str, str] | None:
    """A skip's reason read back: (what, kind) where it's a need that wasn't met, else None (a skip of the test's own)."""
    m = _REASON.match(text or "")
    return (m.group(1), m.group(2)) if m else None


def met(package: str = "", tool: str = "", command: str = "", cache: str | None = None) -> str:
    """"" when every need given is met here, else the first one's skip reason."""
    if package and importlib.util.find_spec(package) is None:
        return reason(package, "package")
    if command and shutil.which(command) is None:
        return reason(command, "command")
    if tool:   # (several, with commas: each one that isn't fetched said, so one setup fetches them all)
        from callboard import checks
        known = checks.tools()
        gone = [t for t in tool.split(",") if t not in known or not checks.fetched(t, known[t], cache)]
        if gone:
            return reason(",".join(gone), "tool")
    return ""


class needs:   # (lowercase: used as a decorator, named as one)
    """A need, as a decorator (the test skipped where it isn't met) or called inside a test (``needs(…)()``)."""

    def __init__(self, package: str = "", tool: str = "", command: str = "", cache: str | None = None):
        """What the test needs: a package (its import name), a pinned tool (callboard/tools.toml's key), a command."""
        self.package, self.tool, self.command, self.cache = package, tool, command, cache

    @overload
    def __call__(self, fn: None = None) -> None: ...
    @overload
    def __call__[F: Callable[..., Any]](self, fn: F) -> F: ...

    def __call__(self, fn: Callable[..., Any] | None = None) -> Callable[..., Any] | None:
        """Without ``fn``: the need checked now, the test skipped where it isn't met. With one: it wrapped to check first."""
        if fn is None:
            why = met(self.package, self.tool, self.command, self.cache)
            if why:
                raise unittest.SkipTest(why)
            return None

        @functools.wraps(fn)
        def checked(*args, **kwargs):
            self()
            return fn(*args, **kwargs)
        return checked


def saved_name(root: str) -> str:
    """The file a project's record is kept in: named for that project (its folder's name, and a hash of its whole path),
    so two projects that share a cache folder (both on the default, "callboard") never read each other's."""
    import hashlib
    real = os.path.realpath(root)
    return f"{os.path.basename(real) or 'project'}-{hashlib.sha1(real.encode('utf-8'), usedforsecurity=False).hexdigest()[:12]}.json"


def saved_path(root: str) -> str:
    """Where the last whole run of the tests keeps what they were missing (the project's cache, needs/<project>.json)."""
    from callboard import home
    return os.path.join(home.cache(root), "needs", saved_name(root))
