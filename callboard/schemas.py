"""The schemas of the kinds of integration whose tool a project brings itself: what their settings are called, and what
kind each is, for a project that has no tool of its own for that kind yet (and for callboard.toml to be read at all
where the tool isn't at hand).

A kind's schema is its tool's SCHEMA (callboard/policy.py's ``schema``): the tool that's running, else the project's own
(tests/run.py, dev/<tool>.py), else the one this install ships (callboard/checks.py, callboard/coverage.py), else the one
here. These are as Plex Cache's tools have them, where they came from; a project's own tool's SCHEMA always wins.
"""

from callboard import toolsettings
from callboard.policy import Schema, Setting

TESTS = Schema("tests", "Tests", {
    "failures": Setting("level", "a test that failed (or errored)", label="A test fails"),
    "warnings": Setting("level", "a warning the run printed", label="The run prints a warning"),
    "skipped": Setting("level", "a test skipped", label="A test is skipped"),
    "missing": Setting("level", "a test not run because something it needs isn't on this computer (callboard setup installs it; the Environment block says so too)",
                       label="A test is missing what it needs"),
    # the runners, one per language the tests are in (callboard/unittests.py): each on where the project has tests in
    # it, unless the file says; a project's own tests/run.py has none of them
    "python": Setting("toggle", "the Python tests: pytest where the project uses it, else unittest's discovery", tool="unittests", lang="python"),
    "workers": Setting("text", "how many processes run the tests at once: a number, or auto (one per CPU core); not set: one, safe for tests that share "
                       "files or ports (the Python tests split by class, each class whole on one; go test -p)", tool="unittests"),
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
    "unaudited": Setting("level", "code no audit has seen, past its grace (and sensitive code, at once)", label="Code no audit has seen"),
    "findings": Setting("level", "an open finding", label="An open audit finding"),
    "config": Setting("level", "the private rules.toml's requirements missing or unreadable", label="The audit rules are missing"),
    "release_rules": Setting("level", "the release rules (a full audit accepted and fresh, the candidate soaked, nothing open that blocks)", full_only=True, label="The audits' release rules aren't met"),
    "unknown": Setting("level", "a rule that needs the private audits repo, where there isn't one", label="A rule needs the private audits"),
    "changed": Setting("level", "changed lines no audit has seen (diff mode)", label="Changed lines no audit has seen"),
}, "Which app code the security audits have seen, and the release rules.")

I18N = Schema("i18n", "Translations", {
    "targets": Setting("targets", "each language's share of the texts translated (a code, a group, or \"*\" for the rest)", unit="%", label="Share translated"),
    "unused": Setting("level", "catalog entries the code no longer uses, and texts the catalogs haven't got yet (what sync fixes)", label="Catalogs out of step with the code"),
    "present": Setting("level", "a text added since the gate's base not translated in every catalog (diff mode)", label="A new text isn't in every catalog"),
    "plurals": Setting("level", "a translated plural without every form its language's CLDR plural rules have (French's \"many\", for exact millions), or with one they haven't",
                       label="A plural lacks a CLDR form"),
    "codes": Setting("level", "a language code that isn't a well-formed BCP 47 tag (an ISO 639 language, then a script or region, cased as the standard has them), "
                     "or a catalog for no language the app offers", label="A language code isn't BCP 47"),
    "quality": Setting("level", "a translation that differs from its English where it shouldn't: spaces at either end, a doubled space, line breaks, "
                       "the closing punctuation, the English left as it is, or far longer", label="A translation needs a look"),
}, "How far the translation catalogs are, and whether they're in step with the code.")

RELEASE = Schema("release", "Release checks", {
    "version": Setting("level", "the version a new X.Y.0 above what's released, not tagged yet", label="The version isn't a new one"),
    "translations": Setting("level", "every text translated in every language", label="A text isn't translated"),
    "mqtt_settings": Setting("level", "every setting a control over MQTT, or listed as kept off it", label="A setting has no MQTT control"),
    "mqtt_docs": Setting("level", "the README's MQTT topics and commands the ones the code has", label="The MQTT docs differ from the code"),
    "coverage": Setting("level", "the coverage bars of the release role met", full_only=True, label="The coverage bars aren't met"),
    "audits": Setting("level", "the security audits' release rules met", full_only=True, label="The audit release rules aren't met"),
    "looks": Setting("level", "every look approved into the style guide", label="A look isn't approved"),
    "change_notes": Setting("level", "a change note (a file under notes_dir) written since the last release", label="No change note since the last release"),
    "manual": Setting("level", "every manual release item (manual_items) ticked, on the UI's Gates page", label="A manual release item isn't ticked"),
    "manual_items": Setting("list", "what a person does for a release, each ticked in the UI before it goes"),
    "notes_dir": Setting("text", "where the change notes are written as the work goes (changes)"),
}, "What has to be true before the code is released.")

UPKEEP = Schema("upkeep", "Dependencies", {
    "behind": Setting("level", "new versions upstream", label="New versions upstream"),
    "cves": Setting("level", "CVEs to act on", label="CVEs to act on"),
    "stale_days": Setting("window", "days a CVE may go without a fix (or a fix without reaching us) before it's ours to act on", unit="days"),
    "dormant_days": Setting("window", "days without an upstream release: no fix is coming", unit="days"),
    "debian_grace_days": Setting("window", "days after a Debian fix before an image without it is shown", unit="days"),
    "review_days": Setting("window", "days a decision on a CVE stands before it's shown again", unit="days"),
    "move": Setting("text", "what upkeep moves itself here: all, minor or none"),
}, "The dependencies: what's current, what's behind, and the CVEs.")

STYLE = Schema("style", "Wardrobe", {
    "waiting": Setting("level", "looks not in the style guide, waiting for approval", label="Looks waiting for approval"),
}, "The looks the app wears, against the style guide.")

BY_KIND = {s.kind: s for s in (TESTS, AUDIT, I18N, RELEASE, UPKEEP, STYLE)}
