#!/usr/bin/env python3
"""callboard in a project: set up, and taken out again. Nothing here happens by itself: a project has callboard because
someone ran ``callboard init`` in it.

    callboard init            # this project's callboard.toml, to commit (the checks its code has, found here), and the
                              # pre-push hook if you want it; in a project that came with a callboard.toml, only the hook
    callboard init --local    # this computer's alone: callboard.local.toml, never committed (listed in .git/info/exclude),
                              # no hook. The whole setup where the project has no callboard.toml; else what's laid over it
    callboard init --yes      # no questions: the hook installed (init), as each answer's default has it
    callboard remove          # callboard out of this checkout: the hook, callboard.local.toml and its line in
                              # .git/info/exclude (callboard.toml is the project's, committed: git rm it yourself)

The three modes callboard runs in:
    defaults                  no file: ``callboard`` in a repository with neither file runs on what's found here (``detect``)
                              and the starter's rules, written only to this computer's cache (policy.defaults_file), no
                              gate. After the run it says the commands for the other two (``offer``), and asks nothing
    project                   callboard.toml, committed: the project's checks, for everyone, and its gates
    contributor               callboard.local.toml, this computer's alone. Beside a callboard.toml it only adds: your own
                              integrations, and the project's rules made stricter, never looser (policy.stricter) — so
                              what you push meets the project's standards and yours. Alone, it's the whole setup

The four ways a project has callboard:
    set up to ship            callboard init: callboard.toml committed, the hook here
    set up here only          callboard init --local: callboard.local.toml alone, no hook, nothing of it in git
    came with it              callboard.toml arrived with the clone; callboard init installs the hook (git never copies one)
    came with it, made yours  the same, and callboard init --local for what's different on this computer

What's found (``detect``): the tests the project has set up, in each language callboard/unittests.py runs (unit_found: Python's,
pytest's or unittest's; go test; npm test; Maven or Gradle; dotnet test; RSpec or rake; PHPUnit; cargo test; swift test;
CTest or make test; prove; busted; Bats), mypy ticked in Python Validation where its settings are, Go (go.mod), and
what Build Validation reads (shell scripts, GitHub workflows, Dockerfiles). Each integration names the commands it runs
(``requires``), so one that isn't installed here is said by name. The rules are callboard/starter.toml's for each kind.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tomllib

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (the callboard install: its ``callboard`` package is this folder)
if HOME not in sys.path:
    sys.path.insert(0, HOME)
from callboard import memo, policy  # noqa: E402 — the files' names, how one is written and checked; work done once a read

HOOK_MARK = "callboard gate push"   # (what makes a pre-push hook callboard's: in every hook callboard has written)


def hook_text(callboard: str, path: str) -> str:
    """The pre-push hook, with where callboard was (``callboard``) and the PATH it ran with (``path``) when it was written.
    A git app (a Mac's GitHub Desktop, Fork, Tower…) starts hooks with a bare PATH, /usr/bin:/bin and little more: no
    ~/bin, no Homebrew, so neither callboard nor the Python and tools a push's checks need. So the hook puts that PATH
    first, then runs the callboard that wrote it; one that's gone is looked for on the PATH; none found, the push stops
    with what to do (a push's checks not run is no gate, so it never goes on without them)."""
    seen: list[str] = []
    for d in path.split(os.pathsep):
        if os.path.isabs(d) and d not in seen and os.path.isdir(d):
            seen.append(d)
    q = shlex.quote
    return ('#!/bin/sh\n'
            f'# callboard: a push\'s run ({HOOK_MARK}: callboard.toml\'s gate for its branch) before each push. callboard hook remove takes this out.\n'
            '# Written by callboard hook install with your PATH and the callboard of then (run it again to bring them up to date):\n'
            '# a git app runs hooks with a bare PATH, without them.\n'
            + (f'PATH={q(os.pathsep.join(seen))}:"$PATH"; export PATH\n' if seen else '')
            + f'cb={q(callboard)}\n'
            '[ -x "$cb" ] || cb="$(command -v callboard 2>/dev/null)" || cb=""\n'
            '[ -n "$cb" ] || { echo "callboard: not found (not at the path this hook was written with, nor on the PATH): the push\'s checks were not run." >&2\n'
            '    echo "In a terminal, in this project: run \'callboard hook install\' to point this hook at callboard again, or \'callboard hook remove\' to take it out." >&2; exit 1; }\n'
            'exec "$cb" gate push\n')


def hook() -> str:
    """This callboard's pre-push hook: its own bin/callboard, and the PATH it runs with now."""
    return hook_text(os.path.join(HOME, "bin", "callboard"), os.environ.get("PATH", ""))


MESSAGE_MARK = "callboard tool release message"   # (what makes a commit-msg hook callboard's)


def message_hook_text(callboard: str, path: str) -> str:
    """The commit-msg hook: a commit's message made of the change notes it carries (callboard/release.py's message
    --hook: one left empty or "." filled in, any other given its Change-Note trailers). The PATH and callboard as the
    pre-push hook has them; it never stops a commit, callboard found or not."""
    seen: list[str] = []
    for d in path.split(os.pathsep):
        if os.path.isabs(d) and d not in seen and os.path.isdir(d):
            seen.append(d)
    q = shlex.quote
    return ('#!/bin/sh\n'
            f'# callboard: a commit\'s message made of its change notes ({MESSAGE_MARK}). callboard hook remove takes this out.\n'
            '# Written by callboard hook install with your PATH and the callboard of then; it never stops a commit.\n'
            + (f'PATH={q(os.pathsep.join(seen))}:"$PATH"; export PATH\n' if seen else '')
            + f'cb={q(callboard)}\n'
            '[ -x "$cb" ] || cb="$(command -v callboard 2>/dev/null)" || exit 0\n'
            '"$cb" tool release message --hook="$1" || true\n'
            'exit 0\n')


def message_hook() -> str:
    """This callboard's commit-msg hook."""
    return message_hook_text(os.path.join(HOME, "bin", "callboard"), os.environ.get("PATH", ""))


HEADER = """# callboard.toml — what this project's checks are, and what each finding is held to. Written by `callboard init` from
# what it found here; yours to change (by hand, or the Config tabs of `callboard ui`). A rule not set here is off.
# The shape, and every setting: `callboard config --help`, and callboard's README.
#
# This file is committed: everyone who clones the project gets the same checks, and the gates (the pre-push hook,
# GitHub) read it alone. What's yours on this computer only goes in callboard.local.toml (`callboard init --local`),
# laid over this file and never committed.

"""
DEFAULTS_HEADER = """# callboard's defaults for {root}: what it found there, held to what the project itself holds. That project has no
# callboard.toml, so callboard writes this again each run (defaults mode): change nothing here. callboard init makes it the
# project's (callboard.toml), callboard init --local yours alone (callboard.local.toml).

"""
LOCAL_HEADER = """# callboard.local.toml — this computer's own: never committed (it's listed in .git/info/exclude), never read by a gate.
# {what}
# Anything callboard.toml may say, this may: more integrations, other rules, a [tour] (the copy to a remote system: callboard/tour.py's formulas).

"""


@memo.kept
@memo.asked_once
def git(args: list[str], cwd: str) -> str:
    """git's word on ``args`` in ``cwd``, stripped; "" when it fails or isn't there."""
    try:
        got = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return got.stdout.strip() if got.returncode == 0 else ""


@memo.kept
def tracked(root: str) -> list[str]:
    """The project's files: git's (tracked, and new ones it doesn't ignore), else what's in the folder."""
    out = git(["ls-files", "--cached", "--others", "--exclude-standard"], root)
    if out:
        return out.split("\n")
    found = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules", ".venv", "venv", "__pycache__")]
        found += [os.path.relpath(os.path.join(dirpath, f), root) for f in files]
    return found


def _text(root: str, rel: str) -> str:
    try:
        with open(os.path.join(root, rel), encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def uses_pytest(root: str, files: list[str] | None = None) -> bool:
    """Whether the project's tests are pytest's: its settings (pytest.ini, pyproject.toml's [tool.pytest…], setup.cfg's
    [tool:pytest]), a conftest.py, or pytest in its test requirements. Else they're unittest's."""
    files = tracked(root) if files is None else files
    return "pytest.ini" in files or "[tool.pytest" in _text(root, "pyproject.toml") or "[tool:pytest]" in _text(root, "setup.cfg") \
        or any(os.path.basename(f) == "conftest.py" for f in files) or "pytest" in _text(root, "requirements_test.txt") + _text(root, "requirements-dev.txt")


# Unit Tests' runners beyond Python, Go and Node, one per language Ghostlight reads tests in (its languages/*.toml with
# a [tests] table): each on only where the project has set its tests up itself — the build or runner's settings that
# run them, and test files where that runner looks — never because the code is in that language (callboard/unittests.py)
UNIT_RUNNERS = ("python", "go", "node", "jvm", "dotnet", "ruby", "php", "rust", "swift", "c", "perl", "lua", "shell")
# Each language's linter in Code Validation, by its Unit Tests runner: what it reads, by the files' endings, what it needs,
# and its toggle (on where those tests are set up: callboard/typecheck.py's LANG_LINTERS).
LINTED = {"jvm": [("Java", (".java",), "java", "pmd"), ("Kotlin", (".kt", ".kts"), "java", "ktlint")], "dotnet": [("C#", (".cs",), "dotnet", "dotnetformat")],
          "ruby": [("Ruby", (".rb",), "gem", "rubocop")], "php": [("PHP", (".php",), "php", "phplint")], "rust": [("Rust", (".rs",), "cargo", "clippy")],
          "swift": [("Swift", (".swift",), "swift", "swiftformat")], "c": [("C/C++", (".c", ".cc", ".cpp", ".cxx"), "python3", "clangtidy")],
          "perl": [("Perl", (".pl", ".pm", ".t"), "perl", "perlwarn")], "lua": [("Lua", (".lua",), "luarocks", "luacheck")]}


def _under(f: str, *tops: str) -> bool:
    """Whether ``f`` is in one of those folders, at the top or under another (a module's own src/test/)."""
    return any(f.startswith(t + "/") or f"/{t}/" in f for t in tops)


def _any_text(root: str, files: list[str], names: tuple[str, ...], *said: str, cap: int = 200) -> bool:
    """Whether any of the files of those base names (at most ``cap`` of them read) says any of ``said``."""
    hits = [f for f in files if os.path.basename(f) in names or f.endswith(tuple(n for n in names if n.startswith(".")))][:cap]
    return any(any(w in _text(root, f) for w in said) for f in hits)


@memo.kept
def unit_found(root: str, files: list[str] | None = None) -> dict[str, dict]:
    """Each language whose tests this project has set up, as callboard's Unit Tests runs them: {runner: {"what", "from",
    "needs"}} — ``from`` the files that say so, ``needs`` the command it runs with. The runner's key is its [unit] toggle."""
    files = tracked(root) if files is None else files
    has = set(files)
    out: dict[str, dict] = {}
    python = any(f.endswith(".py") for f in files) and bool(has & {"pyproject.toml", "setup.py", "setup.cfg", "pytest.ini", "requirements.txt"}
                                                           or any(f.startswith(("tests/", "test/")) and f.endswith(".py") for f in files))
    if python and (uses_pytest(root, files) or any(f.startswith(("tests/", "test/")) and f.endswith(".py") for f in files)):
        tests = [f for f in files if f.endswith(".py") and (f.startswith(("tests/", "test/")) or os.path.basename(f).startswith("test_"))]
        out["python"] = {"what": "Python", "from": ("pytest's settings · " if uses_pytest(root, files) else "") + _n(len(tests), "test file"), "needs": "python3"}
    go = [f for f in files if f.endswith("_test.go")]
    if "go.mod" in has and go:   # (a go.mod with no test in it has nothing for go test to run)
        out["go"] = {"what": "Go", "from": "go.mod · " + _n(len(go), "_test.go file"), "needs": "go"}
    if "package.json" in has:
        try:
            test = str((json.loads(_text(root, "package.json") or "{}").get("scripts") or {}).get("test") or "")
        except (ValueError, AttributeError):
            test = ""
        if test and "no test specified" not in test:
            out["node"] = {"what": "Node", "from": "package.json's test script", "needs": "npm"}
    # Java and Kotlin: Maven or Gradle (the project's wrapper where it has one), its tests under src/test
    jvm = [f for f in files if f.endswith((".java", ".kt")) and _under(f, "src/test", "test")]
    build = "pom.xml" if "pom.xml" in has else next((b for b in ("build.gradle.kts", "build.gradle") if b in has), "")
    if build and jvm:
        maven = build == "pom.xml"
        wrapper = "mvnw" if maven else "gradlew"
        out["jvm"] = {"what": "Java & Kotlin", "from": f"{build} · " + _n(len(jvm), "test file"),
                      "needs": "java" if wrapper in has else "mvn" if maven else "gradle"}
    # A C# project that references a test framework's SDK (dotnet test runs each)
    projs = [f for f in files if f.endswith((".csproj", ".fsproj", ".vbproj"))]
    tested = [f for f in projs if any(w in _text(root, f) for w in ("Microsoft.NET.Test.Sdk", "xunit", "NUnit", "MSTest"))]
    if tested:
        out["dotnet"] = {"what": "C#", "from": _n(len(tested), "test project"), "needs": "dotnet"}
    # Ruby: RSpec's (its .rspec, or rspec in the Gemfile, and spec/*_spec.rb), else Minitest's through the Rakefile
    specs = [f for f in files if f.endswith("_spec.rb") and f.startswith("spec/")]
    minis = [f for f in files if f.endswith("_test.rb") and f.startswith("test/")]
    if specs and (".rspec" in has or "rspec" in _text(root, "Gemfile")):
        out["ruby"] = {"what": "Ruby", "from": (".rspec" if ".rspec" in has else "Gemfile's rspec") + " · " + _n(len(specs), "spec file"),
                       "needs": "bundle" if "Gemfile" in has else "rspec"}
    elif minis and "Rakefile" in has and "TestTask" in _text(root, "Rakefile"):
        out["ruby"] = {"what": "Ruby", "from": "Rakefile's test task · " + _n(len(minis), "test file"), "needs": "bundle" if "Gemfile" in has else "rake"}
    # PHP: PHPUnit's settings, and its tests
    php = [f for f in files if f.endswith("Test.php") and f.startswith(("tests/", "test/"))]
    unit = next((x for x in ("phpunit.xml", "phpunit.xml.dist", "phpunit.dist.xml") if x in has), "")
    if unit and php:
        out["php"] = {"what": "PHP", "from": f"{unit} · " + _n(len(php), "test file"), "needs": "php"}
    # Rust: a Cargo.toml, and tests (in tests/, or a #[test] in the code)
    rs = [f for f in files if f.endswith(".rs")]
    if "Cargo.toml" in has and rs and (any(_under(f, "tests") for f in rs) or _any_text(root, rs, (".rs",), "#[test]", "#[tokio::test]")):
        out["rust"] = {"what": "Rust", "from": "Cargo.toml · " + _n(len(rs), ".rs file"), "needs": "cargo"}
    # Swift: a Package.swift and its Tests/, else an Xcode project's unit-test target
    sw = [f for f in files if f.endswith(".swift") and f.startswith("Tests/")]
    if "Package.swift" in has and sw:
        out["swift"] = {"what": "Swift", "from": "Package.swift · " + _n(len(sw), "test file"), "needs": "swift"}
    elif "Package.swift" not in has:   # (else an Xcode project with a unit-test target: xcodebuild test runs it)
        pbx = next((f for f in files if f.endswith(".xcodeproj/project.pbxproj")
                    and "com.apple.product-type.bundle.unit-test" in _text(root, f)), "")
        if pbx:
            out["swift"] = {"what": "Swift", "from": os.path.basename(os.path.dirname(pbx)) + " · Xcode's tests", "needs": "xcodebuild"}
    # C and C++: the tests CMake declares (CTest's), else the Makefile's own test or check target
    if _any_text(root, files, ("CMakeLists.txt",), "add_test(", "enable_testing(", "include(CTest)", "gtest_discover_tests("):
        out["c"] = {"what": "C/C++", "from": "CMakeLists.txt's tests (CTest)", "needs": "ctest"}
    elif "Makefile" in has and any(ln.startswith(("test:", "check:")) for ln in _text(root, "Makefile").splitlines()):
        out["c"] = {"what": "C/C++", "from": "the Makefile's test target", "needs": "make"}
    # Perl: t/*.t, in a distribution (its Makefile.PL, Build.PL, cpanfile, dist.ini) or with prove's settings
    pl = [f for f in files if f.startswith("t/") and f.endswith(".t")]
    perl = next((x for x in ("Makefile.PL", "Build.PL", "cpanfile", "dist.ini", ".proverc") if x in has), "")
    if pl and perl:
        out["perl"] = {"what": "Perl", "from": f"{perl} · " + _n(len(pl), "test file"), "needs": "prove"}
    # Lua: busted's, its .busted or a rockspec, and spec/*_spec.lua
    lua = [f for f in files if f.endswith("_spec.lua") and f.startswith("spec/")]
    rock = ".busted" if ".busted" in has else next((f for f in files if f.endswith(".rockspec")), "")
    if lua and rock:
        out["lua"] = {"what": "Lua", "from": f"{rock} · " + _n(len(lua), "spec file"), "needs": "busted"}
    # shell: Bats files (a .bats file is a test suite by what it is); a plain script under test/ is never run
    bats = [f for f in files if f.endswith(".bats") and f.startswith(("test/", "tests/"))]
    if bats:
        out["shell"] = {"what": "Shell", "from": _n(len(bats), ".bats file"), "needs": "bats"}
    return out


@memo.kept
def test_languages(root: str, files: list[str] | None = None) -> dict[str, bool]:
    """The languages this project's tests are in, as callboard's Unit Tests runs them (unit_found): each runner of
    UNIT_RUNNERS, True where the project has its tests set up; "gomod", whether it has a go.mod (go vet's: it reads
    the code, tests or not); and "swiftcode", whether it has Swift (swift-format's: an Xcode project has no SwiftPM tests)."""
    files = tracked(root) if files is None else files
    found = unit_found(root, files)
    return {**{k: k in found for k in UNIT_RUNNERS}, "gomod": "go.mod" in set(files), "swiftcode": any(f.endswith(".swift") for f in files)}


def _n(n: int, one: str, many: str = "") -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _python(files: list[str], has: set[str]) -> bool:
    """A Python project: Python files, and its settings (pyproject.toml, setup.py…) or tests in tests/ or test/."""
    return any(f.endswith(".py") for f in files) and bool(has & {"pyproject.toml", "setup.py", "setup.cfg", "pytest.ini", "requirements.txt"}
                                                         or any(f.startswith(("tests/", "test/")) and f.endswith(".py") for f in files))


@memo.kept   # (asked by the Integrations page's list and by each setting's availability: worked out once a read)
def evidence(root: str, files: list[str] | None = None) -> dict[str, list[dict]]:
    """What callboard init finds here, by the catalogue entry it adds for it: each [{"what", "from", "needs", "option"}] —
    ``what`` one of the entry's languages (catalog.toml's langs: "Go"), ``from`` the files that say so ("go.mod · 68
    _test.go files"), ``needs`` the command it runs with, ``option`` the toggle that turns that part off. The Integrations
    page says them; detect adds an entry where it has any."""
    files = tracked(root) if files is None else files
    has = set(files)
    found: dict[str, list[dict]] = {}
    unit = [dict(x, option=k) for k, x in unit_found(root, files).items()]
    if unit:
        found["unit"] = unit
    types = []
    if _python(files, has):
        mypy = bool(has & {"mypy.ini", ".mypy.ini"}) or "[tool.mypy]" in _text(root, "pyproject.toml") or "[mypy]" in _text(root, "setup.cfg")
        types.append({"what": "Python", "from": _n(sum(f.endswith(".py") for f in files), ".py file") + (" · mypy's settings" if mypy else ""),
                      "needs": "npx", "option": "", "mypy": mypy})
        # the standards and the linters the project's own settings say it keeps (callboard/standards.py): each said with
        # what says so; a linter's toggle is on where it's found, a standard is held by the project's own tool
        from callboard import standards
        cat = standards.catalog()
        for key, where in standards.found(root).items():
            if key in ("editorconfig", "prettier"):
                continue   # (any project's, not the Python's: below)
            types.append({"what": cat[key]["title"] if key in cat else key, "from": where, "needs": "", "option": key})
    if ".editorconfig" in has:   # (the editors' settings the project keeps, whatever its languages: callboard/editorconfig.py)
        types.append({"what": "EditorConfig", "from": ".editorconfig", "needs": "", "option": "editorconfig"})
    from callboard import standards as std
    pretty = std.prettier_config(root)
    if pretty:   # (the layout it keeps a Prettier config for, whatever its languages)
        types.append({"what": "Prettier", "from": pretty, "needs": "npm", "option": "prettier"})
    if "go.mod" in has:
        types.append({"what": "Go", "from": "go.mod · " + _n(sum(f.endswith(".go") for f in files), ".go file"), "needs": "go", "option": "govet"})
    linted = set(unit_found(root, files)) if any(f.endswith(tuple(e for v in LINTED.values() for _, ends, _, _ in v for e in ends)) for f in files) else set()
    if any(f.endswith(".swift") for f in files):   # (Swift's linter reads the code, tests or not: an Xcode project's too)
        linted.add("swift")
    for runner in [r for r in UNIT_RUNNERS if r in linted]:
        for what, ends, needs, option in LINTED.get(runner, []):   # (each other language's linter: where its tests are set up)
            n = sum(f.endswith(ends) for f in files)
            if n:
                types.append({"what": what, "from": _n(n, f"{ends[0]} file"), "needs": needs, "option": option})
    if types:
        found["types"] = types
    web = []
    css, pages = [f for f in files if f.endswith(".css") and ".min." not in f], [f for f in files if f.endswith((".html", ".htm"))]
    beside = {os.path.dirname(f) for f in css + pages}   # (a script beside a page is the page's: callboard/webcheck.py's web_files)
    js = [f for f in files if f.endswith((".js", ".mjs", ".cjs")) and os.path.dirname(f) in beside and ".min." not in f]
    if css:
        web.append({"what": "CSS", "from": _n(len(css), "stylesheet"), "needs": "npm", "option": "stylelint"})
    own = sorted(f for f in files if f.count("/") <= 1 and os.path.basename(f).startswith("eslint.config."))   # (the project's own ESLint config: callboard/webcheck.py's eslint_config)
    if own:
        n = sum(f.endswith((".js", ".mjs", ".cjs")) and ".min." not in f for f in files)
        web.append({"what": "JavaScript", "from": f"{own[0]} · " + _n(n, "script"), "needs": "npm", "option": "eslint"})
    elif js:
        web.append({"what": "JavaScript", "from": _n(len(js), "script") + " beside the pages", "needs": "npm", "option": "eslint"})
    if pages:
        web.append({"what": "HTML", "from": _n(len(pages), "page"), "needs": "npm", "option": "htmlvalidate"})
    if web:
        found["dhtml"] = web
    build = []
    scripts_ = [f for f in files if f.endswith((".sh", ".bash"))]
    flows = [f for f in files if f.startswith(".github/workflows/") and f.endswith((".yml", ".yaml"))]
    docker = [f for f in files if os.path.basename(f).startswith("Dockerfile")]
    if scripts_:
        build.append({"what": "shell", "from": _n(len(scripts_), "shell script"), "needs": "", "option": ""})
    if flows:
        build.append({"what": "workflows", "from": _n(len(flows), "workflow") + " in .github/workflows", "needs": "", "option": ""})
    if docker:
        build.append({"what": "Docker", "from": docker[0] if len(docker) == 1 else _n(len(docker), "Dockerfile"), "needs": "", "option": ""})
    if build:
        found["build"] = build
    # HA Quality Scale: where there's a Home Assistant integration (callboard/haquality.py's: a folder of
    # custom_components with a manifest.json that names its domain)
    from callboard import haquality
    pkg = haquality.integration(root) if any(f.startswith("custom_components/") and f.endswith("/manifest.json") for f in files) else ""
    if pkg:
        found["haquality"] = [{"what": "Home Assistant", "from": f"{pkg}/manifest.json", "needs": "", "option": ""}]
    # MQTT Conformance: where the project's code speaks MQTT (callboard/mqtt.py's: it builds the protocol itself, or uses
    # an MQTT library), as a client, a server, or a bridge that is both
    from callboard import mqtt
    speaking = mqtt.sources(root, files=files)
    if mqtt.role_of(speaking):
        found["mqtt"] = [{"what": f"an MQTT {mqtt.role_of(speaking)}", "from": next(iter(speaking)), "needs": "", "option": ""}]
    # Other Software: where the project keeps a table of the other software it gives instructions for (callboard/guides.py's:
    # a howto.toml of [software.<id>] tables)
    from callboard import guides
    table = guides.find_table(root)
    if table:
        found["guides"] = [{"what": "instructions in other software", "from": os.path.relpath(table, root), "needs": "", "option": ""}]
    return found


DEPENDENCY_FILES = ("pyproject.toml", "package.json", "go.mod")   # (with requirements*.txt, a Dockerfile and dev/tools.toml: what Dependencies reads)


def fits(root: str, files: list[str] | None = None, ev: dict[str, list[dict]] | None = None) -> dict[str, list[dict]]:
    """What in this project an integration that isn't callboard init's to add would have to work on, by its catalogue
    entry (catalog.toml's ``applies = "fits"``): each [{"what", "from"}], as ``evidence`` says what init found. An entry
    with none here doesn't apply to the project: the Integrations page puts it away with the others that don't
    (callboard/catalog.py's ``tucked``). One that couldn't be looked for is said to fit, with why: nothing is put away
    for a mistake."""
    files = tracked(root) if files is None else files
    ev = evidence(root, files) if ev is None else ev
    out: dict[str, list[dict]] = {}

    def look(cid: str, find) -> None:
        try:
            got = find()
        except (OSError, ValueError, KeyError, TypeError, policy.ConfigError) as e:
            got = [("couldn't be looked for", str(e))]
        if got:
            out[cid] = [{"what": what, "from": where} for what, where in got]

    python = [x for x in (ev.get("unit") or []) + (ev.get("types") or []) if x.get("what") == "Python"]
    tests = [x for x in ev.get("unit") or [] if x.get("what") == "Python"]
    pages = [f for f in files if f.endswith((".html", ".htm"))]
    look("env", lambda: [("Python", python[0]["from"])] if python else [])
    look("future", lambda: [("Python tests", tests[0]["from"])] if tests else [])

    def catalogs() -> list[tuple[str, str]]:
        folders = sorted({os.path.dirname(f) for f in files if f.endswith(".json") and os.path.basename(os.path.dirname(f)) in ("i18n", "locales")})
        return [(_n(len(folders), "catalog folder"), ", ".join(folders[:3]))] if folders else []
    look("i18n", catalogs)

    def pinned() -> list[tuple[str, str]]:
        got = sorted(f for f in files if os.path.basename(f) in DEPENDENCY_FILES or re.fullmatch(r"requirements.*\.txt", os.path.basename(f))
                     or os.path.basename(f).startswith("Dockerfile") or f == "dev/tools.toml")
        return [(_n(len(got), "file") + " with pins", ", ".join(got[:3]) + (" …" if len(got) > 3 else ""))] if got else []
    look("upkeep", pinned)

    def served() -> list[tuple[str, str]]:
        kept = sorted({os.path.dirname(f) for f in files if os.path.basename(f) == "manifest.json"
                       and os.path.basename(os.path.dirname(f)) in ("callboard_secureheaders", "callboard_pagechecks")})
        return ([(_n(len(pages), "page"), pages[0] if len(pages) == 1 else os.path.dirname(pages[0]) or ".")] if pages else []) \
            + [("shared web tests", ", ".join(kept))] * bool(kept)
    look("websecurity", served)

    def looks() -> list[tuple[str, str]]:
        css = {os.path.dirname(f) for f in files if f.endswith(".css")}
        web = sorted((d for d in {os.path.dirname(f) for f in pages} & css if d), key=len)
        guides = sorted(f for f in files if os.path.basename(f) == "style-guide.json")
        return [("a web UI", d) for d in web[:1]] + [("a style guide", g) for g in guides[:1]]
    look("style", looks)

    def copies() -> list[tuple[str, str]]:
        from callboard import standard, themekit
        kept = sorted({os.path.dirname(f) for f in files if os.path.basename(f) == "manifest.json" and os.path.basename(os.path.dirname(f)).startswith("callboard_")})
        kits = [os.path.relpath(k, root) for k in themekit.kits(root)]
        got = [(_n(len(kept), "shared copy", "shared copies"), ", ".join(kept[:3]) + (" …" if len(kept) > 3 else ""))] * bool(kept) \
            + [(_n(len(kits), "theme kit"), ", ".join(kits[:3]))] * bool(kits)
        if not got:
            yours, why = standard.claimed(root, standard.load())
            got = [("a project of yours", why)] * bool(yours)
        return got
    look("shared", copies)

    def held() -> list[tuple[str, str]]:
        from callboard import standard
        where = standard.path()
        return [("your standard", where)] if os.path.isfile(where) else []
    look("mystandard", held)

    def checkout() -> list[tuple[str, str]]:
        from callboard import standard
        there = standard.checkout()
        return [("your MyStandards", "this checkout")] if there and os.path.realpath(there) == os.path.realpath(root) else []
    look("everywhere", checkout)
    return out


def detect(root: str) -> list[dict]:
    """The integrations this project's code has: each {"id", "title", "kind", "cmd", "requires", "rules", "catalog"}
    (``rules``: the starter integration whose rules it takes; ``catalog``: the entry it is in callboard/catalog.toml,
    the Integrations page's list), and "options" where it has some ticked (its tool's, laid over those rules),
    in the board's order."""
    ev = evidence(root)
    found: list[dict] = []
    # Environment: first, where there's Python (its tests or its checks): whether this computer has what they need, so a
    # test never skips for want of a package nobody was told about (callboard/envcheck.py; callboard install-missing installs it)
    if any(x.get("what") == "Python" for x in (ev.get("unit") or []) + (ev.get("types") or [])):
        found.append({"id": "env", "title": "Environment", "kind": "checks", "cmd": "callboard tool envcheck", "requires": [],
                      "rules": "env", "catalog": "env"})
    # Unit Tests: one block, whatever languages the tests are in — callboard's own runner (callboard/unittests.py) runs
    # each one this project has set up (unit_found: Python's suite, go test, npm test, Maven…) into its one bar
    if ev.get("unit"):
        found.append({"id": "unit", "title": "Unit Tests", "kind": "tests", "cmd": "callboard tool unittests",
                      "requires": [x["needs"] for x in ev["unit"]], "rules": "unit", "catalog": "unit"})
    if ev.get("types"):
        # Code Validation: one block for the code read without running it — pyright and Ruff on the Python, and mypy
        # ticked where the project already keeps mypy's settings (it's the project's own type check); go vet on the Go
        # (on where there's a go.mod: its toggle's default). Its key v, as it's always had
        python = any(x["what"] == "Python" for x in ev["types"])
        mypy = any(x.get("mypy") for x in ev["types"])
        options = {"mypy": True} if mypy else {} if python else {"pyright": False, "ruff": False}   # (no Python: pyright and Ruff off)
        found.append({"id": "types", "title": "Code Validation", "letter": "v", "kind": "checks", "cmd": "callboard tool typecheck",
                      "requires": (["python3", "npx"] if python else []) + (["go"] if any(x["what"] == "Go" for x in ev["types"]) else []),
                      "rules": "types", "catalog": "types", **({"options": options} if options else {})})
    if ev.get("dhtml"):
        # DHTML: one block for the web's files — Stylelint, ESLint, html-validate (TypeScript where there's a jsconfig);
        # the accessibility check is the project's to tick, since it needs a browser
        found.append({"id": "dhtml", "title": "DHTML", "kind": "checks", "cmd": "callboard tool webcheck", "requires": ["node", "npm"],
                      "rules": "dhtml", "catalog": "dhtml"})
    if ev.get("build"):
        found.append({"id": "build", "title": "Build Validation", "kind": "checks", "cmd": "callboard tool buildcheck", "requires": [], "rules": "build", "catalog": "build"})
    # Coverage: where there are Python tests and the code they test is in one package (python_package), what of it they
    # ran — read from what the Unit Tests save as they run, so after them
    pkg = python_package(root) if any(x.get("what") == "Python" for x in ev.get("unit") or []) else ""
    if pkg:
        found.append({"id": "coverage", "title": "Coverage", "kind": "coverage", "cmd": "callboard tool coverage --callboard", "requires": [],
                      "after": ["unit"], "rules": "coverage", "catalog": "coverage", "package": pkg})
    # HA Quality Scale: where there's a Home Assistant integration, held to the scale's first tier until callboard.toml names another
    if ev.get("haquality"):
        found.append({"id": "haquality", "title": "HA Quality Scale", "kind": "haquality", "cmd": "callboard tool haquality", "requires": [],
                      "rules": "haquality", "catalog": "haquality"})
    # MQTT Conformance: where the code speaks MQTT, held to the standard it speaks — after the tests, whose failures it reads
    if ev.get("mqtt"):
        found.append({"id": "mqtt", "title": "MQTT Conformance", "kind": "mqtt", "cmd": "callboard tool mqtt", "requires": [], "follows": ["unit"],
                      "rules": "mqtt", "catalog": "mqtt"})
    # Other Software: where there's a table of it, each software's releases against the versions its instructions were checked on
    if ev.get("guides"):
        found.append({"id": "guides", "title": "Other Software", "kind": "guides", "cmd": "callboard tool guides", "requires": [],
                      "rules": "guides", "catalog": "guides"})
    return found


def branches(root: str) -> dict:
    """The branches, from the ones the repository has: a dev branch beside the default one is where the work is merged,
    the default one where releases are cut; else the default branch is both (releases are its tags)."""
    names = set(git(["for-each-ref", "--format=%(refname:short)", "refs/heads", "refs/remotes/origin"], root).replace("origin/", "").split())
    main = "master" if "master" in names and "main" not in names else "main"
    if names & {"dev", "develop"}:
        return {"release": main, "development": "dev" if "dev" in names else "develop"}
    return {"release": main}


def starter() -> dict:
    """callboard/starter.toml, read: the rules each integration starts with."""
    with open(policy.STARTER, "rb") as fh:
        return tomllib.load(fh)


def python_package(root: str, files: list[str] | None = None) -> str:
    """The folder the project's Python code is in, as Coverage reads it ([config] package): src/ in a src layout, else
    the one outermost package (a folder with an __init__.py whose parent has none: pkg/, or a Home Assistant
    integration's custom_components/<name>/) that isn't its tests'; "" when there's none, or several."""
    files = tracked(root) if files is None else files
    if any(f.startswith("src/") and f.endswith(".py") for f in files):
        return "src"
    skip = {"tests", "test", "testing", "docs", "doc", "examples", "scripts", "tools", "dev", "build", "dist"}
    inits = {f.rsplit("/", 1)[0] for f in files if f.endswith("/__init__.py")}
    tops = {d for d in inits if (d.rsplit("/", 1)[0] if "/" in d else "") not in inits and not set(d.split("/")) & skip and not d.startswith(".")}
    return tops.pop() if len(tops) == 1 else ""


# Guest mode (a project with no callboard.toml): callboard holds it to what the project itself holds, never to a bar of
# its own. What the project holds is callboard/baseline.py's rows (a failing test, a tool's error, coverage's fail_under,
# pytest's filterwarnings = error, what it needs to run its tests, its own coverage before the edits) — the same rows the
# Rules page's Baseline shows and every run lays under its rules, read through the same code (baseline.held). Every other
# rule the starter would set is shown as information, and a number it would set (coverage's 98%) isn't set at all. What
# a check tool finds is said as information too, and its settings measured against the code (callboard/measure.py).
def guest_rules(rules: dict, held: set[str]) -> dict:
    """The starter's rules for one integration as guest mode holds them: none, at the dev gate alone. What the project
    itself holds is its baseline's (laid under every run's rules), and every rule, and every later gate, waits for a
    config to set it."""
    out: dict = {}
    for key, table in rules.items():
        if key not in policy.STAGES or not isinstance(table, dict):
            out[key] = table
        elif key == policy.DEV:   # (a rule is a config's to set: the project's own hold as its baseline, and callboard sets none on its own account)
            out[key] = {name: v for name, v in table.items() if not isinstance(v, (dict, str))}
    out.setdefault(policy.DEV, {})   # (every integration at the dev gate, though the starter starts it at others)
    return out



def config_for(root: str, guest: bool = False) -> tuple[dict, list[dict]]:
    """A callboard.toml for the project as it is: its gates (the starting point that fits its branches, with the
    starter's GitHub events where the gate has what they need), the starter's tags, the integrations found here and
    the starter's rules for each at each gate (a project's file is only ever written from the starter here, at init).
    ``guest``: for defaults mode (write_defaults) — the project's own requirements alone (guest_rules): Coverage's
    shares as information, unless the project sets coverage's fail_under."""
    base = starter()
    found = detect(root)
    data: dict = {"config": {"version": 2, "read_only": False}}
    for k in ("tags", "github"):
        data[k] = base[k]
    names = branches(root)
    kinds = [k for k in policy.TAG_KINDS if data["tags"].get(k)]
    # (a guest's gates are its branches' too — where a pull request lands, my standard's [others] hold — but GitHub never
    # runs callboard there)
    data["gate"] = policy.layout(starting_point(root), names.get("release") or "main", names.get("development") or "", kinds, None if guest else base.get("gate"))
    data["integrations"] = {}
    for i in found:
        spec = {"title": i["title"], **({"letter": i["letter"]} if i.get("letter") else {}), "kind": i["kind"], "cmd": i["cmd"]}
        if i["requires"]:
            spec["requires"] = i["requires"]
        if i.get("after"):
            spec["after"] = i["after"]
        if i.get("package"):
            data["config"]["package"] = i["package"]
        data["integrations"][i["id"]] = spec
    from callboard import baseline
    own = baseline.rows(root) if guest else {}
    for i in found:
        rules = policy.applies(policy.starting_rules(copy.deepcopy(base.get(i["rules"], {})), i["cmd"]), i["kind"], policy.kinds_on(data["integrations"]))
        if guest:
            settings = policy.options_for(policy.schema(i["kind"]), i["cmd"]).settings
            rules = guest_rules(rules, {r["name"] for r in baseline.held(own, i["kind"], i["cmd"], settings)})
        data[i["id"]] = rules | i.get("options", {})
    used = policy.stages(data)   # (a gate the project doesn't use holds nothing)
    for id_, table in policy.rule_tables(data):
        data[id_] = {k: v for k, v in table.items() if k not in policy.STAGES or k in used}
    return policy.tidy(data), found


def starting_point(root: str) -> str:
    """The starting point for what belongs to each gate (policy.LAYOUTS), from the branches the repository has: release
    lines where it has release/… branches, a stable main branch released by tag where it has a dev branch beside it,
    else one branch and its tags."""
    names = set(git(["for-each-ref", "--format=%(refname:short)", "refs/heads", "refs/remotes/origin"], root).replace("origin/", "").split())
    if any(n.startswith("release/") for n in names):
        return "lines"
    return "main" if names & {"dev", "develop"} else "one"


def exclude(root: str, add: bool) -> bool:
    """callboard.local.toml in (or out of) .git/info/exclude: this checkout's own ignore list, itself never committed —
    so a project set up here only has nothing of callboard's in git, a .gitignore line included. Whether it changed."""
    path = git(["rev-parse", "--git-path", "info/exclude"], root)
    if not path:
        return False
    path = os.path.join(root, path)
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().split("\n")
    except OSError:
        lines = []
    line = "/" + policy.LOCAL
    if add == (line in lines):
        return False
    lines = [*[ln for ln in lines if ln != line], *([line] if add else [])]
    while lines and lines[-1] == "":
        lines.pop()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return True


def hook_path(root: str) -> str:
    """Where this checkout's pre-push hook is (git's hooks path), "" when it's not a repository."""
    path = git(["rev-parse", "--git-path", "hooks/pre-push"], root)
    return os.path.join(root, path) if path else ""


def hook_state(root: str) -> str:
    """The pre-push hook in this checkout: "callboard" (a push's checks run before each push), "own" (a hook of the
    project's own: callboard's line isn't in it), "none", or "nogit" (not a repository)."""
    path = hook_path(root)
    if not path:
        return "nogit"
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return "callboard" if HOOK_MARK in fh.read() else "own"
    except OSError:
        return "none"


def install_hook(root: str) -> str:
    """The pre-push hook: a push's checks before each push. One of callboard's already here is written again where it
    isn't this callboard's of now (an older one's, another checkout's, another PATH). What was done, said."""
    path = hook_path(root)
    if not path:
        return "not a git repository: no hook"
    text = hook()
    if os.path.exists(path):
        with open(path, encoding="utf-8", errors="replace") as fh:
            had = fh.read()
        if HOOK_MARK not in had:
            return f"{path} is a hook of your own: left as it is (add `callboard gate push` to it to run a push's checks)"
        if had == text:
            return f"{path} is callboard's already"
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return f"updated {path}: it runs {os.path.join(HOME, 'bin', 'callboard')}, with this PATH, whatever PATH git starts it with"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(path, 0o755)  # noqa: S103 — (a hook is a command git runs: executable, as git's own samples are)
    return f"wrote {path}: a push's checks run before each push, held to its branch's gate (callboard hook remove takes it out)"


def remove_hook(root: str) -> str:
    """The pre-push hook taken out where it's callboard's (one of the project's own is left as it is, and said so); what
    was done, "" for nothing."""
    path = hook_path(root)
    if not path or not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8", errors="replace") as fh:
        if HOOK_MARK not in fh.read():
            return f"{path} isn't callboard's: left as it is"
    os.remove(path)
    return f"removed {path}"


def message_hook_path(root: str) -> str:
    """Where this checkout's commit-msg hook is, "" when it's not a repository."""
    path = git(["rev-parse", "--git-path", "hooks/commit-msg"], root)
    return os.path.join(root, path) if path else ""


def install_message_hook(root: str) -> str:
    """The commit-msg hook (a commit's message made of its change notes), beside the pre-push one: one of the project's
    own is left as it is. What was done, said; "" for nothing."""
    path = message_hook_path(root)
    if not path:
        return ""
    text = message_hook()
    if os.path.exists(path):
        with open(path, encoding="utf-8", errors="replace") as fh:
            had = fh.read()
        if MESSAGE_MARK not in had:
            return f"{path} is a hook of your own: left as it is (add `callboard tool release message --hook=\"$1\"` to it for messages made of the change notes)"
        if had == text:
            return ""
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return f"updated {path}"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(path, 0o755)  # noqa: S103 — (a hook is a command git runs: executable, as git's own samples are)
    return f"wrote {path}: a commit left with no message (or \".\") gets the one its change notes make, and every commit their Change-Note lines"


def remove_message_hook(root: str) -> str:
    """The commit-msg hook taken out where it's callboard's; what was done, "" for nothing."""
    path = message_hook_path(root)
    if not path or not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8", errors="replace") as fh:
        if MESSAGE_MARK not in fh.read():
            return f"{path} isn't callboard's: left as it is"
    os.remove(path)
    return f"removed {path}"


def ask(question: str, default: bool, yes: bool) -> bool:
    """A yes or no asked on the terminal, ``default`` on Enter; without a terminal, or with ``yes``, the default."""
    if yes or not sys.stdin.isatty():
        return default
    got = input(f"  {question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
    return default if not got else got.startswith("y")


def said_found(found: list[dict], root: str = "") -> None:
    """Each integration found, said with its command, and the commands it needs that aren't installed here; then (with
    ``root``) the ones that fit the project and are the person's to add (``said_fits``)."""
    for i in found:
        missing = [n for n in i["requires"] if shutil.which(n) is None]
        print(f"  {i['title']}: {i['cmd']}" + (f"   (not installed here: {', '.join(missing)})" if missing else ""))
    if not found:
        print("  no tests or checks found: add them under [integrations] (callboard's README: Use it in a project)")
    if root:
        said_fits(root, {str(i.get("catalog") or "") for i in found})


def said_fits(root: str, added: set[str]) -> None:
    """The integrations that fit this project and aren't callboard init's to add (callboard/catalog.py's also_fits), in a
    line: each ticked on the Integrations page. The ones that don't apply here aren't said."""
    from callboard import catalog
    try:
        also = catalog.also_fits(root, added)
    except (OSError, ValueError, policy.ConfigError):
        return
    if also:
        print(f"  also fits this project: {', '.join(also)} (yours to tick on the Integrations page: 'callboard ui')")


def said_gates(root: str, data: dict) -> None:
    """The starting point the gates were given, and what belongs to each (the Gates page changes it)."""
    print(f"  gates: started from \"{policy.LAYOUT_NAMES[starting_point(root)]}\" (the Gates page changes what belongs to each)")
    for g in policy.stages(data):
        spec = policy.stage_spec(data, g)
        has = [*spec.get("branches", []), *(f"{k} tags" for k in spec.get("tags", []))]
        print(f"    {g.capitalize()}: " + (", ".join(has) if has else "") + (("; " if has else "") + "every branch no other gate lists" if g == "dev" else ""))


def as_setup(data: dict) -> dict:
    """A setup's tables as a file of the project's own holds them: defaults mode's mark ([config] defaults, the project
    the cache's file is for) taken out."""
    out = copy.deepcopy(data)
    if isinstance(out.get("config"), dict):
        out["config"].pop("defaults", None)
    return out


def write_alone(root: str, data: dict) -> tuple[str, str]:
    """callboard.local.toml written whole, for a project with no callboard.toml: this computer's setup alone (callboard
    init --local, or the first change made in callboard ui to the defaults it found), listed in .git/info/exclude."""
    own = os.path.join(root, policy.LOCAL)
    data = as_setup(data)
    policy.Config(own, data).check()
    text = LOCAL_HEADER.format(what="This project has no callboard.toml: this file is the whole setup, here only, with no gate.") + policy.dumps(data)
    with open(own + ".tmp", "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(own + ".tmp", own)
    exclude(root, True)
    return own, text


def write_project(root: str, data: dict) -> tuple[str, str]:
    """callboard.toml written for the project (callboard init, or callboard ui's Make the project's config): never over
    one that's there."""
    shared = os.path.join(root, policy.FILE)
    if os.path.exists(shared):
        raise ValueError(f"{shared} is here already")
    data = as_setup(data)
    policy.Config(shared, data).check()
    text = HEADER + policy.dumps(data)
    with open(shared, "w", encoding="utf-8") as fh:
        fh.write(text)
    return shared, text


def init(root: str, local: bool, yes: bool) -> int:
    """``callboard init``: callboard.toml written from what's found (or, ``local``, callboard.local.toml), and the
    pre-push hook offered."""
    shared, own = os.path.join(root, policy.FILE), os.path.join(root, policy.LOCAL)
    if local:
        if os.path.exists(own):
            print(f"{own} already exists")
        elif os.path.exists(shared):
            with open(own, "w", encoding="utf-8") as fh:
                fh.write(LOCAL_HEADER.format(what=f"Laid over {policy.FILE} table by table: what's set here wins, on this computer's board and UI."))
            print(f"wrote {own}: empty, for what's different on this computer (laid over {policy.FILE})")
        else:
            data, found = config_for(root)
            write_alone(root, data)
            print(f"wrote {own}: this computer's alone, nothing of it in git, no hook")
            said_found(found, root)
            said_gates(root, data)
        if exclude(root, True):
            print("listed it in .git/info/exclude: git never sees it")
        return 0
    if os.path.exists(shared):
        policy.Config(shared, local=False).check()
        print(f"{shared} is here already: this project comes with callboard")
    else:
        data, found = config_for(root)
        write_project(root, data)
        print(f"wrote {shared}: commit it, and everyone who clones the project has these checks")
        said_found(found, root)
        said_gates(root, data)
    if not hook_path(root):
        return 0
    if ask("Run a push's checks before each push (a pre-push hook in this checkout)?", True, yes):
        print(install_hook(root))
        msg = install_message_hook(root)
        if msg:
            print(msg)
    else:
        print("no hook: callboard hook install adds it later")
    return 0


def write_defaults(root: str) -> tuple[str, list[dict]]:
    """Defaults mode: what's found here as a callboard.toml in this computer's cache (policy.defaults_file), for a project
    with neither file — written again each run, so it's the project as it is now. Nothing is written in the project."""
    data, found = config_for(root, guest=True)
    data["config"]["defaults"] = os.path.realpath(root)   # (the project it's for: the file isn't in it)
    path = policy.defaults_file(root)
    policy.Config(path, data, local=False).check()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    text = DEFAULTS_HEADER.format(root=os.path.realpath(root)) + policy.dumps(data)
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(path + ".tmp", path)
    return path, found


def declined_file() -> str:
    """Where this computer keeps the projects whose offer to set callboard up was declined."""
    return os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "callboard", "defaults-declined")


def declined(root: str) -> bool:
    """Whether the offer to set callboard up in that project was declined here."""
    try:
        with open(declined_file(), encoding="utf-8") as fh:
            return os.path.realpath(root) in fh.read().split("\n")
    except OSError:
        return False


def offer(root: str) -> int:
    """After a run in defaults mode (guest mode: no callboard.toml, no callboard.local.toml), at a terminal: the two
    commands that set callboard up here, said and nothing asked, so the run ends as it finished. Not said in a project
    whose offer was declined on this computer (``declined``: kept in this computer's state, not the project)."""
    if declined(root):
        return 0
    print("\nThis project has no callboard.toml: that run used the defaults callboard found here. To set it up:")
    print("  1. Local only:           callboard init --local")
    print("     callboard.local.toml, never committed, to add your own checks")
    print("  2. Project integration:  callboard init")
    print("     callboard.toml, to commit, with its gates")
    said_fits(root, {str(i.get("catalog") or "") for i in detect(root)})
    return 0


def remove(root: str, yes: bool) -> int:
    """``callboard remove``: callboard's pre-push hook taken out, and this computer's callboard.local.toml deleted when
    you say so."""
    for said in (remove_hook(root), remove_message_hook(root)):
        if said:
            print(said)
    own = os.path.join(root, policy.LOCAL)
    if os.path.exists(own) and ask(f"Delete {own} (this computer's setup: it isn't in git, so it can't be had back)?", False, yes):
        os.remove(own)
        print(f"removed {own}")
        if exclude(root, False):
            print("took it out of .git/info/exclude")
    elif os.path.exists(own):
        print(f"{own} kept")
    if os.path.exists(os.path.join(root, policy.FILE)):
        print(f"{policy.FILE} is the project's, committed: left as it is (git rm {policy.FILE} takes callboard out for everyone)")
    return 0


def main(argv: list[str] | None = None) -> int:
    """``callboard init``, ``remove``, ``defaults`` and ``hook``, as bin/callboard runs them."""
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["hook"] and args[1:] in (["install"], ["remove"]):
        root = git(["rev-parse", "--show-toplevel"], os.getcwd())
        if not root:
            print("callboard hook: not in a git repository", file=sys.stderr)
            return 1
        print((install_hook(root) if args[1] == "install" else remove_hook(root)) or "no pre-push hook here")
        msg = install_message_hook(root) if args[1] == "install" else remove_message_hook(root)
        if msg:
            print(msg)
        return 0
    if args[:1] in (["defaults"], ["offer"]) and len(args) == 1:   # (bin/callboard's, in defaults mode: the file, then the commands to set it up)
        root = git(["rev-parse", "--show-toplevel"], os.getcwd())
        if not root:
            print(f"callboard: no {policy.FILE} (or {policy.LOCAL}) here or in a folder above it, and this isn't a git repository: "
                  "in your project, run: callboard init", file=sys.stderr)
            return 1
        try:
            if args[0] == "offer":
                return offer(root)
            path, found = write_defaults(root)
        except policy.ConfigError as e:
            print(f"callboard: {e}", file=sys.stderr)
            return 2
        print(path)
        print(f"No {policy.FILE} here: running on the defaults callboard found (" + (", ".join(i["title"] for i in found) or "no tests or checks")
              + "). Nothing is written in the project.", file=sys.stderr)
        return 0
    if not args or args[0] in ("-h", "--help") or args[0] not in ("init", "remove"):
        print((__doc__ or "").split("\n\n")[1])
        return 0 if args and args[0] in ("-h", "--help") else 2
    cmd, rest = args[0], args[1:]
    unknown = [a for a in rest if a not in ("--local", "--yes", "-y")]
    if unknown or (cmd == "remove" and "--local" in rest):
        print(f"callboard {cmd}: unknown option {' '.join(unknown) or '--local'} (callboard init [--local] [--yes], callboard remove [--yes])", file=sys.stderr)
        return 2
    root = git(["rev-parse", "--show-toplevel"], os.getcwd()) or os.getcwd()
    try:
        if cmd == "init":
            return init(root, "--local" in rest, "--yes" in rest or "-y" in rest)
        return remove(root, "--yes" in rest or "-y" in rest)
    except policy.ConfigError as e:
        print(f"callboard {cmd}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    from callboard import cli  # (callboard/cli.py: what every tool's command line does the same)
    _rc = cli.front(sys.argv[1:], __doc__, "callboard tool install", options=("--local", "--yes", "-y"), commands=("init", "remove", "hook", "defaults", "offer"))
    sys.exit(main() if _rc is None else _rc)
