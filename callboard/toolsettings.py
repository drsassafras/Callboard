"""A check tool's own settings, set layer by layer: the few each tool is most often told, as its own words say them.

Each is one of the tool's real settings (``key``: its name in the tool's own config), never one of callboard's making.
The project's are in the file the tool reads (the package.json's "stylelint", "eslint" and "htmlvalidate"): the Project
tab writes there, so the project's own runs of the tool hold the same. Mine (callboard.local.toml) and my standard's are
in callboard's files, as ``[<id>] <name>``, and laid over the project's when callboard runs the tool: local over my
standard over the project's. Everything else a tool can be told is set in its own file (the page's Advanced line).

    OPTIONS            {tool: [{"name", "key", "label", "sub", "kind": "choice" or "list", "choices"?, "info"}]}
    layers(...)        each layer that sets one, lowest first: {"layer", "values": {name: value}}
    in_effect(...)     {name: {"value", "from"}}: the layers together
    settings(...)      the tool's own config with the layers laid over it: what the run hands the tool
    write(...)         one of the project's, written into its package.json
"""

from __future__ import annotations

import json
import os

OPTIONS: dict[str, list[dict]] = {
    "stylelint": [
        {"name": "stylelint_rules", "key": "extends", "label": "Rules it starts from", "sub": "Stylelint's own published sets", "kind": "choice",
         "choices": [["stylelint-config-recommended", "Recommended"], ["stylelint-config-standard", "Standard"]],
         "info": "Both are published by the Stylelint team. Recommended (stylelint-config-recommended) flags likely mistakes only: unknown properties, "
                 "invalid colours, duplicate selectors. Standard (stylelint-config-standard) includes Recommended and adds style conventions, such as "
                 "modern colour notation and naming patterns, so it flags much more. It's Stylelint's \"extends\"."},
        {"name": "stylelint_skip", "key": "ignoreFiles", "label": "Files to skip", "sub": "globs Stylelint leaves alone", "kind": "list",
         "info": "Files Stylelint doesn't read, as globs with commas between them (web/vendor/**): code that isn't the project's to fix. It's Stylelint's \"ignoreFiles\"."},
    ],
    "eslint": [
        {"name": "eslint_scripts", "key": "sourceType", "label": "Scripts are", "sub": "how the pages load them", "kind": "choice",
         "choices": [["script", "Classic scripts"], ["module", "Modules"]],
         "info": "How ESLint reads each file. Classic scripts are loaded with a plain <script> and share the page's globals. Modules are loaded with "
                 "type=\"module\" and may use import and export. Read the wrong way, import and export are reported as errors. It's ESLint's \"sourceType\"."},
    ],
    "htmlvalidate": [
        {"name": "htmlvalidate_rules", "key": "extends", "label": "Rules it starts from", "sub": "html-validate's own presets", "kind": "choice",
         "choices": [["html-validate:recommended", "Recommended"], ["html-validate:standard", "Standard"], ["html-validate:document", "Document"]],
         "info": "html-validate's own presets. Standard holds the pages to the HTML standard alone. Recommended adds html-validate's own advice on "
                 "accessibility and style, so it flags more. Document adds what only a whole page can be held to, such as a doctype and a lang. "
                 "It's html-validate's \"extends\"."},
    ],
    "typescript": [
        {"name": "typescript_strict", "key": "compilerOptions.strict", "label": "Strict mode", "sub": "every strict type check on", "kind": "choice", "choices": [[True, "Strict"]], "flag": "--strict",
         "info": "Turns on TypeScript's whole family of strict checks at once: no implicit any, strict null checks and the rest. Unset, only the "
                 "plainest mistakes are reported. It's TypeScript's \"strict\", under compilerOptions."},
        {"name": "typescript_checkjs", "key": "compilerOptions.checkJs", "label": "Plain JavaScript files", "sub": "the .js files, not only .ts", "kind": "choice", "choices": [[True, "Check them"]], "flag": "--checkJs",
         "info": "Whether TypeScript reports type mistakes in the project's .js files too, going by their JSDoc comments and what it can work "
                 "out. Unset, .js files are read but nothing in them is reported. It's TypeScript's \"checkJs\", under compilerOptions."},
    ],
    "axe": [
        {"name": "axe_standard", "key": "standard", "label": "Standard it tests against", "sub": "axe-core's WCAG rule sets", "kind": "choice",
         "choices": [["wcag2a", "WCAG A"], ["wcag2aa", "WCAG AA"], ["wcag22aa", "WCAG 2.2 AA"]],
         "info": "Which accessibility standard the pages are held to. WCAG A is the minimum level; AA includes A and is what most laws and "
                 "policies ask for; WCAG 2.2 AA adds the newest criteria. Unset, axe-core runs all its standard rules, its own best-practice advice "
                 "among them. It's axe-core's \"runOnly\", by tag."},
        {"name": "axe_skip", "key": "skip", "label": "Rules to leave out", "sub": "axe-core's rule ids", "kind": "list",
         "info": "Rules axe-core doesn't run, by id with commas between them (color-contrast, region). Each finding names its rule. "
                 "It's axe-core's \"rules\", each set to enabled: false."},
    ],
    "pages": [
        {"name": "pages_probes", "key": "probes", "label": "Checks to run", "sub": "all of them, unless named", "kind": "list",
         "info": "Which of the page checks run, by name with commas between them: steady_clicks, stays_open, survives_reload, keeps_typing, "
                 "search_holds, focus_holds, no_surprise_scroll, keeps_selection, info_buttons, info_popovers, revert_buttons, no_default_words. "
                 "Unset, every one runs. It's the page checks' \"probes\"."},
        {"name": "pages_wait", "key": "live_wait", "label": "Wait for the page's own updates", "sub": "how long each page is watched", "kind": "number", "unit": "ms",
         "info": "How long, in milliseconds, a page is watched for its own updates before a check decides it kept what it should (what was "
                 "open, typed or selected). Longer catches pages that redraw slowly, and makes the run longer. Unset, it's 4000. "
                 "It's the page checks' \"live_wait\"."},
    ],
    # (Unit Tests' runners: pytest's where the project's Python tests are pytest's, go test's)
    "python": [
        {"name": "pytest_paths", "key": "testpaths", "label": "Where the tests are", "sub": "the folders pytest looks in", "kind": "list", "flag": "{}", "each": True, "positional": True,
         "sep": " ", "info": "The folders pytest collects tests from when a run names none, with commas between them (tests, integration). Unset, it "
                             "looks through the whole project. It's pytest's \"testpaths\"."},
        {"name": "pytest_warnings", "key": "filterwarnings", "label": "Warnings", "sub": "which ones fail a test, or are hidden", "kind": "list", "flag": "-W{}", "each": True,
         "sep": "\n", "info": "What pytest does with warnings the code raises, one filter each with commas between them: error makes every warning fail its "
                              "test, ignore::DeprecationWarning hides those, error::ResourceWarning fails on that kind alone. Unset, warnings are "
                              "listed and nothing fails. It's pytest's \"filterwarnings\"."},
    ],
    "go": [
        {"name": "gotest_race", "key": "race", "label": "Race detector", "sub": "catches unsynchronised access", "kind": "choice", "choices": [[True, "On"]], "flag": "-race",
         "info": "Runs the tests with Go's race detector, which fails a test when two goroutines touch the same memory without "
                 "synchronisation. It finds real bugs and makes the run several times slower. It's go test's -race flag."},
        {"name": "gotest_short", "key": "short", "label": "Short mode", "sub": "skip the tests marked long", "kind": "choice", "choices": [[True, "On"]], "flag": "-short",
         "info": "Tells the tests to take their quick path: a test that checks testing.Short() skips its slow part. Tests that don't check "
                 "it run as usual. It's go test's -short flag."},
        {"name": "gotest_tags", "key": "tags", "label": "Build tags", "sub": "which test files are built", "kind": "list", "flag": "-tags={}",
         "info": "Go build tags the tests are built with, with commas between them (integration, e2e): test files that are only built under "
                 "a tag only run when it's named. It's go test's -tags flag."},
    ],
    "ruff": [
        {"name": "ruff_rules", "key": "lint.select", "label": "Rules it checks", "sub": "Ruff's rule codes, or their first letters", "kind": "list",
         "info": "Which of Ruff's rules are on, as its codes or their prefixes with commas between them: E and W (pycodestyle), F (Pyflakes), I (import "
                 "order), B (bugbear), UP (pyupgrade), D (docstrings), ALL (every rule). Unset, Ruff checks E4, E7, E9 and F. It's Ruff's \"select\", under [lint]."},
        {"name": "ruff_line", "key": "line-length", "label": "Line length", "sub": "the longest line it allows", "kind": "number", "unit": "characters",
         "info": "The longest line Ruff's line-too-long rule (E501) allows, and the width its formatter wraps to. Unset, it's 88. It's Ruff's \"line-length\"."},
        {"name": "ruff_skip", "key": "extend-exclude", "label": "Files to skip", "sub": "added to what Ruff skips already", "kind": "list",
         "info": "Files and folders Ruff doesn't read, as globs with commas between them, added to the ones it always skips (.git, .venv, node_modules, "
                 "build and the like). It's Ruff's \"extend-exclude\"."},
    ],
    "pyright": [
        {"name": "pyright_mode", "key": "typeCheckingMode", "label": "How strict", "sub": "pyright's own modes", "kind": "choice",
         "choices": [["off", "Off"], ["basic", "Basic"], ["standard", "Standard"], ["strict", "Strict"]],
         "info": "pyright's own rule sets. Off reports only syntax and import errors. Basic adds the type errors most code agrees on. Standard, what "
                 "pyright uses when nothing is set, adds more, such as wrong overrides. Strict turns nearly every check on, and asks for type "
                 "annotations everywhere. It's pyright's \"typeCheckingMode\"."},
        {"name": "pyright_skip", "key": "ignore", "label": "Files to say nothing of", "sub": "read, but never reported", "kind": "list",
         "info": "Files and folders pyright reports nothing in, as paths or globs with commas between them. They're still read where other code "
                 "imports them, so their types are known. It's pyright's \"ignore\"."},
    ],
    "shellcheck": [
        {"name": "shellcheck_shell", "key": "shell", "label": "Scripts are written for", "sub": "the shell whose rules they're read by", "kind": "choice",
         "choices": [["sh", "sh (POSIX)"], ["bash", "Bash"], ["dash", "Dash"], ["ksh", "Ksh"]],
         "info": "The shell ShellCheck reads the scripts as. sh holds them to what every POSIX shell understands, so Bash's own additions (arrays, "
                 "[[ ]]) are reported; Bash, Dash and Ksh each allow their own. Unset, it goes by each script's first line (#!/bin/bash). "
                 "It's ShellCheck's \"shell\"."},
        {"name": "shellcheck_disable", "key": "disable", "label": "Checks to leave out", "sub": "ShellCheck's codes", "kind": "list",
         "info": "Checks ShellCheck doesn't make, as its codes with commas between them (SC2086, SC1091). Each finding names its code, and "
                 "shellcheck.net/wiki/SC2086 says what it means. It's ShellCheck's \"disable\"."},
        {"name": "shellcheck_enable", "key": "enable", "label": "Optional checks to add", "sub": "off unless asked for", "kind": "list",
         "info": "Checks ShellCheck only makes when asked, by name with commas between them: require-variable-braces, quote-safe-variables, "
                 "check-unassigned-uppercase, add-default-case, avoid-nullary-conditions and more, or all for every one. "
                 "\"shellcheck --list-optional\" lists them. It's ShellCheck's \"enable\"."},
    ],
    "actionlint": [
        {"name": "actionlint_runners", "key": "self-hosted-runner.labels", "label": "Self-hosted runner labels", "sub": "your own runners' names", "kind": "list",
         "info": "The labels of runners you host yourself, with commas between them (linux.2xlarge, gpu). actionlint knows GitHub's own runners "
                 "(ubuntu-latest and the like) and reports any other runs-on label as a mistake unless it's named here. "
                 "It's actionlint's \"self-hosted-runner: labels\"."},
        {"name": "actionlint_variables", "key": "config-variables", "label": "Configuration variables", "sub": "the vars.* the workflows may read", "kind": "list",
         "info": "The names of the configuration variables set for the repository or organisation on GitHub, with commas between them "
                 "(DEPLOY_ENV, AWS_REGION). With some named, a workflow that reads any other vars.NAME is reported; unset, they aren't checked. "
                 "It's actionlint's \"config-variables\"."},
    ],
    "govet": [
        {"name": "govet_skip", "key": "skip", "label": "Analyzers to leave out", "sub": "go vet's own checks, by name", "kind": "list",
         "info": "go vet's analyzers that aren't run, by name with commas between them (composites, structtag, unusedresult). Each finding is one "
                 "analyzer's, and \"go tool vet help\" lists them. Each is passed as its own flag, -composites=false."},
        {"name": "govet_tags", "key": "tags", "label": "Build tags", "sub": "which files are vetted", "kind": "list",
         "info": "Go build tags the code is vetted with, with commas between them (integration, e2e): files that are only built under a tag are "
                 "only checked when it's named. It's go vet's -tags flag."},
    ],
    "mypy": [
        {"name": "mypy_strict", "key": "strict", "label": "Strict mode", "sub": "every optional check on", "kind": "choice", "choices": [[True, "Strict"]], "flag": "--strict",
         "info": "Turns on all of mypy's optional strictness checks at once: untyped functions, missing annotations, implicit Any and more. "
                 "Unset, mypy only checks the code that has annotations. It's mypy's \"strict\"."},
        {"name": "mypy_missing", "key": "ignore_missing_imports", "label": "Imports with no types", "sub": "packages that ship none", "kind": "choice", "choices": [[True, "Ignore them"]],
         "flag": "--ignore-missing-imports",
         "info": "What mypy does about an imported package that has no type information. Ignored, it says nothing and treats what's imported as Any. "
                 "Unset, each such import is reported. It's mypy's \"ignore_missing_imports\"."},
    ],
    "flake8": [
        {"name": "flake8_line", "key": "max-line-length", "label": "Line length", "sub": "the longest line it allows", "kind": "number", "unit": "characters", "flag": "--max-line-length={}",
         "info": "The longest line flake8 allows before it reports E501. Unset, it's 79. It's flake8's \"max-line-length\"."},
        {"name": "flake8_ignore", "key": "extend-ignore", "label": "Checks to leave out", "sub": "added to what flake8 leaves out already", "kind": "list", "flag": "--extend-ignore={}",
         "info": "Codes flake8 doesn't report, with commas between them (E203, W503, or a whole group: E1), added to the few it leaves out "
                 "when nothing is set. It's flake8's \"extend-ignore\"."},
        {"name": "flake8_skip", "key": "extend-exclude", "label": "Files to skip", "sub": "added to what flake8 skips already", "kind": "list", "flag": "--extend-exclude={}",
         "info": "Files and folders flake8 doesn't read, as globs with commas between them, added to the ones it always skips (.git, __pycache__, "
                 ".tox and the like). It's flake8's \"extend-exclude\"."},
    ],
    "pylint": [
        {"name": "pylint_disable", "key": "disable", "label": "Messages to leave out", "sub": "by name, code or group", "kind": "list", "flag": "--disable={}", "section": "MESSAGES CONTROL",
         "info": "Messages pylint doesn't report, with commas between them: a name (missing-module-docstring), a code (C0114), or a whole group "
                 "(C convention, R refactor, W warning). It's pylint's \"disable\"."},
        {"name": "pylint_line", "key": "max-line-length", "label": "Line length", "sub": "the longest line it allows", "kind": "number", "unit": "characters", "flag": "--max-line-length={}", "section": "FORMAT",
         "info": "The longest line pylint allows before it reports line-too-long (C0301). Unset, it's 100. It's pylint's \"max-line-length\"."},
    ],
    "black": [
        {"name": "black_line", "key": "line-length", "label": "Line length", "sub": "the width it wraps to", "kind": "number", "unit": "characters", "flag": "--line-length={}",
         "info": "The width black wraps the code to: a file laid out to another width is reported as one black would change. Unset, it's 88. "
                 "It's black's \"line-length\"."},
    ],
    "isort": [
        {"name": "isort_profile", "key": "profile", "label": "Style it follows", "sub": "isort's own profiles", "kind": "choice", "flag": "--profile={}",
         "choices": [["black", "Black"], ["google", "Google"], ["django", "Django"], ["pycharm", "PyCharm"]],
         "info": "One of isort's built-in profiles: how the imports are wrapped and grouped so they agree with another tool or a house style. "
                 "Black matches black's layout, the usual choice beside it. Unset, isort uses its own style. It's isort's \"profile\"."},
        {"name": "isort_line", "key": "line_length", "label": "Line length", "sub": "the width imports wrap to", "kind": "number", "unit": "characters", "flag": "--line-length={}",
         "info": "The width isort wraps a long import to. Unset, it's 79 (88 with the Black profile). It's isort's \"line_length\"."},
        {"name": "isort_skip", "key": "extend_skip_glob", "label": "Files to skip", "sub": "added to what isort skips already", "kind": "list", "flag": "--extend-skip-glob={}", "each": True,
         "info": "Files isort doesn't read, as globs with commas between them (migrations/*, */generated/*), added to the ones it always skips. "
                 "It's isort's \"extend_skip_glob\"."},
    ],
    "pydocstyle": [
        {"name": "pydocstyle_convention", "key": "convention", "label": "Docstring style", "sub": "pydocstyle's own conventions", "kind": "choice", "flag": "--convention={}",
         "choices": [["pep257", "PEP 257"], ["google", "Google"], ["numpy", "NumPy"]],
         "info": "Which docstring style the code is held to: each convention is a set of pydocstyle's checks. PEP 257 is Python's own; Google and "
                 "NumPy are the two common section styles (Args: and Parameters). Unset, nearly every check runs. It's pydocstyle's \"convention\"."},
        {"name": "pydocstyle_ignore", "key": "add-ignore", "label": "Checks to leave out", "sub": "added to what's left out already", "kind": "list", "flag": "--add-ignore={}", "joined": True,
         "info": "Codes pydocstyle doesn't report, with commas between them (D100 a module with no docstring, D107 an __init__ with none), added to "
                 "the ones its convention leaves out. It's pydocstyle's \"add-ignore\"."},
    ],
    "bandit": [
        {"name": "bandit_skips", "key": "skips", "label": "Tests to leave out", "sub": "bandit's test ids", "kind": "list", "flag": "--skip={}",
         "info": "Security tests bandit doesn't run, by id with commas between them (B101 use of assert, B404 importing subprocess). Each finding "
                 "names its id. It's bandit's \"skips\"."},
    ],
    "hadolint": [
        {"name": "hadolint_ignored", "key": "ignored", "label": "Rules to leave out", "sub": "hadolint's and ShellCheck's codes", "kind": "list", "flag": "--ignore={}", "each": True,
         "info": "Rules hadolint doesn't report, by code with commas between them: its own (DL3008 pin versions in apt-get install) and ShellCheck's "
                 "for the RUN lines (SC2086). It's hadolint's \"ignored\"."},
        {"name": "hadolint_registries", "key": "trustedRegistries", "label": "Trusted registries", "sub": "where images may come from", "kind": "list", "flag": "--trusted-registry={}", "each": True,
         "info": "The registries a FROM line may pull from, with commas between them (docker.io, ghcr.io). With some named, an image from "
                 "anywhere else is reported (DL3026); unset, any is allowed. It's hadolint's \"trustedRegistries\"."},
    ],
}
# The linters' settings files, as each tool looks for its own: the first of these the project keeps its settings in
# (the file, how it's written, the section), else the first of all, made. pylint keeps an option in whichever section
# has it ("*": its own names for them, where it's new).
HOMES = {
    "mypy": [("mypy.ini", "ini", "mypy"), (".mypy.ini", "ini", "mypy"), ("pyproject.toml", "toml", "tool.mypy"), ("setup.cfg", "ini", "mypy")],
    "flake8": [(".flake8", "ini", "flake8"), ("setup.cfg", "ini", "flake8"), ("tox.ini", "ini", "flake8")],
    "pylint": [(".pylintrc", "ini", "*"), ("pylintrc", "ini", "*"), ("pyproject.toml", "toml", "tool.pylint.*")],
    "black": [("pyproject.toml", "toml", "tool.black")],
    "isort": [(".isort.cfg", "ini", "settings"), ("pyproject.toml", "toml", "tool.isort"), ("setup.cfg", "ini", "isort"), ("tox.ini", "ini", "isort")],
    "pydocstyle": [(".pydocstyle", "ini", "pydocstyle"), ("pyproject.toml", "toml", "tool.pydocstyle"), ("setup.cfg", "ini", "pydocstyle"), ("tox.ini", "ini", "pydocstyle")],
    "bandit": [(".bandit", "ini", "bandit"), ("pyproject.toml", "toml", "tool.bandit")],
    "python": [("pytest.ini", "ini", "pytest"), ("pyproject.toml", "toml", "tool.pytest.ini_options"), ("tox.ini", "ini", "pytest"), ("setup.cfg", "ini", "tool:pytest")],
}
YAML_FILE = {"hadolint": ".hadolint.yaml"}   # (and actionlint's: actionlint_file)
# (a tool with no settings file of its own, only flags: its settings are kept in callboard's files at every layer —
# the Project tab's in callboard.toml — and passed to it as flags)
HELD = {"govet", "axe", "go"}
# Whose settings a tool's are, where the tool is named for more than the one that has them: Python's are pytest's.
NAMED = {"python": "pytest", "go": "go test"}
BY_NAME = {o["name"]: (tool, o) for tool, options in OPTIONS.items() for o in options}
PACKAGE_KEY = {"stylelint": "stylelint", "eslint": "eslint", "htmlvalidate": "htmlvalidate"}   # (as callboard/webcheck.py reads them)
RUNNER = {"stylelint": "webcheck", "eslint": "webcheck", "htmlvalidate": "webcheck", "typescript": "webcheck", "axe": "webcheck", "pages": "webcheck", "ruff": "typecheck", "pyright": "typecheck", "shellcheck": "buildcheck", "actionlint": "buildcheck", "govet": "typecheck", "hadolint": "buildcheck",
          **{t: "typecheck" for t in HOMES}, "python": "unittests", "go": "unittests"}   # (the callboard tool that runs each)


def _dig(config: object, key: str) -> object:
    for part in key.split("."):
        config = config.get(part) if isinstance(config, dict) else None
    return config


def _own(option: dict, config: object) -> object:
    """What the tool's own config says of an option, as the page holds it (a choice's value, a list, a number): None where unsaid."""
    v = _dig(config, option["key"])
    if v is None and option["key"].startswith("lint."):   # (Ruff's older place for its lint settings: the top of the file)
        v = _dig(config, option["key"][5:])
    return _value(option, v, own=True)


def _value(option: dict, v: object, own: bool = False) -> object:
    if option["kind"] == "choice":
        v = v[0] if own and isinstance(v, list) and len(v) == 1 else v
        if own and isinstance(v, str) and isinstance(option["choices"][0][0], bool):   # (an INI file's true)
            v = True if v.strip().lower() in ("true", "1", "yes", "on") else None
        return v if type(v) in (str, bool) and any(type(v) is type(c[0]) and v == c[0] for c in option["choices"]) else None
    if option["kind"] == "number":
        v = int(v) if own and isinstance(v, str) and v.strip().isdigit() else v
        return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else None
    if own and isinstance(v, str):   # (an INI file's words: by commas or lines, or as the tool splits them — pytest's by spaces)
        v = [x.strip() for x in (v.split() if option.get("sep") == " " else v.replace("\n", ",").split(",") if option.get("sep") != "\n" else v.split("\n")) if x.strip()]
    return [str(x) for x in v] if isinstance(v, list) and v else None


def files(root: str, package: tuple[str, dict] | None = None) -> dict[str, tuple[dict | None, str]]:
    """Each tool's own config in the project and the file it's in (as the page says it): the DHTML tools' in the
    package.json the web checks read (``package``: its folder and what it says), Ruff's and pyright's as they find them."""
    import re

    from callboard import standards
    folder, data = package or ("", {})
    where = os.path.normpath(os.path.join(folder or ".", "package.json"))
    out: dict[str, tuple[dict | None, str]] = {t: (data.get(k) if isinstance(data.get(k), dict) else None, f"{where} \u203a {k}") for t, k in PACKAGE_KEY.items()}
    got, name = standards.ruff_config(root)
    out["ruff"] = (got if name else None, name or "ruff.toml")
    pyproject = standards.ruff_config.__globals__["_toml"](root, "pyproject.toml").get("tool", {})
    try:
        with open(os.path.join(root, "pyrightconfig.json"), encoding="utf-8") as fh:
            out["pyright"] = (json.loads(re.sub(r"^\s*//.*$", "", fh.read(), flags=re.M)), "pyrightconfig.json")
    except (OSError, ValueError):
        own = pyproject.get("pyright") if isinstance(pyproject, dict) else None
        out["pyright"] = (own, "pyproject.toml [tool.pyright]") if isinstance(own, dict) else (None, "pyrightconfig.json")
    rc = shellcheckrc(root)
    out["shellcheck"] = (rc or None, ".shellcheckrc")
    rel = actionlint_file(root)
    said: dict = {}
    for o in OPTIONS["actionlint"]:
        try:
            got = yaml_list(_text(root, rel), o["key"].split("."))
        except ValueError:
            got = None
        if got:
            keys = o["key"].split(".")
            if len(keys) == 1:
                said[keys[0]] = got
            else:
                said.setdefault(keys[0], {})[keys[1]] = got
    out["actionlint"] = (said or None, rel)
    out["govet"] = out["axe"] = out["go"] = (None, "")
    rel = tsconfig(root, folder)
    out["typescript"] = (_jsonc(root, rel), rel)
    out["pages"] = (_jsonc(root, PAGES_FILE), PAGES_FILE)
    for tool in HOMES:
        rel, fmt, section = home(root, tool)
        out[tool] = (_home_config(root, tool, rel, fmt, section) or None, rel if fmt == "ini" and section == "*" else f"{rel} [{'tool.pylint' if section == 'tool.pylint.*' else section}]")
    for tool, rel in YAML_FILE.items():
        got = {}
        for o in OPTIONS[tool]:
            try:
                v = yaml_list(_text(root, rel), [o["key"]])
            except ValueError:
                v = None
            if v:
                got[o["key"]] = v
        out[tool] = (got or None, rel)
    return out


def _ini(root: str, rel: str):
    import configparser
    ini = configparser.RawConfigParser()
    try:
        ini.read_string(_text(root, rel))
    except configparser.Error:
        pass
    return ini


def home(root: str, tool: str) -> tuple[str, str, str]:
    """Where a linter's settings are in the project (the file, "ini" or "toml", the section): the first place of its
    own it keeps any, else the first it looks in (made when one's set)."""
    import tomllib
    for rel, fmt, section in HOMES[tool]:
        if not os.path.isfile(os.path.join(root, rel)):
            continue
        if fmt == "ini" and (section == "*" or _ini(root, rel).has_section(section)):
            return rel, fmt, section
        if fmt == "toml":
            try:
                data = tomllib.loads(_text(root, rel))
            except tomllib.TOMLDecodeError:
                continue
            if isinstance(_dig(data, section.removesuffix(".*")), dict):
                return rel, fmt, section
    return HOMES[tool][0]


def _home_config(root: str, tool: str, rel: str, fmt: str, section: str) -> dict:
    """A linter's own settings there, by its option keys (an INI file's as its words; pylint's from whichever section)."""
    import tomllib
    if fmt == "ini":
        ini = _ini(root, rel)
        tables = [dict(ini[s]) for s in ini.sections()] if section == "*" else [dict(ini[section])] if ini.has_section(section) else []
    else:
        try:
            got = _dig(tomllib.loads(_text(root, rel)), section.removesuffix(".*"))
        except tomllib.TOMLDecodeError:
            got = None
        tables = [] if not isinstance(got, dict) else [got, *(v for v in got.values() if isinstance(v, dict))] if section.endswith(".*") else [got]
    return {o["key"]: t[k] for o in OPTIONS[tool] for t in tables for k in (o["key"], o["key"].replace("-", "_")) if k in t}


def set_ini(text: str, section: str, key: str, value: str | None) -> str:
    """An INI file's text with one key of one section set (None: taken out), every other line as it was. The section's
    made at the end where the file hasn't got it."""
    import re
    lines = text.split("\n")
    head = re.compile(r"^\[([^\]]+)\]\s*([#;].*)?$")
    start = next((n + 1 for n, line in enumerate(lines) if (m := head.match(line)) and m[1] == section), None)
    if start is None:
        return text if value is None else text.rstrip("\n") + ("\n\n" if text.strip() else "") + f"[{section}]\n{key} = {value}\n"
    end = next((n for n in range(start, len(lines)) if head.match(lines[n])), len(lines))
    at = next((n for n in range(start, end) if re.match(rf"^{re.escape(key)}\s*[=:]", lines[n])), None)
    if at is not None:
        last = at
        while last + 1 < end and lines[last + 1][:1] in (" ", "\t") and lines[last + 1].strip():   # (a value that runs over lines)
            last += 1
        lines[at:last + 1] = [] if value is None else [f"{key} = {value}"]
    elif value is not None:
        while end > start and not lines[end - 1].strip():
            end -= 1
        lines[end:end] = [f"{key} = {value}"]
    return "\n".join(lines)


def flags(tool: str, found: list[dict], positional: bool = True) -> list[str]:
    """What callboard's layers say of a tool, as the tool's own command-line flags: laid over its settings file for a run
    (each option's "flag": a list with commas between, or once for each of its words; a switch bare)."""
    out: list[str] = []
    for key, v in overrides(tool, found).items():
        o = next(o for o in OPTIONS[tool] if o["key"] == key)
        if not o.get("flag") or (o.get("positional") and not positional):   # (a run that names its own tests keeps them)
            continue
        if isinstance(v, list):
            out += [o["flag"].format(x) for x in v] if o.get("each") else [o["flag"].format(",".join(v))]
        elif v is True:
            out.append(o["flag"])
        elif v is not False:
            out.append(o["flag"].format(v))
    return out


PAGES_FILE = os.path.join("tests", "pagechecks.json")   # (the page checks' own settings in a project: callboard/templates.py's)


def tsconfig(root: str, folder: str = "") -> str:
    """The project's jsconfig.json or tsconfig.json for its scripts, as callboard/webcheck.py finds it (the package
    folder's, else the root's); jsconfig.json at the root where it keeps neither (made when a setting's written)."""
    for where in dict.fromkeys((folder or ".", ".")):
        for name in ("jsconfig.json", "tsconfig.json"):
            if os.path.isfile(os.path.join(root, where, name)):
                return os.path.normpath(os.path.join(where, name))
    return "jsconfig.json"


def _jsonc(root: str, rel: str) -> dict | None:
    """A JSON file's object, its // comment lines left out (a tsconfig's): None where there's none, or it can't be read."""
    import re
    try:
        got = json.loads(re.sub(r"^\s*//.*$", "", _text(root, rel), flags=re.M))
    except ValueError:
        return None
    return got if isinstance(got, dict) else None


def _text(root: str, rel: str) -> str:
    try:
        with open(os.path.join(root, rel), encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def actionlint_file(root: str) -> str:
    """actionlint's settings file in the project (.github/actionlint.yaml, or .yml where it keeps that)."""
    yml = os.path.join(".github", "actionlint.yml")
    return yml if os.path.isfile(os.path.join(root, yml)) and not os.path.isfile(os.path.join(root, ".github", "actionlint.yaml")) else os.path.join(".github", "actionlint.yaml")


# A narrow reader and editor of YAML, for the one shape actionlint's settings take: a list of plain words under a key at
# the top of the file, or under a key of one. Anything it can't be sure of (an anchor, a list over several lines in
# brackets, a mapping in braces) is a ValueError: the file's left alone and the page says to change it by hand.
def _yaml_scalar(v: str) -> str:
    v = v.strip()
    if v[:1] in "\"'":
        end = v.find(v[0], 1)
        if end < 0:
            raise ValueError("a quote that isn't closed")
        if v[end + 1:].strip() and not v[end + 1:].strip().startswith("#"):
            raise ValueError("more after a quoted word")
        return v[1:end]
    v = v.split(" #")[0].strip()
    if not v or v[0] in "&*!|>{[" or ": " in v:
        raise ValueError(f"not a plain word: {v!r}")
    return v


def _yaml_find(lines: list[str], key: str, start: int, end: int, indent: int) -> tuple[int, int, str] | None:
    """A key's line at that indent between two lines, where its block stops, and what follows its colon."""
    import re
    for n in range(start, end):
        m = re.match(rf"^ {{{indent}}}{re.escape(key)}\s*:(.*)$", lines[n])
        if m:
            stop = next((k for k in range(n + 1, end) if lines[k].strip() and not lines[k].lstrip().startswith("#") and len(lines[k]) - len(lines[k].lstrip()) <= indent), end)
            return n, stop, m[1].split(" #")[0].strip() if not m[1].strip().startswith("#") else ""
    return None


def _yaml_walk(lines: list[str], path: list[str]) -> tuple[list[tuple[int, int, str]], int]:
    """Each key of the path found, outermost first (fewer than the path where one isn't there), and the indent the
    next one is, or would be, at."""
    found, start, end, indent = [], 0, len(lines), 0
    for key in path:
        got = _yaml_find(lines, key, start, end, indent)
        if got is None:
            break
        found.append(got)
        if got[2] and key != path[-1]:
            raise ValueError(f"{key}: not a block of keys")
        start, end = got[0] + 1, got[1]
        inner = next((len(x) - len(x.lstrip()) for x in lines[start:end] if x.strip() and not x.lstrip().startswith("#")), indent + 2)
        if inner <= indent:
            raise ValueError(f"{key}: its block isn't indented")
        indent = inner
    return found, indent


def yaml_list(text: str, path: list[str]) -> list[str] | None:
    """The list of plain words at a path of keys in a YAML text: None where it isn't said (or is null)."""
    if "\t" in text.replace("\t\n", "\n") and any(x.startswith("\t") for x in text.split("\n")):
        raise ValueError("tabs for indent")
    lines = text.split("\n")
    found, _ = _yaml_walk(lines, path)
    if len(found) < len(path):
        return None
    n, stop, rest = found[-1]
    if rest:
        if rest in ("null", "~", "[]"):
            return None
        if rest.startswith("[") and rest.endswith("]"):
            return [_yaml_scalar(x) for x in rest[1:-1].split(",") if x.strip()] or None
        raise ValueError(f"{path[-1]}: not a list")
    out = []
    for line in lines[n + 1:stop]:
        said = line.strip()
        if not said or said.startswith("#"):
            continue
        if not said.startswith("- "):
            raise ValueError(f"{path[-1]}: not a list of words")
        out.append(_yaml_scalar(said[2:]))
    return out or None


def set_yaml_list(text: str, path: list[str], value: list[str] | None) -> str:
    """That text with the list at a path of keys set (None: taken out, and a key above it left with nothing in it),
    every other line as it was. ValueError where what's there isn't a shape it's sure of."""
    yaml_list(text, path)   # (what's there is read first: never an edit of something not understood)
    lines = text.split("\n")
    found, indent = _yaml_walk(lines, path)

    def trimmed(start: int, stop: int) -> int:   # (a block's end without the blank and comment lines after its last line)
        while stop > start and (not lines[stop - 1].strip() or lines[stop - 1].lstrip().startswith("#")):
            stop -= 1
        return stop
    if len(found) == len(path):
        n, stop, _ = found[-1]
        at = len(lines[n]) - len(lines[n].lstrip())
        lines[n:trimmed(n + 1, stop)] = [] if value is None else [" " * at + path[-1] + ":", *(" " * at + "  - " + json.dumps(x, ensure_ascii=False) for x in value)]
        if value is None and len(path) > 1:   # (the key above it, where that was all it held)
            pn, pstop, _ = _yaml_walk(lines, path[:-1])[0][-1]
            if not any(x.strip() and not x.lstrip().startswith("#") for x in lines[pn + 1:pstop]):
                while pstop > pn + 1 and not lines[pstop - 1].strip():   # (its own comments go with it; the blank lines after stay)
                    pstop -= 1
                del lines[pn:pstop]
        return "\n".join(lines)
    if value is None:
        return text
    made: list[str] = []
    for depth in range(len(found), len(path)):   # (the keys that aren't there yet, each under the one before)
        at = indent + 2 * (depth - len(found)) if found else 2 * depth
        made.append(" " * at + path[depth] + ":")
    at = len(made[-1]) - len(made[-1].lstrip())
    made += [" " * at + "  - " + json.dumps(x, ensure_ascii=False) for x in value]
    if found:
        where = trimmed(found[-1][0] + 1, found[-1][1])
        lines[where:where] = made
        return "\n".join(lines)
    return text.rstrip("\n") + ("\n\n" if text.strip() else "") + "\n".join(made) + "\n"


def actionlint_laid(root: str, over: dict[str, object]) -> str:
    """actionlint's settings for one run: the project's file with callboard's layers laid over it, each list added to
    the project's own (a label or variable more is only ever allowed, never taken away)."""
    text = _text(root, actionlint_file(root))
    for key, v in over.items():
        try:
            had = yaml_list(text, key.split(".")) or []
            text = set_yaml_list(text, key.split("."), [*had, *(str(x) for x in v if str(x) not in had)])  # type: ignore[union-attr]
        except ValueError:
            continue   # (a file it can't be sure of: run as the project has it)
    return text


def shellcheckrc(root: str) -> dict:
    """The project's .shellcheckrc as ShellCheck reads it (key=value lines; disable and enable may be said more than
    once, each with commas between its values): {} with none."""
    out: dict = {}
    try:
        with open(os.path.join(root, ".shellcheckrc"), encoding="utf-8") as fh:
            for line in fh:
                key, eq, value = line.split("#")[0].partition("=")
                key, value = key.strip(), value.strip()
                if not eq or not key or not value:
                    continue
                if key in ("disable", "enable"):
                    out.setdefault(key, []).extend(x.strip() for x in value.split(",") if x.strip())
                else:
                    out[key] = value
    except OSError:
        pass
    return out


def set_rc(text: str, key: str, value: object) -> str:
    """A .shellcheckrc's text with one key set (None: taken out): one line for it where its first was (the end, where
    it had none), every other line left as it was."""
    lines, at = [], None
    for line in text.split("\n"):
        if line.split("#")[0].partition("=")[0].strip() == key and "=" in line.split("#")[0]:
            at = len(lines) if at is None else at
            continue
        lines.append(line)
    if value is not None:
        said = f"{key}={','.join(value) if isinstance(value, list) else value}"
        if at is None:
            while lines and not lines[-1].strip():
                lines.pop()
            lines += [said, ""]
        else:
            lines.insert(at, said)
    return "\n".join(lines)


def run_layers(rules, root: str) -> list[dict]:
    """The layers that set the tools' own settings for a run of a check tool (``rules``: its integration's): the
    project's files, my standard's and this computer's. [] with no rules (a run outside a project)."""
    from callboard import policy
    if not isinstance(rules, policy.Rules) or not policy.find_file():
        return []
    try:
        return layers(policy.Config(policy.find_file()), rules.id, files(root))
    except policy.ConfigError:
        return []


def _said(option: dict, table: object, id_: str) -> object:
    got = table.get(id_) if isinstance(table, dict) else None
    return _value(option, got.get(option["name"]) if isinstance(got, dict) else None)


def layers(cfg, id_: str, own_files: dict[str, tuple[dict | None, str]]) -> list[dict]:
    """Each layer that sets a tool's option, lowest first: "baseline" (the tool's own file in the project), "project"
    (callboard.toml), "standard" (mine, where it holds: a project that isn't mine) and "mine" (callboard.local.toml)."""
    out = []
    own = {o["name"]: _own(o, (own_files.get(tool) or (None, ""))[0]) for tool, options in OPTIONS.items() for o in options}
    tables = [("baseline", None)]
    if cfg is not None:
        if not (cfg.local_only or getattr(cfg, "defaults", False)):
            tables.append(("project", cfg.own))   # (callboard.toml's own say, over the tool's file: where a tool with no file of its own is set)
        if not cfg.is_mine:
            tables.append(("standard", cfg.standard))
        tables.append(("mine", cfg.own if cfg.local_only else cfg.local))
    for layer, table in tables:
        values = own if table is None else {name: _said(o, table, id_) for name, (_, o) in BY_NAME.items()}
        values = {k: v for k, v in values.items() if v is not None}
        if values:
            out.append({"layer": layer, "values": values})
    return out


def in_effect(found: list[dict]) -> dict[str, dict]:
    """The layers together: a later one's value stands over an earlier one's."""
    out: dict[str, dict] = {}
    for x in found:
        for name, v in x["values"].items():
            out[name] = {"value": v, "from": x["layer"]}
    return out


def settings(tool: str, config: object, found: list[dict]) -> dict | None:
    """The tool's own config (None: the project keeps none) with callboard's layers laid over it: None still where
    no layer says anything of it, so the run's own starting point stands."""
    over = {BY_NAME[name][1]["key"]: v["value"] for name, v in in_effect([x for x in found if x["layer"] != "baseline"]).items() if BY_NAME[name][0] == tool}
    if not over:
        return config if isinstance(config, dict) else None
    out = dict(config) if isinstance(config, dict) else {}
    for key, v in over.items():
        out[key] = [v] if key == "extends" else v
    return out


def overrides(tool: str, found: list[dict]) -> dict[str, object]:
    """What callboard's layers (mine, my standard's) say of a tool, by the tool's own key: laid over its file for a run."""
    return {BY_NAME[name][1]["key"]: v["value"] for name, v in in_effect([x for x in found if x["layer"] != "baseline"]).items() if BY_NAME[name][0] == tool}


def toml_value(v: object) -> str:
    """A setting's value as TOML says it (a number, a string, a list of strings)."""
    return ("true" if v else "false") if isinstance(v, bool) else str(v) if isinstance(v, int) else json.dumps(v, ensure_ascii=False) if isinstance(v, str) else "[" + ", ".join(json.dumps(str(x), ensure_ascii=False) for x in v) + "]"  # type: ignore[union-attr]


def set_toml(text: str, table: str, key: str, value: object) -> str:
    """A TOML file's text with one key of one table set (None: taken out), everything else left as it was — its
    comments, its order. The table's made at the end where the file hasn't got it ("" is the top of the file)."""
    import re
    lines = text.split("\n")
    head = re.compile(r"^\s*\[\[?\s*([^\]]+?)\s*\]\]?\s*(#.*)?$")
    start = 0 if not table else next((n + 1 for n, line in enumerate(lines) if (m := head.match(line)) and m[1] == table), None)
    if start is None:
        if value is None:
            return text
        return text.rstrip("\n") + ("\n\n" if text.strip() else "") + f"[{table}]\n{key} = {toml_value(value)}\n"
    end = next((n for n in range(start, len(lines)) if head.match(lines[n])), len(lines))
    at = next((n for n in range(start, end) if re.match(rf"^\s*{re.escape(key)}\s*=", lines[n])), None)
    if at is not None:   # (its value may run over lines: an array, to its closing bracket)
        last, depth = at, 0
        for n in range(at, end):
            body = re.sub(r'"(\\.|[^"\\])*"|\'[^\']*\'|#.*$', "", lines[n])
            depth += body.count("[") - body.count("]")
            last = n
            if depth <= 0:
                break
        lines[at:last + 1] = [] if value is None else [f"{key} = {toml_value(value)}"]
    elif value is not None:
        while end > start and not lines[end - 1].strip():   # (after the table's last line, before the blank ones)
            end -= 1
        lines[end:end] = [f"{key} = {toml_value(value)}"] + ([""] if not table and end < len(lines) and lines[end].strip() else [])
    return "\n".join(lines)


def _clean(option: dict, value: object) -> object:
    """A value as it's written (None: the option taken out), or ValueError where it isn't one the option takes."""
    if option["kind"] == "choice":
        if value not in (None, "", False) and not any(type(value) is type(c[0]) and value == c[0] for c in option["choices"]):
            raise ValueError(f"{option['label']}: one of {', '.join(str(c[0]) for c in option['choices'])}")
        return value or None
    if option["kind"] == "number":
        if value in (None, ""):
            return None
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise ValueError(f"{option['label']}: a whole number is wanted")
        return value
    got = [str(x).strip() for x in value if str(x).strip()] if isinstance(value, list) else []
    return got or None


def write(root: str, folder: str, name: str, value: object) -> str:
    """One option of the project's, written into the file its tool reads (made where there's none): the package.json's
    key for a DHTML tool, ruff.toml (or .ruff.toml, or pyproject.toml's [tool.ruff], whichever the project keeps),
    pyrightconfig.json (or pyproject.toml's [tool.pyright]), .shellcheckrc. A value of None or [] takes the option out. Returns the
    file, from the project's root."""
    import tomllib
    if name not in BY_NAME:
        raise ValueError(f"no tool setting {name!r}")
    tool, option = BY_NAME[name]
    value = _clean(option, value)
    if tool in PACKAGE_KEY:
        return _write_json(root, os.path.normpath(os.path.join(folder or ".", "package.json")), PACKAGE_KEY[tool], option["key"], [value] if value and option["key"] == "extends" else value)
    if tool in HELD:
        raise ValueError(f"{option['label']}: {tool} has no settings file of its own: it's set in callboard.toml")
    _, where = files(root)[tool]
    rel = where.split(" ")[0]
    if tool in HOMES:
        return _write_home(root, tool, option, value)
    if tool in ("typescript", "pages"):
        rel = tsconfig(root, folder) if tool == "typescript" else PAGES_FILE
        if any(line.lstrip().startswith(("//", "/*")) for line in _text(root, rel).split("\n")):
            raise ValueError(f"{rel} has comments, which a rewrite would lose: change {option['key']} there by hand")
        table, _, key = option["key"].rpartition(".")
        os.makedirs(os.path.dirname(os.path.join(root, rel)) or root, exist_ok=True)
        return _write_json(root, rel, table, key, value)
    if tool == "actionlint" or tool in YAML_FILE:
        try:
            new = set_yaml_list(_text(root, rel), option["key"].split("."), value)  # type: ignore[arg-type]
            if yaml_list(new, option["key"].split(".")) != value:
                raise ValueError("it didn't read back the same")
        except ValueError as e:
            raise ValueError(f"{rel}: {option['key']} couldn't be set there safely ({e}): change it by hand") from None
        os.makedirs(os.path.dirname(os.path.join(root, rel)) or root, exist_ok=True)
        with open(os.path.join(root, rel), "w", encoding="utf-8") as fh:
            fh.write(new)
        return rel
    if tool == "shellcheck":
        path, text = os.path.join(root, rel), ""
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        new = set_rc(text, option["key"], value)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(new)
        return rel
    if rel.endswith(".json"):
        path = os.path.join(root, rel)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                if any(line.lstrip().startswith("//") for line in fh):
                    raise ValueError(f"{rel} has comments, which a rewrite would lose: change {option['key']} there by hand")
        return _write_json(root, rel, "", option["key"], value)
    table, key = ("tool." + tool if rel == "pyproject.toml" else ""), option["key"]
    if "." in key:   # (lint.select: the key select of the table lint — unless the file says it the older way, at the top)
        sub, key = key.rsplit(".", 1)
        old = _dig(files(root)[tool][0], key) is not None and _dig(files(root)[tool][0], option["key"]) is None
        table = table if old else (table + "." + sub if table else sub)
    path = os.path.join(root, rel)
    text = ""
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    new = set_toml(text, table, key, value)
    got = _dig(tomllib.loads(new), (table + "." if table else "") + key)   # (read back before it's written: never a file left broken)
    if got != value:
        raise ValueError(f"{rel}: {option['key']} couldn't be set there safely: change it by hand")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(new)
    return rel


def _write_home(root: str, tool: str, option: dict, value: object) -> str:
    """One option of a linter's, written where the project keeps that linter's settings (home): an INI file's line, or
    pyproject.toml's key; read back before it's written, so a file is never left broken."""
    import tomllib
    rel, fmt, section = home(root, tool)
    text, key = _text(root, rel), option["key"]
    if fmt == "ini":
        ini = _ini(root, rel)
        if section == "*":   # (pylint: the section that has it, else its own name for it)
            section = next((s for s in ini.sections() if ini.has_option(s, key)), option.get("section") or "MAIN")
        sep = {" ": " ", "\n": "\n    "}.get(option.get("sep") or "", ",")   # (as the tool splits its lists: pytest's by spaces, or a line each)
        said = None if value is None else sep.join(value) if isinstance(value, list) else "true" if value is True else str(value)
        new = set_ini(text, section, key, said)
        import configparser
        back = configparser.RawConfigParser()
        try:
            back.read_string(new)
            got = back.get(section, key) if back.has_option(section, key) else None
        except configparser.Error:
            got = "?"
        if (got if got is None else [x.strip() for x in got.split("\n")]) != (said if said is None else [x.strip() for x in said.split("\n")]):
            raise ValueError(f"{rel}: {key} couldn't be set there safely: change it by hand")
    else:
        table = section
        if section.endswith(".*"):
            base = _dig(tomllib.loads(text), section[:-2]) if text else {}
            base = base if isinstance(base, dict) else {}
            sub = next((name for name, t in base.items() if isinstance(t, dict) and key in t), None)
            table = section[:-2] if key in base and sub is None else f"{section[:-2]}.{sub or (option.get('section') or 'main').lower().replace(' ', '_')}"
        said = ",".join(value) if isinstance(value, list) and option.get("joined") else value
        new = set_toml(text, table, key, said)
        if _dig(tomllib.loads(new), table + "." + key) != said:
            raise ValueError(f"{rel}: {key} couldn't be set there safely: change it by hand")
    with open(os.path.join(root, rel), "w", encoding="utf-8") as fh:
        fh.write(new)
    return rel


def _write_json(root: str, rel: str, table_key: str, key: str, value: object) -> str:
    """A key of a JSON file's table (``table_key``; "" the file's top) set, or taken out; the file's own indent kept."""
    path = os.path.join(root, rel)
    indent: int | str = 2
    data: dict = {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError(f"{rel} isn't a JSON object")
        lead = next((line[:len(line) - len(line.lstrip())] for line in text.splitlines()[1:] if line.strip()), "  ")
        indent = "\t" if lead.startswith("\t") else len(lead) or 2
    table = data if not table_key else dict(data[table_key]) if isinstance(data.get(table_key), dict) else {}
    if value is None:
        table.pop(key, None)
    else:
        table[key] = value
    if table_key:
        if table:
            data[table_key] = table
        else:
            data.pop(table_key, None)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(data, indent=indent, ensure_ascii=False) + "\n")
    return rel
