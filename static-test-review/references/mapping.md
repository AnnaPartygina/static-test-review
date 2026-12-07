# Mapping: linking ticket, code, and tests

Used in steps 7 and 8. Links requirements (R), change units (C), and tests (T), and turns every gap between them into a finding with evidence and confidence.

## IDs

| Prefix | What |
|---|---|
| R | Requirement |
| Q | Open question |
| C | Change unit |
| T | Test |
| D | Difference between ticket and code |
| U | Unmentioned change |
| RC | Regression candidate: something outside the story the change could affect |

IDs are never reused or renumbered. A dropped finding keeps its ID and is marked dropped with the reason.

## Requirement → change units

For each requirement, find the change units that implement it, then compare what the code does with what the requirement says. Exactly one outcome applies:

| Outcome | Meaning | Record as |
|---|---|---|
| **match** | The code does what the requirement says, no more and no less in any way QA would notice | one-line link |
| **narrower** | The code covers fewer cases than the wording suggests: fewer roles, statuses, entry points, formats, or a smaller range | finding D |
| **broader** | The code does more than the wording suggests: applies to more cases, also changes related behavior | finding D |
| **different** | The code does something other than the wording suggests: a different rule, order, message, or result | finding D |
| **decides open** | The ticket leaves a detail open and the code fixes it: a limit, a default, rounding, sorting, error behavior, an empty state | finding D |
| **not visible** | No implementation found in the changed code or the code it reaches | finding D |

"Match" is the expected outcome for most requirements. Do not spend effort proving it: a one-line link with evidence is enough.

```markdown
R3 → C2 match — billing/src/main/java/com/acme/invoice/InvoiceLinkPolicy.java:31 (high)
```

Before recording **not visible**, check: unchanged code that already does it; config or a feature flag; another component in the manifest; a component listed in the story with no changes. Use `low` confidence if any of these could not be checked.

## Difference findings

```markdown
### D2 Size limit is 5 MB, ticket says "large files" (decides open)
- Ticket: R5 (AC4) "Large files are rejected."
- Code: uploads over 5 242 880 bytes are rejected with HTTP 413 and message "File too large"; exactly 5 MB is accepted.
- Evidence: docs/src/Upload/UploadValidator.cs:22-30, docs/src/appsettings.json:14 (MaxUploadBytes)
- Confidence: high
- QA can test: upload 5 MB (accepted) and 5 MB + 1 byte (rejected with "File too large").
- Unit tests: T6 checks 6 MB rejected; the exact boundary is not tested.
```

Every difference finding has:

- **Ticket:** the requirement and AC, quoting the relevant words.
- **Code:** what the code does, stated as observable behavior.
- **Evidence:** `repo/path/File.ext:line` for each claim. A finding without evidence is not established.
- **Confidence:** see below.
- **QA can test:** concrete inputs and expected results. If it cannot be phrased as a test, rephrase the finding or drop it.
- **Unit tests:** which tests cover it, if any.

## Leftover change units

After all requirements are linked, list every change unit that no requirement links to and give it exactly one of three classes.

### supporting

Needed for a requirement to work, but not visible on its own: plumbing, a new DTO field, a mapper, a DI registration, a repository method used only by the new feature.

Not reported as an unmentioned change. If it is shared code with callers outside the story, it becomes a regression candidate instead.

### incidental

No change in observable behavior: rename, extraction, formatting, comments, log wording, dead-code removal, a test helper.

Verify the claim before using this class. "Refactors" often change behavior slightly: a reordered condition, a changed default parameter, a swallowed exception, a different null check. If behavior changed, it is not incidental.

Not reported, unless it touches shared code in a way that could break callers (then it is a regression candidate).

### new behavior

An observable change no requirement asks for. These are the "unmentioned changes" in the report. Typical cases:

- **Drive-by fix.** A bug in nearby code fixed along the way.
- **Changed default.** A setting, a parameter default, a page size, a timeout.
- **Changed error handling.** An exception now caught, rethrown, or mapped to a different status or message.
- **Changed validation.** A rule tightened or loosened outside the story's fields.
- **Changed data shape.** A field added to, removed from, or renamed in an API response, export, event, or file.
- **Dependency upgrade** with behavior changes (serialization, date handling, HTTP client defaults).
- **Logging or telemetry** that adds personal or sensitive data.
- **Performance change** that alters results: added caching, changed paging, a removed or added limit.

### Recording

Record the class of every leftover unit in the worksheet:

```markdown
C5 → none, supporting (OrderDto.archived field used only by C3)
C6 → none, incidental (renamed ExportHelper → ExportFormatter; no logic change)
C7 → none, new behavior → U1
```

Each `new behavior` unit becomes a U finding:

```markdown
### U1 Order export page size changed from 100 to 500
- Code: export now fetches orders in pages of 500; previously 100.
- Evidence: billing/src/main/resources/application.yml:41, billing/src/main/java/com/acme/export/OrderExporter.java:63
- Ticket: not mentioned.
- Confidence: high
- QA can test: export a range with more than 500 orders; check all are present, none duplicated, and the time is acceptable.
```

## Tests → requirements and change units

Link each test to the requirements and change units it covers, with the strength from `tests.md`:

```markdown
T4 → R3, C2 strong
T5 → C3 weak (mock-verify only)
T7 → none (tests unchanged formatting helper)
```

Then build the two coverage lists:

- **Verified by unit tests.** Only behavior covered by at least one `strong` link. Describe the behavior, not the test name: "archived orders are included in the export with status ARCHIVED (T4)".
- **Not verified by unit tests.** Every requirement, change unit, and D and U finding with no strong test.

Order "not verified" by what costs most if wrong:

1. data loss or corruption, money, security and permissions;
2. D findings (the code differs from the ticket);
3. error handling and validation added by the story;
4. boundaries and limits the code decides;
5. U findings (new behavior the ticket does not mention);
6. main happy path (lowest: developer-tested and code-reviewed).

## Regression candidates

A regression candidate is something outside the story's scope that the change could affect: shared code and its other callers, other components, existing data. It is a risk to retest, not a confirmed bug. Regressions inside the story's own feature are differences from implicit requirements (D), not regression candidates.

Same evidence and confidence rules as other findings, plus who or what is affected and what QA should retest.

```markdown
### RC1 OrderRepository.findForExport now returns archived orders for all callers
- Change: C3
- Affected: ReportJob (billing/src/main/java/com/acme/jobs/ReportJob.java:57) monthly revenue report; AdminController (…/AdminController.java:212) admin order search.
- Effect: archived orders now appear in the monthly report and admin search, not just the export.
- Confidence: medium (ReportJob totals traced; admin search UI not traced)
- QA should retest: monthly revenue report totals; admin order search with an archived order in range.
```

Add each regression candidate to "Not verified by unit tests" unless a `strong` test covers the affected caller, placing it by the same priority order.

## Confidence

| Level | Use when |
|---|---|
| **high** | You read the full code path for this behavior in the worktree, and nothing outside it (config, runtime data, another component) can change the outcome. |
| **medium** | The core logic is read, but part of the outcome depends on something not fully traced: a config value per environment, unchanged code you skimmed, a framework convention, data in the database. Name what was not traced. |
| **low** | Inferred from names, signatures, or indirect evidence; the code path was not followed. |

Rules:

- State what would raise the confidence when it is not high.
- A `low` finding goes to the report only if being wrong is cheap and missing it is expensive; mark it clearly. Otherwise record "could not determine" with what is missing.
- "Could not determine" is an acceptable answer. A guess presented as a finding is not.

## Evidence format

- Paths are relative to the component: `<component>/<path in repo>:<line>` or `:<start>-<end>`.
- Lines refer to the worktree (the code after the change), not to patch line numbers.
- When the behavior comes from a value, cite where the value is defined, not only where it is used.
- Quote at most a short fragment of code when it makes the finding clearer; QA does not need code blocks.
