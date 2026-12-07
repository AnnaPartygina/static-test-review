# Requirements: from prose ACs to atomic requirements

Used in step 2. The goal is a list of requirements precise enough that each one can later be compared with the code on its own. The list is the baseline for "what QA expects from the ticket", so it must reflect what the ticket says, not what the code does. Do not look at the code while writing it.

## Sources

Read in this order:

1. **Acceptance criteria.** The main source. Every AC produces at least one requirement.
2. **Description.** Context, user goal, examples. Produces requirements only when it states behavior concretely ("the export must include archived orders").
3. **Solution description.** Written by the developer. Use it for the list of components and to understand intent. Do not turn it into requirements: QA reads the ACs, and the solution description is closer to the code than to the ticket. When it contradicts an AC, record an open question.

## Atomic requirements

An atomic requirement describes one observable behavior that one test can check: one condition, one action, one expected result.

Split an AC when it contains:

- **Conjunctions.** "The user can edit and delete drafts" → R1 edit, R2 delete.
- **Lists.** "Show name, date, and status" → one requirement per field if each can be wrong independently; one requirement if they are a single unit (a fixed header row).
- **Conditions.** "If the order is paid, show the invoice link; otherwise hide it" → R1 paid → visible, R2 not paid → hidden.
- **Several actors or roles.** "Admins and managers can approve" → one per role.
- **Several entry points.** "From the list and from the details page" → one per entry point.

Write each requirement as a short sentence in the form *when / then*:

```
R3 [explicit, AC2] When a paid order is opened, the "Download invoice" link is shown.
```

Keep the ticket's own terms (screen names, field names, statuses). Do not translate them into code names; that happens in the mapping step.

## Implicit requirements

An implicit requirement is something a reasonable QA engineer would assume from the ticket even though no AC says it. It is part of what QA expects, so a difference from it is a real finding.

Add an implicit requirement only when you can state why it is implied. Common sources:

| Source | Example |
|---|---|
| Opposite case of an explicit condition | AC: "paid orders show the link" → unpaid orders do not |
| Existing behavior that must keep working | New filter added → existing filters still apply together with it |
| Persistence | "User can change the setting" → the change survives a reload |
| Permissions | Feature on an admin screen → non-admins cannot reach it |
| Validation of new inputs | New free-text field → empty or too-long input is handled |
| Consistency across places the data appears | New field on the form → shown in the details view and export, if those show the other fields |
| Defaults for new settings or fields | New option → existing records get a sensible value |

Tag each one with its reason:

```
R7 [implicit: opposite of R3] When an unpaid order is opened, the "Download invoice" link is not shown.
```

Do not invent requirements to fill the list. Implicit requirements are few, and each must survive the question "would QA really expect this without being told?"

## Ambiguity and open questions

Record wording that QA could reasonably read two ways. These often turn into findings later, because the code has to pick one reading.

Warning signs:

- **Vague quantities and qualities:** "quickly", "large", "appropriate", "user-friendly", "correctly", "properly".
- **Open lists:** "etc.", "and so on", "such as", "e.g." used as if it were the full list.
- **Unstated limits:** maximum length, maximum count, date range, time zone, rounding, paging size.
- **Unstated error behavior:** what happens on invalid input, missing data, a failed call, or a timeout.
- **Undefined terms:** a status, role, or entity the ticket names but does not define.
- **Comparisons with no reference:** "similar to the existing report", "same as before".
- **Conflicts:** two ACs, or an AC and the solution description, that cannot both be true.

Format:

```
Q2 (AC4) "Large files are rejected." What size counts as large?
   Why it matters: QA cannot choose boundary values.
   Reading used until answered: none; the code's limit will be reported as a decision the ticket leaves open.
```

If a question has a reasonable default reading, state it so the review can continue. If it has none, say so.

## Worksheet section

```markdown
## Requirements

| ID | Type | Source | Requirement |
|----|------|--------|-------------|
| R1 | explicit | AC1 | When ..., then ... |
| R2 | implicit | opposite of R1 | When ..., then ... |

## Open questions

- Q1 (AC3) ... Why it matters: ... Reading used: ...
```

## Checklist before the checkpoint

- Every AC is the source of at least one requirement.
- No requirement contains "and" joining two checkable results.
- Every implicit requirement has a stated reason.
- Every vague word from the warning list is either resolved by context or listed as an open question.
- Nothing in the list came from reading the code.
