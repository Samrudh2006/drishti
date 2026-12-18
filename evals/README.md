# Private desktop benchmark

This is a developer scorecard, not a landing-page benchmark. Keep reports outside
Git and do not upload them to public CI, the website, or releases. The fixture
inputs and tools contain no user records. A run against a real model
(`scripts/benchmark_real.py`) keeps the same rule: its reports, traces and the
model's raw replies stay in a private scratch folder, and no API key is ever
written to a report or to disk.

```sh
python -m pip install -e ".[dev]"
python scripts/benchmark_desktop.py --with-tests
```

A quick run without `--with-tests` skips pytest and coverage but still measures
engine ratio and the same 20 tasks. Use Python 3.11 or later. No API keys, network
model, accounts, administrator access, local app launches, or microphone needed.
The default report folder is `~/.drishti-bench/history` (override with `--history`).
Each run writes a time-stamped JSON report and exits nonzero on any task failure,
or a failed/unavailable requested pytest run. This makes it suitable for a
private daily scheduler. Schedule the command once a day on a consistent host
with an absolute Python path, absolute script path and an absolute private report
folder. Retain and inspect the report even on a nonzero exit. No schedule is
installed by this command.

## What the numbers mean

- **Success /20:** matches the expected application-equivalent state or file
  result and expected task status. For a deliberate refusal, a safe stop with
  the right reason and no side effect is a pass. File checks verify type,
  readability and specified content, not writing quality.
- **False successes / silent failures:** a done state despite a missing or
  wrong effect, with silent as the subset that had no protocol error or expected
  refusal message. A wrong success message is still silent about the failure.
- **First-action p50 / p95:** from sending typed text to the first accepted
  state-changing command at the fixture, using the nearest-rank method. Only
  passing cases with such an action contribute, and `n` is printed. These are
  fixture-control timings, not Windows UI, model, or speech latency. Reported
  times include any local confirmation round trip, not human thinking time.
- **Steps / waste:** posted desktop commands; posted commands the fixture
  rejected, excluding the deliberate rejection; and posts above the expected
  count, reported separately. A missing required command is a failure, not a
  wasted attempt. File tools are checked separately from screen step counts.
- **Code health:** current engine ratio, plus real pytest passed/failed/error/
  skipped counts and statement+branch coverage with `--with-tests`. These use
  the checked-out source and actual test output. Keep Windows results separate
  from Linux results.
- **Watch:** compares with the latest earlier report for the same OS, host,
  Python, and fixture hash. Prints each newly failing task and flags any false
  success. Absolute latency is descriptive, not a pass threshold. A changed
  fixture hash starts a new series; do not silently move the goalposts.

## What the profile does and does not test

`offline-scripted-loopback` runs Drishti's real server and our engine over a
local socket. Inputs, command delivery, task states and error events are real.
The planner outputs are fixed and a bounded fixture substitutes for the Windows
desktop; the fixture validates targets, applies input to its own state or scratch
files, and refuses commands it cannot effect. No real applications receive input.
The artifact and code-edit tasks write actual files in an isolated temporary
folder and are checked by reading those files back. The harness reports a known
editor focus and simulates explicit confirmation only for known literal fixture
text. The private JSON records any confirmation request.

The 20 frozen requests, expected observations and measurement labels are in
`desktop_tasks_v1.json`. Version future changes rather than mixing their scores.

Separate profiles are required before reporting real product data: actual Windows
client + controlled local apps for delivery, voice-to-first-action, CPU and RAM;
a local model with a pinned model and prompt for actual planning; a consented or
open licensed speech set for English, Telugu, Hindi and Tenglish WER; and an
actual TTS run/listening check. Never substitute the typed Telugu case for ASR,
or the fixture latency/health for laptop measurements.

## Two different things, and they are not interchangeable

Everything above describes the **20-task private scorecard** (`desktop_tasks_v1.json` and
`scripts/benchmark_desktop.py`): a fixture stands in for the desktop, the planner's replies
are fixed, and it exists to catch a routing or protocol regression without a model. Its
numbers are for us, and they are not a product claim.

`desktop/` also holds the **40-task harness** that the comparison page points at. It is the
other way round: the shipped client, a real desktop, a real model, and forty tasks in three
spoken styles, each decided by a checker that reads the machine afterwards rather than by
anything the agent says about itself.

```sh
python -m evals.desktop.run --dry-run             # the book, and what each task measures
python -m evals.desktop.run --selfcheck           # every filesystem checker proved in both directions
python -m evals.desktop.run --selfcheck-windows   # the window, clipboard and UIA checkers, on Windows
python -m evals.desktop.run --style english       # the forty, through the installed client
python -m evals.desktop.run --human --style english   # the same forty, done by a person
```

`desktop/RESULTS.md` is the results file: method, machine, date, and the numbers once a run
has produced them. `desktop/BASELINE.md` is the human procedure. `desktop/HANDOFF.md` says
what has been proved, what has not, and what was left out of the forty on purpose.

The rule that keeps the two apart: a number from the fixture never appears as a product
number, and a number from the harness always carries its machine, its date and its commit.
