# Changes: change units

Used in step 5. The goal is an inventory of what the code now does differently, in behavior terms, written once so later stages never have to re-read the whole diff.

## Reading order

1. **`manifest.md`.** Components, changes, files, categories, and line counts. Note the size and which files carry most of the change.
2. **`migration` files.** Schema and data changes constrain everything else and are often regression candidates on their own.
3. **`config` files.** New settings, changed defaults, feature flags, dependency versions.
4. **`prod` files.** Start from entry points (controllers, handlers, jobs, UI components, public APIs) and move inward.
5. **`test` files**: skip them here; tests are inventoried separately.

For each production file, open the patch from `patches/` to see what changed, then read the **whole changed method or class in the worktree**. The patch shows lines; the worktree shows behavior. Follow calls into unchanged code only as far as needed to explain the behavior.

## Change units

A change unit (C1, C2, …) is one behavior or responsibility that changed. It is the unit that later gets linked to requirements.

- **One unit can span several files.** A new field added to a DTO, a mapper, a repository, and a UI form is one unit if it serves one behavior.
- **One file can hold several units.** A service class with a new validation rule and an unrelated logging change is two units.
- **Group by behavior, not by file or commit.** A unit should be something you can describe as "the system now ...".
- **Keep refactors separate.** A rename or extraction mixed into a behavior change is its own unit, so it does not hide inside a behavior unit. Record it as `refactor` only after checking it does not change behavior: a reordered condition, a changed default parameter, a swallowed exception, or a different null check is a behavior change.
- **Keep unrelated changes separate.** A drive-by fix, a changed default, or a dependency bump that serves no part of the story is its own unit, even when it sits in the same method as story code. Do not judge here whether the ticket mentions it; that happens when units are linked to requirements.

### What to record

```markdown
### C3 Order export includes archived orders
- Where: billing/src/main/java/com/acme/export/OrderExporter.java:88-131, billing/src/main/java/com/acme/repo/OrderRepository.java:42
- Now: the export query no longer filters on `archived = false`; archived orders are exported with status "ARCHIVED".
- Kind: behavior
- Shared/public: OrderRepository.findForExport (public) — callers: OrderExporter:90, ReportJob:57, AdminController:212
- Decides: archived orders are sorted last; no limit on the number exported.
```

- **Where.** `repo/path/File.ext:line` or a line range in the worktree, for every file the unit touches.
- **Now.** One or two sentences about what the code does after the change, stated as behavior a user or caller could observe. Not "changed method X", but "orders over 10 000 are now rejected with error E42".
- **Kind.** `behavior`, `refactor`, `config`, `migration`, `logging`, `dependency`, `test-support`.
- **Shared/public.** Whether the changed code is used outside the story's own path, and its callers (see below).
- **Decides.** Details the code fixes that a ticket could have left open: limits, defaults, ordering, rounding, time zones, error messages, empty and null handling, retries, timeouts.

## Finding callers

For every changed method, class, endpoint, message, or table that is shared or public, search the worktree for its users. Record each caller with `file:line`.

- **Java / Kotlin:** method and class names; Spring bean names; `@Value`/`@ConfigurationProperties` keys for config changes.
- **C#:** method and type names; interface implementations and DI registrations; `IOptions<...>` bindings and `appsettings` keys.
- **Python:** function names, module imports (`from x import y`, `import x`), string references in settings or registries.
- **Cross-cutting:** route strings, message or topic names, table and column names, feature-flag keys, serialized property names (JSON, XML). These are often matched by string, not by symbol.

If a search returns many callers, record the count and the callers that matter for behavior (those outside the story's path). If the code is reachable from another repo (a public API, a message, a shared table), say so.

## Deleted code

Treat removed code as a change unit like any other. Removed validation, removed branches, and removed endpoints are behavior changes even when the diff looks like a cleanup. Search for remaining callers of anything removed.
