"""The schemas of the kinds of integration whose tool a project brings itself: what their settings are called, and what
kind each is, for a project that has no tool of its own for that kind yet (and for callboard.toml to be read at all
where the tool isn't at hand).

A kind's schema is its tool's SCHEMA (callboard/policy.py's ``schema``): the tool that's running, else the project's own
(tests/run.py, dev/<tool>.py), else the one this install ships (callboard/checks.py, callboard/coverage.py), else the one
here. These are as Plex Cache's tools have them, where they came from; a project's own tool's SCHEMA always wins.
"""

import os

from callboard import budget, toolsettings
from callboard.policy import Schema, Setting

TESTS = Schema("tests", "Tests", {
    "failures": Setting("level", "a test that failed (or errored)", label="A test fails"),
    "warnings": Setting("level", "a warning the run printed", label="The run prints a warning"),
    "skipped": Setting("level", "a test skipped", label="A test is skipped"),
    "missing": Setting("level", "a test not run because something it needs isn't on this computer ('callboard install-missing' installs it; the Environment block says so too)",
                       label="A test is missing what it needs"),
    # the runners, one per language the tests are in (callboard/unittests.py): each on where the project has tests in
    # it, unless the file says; a project's own tests/run.py has none of them
    "python": Setting("toggle", "the Python tests: pytest where the project uses it, else unittest's discovery", tool="unittests", lang="python"),
    "workers": Setting("text", "how many processes run the tests at once: a number, or auto (one and a half per CPU core); not set: one, safe for tests that share "
                       "files or ports (the Python tests split by class, each class whole on one; go test -p)", tool="unittests",
                       choices=(("auto", "Auto", f"{budget.each(budget.folder())} at once", f"one and a half per CPU core, {os.cpu_count() or 1} cores on this computer"),),
                       typed="A number", says="{} at once", unset="1 at a time"),   # (callboard/unittests.py's workers reads it)
    "go": Setting("toggle", "the Go tests: go test ./..., each test counted", tool="unittests", lang="go"),
    # (each runner's own settings, as callboard/toolsettings.py has them: shown under the runner, read layer by layer)
    **{o["name"]: Setting("list" if o["kind"] == "list" else "text", o["label"] + ": " + o["sub"], tool="unittests", grade="union", of=t)
       for t, options in toolsettings.OPTIONS.items() if toolsettings.RUNNER[t] == "unittests" for o in options},
    **{o["name"] + toolsettings.DROP: Setting("list", o["label"] + ": taken away from the project's", tool="unittests", grade="union", of=t)
       for t, options in toolsettings.OPTIONS.items() if toolsettings.RUNNER[t] == "unittests" for o in options if o["rule"] == "skips"},
    "node": Setting("toggle", "the Node tests: npm test, package.json's test script (counted as one: it says no more)", tool="unittests", lang="node"),
    "jvm": Setting("toggle", "the Java and Kotlin tests: Maven's or Gradle's test task (the project's wrapper where it has one), counted from their JUnit reports",
                   tool="unittests", lang="jvm"),
    "dotnet": Setting("toggle", "the C# tests: dotnet test, each test counted", tool="unittests", lang="dotnet"),
    "ruby": Setting("toggle", "the Ruby tests: RSpec's, each example counted, else rake test (counted as one)", tool="unittests", lang="ruby"),
    "php": Setting("toggle", "the PHP tests: PHPUnit, each test counted", tool="unittests", lang="php"),
    "rust": Setting("toggle", "the Rust tests: cargo test, each test counted", tool="unittests", lang="rust"),
    "swift": Setting("toggle", "the Swift tests: swift test, each test counted", tool="unittests", lang="swift"),
    "c": Setting("toggle", "the C and C++ tests: CTest's, built in callboard's cache (never in the project), else the Makefile's test target (counted as one)",
                 tool="unittests", lang="c"),
    "perl": Setting("toggle", "the Perl tests: prove on t/, each test counted", tool="unittests", lang="perl"),
    "lua": Setting("toggle", "the Lua tests: busted, each test counted", tool="unittests", lang="lua"),
    "shell": Setting("toggle", "the shell tests: Bats, each test counted (a plain script is never run as a test)", tool="unittests", lang="shell"),
}, "A run of the test suite.")

AUDIT = Schema("audit", "Security Audit", {
    "grace_days": Setting("window", "code no audit has seen may wait this many days", unit="days"),
    "grace_share": Setting("threshold", "…or until it's this share of the app code", unit="%", label="Unaudited share of the app code"),
    "unaudited": Setting("level", "code no audit has seen, past its grace (and sensitive code, at once)", label="Unaudited code anywhere"),
    "findings": Setting("level", "an open finding", label="Audit finding is open"),
    "config": Setting("level", "the private rules.toml's requirements missing or unreadable", label="Audit rules are missing"),
    "release_rules": Setting("level", "the release rules (a full audit accepted and fresh, the candidate soaked, nothing open that blocks)", full_only=True, label="Audit release rules aren't met"),
    "unknown": Setting("level", "a rule that needs the private audits repo, where there isn't one", label="Audit rules need the private audits"),
    "changed": Setting("level", "changed lines no audit has seen (diff mode)", label="Unaudited changed lines"),
}, "Which app code the security audits have seen, and the release rules.")

I18N = Schema("i18n", "Translations", {
    "targets": Setting("targets", "each language's share of the texts translated (a code, a group, or \"*\" for the rest)", unit="%", label="Translated share"),
    "unused": Setting("level", "catalog entries the code no longer uses, and texts the catalogs haven't got yet (what sync fixes)", label="Catalogs out of step with the code"),
    "present": Setting("level", "a text added since the gate's base not translated in every catalog (diff mode)", label="Catalog missing a new text"),
    "plurals": Setting("level", "a translated plural without every form its language's CLDR plural rules have (French's \"many\", for exact millions), or with one they haven't",
                       label="Translation plural lacks a CLDR form"),
    "codes": Setting("level", "a language code that isn't a well-formed BCP 47 tag (an ISO 639 language, then a script or region, cased as the standard has them), "
                     "or a catalog for no language the app offers", label="Language code isn't BCP 47"),
    "quality": Setting("level", "a translation that differs from its English where it shouldn't: spaces at either end, a doubled space, line breaks, "
                       "the closing punctuation, the English left as it is, or far longer", label="Translation needs a look"),
    "catalogs": Setting("text", "the folder of the catalogs, one <code>.json per language (found where it isn't said: a folder named i18n or locales)", detect="catalogs"),
    "sources": Setting("list", "the files the texts are read from, as globs from the project's root (where it isn't said: the scripts and pages beside the catalogs' folder, and the Python around them)"),
    "text_calls": Setting("list", "the calls a script passes a text through (T, H)"),
    "marker_calls": Setting("list", "the calls that mark a text for translating where it's written (N)"),
    "plural_calls": Setting("list", "the calls a script passes a plural's two forms through (P, PH)"),
    "python_calls": Setting("list", "the calls Python passes a text through (M)", needs=("Python",)),
    "leftover_scripts": Setting("list", "the scripts looked through for English that isn't passed through a call (where it isn't said: every script that has texts)", detect="leftover_scripts"),
    "base": Setting("text", "the language the code is written in (en)"),
    "variants": Setting("list", "catalogs that only hold the texts whose spelling differs from the base language's (its regions: en-US, en-GB)", detect="variants"),
    "languages": Setting("list", "the languages the app offers, where that's more than its catalogs say", detect="languages"),
    "preview": Setting("list", "languages the app offers as a preview, still in progress: each told how far it is, never held to a target or to a "
                       "release's rules (what its catalog holds is checked all the same)"),
    "spelling": Setting("text", "the base text's spelling, as a BCP 47 tag (en-CA): the spellings rule's word lists go from it to each variant"),
    "spellings": Setting("level", "a text with a word a variant spells another way (colour, color) that the variant's catalog doesn't respell",
                         label="Variant spelling is missing"),
}, "How far the translation catalogs are, and whether they're in step with the code.")

RELEASE = Schema("release", "Release checks", {
    "version": Setting("level", "the version a new X.Y.0 above what's released, or the next patch of what's released, not tagged yet", label="Release version isn't a new one"),
    "tags": Setting("level", "tagged properly: the code's version's tags and the newest release tag on code saying their version, the version_also "
                    "files saying the version file's, the release tag on the release branch, every version tag one of [tags]'", label="Release tags aren't right"),
    "translations": Setting("level", "what the Translations integration holds at the release gate met (every text translated)", reads="i18n", label="Texts aren't translated"),
    "coverage": Setting("level", "the coverage bars of the release role met", full_only=True, reads="coverage", label="Coverage bars aren't met"),
    "audits": Setting("level", "the security audits' release rules met", full_only=True, reads="audit", label="Audit release rules aren't met"),
    "looks": Setting("level", "every look approved into the style guide", reads="style", label="Looks aren't approved"),
    "own": Setting("level", "each of the project's own release checks (own_checks) met", label="Release check of the project's own isn't met"),
    "own_checks": Setting("list", "the project's own release checks, each \"Name: command\": met where the command, run from the project's root, exits 0"),
    "version_also": Setting("list", "other files that say the version themselves (a script run on its own): bump moves them too", detect="version_also"),
    "change_notes": Setting("level", "a change note (a file under notes_dir) written and committed since the last release, each typed one's header right, and "
                            "from notes_from on every note typed and every commit carrying one", label="Release has no change note"),
    "manual": Setting("level", "every manual release item (manual_items) ticked, on the UI's Gates page", label="Release item isn't ticked"),
    "manual_items": Setting("list", "what a person does for a release, each ticked in the UI before it goes"),
    "notes_dir": Setting("text", "where the change notes are written as the work goes (changes)"),
    "notes_from": Setting("text", "the last commit before typed notes: after it, every note starts with its type and summary, and every commit since the "
                          "last release carries one (or a Change-Note trailer saying none)"),
    "areas": Setting("list", "the areas a change note may name (area = \"…\"), a word each; none: any"),
}, "What has to be true before the code is released.")

UPKEEP = Schema("upkeep", "Dependencies", {
    "major": Setting("level", "a new major version upstream (4.26.1 → 5.0.0): moved by itself where the gate's move takes majors, "
                     "else left to you; the level says it either way, and nothing is said where it's off", label="Major versions", part="major"),
    "minor": Setting("level", "a new minor version upstream (4.26.1 → 4.27.0): moved by itself where the gate's move takes minors, "
                     "else left to you; the level says it either way, and nothing is said where it's off", label="Minor versions", part="minor"),
    "patch": Setting("level", "a new patch version upstream (4.26.1 → 4.26.2): moved by itself where the gate's move takes patches, "
                     "else left to you; the level says it either way, and nothing is said where it's off", label="Patch versions", part="patch"),
    "held": Setting("level", "a package held by choice ([upkeep] hold) with a newer version out than the hold lets in", label="Held packages with a newer version out"),
    "cves": Setting("level", "CVEs to act on", label="CVEs to act on"),
    "stale_days": Setting("window", "days a CVE may go without a fix (or a fix without reaching us) before it's ours to act on", unit="days"),
    "dormant_days": Setting("window", "days without an upstream release: no fix is coming", unit="days"),
    "debian_grace_days": Setting("window", "days after a Debian fix before an image without it is shown", unit="days"),
    "review_days": Setting("window", "days a decision on a CVE stands before it's shown again", unit="days"),
    "move": Setting("text", "what upkeep moves by itself here, each part with the ones under it: none, patch, minor or major (all: minor, "
                    "as before); a gate's Major, Minor and Patch rows show it as Auto-upgrade"),
    "also": Setting("list", "dependencies it can't find by itself, a line each: \"<name>: <where its pin is> from <where its releases are>\" (callboard/upkeep.py says the line's form)"),
    "hold": Setting("list", "dependencies meant to stay where they are, a line each: \"<name>: <version> [why]\" — 4.x stays on major 4, "
                    "4.17.x takes patches only, 4.17.21 stays until upstream passes it", detect="hold"),
    "decisions": Setting("list", "CVEs decided, a line each: \"<its ID>: <replace, patch, fork or not reachable>, <the date>, <why>\""),
    "images": Setting("list", "the image each branch publishes, a line each: \"<branch>: <image>\" (looked at when the project's own can't be built here)", needs=("Docker",)),
    "packages": Setting("list", "the package.json files kept (found by themselves when not named)", detect="package_files", needs=("package.json",)),
    "requirements": Setting("list", "the files Python's pins are read from (requirements*.txt and pyproject.toml when not named)", detect="requirements", needs=("a requirements file", "pyproject.toml")),
    "dockerfile": Setting("text", "the Dockerfile whose base images are kept (Dockerfile when not named)", detect="dockerfile", needs=("Docker",)),
}, "The dependencies: what's current, what's behind, and the CVEs.")

STYLE = Schema("style", "Wardrobe", {
    "waiting": Setting("level", "looks not in the style guide, waiting for approval", label="Looks waiting for approval"),
    "web": Setting("text", "the folder of the app's web files (found where it isn't said: the nearest folder with a stylesheet and a page)", detect="web"),
    "stylesheets": Setting("list", "its stylesheets, the app's own first (every .css of the folder)", detect="stylesheets"),
    "scripts": Setting("list", "the scripts that write the pages (every .js of the folder)", detect="scripts"),
    "pages": Setting("list", "the pages (every .html of the folder)", detect="pages"),
    "not_looks": Setting("list", "folders of the web folder whose files aren't looks (the translations, say)"),
    "draws": Setting("list", "scripts that are all decoration, a line each: \"<script>: <command>\" — the command ({file}: the script) prints what it draws as JSON, and that is the look"),
    "guide": Setting("text", "the style guide's file (style-guide.json)"),
    "sample": Setting("text", "the folder the sample is made in (style-sample, beside the guide)"),
    "themes": Setting("list", "the themes the app can wear, each photographed in turn, a line each: \"<theme>/<mode>: <its name>\" (classic/dark: Classic dark)"),
    "theme_first": Setting("text", "the theme each look is looked for in first, as <theme>/<mode> (the first of themes)"),
    "theme_file": Setting("text", "the file the themes are written in: Python of plain data or JSON — each colour, font and decoration in it is a look"),
    "theme_marks": Setting("list", "the functions of a Python theme file that draw the themes: looks, as written (css, script)"),
    "theme_store": Setting("text", "the localStorage key the app reads its theme from ({theme, mode}): how the sample puts each one on"),
    "theme_urls": Setting("list", "the paths the app serves its themes at (/theme.css)"),
    "demo": Setting("text", "the command that starts the app with data to draw, for the sample's pictures ({port}: the port it's to listen on)"),
    "demo_env": Setting("list", "the demo's environment, a line each: NAME=value"),
    "before_env": Setting("list", "what the approved app's demo is given too, a line each: NAME=value"),
    "demo_ready": Setting("text", "a path of the demo that answers once it's up (/)"),
    "demo_static": Setting("text", "the path the demo serves the web folder's files at (/)"),
    "demo_data": Setting("text", "the path the demo serves the app's data under (/api/): each picture is given the same answers"),
    "demo_tree": Setting("list", "the folders and files the demo runs: what the approved app's copy is made of (the web and theme files' top folders)"),
    "sample_pages": Setting("list", "the pages a theme's colour, a font or a decoration is seen on"),
    "page_names": Setting("text", "every page of the app, read from a script: \"<script> /<the part that lists them>/ /<a page's name in it>/\" (sample_pages, where it isn't said)"),
    "page_paths": Setting("list", "where the demo serves the app's other pages (each of pages but the first), a line each: \"<page>: <path>\" — each is looked through for the looks too (<demo_static><page>, where it isn't said)"),
    "opens": Setting("list", "parts of a page drawn only once opened, a line each: \"<name>: <the part> opened by <what opens it> id <the attribute naming each opener>\""),
    "scenes": Setting("list", "pages as they are only once something's done on them (a step's form open), looked through for the looks too, a line each: \"<scene>: <page>\" first, then its steps in order, \"<scene>: click <selector>\", \"fill <selector> <text>\", \"data <path> <JSON>\" (merged into the app's data there) or \"answer <path> <JSON>\" (what the page sends there answered so)"),
    "not_drawn": Setting("list", "what a page of the app says until it's drawn (\"Loading…\"): a picture still showing it, or with something the page's security policy blocked, is taken again, then said to have failed, never compared as a change"),
    "made_from": Setting("list", "what else the sample's pictures depend on (the demo's data, say): a change to any of it makes the sample out of date"),
    "packages": Setting("text", "the folder whose node_modules has Playwright (the project's own, found by itself)", detect="playwright"),
}, "The looks the app wears, against the style guide.")

BY_KIND = {s.kind: s for s in (TESTS, AUDIT, I18N, RELEASE, UPKEEP, STYLE)}
