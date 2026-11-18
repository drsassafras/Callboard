"""Coverage reports, every language's, read as lines: {file from the project's root: {"code": [its lines of code],
"ran": [those a test ran]}} — what callboard/coverage.py holds to its rules, whatever wrote it.

Each language's tests write their coverage in their own tool's format (callboard/unittests.py runs each with it on); the
readers here make each one the same shape, so the rules (fresh, settled, the bars, the unedited code) are one code for
every language:

    lcov(path, root)        LCOV's tracefile: c8 (JavaScript), cargo llvm-cov (Rust)
    cobertura(path, root)   Cobertura's XML: coverlet (C#), gcovr (C/C++), kcov (shell)
    clover(path, root)      Clover's XML: PHPUnit
    jacoco(path, root)      JaCoCo's XML: Maven's and Gradle's (Java, Kotlin)
    lines_json(path, root)  {file: [count or null, …]} by line, from 1: Ruby's own Coverage module (callboard's hook)
    llvm_json(path, root)   llvm-cov export's JSON (its segments): swift test --enable-code-coverage
    xccov_json(path, root)  xccov view --archive --json's {file: [{line, isExecutable, executionCount}, …]}: Xcode's tests
    luacov(path, root)      LuaCov's report (luacov.report.out): busted --coverage
    tsv(text, root)         "file<TAB>line<TAB>count" lines: Devel::Cover's database, as callboard reads it (Perl)

A file outside the project (a library, the runner itself) or a test of the project's own (``is_test``) isn't counted.
Two reports of one file (a test binary each) are one: a line ran where either ran it.
"""

from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ET

Lines = dict[str, dict[str, list[int]]]

# Where a project keeps its tests, by folder and by file name: what isn't the code the tests are measured on.
TEST_DIRS = {"test", "tests", "t", "spec", "specs", "__tests__", "testdata", "Tests", "Test"}
TEST_FILE = re.compile(r"(^test_.*|.*_test\.\w+$|.*_spec\.\w+$|.*\.(test|spec)\.[cm]?[jt]sx?$|.*Tests?\.(java|kt|cs|swift|php)$|.*\.t$|.*\.bats$)")
SKIP_DIRS = {"node_modules", "vendor", "target", "build", ".build", "bin", "obj", "dist", "coverage", "__pycache__"}


def is_test(rel: str) -> bool:
    """Whether that file (from the project's root) is a test of the project's, not its code."""
    parts = rel.replace(os.sep, "/").split("/")
    return any(p in TEST_DIRS for p in parts[:-1]) or bool(TEST_FILE.match(parts[-1]))


def inside(path: str, root: str, base: str = "") -> str:
    """That file from the project's root ("" where it's outside it, a test, or in a folder of what's built or fetched):
    ``path`` as the report says it, absolute or from ``base`` (the report's own folder, else the root)."""
    if not path:
        return ""
    real_root = os.path.realpath(root)
    full = path if os.path.isabs(path) else os.path.join(base or root, path)
    full = os.path.realpath(full)
    if not full.startswith(real_root + os.sep):
        return ""
    rel = os.path.relpath(full, real_root).replace(os.sep, "/")
    parts = rel.split("/")
    if any(p in SKIP_DIRS or p.startswith(".") for p in parts[:-1]) or is_test(rel):
        return ""
    return rel


class Merged:
    """Lines as they're read, report by report: a line is code where any report says it is, ran where any ran it."""

    def __init__(self):
        """Nothing read yet."""
        self.code: dict[str, set[int]] = {}
        self.ran: dict[str, set[int]] = {}

    def add(self, rel: str, line: int, count: int | float | None) -> None:
        """A line a report says of that file (none where it's outside the project): code, and ran where it counts more than none."""
        if not rel or line < 1 or count is None:
            return
        self.code.setdefault(rel, set()).add(line)
        if count > 0:
            self.ran.setdefault(rel, set()).add(line)

    def lines(self) -> Lines:
        """What's been read, each file's code and the lines of it that ran."""
        return {rel: {"code": sorted(code), "ran": sorted(self.ran.get(rel, set()) & code)} for rel, code in sorted(self.code.items()) if code}


def _int(s: object) -> int | None:
    try:
        return int(float(str(s)))
    except (TypeError, ValueError):
        return None


def lcov(path: str, root: str, into: Merged | None = None) -> Lines:
    """LCOV's tracefile (SF: a file, DA: a line and its count, end_of_record)."""
    m = into or Merged()
    rel = ""
    base = os.path.dirname(path)
    with open(path, encoding="utf-8", errors="replace") as fh:
        for row in fh:
            row = row.strip()
            if row.startswith("SF:"):
                rel = inside(row[3:], root, root if not os.path.isabs(row[3:]) else base)
            elif row.startswith("DA:") and rel:
                parts = row[3:].split(",")
                if len(parts) >= 2:
                    m.add(rel, _int(parts[0]) or 0, _int(parts[1]))
            elif row == "end_of_record":
                rel = ""
    return m.lines()


def _xml(path: str):
    return ET.parse(path).getroot()  # noqa: S314 — the project's own tests' report, written by its own tools just now


def cobertura(path: str, root: str, into: Merged | None = None) -> Lines:
    """Cobertura's XML: each class's file (from one of the report's sources), each line's hits."""
    m = into or Merged()
    top = _xml(path)
    sources = [s.text.strip() for s in top.iter("source") if s.text and s.text.strip()] or [root]
    for cls in top.iter("class"):
        name = cls.get("filename") or ""
        rel = ""
        for src in sources:
            base = src if os.path.isabs(src) else os.path.join(root, src)
            rel = inside(name, root, base)
            if rel and os.path.isfile(os.path.join(root, rel)):
                break
        for line in cls.iter("line"):
            m.add(rel, _int(line.get("number")) or 0, _int(line.get("hits")))
    return m.lines()


def clover(path: str, root: str, into: Merged | None = None) -> Lines:
    """Clover's XML (PHPUnit's --coverage-clover): each file's statements and conditions by line, with their counts (a
    method's own line is its signature: not counted, as a ``def`` isn't in Python)."""
    m = into or Merged()
    for f in _xml(path).iter("file"):
        rel = inside(f.get("path") or f.get("name") or "", root)
        for line in f.iter("line"):
            if line.get("type") != "method":
                m.add(rel, _int(line.get("num")) or 0, _int(line.get("count")))
    return m.lines()


def jacoco(path: str, root: str, into: Merged | None = None) -> Lines:
    """JaCoCo's XML: each package's source files by name, each line's instructions missed (mi) and covered (ci); the file
    found in the project by its package's folder and name (src/main/java/…, a module's own src/…)."""
    m = into or Merged()
    index: dict[str, list[str]] = {}
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for f in files:
            if f.endswith((".java", ".kt", ".kts", ".groovy", ".scala")):
                index.setdefault(f, []).append(os.path.relpath(os.path.join(dirpath, f), root).replace(os.sep, "/"))
    for pkg in _xml(path).iter("package"):
        folder = (pkg.get("name") or "").strip("/")
        for sf in pkg.iter("sourcefile"):
            name = sf.get("name") or ""
            want = f"{folder}/{name}" if folder else name
            rel = next((r for r in index.get(name, []) if r == want or r.endswith("/" + want)), "")
            rel = inside(rel, root) if rel else ""
            for line in sf.iter("line"):
                mi, ci = _int(line.get("mi")) or 0, _int(line.get("ci")) or 0
                if mi or ci:
                    m.add(rel, _int(line.get("nr")) or 0, ci)
    return m.lines()


def lines_json(path: str, root: str, into: Merged | None = None) -> Lines:
    """{file: [each line's count, null where it isn't code]} (Ruby's Coverage module's ``lines``, as callboard's hook
    writes it; several runs' files, each its own)."""
    m = into or Merged()
    with open(path, encoding="utf-8") as fh:
        got = json.load(fh)
    for name, counts in (got or {}).items():
        rel = inside(name, root)
        for n, count in enumerate(counts or [], 1):
            m.add(rel, n, count)
    return m.lines()


def llvm_json(path: str, root: str, into: Merged | None = None) -> Lines:
    """llvm-cov export's JSON (swift test --show-codecov-path): each file's segments ([line, col, count, has_count,
    is_region_entry, is_gap]) made lines as llvm-cov's own report makes them: a line is code where a region starts on it
    or the one it's inside has a count (unless it begins a region that was never compiled); it ran where the largest of
    those counts is more than none."""
    m = into or Merged()
    with open(path, encoding="utf-8") as fh:
        got = json.load(fh)
    for data in got.get("data") or []:
        for f in data.get("files") or []:
            rel = inside(f.get("filename") or "", root)
            if not rel:
                continue
            segs = [s for s in f.get("segments") or [] if len(s) >= 5]
            if not segs:
                continue
            wrapped = None
            i = 0
            last = segs[-1][0]
            for line in range(segs[0][0], last + 1):
                starts = []
                while i < len(segs) and segs[i][0] == line:
                    starts.append(segs[i])
                    i += 1
                entries = [s for s in starts if s[3] and s[4] and not (len(s) > 5 and s[5])]
                counts = [s[2] for s in entries]
                if wrapped is not None and wrapped[3] and not (len(wrapped) > 5 and wrapped[5]):
                    counts.append(wrapped[2])
                skipped = bool(starts) and not starts[0][3] and starts[0][4]   # (a line that begins a region never compiled: not code)
                if not skipped and (entries or (wrapped is not None and wrapped[3] and not (len(wrapped) > 5 and wrapped[5]))):
                    m.add(rel, line, max(counts) if counts else 0)
                if starts:
                    wrapped = starts[-1]
    return m.lines()


def xccov_json(path: str, root: str, into: Merged | None = None) -> Lines:
    """xcrun xccov view --archive --json's report of an .xcresult (Xcode's tests run with coverage): {file's absolute
    path: [{"line", "isExecutable", "executionCount"}, …]} — a line is code where it's executable, ran where it ran."""
    m = into or Merged()
    with open(path, encoding="utf-8") as fh:
        got = json.load(fh)
    for name, lines in (got or {}).items():
        rel = inside(name, root)
        for ln in lines or []:
            if isinstance(ln, dict) and ln.get("isExecutable"):
                m.add(rel, _int(ln.get("line")) or 0, _int(ln.get("executionCount")) or 0)
    return m.lines()


LUACOV_LINE = re.compile(r"^ *(\d+|\*+0) ")


def luacov(path: str, root: str, into: Merged | None = None) -> Lines:
    """LuaCov's report (luacov.report.out): each file between its rules of = signs, each line said with its count right
    to a width of the file's own (``****0`` not run), nothing but spaces before the line where it isn't code."""
    m = into or Merged()
    rel, n = "", 0
    with open(path, encoding="utf-8", errors="replace") as fh:
        rows = fh.read().split("\n")
    i = 0
    while i < len(rows):
        row = rows[i]
        if row.startswith("====") and i + 2 < len(rows) and rows[i + 2].startswith("===="):
            name = rows[i + 1].strip()
            rel = "" if name == "Summary" else inside(name, root)
            n, i = 0, i + 3
            continue
        if rel:
            n += 1
            got = LUACOV_LINE.match(row)
            if got:
                m.add(rel, n, 0 if got.group(1).startswith("*") else int(got.group(1)))
        i += 1
    return m.lines()


def tsv(text: str, root: str, into: Merged | None = None) -> Lines:
    """"file<TAB>line<TAB>count" lines (Devel::Cover's statements, as callboard reads its database: one line per statement,
    several on a line where it has several — the line ran where any did)."""
    m = into or Merged()
    by: dict[tuple[str, int], int] = {}
    for row in text.splitlines():
        parts = row.split("\t")
        if len(parts) != 3:
            continue
        rel, line, count = inside(parts[0], root), _int(parts[1]), _int(parts[2])
        if rel and line and count is not None:
            by[(rel, line)] = max(by.get((rel, line), 0), count)
    for (rel, line), count in by.items():
        m.add(rel, line, count)
    return m.lines()


READERS = {"lcov": lcov, "cobertura": cobertura, "clover": clover, "jacoco": jacoco, "lines_json": lines_json, "llvm_json": llvm_json,
           "luacov": luacov, "xccov_json": xccov_json}


def read(kind: str, paths: list[str], root: str) -> Lines:
    """Every report of that ``kind`` there (``paths``) read as one: a line ran where any of them ran it."""
    m = Merged()
    for p in paths:
        if os.path.isfile(p):
            READERS[kind](p, root, m)
    return m.lines()
