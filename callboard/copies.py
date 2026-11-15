"""Copies kept in step with their source: a folder in a project that callboard writes whole (a theme kit, a test
template) with a manifest.json of each file's SHA-256, never edited by hand. One way to write such a folder and to say
whether it's still as written, for every kind of copy (callboard/themekit.py's kits, callboard/templates.py's tests).

    digest(files)            {path: SHA-256} of files made ({path: bytes})
    present(folder)          {path: SHA-256} of what's in the folder now, the manifest left out
    edited(folder, want)     what isn't as written: "<path>: changed | added | gone" ([] when it is)
    write(folder, files)     the folder written whole (what was there and isn't now taken away); what changed
"""

from __future__ import annotations

import hashlib
import os

MANIFEST = "manifest.json"
SKIP = (".DS_Store", "__pycache__")


def digest(files: dict[str, bytes]) -> dict[str, str]:
    """{path: SHA-256} of files made ({path: bytes}), the manifest left out: what a manifest lists."""
    return {k: hashlib.sha256(v).hexdigest() for k, v in sorted(files.items()) if k != MANIFEST}


def present(folder: str) -> dict[str, str]:
    """{path: SHA-256} of what's in ``folder`` now, the manifest (and Python's caches) left out."""
    out = {}
    for dirpath, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        for n in sorted(names):
            if n in SKIP or n.endswith(".pyc"):
                continue
            full = os.path.join(dirpath, n)
            rel = os.path.relpath(full, folder).replace(os.sep, "/")
            if rel != MANIFEST:
                with open(full, "rb") as fh:
                    out[rel] = hashlib.sha256(fh.read()).hexdigest()
    return out


def edited(folder: str, want: dict[str, str]) -> list[str]:
    """What in ``folder`` isn't as its manifest (``want``) says: "<path>: changed | added | gone"; [] when it is."""
    have = present(folder)
    return ([f"{k}: changed" for k in sorted(want) if k in have and have[k] != want[k]]
            + [f"{k}: added" for k in sorted(have) if k not in want] + [f"{k}: gone" for k in sorted(want) if k not in have])


def write(folder: str, files: dict[str, bytes]) -> list[str]:
    """``files`` (its manifest among them) written into ``folder``, what was there and isn't now taken away first, so
    nothing stale stays; the paths that changed."""
    before = present(folder) if os.path.isfile(os.path.join(folder, MANIFEST)) else {}
    for rel in before:
        if rel not in files:
            os.remove(os.path.join(folder, rel))
    for rel, data in files.items():
        path = os.path.join(folder, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
    for dirpath, dirs, names in sorted(os.walk(folder), key=lambda w: -len(w[0])):
        if dirpath != folder and not dirs and not names:
            os.rmdir(dirpath)
    after = digest(files)
    return sorted(k for k in after if before.get(k) != after[k]) + sorted(k for k in before if k not in after)
