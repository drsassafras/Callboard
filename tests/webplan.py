#!/usr/bin/env python3
"""What DHTML checks beyond callboard's own files: callboard.toml's [dhtml] plan, the command callboard's web check
(callboard tool webcheck) runs first and reads as JSON.

    python3 tests/webplan.py

"a11y": the pages the accessibility check draws (axe-core), and html-validate as they're drawn (html_as_drawn) — every
page the page checks open (tests/pagechecks.json: callboard ui on its sample project, tests/pagechecks_server.py), each
in each theme (Classic and Dionysus), light and dark, waited for as the page checks wait for it. "files": none — the dev UI is one page
(callboard/devui.html) that draws everything it shows from what it asks the server, so what it draws is read as drawn,
not as a file the plan writes.
"""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMES = ("light", "dark")
THEMES = {"classic": "Classic", "dionysus": "Dionysus"}   # (the theme kit's, as the dev UI's picker offers them: devui.html pickers)


def a11y() -> dict:
    """The accessibility check's pages: each page the page checks open, in each theme, light and dark."""
    with open(os.path.join(ROOT, "tests", "pagechecks.json"), encoding="utf-8") as fh:
        plan = json.load(fh)
    servers = {name: {k: spec[k] for k in ("cmd", "env", "ready") if k in spec} for name, spec in plan["servers"].items()}
    pages = [dict(page, label=f"{page.get('label') or page['path']} {name} {scheme}", scheme=scheme,
                  storage=dict(page.get("storage") or {}, **{"pc-theme": json.dumps({"theme": theme, "mode": scheme})}))
             for page in plan["pages"] for theme, name in THEMES.items() for scheme in SCHEMES]
    return {"servers": servers, "pages": pages, "wait_for": plan.get("wait_for", ""), "settle": plan.get("settle", 0)}


def main() -> int:
    json.dump({"files": [], "a11y": a11y()}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.path.insert(0, ROOT)
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "python3 tests/webplan.py", options=())
    sys.exit(main() if _rc is None else _rc)
