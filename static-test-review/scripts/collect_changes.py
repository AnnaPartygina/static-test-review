#!/usr/bin/env python3
"""Collect the merged commits for a story and write manifest.md.

Searches each component's remote branch with `git log --grep` for commits whose
message mentions the story ID, writes one patch per commit, creates a detached
worktree per component at the tip of that branch, and writes manifest.md listing
every changed file with its category (prod, test, config, migration) and line
counts. Generated files, lockfiles, and whitespace-only changes are filtered out
and listed separately.

The repositories are only fetched. Nothing is pulled, committed, pushed, or
checked out in a repo's own working tree; code is read through the worktrees.
Git access uses whatever credentials the repos already use (SSH keys etc.).

Usage:
  python scripts/collect_changes.py --story B-12345 \
      --components "billing,web-ui" --config config.yaml \
      --out .static-review/B-12345/

Exit codes: 0 done, 1 manifest written but a requested component failed
(see its error in manifest.md), 2 component(s) missing from config.
"""

from __future__ import annotations

import argparse
import datetime
import fnmatch
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------- config


def _strip_comment(line: str) -> str:
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1].isspace()):
            return line[:i]
    return line


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def parse_simple_yaml(text: str) -> dict:
    """Parse nested mappings of scalars: the only YAML config.yaml needs."""
    root: dict = {}
    stack: list[tuple[int, dict]] = [(-1, root)]
    for raw in text.splitlines():
        line = _strip_comment(raw).rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        key, sep, value = line.strip().partition(":")
        if not sep:
            raise ValueError(f"unsupported line in config: {raw!r}")
        while stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1]
        key = _unquote(key)
        if value.strip() == "":
            child: dict = {}
            parent[key] = child
            stack.append((indent, child))
        else:
            parent[key] = _unquote(value)
    return root


def load_config(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore

        return yaml.safe_load(text) or {}
    except ImportError:
        return parse_simple_yaml(text)


# ---------------------------------------------------------------- file classes

LOCKFILES = {
    "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml",
    "poetry.lock", "pipfile.lock", "uv.lock", "gemfile.lock", "cargo.lock",
    "composer.lock", "packages.lock.json", "gradle.lockfile", "go.sum",
}

GENERATED_PATTERNS = [
    "*.min.js", "*.min.css", "*.js.map", "*.css.map",
    "*.designer.cs", "*.g.cs", "*.g.i.cs", "*.generated.*", "*.assemblyinfo.cs",
    "*_pb2.py", "*_pb2_grpc.py", "*.pb.go", "*.pb.cs",
    "*/generated/*", "*/generated-sources/*", "*/__generated__/*",
    "*/obj/*", "*/bin/debug/*", "*/bin/release/*",
    "*/node_modules/*", "*/dist/*",
]

TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs", "testing",
             "unittests", "integrationtests", "testdata", "test-data"}
TEST_NAME_PATTERNS = [
    "test_*.py", "*_test.py", "conftest.py",
    "*.spec.ts", "*.spec.js", "*.test.ts", "*.test.js", "*.spec.tsx", "*.test.tsx",
]
# Class-name conventions for these extensions, matched case-sensitively so
# Submit.java, Latest.cs or Testimonial.java are not taken for FooIT, FooTest
# or TestFoo. Keep in sync with TEST_CLASS_NAME in find_tests.py.
TEST_CLASS_EXTS = {".java", ".kt", ".cs"}
TEST_CLASS_NAME = re.compile(r"(Test|Tests|IT|Spec)$|^Test(?=[A-Z])")
TEST_DIR_SUFFIXES = (".tests", ".test", ".unittests", ".integrationtests", ".specs")

MIGRATION_DIRS = {"migrations", "migration", "migrate", "flyway", "liquibase",
                  "changelog", "changelogs", "alembic", "dbup"}
# Also holds JSON/GraphQL schemas and validators, so only .sql there is a migration.
SQL_ONLY_MIGRATION_DIRS = {"schema"}
FLYWAY_NAME = re.compile(r"^[vru]\d[\w.]*__.+\.sql$", re.IGNORECASE)

CONFIG_EXTS = {".yml", ".yaml", ".json", ".properties", ".ini", ".toml", ".cfg",
               ".conf", ".config", ".env", ".xml", ".csproj", ".props",
               ".targets", ".sln", ".gradle", ".kts"}
CONFIG_NAMES = {"dockerfile", "jenkinsfile", "makefile", "pom.xml",
                "requirements.txt", "setup.py", "setup.cfg", "pyproject.toml",
                "web.config", "app.config", "nuget.config", "directory.build.props",
                "global.json", ".editorconfig", ".gitignore"}
# .xml/.json under source trees are often code or data, not config.
SOURCE_XML_HINTS = ("/src/main/java/", "/src/main/kotlin/")


def excluded_reason(path: str) -> str | None:
    low = "/" + path.lower().replace("\\", "/")
    name = low.rsplit("/", 1)[-1]
    if name in LOCKFILES:
        return "lockfile"
    if any(fnmatch.fnmatch(low, p) or fnmatch.fnmatch(name, p) for p in GENERATED_PATTERNS):
        return "generated"
    return None


def categorize(path: str) -> str:
    original_name = path.replace("\\", "/").rsplit("/", 1)[-1]
    low = path.lower().replace("\\", "/")
    parts = low.split("/")
    name = parts[-1]
    dirs = parts[:-1]
    ext = os.path.splitext(name)[1]

    if (any(d in TEST_DIRS or d.endswith(TEST_DIR_SUFFIXES) for d in dirs)
            or any(fnmatch.fnmatchcase(name, p) for p in TEST_NAME_PATTERNS)
            or (ext in TEST_CLASS_EXTS
                and TEST_CLASS_NAME.search(os.path.splitext(original_name)[0]))):
        return "test"
    if (FLYWAY_NAME.match(name)
            or (any(d in MIGRATION_DIRS for d in dirs)
                and ext in {".sql", ".xml", ".yaml", ".yml", ".json", ".py", ".cs"})
            or (any(d in SQL_ONLY_MIGRATION_DIRS for d in dirs) and ext == ".sql")):
        return "migration"
    if name in CONFIG_NAMES or name.startswith(".env"):
        return "config"
    # application.yml, appsettings.Development.json, bootstrap.properties; not
    # Application.java or bootstrap.ts.
    if name.startswith(("appsettings", "application", "bootstrap")) and ext in CONFIG_EXTS:
        return "config"
    if ext in CONFIG_EXTS and not any(h in "/" + low for h in SOURCE_XML_HINTS):
        return "config"
    if any(d in {".github", ".gitlab", "helm", "charts", "k8s", "deploy", "deployment"} for d in dirs):
        return "config"
    return "prod"


# ---------------------------------------------------------------- git helpers


class GitError(RuntimeError):
    pass


def git(repo: Path, *args: str, check: bool = True) -> str:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                          text=True, encoding="utf-8", errors="replace")
    if check and proc.returncode != 0:
        raise GitError(f"git {' '.join(args)}: {proc.stderr.strip()}")
    return proc.stdout


def default_branch(repo: Path, remote: str) -> str:
    out = git(repo, "symbolic-ref", "--quiet", f"refs/remotes/{remote}/HEAD", check=False).strip()
    prefix = f"refs/remotes/{remote}/"
    if out.startswith(prefix):
        return out[len(prefix):]  # keeps names like release/2.0 whole
    for candidate in ("main", "master", "develop"):
        if git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/{remote}/{candidate}",
               check=False).strip():
            return candidate
    raise GitError(f"cannot determine default branch of {remote}; set 'branch' in config")


def fetch_branch(repo: Path, remote: str, branch: str) -> str:
    """Fetch one branch from the remote and return its tip commit."""
    git(repo, "fetch", "--quiet", remote, f"+refs/heads/{branch}:refs/remotes/{remote}/{branch}")
    return git(repo, "rev-parse", f"refs/remotes/{remote}/{branch}").strip()


def resolve_branch(repo: Path, remote: str, cfg: dict) -> str:
    if cfg.get("branch"):
        return cfg["branch"]
    git(repo, "fetch", "--quiet", remote)
    return default_branch(repo, remote)


# ---------------------------------------------------------------- commits


@dataclass
class Change:
    key: str            # short sha
    branch: str
    subject: str
    author: str
    revision: str
    parent: str
    when: str
    merge_commit: bool = False
    reverts: str = ""   # sha this commit reverts, or "?" if only the subject says so


@dataclass
class FileEntry:
    path: str
    old_path: str
    status: str
    category: str
    added: int | None = 0   # None for binary
    deleted: int | None = 0
    changes: list[str] = field(default_factory=list)


def story_pattern(story: str) -> re.Pattern:
    # Whole-ID match, so B-123 does not pick up B-1234 or B-123-2, but does
    # match branch names like feature/B-123-export.
    return re.compile(r"(?<![\w-])" + re.escape(story) + r"(?!\w|-\d)", re.IGNORECASE)


REVERT_OF = re.compile(r"This reverts commit ([0-9a-f]{7,40})")


def find_commits(repo: Path, remote: str, branch: str, story: str) -> list[Change]:
    out = git(repo, "log", f"refs/remotes/{remote}/{branch}", "-i", "-F", f"--grep={story}",
              "--format=%H%x1f%P%x1f%an%x1f%cI%x1f%s%x1f%B%x1e")
    pattern = story_pattern(story)
    changes = []
    for record in out.split("\x1e"):
        record = record.strip("\n")
        if not record:
            continue
        sha, parents, author, date, subject, body = record.split("\x1f", 5)
        if not pattern.search(body):
            continue
        parent_list = parents.split()
        revert = REVERT_OF.search(body)
        changes.append(Change(
            key=sha[:10], branch=branch, subject=subject, author=author, revision=sha,
            parent=parent_list[0] if parent_list else "", when=date[:16],
            merge_commit=len(parent_list) > 1,
            reverts=revert.group(1)[:10] if revert else ("?" if subject.startswith("Revert ") else ""),
        ))
    changes.reverse()  # oldest first
    return changes


def drop_merges(changes: list[Change]) -> tuple[list[Change], list[Change]]:
    """Split off merge commits when regular story commits exist.

    A merge's first-parent diff repeats its branch's story commits, and a
    "Merge main into feature/<story>" commit brings in everything main got in
    the meantime. Merges are kept only when nothing else matched (e.g. the ID
    is only in the merge message).
    """
    regular = [c for c in changes if not c.merge_commit]
    if not regular:
        return changes, []
    return regular, [c for c in changes if c.merge_commit]


# ---------------------------------------------------------------- diffs


def _parse_numstat(out: str) -> dict[str, tuple[int | None, int | None]]:
    stats: dict[str, tuple[int | None, int | None]] = {}
    tokens = out.split("\0")
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if not tok.strip():
            i += 1
            continue
        added, deleted, path = tok.split("\t", 2)
        if path == "":  # rename: old and new paths follow
            path = tokens[i + 2]
            i += 3
        else:
            i += 1
        a = None if added == "-" else int(added)
        d = None if deleted == "-" else int(deleted)
        stats[path] = (a, d)
    return stats


def _parse_name_status(out: str) -> list[tuple[str, str, str]]:
    entries = []
    tokens = out.split("\0")
    i = 0
    while i < len(tokens):
        status = tokens[i]
        if not status:
            i += 1
            continue
        if status[0] in "RC":
            entries.append((status[0], tokens[i + 1], tokens[i + 2]))
            i += 3
        else:
            entries.append((status[0], tokens[i + 1], tokens[i + 1]))
            i += 2
    return entries


def _empty_tree(repo: Path) -> str:
    """Diff base for a root commit."""
    proc = subprocess.run(["git", "-C", str(repo), "hash-object", "-t", "tree", "--stdin"],
                          input="", capture_output=True, text=True)
    return proc.stdout.strip() or "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def diff_change(repo: Path, change: Change):
    """Return (kept FileEntry list, filtered [(path, reason)]) for one commit."""
    base = change.parent or _empty_tree(repo)
    names = _parse_name_status(git(repo, "diff", "--no-color", "-M", "--name-status", "-z",
                                   base, change.revision))
    stats = _parse_numstat(git(repo, "diff", "--no-color", "-M", "--numstat", "-z",
                               base, change.revision))
    ws_stats = _parse_numstat(git(repo, "diff", "--no-color", "-M", "-w", "--numstat", "-z",
                                  base, change.revision))
    kept, filtered = [], []
    for status, old, new in names:
        reason = excluded_reason(new)
        added, deleted = stats.get(new, (0, 0))
        # 0/0 lines with status M is a file-mode change (e.g. chmod +x): kept.
        if reason is None and status == "M" and added is not None and (added, deleted) != (0, 0):
            if ws_stats.get(new, (0, 0)) == (0, 0):
                reason = "whitespace only"
        if reason:
            filtered.append((new, reason))
            continue
        kept.append(FileEntry(path=new, old_path=old, status=status, category=categorize(new),
                              added=added, deleted=deleted, changes=[change.key]))
    return kept, filtered


def write_patch(repo: Path, change: Change, files: list[FileEntry], dest: Path) -> bool:
    """Write the patch for the kept files; False when there is nothing to write."""
    if not files:
        return False
    base = change.parent or _empty_tree(repo)
    paths = sorted({p for f in files for p in (f.path, f.old_path)})
    patch = git(repo, "diff", "--no-color", "-M", base, change.revision, "--",
                *[f":(literal){p}" for p in paths])
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(patch, encoding="utf-8")
    return True


def _add_counts(into: FileEntry, other: FileEntry) -> None:
    if into.added is None or other.added is None:
        into.added = into.deleted = None
    else:
        into.added += other.added
        into.deleted += other.deleted


def merge_entry(files: dict[str, FileEntry], entry: FileEntry) -> None:
    if entry.status == "R" and entry.old_path in files:
        # An earlier commit touched the file under its old name: carry that
        # history over so the old path is not listed as if it still existed.
        prev = files.pop(entry.old_path)
        _add_counts(entry, prev)
        if prev.status == "A":
            entry.status, entry.old_path = "A", entry.path
        elif prev.status == "R":
            entry.old_path = prev.old_path
        entry.changes = prev.changes + [c for c in entry.changes if c not in prev.changes]
    current = files.get(entry.path)
    if current is None:
        files[entry.path] = entry
        return
    _add_counts(current, entry)
    if entry.status == "D":
        current.status = "D"
    elif current.status not in ("A", "R"):
        current.status = entry.status
    current.changes.extend(c for c in entry.changes if c not in current.changes)


# ---------------------------------------------------------------- worktree


def create_worktree(repo: Path, path: Path, sha: str) -> None:
    if path.exists():
        git(repo, "worktree", "remove", "--force", str(path), check=False)
    git(repo, "worktree", "prune")
    path.parent.mkdir(parents=True, exist_ok=True)
    git(repo, "worktree", "add", "--detach", "--force", str(path), sha)


# ---------------------------------------------------------------- manifest


def md_escape(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def fmt_count(n: int | None) -> str:
    return "bin" if n is None else str(n)


@dataclass
class ComponentResult:
    name: str
    repo: Path
    branch: str = ""
    worktree: Path | None = None
    tip: str = ""
    commits: list[Change] = field(default_factory=list)
    files: dict[str, FileEntry] = field(default_factory=dict)
    filtered: list[tuple[str, str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    has_patches: bool = False
    error: str = ""


def write_manifest(out: Path, story: str, requested: list[str],
                   results: list[ComponentResult]) -> Path:
    lines = [f"# Change manifest: {story}", ""]
    lines.append(f"- Generated: {datetime.datetime.now().isoformat(timespec='minutes')}")
    lines.append("- Source: git log --grep on remote branches")
    lines.append(f"- Components requested: {', '.join(requested)}")
    lines.append("")

    lines += ["## Mismatches", ""]
    mismatches = False
    for r in results:
        if r.error:
            lines.append(f"- **{r.name}**: error: {r.error}")
            mismatches = True
        elif not r.commits:
            lines.append(f"- **{r.name}**: listed in the story, no commits found on {r.branch}")
            mismatches = True
    if not mismatches:
        lines.append("None.")
    lines.append("")

    for r in results:
        lines += [f"## Component: {r.name}", ""]
        lines.append(f"- Repo: `{r.repo}`")
        if r.branch:
            lines.append(f"- Branch: {r.branch}")
        if r.worktree:
            lines.append(f"- Worktree: `{r.worktree}` (detached at {r.branch} tip {r.tip[:10]})")
        else:
            lines.append("- Worktree: none")
        if r.has_patches:
            lines.append(f"- Patches: `{out / 'patches' / r.name}/`")
        for note in r.notes:
            lines.append(f"- Note: {note}")
        lines.append("")
        if r.error or not r.commits:
            continue

        lines += ["### Commits", "", "| Commit | Date | Author | Subject |",
                  "|---|---|---|---|"]
        for c in r.commits:
            lines.append(f"| {c.key} | {c.when} | {md_escape(c.author)} | {md_escape(c.subject)} |")
        lines.append("")

        order = {"migration": 0, "config": 1, "prod": 2, "test": 3}
        entries = sorted(r.files.values(), key=lambda f: (order[f.category], f.path))
        totals = {cat: sum(1 for f in entries if f.category == cat) for cat in order}
        lines += ["### Files", "",
                  "Totals: " + ", ".join(f"{cat} {n}" for cat, n in totals.items()), "",
                  "| File | Category | Status | + | - | Commits |", "|---|---|---|---|---|---|"]
        for f in entries:
            status = f.status if f.status != "R" else f"R (from `{md_escape(f.old_path)}`)"
            lines.append(f"| `{md_escape(f.path)}` | {f.category} | {status} | {fmt_count(f.added)} "
                         f"| {fmt_count(f.deleted)} | {', '.join(f.changes)} |")
        lines.append("")

        if r.filtered:
            lines += ["### Filtered out", "", "| File | Reason | Commits |", "|---|---|---|"]
            seen: dict[tuple[str, str], list[str]] = {}
            for path, reason, key in r.filtered:
                seen.setdefault((path, reason), []).append(key)
            for (path, reason), keys in sorted(seen.items()):
                lines.append(f"| `{md_escape(path)}` | {reason} | {', '.join(keys)} |")
            lines.append("")

    manifest = out / "manifest.md"
    manifest.write_text("\n".join(lines), encoding="utf-8")
    return manifest


# ---------------------------------------------------------------- main


def resolve_component(name: str, components: dict) -> str | None:
    if name in components:
        return name
    for key in components:
        if key.lower() == name.lower():
            return key
    return None


def component_config(name: str, cfg: dict | None, defaults: dict) -> dict:
    """A component's settings with the top-level `defaults` filled in.

    `defaults.repos` is the folder holding the repos: a component without its
    own `path` is looked up as <repos>/<component name>.
    """
    merged = {k: v for k, v in defaults.items() if k != "repos"}
    merged.update(cfg or {})
    if not merged.get("path") and defaults.get("repos"):
        merged["path"] = os.path.join(str(defaults["repos"]), name)
    return merged


def repo_of(cfg: dict) -> Path:
    return Path(os.path.expanduser(str(cfg.get("path", "")))).resolve()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--story", required=True, help="story ID, e.g. B-12345")
    ap.add_argument("--components", required=True, help="comma-separated component names")
    ap.add_argument("--config", required=True, type=Path, help="path to config.yaml")
    ap.add_argument("--out", required=True, type=Path, help="working folder for this story")
    args = ap.parse_args()

    config = load_config(args.config)
    defaults: dict = config.get("defaults") or {}
    components: dict = {name: component_config(name, cfg, defaults)
                        for name, cfg in (config.get("components") or {}).items()}
    requested = [c.strip() for c in args.components.split(",") if c.strip()]

    resolved, missing = [], []
    for name in requested:
        key = resolve_component(name, components)
        (resolved.append(key) if key else missing.append(name))
    if missing:
        print("Components not in config: " + ", ".join(missing), file=sys.stderr)
        print("Add them under 'components:' (with a 'path' unless the repo is "
              "<defaults.repos>/<name>), then rerun.", file=sys.stderr)
        return 2

    out = args.out.expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)

    results: list[ComponentResult] = []
    for name in resolved:
        cfg = components[name]
        repo = repo_of(cfg)
        remote = cfg.get("remote") or "origin"
        result = ComponentResult(name=name, repo=repo)
        results.append(result)
        if not cfg.get("path") or not (repo / ".git").exists():
            result.error = f"repo path not found or not a git repo: {repo}"
            continue
        try:
            result.branch = resolve_branch(repo, remote, cfg)
            result.tip = fetch_branch(repo, remote, result.branch)
            result.commits, skipped = drop_merges(
                find_commits(repo, remote, result.branch, args.story))
            if skipped:
                result.notes.append(
                    "skipped merge commit(s) " + ", ".join(c.key for c in skipped)
                    + "; their changes come from the story commits listed (or from other work)")
            if not result.commits:
                continue

            for change in result.commits:
                if change.merge_commit:
                    result.notes.append(f"{change.key} is a merge commit; diffed against its first parent")
                if change.reverts:
                    target = "an earlier commit" if change.reverts == "?" else change.reverts
                    result.notes.append(
                        f"{change.key} reverts {target}; its lines are counted with the "
                        "other commits, so check the worktree for the final state")
                kept, filtered = diff_change(repo, change)
                if write_patch(repo, change, kept, out / "patches" / name / f"{change.key}.patch"):
                    result.has_patches = True
                for entry in kept:
                    merge_entry(result.files, entry)
                result.filtered += [(p, reason, change.key) for p, reason in filtered]

            result.worktree = out / "worktrees" / name
            create_worktree(repo, result.worktree, result.tip)
        except GitError as e:
            result.error = str(e)

    manifest = write_manifest(out, args.story, requested, results)

    print(f"Wrote {manifest}")
    for r in results:
        if r.error:
            print(f"  {r.name}: ERROR {r.error}")
        else:
            print(f"  {r.name}: {len(r.commits)} commit(s), {len(r.files)} file(s)"
                  + (f", worktree {r.worktree}" if r.worktree else ""))
    return 1 if any(r.error for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
