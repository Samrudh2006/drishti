# Contributing to Drishti

Drishti is a voice and screen agent for Windows: you hold Ctrl+Alt+Space, say
what you want, and it works the window in front of you. It reads the screen as a
list of named controls and presses the one you named. The README says what it
does and how to run it; this file says how to change it.

It is pre-alpha and maintained by one person. That sets the bar: a change is
worth sending when it comes with a test that fails without it, and when every
sentence it adds to a document is true of the code at the commit it lands on.

## Before you start

- Python 3.11 or newer. `requires-python` in `pyproject.toml` is the authority.
- Windows for the desktop tests. `pytest -m windows` needs a real desktop and a
  real Tk window; on Linux and macOS those tests skip and say why.
- No Rust toolchain. The Windows client ships prebuilt.

```
python -m pip install -e ".[dev]"
```

On Windows, add the UI Automation layer when you touch `src/drishti/structure/`:

```
python -m pip install -e ".[dev,uia]"
```

## The gate

These are the exact commands `.github/workflows/ci.yml` runs. Run them before
you send anything; a patch that only passes locally on one Python version is not
passing.

```
ruff check src/drishti tests
mypy --strict src/drishti
pytest -q -rs
pytest -q -m windows -v -rs          # Windows only
pytest -q --cov=drishti --cov-fail-under=80
```

`-rs` is not decoration: it names every skip with its reason, which is how a
test that quietly stopped running gets noticed. The coverage floor is checked
twice in CI, once as the floor and once by reading the XML for a real
`line-rate`, because a run that imports nothing reports 100 percent of nothing.

## A test comes with the change

- Write the failing test first. Send it failing, then the fix, then green.
- The test has to fail when the fix is removed. A test that passes either way is
  a comment with a `def` in front of it.
- When a behaviour is a rule, test the rule from both sides: the shape that must
  pass and the shape that must fail. Most of the suite is built that way on
  purpose, and a rule with only a passing case is the one that breaks silently.
- Do not delete or weaken a test to make a change land. If a test is wrong, the
  commit message says why, in a sentence a reader can check.

## Commits

- One change per commit, and the whole suite after each one. A commit that mixes
  a fix and a refactor cannot be reverted on its own.
- Subject line: `area: the sentence that says what changed`, in the present
  tense, no ticket prefix and no agent name. `engine: a repeated turn is stuck
  only when the screen stopped moving` is the shape; `fix-93` is not.
- The body says what was measured and where the number came from, or says that
  nothing was measured. A claim with no source is the thing reviewers remove.
- Every commit is authored and committed by the maintainer under his own
  identity. Automated assistance is not credited as an author, and no
  `Co-authored-by` trailer names a tool or an agent.
- Commit from the address linked to the maintainer's GitHub account. A commit
  from an unlinked address shows up on the Contributors page as an anonymous
  second contributor, which is a bug in the history, not a credit.

## How a change lands

Changes arrive as patch files and are applied one at a time by the single person
who pushes to `main`. Each one is applied on its own, and the full suite runs
before the next is applied. A patch that goes red stops the queue: it is fixed
forward, not skipped.

Nothing is pushed from a working copy that has not run the gate.

## What the last few nights taught us

Nine rules, each one paid for by a bug that shipped or nearly did. They are
short on purpose: a rule nobody can remember is a rule nobody applies.

**Landing.**
- One push per completed `ci` run, never while one is in flight. A push to
  `main` queues behind the previous run rather than replacing it, so pushing
  faster costs time rather than saving it.
- `scripts/land_main.py` leaves `HEAD` on `main`, so a `git commit --amend`
  after a landing edits a commit that is already published. Branch first.
- Never land on top of a red without reading it. A superseded run is a
  different thing: its head is no longer `main`, and a red on it is a red on
  code nobody is shipping.

**Tests and diagnostics.**
- A diagnostic must never be able to fail the thing it observes. A fault
  dump, a log line and a check that exists to report something are worth
  nothing if they are the reason the report is missing.
- Any claim of the form "X is generated from Y" or "X is kept in sync with Y"
  is checked by running the thing that does it, once, before the claim goes in
  a commit or a report. If it cannot be run, the claim says "unverified".
- A pacing or timing assertion is a statement about the machine as much as
  about the code. If it goes red on a head older than the bound's rewrite, it
  is not a fault - check the formula before reporting it.
- Ask every interface the question its answers do not cover. The capture
  backends were each tested for what they return and none was asked whether
  its pixels were current, so a stale stream could not be caught by any number
  of cases.
- Test sequences, not only verbs. Every actor test drove one command and
  checked its events, so `type` was tested and `type`-then-`type` was not -
  and the fault only exists between two commands.
- Test the success side of a matrix of failures. An error matrix that starts
  every row from an error cannot see a stream that ends cleanly carrying
  nothing, which is how a truncated reply reached a caller as silence.

**Landing, continued: "does not apply" has three causes.**
- A patch that will not apply is not evidence that the work is unlanded. It is
  equally what an already-landed patch does, and what a landed-and-rewritten one
  does - on 19 December a lane was reported as never having landed, on the
  strength of `git apply --check`, when all eight of its commits were in `main`
  and the tree had simply moved under the patch. The same mistake was made the
  other way round with `git cherry`, which reported five commits missing when
  four of them were in `main` under rewritten hashes. Only a subject or patch-id
  check against `main` separates the three, and it has to be run for patch files
  as well as for branches.

**Names.**
- A rename that is not exercised by the thing that launches it has not
  happened. Two launchers ran a module name that no longer existed and nobody
  had run either of them.

## Documentation is code

- Every claim in `README.md` and `docs/` has to be true of the tree. The README
  ones are enforced: `tests/test_documented_claims.py` fails when a download
  hash, a size, an install step or an image stops matching what the repository
  actually ships.
- Numbers are measured or absent. The README prints no pass count, no coverage
  figure and no accuracy score, because each of those is wrong the day after it
  is written.
- The upstream MIT project this repository grew out of is named in `NOTICE` and
  `docs/ATTRIBUTION.md` and nowhere else. `tests/test_no_upstream_name.py`
  enforces that, including in this file.

## What will not be merged

- Vendored or copied code. If a piece is needed, it is written here, with tests.
- A dependency added without a reason in `pyproject.toml` next to it. The pins
  are deliberate: this tool injects input into your computer.
- Secrets, keys or tokens anywhere in the tree. Keys are read from the
  environment, never from a config file, and a committed key is rotated first and
  discussed second.
- A claim about a Windows run that did not happen on Windows. The README's
  "What it does not do yet" section is not marketing, it is the list of things
  nobody has proved.

## Security

Do not open a public issue for a security problem. `SECURITY.md` says how to
report one privately and what the fail-closed rules are.

## Conduct

`CODE_OF_CONDUCT.md` applies to every space this project uses: issues, pull
requests, commit messages and reviews.
