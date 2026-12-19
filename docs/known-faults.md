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

`tests/test_uia_bulk.py::test_a_window_that_stops_answering_is_given_up_on` leaves one
`uia-read` thread running after the test returns, and the suite's own hook says so on
every full run:

```
These tests ended with a timer or a thread still running:
  tests/test_uia_bulk.py::test_a_window_that_stops_answering_is_given_up_on: 1 thread(s)
  still running (uia-read); 2 live when this test ended
```

It is not a failure - the run still exits 0 - and it is not this patch's: it predates the
picture lane and reproduces on main. It is written down because a thread that outlives its
test is a test that has not finished, and that is the shape that becomes a flake under a
loaded CI runner rather than a red on a laptop. The fix is the test's: give the reader
thread a bounded join in the fixture that starts it, and assert it is gone when the test
ends.
