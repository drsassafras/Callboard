"""A check tool's own settings, set layer by layer: the few each tool is most often told, as its own words say them.

Each is one of the tool's real settings (``key``: its name in the tool's own config), never one of callboard's making.
The project's are in the file the tool reads (ruff.toml, the package.json's "stylelint", pytest.ini …): the Project tab
writes there, so the project's own runs of the tool hold the same. A tool with no file of its own (go vet, go test,
axe-core) and a setting a tool takes as a flag alone are kept in callboard.toml instead (``is_held``). Mine
(callboard.local.toml) and my standard's are in callboard's files, as ``[<id>] <name>``, and laid over the project's
when callboard runs the tool.

The stricter of each holds, as at the gates: no layer loosens what one under it set. How, by the option's ``rule``:

    toggle    a switch: on is stricter (a few are on unless turned off: "default")
    ladder    one of its choices, listed looser to stricter, or a number whose "stricter" way is "higher" or "lower"
    adds      a list where more is stricter: every layer's items together
    skips     a list where fewer is stricter: the project's, less what a layer over it takes away (``<name>_drop``)
    fact      a fact about the code, not stricter or looser: the project's, else the first layer's that says one

Everything else a tool can be told is set in its own file (the page's Advanced line).

    OPTIONS            {tool: [{"name", "key", "label", "sub", "kind", "rule", "choices"?, "default"?, "undo"?, "info"}]}
    layers(...)        each layer that sets one, lowest first: {"layer", "values": {name: value}}
    together(...)      one option with every layer that sets it: the value that holds, whose it is, who's overruled
    in_effect(...)     the layers together: {name: together's answer}
    under(...)         what holds beneath each page a person edits: its floor there
    looser(...)        what a layer saves that doesn't hold, and why
    undone(...)        the keys of the tool's own file that may undo a stricter layer ("May be overridden")
    settings(...), overrides(...), flags(...), laid_file(...)   what a run hands the tool
    write(...)         one of the project's, written into the tool's own file
"""

from __future__ import annotations

import json
import os

OPTIONS: dict[str, list[dict]] = {
    "stylelint": [
        {"name": "stylelint_rules", "key": "extends", "label": "Rules it starts from", "sub": "Stylelint's own published sets", "kind": "choice", "rule": "ladder", "pick": True, "default": "stylelint-config-recommended",
         "choices": [["stylelint-config-recommended", "Recommended"], ["stylelint-config-standard", "Standard"]], "undo": ["rules"],
         "info": "Both are published by the Stylelint team. Recommended (stylelint-config-recommended) flags likely mistakes only: unknown properties, "
                 "invalid colours, duplicate selectors. Standard (stylelint-config-standard) includes Recommended and adds style conventions, such as "
                 "modern colour notation and naming patterns, so it flags much more. Unset, callboard starts from Recommended. It's Stylelint's \"extends\"."},
        {"name": "stylelint_skip", "key": "ignoreFiles", "label": "Files to skip", "sub": "globs Stylelint leaves alone", "kind": "list", "rule": "skips",
         "info": "Files Stylelint doesn't read, as globs (web/vendor/**): code that isn't the project's to fix. It's Stylelint's \"ignoreFiles\"."},
        {"name": "stylelint_needless", "key": "reportNeedlessDisables", "label": "Report needless disables", "sub": "a disable comment that hides nothing", "kind": "toggle", "rule": "toggle",
         "info": "Reports a stylelint-disable comment that no longer hides any finding, so a comment left behind after the code was fixed "
                 "is cleared away and can't hide a new mistake later. It's Stylelint's \"reportNeedlessDisables\"."},
    ],
    "eslint": [
        {"name": "eslint_scripts", "key": "sourceType", "label": "Scripts are", "sub": "how the pages load them", "kind": "choice", "rule": "fact",
         "choices": [["script", "Classic scripts"], ["module", "Modules"]],
         "info": "How ESLint reads each file. Classic scripts are loaded with a plain <script> and share the page's globals. Modules are loaded with "
                 "type=\"module\" and may use import and export. Read the wrong way, import and export are reported as errors. It's ESLint's \"sourceType\"."},
        {"name": "eslint_version", "key": "ecmaVersion", "label": "JavaScript version", "sub": "the newest syntax the scripts may use", "kind": "choice", "rule": "fact",
         "choices": [[2015, "ES2015"], [2017, "ES2017"], [2018, "ES2018"], [2019, "ES2019"], [2020, "ES2020"], [2021, "ES2021"], [2022, "ES2022"], [2023, "ES2023"], [2024, "ES2024"], [2025, "ES2025"], ["latest", "Latest"]],
         "info": "The version of JavaScript ESLint reads the scripts as: syntax newer than it is reported as a mistake. It says what the code is "
                 "written in, so it's right or wrong for the project, not stricter or looser. Unset, it's the latest. It's ESLint's \"ecmaVersion\"."},
        {"name": "eslint_unused_disables", "key": "reportUnusedDisableDirectives", "label": "Unused disable comments are errors", "sub": "an eslint-disable that hides nothing", "kind": "toggle", "rule": "toggle",
         "info": "Holds an eslint-disable comment that no longer hides any finding as an error. Unset, ESLint only warns of one. A comment left "
                 "behind after the code was fixed can hide a new mistake later. It's ESLint's \"reportUnusedDisableDirectives\", under linterOptions."},
    ],
    "htmlvalidate": [
        {"name": "htmlvalidate_rules", "key": "extends", "label": "Rules it starts from", "sub": "html-validate's own presets", "kind": "choice", "rule": "ladder", "pick": True, "default": "html-validate:standard",
         "choices": [["html-validate:standard", "Standard"], ["html-validate:recommended", "Recommended"]], "undo": ["rules"],
         "info": "html-validate's own presets. Standard holds the pages to the HTML standard alone. Recommended adds html-validate's own advice on "
                 "accessibility and style, so it flags more. Unset, it's Standard. It's html-validate's \"extends\"."},
        {"name": "htmlvalidate_document", "key": "extends", "label": "Whole-page checks", "sub": "what only a full page can be held to", "kind": "toggle", "rule": "toggle", "has": "html-validate:document",
         "info": "Adds the checks that only make sense for a whole page, such as a doctype and a lang on the html element. Leave it off for "
                 "fragments and templates. It's html-validate's \"html-validate:document\" preset, added to \"extends\"."},
    ],
    "typescript": [
        {"name": "typescript_strict", "key": "compilerOptions.strict", "label": "Strict mode", "sub": "every strict type check on", "kind": "toggle", "rule": "toggle", "default": True, "flag": "--strict",
         "info": "TypeScript's whole family of strict checks at once: no implicit any, strict null checks and the rest. Unset, it's on, as "
                 "TypeScript has it. Turned off, only the plainest mistakes are reported. It's TypeScript's \"strict\", under compilerOptions."},
        {"name": "typescript_nulls", "key": "compilerOptions.strictNullChecks", "label": "Strict null checks", "sub": "a value that may be missing is checked first", "kind": "toggle", "rule": "toggle", "flag": "--strictNullChecks",
         "info": "Holds null and undefined apart from every other value, so the code checks a value that may be missing (a lookup that "
                 "found nothing, data not loaded yet) before it uses one. Strict mode includes it; this turns it on alone. It's "
                 "TypeScript's \"strictNullChecks\", under compilerOptions."},
        {"name": "typescript_checkjs", "key": "compilerOptions.checkJs", "label": "Plain JavaScript files", "sub": "the .js files, not only .ts", "kind": "toggle", "rule": "toggle", "flag": "--checkJs",
         "info": "Whether TypeScript reports type mistakes in the project's .js files too, going by their JSDoc comments and what it can work "
                 "out. Unset, .js files are read but nothing in them is reported. It's TypeScript's \"checkJs\", under compilerOptions."},
        {"name": "typescript_index", "key": "compilerOptions.noUncheckedIndexedAccess", "label": "Checked index access", "sub": "a looked-up item may be missing", "kind": "toggle", "rule": "toggle", "flag": "--noUncheckedIndexedAccess",
         "info": "Treats an item read from an array or an object by its index or key as possibly missing, so the code has to check before it "
                 "uses one. Strict mode doesn't include it. It's TypeScript's \"noUncheckedIndexedAccess\", under compilerOptions."},
        {"name": "typescript_override", "key": "compilerOptions.noImplicitOverride", "label": "Explicit override", "sub": "a method that replaces one says so", "kind": "toggle", "rule": "toggle", "flag": "--noImplicitOverride",
         "info": "Asks a method that replaces one of its parent class's to be marked override, so renaming the parent's method is reported "
                 "where the child's no longer replaces anything. It's TypeScript's \"noImplicitOverride\", under compilerOptions."},
        {"name": "typescript_any", "key": "compilerOptions.noImplicitAny", "label": "No implicit any", "sub": "every parameter and value has a type", "kind": "toggle", "rule": "toggle", "flag": "--noImplicitAny",
         "info": "Reports a parameter, variable or lookup whose type TypeScript can't work out and would otherwise take as anything, so each "
                 "one is given a type (in a .js file, by its JSDoc). Strict mode includes it; this turns it on alone. It's TypeScript's "
                 "\"noImplicitAny\", under compilerOptions."},
        {"name": "typescript_this", "key": "compilerOptions.noImplicitThis", "label": "No implicit this", "sub": "a function's this has a type", "kind": "toggle", "rule": "toggle", "flag": "--noImplicitThis",
         "info": "Reports a function that uses this where TypeScript can't tell what this is, so it says (in a .js file, with @this). "
                 "Strict mode includes it; this turns it on alone. It's TypeScript's \"noImplicitThis\", under compilerOptions."},
        {"name": "typescript_functypes", "key": "compilerOptions.strictFunctionTypes", "label": "Strict function types", "sub": "a handler takes what it's handed", "kind": "toggle", "rule": "toggle", "flag": "--strictFunctionTypes",
         "info": "Checks a function passed where another is expected (an event handler, a callback) against what it will be handed, so one "
                 "that expects more than it gets is reported. Strict mode includes it; this turns it on alone. It's TypeScript's "
                 "\"strictFunctionTypes\", under compilerOptions."},
        {"name": "typescript_bindcall", "key": "compilerOptions.strictBindCallApply", "label": "Strict bind, call and apply", "sub": "their arguments are checked too", "kind": "toggle", "rule": "toggle", "flag": "--strictBindCallApply",
         "info": "Checks the arguments given through a function's bind, call and apply as a plain call's are. Strict mode includes it; "
                 "this turns it on alone. It's TypeScript's \"strictBindCallApply\", under compilerOptions."},
        {"name": "typescript_catch", "key": "compilerOptions.useUnknownInCatchVariables", "label": "Unknown caught errors", "sub": "what's caught is checked before use", "kind": "toggle", "rule": "toggle", "flag": "--useUnknownInCatchVariables",
         "info": "Treats what a catch block catches as unknown, since anything can be thrown, so the code checks it's an Error before it "
                 "reads its message. Strict mode includes it; this turns it on alone. It's TypeScript's \"useUnknownInCatchVariables\", "
                 "under compilerOptions."},
        {"name": "typescript_returns", "key": "compilerOptions.noImplicitReturns", "label": "Every path returns", "sub": "a function that returns a value always does", "kind": "toggle", "rule": "toggle", "flag": "--noImplicitReturns",
         "info": "Reports a function that returns a value on some paths and falls off the end on others, handing back undefined where a "
                 "value was meant. Strict mode doesn't include it. It's TypeScript's \"noImplicitReturns\", under compilerOptions."},
        {"name": "typescript_fallthrough", "key": "compilerOptions.noFallthroughCasesInSwitch", "label": "No switch fallthrough", "sub": "each case ends before the next", "kind": "toggle", "rule": "toggle", "flag": "--noFallthroughCasesInSwitch",
         "info": "Reports a case of a switch that runs on into the next one because it has no break or return, which is most often a "
                 "break forgotten. Strict mode doesn't include it. It's TypeScript's \"noFallthroughCasesInSwitch\", under compilerOptions."},
    ],
    "axe": [
        {"name": "axe_standard", "key": "standard", "label": "Standard it tests against", "sub": "axe-core's WCAG rule sets", "kind": "choice", "rule": "ladder", "default": "all",
         "choices": [["wcag2a", "WCAG A"], ["wcag2aa", "WCAG AA"], ["wcag22aa", "WCAG 2.2 AA"], ["all", "All rules"]],
         "info": "Which accessibility standard the pages are held to. WCAG A is the minimum level; AA includes A and is what most laws and "
                 "policies ask for; WCAG 2.2 AA adds the newest criteria. All rules runs every standard rule axe-core has, its own best-practice "
                 "advice among them, and is what runs when nothing is set. It's axe-core's \"runOnly\", by tag."},
        {"name": "axe_opened", "key": "opened", "label": "Opened parts too", "sub": "each bubble, menu and section a page opens", "kind": "toggle", "rule": "toggle",
         "info": "Checks what a page shows only once it's opened as well: each info bubble, drop-down list, menu and folded section. "
                 "On each page, every control that opens something (one marked aria-expanded, or a <details>' summary) is opened in "
                 "turn, what it opened is checked, and it's closed again. Unset, only each page as it's first drawn is checked."},
        {"name": "axe_skip", "key": "skip", "label": "Rules to leave out", "sub": "axe-core's rule ids", "kind": "list", "rule": "skips",
         "info": "Rules axe-core doesn't run, by id (color-contrast, region). Each finding names its rule. "
                 "It's axe-core's \"rules\", each set to enabled: false."},
    ],
    "pages": [
        {"name": "pages_skip", "key": "skip", "label": "Checks to leave out", "sub": "every check runs, unless named", "kind": "list", "rule": "skips",
         "info": "Which of the page checks don't run, by name: steady_clicks, stays_open, survives_reload, keeps_typing, "
                 "search_holds, focus_holds, no_surprise_scroll, keeps_selection, keyboard_reach, focus_visible, narrow_fits, motion_reduced, all_pages, info_buttons, info_popovers, info_paragraphs, revert_buttons, no_default_words, and the ones about security, which Web Security's own panel names and sets (frame_refused, csp_one, cookies_httponly and the rest). "
                 "Unset, every one runs. In a project of yours, a check left out needs its reason in callboard.toml ([templates.pagechecks.checks] <check> = \"<why>\"), or its test fails. It's the page checks' \"skip\"."},
        {"name": "pages_wait", "key": "live_wait", "label": "Wait for the page's own updates", "sub": "how long each page is watched", "kind": "number", "rule": "ladder", "unit": "ms",
         "stricter": "higher", "note": "Longer is stricter", "default": 4000, "stops": [1000, 2000, 4000, 8000, 15000],
         "info": "How long, in milliseconds, a page is watched for its own updates before a check decides it kept what it should (what was "
                 "open, typed or selected). Longer catches pages that redraw slowly, and makes the run longer. Unset, it's 4000. "
                 "It's the page checks' \"live_wait\"."},
    ],
    # (Unit Tests' runners: pytest's where the project's Python tests are pytest's, go test's)
    "python": [
        {"name": "pytest_paths", "key": "testpaths", "label": "Where the tests are", "sub": "the folders pytest looks in", "kind": "list", "rule": "fact", "flag": "{}", "each": True, "positional": True,
         "sep": " ", "info": "The folders pytest collects tests from when a run names none (tests, integration). Unset, it "
                             "looks through the whole project. It's pytest's \"testpaths\"."},
        {"name": "pytest_warnings", "key": "filterwarnings", "label": "Warnings", "sub": "which ones fail a test", "kind": "choice", "rule": "ladder", "part": "level", "default": "listed",
         "choices": [["listed", "Listed"], ["deprecations", "Deprecations fail"], ["all", "All fail"]], "sep": "\n",
         "info": "What pytest does with the warnings the code raises. Listed shows them after the run and fails nothing. Deprecations fail makes "
                 "a DeprecationWarning fail its test (error::DeprecationWarning). All fail makes every warning fail its test (error). Unset, "
                 "they're listed. It's pytest's \"filterwarnings\"."},
        {"name": "pytest_ignores", "key": "filterwarnings", "label": "Warnings to ignore", "sub": "hidden, and never fail a test", "kind": "list", "rule": "skips", "part": "ignore", "sep": "\n",
         "info": "Warnings pytest hides and never fails a test for, one filter each as pytest writes them: ignore::DeprecationWarning, or "
                 "ignore:some words:UserWarning. They're the \"ignore\" lines of pytest's \"filterwarnings\"."},
        {"name": "pytest_markers", "key": "addopts", "label": "Unknown markers fail", "sub": "a mistyped @pytest.mark is an error", "kind": "toggle", "rule": "toggle", "flag": "--strict-markers", "opt": "--strict-markers",
         "info": "Makes a test marked with a marker the project hasn't registered an error, so a mistyped marker (@pytest.mark.slwo) can't "
                 "quietly do nothing. Unset, pytest only warns. It's pytest's --strict-markers, kept in \"addopts\"."},
        {"name": "pytest_config", "key": "addopts", "label": "Bad config fails", "sub": "a setting pytest doesn't know stops the run", "kind": "toggle", "rule": "toggle", "flag": "--strict-config", "opt": "--strict-config",
         "info": "Makes anything wrong in pytest's own settings an error: a key it doesn't know, most often a mistyped one, stops the run in "
                 "place of being passed over with a warning. It's pytest's --strict-config, kept in \"addopts\"."},
    ],
    "go": [
        {"name": "gotest_race", "key": "race", "label": "Race detector", "sub": "catches unsynchronised access", "kind": "toggle", "rule": "toggle", "flag": "-race",
         "info": "Runs the tests with Go's race detector, which fails a test when two goroutines touch the same memory without "
                 "synchronisation. It finds real bugs and makes the run several times slower. It's go test's -race flag."},
        {"name": "gotest_long", "key": "long", "label": "Run the long tests", "sub": "the ones short mode skips", "kind": "toggle", "rule": "toggle", "default": True, "flag_off": "-short",
         "info": "Runs every test in full. Turned off, the tests take their quick path: a test that checks testing.Short() skips its slow "
                 "part. Unset, the long tests run. Off is go test's -short flag."},
        {"name": "gotest_tags", "key": "tags", "label": "Build tags", "sub": "which test files are built", "kind": "list", "rule": "adds", "flag": "-tags={}",
         "info": "Go build tags the tests are built with (integration, e2e): test files that are only built under "
                 "a tag only run when it's named. It's go test's -tags flag."},
        {"name": "gotest_shuffle", "key": "shuffle", "label": "Shuffled order", "sub": "tests that lean on each other fail", "kind": "toggle", "rule": "toggle", "flag": "-shuffle=on",
         "info": "Runs the tests in a random order each time, so a test that only passes after another one has run is found out. The run "
                 "says its seed, to run a failing order again. It's go test's -shuffle=on flag."},
        {"name": "gotest_fresh", "key": "fresh", "label": "Never cached", "sub": "every test really runs, every time", "kind": "toggle", "rule": "toggle", "flag": "-count=1",
         "info": "Runs every test each time, in place of showing the saved result of a package whose files haven't changed. A test that "
                 "depends on something outside its files (the network, the clock) is only caught when it really runs. It's go test's -count=1 flag."},
    ],
    "ruff": [
        {"name": "ruff_rules", "key": "lint.extend-select", "label": "Rules it checks", "sub": "Ruff's rule codes, or their first letters", "kind": "list", "rule": "adds",
         "undo": ["lint.per-file-ignores"],
         "info": "Rules Ruff checks on top of the ones it starts with (E4, E7, E9 and F), as its codes or their prefixes: E and W (pycodestyle), "
                 "F (Pyflakes), I (import order), B (bugbear), UP (pyupgrade), D (docstrings), ALL (every rule). It's Ruff's \"extend-select\", under [lint]."},
        {"name": "ruff_line", "key": "line-length", "label": "Line length", "sub": "the longest line it allows", "kind": "number", "rule": "ladder", "unit": "characters",
         "stricter": "lower", "note": "Shorter is stricter", "default": 88, "stops": [120, 100, 88, 79],
         "info": "The longest line Ruff's line-too-long rule (E501) allows, and the width its formatter wraps to. Unset, it's 88. It's Ruff's \"line-length\"."},
        {"name": "ruff_skip", "key": "extend-exclude", "label": "Files to skip", "sub": "added to what Ruff skips already", "kind": "list", "rule": "skips",
         "info": "Files and folders Ruff doesn't read, as globs, added to the ones it always skips (.git, .venv, node_modules, "
                 "build and the like). It's Ruff's \"extend-exclude\"."},
        {"name": "ruff_preview", "key": "preview", "label": "Preview rules", "sub": "Ruff's rules still being tried out", "kind": "toggle", "rule": "toggle",
         "info": "Turns on Ruff's preview mode: rules and fixes that are new and may still change, checked along with the settled ones (the "
                 "ones a selected code or prefix takes in). It's Ruff's \"preview\"."},
        {"name": "ruff_target", "key": "target-version", "label": "Target Python", "sub": "the oldest Python the code runs on", "kind": "choice", "rule": "fact",
         "choices": [["py38", "3.8"], ["py39", "3.9"], ["py310", "3.10"], ["py311", "3.11"], ["py312", "3.12"], ["py313", "3.13"], ["py314", "3.14"], ["py315", "3.15"]],
         "info": "The oldest Python the code has to run on: Ruff never suggests syntax newer than it, and reports what it no longer needs. It "
                 "says what the code is for, so it's right or wrong for the project, not stricter or looser. Unset, Ruff goes by the project's "
                 "requires-python. It's Ruff's \"target-version\"."},
    ],
    "pyright": [
        {"name": "pyright_mode", "key": "typeCheckingMode", "label": "How strict", "sub": "pyright's own modes", "kind": "choice", "rule": "ladder", "default": "standard",
         "choices": [["off", "Off"], ["basic", "Basic"], ["standard", "Standard"], ["strict", "Strict"]],
         "info": "pyright's own rule sets. Off reports only syntax and import errors. Basic adds the type errors most code agrees on. Standard, what "
                 "pyright uses when nothing is set, adds more, such as wrong overrides. Strict turns nearly every check on, and asks for type "
                 "annotations everywhere. It's pyright's \"typeCheckingMode\"."},
        {"name": "pyright_skip", "key": "ignore", "label": "Files to say nothing of", "sub": "read, but never reported", "kind": "list", "rule": "skips", "undo": ["exclude"],
         "info": "Files and folders pyright reports nothing in, as paths or globs. They're still read where other code "
                 "imports them, so their types are known. It's pyright's \"ignore\"."},
        {"name": "pyright_needless", "key": "reportUnnecessaryTypeIgnoreComment", "label": "Report needless type: ignore", "sub": "a comment that hides nothing", "kind": "toggle", "rule": "toggle",
         "info": "Reports a # type: ignore comment that no longer hides any error, so a comment left behind after the code was fixed is "
                 "cleared away and can't hide a new mistake later. No mode turns it on, Strict neither. It's pyright's \"reportUnnecessaryTypeIgnoreComment\"."},
        {"name": "pyright_python", "key": "pythonVersion", "label": "Python version", "sub": "the Python the code is checked as", "kind": "choice", "rule": "fact",
         "choices": [["3.8", "3.8"], ["3.9", "3.9"], ["3.10", "3.10"], ["3.11", "3.11"], ["3.12", "3.12"], ["3.13", "3.13"], ["3.14", "3.14"], ["3.15", "3.15"]],
         "info": "The version of Python pyright checks the code as: what the standard library has, and which syntax is allowed. It says what "
                 "the code is for, so it's right or wrong for the project, not stricter or looser. Unset, pyright goes by the Python it "
                 "finds. It's pyright's \"pythonVersion\"."},
    ],
    "shellcheck": [
        {"name": "shellcheck_shell", "key": "shell", "label": "Scripts are written for", "sub": "the shell whose rules they're read by", "kind": "choice", "rule": "fact",
         "choices": [["sh", "sh (POSIX)"], ["bash", "Bash"], ["dash", "Dash"], ["ksh", "Ksh"]],
         "info": "The shell ShellCheck reads the scripts as. sh holds them to what every POSIX shell understands, so Bash's own additions (arrays, "
                 "[[ ]]) are reported; Bash, Dash and Ksh each allow their own. Unset, it goes by each script's first line (#!/bin/bash). "
                 "It's ShellCheck's \"shell\"."},
        {"name": "shellcheck_disable", "key": "disable", "label": "Checks to leave out", "sub": "ShellCheck's codes", "kind": "list", "rule": "skips",
         "info": "Checks ShellCheck doesn't make, as its codes (SC2086, SC1091). Each finding names its code, and "
                 "shellcheck.net/wiki/SC2086 says what it means. It's ShellCheck's \"disable\"."},
        {"name": "shellcheck_enable", "key": "enable", "label": "Optional checks to add", "sub": "off unless asked for", "kind": "list", "rule": "adds", "undo": ["disable"],
         "info": "Checks ShellCheck only makes when asked, by name: require-variable-braces, quote-safe-variables, "
                 "check-unassigned-uppercase, add-default-case, avoid-nullary-conditions and more, or all for every one. "
                 "\"shellcheck --list-optional\" lists them. It's ShellCheck's \"enable\"."},
        {"name": "shellcheck_severity", "key": "severity", "label": "Lowest severity reported", "sub": "how small a finding still counts", "kind": "choice", "rule": "ladder", "default": "style", "held": True, "flag": "--severity={}",
         "choices": [["error", "Errors only"], ["warning", "Warnings"], ["info", "Info"], ["style", "Style"]],
         "info": "The least serious kind of finding ShellCheck still reports. Errors only says the least; Style, what ShellCheck does when "
                 "nothing is set, reports everything down to matters of style. ShellCheck takes it as a flag alone (--severity), not in "
                 ".shellcheckrc, so the project's is kept in callboard.toml."},
    ],
    "actionlint": [
        {"name": "actionlint_runners", "key": "self-hosted-runner.labels", "label": "Self-hosted runner labels", "sub": "your own runners' names", "kind": "list", "rule": "fact",
         "info": "The labels of runners you host yourself (linux.2xlarge, gpu). actionlint knows GitHub's own runners "
                 "(ubuntu-latest and the like) and reports any other runs-on label as a mistake unless it's named here. "
                 "It's actionlint's \"self-hosted-runner: labels\"."},
        {"name": "actionlint_variables", "key": "config-variables", "label": "Configuration variables", "sub": "the vars.* the workflows may read", "kind": "list", "rule": "fact",
         "info": "The names of the configuration variables set for the repository or organisation on GitHub "
                 "(DEPLOY_ENV, AWS_REGION). With some named, a workflow that reads any other vars.NAME is reported; unset, they aren't checked. "
                 "It's actionlint's \"config-variables\"."},
    ],
    "govet": [
        {"name": "govet_skip", "key": "skip", "label": "Analyzers to leave out", "sub": "go vet's own checks, by name", "kind": "list", "rule": "skips",
         "info": "go vet's analyzers that aren't run, by name (composites, structtag, unusedresult). Each finding is one "
                 "analyzer's, and \"go tool vet help\" lists them. Each is passed as its own flag, -composites=false."},
        {"name": "govet_tags", "key": "tags", "label": "Build tags", "sub": "which files are vetted", "kind": "list", "rule": "adds",
         "info": "Go build tags the code is vetted with (integration, e2e): files that are only built under a tag are "
                 "only checked when it's named. It's go vet's -tags flag."},
    ],
    "gosec": [
        {"name": "gosec_exclude", "key": "exclude", "label": "Rules to leave out", "sub": "gosec's rule ids", "kind": "list", "rule": "skips", "flag": "-exclude={}",
         "info": "Security rules gosec doesn't run, by id (G104 errors not checked, G304 a file opened by a name from a variable). Each finding "
                 "names its id. It's gosec's -exclude flag."},
        {"name": "gosec_severity", "key": "severity", "label": "Lowest severity reported", "sub": "how serious a finding has to be", "kind": "choice", "rule": "ladder", "default": "low", "flag": "-severity={}",
         "choices": [["high", "High only"], ["medium", "Medium"], ["low", "Low"]],
         "info": "The least serious finding gosec still reports. High only says the least; Low, what gosec does when nothing is set, "
                 "reports everything. It's gosec's -severity flag."},
        {"name": "gosec_confidence", "key": "confidence", "label": "Lowest confidence reported", "sub": "how sure gosec has to be", "kind": "choice", "rule": "ladder", "default": "low", "flag": "-confidence={}",
         "choices": [["high", "High only"], ["medium", "Medium"], ["low", "Low"]],
         "info": "How sure gosec has to be of a finding to report it. High only leaves out its guesses; Low, what gosec does when nothing "
                 "is set, reports them all. It's gosec's -confidence flag."},
    ],
    "mypy": [
        {"name": "mypy_strict", "key": "strict", "label": "Strict mode", "sub": "every optional check on", "kind": "toggle", "rule": "toggle",
         "undo": ["disable_error_code", "allow_untyped_defs", "allow_untyped_calls", "allow_any_generics", "ignore_errors"],
         "info": "Turns on all of mypy's optional strictness checks at once: untyped functions, missing annotations, implicit Any and more. "
                 "Unset, mypy only checks the code that has annotations. It's mypy's \"strict\"."},
        {"name": "mypy_report_missing", "key": "ignore_missing_imports", "label": "Report imports with no types", "sub": "packages that ship none", "kind": "toggle", "rule": "toggle", "default": True, "invert": True,
         "info": "Reports each imported package that has no type information, so it's given types or named as an exception. Turned off, mypy "
                 "says nothing and treats what's imported as Any. Unset, they're reported. Off is mypy's \"ignore_missing_imports\"."},
        {"name": "mypy_unused_ignores", "key": "warn_unused_ignores", "label": "Report unused ignores", "sub": "a type: ignore that hides nothing", "kind": "toggle", "rule": "toggle",
         "info": "Reports a # type: ignore comment that no longer hides any error, so a comment left behind after the code was fixed is "
                 "cleared away and can't hide a new mistake later. Strict mode includes it. It's mypy's \"warn_unused_ignores\"."},
        {"name": "mypy_typed_defs", "key": "disallow_untyped_defs", "label": "Every function typed", "sub": "none left without annotations", "kind": "toggle", "rule": "toggle",
         "info": "Reports a function defined with no type annotations, or only some: mypy checks nothing inside one otherwise. Strict mode "
                 "includes it. It's mypy's \"disallow_untyped_defs\"."},
    ],
    "flake8": [
        {"name": "flake8_line", "key": "max-line-length", "label": "Line length", "sub": "the longest line it allows", "kind": "number", "rule": "ladder", "unit": "characters", "flag": "--max-line-length={}",
         "stricter": "lower", "note": "Shorter is stricter", "default": 79, "stops": [120, 100, 88, 79],
         "info": "The longest line flake8 allows before it reports E501. Unset, it's 79. It's flake8's \"max-line-length\"."},
        {"name": "flake8_ignore", "key": "extend-ignore", "label": "Checks to leave out", "sub": "added to what flake8 leaves out already", "kind": "list", "rule": "skips", "flag": "--extend-ignore={}",
         "undo": ["ignore", "per-file-ignores"],
         "info": "Codes flake8 doesn't report (E203, W503, or a whole group: E1), added to the few it leaves out "
                 "when nothing is set. It's flake8's \"extend-ignore\"."},
        {"name": "flake8_skip", "key": "extend-exclude", "label": "Files to skip", "sub": "added to what flake8 skips already", "kind": "list", "rule": "skips", "flag": "--extend-exclude={}",
         "info": "Files and folders flake8 doesn't read, as globs, added to the ones it always skips (.git, __pycache__, "
                 ".tox and the like). It's flake8's \"extend-exclude\"."},
        {"name": "flake8_complexity", "key": "max-complexity", "label": "Most complex function allowed", "sub": "branches and loops in one function", "kind": "number", "rule": "ladder", "unit": "paths", "flag": "--max-complexity={}",
         "stricter": "lower", "stops": [20, 15, 10, 7],
         "info": "The most ways through one function flake8 allows (its McCabe complexity: each if, loop and except adds one) before it reports "
                 "C901. A lower number asks for simpler functions. Unset, complexity isn't checked. It's flake8's \"max-complexity\"."},
    ],
    "pylint": [
        {"name": "pylint_disable", "key": "disable", "label": "Messages to leave out", "sub": "by name, code or group", "kind": "list", "rule": "skips", "section": "MESSAGES CONTROL",
         "info": "Messages pylint doesn't report: a name (missing-module-docstring), a code (C0114), or a whole group "
                 "(C convention, R refactor, W warning). It's pylint's \"disable\"."},
        {"name": "pylint_line", "key": "max-line-length", "label": "Line length", "sub": "the longest line it allows", "kind": "number", "rule": "ladder", "unit": "characters", "section": "FORMAT",
         "stricter": "lower", "note": "Shorter is stricter", "default": 100, "stops": [120, 100, 88, 79],
         "info": "The longest line pylint allows before it reports line-too-long (C0301). Unset, it's 100. It's pylint's \"max-line-length\"."},
        {"name": "pylint_score", "key": "fail-under", "label": "Lowest passing score", "sub": "pylint's own mark out of 10", "kind": "number", "rule": "ladder", "unit": "out of 10", "section": "MAIN",
         "stricter": "higher", "stops": [5, 7, 8, 9, 10],
         "info": "The lowest score, out of 10, pylint may give the code: below it, the run reports the score as an error. pylint works the "
                 "score out from how many messages it has for how much code. Unset, the score isn't held to anything here. It's pylint's \"fail-under\"."},
    ],
    "black": [
        {"name": "black_line", "key": "line-length", "label": "Line length", "sub": "the width it wraps to", "kind": "number", "rule": "fact", "unit": "characters", "flag": "--line-length={}",
         "info": "The width black wraps the code to: a file laid out to another width is reported as one black would change. It's a choice "
                 "of layout, so it's right or wrong for the project, not stricter or looser. Unset, it's 88. It's black's \"line-length\"."},
    ],
    "isort": [
        {"name": "isort_profile", "key": "profile", "label": "Style it follows", "sub": "isort's own profiles", "kind": "choice", "rule": "fact", "flag": "--profile={}",
         "choices": [["black", "Black"], ["google", "Google"], ["django", "Django"], ["pycharm", "PyCharm"]],
         "info": "One of isort's built-in profiles: how the imports are wrapped and grouped so they agree with another tool or a house style. "
                 "Black matches black's layout, the usual choice beside it. Unset, isort uses its own style. It's isort's \"profile\"."},
        {"name": "isort_line", "key": "line_length", "label": "Line length", "sub": "the width imports wrap to", "kind": "number", "rule": "fact", "unit": "characters", "flag": "--line-length={}",
         "info": "The width isort wraps a long import to. It's a choice of layout, so it's right or wrong for the project, not stricter or "
                 "looser. Unset, it's 79 (88 with the Black profile). It's isort's \"line_length\"."},
        {"name": "isort_skip", "key": "extend_skip_glob", "label": "Files to skip", "sub": "added to what isort skips already", "kind": "list", "rule": "skips", "flag": "--extend-skip-glob={}", "each": True,
         "undo": ["skip", "skip_glob", "extend_skip"],
         "info": "Files isort doesn't read, as globs (migrations/*, */generated/*), added to the ones it always skips. "
                 "It's isort's \"extend_skip_glob\"."},
    ],
    "pydocstyle": [
        {"name": "pydocstyle_convention", "key": "convention", "label": "Docstring style", "sub": "pydocstyle's own conventions", "kind": "choice", "rule": "fact",
         "choices": [["pep257", "PEP 257"], ["google", "Google"], ["numpy", "NumPy"]],
         "info": "Which docstring style the code is held to: each convention is a set of pydocstyle's checks. PEP 257 is Python's own; Google and "
                 "NumPy are the two common section styles (Args: and Parameters). It says how the project writes its docstrings, so it's right "
                 "or wrong for the project, not stricter or looser. Unset, nearly every check runs. It's pydocstyle's \"convention\"."},
        {"name": "pydocstyle_ignore", "key": "add-ignore", "label": "Checks to leave out", "sub": "added to what's left out already", "kind": "list", "rule": "skips", "joined": True,
         "undo": ["ignore", "select"],
         "info": "Codes pydocstyle doesn't report (D100 a module with no docstring, D107 an __init__ with none), added to "
                 "the ones its convention leaves out. It's pydocstyle's \"add-ignore\"."},
    ],
    "bandit": [
        {"name": "bandit_skips", "key": "skips", "label": "Tests to leave out", "sub": "bandit's test ids", "kind": "list", "rule": "skips", "undo": ["tests"],
         "info": "Security tests bandit doesn't run, by id (B101 use of assert, B404 importing subprocess). Each finding "
                 "names its id. It's bandit's \"skips\"."},
        {"name": "bandit_severity", "key": "severity", "label": "Lowest severity reported", "sub": "how serious a finding has to be", "kind": "choice", "rule": "ladder", "default": "low", "held": True, "flag": "--severity-level={}",
         "choices": [["high", "High only"], ["medium", "Medium"], ["low", "Low"]],
         "info": "The least serious finding bandit still reports. High only says the least; Low, what bandit does when nothing is set, "
                 "reports everything. bandit takes it as a flag alone (--severity-level), so the project's is kept in callboard.toml."},
        {"name": "bandit_confidence", "key": "confidence", "label": "Lowest confidence reported", "sub": "how sure bandit has to be", "kind": "choice", "rule": "ladder", "default": "low", "held": True, "flag": "--confidence-level={}",
         "choices": [["high", "High only"], ["medium", "Medium"], ["low", "Low"]],
         "info": "How sure bandit has to be of a finding to report it. High only leaves out its guesses; Low, what bandit does when nothing "
                 "is set, reports them all. bandit takes it as a flag alone (--confidence-level), so the project's is kept in callboard.toml."},
    ],
    "hadolint": [
        {"name": "hadolint_ignored", "key": "ignored", "label": "Rules to leave out", "sub": "hadolint's and ShellCheck's codes", "kind": "list", "rule": "skips",
         "info": "Rules hadolint doesn't report, by code: its own (DL3008 pin versions in apt-get install) and ShellCheck's "
                 "for the RUN lines (SC2086). It's hadolint's \"ignored\"."},
        {"name": "hadolint_registries", "key": "trustedRegistries", "label": "Trusted registries", "sub": "where images may come from", "kind": "list", "rule": "skips", "open": True,
         "info": "The registries a FROM line may pull from (docker.io, ghcr.io). With some named, an image from "
                 "anywhere else is reported (DL3026); unset, any is allowed. It's hadolint's \"trustedRegistries\"."},
        {"name": "hadolint_fails", "key": "failure-threshold", "label": "Fails at", "sub": "how small a finding still counts", "kind": "choice", "rule": "ladder", "default": "warning",
         "choices": [["error", "Errors only"], ["warning", "Warnings"], ["info", "Info"], ["style", "Style"]],
         "info": "The least serious kind of finding that counts against the Dockerfile. hadolint grades each rule error, warning, info or "
                 "style: one at or above this is held as a warning (an error as an error), and one below it is only listed. Unset, callboard "
                 "counts warnings and errors. It's hadolint's \"failure-threshold\"."},
    ],
}
# The release of each tool its options' "undo" keys were last tried against (the keys of its own file that may undo what
# a stricter page sets: the page says "May be overridden" beside the setting). Each is proven by the suite at the pin, a
# case a key; a pin moved to another major release (as callboard/pins.py counts a tool's: its "major" in tools.toml) fails the suite until the keys are tried again and this is moved with
# it. (Left out, because a page's say holds whatever the file says: Ruff's lint.ignore and exclude, pyright's report*
# and strict*, flake8's exclude, the page checks' probes.)
UNDO_AT = {"stylelint": "18", "htmlvalidate": "11", "ruff": "0.17", "pyright": "1", "shellcheck": "0", "mypy": "2", "flake8": "7", "isort": "9", "pydocstyle": "6", "bandit": "1"}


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
HELD = {"govet", "gosec", "axe", "go"}
# Whose settings a tool's are, where the tool is named for more than the one that has them: Python's are pytest's.
NAMED = {"python": "pytest", "go": "go test"}
BY_NAME = {o["name"]: (tool, o) for tool, options in OPTIONS.items() for o in options}
DROPS = {o["name"] + "_drop": o["name"] for options in OPTIONS.values() for o in options if o["rule"] == "skips"}   # (each skips list's other name in a layer over the project's: what it takes away)
PACKAGE_KEY = {"stylelint": "stylelint", "eslint": "eslint", "htmlvalidate": "htmlvalidate"}   # (as callboard/webcheck.py reads them)
RUNNER = {"stylelint": "webcheck", "eslint": "webcheck", "htmlvalidate": "webcheck", "typescript": "webcheck", "axe": "webcheck", "pages": "webcheck", "ruff": "typecheck", "pyright": "typecheck", "shellcheck": "buildcheck", "actionlint": "buildcheck", "govet": "typecheck", "gosec": "typecheck", "hadolint": "buildcheck",
          **dict.fromkeys(HOMES, "typecheck"), "python": "unittests", "go": "unittests"}   # (the callboard tool that runs each)


def _dig(config: object, key: str) -> object:
    for part in key.split("."):
        config = config.get(part) if isinstance(config, dict) else None
    return config


def is_held(tool: str, option: dict) -> bool:
    """Whether an option's project value is kept in callboard.toml: its tool has no settings file of its own (HELD), or
    takes this one as a flag alone (the option's "held": ShellCheck's severity)."""
    return tool in HELD or bool(option.get("held"))


def _bool(v: object) -> bool | None:
    """A switch as a tool's file says it: true or false, an INI file's words for them, or a level pyright takes for a
    report (anything but "none" is on). None where it's neither."""
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        word = v.strip().lower()
        if word in ("true", "1", "yes", "on", "error", "warning", "information"):
            return True
        if word in ("false", "0", "no", "off", "none"):
            return False
    return None


def _words(option: dict, raw: object) -> list[str]:
    """A key's raw value as its words: a list's, or a string's as its tool splits it (commas or lines; pytest's by
    spaces, or a line each)."""
    if isinstance(raw, str):
        sep = option.get("sep")
        raw = raw.split() if sep == " " or option.get("opt") else raw.split("\n") if sep == "\n" else raw.replace("\n", ",").split(",")
    return [str(x).strip() for x in raw if str(x).strip()] if isinstance(raw, list) else []


WARN_LEVELS = {"deprecations": "error::DeprecationWarning", "all": "error"}   # (pytest's filterwarnings lines for each rung of pytest_warnings)


def _raw(option: dict, config: object) -> object:
    """What the tool's own config says at an option's key, as the file has it: None where unsaid."""
    v = _dig(config, option["key"])
    if v is None and option["key"].startswith("lint."):   # (Ruff's older place for its lint settings: the top of the file)
        v = _dig(config, option["key"][5:])
    return v


def _read(option: dict, raw: object) -> object:
    """An option's value as the page holds it, read from its key's raw value in the tool's own file: None where the
    file doesn't say it. Several options may share a key, each reading its own part (html-validate's extends: the
    preset it starts from, and whether the whole-page preset is added)."""
    if raw is None:
        return None
    if option.get("pick"):   # (a ladder's rung among a list's entries: the highest one there)
        names = [raw] if isinstance(raw, str) else [x for x in raw if isinstance(x, str)] if isinstance(raw, list) else []
        got = [c[0] for c in option["choices"] if c[0] in names]
        return got[-1] if got else None
    if option.get("has"):
        names = [raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []
        return True if option["has"] in names else None
    if option.get("opt"):
        return True if option["opt"] in _words(option, raw) else None
    if option.get("part") == "level":
        lines = _words(option, raw)
        return "all" if "error" in lines else "deprecations" if "error::DeprecationWarning" in lines else None
    if option.get("part") == "ignore":
        return [x for x in _words(option, raw) if x.startswith("ignore")] or None
    if option["kind"] == "toggle":
        got = _bool(raw)
        return got if got is None or not option.get("invert") else not got
    return _value(option, raw, own=True)


def _put(option: dict, raw: object, value: object) -> object:
    """An option's key as the tool's file would say it with the option set to ``value`` (None: taken out), going from
    what the key says now (``raw``): the rest of a key several options share is kept. None: the key taken out."""
    if option.get("pick"):
        names = [raw] if isinstance(raw, str) else list(raw) if isinstance(raw, list) else []
        ids = [c[0] for c in option["choices"]]
        at = next((n for n, x in enumerate(names) if x in ids), 0)
        names = [x for x in names if x not in ids]
        if value is not None:
            names.insert(min(at, len(names)), value)
        return names or None
    if option.get("has"):
        names = [raw] if isinstance(raw, str) else list(raw) if isinstance(raw, list) else []
        names = [x for x in names if x != option["has"]] + ([option["has"]] if value else [])
        return names or None
    if option.get("opt"):
        words = [x for x in _words(option, raw) if x != option["opt"]] + ([option["opt"]] if value else [])
        return " ".join(words) or None
    if option.get("part") == "level":   # (first: pytest takes a later line over an earlier one, so the ignores still hold)
        lines = [x for x in _words(option, raw) if x not in WARN_LEVELS.values()]
        return ([WARN_LEVELS[str(value)]] if value in WARN_LEVELS else []) + lines or None
    if option.get("part") == "ignore":
        lines = [x for x in _words(option, raw) if not x.startswith("ignore")]
        return lines + [str(x) for x in (value if isinstance(value, list) else [])] or None
    if option["kind"] == "toggle" and value is not None:
        return (not value) if option.get("invert") else bool(value)
    return value


def _value(option: dict, v: object, own: bool = False) -> object:
    """A value as an option takes it (callboard's files' say; ``own``: the tool's own file's, an INI file's words read
    too): None where it isn't one."""
    if option["kind"] == "toggle":
        return v if isinstance(v, bool) else None
    if option["kind"] == "choice":
        v = v[0] if own and isinstance(v, list) and len(v) == 1 else v
        if own and isinstance(v, str) and v.strip().isdigit() and any(isinstance(c[0], int) for c in option["choices"]):   # (an INI file's 2022)
            v = int(v)
        return v if type(v) in (str, int) and any(type(v) is type(c[0]) and v == c[0] for c in option["choices"]) else None
    if option["kind"] == "number":
        if own and isinstance(v, str):
            try:
                v = float(v) if "." in v else int(v.strip())
            except ValueError:
                return None
        if own and isinstance(v, float):
            v = int(v) if v.is_integer() else v
        return v if isinstance(v, (int, float) if own else int) and not isinstance(v, bool) and v > 0 else None
    if own and isinstance(v, str):   # (an INI file's words: by commas or lines, or as the tool splits them — pytest's by spaces)
        v = _words(option, v)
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
    out["govet"] = out["gosec"] = out["axe"] = out["go"] = (None, "")
    rel = tsconfig(root, folder)
    out["typescript"] = (_jsonc(root, rel), rel)
    out["pages"] = (_jsonc(root, PAGES_FILE), PAGES_FILE)
    for tool in HOMES:
        rel, fmt, section = home(root, tool)
        out[tool] = (_home_config(root, tool, rel, fmt, section) or None, rel if fmt == "ini" and section == "*" else f"{rel} [{'tool.pylint' if section == 'tool.pylint.*' else section}]")
    for tool, rel in YAML_FILE.items():
        held: dict = {}
        for o in OPTIONS[tool]:
            try:
                v = yaml_list(_text(root, rel), [o["key"]]) if o["kind"] == "list" else yaml_word(_text(root, rel), o["key"])
            except ValueError:
                v = None
            if v:
                held[o["key"]] = v
        out[tool] = (held or None, rel)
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
    keys = dict.fromkeys(k for o in OPTIONS[tool] for k in (o["key"], *(o.get("undo") or ())))   # (each option's key, and the keys that may undo it)
    return {key: t[k] for key in keys for t in tables for k in (key, key.replace("-", "_")) if k in t}


def set_ini(text: str, section: str, key: str, value: str | None) -> str:
    """An INI file's text with one key of one section set (None: taken out), every other line as it was. The section's
    made at the end where the file hasn't got it."""
    import re
    lines = text.split("\n")
    line = None if value is None else f"{key} =" + ("" if value.startswith("\n") else " ") + value   # (a value that starts on the next line: no space left after the =)
    head = re.compile(r"^\[([^\]]+)\]\s*([#;].*)?$")
    start = next((n + 1 for n, line in enumerate(lines) if (m := head.match(line)) and m[1] == section), None)
    if start is None:
        return text if line is None else text.rstrip("\n") + ("\n\n" if text.strip() else "") + f"[{section}]\n{line}\n"
    end = next((n for n in range(start, len(lines)) if head.match(lines[n])), len(lines))
    at = next((n for n in range(start, end) if re.match(rf"^{re.escape(key)}\s*[=:]", lines[n])), None)
    if at is not None:
        last = at
        while last + 1 < end and lines[last + 1][:1] in (" ", "\t") and lines[last + 1].strip():   # (a value that runs over lines)
            last += 1
        lines[at:last + 1] = [] if line is None else [line]
    elif line is not None:
        while end > start and not lines[end - 1].strip():
            end -= 1
        lines[end:end] = [line]
    return "\n".join(lines)


def flags(tool: str, found: list[dict], positional: bool = True) -> list[str]:
    """What callboard's layers change of a tool (``changed``), as the tool's own command-line flags: laid over its
    settings file for a run (each option's "flag": a list with commas between, or once for each of its words; a switch
    bare, or its "flag_off" when it's off). Only an option with a flag: the rest are laid as a file (``laid_file``)."""
    out: list[str] = []
    for name, v in changed(tool, found).items():
        o = BY_NAME[name][1]
        if o.get("positional") and not positional:   # (a run that names its own tests keeps them)
            continue
        if isinstance(v, bool):
            out += [o["flag"]] if v and o.get("flag") else [o["flag_off"]] if not v and o.get("flag_off") else []
        elif not o.get("flag"):
            continue
        elif isinstance(v, list):
            out += [o["flag"].format(x) for x in (v or [""])] if o.get("each") else [o["flag"].format(",".join(v))]
        else:
            out.append(o["flag"].format(v))
    if tool == "python" and "filterwarnings" in (over := overrides(tool, found)):   # (pytest's -o: the lines in place of its file's, so one can be taken away)
        out += ["-o", "filterwarnings=" + "\n".join(str(x) for x in over["filterwarnings"] or [])]  # type: ignore[union-attr]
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


def yaml_word(text: str, key: str) -> str | None:
    """The plain word a key at the top of a YAML text is set to (hadolint's failure-threshold): None where unsaid."""
    got = _yaml_find(text.split("\n"), key, 0, len(text.split("\n")), 0)
    if got is None or not got[2] or got[2] in ("null", "~"):
        return None
    return _yaml_scalar(got[2])


def set_yaml_word(text: str, key: str, value: str | None) -> str:
    """That text with a key at its top set to a plain word (None: taken out), every other line as it was."""
    yaml_word(text, key)   # (what's there is read first: never an edit of something not understood)
    lines = text.split("\n")
    got = _yaml_find(lines, key, 0, len(lines), 0)
    if got is not None and not got[2]:
        raise ValueError(f"{key}: not a plain word")
    if got is not None:
        lines[got[0]:got[0] + 1] = [] if value is None else [f"{key}: {value}"]
        return "\n".join(lines)
    return text if value is None else text.rstrip("\n") + ("\n" if text.strip() else "") + f"{key}: {value}\n"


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


TRIAL = "CALLBOARD_TRIAL"   # (a run that tries a tool with other settings, to measure what the code meets: callboard/measure.py)


def trial() -> dict[str, object]:
    """The settings a trial run lays over every layer's ({name: value}, as $CALLBOARD_TRIAL says them in JSON): {} in
    any other run. Only what an option takes is read."""
    try:
        got = json.loads(os.environ.get(TRIAL) or "{}")
    except ValueError:
        return {}
    if not isinstance(got, dict):
        return {}
    return {name: v for name, raw in got.items() if name in BY_NAME and (v := _value(BY_NAME[name][1], raw)) is not None}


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


DROP = "_drop"   # (what a layer over the project's takes away from a list of what's left out: [<id>] <name>_drop)


def _said(option: dict, table: object, id_: str, over: bool = False) -> object:
    """What one of callboard's files says of an option ([<id>] <name>). ``over``: a layer over the project's, whose say of
    a skips list is what it takes away from the project's (<name>_drop), never a list of its own."""
    got = table.get(id_) if isinstance(table, dict) else None
    return _value(option, got.get(option["name"] + (DROP if over and option["rule"] == "skips" else "")) if isinstance(got, dict) else None)


# The pages a setting is set on, lowest first, as the Integrations page lists them: the project's (the tool's own
# file: "baseline"; callboard.toml for what has no file: "project"), this computer's ("mine": callboard.local.toml),
# and my standard's. Each can only ever make what's under it stricter (``together``).
ORDER = ("baseline", "project", "mine", "standard")
GROUND = ("baseline", "project")


def layers(cfg, id_: str, own_files: dict[str, tuple[dict | None, str]]) -> list[dict]:
    """Each layer that sets a tool's option, lowest first (ORDER): "baseline" (the tool's own file in the project),
    "project" (callboard.toml, for what has no file of its own: is_held), "mine" (callboard.local.toml) and "standard"
    (my standard's, in every project). The baseline also says each key as its file has it ("raw"),
    and what a file sets by hand to something the page doesn't offer ("custom": left as it is, never laid over). A
    layer that stands in for the project's (a project set up on this computer only: no callboard.toml) says which of
    its options it's the ground for ("ground")."""
    out = []
    own: dict = {}
    raw: dict = {}
    custom: dict = {}
    for tool, options in OPTIONS.items():
        config = (own_files.get(tool) or (None, ""))[0]
        for o in options:
            if is_held(tool, o):
                continue
            r = _raw(o, config)
            if r is None:
                continue
            raw[o["name"]] = r
            v = _read(o, r)
            if v is not None:
                own[o["name"]] = v
            elif o["kind"] in ("choice", "number") and not o.get("pick") and not o.get("part") and r not in ("", [], {}):
                custom[o["name"]] = r
    tables: list[tuple[str, dict | None]] = [("baseline", None)]
    alone = cfg is not None and bool(cfg.local_only or getattr(cfg, "defaults", False))
    if cfg is not None:
        if not alone:
            tables.append(("project", cfg.own))   # (callboard.toml's own say: only of what has no file of its own)
        tables.append(("mine", cfg.own if cfg.local_only else cfg.local))
        tables.append(("standard", cfg.standard))   # (in every project, my own too: the stricter holds)
    for layer, table in tables:
        if table is None:
            values = own
        else:
            # (a layer over the project's: but where it stands in for the project's — no callboard.toml — of what has no file)
            values = {name: _said(o, table, id_, over=layer != "project" and not (alone and layer == "mine" and is_held(tool, o)))
                      for name, (tool, o) in BY_NAME.items() if layer != "project" or is_held(tool, o)}
        values = {k: v for k, v in values.items() if v is not None}
        if layer == "mine":   # (a trial run's: this run's own say, as this computer's would be — the stricter still holds)
            values.update(trial())
        if values or (table is None and (raw or custom)):
            entry: dict = {"layer": layer, "values": values}
            if table is None:
                entry.update(raw=raw, custom=custom)
            if layer == "mine" and alone:
                entry["ground"] = sorted(name for name in values if is_held(*BY_NAME[name]))
            out.append(entry)
    return out


def rank(option: dict, v: object) -> float:
    """How strict a ladder's or a switch's value is: higher is stricter. Nothing set ranks under everything."""
    if v is None:
        return float("-inf")
    if option["kind"] == "toggle":
        return 1.0 if v else 0.0
    if option["kind"] == "number":
        return float(v) if option.get("stricter") == "higher" else -float(v)  # type: ignore[arg-type]
    return float(next((n for n, c in enumerate(option["choices"]) if type(c[0]) is type(v) and c[0] == v), -1))


def default(option: dict) -> object:
    """What the tool does of an option when nothing sets it: a switch is off, unless it says otherwise."""
    return option.get("default", False if option["kind"] == "toggle" else None)


def together(option: dict, said: dict[str, object], ground: str = "") -> dict:
    """What an option is with every layer that sets it (``said``: {layer: its own value}): the stricter always holds,
    and no layer loosens what one under it set. How, by the option's rule:

    * toggle, ladder: the strictest value any layer picks, going from the project's (else what the tool does unset).
    * adds: every layer's items together.
    * skips: what the project leaves out, less what each layer over it takes away (its own say is only ever a list of
      those: it can take one away, never add one); an allow list the same, each layer narrowing it.
    * fact: the project's, else the first layer's that says one: it's right or wrong for the code, not stricter.

    Returns {"value", "from" (the layer whose say it is: the last, of a tie), "said", "overruled" (the layers whose own
    value is looser, or another fact: saved, and not what holds), "sources" ({item: the layer it's from}, a list's),
    "removed" ({item: the layer that took it away}, a skips list's)}. ``ground``: the layer that stands in for the
    project's where there's no callboard.toml."""
    rule = option["rule"]
    low = next((layer for layer in GROUND if layer in said), ground if ground in said else "")
    higher = [(layer, said[layer]) for layer in ORDER if layer in said and layer != low and layer not in GROUND]
    out: dict = {"said": dict(said), "overruled": [], "from": low or "default"}
    if rule in ("toggle", "ladder"):
        value = said[low] if low else default(option)
        for layer, v in higher:
            if rank(option, v) > rank(option, value):
                value, out["from"] = v, layer
            elif rank(option, v) == rank(option, value):
                out["from"] = layer
            else:
                out["overruled"].append(layer)
    elif rule == "adds":
        value = list(said[low]) if low else []  # type: ignore[call-overload]
        out["sources"] = dict.fromkeys(value, low)
        for layer, v in higher:
            for x in v:  # type: ignore[attr-defined]
                if x not in out["sources"]:
                    value.append(x)
                    out["sources"][x] = out["from"] = layer
    elif rule == "skips":
        value = list(said[low]) if low else []  # type: ignore[call-overload]
        out["sources"], out["removed"] = dict.fromkeys(value, low), {}
        for layer, v in higher:   # (each says what it takes away: one the project doesn't leave out is nothing to take)
            for x in v:  # type: ignore[attr-defined]
                if x in value and option.get("open") and len(value) == 1:
                    out["overruled"].append(layer)   # (an allow list with nothing left would allow anything: its last stays)
                elif x in value:
                    value.remove(x)
                    out["removed"][x] = out["from"] = layer
    else:
        value = said[low] if low else None
        for layer, v in higher:
            if value is None:
                value, out["from"] = v, layer
            elif v != value:
                out["overruled"].append(layer)
    out["value"] = value
    return out


def in_effect(found: list[dict]) -> dict[str, dict]:
    """The layers together, each option by its rule (``together``): {name: {"value", "from", "said", "overruled", …}},
    for every option a layer sets. One the project's file sets by hand to something the page doesn't offer says
    "custom" (the file's own words) and has no value: it's left as the file has it."""
    out: dict[str, dict] = {}
    custom = next((x.get("custom") or {} for x in found if x["layer"] == "baseline"), {})
    grounds = {name: x["layer"] for x in found for name in x.get("ground") or ()}
    for name in dict.fromkeys(n for x in found for n in x["values"]):
        said = {x["layer"]: x["values"][name] for x in found if name in x["values"]}
        if name in custom:
            out[name] = {"value": None, "from": "baseline", "custom": custom[name], "said": said, "overruled": [layer for layer in said if layer not in GROUND]}
            continue
        out[name] = together(BY_NAME[name][1], said, grounds.get(name, ""))
    for name, r in custom.items():
        out.setdefault(name, {"value": None, "from": "baseline", "custom": r, "said": {}, "overruled": []})
    return out


def _same(a: object, b: object) -> bool:
    return sorted(a) == sorted(b) if isinstance(a, list) and isinstance(b, list) else a == b


def changed(tool: str, found: list[dict]) -> dict[str, object]:
    """What callboard's layers make of a tool's options that its own file doesn't say already: {name: the value that
    holds}. An option kept in callboard's files alone (is_held) is always here once it differs from what the tool does
    unset; one its file sets by hand to something the page doesn't offer never is."""
    own = next((x["values"] for x in found if x["layer"] == "baseline"), {})
    out: dict[str, object] = {}
    for name, e in in_effect(found).items():
        t, o = BY_NAME[name]
        if t != tool or "custom" in e:
            continue
        was = own[name] if name in own else default(o) if o["rule"] in ("toggle", "ladder") else None if o["rule"] == "fact" else []
        if e["value"] is not None and not _same(e["value"], was):
            out[name] = e["value"]
    return out


def overrides(tool: str, found: list[dict]) -> dict[str, object]:
    """What callboard's layers change of a tool, by the tool's own key and as its file would say it: laid over its
    file for a run, in place of what the key says there (a key several options share keeps the rest of what it says).
    An emptied list is []: nothing is left out."""
    raw = dict(next((x.get("raw") or {} for x in found if x["layer"] == "baseline"), {}))
    out: dict[str, object] = {}
    for name, value in changed(tool, found).items():
        o = BY_NAME[name][1]
        had = out[o["key"]] if o["key"] in out else raw.get(name)
        got = _put(o, had, value)
        out[o["key"]] = [] if got is None and isinstance(value, list) else got
    return out


def settings(tool: str, config: object, found: list[dict]) -> dict | None:
    """The tool's own config (None: the project keeps none) with callboard's layers laid over it: None still where
    no layer changes anything of it, so the run's own starting point stands."""
    over = overrides(tool, found)
    if not over:
        return config if isinstance(config, dict) else None
    out = dict(config) if isinstance(config, dict) else {}
    for key, v in over.items():
        at, parts = out, key.split(".")
        for part in parts[:-1]:
            at[part] = dict(at[part]) if isinstance(at.get(part), dict) else {}
            at = at[part]
        at[parts[-1]] = v
    return out


def undone(tool: str, config: object, found: list[dict]) -> dict[str, list[str]]:
    """Where the project's own file may undo a setting a layer over it makes stricter: {name: the keys in the file
    that may} — an option's "undo" keys (Ruff's lint.per-file-ignores under its rules; a key ending in *: any that starts so) that
    the file sets, only for an option callboard's layers change. A note for the page, never a finding."""
    out: dict[str, list[str]] = {}
    if not isinstance(config, dict):
        return out
    for name in changed(tool, found):
        hit = []
        for key in BY_NAME[name][1].get("undo") or ():
            if key.endswith("*"):
                hit += [k for k, v in config.items() if k.startswith(key[:-1]) and k != BY_NAME[name][1]["key"] and v not in (None, "", [], {})]
            else:
                got = _dig(config, key)
                if got is None and key.startswith("lint."):
                    got = _dig(config, key[5:])
                if got is None:
                    got = config.get(key.replace("-", "_"))
                if got not in (None, "", [], {}):
                    hit.append(key)
        if hit:
            out[name] = hit
    return out


def looser(cfg, id_: str, own_files: dict[str, tuple[dict | None, str]], layer: str = "mine") -> list[tuple[str, str]]:
    """Each setting a layer (this computer's) saves that's looser than what's under it, or another fact than the
    project's: (name, why). The page refuses to save one; a run leaves it out and says so."""
    found = layers(cfg, id_, own_files)
    out = []
    for name, e in in_effect(found).items():
        if layer not in e["said"] or layer not in e["overruled"]:
            continue
        o = BY_NAME[name][1]
        under = {k: v for k, v in e["said"].items() if ORDER.index(k) < ORDER.index(layer)}
        held = together(o, under)["value"] if under else default(o)
        out.append((name, why_looser(o, e["said"][layer], held, "custom" in e)))
    return out


def caption(option: dict) -> str:
    """Which way an option gets stricter, as the page says it over the control."""
    if option.get("note"):
        return str(option["note"])
    rule = option["rule"]
    if rule == "ladder" and option["kind"] == "number":
        return "Higher is stricter" if option.get("stricter") == "higher" else "Lower is stricter"
    return {"toggle": "On is stricter", "ladder": "Stricter to the right", "adds": "More is stricter", "skips": "Fewer is stricter", "fact": "Fact about the project"}[rule]


def under(found: list[dict], name: str) -> dict[str, dict]:
    """What holds of an option beneath each layer a person edits ({"project", "mine", "standard": ``together``'s
    answer from the layers under it alone}): the page's floor there — the steps a ladder can't go under, the items a
    list has already."""
    option = BY_NAME[name][1]
    said = {x["layer"]: x["values"][name] for x in found if name in x["values"]}
    grounds = {n: x["layer"] for x in found for n in x.get("ground") or ()}
    out = {}
    for layer in ORDER:
        if layer in GROUND and layer != "project":
            continue
        low = {k: v for k, v in said.items() if ORDER.index(k) < ORDER.index(layer)}
        got = together(option, low, grounds.get(name, "")) if low else {"value": default(option) if option["rule"] in ("toggle", "ladder") else None if option["rule"] == "fact" else [], "from": "default", "said": {}, "overruled": []}
        out[layer] = got
    return out


def shown(option: dict, v: object) -> str:
    """A value as a person reads it: a choice's name, a list with commas, a switch as on or off."""
    if isinstance(v, bool):
        return "on" if v else "off"
    if isinstance(v, list):
        return ", ".join(str(x) for x in v) or "nothing"
    return next((str(c[1]) for c in option.get("choices") or [] if type(c[0]) is type(v) and c[0] == v), str(v))


def why_looser(option: dict, mine: object, held: object, custom: bool = False) -> str:
    """Why a layer's value doesn't hold over what's under it, said for a person."""
    if custom:
        return "the project's own file sets it by hand, and that stands"
    if option["rule"] == "fact":
        return f"the project says {shown(option, held)}, and that stands: it's a fact about the code, not a rule to tighten"
    if option["rule"] == "skips":
        return "it would take away the last one, and a list with none left allows anything: one has to stay"
    return f"it's looser than {shown(option, held)}, which holds: a setting can only be made stricter"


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
    if option["kind"] == "toggle":
        if value in (None, ""):
            return None
        if not isinstance(value, bool):
            raise ValueError(f"{option['label']}: on or off is wanted")
        return value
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
    pyrightconfig.json (or pyproject.toml's [tool.pyright]), .shellcheckrc. A value of None or [] takes the option out;
    the rest of a key it shares with another option is kept (``_put``). Returns the file, from the project's root."""
    import tomllib
    if name not in BY_NAME:
        raise ValueError(f"no tool setting {name!r}")
    tool, option = BY_NAME[name]
    value = _clean(option, value)
    if is_held(tool, option):
        raise ValueError(f"{option['label']}: {tool} has no place for it in a settings file of its own: it's set in callboard.toml")
    if tool in PACKAGE_KEY:
        rel = os.path.normpath(os.path.join(folder or ".", "package.json"))
        had = _jsonc(root, rel) or {}
        return _write_json(root, rel, PACKAGE_KEY[tool], option["key"], _put(option, _raw(option, had.get(PACKAGE_KEY[tool])), value))
    config, where = files(root)[tool]
    rel = where.split(" ")[0]
    if tool in HOMES:
        return _write_home(root, tool, option, value)
    if tool in ("typescript", "pages"):
        rel = tsconfig(root, folder) if tool == "typescript" else PAGES_FILE
        if any(line.lstrip().startswith(("//", "/*")) for line in _text(root, rel).split("\n")):
            raise ValueError(f"{rel} has comments, which a rewrite would lose: change {option['key']} there by hand")
        table, _, key = option["key"].rpartition(".")
        os.makedirs(os.path.dirname(os.path.join(root, rel)) or root, exist_ok=True)
        return _write_json(root, rel, table, key, _put(option, _raw(option, _jsonc(root, rel)), value))
    value = _put(option, _raw(option, config), value)
    if tool == "actionlint" or tool in YAML_FILE:
        try:
            if option["kind"] == "list":
                new = set_yaml_list(_text(root, rel), option["key"].split("."), value)  # type: ignore[arg-type]
                back: object = yaml_list(new, option["key"].split("."))
            else:
                new = set_yaml_word(_text(root, rel), option["key"], None if value is None else str(value))
                back = yaml_word(new, option["key"])
            if back != value:
                raise ValueError("it didn't read back the same")
        except ValueError as e:
            raise ValueError(f"{rel}: {option['key']} couldn't be set there safely ({e}): change it by hand") from None
        os.makedirs(os.path.dirname(os.path.join(root, rel)) or root, exist_ok=True)
        with open(os.path.join(root, rel), "w", encoding="utf-8") as fh:
            fh.write(new)
        return rel
    if tool == "shellcheck":
        path = os.path.join(root, rel)
        new = set_rc(_text(root, rel), option["key"], value)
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
    if "." in key:   # (lint.extend-select: the key of the table lint — unless the file says it the older way, at the top)
        sub, key = key.rsplit(".", 1)
        old = _dig(config, key) is not None and _dig(config, option["key"]) is None
        table = table if old else (table + "." + sub if table else sub)
    path = os.path.join(root, rel)
    new = set_toml(_text(root, rel), table, key, value)
    got = _dig(tomllib.loads(new), (table + "." if table else "") + key)   # (read back before it's written: never a file left broken)
    if got != value:
        raise ValueError(f"{rel}: {option['key']} couldn't be set there safely: change it by hand")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(new)
    return rel


def _home_text(root: str, tool: str, option: dict, raw: object, where: tuple[str, str, str] | None = None, text: str | None = None) -> str:
    """A linter's settings file's text with one option's key set to ``raw`` (as ``_put`` gives it; None: taken out):
    an INI file's line, or pyproject.toml's key; read back, so a text is never given back broken (ValueError).
    ``where``: its file, format and section (``home``'s, when not given); ``text``: the text to go from (the file's)."""
    import tomllib
    rel, fmt, section = where or home(root, tool)
    text, key = _text(root, rel) if text is None else text, option["key"]
    if fmt == "ini":
        import configparser
        ini = configparser.RawConfigParser()
        try:
            ini.read_string(text)
        except configparser.Error:
            pass
        if section == "*":   # (pylint: the section that has it, else its own name for it)
            section = next((s for s in ini.sections() if ini.has_option(s, key)), option.get("section") or "MAIN")
        sep = {" ": " ", "\n": "\n    "}.get(option.get("sep") or "", ",")   # (as the tool splits its lists: pytest's by spaces, or a line each)
        said = None if raw is None else sep.join(raw) if isinstance(raw, list) else ("true" if raw else "false") if isinstance(raw, bool) else str(raw)
        if said is not None and isinstance(raw, list) and sep.startswith("\n"):
            said = "\n    " + said   # (a list of lines starts on the line after its key, as pytest's own files write it)
        new = set_ini(text, section, key, said)
        back = configparser.RawConfigParser()
        try:
            back.read_string(new)
            got = back.get(section, key) if back.has_option(section, key) else None
        except configparser.Error:
            got = "?"
        if (got if got is None else [x.strip() for x in got.split("\n") if x.strip()]) != (said if said is None else [x.strip() for x in said.split("\n") if x.strip()]):
            raise ValueError(f"{rel}: {key} couldn't be set there safely: change it by hand")
        return new
    table = section
    if section.endswith(".*"):
        base = _dig(tomllib.loads(text), section[:-2]) if text else {}
        base = base if isinstance(base, dict) else {}
        sub = next((name for name, t in base.items() if isinstance(t, dict) and key in t), None)
        table = section[:-2] if key in base and sub is None else f"{section[:-2]}.{sub or (option.get('section') or 'main').lower().replace(' ', '_')}"
    said = ",".join(raw) if isinstance(raw, list) and option.get("joined") else raw
    new = set_toml(text, table, key, said)
    if _dig(tomllib.loads(new), table + "." + key) != said:
        raise ValueError(f"{rel}: {key} couldn't be set there safely: change it by hand")
    return new


def _write_home(root: str, tool: str, option: dict, value: object) -> str:
    """One option of a linter's, written where the project keeps that linter's settings (home)."""
    rel, fmt, section = home(root, tool)
    new = _home_text(root, tool, option, _put(option, _raw(option, _home_config(root, tool, rel, fmt, section)), value), (rel, fmt, section))
    with open(os.path.join(root, rel), "w", encoding="utf-8") as fh:
        fh.write(new)
    return rel


# The tools whose settings callboard's layers are laid over as a file of the run's own (a copy of the project's with the
# changed keys set), each with the flag that hands it over: their own flags only ever add to what the file says (pylint's
# --disable, pydocstyle's --add-ignore, bandit's and hadolint's), or there's none for the setting (mypy's
# ignore_missing_imports, off), so a layer couldn't take anything away with them.
LAID_FILE = {"mypy": "--config-file={}", "pylint": "--rcfile={}", "pydocstyle": "--config={}", "bandit": "", "hadolint": "--config={}", "shellcheck": "--rcfile={}"}


def laid_file(root: str, tool: str, found: list[dict]) -> str:
    """A tool's settings file for one run, with what callboard's layers change laid over the project's own: written
    beside it (so every path in it means the same), named .callboard-<tool>-<pid> with the file's own ending, and
    given back from the project's root for the run to hand the tool and take away after. "" where no layer changes
    anything of it (the run goes as the project has it), or the file isn't one it's sure of (said by the tool's own run)."""
    over = {name: v for name, v in changed(tool, found).items() if not BY_NAME[name][1].get("held")}
    if not over or tool not in LAID_FILE:
        return ""
    raw = dict(next((x.get("raw") or {} for x in found if x["layer"] == "baseline"), {}))
    try:
        if tool in HOMES:
            rel, fmt, section = home(root, tool)
            text = _text(root, rel)
            for name, value in over.items():
                text = _home_text(root, tool, BY_NAME[name][1], _put(BY_NAME[name][1], raw.get(name), None if value == [] else value), (rel, fmt, section), text)
            end = ".toml" if fmt == "toml" else os.path.splitext(rel)[1] if os.path.splitext(rel)[1] in (".ini", ".cfg") else ".ini"
        elif tool == "shellcheck":
            rel, end, text = ".shellcheckrc", "", _text(root, ".shellcheckrc")
            for name, value in over.items():
                text = set_rc(text, BY_NAME[name][1]["key"], value or None)
        else:
            rel, end, text = YAML_FILE[tool], ".yaml", _text(root, YAML_FILE[tool])
            for name, value in over.items():
                o = BY_NAME[name][1]
                text = set_yaml_list(text, [o["key"]], value or None) if o["kind"] == "list" else set_yaml_word(text, o["key"], str(value))  # type: ignore[arg-type]
    except ValueError:
        return ""
    out = os.path.join(os.path.dirname(rel), f".callboard-{tool}-{os.getpid()}{end}")
    with open(os.path.join(root, out), "w", encoding="utf-8") as fh:
        fh.write(text)
    return out


def _write_json(root: str, rel: str, table_key: str, key: str, value: object) -> str:
    """A key of a JSON file's table (``table_key``; "" the file's top) set, or taken out; the file's own indent kept."""
    path = os.path.join(root, rel)
    indent: int | str = 2
    data: object = {}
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
