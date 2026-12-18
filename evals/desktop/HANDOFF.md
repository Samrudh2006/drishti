# Handoff: the 40-task desktop harness

Everything here is new files under `evals/desktop/` plus one test file. Nothing in the
engine, the client or any product file was touched, and nothing was pushed.

## What is here, and where it goes

| file | what it is |
| --- | --- |
| `evals/desktop/tasks.json` | the forty tasks, each said three ways, each with the check that decides it |
| `evals/desktop/check.py` | the checkers, and the builders that prove each one can fail |
| `evals/desktop/uia.ps1` | the accessibility reader the two UIA checkers and one setup step use |
| `evals/desktop/run.py` | the runner: reset, setup, hand the instruction to the shipped client, wait, check, write the row |
| `evals/desktop/BASELINE.md` | the human baseline procedure, using the same runner and the same checkers |
| `evals/desktop/RESULTS.md` | the published results file: method, machine, date, and today's honest "no numbers yet" |
| `evals/desktop/workflow-desktop-harness.yml` | the CI workflow, to be placed at `.github/workflows/desktop-harness.yml` |
| `tests/test_desktop_harness.py` | the gates: the book is forty tasks, every check exists, every filesystem checker can fail |

`run.py` already existed in the tree, committed on 18 December under a message about the
romaniser, with no `tasks.json` and no `check.py` beside it: a runner that could not run.
This replaces it. The flags it promised are kept (`--tasks`, `--style`, `--reps`, `--form`,
`--timeout`, `--out`, `--dry-run`, `--selfcheck`, `--selfcheck-windows`), and `--form
latin` still romanises the Telugu script before it is handed over.

## What was run here, and what was not

Run, on this machine (Linux, no Windows):

- `python -m evals.desktop.run --dry-run` - the book loads, 40 tasks, 3 styles, 120 runs.
- `python -m evals.desktop.run --selfcheck` - **15 filesystem checkers proved in both
  directions, 0 failures.** Two real bugs were found this way and fixed: the "at least N
  entries" builder made N entries in the forbidden state too, and the built PNG was 69
  bytes against a 1000-byte bar.
- `python -m pytest tests/test_desktop_harness.py -q` - 50 tests pass.
- `python -m ruff check evals/desktop tests/test_desktop_harness.py` - clean.

**Not run: anything that needs Windows.** Every window, clipboard, process and
accessibility checker, the client launch, the fixture pages, and the task-boundary wait
are written and unproved. `--selfcheck-windows` exists to prove the desktop checkers on
the machine that will produce the numbers, and `RESULTS.md` says a run is not publishable
until it has been run there. Expect the first real run to find at least one wrong window
title or one app that no longer exists on the image; that is what the first run is for.

## What needs a hook in the product, and was not added

Two things would make the harness stronger and both are product changes, so neither was
made:

1. **A task id in `api/state`.** The page reports the last eight tasks as
   `{title, state}`. The runner decides a task has ended by watching that record move from
   `queued`/`active` to a terminal state. Two consecutive tasks that produce the same title
   and the same state would be indistinguishable, and the runner would wait out its
   deadline. No task in the book does that, and each row carries the client's own log, but
   a sequence number in that record would make the boundary exact.
2. **The instruction in the task record.** Same reason: the row could show the task that
   was actually created from the sentence, rather than only the sentence it was given.

## What was left out of the forty, and why

- **Media control** (pause, play, next track) is the product's headline personal use, and
  it is not in the book. Its final state lives in the system media transport session, which
  can only be read through a COM/WinRT API that could not be proved here, and a checker
  that might be wrong about what is playing is worse than no task. It belongs in the book
  the moment a reader for it is written and proved in both directions.
- **Speech.** Every instruction is typed into the page's own box. No recogniser is in these
  numbers; that is measured separately on CoSTA and on recorded commands in `evals/stt/`.
- **Save dialogs, installs, and anything that needs a login.** The first two are a second
  interaction surface with their own timing and their own failure modes; the third needs
  accounts this harness must not have.
- **Screen reading as the route.** Nothing here requires the agent to look at the screen to
  pass: the checkers read state, and the product is free to use the accessibility tree.
  That is deliberate. It also means this harness does not measure visual grounding, which
  is the reason ScreenSpot-Pro was skipped on the comparison page.

## What the numbers will and will not support

Forty tasks, one repetition, is a wide interval: 32/40 is roughly 65% to 90%. Three styles
give a per-style n of 40, which is enough to see a style that is broken and not enough to
separate two styles a few points apart. `RESULTS.md` says this next to the table so nobody
reads a two-point difference as a finding.

The guards (5 of the 40) pass when nothing happened, which a dead product also passes.
They are in the book because a wrong action is a real failure, and the other thirty-five
tasks are what stops the suite from being passable by doing nothing. `RESULTS.md` says that
too.
