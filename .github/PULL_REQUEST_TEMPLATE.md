<!--
One change per pull request. The full list is in CONTRIBUTING.md; this is the
short version, and every line here is something a reviewer will check.
-->

## What this changes

<!-- One sentence. If it needs two, it is probably two pull requests. -->

## The test that fails without it

<!--
Name the test and the assertion. A change with no test is a comment with a `def`
in front of it, and a test that passes with the fix removed is the same thing.
-->

## What was measured

<!--
Numbers here carry the command that produced them and the machine they ran on.
If nothing was measured, say "nothing measured" rather than leaving it blank.
-->

## Checklist

- [ ] The gate passes locally: `ruff check src/drishti tests`, `mypy --strict src/drishti`, `pytest -q -rs`
- [ ] The coverage floor still holds: `pytest -q --cov=drishti --cov-fail-under=80`
- [ ] On Windows: `pytest -q -m windows -v -rs`
- [ ] The new test fails when the fix is removed (I checked by removing it)
- [ ] No secrets, keys or tokens in the diff, and none in the test fixtures
- [ ] Every claim this adds to a document is true of the code at this commit
- [ ] Commits are authored and committed by the maintainer, with no tool or agent credited
- [ ] One change in this pull request, and the commit message says what changed

## Which workflow this touches

<!--
Tick what applies. It tells the reviewer which run to read before merging, since
a change under src/drishti/engine/ or src/drishti/client/ starts the Windows jobs.
-->

- [ ] `ci` (the suite, the type check, the wheel, the frozen build)
- [ ] `windows-engine` or `windows-session` (a real Windows desktop)
- [ ] `client-exe` or `brain-exe` (a packaged build)
- [ ] none: docs, site, or a file no workflow reads
