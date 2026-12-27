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

The same start-up flake reaches `tests/test_typing_cdp.py`, whose fixture opens the
browser for three parametrisations of one test: on windows-shard (2) of run 52103849356
one of the three failed while the other two passed in the same run, which is the browser
starting slowly and not the typing. That fixture now opens the browser once more when
`BrowserUnavailable` is raised, for the reason above: the test is about what the routes
carry, never about how fast Chrome is.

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

## 4. A thread is still alive when a test ends

**Where:** `tests/conftest.py`'s `one_event_loop_at_a_time` fixture, reported as an
error at teardown of whichever test it caught.

**What it looks like:**

```
ERROR at teardown of test_no_beat_is_posted_when_the_box_asks_for_none
E  AssertionError: a thread was still running an event loop when this test ended, so the
   next test's loop would have overlapped it - which is how the Windows lane died in
   ProactorEventLoop._poll: drishti-desktop (daemon=True)
```

**Why it is the runner:** the fixture joins every loop thread it found with a
ten-second timeout and only then asserts. A loaded runner can take longer than ten
seconds to unwind a desktop thread that a quiet one unwinds at once. Seen on main's ci
for 931af244 (run 51861455485, windows-313: 9764 passed, one error) and not on the
same tree's other run minutes later, nor on main's ci for ff3353cb (run 51871414374,
windows-313 success).

## 5. Answering a request leaves a reader thread behind

**Where:** `tests/test_client_setup.py::test_answering_a_request_does_not_make_a_thread`.

**What it looks like:**

```
AssertionError: answering a request made a thread: ['Thread-166 (_readerthread)']
```

**Why it is the runner:** the test asserts that a request left no thread behind, and
an `_readerthread` is a socket reader that has been started and not yet reaped. The
clearest evidence is one head with two runs that disagree: PR #128's head 395da9cb
failed this on its push run (51871621335, windows-313) and passed on its pull_request
run (51871630760, windows-313), on a change that adds a capture module and a list of
application names and touches nothing on the client setup path.

## The limit of this note

**A flake record is a note about the runner, not permission to ignore the guard.**
Both of the thread entries above are our own assertions doing their job - the
event-loop fixture exists because an overlapping loop killed the Windows lane, and the
reader-thread test exists because a leaked socket reader is a real leak. So:

* If #4 fires on a head that touches the capture loop or the desktop thread, it is a
  real failure until proven otherwise.
* If #5 fires on a head that touches the client setup path, the request handling or
  the bridge, it is a real failure until proven otherwise.
* If either fires twice on the same head, re-running is not the answer; read the test.

The same rule applies to the three entries above it. A re-run is what you do when the
failure is one of these and the head does not touch its subject. Anything else is the
tree.

## What a real failure looks like, for contrast

All three of the above are a runner problem *and* leave the test's own claim
unproven. A real failure names a test, an assertion, and a value that contradicts
it. When in doubt: read the assertion, not the step name, and not the sentence
beside it.

## A docs-only merge to main has no ci run at all

`ci.yml` ignores `docs/**` and `tests/site/snapshots/**` on push to main, on purpose: a
docs-only push used to start the full suite on main, ci queues rather than cancels
there, and four docs pushes in forty minutes on 19 December cost four full runs and
every landing window in that hour. The website workflow owns docs instead.

So a merge commit that touched only docs has green checks and **no ci among them**. That
is not a pass and it is not a missing run: it is the path filter doing what its comment
says. When reading a main merge later, check that ci actually ran for that head before
treating the absence as anything.
