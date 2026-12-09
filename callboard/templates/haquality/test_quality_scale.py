"""Home Assistant quality tests (a shared test from callboard: haquality): what every Home Assistant integration should
do, tried in a real Home Assistant — the tests of the Integration Quality Scale that are the same for every
integration, so no project writes them again. Run by the project's own tests, in Home Assistant's test harness
(pytest-homeassistant-custom-component, with asyncio_mode = "auto"), each check a test of its own (test_<check>).

What's the project's own is beside this folder, never in it: ../quality_scale.json, a config entry that sets up —

    {"title": "Pellet stove", "unique_id": "pellet_stove", "data": {"name": "Pellet stove"}, "options": {"source": "sensor.power"}}

and, where setting up reaches for a device or a service, a fixture named ``quality_scale_setup`` in the project's own
conftest.py that stands in for it (asked for before each check, where there is one).

A check is left out only where the project's callboard.toml says why ([templates.haquality.checks] <check> =
"<reason>"; all of them: [templates.haquality] opt_out = "<reason>"): its test is skipped, with the reason.

Never edit this folder by hand: 'callboard tool shared sync' writes it, and Shared Code says when it's been changed.
"""

from __future__ import annotations

import importlib
import json
import os
import re
import sys
import tomllib
from typing import Any

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))   # (the project: this copy is in its tests/callboard_haquality)
SETTINGS = os.path.join(os.path.dirname(HERE), "quality_scale.json")
NAME = "haquality"
SECRET = re.compile(r"password|passwd|secret|token|api_?key|credential", re.I)   # (a key of the entry's that names a secret)


def _own_components(root: str) -> None:
    """The project's custom_components/ made the one Python imports, before Home Assistant's test harness puts its own
    first (it has one too, and a test that runs alone would be handed that one: "Integration not found")."""
    if os.path.isdir(os.path.join(root, "custom_components")):
        if root not in sys.path:
            sys.path.insert(0, root)
        importlib.import_module("custom_components")


_own_components(ROOT)


def _toml() -> dict:
    """The project's callboard.toml, {} where it can't be read."""
    try:
        with open(os.path.join(ROOT, "callboard.toml"), "rb") as fh:
            return tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def _opt_outs() -> tuple[str, dict[str, str]]:
    """What the project's callboard.toml leaves out, and why: (the whole template's reason, {check: reason})."""
    said = (_toml().get("templates") or {}).get(NAME) or {}
    checks = said.get("checks")
    return str(said.get("opt_out") or ""), {k: str(v) for k, v in (checks.items() if isinstance(checks, dict) else ())}


def _integration() -> tuple[str, str]:
    """The integration under test: (its package as Python imports it, its domain) — the folder callboard.toml's
    [config] package names, else the first of custom_components/ with a manifest.json that names its domain."""
    named = str((_toml().get("config") or {}).get("package") or "").strip("/")
    base = os.path.join(ROOT, "custom_components")
    folders = [named] if named else [f"custom_components/{n}" for n in (sorted(os.listdir(base)) if os.path.isdir(base) else [])]
    for folder in folders:
        try:
            with open(os.path.join(ROOT, folder, "manifest.json"), encoding="utf-8") as fh:
                domain = json.load(fh).get("domain")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(domain, str) and domain:
            return folder.replace("/", "."), domain
    raise AssertionError("no Home Assistant integration here: a folder of custom_components with a manifest.json that names its domain")


def _settings() -> dict:
    """The project's own: the config entry these tests set up (tests/quality_scale.json)."""
    try:
        with open(SETTINGS, encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError) as e:
        raise AssertionError(f"tests/quality_scale.json can't be read ({e}): a config entry that sets up — its title, unique_id, data and options") from None
    if not isinstance(got, dict):
        raise AssertionError("tests/quality_scale.json: a table — a config entry's title, unique_id, data and options")
    return got


def _hold(true: Any, wrong: str) -> None:
    """The check failed, saying what's wrong, where that isn't true."""
    if not true:
        raise AssertionError(wrong)


def _wanted(check: str) -> None:
    """The check run, unless callboard.toml leaves it out with a reason (skipped then, with it)."""
    whole, checks = _opt_outs()
    if whole or checks.get(check):
        pytest.skip(f"left out in callboard.toml: {whole or checks[check]}")


def _ha(name: str) -> Any:
    """One of Home Assistant's modules (or its test harness's), loaded when a check needs it."""
    return importlib.import_module(name)


@pytest.fixture(autouse=True)
def _quality_scale_ready(request: pytest.FixtureRequest) -> None:
    """Home Assistant let to load custom_components/, and the project's own stand-in for its device or service
    (its ``quality_scale_setup`` fixture) where it has one."""
    request.getfixturevalue("enable_custom_integrations")
    try:
        request.getfixturevalue("quality_scale_setup")
    except pytest.FixtureLookupError:   # (nothing here to stand in for)
        pass


async def _setup(hass: Any) -> Any:
    """The entry of tests/quality_scale.json, set up in this Home Assistant."""
    said = _settings()
    _, domain = _integration()
    entry = _ha("pytest_homeassistant_custom_component.common").MockConfigEntry(
        domain=domain, title=said.get("title") or domain, data=said.get("data") or {}, options=said.get("options") or {}, unique_id=said.get("unique_id") or None)
    entry.add_to_hass(hass)
    _hold(await hass.config_entries.async_setup(entry.entry_id), "the entry of tests/quality_scale.json didn't set up")
    await hass.async_block_till_done()
    return entry


def _entities(hass: Any, entry: Any) -> list:
    """The entry's entities, as the entity registry has them."""
    registry = _ha("homeassistant.helpers.entity_registry")
    return list(registry.async_entries_for_config_entry(registry.async_get(hass), entry.entry_id))


def _secrets(table: Any, named: bool = False) -> list[str]:
    """Every value a table keeps under a key that names a secret (a password, a key, a token), however deep."""
    if isinstance(table, dict):
        return [s for k, v in table.items() for s in _secrets(v, named or bool(SECRET.search(str(k))))]
    if isinstance(table, list):
        return [s for v in table for s in _secrets(v, named)]
    return [str(table)] if named and isinstance(table, str | int) and not isinstance(table, bool) and len(str(table)) > 3 else []


async def test_sets_up_and_unloads(hass: Any) -> None:
    """The entry sets up, and unloads again, with no restart."""
    _wanted("sets_up_and_unloads")
    state = _ha("homeassistant.config_entries").ConfigEntryState
    entry = await _setup(hass)
    _hold(entry.state is state.LOADED, f"set up, the entry is {entry.state}")
    _hold(await hass.config_entries.async_unload(entry.entry_id), "the entry didn't unload")
    await hass.async_block_till_done()
    _hold(entry.state is state.NOT_LOADED, f"unloaded, the entry is {entry.state}")


async def test_reloads(hass: Any) -> None:
    """The entry reloads and is set up again."""
    _wanted("reloads")
    entry = await _setup(hass)
    _hold(await hass.config_entries.async_reload(entry.entry_id), "the entry didn't reload")
    await hass.async_block_till_done()
    _hold(entry.state is _ha("homeassistant.config_entries").ConfigEntryState.LOADED, f"reloaded, the entry is {entry.state}")


async def test_entities_registered(hass: Any) -> None:
    """Every entity the integration makes is in the entity registry: each has its unique ID."""
    _wanted("entities_registered")
    _, domain = _integration()
    entry = await _setup(hass)
    known = {e.entity_id for e in _entities(hass, entry)}
    made = {entity_id for entity_id, source in _ha("homeassistant.helpers.entity").entity_sources(hass).items() if source.get("domain") == domain}
    _hold(not made - known, f"not in the entity registry (no unique ID): {', '.join(sorted(made - known))}")


async def test_entities_named(hass: Any) -> None:
    """Every entity has has_entity_name, and a name from the translations, its device class or its device."""
    _wanted("entities_named")
    entry = await _setup(hass)
    for e in _entities(hass, entry):
        _hold(e.has_entity_name, f"{e.entity_id} doesn't set has_entity_name")
        _hold(e.translation_key or e.original_device_class or e.device_class or e.original_name is None, f"{e.entity_id} is named in the code ({e.original_name!r}): a translation key names it in every language")


async def test_entities_in_devices(hass: Any) -> None:
    """Every entity belongs to a device."""
    _wanted("entities_in_devices")
    entry = await _setup(hass)
    loose = sorted(e.entity_id for e in _entities(hass, entry) if not e.device_id)
    _hold(not loose, f"in no device: {', '.join(loose)}")


async def test_diagnostics_redacted(hass: Any) -> None:
    """The entry's diagnostics can be asked for, and say nothing the entry keeps secret."""
    _wanted("diagnostics_redacted")
    package, _ = _integration()
    entry = await _setup(hass)
    try:
        module = _ha(f"{package}.diagnostics")
    except ImportError as e:
        raise AssertionError(f"the integration has no diagnostics ({e})") from None
    said = json.dumps(await module.async_get_config_entry_diagnostics(hass, entry), default=str)
    told = sorted({s for s in _secrets({**entry.data, **entry.options}) if s in said})
    _hold(not told, f"the diagnostics say what the entry keeps secret: {len(told)} of its values (redact them: async_redact_data)")


async def test_removes_cleanly(hass: Any) -> None:
    """Removing the entry takes its entities and its devices with it."""
    _wanted("removes_cleanly")
    entry = await _setup(hass)
    devices = _ha("homeassistant.helpers.device_registry")
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    left = sorted(e.entity_id for e in _entities(hass, entry))
    _hold(not left, f"still in the entity registry: {', '.join(left)}")
    kept = devices.async_entries_for_config_entry(devices.async_get(hass), entry.entry_id)
    _hold(not kept, f"still in the device registry: {', '.join(str(d.name) for d in kept)}")
