#!/usr/bin/env python3
"""List the unit tests relevant to a story's changes.

Reads manifest.md from collect_changes.py and, for each component worktree,
lists:

- changed test files (added or modified by the story) and their test methods,
  each marked as added, changed, or untouched by the story, plus test methods
  the story removed;
- existing test files related to changed production files, by name
  (Foo -> FooTest, FooTests, FooIT, test_foo, foo_test) or by reference;
- changed production files for which no test was found.

Detects JUnit 4/5 and TestNG (Java, Kotlin), xUnit, NUnit and MSTest (C#),
and pytest / unittest (Python). For each test it reports the line, the kind,
an assertion count, and hints for weak-test patterns (no assertion, only mock
verification, only not-null checks, skipped). The hints come from pattern
matching: they say where to look, not what a test verifies.

Story marking uses `git blame` in the worktree: lines from commits whose
message mentions the story ID count as story lines, so it also works when
Gerrit cherry-picks or rebases changes on submit. Deletions, which blame
cannot see, are read from each story commit's diff and mapped onto the
current file. A method counts as changed only when a story line or deletion
falls inside it.

Usage:
  python scripts/find_tests.py --manifest .static-review/B-12345/manifest.md [--out tests.md]
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

LANG_BY_EXT = {".java": "java", ".kt": "java", ".cs": "cs", ".py": "py"}
SKIP_DIRS = {".git", "node_modules", "bin", "obj", "target", "build", "dist", "out",
             ".venv", "venv", "__pycache__", ".gradle", ".idea", ".vs", ".pytest_cache"}
TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs", "testing",
             "unittests", "integrationtests"}
TEST_DIR_SUFFIXES = (".tests", ".test", ".unittests", ".integrationtests", ".specs")
MAX_REFERENCE_HITS = 20

# ---------------------------------------------------------------- manifest


@dataclass
class ManifestFile:
    path: str
    category: str
    status: str


@dataclass
class Component:
    name: str
    worktree: Path | None = None
    files: list[ManifestFile] = field(default_factory=list)


def parse_manifest(path: Path) -> tuple[str, list[Component]]:
    story = ""
    components: list[Component] = []
    current: Component | None = None
    section = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# Change manifest: "):
            story = line[len("# Change manifest: "):].strip()
            continue
        if line.startswith("## "):
            current = None
            if line.startswith("## Component: "):
                current = Component(name=line[len("## Component: "):].strip())
                components.append(current)
            section = ""
            continue
        if current is None:
            continue
        if line.startswith("### "):
            section = line[4:].strip().lower()
            continue
        m = re.match(r"- Worktree: `([^`]+)`", line)
        if m:
            current.worktree = Path(m.group(1))
            continue
        if section == "files" and line.startswith("| `"):
            m = re.match(r"\|\s*`((?:[^`\\]|\\.)+)`\s*\|\s*(\w+)\s*\|\s*([A-Z])", line)
            if m:
                current.files.append(ManifestFile(m.group(1).replace("\\|", "|"),
                                                  m.group(2), m.group(3)))
    return story, components


# ---------------------------------------------------------------- test discovery


# Class-name conventions, matched case-sensitively so Submit.java, Latest.cs or
# Testimonial.java are not taken for FooIT, FooTest or TestFoo. Keep in sync
# with TEST_CLASS_NAME in collect_changes.py.
TEST_CLASS_NAME = re.compile(r"(Test|Tests|IT|Spec)$|^Test(?=[A-Z])")


def is_test_path(rel: str) -> bool:
    parts = rel.replace("\\", "/").split("/")
    dirs = [d.lower() for d in parts[:-1]]
    stem, ext = os.path.splitext(parts[-1])
    ext = ext.lower()
    if ext not in LANG_BY_EXT:
        return False
    if any(d in TEST_DIRS or d.endswith(TEST_DIR_SUFFIXES) for d in dirs):
        return True
    if ext == ".py":
        low = stem.lower()
        return low.startswith("test_") or low.endswith("_test")
    return bool(TEST_CLASS_NAME.search(stem))


def walk_tests(root: Path) -> list[str]:
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for f in filenames:
            rel = os.path.relpath(os.path.join(dirpath, f), root).replace(os.sep, "/")
            if is_test_path(rel):
                found.append(rel)
    return sorted(found)


def snake(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()


def name_candidates(stem: str) -> set[str]:
    s = snake(stem)
    return {c.lower() for c in (
        f"{stem}Test", f"{stem}Tests", f"{stem}IT", f"{stem}IntegrationTest",
        f"{stem}IntegrationTests", f"{stem}Spec", f"Test{stem}",
        f"test_{s}", f"{s}_test", f"test_{stem}",
    )}


# ---------------------------------------------------------------- test parsing

ASSERT_RE = re.compile(
    r"\b(assert\w*|Assert\.\w+|Assertions\.\w+|CollectionAssert\.\w+|StringAssert\.\w+|"
    r"expect\w*|Expect\w*|Should\w*|should\w*|Throws\w*|pytest\.raises|pytest\.warns|"
    r"verify\w*|Verify\w*|Received|DidNotReceive|ReceivedWithAnyArgs)\b")
MOCK_ASSERT_RE = re.compile(
    r"\b(verify\w*|Verify\w*|Received|DidNotReceive|ReceivedWithAnyArgs|"
    r"assert_called\w*|assert_not_called|assert_any_call|assert_has_calls)\b")
NOT_NULL_RE = re.compile(
    r"(NotNull|IsNotNull|NotBeNull|isNotNull|assertIsNotNone|is not None|NotEmpty|isNotEmpty|"
    r"NotBeEmpty|assertTrue\(\s*\w+\s*!=\s*null\s*\))")
STRING_RE = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'')


@dataclass
class TestCase:
    name: str
    line: int           # signature line
    kind: str
    asserts: int = 0
    flags: list[str] = field(default_factory=list)
    start: int = 0      # first annotation / decorator line
    end: int = 0        # last body line
    story: str = ""     # added / changed / changed (lines removed); "" if untouched


@dataclass
class TestFile:
    rel: str
    framework: str
    tests: list[TestCase]
    file_flags: list[str] = field(default_factory=list)


def assess_body(body: list[str], test: TestCase) -> None:
    assert_lines = []
    for line in body:
        code = line.split("//", 1)[0] if not line.lstrip().startswith("#") else ""
        if ASSERT_RE.search(code):
            assert_lines.append(code)
    test.asserts = len(assert_lines)
    if not assert_lines:
        if "expects-exception" not in test.flags:
            test.flags.append("no-assert")
        return
    if all(MOCK_ASSERT_RE.search(l) for l in assert_lines):
        test.flags.append("mock-verify-only")
    elif all(NOT_NULL_RE.search(l) for l in assert_lines):
        test.flags.append("not-null-only")
    if any(re.search(r"assertThrows\(\s*Exception\.class|raises\(\s*Exception\s*\)|"
                     r"Throws<Exception>|ThrowsAny<Exception>", l) for l in assert_lines):
        test.flags.append("any-exception")


def brace_body(lines: list[str], start: int, first: str | None = None) -> list[str]:
    """Lines of the member starting at lines[start].

    `first` replaces the first line, e.g. without the annotations in front of
    a one-line method, so braces in annotation arguments are not counted.
    """
    depth, opened, body = 0, False, []
    for i in range(start, min(len(lines), start + 400)):
        line = first if first is not None and i == start else lines[i]
        code = STRING_RE.sub('""', line.split("//", 1)[0])
        body.append(line)
        if not opened and "{" not in code and re.search(r"=\s*\S", code) and ")" in code:
            return body  # Kotlin / C# expression-bodied member
        depth += code.count("{") - code.count("}")
        opened = opened or "{" in code
        if opened and depth <= 0:
            return body
    return body


JAVA_ANNOTATION_RE = re.compile(r"@([\w.]+)(\s*\((?:[^()]|\([^()]*\))*\))?\s*")
JAVA_TEST_ANNOTATIONS = {"Test", "ParameterizedTest", "RepeatedTest", "TestFactory", "TestTemplate"}


def parse_java(text: str) -> TestFile | None:
    if "org.junit.jupiter" in text:
        fw = "JUnit 5"
    elif "org.junit" in text:
        fw = "JUnit 4"
    elif "org.testng" in text:
        fw = "TestNG"
    elif "kotlin.test" in text:
        fw = "kotlin.test"
    else:
        return None
    lines = text.splitlines()
    tests: list[TestCase] = []
    file_flags = []
    pending: TestCase | None = None
    pending_flags: list[str] = []
    class_seen = False
    ann_start = 0
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("@"):
            ann_start = ann_start or i + 1
        elif s and not pending:
            ann_start = 0
        # Annotations at the start of the line; a one-line method such as
        # `@Test void x() { ... }` keeps its declaration in `s` afterwards.
        while s.startswith("@"):
            a = JAVA_ANNOTATION_RE.match(s)
            if not a:
                break
            name = a.group(1).rsplit(".", 1)[-1]
            if name in JAVA_TEST_ANNOTATIONS:
                pending = TestCase(name="", line=i + 1, kind=name)
                if "expected" in (a.group(2) or ""):
                    pending_flags.append("expects-exception")
            elif name in ("Disabled", "Ignore"):
                if pending or class_seen:
                    pending_flags.append("skipped")
                else:
                    file_flags.append("class skipped")
            s = s[a.end():]
        if not s:
            continue
        if re.search(r"\b(class|object)\s+\w+", s) and not s.startswith("@"):
            class_seen = True
        if pending and not s.startswith("@"):
            nm = re.search(r"fun\s+`([^`]+)`\s*\(", s) or re.search(r"(\w+)\s*\(", s)
            if nm:
                body = brace_body(lines, i, first=s)
                pending.name = nm.group(1)
                pending.line = i + 1
                pending.start = ann_start or i + 1
                pending.end = i + len(body)
                pending.flags = pending_flags
                assess_body(body, pending)
                tests.append(pending)
                pending, pending_flags, ann_start = None, [], 0
    return TestFile("", fw, tests, file_flags)


CS_ATTR_RE = re.compile(r"(?:\[|,)\s*(\w+)(\s*\((?:[^()]|\([^()]*\))*\))?")
# Leading [Attr, Attr(...)] groups; strings may contain brackets.
CS_ATTR_GROUPS_RE = re.compile(r'(?:\[(?:[^\[\]"]|"(?:\\.|[^"\\])*")*\]\s*)+')


def parse_cs(text: str) -> TestFile | None:
    if re.search(r"\busing\s+Xunit\b", text):
        fw = "xUnit"
    elif "NUnit.Framework" in text:
        fw = "NUnit"
    elif "Microsoft.VisualStudio.TestTools.UnitTesting" in text:
        fw = "MSTest"
    else:
        return None
    test_attrs = {"Fact", "Theory", "Test", "TestCase", "TestCaseSource", "TestMethod",
                  "DataTestMethod", "SkippableFact", "SkippableTheory"}
    case_attrs = {"InlineData", "TestCase", "DataRow"}
    lines = text.splitlines()
    tests: list[TestCase] = []
    file_flags: list[str] = []
    attrs: list[tuple[str, str]] = []
    attr_start = 0
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("["):
            if not attrs:
                attr_start = i + 1
            # A one-line test such as `[Fact] public void X() { ... }` keeps
            # its declaration in `s` after the attributes.
            groups = CS_ATTR_GROUPS_RE.match(s)
            head = groups.group(0) if groups else s
            if s[len(head):].lstrip().startswith("["):
                head = s  # e.g. [TestCase(new[] {1})]: not split, as before
            attrs += [(n, a or "") for n, a in CS_ATTR_RE.findall(head)]
            s = s[len(head):].strip()
            if not s:
                continue
        if not attrs:
            continue
        names = {n for n, _ in attrs}
        if re.search(r"\bclass\s+\w+", s):
            if names & {"Ignore"}:
                file_flags.append("class skipped")
            attrs = []
            continue
        if not s or s.startswith("//"):
            continue
        if names & test_attrs:
            nm = re.search(r"(\w+)\s*(?:<[^>]*>)?\s*\(", s)
            if nm:
                cases = sum(1 for n, _ in attrs if n in case_attrs)
                kind = next(n for n, _ in attrs if n in test_attrs)
                if cases:
                    kind += f" ({cases} cases)"
                flags = []
                if "Ignore" in names or "Explicit" in names or any(
                        "Skip" in a for n, a in attrs if n in test_attrs):
                    flags.append("skipped")
                if "ExpectedException" in names:
                    flags.append("expects-exception")
                body = brace_body(lines, i, first=s)
                test = TestCase(name=nm.group(1), line=i + 1, kind=kind, flags=flags,
                                start=attr_start, end=i + len(body))
                assess_body(body, test)
                tests.append(test)
        attrs = []
    return TestFile("", fw, tests, file_flags)


def parse_py(text: str) -> TestFile | None:
    lines = text.splitlines()
    tests: list[TestCase] = []
    unittest_style = bool(re.search(r"class\s+\w+\(.*TestCase\)", text))
    fw = "unittest" if unittest_style and "pytest" not in text else "pytest"
    class_name, class_indent, class_is_test = "", -1, False
    decorators: list[str] = []
    deco_start = 0
    for i, line in enumerate(lines):
        s = line.strip()
        indent = len(line) - len(line.lstrip())
        if s and class_name and indent <= class_indent and not s.startswith(("#", "@", ")")):
            class_name, class_indent, class_is_test = "", -1, False
        if s.startswith("@"):
            if not decorators:
                deco_start = i + 1
            decorators.append(s)
            continue
        cm = re.match(r"class\s+(\w+)\s*(\(.*\))?\s*:", s)
        if cm:
            class_name, class_indent = cm.group(1), indent
            class_is_test = cm.group(1).startswith("Test") or "TestCase" in (cm.group(2) or "")
            if any("skip" in d for d in decorators):
                class_name += " [skipped]"
            decorators = []
            continue
        fm = re.match(r"(?:async\s+)?def\s+(test\w*)\s*\(", s)
        if fm and (not class_name or class_is_test):
            name = f"{class_name.split(' ')[0]}::{fm.group(1)}" if class_name else fm.group(1)
            kind = "parametrized" if any("parametrize" in d for d in decorators) else "test"
            flags = []
            if any(re.search(r"\b(skip|skipif|xfail)\b", d) for d in decorators) or "[skipped]" in class_name:
                flags.append("skipped")
            # `def test_x(): assert f() == 1` has its body on the same line.
            inline = re.search(r"\)\s*(?:->\s*[^:]+)?:\s*([^#\s].*)$", s)
            body = [inline.group(1)] if inline else []
            for nxt in lines[i + 1:]:
                if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= indent:
                    break
                body.append(nxt)
            while body and not body[-1].strip():
                body.pop()
            test = TestCase(name=name, line=i + 1, kind=kind, flags=flags,
                            start=deco_start if decorators else i + 1,
                            end=i + 1 + len(body) - (1 if inline else 0))
            assess_body(body, test)
            tests.append(test)
        if s and not s.startswith("#"):
            decorators = []
    return TestFile("", fw, tests) if tests else None


PARSERS = {"java": parse_java, "cs": parse_cs, "py": parse_py}


def parse_test_file(root: Path, rel: str) -> TestFile | None:
    lang = LANG_BY_EXT.get(os.path.splitext(rel)[1].lower())
    if not lang:
        return None
    try:
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    result = PARSERS[lang](text)
    if result:
        result.rel = rel
    return result


# ---------------------------------------------------------------- story lines

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
REMOVED_TEST_MARKER = re.compile(
    r"^\s*(@(Test|ParameterizedTest|RepeatedTest|TestFactory|TestTemplate)\b|"
    r"\[\s*(Fact|Theory|Test|TestCase|TestMethod|DataTestMethod)\b)")


def git(cwd: Path, *args: str) -> str | None:
    proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True,
                          text=True, encoding="utf-8", errors="replace")
    return proc.stdout if proc.returncode == 0 else None


def story_commits(root: Path, story: str) -> list[tuple[str, str]]:
    """(sha, first parent) of commits in the worktree's history that mention the story.

    Matching by message, not by Gerrit revision, keeps this right when Gerrit
    cherry-picks or rebases changes on submit.
    """
    out = git(root, "log", "HEAD", "-i", "-F", f"--grep={story}", "--format=%H%x1f%P%x1f%B%x1e")
    if not out:
        return []
    pattern = re.compile(r"(?<![\w-])" + re.escape(story) + r"(?![\w])", re.IGNORECASE)
    commits = []
    for record in out.split("\x1e"):
        record = record.strip("\n")
        if not record:
            continue
        sha, parents, body = record.split("\x1f", 2)
        if pattern.search(body) and parents.split():
            commits.append((sha, parents.split()[0]))
    return commits


def hunks(diff: str) -> list[tuple[int, int, int, int]]:
    result = []
    for line in diff.splitlines():
        m = HUNK_RE.match(line)
        if m:
            result.append((int(m.group(1)), int(m.group(2) or 1),
                           int(m.group(3)), int(m.group(4) or 1)))
    return result


def translate(line: int, diff_hunks: list[tuple[int, int, int, int]]) -> int:
    """Map a line number through a -U0 diff from old to new."""
    delta = 0
    for old_start, old_len, new_start, new_len in diff_hunks:
        first_old = old_start if old_len else old_start + 1
        if line < first_old:
            break
        if old_len and line < old_start + old_len:
            return new_start if new_len else new_start + 1
        old_end = old_start + old_len if old_len else old_start + 1
        new_end = new_start + new_len if new_len else new_start + 1
        delta = new_end - old_end
    return line + delta


@dataclass
class StoryLines:
    touched: set[int] = field(default_factory=set)   # current lines the story added or changed
    removed_at: set[tuple[int, int]] = field(default_factory=set)  # (line before, line after) each story deletion
    removed_tests: list[str] = field(default_factory=list)


def story_lines(root: Path, rel: str, commits: list[tuple[str, str]]) -> StoryLines | None:
    shas = {sha for sha, _ in commits}
    blame = git(root, "blame", "--porcelain", "HEAD", "--", rel)
    if blame is None:
        return None
    result = StoryLines()
    for line in blame.splitlines():
        m = re.match(r"^([0-9a-f]{40}) \d+ (\d+)", line)
        if m and m.group(1) in shas:
            result.touched.add(int(m.group(2)))

    removed_lines: list[str] = []
    for sha, parent in commits:
        diff = git(root, "diff", "-U0", "--no-color", parent, sha, "--", rel)
        if not diff:
            continue
        to_head = None
        for old_start, old_len, new_start, new_len in hunks(diff):
            if old_len and not new_len:  # pure deletion, invisible to blame
                if to_head is None:
                    to_head = hunks(git(root, "diff", "-U0", "--no-color", sha, "HEAD", "--", rel) or "")
                at = translate(new_start + 1, to_head)
                result.removed_at.add((at - 1, at))
        removed_lines += [l[1:] for l in diff.splitlines()
                          if l.startswith("-") and not l.startswith("---")]

    marker_seen = False
    for text in removed_lines:
        s = text.strip()
        py = re.match(r"(?:async\s+)?def\s+(test\w*)\s*\(", s)
        if py:
            result.removed_tests.append(py.group(1))
            continue
        if REMOVED_TEST_MARKER.match(s):
            marker_seen = True
            continue
        if marker_seen and s and not s.startswith(("@", "[")):
            nm = re.search(r"fun\s+`([^`]+)`\s*\(", s) or re.search(r"(\w+)\s*(?:<[^>]*>)?\s*\(", s)
            if nm:
                result.removed_tests.append(nm.group(1))
            marker_seen = False
    return result


def mark_story(tf: TestFile, lines: StoryLines) -> None:
    for t in tf.tests:
        first, last = t.start or t.line, t.end or t.line
        span = set(range(first, last + 1))
        if t.line in lines.touched:
            t.story = "added"
        elif span & lines.touched:
            t.story = "changed"
        # A deletion counts only when it sits inside the method, not between methods.
        if any(first <= before and after <= last for before, after in lines.removed_at):
            t.story = (t.story or "changed") + " (lines removed)"
    current = {t.name.split("::")[-1] for t in tf.tests}
    lines.removed_tests = sorted({n for n in lines.removed_tests if n not in current})


# ---------------------------------------------------------------- report


class Numberer:
    def __init__(self) -> None:
        self.n = 0

    def next(self) -> str:
        self.n += 1
        return f"T{self.n}"


def render_file(component: str, tf: TestFile, header: str, ids: Numberer,
                story: StoryLines | None = None, story_known: bool = False) -> list[str]:
    out = [f"#### `{component}/{tf.rel}` — {header}, {tf.framework}"]
    if tf.file_flags:
        out.append(f"File flags: {', '.join(tf.file_flags)}")
    if story_known:
        if story is None:
            out.append("Story changes per test: could not determine (git blame failed).")
        else:
            touched = sum(1 for t in tf.tests if t.story)
            out.append(f"Story changes: {touched} of {len(tf.tests)} test(s) added or changed.")
            if story.removed_tests:
                out.append("Tests removed by the story: "
                           + ", ".join(f"`{n}`" for n in story.removed_tests))
    if not tf.tests:
        out += ["No test methods detected.", ""]
        return out
    if story_known:
        out += ["", "| ID | Line | Test | Story | Kind | Asserts | Hints |",
                "|---|---|---|---|---|---|---|"]
        for t in tf.tests:
            out.append(f"| {ids.next()} | {t.line} | `{t.name}` | {t.story or '—'} | {t.kind} "
                       f"| {t.asserts} | {', '.join(t.flags)} |")
    else:
        out += ["", "| ID | Line | Test | Kind | Asserts | Hints |", "|---|---|---|---|---|---|"]
        for t in tf.tests:
            out.append(f"| {ids.next()} | {t.line} | `{t.name}` | {t.kind} | {t.asserts} "
                       f"| {', '.join(t.flags)} |")
    out.append("")
    return out


def review_component(comp: Component, story: str, ids: Numberer) -> tuple[list[str], dict]:
    lines = [f"## Component: {comp.name}", ""]
    stats = {"changed": 0, "related": 0, "tests": 0, "untested": 0}
    root = comp.worktree
    if not root or not root.exists():
        lines += ["No worktree; skipped.", ""]
        return lines, stats
    lines += [f"Worktree: `{root}`", ""]

    changed_tests = [f for f in comp.files if f.category == "test" and f.status != "D"]
    changed_paths = {f.path for f in comp.files}
    prod = [f for f in comp.files if f.category == "prod" and f.status != "D"
            and os.path.splitext(f.path)[1].lower() in LANG_BY_EXT]

    all_tests = walk_tests(root)
    by_stem: dict[str, list[str]] = {}
    for rel in all_tests:
        by_stem.setdefault(os.path.splitext(os.path.basename(rel))[0].lower(), []).append(rel)
    contents: dict[str, str] = {}

    def content(rel: str) -> str:
        if rel not in contents:
            try:
                contents[rel] = (root / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                contents[rel] = ""
        return contents[rel]

    commits = story_commits(root, story) if story else []
    if changed_tests and not commits:
        lines += ["No story commits found in the worktree history; "
                  "per-test story changes not marked.", ""]

    lines += ["### Changed test files", ""]
    any_changed = False
    for f in changed_tests:
        tf = parse_test_file(root, f.path)
        if not tf:
            continue
        any_changed = True
        stats["changed"] += 1
        stats["tests"] += len(tf.tests)
        status = {"A": "added", "M": "modified", "R": "renamed"}.get(f.status, f.status)
        marks = story_lines(root, f.path, commits) if commits else None
        if marks:
            mark_story(tf, marks)
        lines += render_file(comp.name, tf, status, ids, marks, story_known=bool(commits))
    if not any_changed:
        lines += ["None.", ""]

    related: dict[str, list[str]] = {}
    untested: list[str] = []
    for f in prod:
        stem = os.path.splitext(os.path.basename(f.path))[0]
        hits = [rel for cand in name_candidates(stem) for rel in by_stem.get(cand, [])]
        how = {rel: f"named after `{stem}`" for rel in hits}
        lang = LANG_BY_EXT[os.path.splitext(f.path)[1].lower()]
        if lang == "py":
            ref = re.compile(rf"^\s*(from\s+[\w.]*\b{re.escape(stem)}\b|import\s+[\w.]*\b{re.escape(stem)}\b)",
                             re.MULTILINE)
        else:
            ref = re.compile(rf"\b{re.escape(stem)}\b")
        ref_hits = [rel for rel in all_tests if rel not in how and ref.search(content(rel))]
        for rel in ref_hits[:MAX_REFERENCE_HITS]:
            how[rel] = f"references `{stem}`"
        if len(ref_hits) > MAX_REFERENCE_HITS:
            how[f"(+{len(ref_hits) - MAX_REFERENCE_HITS} more referencing `{stem}`)"] = ""
        if not how:
            untested.append(f.path)
        for rel, why in how.items():
            if rel in changed_paths:
                continue  # already listed under changed test files
            related.setdefault(rel, [])
            if why:
                related[rel].append(why)

    lines += ["### Related existing tests (not changed by the story)", ""]
    shown = False
    for rel in sorted(related):
        if rel in changed_paths:
            continue
        if rel.startswith("(+"):
            lines += [f"- {rel}", ""]
            continue
        tf = parse_test_file(root, rel)
        if not tf:
            continue
        shown = True
        stats["related"] += 1
        stats["tests"] += len(tf.tests)
        lines += render_file(comp.name, tf, "; ".join(sorted(set(related[rel]))), ids)
    if not shown:
        lines += ["None found.", ""]

    stats["untested"] = len(untested)
    lines += ["### Changed production files with no test found", ""]
    lines += [f"- `{comp.name}/{p}`" for p in untested] or ["None."]
    lines.append("")
    return lines, stats


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--manifest", required=True, type=Path, help="manifest.md from collect_changes.py")
    ap.add_argument("--out", type=Path, help="write the inventory here instead of stdout")
    args = ap.parse_args()

    if not args.manifest.exists():
        print(f"manifest not found: {args.manifest}", file=sys.stderr)
        return 1
    story, components = parse_manifest(args.manifest)
    if not components:
        print("no components found in manifest", file=sys.stderr)
        return 1

    ids = Numberer()
    body: list[str] = []
    summary: list[str] = []
    for comp in components:
        lines, stats = review_component(comp, story, ids)
        body += lines
        summary.append(f"- {comp.name}: {stats['changed']} changed test file(s), "
                       f"{stats['related']} related existing file(s), {stats['tests']} test(s); "
                       f"{stats['untested']} changed production file(s) with no test found")

    out = [f"# Test inventory: {args.manifest}", "",
           "Hints are pattern matches: read every test before judging what it verifies.", "",
           *summary, "", *body]
    text = "\n".join(out)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"Wrote {args.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
