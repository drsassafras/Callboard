"""The languages callboard supports, and what of it each one has (callboard/languages.toml): the one list the blocks read.

    languages()          {id: {"name", "files", "tests", "coverage", "validation", "environment"}}, in the file's order
    gap(value)           why an aspect isn't there yet ("" where a tool does it)
    measured()           the languages Coverage reads, by id
    code_globs()         the files of the code Coverage measures, every measured language's (callboard/unedited.py)
"""

from __future__ import annotations

import os
import tomllib

from callboard import home

FILE = os.path.join(home.LIB, "languages.toml")
ASPECTS = ("tests", "coverage", "validation", "environment")


def languages() -> dict[str, dict]:
    """Every language callboard supports, by id (its Unit Tests runner's), in the file's order."""
    with open(FILE, "rb") as fh:
        return tomllib.load(fh)


def gap(value: object) -> str:
    """Why that aspect isn't there yet: a gap's reason; "" where a tool does it."""
    return str(value.get("gap") or "") if isinstance(value, dict) else ""


def measured() -> list[str]:
    """The languages whose coverage callboard/coverage.py reads."""
    return [k for k, v in languages().items() if not gap(v.get("coverage"))]


def code_globs() -> tuple[str, ...]:
    """The files of the code Coverage measures, as globs: an edit to one is an edit to the code (callboard/unedited.py)."""
    got = languages()
    return tuple(g for k in measured() for g in got[k].get("files") or ())
