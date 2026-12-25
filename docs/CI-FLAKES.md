# CI failures that are the runner, not the tree

Three failures cost a full suite on 25 December 2026. Each looked like a broken
tree, each was the machine, and each is written down here so the next person does
not spend an hour on it. **The answer to all three is: re-run. Do not investigate
the test, and do not change the tree to make it pass.**

Before you re-run, check that the failure is one of these three. If it is not,
it is real.

## 1. Chrome does not start inside five seconds

**Where:** `tests/test_scripts.py`, the two tests that open a real headless Chrome
(`test_a_drafted_skill_produces_a_script_that_really_runs`,
`test_a_missing_value_stops_the_script_instead_of_typing_something`).

**What it looks like:**

```
drishti.browser.cdp.BrowserUnavailable: the browser never opened its debugging port:
  executable C:\Program Files\Google\Chrome\Application\chrome.exe; --version could not
  run (TimeoutExpired: ... timed out after 5.0 seconds); stderr: nothing
```

**Why it is the runner:** `browser/cdp.py` allows five seconds for
`chrome.exe --version`. On a loaded Windows runner Chrome can take longer than that
to answer, so the browser is declared unavailable before it ever gets to open a
window. Seen on windows-shard (3) of run 51779482869, while the push run
51779460713 on the same commit was green.

**Do not** raise the bound. Nothing in those tests asserts how fast Chrome starts,
so a larger bound only moves the flake to a slower day.

## 2. A Windows shard reports 0 failures and exits 1

**Where:** any Windows shard. The log's last lines are the ones that matter.

**What it looks like:** the suite summary is clean -

```
=========== 2324 passed, 65 skipped, 1 warning in 249.71s ===========
```

- and the step still fails, with `WINDOWS SHARD 3: pytest_failed, aborts=0,
collected=2388, finished=2388, failure records=0`. The reason is printed above the
summary:

```
These tests are for Windows and this run skipped them, so the Windows job proved
nothing about them:
  tests/test_overlay.py::test_a_real_window_becomes_click_through_and_uncapturable
```

**Why it is the runner:** `tests/conftest.py::pytest_sessionfinish` fails a Windows
session for any Windows-only skip that is not a stated gap. That rule is right - it
stops a Windows job claiming credit for a test it never ran. The skip itself was the
machine: Tcl/Tk was not usable on that runner (`Can't find a usable tk.tcl`), so the
overlay test could not run at all. Seen on windows-shard (3) of runs 51783835726 and
51783814875; the same commit went green on a runner that had Tk.

**Do not** add that test to the stated gaps to get a green. It would make the job
pass while proving nothing about the overlay, which is the failure the rule exists
to prevent. The note above the test says the same thing.

## 3. The desktop probe writes no rect

**Where:** `tests/test_background_windows.py::test_a_click_in_a_background_app_either_lands_without_the_focus_or_says_it_moved`.

**What it looks like:**

```
ValueError: not enough values to unpack (expected 4, got 0)
  tests\test_background_windows.py:521
```

**Why it is the runner:** line 521 unpacks the four numbers the probe window writes
into its `.rect` file. The probe wrote nothing within the ten seconds the test
waits, so `rect.split()` gave zero values. The test drives
`drishti.act.background`'s `Poster` directly and never goes through the loop, the
adapter or the sink. Seen on main at 900456ee (run 51794598560); the same code
passed on the previous head and on the next one.

## What a real failure looks like, for contrast

All three of the above are a runner problem *and* leave the test's own claim
unproven. A real failure names a test, an assertion, and a value that contradicts
it. When in doubt: read the assertion, not the step name, and not the sentence
beside it.
