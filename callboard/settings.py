"""Callboard's own settings (callboard/settings.toml), read with the shared settings library (callboard/settingslib: a
copy of MyStandards' settingslib, as the format is MyStandards' SETTINGS.md): what each setting is, the field it gets,
its default, where it's saved and its info — what it does, when to use it, its configuration — so none reaches a page
without them. The Integrations page draws each from what's made here (the library's drawer, settings.js, put into
devui.html), by the setting's id.

    catalog()                      settings.toml, held to the format (settingslib.SettingsError where it isn't)
    tour_page(shared, local, …)    the Tour's settings as the page draws them: the formula, and each formula's own
                                   (callboard/tour.py's as_settings: a formula is data, so its settings are added as data)
    drawer()                       the drawer's script, for the page

The ones moved here so far are the Tour's; the rest are still said where they were (callboard/schemas.py, toolsettings.py).
"""

from __future__ import annotations

import os
from typing import Any

from callboard.settingslib import settingslib

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(HERE, "settings.toml")
DRAWER = os.path.join(HERE, "settingslib", "settings.js")


def catalog() -> settingslib.Catalog:
    """callboard/settings.toml as read, held to the format."""
    return settingslib.load(FILE)


def drawer() -> str:
    """The drawer's script (settings.js), as the page takes it in."""
    with open(DRAWER, encoding="utf-8") as fh:
        return fh.read()


def tour_page(shared: dict, local: dict, legacy: dict, root: str, project_file: str, computer_file: str) -> dict:
    """The Tour's settings for the Integrations page (the library's page(): each definition, and each setting as it
    stands): the formula, and every formula's own settings, each shown while its formula is the one picked, for every
    remote ("*": what [tour] says, all there is where it names none) and for each remote it names. What's saved is
    [tour] as the two files and the KEY=value files from before them lay it (``legacy`` under ``shared`` under
    ``local``); ``project_file`` and ``computer_file`` are the two files' names, as "Saved as" says them (one name for
    both where this computer's file holds it all)."""
    from callboard import tour
    cat = catalog()
    said: dict[str, Any] = {"tour": {**legacy, **tour.laid(shared, local)}}
    named = said["tour"].get("remotes")
    cat.answer("tour_remotes", lambda member: list(named) if isinstance(named, dict) else [])
    cat.store("project", settingslib.MemoryStore(said, project_file))
    cat.store("computer", settingslib.MemoryStore(said, computer_file))
    listed = tour.formulas()
    cat.answer("tour_formulas", lambda member: [[id_, tour.said_as(f)] for id_, f in listed.items()])
    for f in listed.values():
        if "error" in f:
            continue
        cat.add(tour.as_settings(f))
        for name, fn in tour.read_from(f, root).items():   # (a setting read from a file of the project's: its default, worked out)
            cat.answer(name, fn)
    return cat.page()
