# static-test-review

An AI agent skill that helps a QA engineer test a story **without reading the code**.

## The problem

When a story is ready for testing, QA knows what the ticket says, but not what the code actually does. Developers make decisions the ticket leaves open (limits, defaults, error handling), change things the ticket doesn't mention, and touch shared code that other features depend on. Testing only what the ticket says misses all of that.

## What the skill does

It compares the ticket with the merged code and reports one thing: **what would a QA engineer who read only the ticket miss?**

1. Where the code differs from what the acceptance criteria lead QA to expect
2. What the code changes that the ticket doesn't mention
3. What the changes could affect outside the story, and what to retest
4. What the unit tests already verify, so manual testing can focus on what they don't

Every finding cites the exact file and line, has a confidence level, and is phrased as something QA can test.

## How it works

The skill follows a staged workflow (see [`SKILL.md`](SKILL.md)):

- reads the story from the issue tracker and breaks the acceptance criteria into atomic, testable requirements
- checks the requirement list with the QA engineer before going further
- collects the story's commits across repos with [`scripts/collect_changes.py`](scripts/collect_changes.py) and finds the related tests with [`scripts/find_tests.py`](scripts/find_tests.py)
- inventories changes and tests with IDs before comparing anything, so nothing is judged from a general impression
- re-checks every finding against the code before writing the report

Detailed rules for each stage are in [`references/`](references/).

It is written in the open Agent Skills format (`SKILL.md`), so it runs in Claude Code and Codex. It reads stories through an Agility MCP server; components and repos are configured in [`config.yaml`](config.yaml).

## Background

I built this as a QA engineer on a product team, to close the gap between what a ticket says and what gets built. All examples in this repository are made up.
