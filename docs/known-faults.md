# Faults found on the Windows lane, and where they live

Two defects were found by running the product on a real Windows desktop on 19 December.
Both are recorded here because a lane that rewrites a file has to know what the file was
already doing wrong, and because "ours does not inherit this" is a claim worth being able
to check.

## The text inside a field never reached the done-verdict

`src/drishti/structure/uia_win.py` reads a control's text with `GetValuePattern` for the
roles `edit`, `combobox`, `document`, `spinner` and `text`. `src/drishti/client/ax.py`
builds the element table that the engine sees and did not copy that value: it carried
`title` and `dialog` and nothing else.

`src/drishti/engine/adapter.py` decides whether a task is done by looking for the text the
person asked for among the table's values, so with no `value` key anywhere it could never
find the word it was looking for, and ended a real run `unverified` with the word on
screen. It also returned "cannot tell" whenever the table had changed, and a field that
fills *is* a change.

Fixed in `402b6c8`'s tree by carrying `value` in the table and by checking the requested
text before the changed-table exits. `tests/test_the_field_text_reaches_the_verdict.py`
holds one assertion per link, including the old behaviour.

## A native crash while the client's loop thread builds its event loop

`src/drishti/client/__main__.py` runs the asyncio loop on a worker thread named
`drishti-loop`, and on Windows that thread takes `Windows fatal exception: code
0x80000003` while garbage-collecting inside `new_event_loop`. The stack in the lane's log
is `_weakrefset.__init__` under `asyncio/windows_events.py` under `runners.py`, called from
`run_the_loop`. The suite then ends without a summary, which is why the lane's only error
line was an exit code.

Not reproduced with `tests/test_client_entry.py` alone: five runs, all green. So the fault
needs something the wider suite does first, and the damage is earlier than where the GC
reports it. The open question is whether the loop thread ever entered a COM apartment
before a COM-using module was touched on it.

## Two holes in the gate that let these through

The suite runs on Windows only in the lane that now installs the element tree; before
19 December that lane installed `.[dev]` and could not see a single control, and it said
so only as a warning. It now fails the job instead.

The provenance test that compares `clients/` against the pinned upstream checkout skips
with a reason when no checkout is present, which is every local run. A local gate can
therefore be green while the record it checks is false; it caught exactly that twice on
19 December, once for a Rust file inside the vendored gate crate that gate-removal has since
        deleted, and once for a cited commit hash
that did not exist in this history.

## A test that ends with a live thread has not finished

Was `tests/test_uia_bulk.py::test_a_window_that_stops_answering_is_given_up_on` leaving one
`uia-read` thread running after the test returned, on every full run. Fixed: `Worker.stop()`
puts the sentinel and joins, and ends the threads it abandoned inside a call that never
returned; the reader closes its worker and the tests close theirs. `test_reader_worker.py`,
`test_uia_bulk.py` and `test_session_capture.py` now end with no surviving thread. The
general rule stands and the rest of the family is tracked here: a thread that outlives its
test is a test that has not finished.

## A stop test that fails only when two files run in one invocation

Reproduced once, not since:

```
python -m pytest tests/test_engine_multi_task.py tests/test_stop_keeps_what_was_sent.py
  tests/test_engine_multi_task.py::test_stop_ends_the_running_task_and_keeps_the_queue
  AssertionError at `assert "type hello" in last and "open Calculator" in last`
```

The same test alone passes, the pair in the other order passes, and the file on main passes.
It only appeared when the two files ran together, which is the shape of shared state between
two test files - each starts its own server and its own harness, so the state is not obvious.
It is written down rather than closed because a red that reproduces one time in some orderings
is what becomes an unexplained CI failure later; whoever next sees it has the command.

## A test closed a socket before reading a frame it had already been sent

Was recorded here as "an instruction can be accepted and never put on the wire". **That was
wrong, and the entry is replaced rather than kept.** `test_engine_multi_task.py`'s pump ended
on `r.tasks[-1].state == "stopped"`, and ending the pump closes the connection. On a slow
runner the third instruction was still in the socket at that moment: the stop had been read and
published, the pump saw its condition, `harness.close()` ran, and the frame that had already
been sent was never read by anybody and reported by nothing. A probe that sends the third
instruction after the stop has landed shows it becomes a task - a late frame is visible, not
lost.

So the product kept the guarantee and the test was lying about it. The rule: **a harness waits
for the accounting, not for a state** - the stop landed and each waiting instruction exists as a
task, or a sentence says it was not taken. `test_stop_keeps_what_was_sent.py` and the pump in
`test_engine_multi_task.py` now wait for that.

This is the mirror of the other greens in this file: eleven times a green did not test what it
claimed; this was the first **red** that did not.

## The `0x80000003` abort is in a collection, not in a thread start

Five stacks, one shape: a collection running inside thread bookkeeping. `arm_deadline` on
`2df1eb88`, `desktop.py:189` on `0ac42228`, `initialise_com` on `d0501e1`, the setup server's
own thread inside `_weakrefset.add` in `Thread.__init__` on `f994695f`, and `_set_tstate_lock`
in `_bootstrap_inner` on `6ed728e2` at 11 percent of the suite. Four commits removed the *place*
a thread was created, and the abort moved each time.

`f994695f` is what closes the question, and it was already in the history: that abort ran on the
setup server's own thread, a thread that had been running for minutes, inside `Thread.__init__`.
A thread that is entering or leaving is not special. Thread bookkeeping allocates - a weakref in
`_dangling`, a sentinel lock - and an allocation is where a collection gets triggered. Remove
that trigger and the same collection happens at the next allocation. So the thread lifecycle is
the trigger, the fault is in what the collection finalises, and a bare `abort()` with no
`Fatal Python error` line means the finaliser is native: a `tp_dealloc` calling into a library,
or the heap check around it.

Two things follow, and both are in the tree now.

**The trigger is still worth removing where it is ours and free.** `close_com()` was the pair of
`initialise_com` and was left behind by `cc7febb5`: it built a fresh `CDLL` of ole32 on the
thread that was leaving, which is first-time work in a `finally` block. It uses the warmed
handle now, and loads nothing when nothing was opened. Two tests fail if it goes back.

**The fault has to be named, and one run can name it.** `tests/ci_gc_probe.py` loaded with
`-p tests.ci_gc_probe` and `DRISHTI_GC_PROBE=1` puts the collector in `DEBUG_SAVEALL`, so the
collection that used to abort completes, and writes one line per collection naming the thread
and every type it caught - then drops them, which is where the finalisers run. If the fault is
in a finaliser, the abort now lands immediately after a line that names its type. If the run
still dies at the same place with nothing named, the fault is in the collector's own traversal
(a refcount or GC-list corruption) and the owner is different. `scripts/ci/windows_shard.py`
wires it from that one variable and writes the journal into the evidence directory the workflow
already uploads, so a diagnostic run needs no new artifact.

Unset, it is not loaded and costs nothing. It is a diagnostic and not a way to run the suite:
objects that a test expects a collection to free are freed a moment later, and after 5000
collections it turns `DEBUG_SAVEALL` off rather than grow without bound.

The variable needs a workflow edit, and a workflow edit needs a token scope this tree does not
have. So there is a second switch that needs only a push: a file at `tests/ci_gc_probe.enabled`
whose lines name the jobs to probe (`windows-312`), read from `GITHUB_JOB`, so the gate stays a
gate and the tracking job becomes the diagnostic. With no journal path set, the lines go to the
job log: a collection that catches a native finaliser is written immediately, because the fault
lands right after the line that names it, and everything else waits in a ring of twenty printed
at the end. Deleting the file turns it off in the next commit.

## A mutation and its restore in the same second leave the mutated bytecode

A `.pyc` records the source's mtime in whole seconds. Break the code, run a test, restore the
file, and if the restore lands in the same second the bytecode compiled from the *mutated*
source stays valid: Python compares the recorded second, finds it equal, and every import for
the rest of that second loads the mutation. The check then passes or fails on code that is not
in the tree.

Seen on 20 December: `atspi_linux.MAX_CHILDREN` was mutated 64 -> 12 and restored within the
same second, and a later test run failed with `assert 12 >= 20` while the source said 64. The
assertion was real, the file was right, and the interpreter was reading the mutation.

`find . -name '__pycache__' -type d -prune -exec rm -rf {} +` before believing a run that
follows a mutation, or make the mutation change the file's length so the size check in the
`.pyc` header rejects it. This is the second way a mutation check can prove nothing - the
first is restoring the fix along with the mutation, which happened on 19 December with a
`git checkout --` that put the committed fix back.

## An Electron window publishes no named control to AT-SPI on Linux

Measured on 20 December 2026, in Xvfb at 1920x1080 with the accessibility bus on. Our client
read the front window of Open Skydive v0.6.2, an Electron app, and reported two elements:
`#1 role=application title='open-skydive'` and `#2 role=pane title='Open Skydive'`. Started
with `--force-renderer-accessibility` it reported seven, five of them unnamed panes, and a
standalone `gdbus` walk of the same bus found 11 nodes and no names. A minimal Electron 40
app whose page has a button labelled Save behaved the same way: two elements, eight with the
flag, none of them named, `no element matched 'Save'`, and the file the button writes was
never written. The same reader in the same second read seven named controls in the GTK
fixture.

So the accessibility route works where the toolkit publishes and does not work inside an
Electron window on Linux, and the product has nothing to aim at there. Whether an Electron
window publishes names to UIA on Windows is not measured. The sentence the client and the
brain should say when a read returns only a frame and a pane is written and not shipped.
