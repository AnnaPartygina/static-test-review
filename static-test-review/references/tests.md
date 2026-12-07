# Tests: what they really verify

Used in step 6. Judge tests by the behavior they would catch breaking, not by line coverage, test names, or test counts.

QA will skip manual testing of anything listed as verified. A test listed as verified that does not really check the behavior is worse than no test, so be strict.

## Input

`scripts/find_tests.py` lists, per component:

- **changed test files** (added or modified by the story), with each test method, its line, its framework, and hints: assertion count, skipped, no assertions, only mock verification, only not-null checks;
- for each test in a changed file, whether the story **added** it, **changed** it, or left it untouched (`—`), with **(lines removed)** when the story deleted lines inside it, and the test methods the story **removed**;
- **related existing tests** that match a changed production file by name or reference it;
- **changed production files with no test found**.

The hints come from pattern matching. They tell you where to look first; they are not the judgment. Read every test you list.

Read added and changed tests first. For a changed test, look at what the story changed: an edited expected value or a deleted assertion is a behavior change (see "Existing tests" below for how to treat it). A removed test means behavior that was verified before may no longer be; check whether another test still covers it. Untouched tests in a changed file count only if they exercise the changed code.

## What to record per test

```markdown
### T4 OrderExporterTest.exportsArchivedOrdersWithStatus — billing/src/test/java/com/acme/export/OrderExporterTest.java:77
- Framework: JUnit 5
- Arrange: repository mock returns one active and one archived order
- Act: exporter.export(range)
- Asserts: output has 2 rows; row 2 status == "ARCHIVED"
- Verifies: archived orders are included in the export and labeled ARCHIVED
- Strength: strong
- Does not verify: sort order; the real query (repository is mocked)
```

- **Asserts** is what the assertions check, read from the code. Not the test name, not the comment.
- **Verifies** restates the asserts as behavior, in ticket terms where possible.
- **Strength:** `strong` (would fail if the behavior broke), `weak` (touches the behavior but would likely still pass if it broke), `none` (does not check this behavior at all, despite its name or location).
- **Does not verify** names what a reader might assume is covered but is not. This is often the most useful line for QA.

## The deciding question

For each behavior you consider verified, imagine the production code broken in the most likely way: the condition inverted, the boundary off by one, the field not mapped, the exception swallowed, the new branch removed. Would this test fail? If you cannot say yes, the behavior is not verified.

## Weak-test patterns

| Pattern | What it looks like | Why it is weak |
|---|---|---|
| No assertion | Test calls the code and ends; passes unless an exception is thrown | Checks only "does not crash" |
| Not-null / not-empty only | `assertNotNull(result)`, `Assert.NotEmpty(list)`, `assert result` | Any non-null wrong value passes |
| Mock verification only | `verify(repo).save(any())`, `mock.Received().Send(Arg.Any<...>())` | Checks a call happened, not that it carried the right data or produced the right result |
| Matcher too loose | `any()`, `It.IsAny<T>()`, `ANY`, `contains("")` on the value that matters | The behavior under test is matched by a wildcard |
| Tautology | Asserts a value the test itself set up, or a mock's own return value | Cannot fail regardless of production code |
| Unit under test is mocked | The class or method being tested is itself stubbed or partially mocked | The real logic never runs |
| Name and body disagree | `rejectsOrdersOverLimit` that only asserts a call with a valid order | The name claims coverage the body does not have |
| Any exception accepted | `assertThrows(Exception.class, ...)`, `pytest.raises(Exception)`, `catch {}` | Passes on the wrong error, including a NullPointerException |
| Error path not checked | Asserts an exception type but not the message, code, or state left behind | The ticket's error behavior may still be wrong |
| Missing boundary | Parametrized cases skip the limit itself (tests 9 and 11, not 10) | Off-by-one errors pass |
| Happy path only | New logic has branches; only one is tested | The other branches are unverified |
| Skipped or disabled | `@Disabled`, `@Ignore`, `[Fact(Skip=...)]`, `[Ignore]`, `pytest.mark.skip`, `xfail` | Does not run |
| Snapshot accepted as-is | Golden file or snapshot updated in the same change | Records current behavior; does not check it against the ticket |
| Real dependency replaced where the behavior lives | SQL, serialization, or HTTP mapping mocked out | The query, wire format, or mapping is not verified |
| Time, order, or randomness dependent | Uses `now()`, unordered collections, random data without a fixed seed | May pass by chance |

A test can be strong for one behavior and weak for another. Record strength per behavior, not per test.

## Existing tests

Existing tests matter in two ways:

- **They may now cover the changed code.** If a related existing test exercises a changed method and its assertions still pin the behavior, it counts.
- **They may have been changed to pass.** If the story modified an existing assertion (an expected value, a count, a status code), that is evidence of a behavior change. Treat it as a change unit and check whether the ticket mentions it.

## What unit tests usually cannot verify

Say so when relevant instead of counting it as covered:

- the real database query, migration, or schema when the repository is mocked;
- serialization and API contract shape when only objects are compared;
- UI layout, text, visibility, and navigation;
- configuration values in deployed environments and feature-flag state;
- behavior across components (one service calling another);
- permissions enforced by framework configuration rather than code under test.
