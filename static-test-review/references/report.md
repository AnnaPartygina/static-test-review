# Report: template and verdict

Used in step 10. The report is for a QA engineer who has read the ticket and will not read the code. Every line should tell them something they would otherwise miss, or let them skip something safely.

## Writing rules

- **Lead with what to do.** Each finding says what to test and what to expect, before why.
- **Use the ticket's language.** Screens, fields, statuses, and roles as the ticket names them. Code names only where QA needs them to find something (a config key, an endpoint).
- **No code review.** No comments on style, structure, or quality. No "the developer should".
- **Keep evidence short.** One `component/path:line` list per finding, at the end.
- **Show confidence** on every finding. Explain medium and low in one clause.
- **Leave out matches.** Requirements implemented as written appear only in the traceability table.
- **Leave out empty sections**, except "Differences" and "Unit tests", which say "None found" when empty.

## Verdict

One of three, chosen by the first rule that applies:

| Verdict | When |
|---|---|
| **Clarify before testing** | Any high- or medium-confidence `different` or `not visible` difference on an explicit requirement; a listed component with no merged changes; or an open question that blocks deciding what correct behavior is. |
| **Test with the notes below** | Any other D, U, or RC finding. |
| **Ticket matches code** | No findings. QA can test from the ticket; the unit test section still applies. |

State the reason for the verdict in one sentence, naming the findings that decided it.

## Template

```markdown
# Static test review: <STORY-ID> <story title>

**Verdict:** <verdict> — <one-sentence reason, citing finding IDs>

| Differences | Unmentioned changes | Regression candidates | Open questions |
|---|---|---|---|
| <n> | <n> | <n> | <n> |

Components reviewed: <component (n changes)>, ...
Unit tests: <one line: e.g. "6 behaviors verified; 4 requirements and 3 findings not verified">

## Before you start

<Only if any apply. Otherwise omit.>
- Component mismatches: <listed component with no merged changes>
- Unresolved open questions: <Q-IDs with one line each, if the checkpoint was skipped or questions remain>

## 1. Where the code differs from the ticket

### D1 <short title in behavior terms> (<narrower|broader|different|decides open|not visible>)
**Ticket:** <R-ID / AC> "<quoted words>"
**Code:** <what the system actually does>
**Test:** <inputs → expected results>
**Unit tests:** <covered by … / not covered>
**Confidence:** <high|medium|low>[ — <what was not traced>]
**Evidence:** `component/path:line`, ...

## 2. Changes the ticket does not mention

### U1 <short title>
**Code:** <what changed, as behavior>
**Test:** <inputs → expected results>
**Confidence:** ...
**Evidence:** ...

## 3. Regression candidates

### RC1 <short title>
**What changed:** <one line, with C-ID>
**Affected:** <feature, screen, job, or component>
**Retest:** <what to check>
**Confidence:** ...
**Evidence:** ...

## 4. Unit tests

### Verified by unit tests — no manual retest needed
- <behavior, in ticket terms> (<T-IDs>)

### Not verified by unit tests — focus manual testing here
- <requirement or finding, in priority order> — <why: no test / weak test: reason>

## Appendix: traceability

| Req | Requirement | Code | Outcome | Tests |
|---|---|---|---|---|
| R1 | ... | C2 | match | T4 strong |
| R5 | ... | C4 | D2 decides open | T6 weak |

| Change | Summary | Linked to | Class |
|---|---|---|---|
| C1 | ... | R1, R2 | — |
| C6 | ... | — | new behavior → U1 |
```

## Chat summary

After writing the file, reply in chat with:

```
<STORY-ID>: <verdict>
<n> differences, <n> unmentioned changes, <n> regression candidates, <n> open questions.
Unit tests: <one line>.
Report: .static-review/<STORY-ID>/report.md
```

Add at most three lines naming the findings QA should look at first.
