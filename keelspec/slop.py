"""Slop signals: duplication, hidden failures and hollow tests, read from a change's diff.

FEAT-slop-signals. Agent-written changes fail in recognisable ways: copy-paste instead
of reuse, error handling that hides a failure, and tests that reach coverage without
checking anything. This module counts those in a diff, deterministically and with no
model, and applies the same rules to every change whoever wrote it. Nothing here tries
to guess whether a person or a model wrote the code.

Six signals:

- ``duplicate_blocks``: a run of at least ``min_lines`` normalised lines the change
  adds that already exists elsewhere in the repository, or that the change adds twice.
  Blank lines, comments, imports and bare punctuation are not counted, so a licence
  header or an import list is not "duplication".
- ``error_masking``: a catch-all handler the change adds whose body only passes, logs,
  continues or returns a default (Python ``except:`` / ``except Exception`` /
  ``contextlib.suppress(Exception)``; an empty or log-only ``catch`` in JavaScript and
  TypeScript, and ``.catch(() => {})``; an empty or log-only ``catch`` in Swift).
- ``stubs``: ``raise NotImplementedError``, a "not implemented" throw, a ``TODO`` or
  ``FIXME`` marker, and a Python function whose body is only ``pass`` or ``...``
  (abstract methods and overloads excepted).
- ``tests_deleted``: a test function the change removes and does not add back under
  the same name.
- ``assertions_weakened``: in a test file that existed before, assertions removed and
  not replaced by assertions at least as strong.
- ``hollow_tests``: a new test whose only assertions check existence (``is not None``,
  bare truthiness, ``toBeDefined``) or that asserts nothing at all.

Each signal is a count, with the file and line of every hit. The record keeps counts,
signal names and ``file:line`` locations, never code (I-8).

The same pass records two measures for the trends in ``keelspec runs``: moved lines
(lines removed in one place and added in another, the mark of refactoring) and
churned lines (lines the change rewrites that a commit made within 14 days of the base
commit had added, read with ``git blame``).
"""
from __future__ import annotations

import dataclasses
import pathlib
import re
import subprocess
from typing import Any

SIGNALS = ("duplicate_blocks", "error_masking", "stubs", "tests_deleted",
           "assertions_weakened", "hollow_tests")
ACTIONS = ("warn", "block", "waived")
MIN_LINES = 6
CHURN_DAYS = 14
MAX_FINDINGS = 200          # per record; the counts are always complete
MAX_CORPUS_FILES = 5000     # files read when looking for existing duplicates
MAX_FILE_BYTES = 1_000_000

SOURCE_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".java", ".kt", ".go",
              ".rb", ".cs", ".php", ".rs", ".swift", ".scala", ".c", ".h", ".cc", ".cpp",
              ".hpp"}
JS_EXT = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
SWIFT_EXT = {".swift"}
SKIP_DIRS = {"node_modules", "dist", "build", "vendor", ".venv", "venv", "__pycache__",
             ".git", ".keelspec", "site-packages"}


# ── the diff ─────────────────────────────────────────────────────────────────
@dataclasses.dataclass
class FileDiff:
    old_path: str | None             # None for a new file
    new_path: str | None             # None for a deleted file
    added: list[tuple[int, str]] = dataclasses.field(default_factory=list)    # post-image
    removed: list[tuple[int, str]] = dataclasses.field(default_factory=list)  # pre-image

    @property
    def path(self) -> str:
        return self.new_path or self.old_path or ""


HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def _unquote(p: str) -> str:
    p = p.strip()
    if p.startswith('"') and p.endswith('"'):
        p = p[1:-1].encode("latin-1", "backslashreplace").decode("unicode_escape")
    return p


def parse_diff(text: str) -> list[FileDiff]:
    """A ``git diff -U0`` as one entry per file. Binary files carry no lines."""
    files: list[FileDiff] = []
    cur: FileDiff | None = None
    old_no = new_no = 0
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if line.startswith("diff --git "):
            cur = FileDiff(None, None)
            files.append(cur)
            continue
        if cur is None:
            continue
        if line.startswith("--- "):
            p = _unquote(line[4:])
            cur.old_path = None if p == "/dev/null" else p[2:] if p.startswith("a/") else p
            continue
        if line.startswith("+++ "):
            p = _unquote(line[4:])
            cur.new_path = None if p == "/dev/null" else p[2:] if p.startswith("b/") else p
            continue
        m = HUNK.match(line)
        if m:
            old_no, new_no = int(m.group(1)), int(m.group(3))
            continue
        if line.startswith("+"):
            cur.added.append((new_no, line[1:]))
            new_no += 1
        elif line.startswith("-"):
            cur.removed.append((old_no, line[1:]))
            old_no += 1
        elif line.startswith(" "):
            old_no += 1
            new_no += 1
    return [f for f in files if f.old_path or f.new_path]


def _git(cwd, *args: str, env: dict | None = None) -> str | None:
    try:
        proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, env=env,
                              timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.decode("utf-8", errors="replace").strip()


def _tree(cwd) -> str | None:
    """The working directory's tree, untracked files included: the same reading the
    evidence lens binds to."""
    from .gate_evidence import tree_hash
    return tree_hash(cwd)


def base_commit(cwd, base: str | None = None) -> str | None:
    """The commit the change is measured from: ``HEAD`` (the line's worktree, whose
    change is uncommitted), or the merge base of ``base`` and ``HEAD``."""
    if base is None:
        return _git(cwd, "rev-parse", "HEAD")
    return _git(cwd, "merge-base", base, "HEAD")


def change_diff(cwd, base: str | None = None, *, committed: bool = False) -> tuple[str | None, str | None, str]:
    """``(base sha, compared tree or commit, diff text)``. ``committed`` compares with
    ``HEAD`` instead of the working tree (CI, where the pull request is committed)."""
    sha = base_commit(cwd, base)
    if not sha:
        return None, None, ""
    target = _git(cwd, "rev-parse", "HEAD") if committed else _tree(cwd)
    if not target:
        return sha, None, ""
    text = _git(cwd, "diff", "--no-color", "--no-ext-diff", "--no-renames", "-U0",
                sha, target) or ""
    return sha, target, text


def changed_lines(cwd, base: str | None = None, *, committed: bool = False) -> dict[str, set[int]] | None:
    """Post-image line numbers the change added or rewrote, per file. None when there
    is no git history to compare with."""
    sha, target, text = change_diff(cwd, base, committed=committed)
    if not sha or not target:
        return None
    out: dict[str, set[int]] = {}
    for f in parse_diff(text):
        if f.new_path and f.added:
            out.setdefault(f.new_path, set()).update(n for n, _ in f.added)
    return out


# ── reading code ─────────────────────────────────────────────────────────────
COMMENT = re.compile(r"^\s*(#|//|/\*|\*|<!--|--\s)")
IMPORT = re.compile(r"^\s*(import\s|from\s+\S+\s+import\s|#include\s|using\s|package\s|"
                    r"require\(|const\s+\w+\s*=\s*require\(|export\s+\*\s+from\s)")


def _norm(line: str) -> str:
    return " ".join(line.strip().split())


def _meaningful(line: str) -> bool:
    n = _norm(line)
    if len(n) < 4 or not re.search(r"[A-Za-z0-9]", n):
        return False
    if COMMENT.match(line) or IMPORT.match(line):
        return False
    return n not in {"pass", "else:", "try:", "finally:", "return", "break", "continue",
                     "} else {", "});", "})", "};", "end", "return;", "default:"}


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" \t"))


def _ext(path: str) -> str:
    return pathlib.PurePosixPath(path).suffix.lower()


def is_test_file(path: str) -> bool:
    p = pathlib.PurePosixPath(path)
    name = p.name.lower()
    if any(part in {"tests", "test", "__tests__", "spec"} for part in p.parts[:-1]):
        return _ext(path) in SOURCE_EXT
    # Deno names its tests ``*_test.ts``; XCTest and Swift Testing files ``*Tests.swift``.
    return bool(re.match(r"(test_.*\.py|.*_test\.py|.*_test\.go|.*\.(test|spec)\.[cm]?[jt]sx?|"
                         r".*_test\.[cm]?[jt]sx?|.*tests?\.(java|kt|cs|swift))$", name))


def _read(root: pathlib.Path, rel: str) -> list[str] | None:
    path = root / rel
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None


def _show(root, rev: str, rel: str) -> list[str] | None:
    text = _git(root, "show", f"{rev}:{rel}")
    return None if text is None else text.splitlines()


# ── tests ────────────────────────────────────────────────────────────────────
PY_TEST = re.compile(r"^\s*(?:async\s+)?def\s+(test\w*)\s*\(")
JS_TEST = re.compile(r"""^\s*(?:await\s+)?(?:Deno\.test|it|test|t\.step)(?:\.\w+)?\(\s*"""
                     r"""(['"`])(.+?)\1""")
# XCTest's ``func testX()``, and Swift Testing's ``@Test func x()`` on one line.
SWIFT_TEST = re.compile(r"^\s*(?:@MainActor\s+)?(?:override\s+)?func\s+(test\w*)\s*\(")
SWIFT_TESTING = re.compile(r"^\s*@Test\b.*?\bfunc\s+(\w+)\s*\(")
GO_TEST = re.compile(r"^\s*func\s+(Test\w+)\s*\(")
ASSERT = re.compile(r"(^\s*assert\b|\bself\.assert\w+\(|\bpytest\.raises\(|\.assert_\w+\(|"
                    r"\bexpect\(|\bassert\.\w+\(|\bassert\(|\bt\.(Error|Fatal)\w*\(|"
                    r"\b(require|assert)\.\w+\(t,|"
                    # Deno's std/assert (assertEquals, assertRejects, ...), XCTest, Swift Testing.
                    r"\bassert[A-Z]\w*\(|\bXCTAssert\w*\(|\bXCTFail\(|#expect\(|#require\()")
HELPER = re.compile(r"\b\w*(assert|expect|check|verify)\w*\(", re.IGNORECASE)
COMPARE = re.compile(r"(==|!=|<=|>=|<|>|\bnot\s+in\b|\bin\b)")
WEAK_PY = (re.compile(r"^\s*assert\s+(.+?)\s+is\s+not\s+None\s*(,.*)?$"),
           re.compile(r"\bself\.assert(IsNotNone|True)\(\s*[\w\.\[\]'\"]+\s*\)"))
WEAK_JS = re.compile(r"\.(toBeDefined|toBeTruthy)\(\)|\.not\.(toBeNull|toBeUndefined|toThrow)\(\)|"
                     r"\bassertExists\(|\bassert\(\s*[\w\.\[\]'\"]+\s*\)")
# Existence or bare truthiness in XCTest and Swift Testing.
WEAK_SWIFT = re.compile(r"\bXCTAssertNotNil\(|\bXCTAssertNoThrow\(|"
                        r"\bXCTAssertTrue\(\s*[\w\.\[\]]+\s*\)|"
                        r"#expect\(\s*[\w\.\[\]]+\s*\)|#expect\(.+?\s*!=\s*nil\s*\)\s*$")


def _test_name(line: str, ext: str) -> str | None:
    patterns = ((PY_TEST, GO_TEST) if ext in {".py", ".go"}
                else (SWIFT_TESTING, SWIFT_TEST) if ext in SWIFT_EXT else (JS_TEST,))
    for pattern in patterns:
        m = pattern.match(line)
        if m:
            return m.group(m.lastindex or 1)
    return None


def _weak(line: str) -> bool:
    if WEAK_JS.search(line) or WEAK_SWIFT.search(line) or any(p.search(line) for p in WEAK_PY):
        return True
    m = re.match(r"^\s*assert\s+(.+?)\s*(,.*)?$", line)
    if m:
        expr = m.group(1)
        # Bare truthiness of a name, attribute or subscript; a call is a predicate.
        return not COMPARE.search(expr) and "(" not in expr and " is " not in f" {expr} "
    return False


def _body(lines: list[str], start: int, ext: str, col: int = 0) -> list[str]:
    """The lines of the block opened at 1-based ``start``: by indentation for Python,
    by braces otherwise, counted from column ``col`` of the first line."""
    i = start - 1
    if i < 0 or i >= len(lines):
        return []
    head = lines[i]
    if ext == ".py":
        if not head.rstrip().endswith(":"):
            # A one-line body (`except Exception: pass`) or a signature over lines.
            after = head.split(":", 1)[1] if ":" in head else ""
            if after.strip() and not head.rstrip().endswith(("(", ",")):
                return [after]
            j = i
            while j < len(lines) - 1 and not lines[j].rstrip().endswith(":"):
                j += 1
            i = j
        base = _indent(lines[start - 1])
        out = []
        for line in lines[i + 1:]:
            if not line.strip():
                continue
            if _indent(line) <= base:
                break
            out.append(line)
        return out
    depth, out, opened = 0, [], False
    for k, line in enumerate(lines[i:]):
        code = re.sub(r"(['\"`]).*?\1", "", line[col:] if k == 0 else line)
        depth += code.count("{") - code.count("}")
        opened = opened or "{" in code
        out.append(line)
        if opened and depth <= 0:
            break
    return out[1:-1] if len(out) > 1 else []


# ── the signals ──────────────────────────────────────────────────────────────
@dataclasses.dataclass
class Hit:
    signal: str
    file: str
    line: int


QUIET = re.compile(r"^\s*(pass|\.\.\.|continue|return(\s+(None|False|0|''|\"\"|"
                   r"\[\]|\{\}|\(\)|\[:\]|null|nil|undefined))?;?|(\w+\.)*(log|logger|logging|"
                   r"console|warnings)\.\w+\(.*|print\(.*|\w*log\w*\(.*)\s*$", re.IGNORECASE)
PY_CATCHALL = re.compile(r"^\s*except\s*(:|\(?\s*(Exception|BaseException)\b)")
PY_SUPPRESS = re.compile(r"^\s*with\s.*\bsuppress\(\s*(Exception|BaseException)\s*\)")
JS_CATCH = re.compile(r"\bcatch\s*(\([^)]*\))?\s*\{")
# Swift's catch-alls: ``catch {`` and ``catch let error {``. A pattern (``catch is X``,
# ``catch X.y``) handles one failure on purpose, like Python's ``except ValueError``.
SWIFT_CATCH = re.compile(r"\bcatch(\s+let\s+\w+)?\s*\{")
JS_PROMISE = re.compile(r"\.catch\(\s*(\(\s*\w*\s*\)|\w+)\s*=>\s*(\{\s*\}|null|undefined|"
                        r"void 0|\[\]|\{\s*\}|console\.\w+\([^)]*\))\s*\)")
STUB = re.compile(r"^\s*raise\s+NotImplementedError\b|^\s*throw\s+new\s+\w*Error\(\s*['\"`]"
                  r"[^'\"`]*not\s+implemented", re.IGNORECASE)
MARKER = re.compile(r"(?:^|\s)(?:#|//|/\*|\*)\s*(TODO|FIXME)\b")
PY_DEF = re.compile(r"^\s*(?:async\s+)?def\s+\w+\s*\(")


def _masking(f: FileDiff, post: list[str]) -> list[Hit]:
    ext, hits = _ext(f.path), []
    for n, line in f.added:
        if ext == ".py":
            if PY_SUPPRESS.search(line):
                hits.append(Hit("error_masking", f.path, n))
            elif PY_CATCHALL.match(line):
                body = _body(post, n, ext)
                if not any(re.search(r"\braise\b", b) for b in body) and \
                        all(QUIET.match(b) or COMMENT.match(b) for b in body):
                    hits.append(Hit("error_masking", f.path, n))
        elif ext in JS_EXT or ext in SWIFT_EXT:
            catch = (SWIFT_CATCH if ext in SWIFT_EXT else JS_CATCH).search(line)
            if ext in JS_EXT and JS_PROMISE.search(line):
                hits.append(Hit("error_masking", f.path, n))
            elif catch:
                tail = line[catch.end():]
                if re.match(r"\s*\}", tail):
                    hits.append(Hit("error_masking", f.path, n))
                    continue
                at = catch.start()
                body = [b for b in _body(post, n, ext, at) if b.strip()]
                if not any(re.search(r"\bthrow\b", b) for b in body) and \
                        all(QUIET.match(b) or COMMENT.match(b) for b in body):
                    hits.append(Hit("error_masking", f.path, n))
    return hits


def _enclosing_def(post: list[str], n: int) -> int | None:
    """The 1-based line of the Python ``def`` whose body holds line ``n``."""
    indent = _indent(post[n - 1])
    for k in range(n - 2, -1, -1):
        line = post[k]
        if line.strip() and _indent(line) < indent:
            return k + 1 if PY_DEF.match(line) else None
    return None


def _stubs(f: FileDiff, post: list[str]) -> list[Hit]:
    ext, hits = _ext(f.path), []
    defs: set[int] = set()
    for n, line in f.added:
        if STUB.search(line) or MARKER.search(line):
            hits.append(Hit("stubs", f.path, n))
        elif ext == ".py" and PY_DEF.match(line):
            defs.add(n)
        elif ext == ".py" and re.match(r"^\s*(pass|\.\.\.)\s*$", line) and n <= len(post):
            # A body emptied inside a function the change did not otherwise touch.
            owner = _enclosing_def(post, n)
            if owner:
                defs.add(owner)
    for n in sorted(defs):
        above = post[max(0, n - 4):n - 1]
        if any(re.search(r"@(abc\.)?abstractmethod|@(typing\.)?overload", a) for a in above):
            continue
        body = [b for b in _body(post, n, ext)
                if not re.match(r"^\s*(\"\"\"|\'\'\')", b) and not COMMENT.match(b)]
        if body and all(re.match(r"^\s*(pass|\.\.\.)\s*$", b) for b in body):
            hits.append(Hit("stubs", f.path, n))
    return hits


def _assertions(lines) -> list[str]:
    return [_norm(text) for _, text in lines if ASSERT.search(text)]


def _tests(f: FileDiff, post: list[str] | None, added_names: set[str]) -> list[Hit]:
    if not is_test_file(f.path):
        return []
    ext, hits = _ext(f.path), []
    for n, line in f.removed:
        name = _test_name(line, ext)
        if name and name not in added_names:
            hits.append(Hit("tests_deleted", f.old_path or f.path, n))
    if f.old_path and f.new_path:
        removed = _assertions(f.removed)
        added = _assertions(f.added)
        gone = [a for a in removed if a not in added]
        strong_new = [a for a in added if a not in removed and not _weak(a)]
        for _ in range(max(0, len(gone) - len(strong_new))):
            first = next((n for n, t in f.removed if ASSERT.search(t)), 1)
            hits.append(Hit("assertions_weakened", f.path, first))
    if post is not None:
        removed_names = {_test_name(t, ext) for _, t in f.removed} - {None}
        for n, line in f.added:
            name = _test_name(line, ext)
            if not name or name in removed_names:
                continue
            body = _body(post, n, ext)
            checks = [b for b in body if ASSERT.search(b)]
            helpers = [b for b in body if HELPER.search(b) and not ASSERT.search(b)]
            if checks and not all(_weak(c) for c in checks):
                continue
            if not checks and helpers:
                continue                 # a helper does the checking; its strength is unknown
            hits.append(Hit("hollow_tests", f.path, n))
    return hits


def _windows(lines: list[tuple[int, str]], size: int) -> list[tuple[int, tuple[str, ...]]]:
    """(first line number, normalised window) over the meaningful lines of a run."""
    kept = [(n, _norm(t)) for n, t in lines if _meaningful(t)]
    return [(kept[i][0], tuple(t for _, t in kept[i:i + size]))
            for i in range(0, len(kept) - size + 1)]


def _runs(added: list[tuple[int, str]]) -> list[list[tuple[int, str]]]:
    runs: list[list[tuple[int, str]]] = []
    for n, t in added:
        if runs and runs[-1][-1][0] == n - 1:
            runs[-1].append((n, t))
        else:
            runs.append([(n, t)])
    return runs


def _corpus(root: pathlib.Path, exts: set[str], skip: dict[str, set[int]],
            size: int) -> set[tuple[str, ...]]:
    """Windows of every source file with one of ``exts``, outside the lines the change
    added."""
    listed = _git(root, "ls-files", "-co", "--exclude-standard") or ""
    seen: set[tuple[str, ...]] = set()
    count = 0
    for rel in listed.splitlines():
        if _ext(rel) not in exts or any(p in SKIP_DIRS for p in pathlib.PurePosixPath(rel).parts):
            continue
        count += 1
        if count > MAX_CORPUS_FILES:
            break
        lines = _read(root, rel)
        if lines is None:
            continue
        mine = skip.get(rel, set())
        numbered = [(i + 1, t) for i, t in enumerate(lines) if (i + 1) not in mine]
        # A window may not span the change's own lines, or it would match itself.
        segment: list[tuple[int, str]] = []
        for n, t in numbered:
            if segment and segment[-1][0] != n - 1:
                seen.update(w for _, w in _windows(segment, size))
                segment = []
            segment.append((n, t))
        seen.update(w for _, w in _windows(segment, size))
    return seen


def _duplicates(files: list[FileDiff], root: pathlib.Path, size: int) -> list[Hit]:
    sources = [f for f in files if f.new_path and f.added and _ext(f.new_path) in SOURCE_EXT
               and not any(p in SKIP_DIRS for p in pathlib.PurePosixPath(f.new_path).parts)]
    if not sources:
        return []
    skip = {f.new_path: {n for n, _ in f.added} for f in sources if f.new_path}
    existing = _corpus(root, {_ext(f.path) for f in sources}, skip, size)
    hits: list[Hit] = []
    added_before: set[tuple[str, ...]] = set()
    for f in sorted(sources, key=lambda f: f.path):
        for run in _runs(f.added):
            in_block = False
            for first, window in _windows(run, size):
                dup = window in existing or window in added_before
                if dup and not in_block:
                    hits.append(Hit("duplicate_blocks", f.path, first))
                in_block = dup
            added_before.update(w for _, w in _windows(run, size))
    return hits


def _moved(files: list[FileDiff]) -> int:
    removed: dict[str, int] = {}
    for f in files:
        for _, t in f.removed:
            if _meaningful(t):
                removed[_norm(t)] = removed.get(_norm(t), 0) + 1
    moved = 0
    for f in files:
        for _, t in f.added:
            key = _norm(t)
            if _meaningful(t) and removed.get(key):
                removed[key] -= 1
                moved += 1
    return moved


def _churned(root, base: str, files: list[FileDiff]) -> int | None:
    """Removed lines that a commit within ``CHURN_DAYS`` of the base commit added."""
    stamp = _git(root, "show", "-s", "--format=%ct", base)
    if not stamp or not stamp.isdigit():
        return None
    since = int(stamp) - CHURN_DAYS * 86400
    total = 0
    for f in files:
        if not f.old_path or not f.removed:
            continue
        numbers = [n for n, _ in f.removed]
        ranges, start = [], numbers[0]
        for a, b in zip(numbers, [*numbers[1:], None], strict=True):
            if b != a + 1:
                ranges.append((start, a))
                start = b
        for lo, hi in ranges[:200]:
            out = _git(root, "blame", "--porcelain", "-L", f"{lo},{hi}", base, "--",
                       f.old_path)
            if out is None:
                continue
            times: dict[str, int] = {}
            sha = ""
            for line in out.splitlines():
                m = re.match(r"^([0-9a-f]{40}) \d+ \d+", line)
                if m:
                    sha = m.group(1)
                elif line.startswith("committer-time "):
                    times[sha] = int(line.split()[1])
                elif line.startswith("\t") and times.get(sha, 0) >= since:
                    total += 1
    return total


# ── the record ───────────────────────────────────────────────────────────────
def analyse(root: str | pathlib.Path, base: str | None = None, *, committed: bool = False,
            min_lines: int = MIN_LINES) -> dict:
    """Every signal for the change in ``root``, plus the trend measures. Raises
    ``ValueError`` when there is no git history to compare with."""
    root = pathlib.Path(root)
    sha, target, text = change_diff(root, base, committed=committed)
    if not sha or not target:
        raise ValueError("no git history to compare the change with")
    files = parse_diff(text)
    added_names = {name for f in files for _, t in f.added
                   if (name := _test_name(t, _ext(f.path)))}
    hits: list[Hit] = []
    for f in files:
        post = None
        if f.new_path:
            post = _show(root, target, f.new_path) if committed else _read(root, f.new_path)
        if post is not None:
            hits += _masking(f, post) + _stubs(f, post)
        hits += _tests(f, post, added_names)
    hits += _duplicates(files, root, max(2, int(min_lines)))
    counts = dict.fromkeys(SIGNALS, 0)
    for h in hits:
        counts[h.signal] += 1
    hits.sort(key=lambda h: (SIGNALS.index(h.signal), h.file, h.line))
    added = sum(len(f.added) for f in files)
    removed = sum(len(f.removed) for f in files)
    return {
        "schema": "keelspec-slop/1",
        "base": sha,
        ("commit" if committed else "tree"): target,
        "counts": counts,
        "findings": [dataclasses.asdict(h) for h in hits[:MAX_FINDINGS]],
        "findings_omitted": max(0, len(hits) - MAX_FINDINGS),
        "stats": {"files": len(files), "added_lines": added, "removed_lines": removed,
                  "moved_lines": _moved(files), "churned_lines": _churned(root, sha, files)},
    }


def judge(analysis: dict, slop_config: Any = None, tier: Any = None) -> dict:
    """Apply the project's limits and the tier's ``block`` and ``ignore``. Every signal
    warns unless the tier blocks it; a waived signal neither warns nor blocks."""
    limits = dict(getattr(slop_config, "limits", None) or {})
    tier_slop = getattr(tier, "slop", None)
    block = set(getattr(tier_slop, "block", None) or [])
    ignore = dict(getattr(tier_slop, "ignore", None) or {})
    signals = {}
    for name in SIGNALS:
        count = int(analysis["counts"].get(name, 0))
        limit = limits.get(name, 0)
        limit = limit if isinstance(limit, int) and not isinstance(limit, bool) else 0
        entry: dict[str, Any] = {"count": count, "limit": limit, "over": count > limit}
        if name in ignore:
            entry["action"] = "waived"
            entry["reason"] = str(ignore[name])
        else:
            entry["action"] = "block" if name in block else "warn"
        signals[name] = entry
    out = {k: v for k, v in analysis.items() if k != "counts"}
    out["signals"] = signals
    out["blocked"] = [n for n, e in signals.items() if e["action"] == "block" and e["over"]]
    out["warned"] = [n for n, e in signals.items() if e["action"] == "warn" and e["over"]]
    return out


def config_problems(delivery: Any) -> list[tuple[str, str, str]]:
    """``(code, message, field)`` for ``delivery.slop`` and every tier's ``slop`` and
    ``mutation_waived`` (PAC-095), and the highest tier's missing mutation evidence
    (PAC-096, a warning in this release)."""
    if delivery is None:
        return []
    out: list[tuple[str, str, str]] = []
    cfg = getattr(delivery, "slop", None)
    if cfg is not None:
        m = cfg.min_lines
        if isinstance(m, bool) or not isinstance(m, int) or m < 2:
            out.append(("PAC-095", f"delivery.slop.min_lines is {m!r}; give a whole number "
                        "of lines, 2 or more", "delivery.slop.min_lines"))
        for name, limit in (cfg.limits or {}).items():
            if name not in SIGNALS:
                out.append(("PAC-095", f"delivery.slop.limits names an unknown signal "
                            f"'{name}'; use one of: {', '.join(SIGNALS)}",
                            "delivery.slop.limits"))
            elif isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
                out.append(("PAC-095", f"delivery.slop.limits {name}: {limit!r}; give a "
                            "whole number, 0 or more", "delivery.slop.limits"))
    for tier in delivery.tiers:
        where = f"delivery.tiers[{tier.name}]"
        ts = tier.slop
        if ts is not None:
            for name in ts.block or []:
                if name not in SIGNALS:
                    out.append(("PAC-095", f"risk tier '{tier.name}' blocks an unknown "
                                f"signal '{name}'; use one of: {', '.join(SIGNALS)}",
                                f"{where}.slop.block"))
            for name, reason in (ts.ignore or {}).items():
                if name not in SIGNALS:
                    out.append(("PAC-095", f"risk tier '{tier.name}' waives an unknown "
                                f"signal '{name}'; use one of: {', '.join(SIGNALS)}",
                                f"{where}.slop.ignore"))
                elif not isinstance(reason, str) or not reason.strip():
                    out.append(("PAC-095", f"risk tier '{tier.name}' waives signal "
                                f"'{name}' with no reason; every waiver needs one",
                                f"{where}.slop.ignore"))
        if tier.mutation_waived is not None and not str(tier.mutation_waived).strip():
            out.append(("PAC-095", f"risk tier '{tier.name}' waives mutation evidence with "
                        "no reason; every waiver needs one", f"{where}.mutation_waived"))
    top = highest_tier(delivery)
    if top is not None and not mutation_sources(delivery, top) and \
            not (top.mutation_waived or "").strip():
        out.append(("PAC-096", f"the highest risk tier '{top.name}' requires no mutation "
                    "evidence. Declare a source with kind: mutation in delivery.evidence and "
                    "list it in require_evidence, or set mutation_waived to the reason. This "
                    "is a warning in this release and an error in the next",
                    f"delivery.tiers[{top.name}].require_evidence"))
    return out


def highest_tier(delivery: Any) -> Any:
    tiers = list(getattr(delivery, "tiers", None) or [])
    return max(tiers, key=lambda t: t.min_score) if tiers else None


def mutation_sources(delivery: Any, tier: Any) -> list[Any]:
    by_id = {s.id: s for s in getattr(delivery, "evidence", None) or []}
    return [by_id[i] for i in getattr(tier, "require_evidence", None) or []
            if i in by_id and by_id[i].kind == "mutation"]


def mutation_default(delivery: Any, tier: Any) -> dict | None:
    """The run-record entry for the highest tier's default mutation evidence when the
    tier does not require it: ``waived`` with the team's reason, or ``missing``, which
    does not block in this release."""
    top = highest_tier(delivery)
    if tier is None or top is None or tier.name != top.name or mutation_sources(delivery, tier):
        return None
    reason = (tier.mutation_waived or "").strip()
    if reason:
        return {"id": "mutation", "kind": "mutation", "result": "waived", "reason": reason}
    return {"id": "mutation", "kind": "mutation", "result": "missing",
            "reason": "the highest risk tier requires mutation evidence by default and none "
                      "is declared (PAC-096); not blocking in this release"}


# ── the line ─────────────────────────────────────────────────────────────────
class LineSlop:
    """The ``slop-signals`` Verify lens for one run. It warns unless the tier blocks
    a signal; a blocked signal over its limit is refuted so the builder can repair it.
    ``workdir`` is a callable because an external builder's worktree exists only once
    it has started."""

    def __init__(self, slop_config: Any, tier: Any, workdir):
        self.config = slop_config
        self.tier = tier
        self.workdir = workdir
        self.record: dict | None = None

    def _blocking(self) -> list[str]:
        ts = getattr(self.tier, "slop", None)
        return list(getattr(ts, "block", None) or [])

    def lens(self) -> dict:
        cwd = self.workdir() if self.workdir is not None else None
        if cwd is None:
            self.record = {"schema": "keelspec-slop/1", "error": "no worktree to read"}
            refuted = bool(self._blocking())
            return {"lens": "slop-signals", "refuted": refuted,
                    "severity": "major" if refuted else "none",
                    "reason": "slop signals: nowhere to read the change (use --isolate, an "
                              "external builder, or --write)"}
        try:
            analysis = analyse(cwd, min_lines=getattr(self.config, "min_lines", MIN_LINES)
                               if self.config is not None else MIN_LINES)
        except ValueError as exc:
            self.record = {"schema": "keelspec-slop/1", "error": str(exc)}
            refuted = bool(self._blocking())
            return {"lens": "slop-signals", "refuted": refuted,
                    "severity": "major" if refuted else "none",
                    "reason": f"slop signals could not be read: {exc}"}
        self.record = judge(analysis, self.config, self.tier)
        summary = summary_text(self.record)
        if not self.record["blocked"]:
            return {"lens": "slop-signals", "refuted": False, "severity": "none",
                    "reason": f"slop signals (warn only): {summary}"}
        detail = [f"{h['signal']} at {h['file']}:{h['line']}"
                  for h in self.record["findings"] if h["signal"] in self.record["blocked"]]
        return {"lens": "slop-signals", "refuted": True, "severity": "major",
                "reason": "slop signals over their limit in this tier: "
                          + ", ".join(self.record["blocked"]) + f" ({summary})",
                "failing_case": "\n".join(detail[:50])}


def summary_text(record: dict) -> str:
    sig = record.get("signals") or {}
    parts = [f"{n} {e['count']}" + (f" ({e['action']})" if e["over"] else "")
             for n, e in sig.items()]
    return ", ".join(parts) or "none"
