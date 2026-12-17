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
