#!/usr/bin/env python3
"""The callboard UI's copies of what it wears from Dionysus, taken again.

    python3 callboard/ui/refresh.py ~/Code/Dionysus-Media-Server-Manager

The UI wears the app's themes, but callboard is its own project: it ships copies (this folder), so it needs no Plex Cache
beside it. The themes are the theme kit (theme/: callboard/themekit.py, the one way every dev app takes them, Classic and
Auto its defaults), and app.js's identicon is copied beside it. Run it when the app's look has moved on and the UI should
follow; commit what changed.
"""

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from callboard import themekit  # noqa: E402 — the theme kit every dev app takes its themes through


def main(args: list[str]) -> int:
    """The UI's copies of Dionysus's themes and identicon taken again from the checkout ``args[0]``."""
    if len(args) != 1 or not os.path.isdir(os.path.join(args[0], "dionysus", "web")):
        print((__doc__ or "").split("\n\n")[1])
        return 2
    src = os.path.realpath(args[0])
    try:
        themekit.sync(os.path.join(HERE, "theme"), src)
    except themekit.KitError as e:
        print(e)
        return 1
    with open(os.path.join(src, "dionysus", "web", "app.js"), encoding="utf-8") as fh:
        got = re.search(r"\n( *)(?:/\*\*[^\n]*?\*/ )?function stIdenticon\(id\) \{\n.*?\n\1\}\n", fh.read(), re.S)   # (with its JSDoc, where it has one on its line)
    if got is None:
        print("app.js has no stIdenticon(id)")
        return 1
    with open(os.path.join(HERE, "identicon.js"), "w", encoding="utf-8") as fh:
        fh.write(got.group(0).strip() + "\n")
    print(f"copied the themes and the identicon from {src}")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))))
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "python3 callboard/ui/refresh.py", options=())
    sys.exit(main(sys.argv[1:]) if _rc is None else _rc)
