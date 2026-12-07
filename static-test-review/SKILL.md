---
name: static-test-review
description: "Static test review of an Agility story for QA. Compares the ticket with the merged code and reports what QA would miss from the ticket alone: behavior that differs from the acceptance criteria, unmentioned changes, regression candidates outside the story, and what the unit tests already cover. Use when asked to review, verify, or statically test a story or ticket by its ID."
---

# Static test review

The QA engineer testing a story knows what the ticket says but does not read the code. This skill closes that gap. It compares the ticket with the merged changes and tells QA what the code does that they would not expect from the ticket alone.

The code has been tested by the developer and has passed code review, so assume the main functionality works. Do not spend effort proving that requirements are implemented, and do not review code quality. Spend it on differences between the ticket and the code.

The report answers four questions:

1. Where does the code differ from what the ticket leads QA to expect? This covers an AC implemented in a narrower, broader, or different way than its wording suggests; details the ticket leaves open that the code decides (limits, validation, error behavior, defaults); and, rarely, an AC with no visible implementation.
2. What does the code change that the ticket does not mention?
3. What could the changes affect outside the story's scope, and what should QA retest because of it?
4. What do the unit tests already verify, so QA can focus on what they don't?

One question decides whether something belongs in the report: would a QA engineer who read only the ticket miss it?

Work in a single context. Requirements, code, and tests must be seen together to link them.

## Inputs

- **Story ID** (for example `B-12345`), given by the user.
- **`config.yaml`** next to this file, mapping component names to local repo paths.

If a component is not in `config.yaml`, offer to add it. If its repo is in the `defaults.repos` folder under the component's name, the name alone is enough; otherwise ask the user for its path.

## Working folder

Write everything for one run to `.static-review/<STORY-ID>/`:

- `story.md`: the story as read from Agility
- `manifest.md`: the output of the change-collection script
- `worksheet.md`: the working document, filled in stage by stage
- `report.md`: the final report

## Core rules

- **Enumerate before comparing.** Every requirement (R1…), change unit (C1…), and test (T1…) is written into `worksheet.md` with an ID before any linking happens. Nothing is judged from a general impression.
- **Every finding needs evidence.** Cite `repo/path/File.ext:line` for every difference, unmentioned-change, and regression-candidate finding. If you cannot point at the code, the finding is not established.
- **Say how sure you are.** Mark links and findings as `high`, `medium`, or `low` confidence. "Could not determine" is an acceptable answer; a guess is not.
- **The diff is a map, not the territory.** Read whole changed methods and classes in the worktree, follow calls into unchanged code when needed to understand behavior, and search for callers of changed shared or public code. Stop following once you can explain the behavior.
- **Read the diff once.** Summarize each change unit into `worksheet.md` as you go. Later stages work from `worksheet.md` and go back to the code only to confirm specific evidence.
- **Never modify the repositories.** Fetch only. Never pull, commit, push, or edit files in a repo. Read code only through the worktrees the script creates.

## Workflow

### 1. Read the story

Use the Agility MCP to read the story: title, description, acceptance criteria, and solution description. Save them to `story.md`. From the solution description, extract the list of changed components.

### 2. Extract requirements

Read `references/requirements.md`, then break the acceptance criteria into atomic, testable requirements in `worksheet.md`. Tag each as `explicit` (with the AC it comes from) or `implicit` (with the reason it is implied). List ambiguous wording separately as open questions.

### 3. Checkpoint with the user

Show the requirement list and the open questions, and ask whether anything is missing or misread. Wait for the answer, and apply corrections before continuing.

If the user tells you to skip this step, continue, and list the unresolved open questions in the report.

### 4. Collect the changes

Run:

```
python scripts/collect_changes.py --story <STORY-ID> --components "<comma-separated list>" --config config.yaml --out .static-review/<STORY-ID>/
```

It writes one `manifest.md` with a section per component: the commits, the worktree path, and each changed file with its category (`prod`, `test`, `config`, `migration`) and line counts. Generated files, lockfiles, and whitespace-only changes are already filtered out.

Record any listed component with **no matching commits** (possibly unmerged, or listed by mistake) as a mismatch for the report. Only the components the story lists are searched; the review assumes the story lists every component it changes.

### 5. Inventory the changes

Read `references/changes.md`. Read `manifest.md` first, then walk the production and config diffs. Group the changes into change units (one behavior or responsibility each) in `worksheet.md`: ID, location, one-line summary of what the code now does. For each changed shared or public method, search the worktree for its callers and note them.

### 6. Inventory the tests

Read `references/tests.md`. Run:

```
python scripts/find_tests.py --manifest .static-review/<STORY-ID>/manifest.md
```

For each test, read it and record in `worksheet.md` what it actually asserts, not what its name says. Note weak-test patterns.

### 7. Compare the ticket with the code

Read `references/mapping.md`. For each requirement, find the change units that implement it and compare what the code does with what the requirement says. Record a match as a one-line link. Record a difference as a finding, with evidence and confidence: the code is narrower, broader, or different than the wording suggests; it decides something the ticket leaves open; or no implementation is visible.

Then record what is left over: change units linked to no requirement, classified as `supporting`, `incidental`, or `new behavior`.

Finally, link the tests to requirements and change units, and summarize coverage in two lists:

- **Verified by unit tests:** behavior that a test reliably checks, so QA does not need to retest it manually. State what is checked in terms of behavior, not test names. Count only tests that would fail if the behavior broke; a weak test does not make behavior verified.
- **Not verified by unit tests:** requirements, change units, and differences found above that no test checks, or that only a weak test touches.

### 8. Find regression candidates

Go through this list and record a regression candidate for anything that applies, in the format from `references/mapping.md`:

- changed shared or public code and its callers
- contract changes other components depend on, such as API shapes, message or event formats, DB schema, and file formats
- config, migration, and feature-flag changes, and their defaults
- effects on existing data

### 9. Check the findings

QA will act on the findings without reading the code, so each one must be right. For every difference, unmentioned-change, and regression-candidate finding, re-open the cited code and confirm three things: the code behaves as described, the behavior really differs from the ticket and not just from its wording, and the finding is phrased as something QA can test. Drop or correct anything that does not hold.

Check the "verified by unit tests" list the same way. QA will skip manual testing based on it, so re-open each test and confirm it really asserts the behavior listed. Move anything that does not hold to "not verified."

Then re-read each acceptance criterion and ask: if QA tested only what this sentence says, what would they miss? Add anything new to the worksheet.

### 10. Write the report

Read `references/report.md` and write `report.md` from `worksheet.md`. Include a unit test section with both lists from step 7: what the unit tests verify, so QA can skip it, and what they do not verify, so QA knows where to focus manual testing.

Then give the user a short summary in chat: the differences, unmentioned changes, and regression candidates themselves, one line each, most important first.
## Cleanup

Remove the temporary worktrees the script created (`git worktree remove`). Keep the working folder.